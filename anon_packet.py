"""
OBİS Anonim Paket QR — Çift Kasa Çekirdek Modülü (v1.0.0)
Yerel (on-premise) çalışır; dış ağ çağrısı yapmaz.
Bağımlılıklar: PyMuPDF (fitz), OpenCV (cv2), NumPy, Pillow, qrcode
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import html
import io
import math
import re
import secrets
import sqlite3
import statistics
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

import cv2
import numpy as np

try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover
    fitz = None  # type: ignore

try:
    import qrcode
except ImportError:  # pragma: no cover
    qrcode = None  # type: ignore

try:
    from pyzbar.pyzbar import decode as pyzbar_decode  # type: ignore
except Exception:
    pyzbar_decode = None


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SCANS_DIR = DATA_DIR / "anon_scans"
SECRET_FILE = DATA_DIR / ".apqr_secret"
BLIND_DB = DATA_DIR / "anon_blind.db"
IDENTITY_DB = DATA_DIR / "anon_identity.db"

GENESIS_HASH = "0" * 64
DEFAULT_PASS_THRESHOLD = 50.0
EXAM_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,63}$")

# A4 boyutları (pt) ve 1. sayfa Öğrenci No OMR ızgarası sabit geometrisi
A4_W_PT = 595.28
A4_H_PT = 841.89
OMR_ORIGIN_X_PT = 56.0
OMR_ORIGIN_Y_PT = 166.0
OMR_COL_STEP_PT = 24.0
OMR_ROW_STEP_PT = 15.0
OMR_BUBBLE_R_PT = 5.0


class AnonError(Exception):
    """İş kuralı / doğrulama hatası."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sanitize_filename_ascii(name: str) -> str:
    tr_map = str.maketrans("çÇğĞıİöÖşŞüÜ", "cCgGiIoOsSuU")
    s = name.translate(tr_map)
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("._")
    return s or "dosya"


def csv_safe(val: Any) -> str:
    s = "" if val is None else str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def validate_exam_code(exam_code: str) -> str:
    code = (exam_code or "").strip()
    if not EXAM_CODE_RE.fullmatch(code):
        raise AnonError(
            "Geçersiz sınav kodu. Yalnızca harf, rakam, tire (-) ve alt çizgi (_) kullanın (2–64 karakter).",
            400,
        )
    return code


@contextmanager
def _connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(str(db_path), timeout=15.0)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL;")
        con.execute("PRAGMA busy_timeout=5000;")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def ensure_storage() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SCANS_DIR.mkdir(parents=True, exist_ok=True)

    if not SECRET_FILE.exists() or SECRET_FILE.stat().st_size < 32:
        SECRET_FILE.write_text(secrets.token_hex(32), encoding="utf-8")

    with _connect(BLIND_DB) as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS exams (
                exam_code TEXT PRIMARY KEY,
                course_name TEXT NOT NULL,
                term TEXT NOT NULL,
                pages_per_packet INTEGER NOT NULL,
                student_id_digits INTEGER NOT NULL,
                booklets_csv TEXT NOT NULL,
                is_unblinded INTEGER NOT NULL DEFAULT 0,
                unblinded_at TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS packets (
                exam_code TEXT NOT NULL,
                packet_id TEXT NOT NULL,
                seq_no INTEGER NOT NULL,
                booklet TEXT NOT NULL,
                is_reserve INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                PRIMARY KEY (exam_code, packet_id)
            );

            CREATE TABLE IF NOT EXISTS packet_pages (
                exam_code TEXT NOT NULL,
                packet_id TEXT NOT NULL,
                page_no INTEGER NOT NULL,
                total_pages INTEGER NOT NULL,
                image_relpath TEXT NOT NULL,
                rotation_applied INTEGER NOT NULL DEFAULT 0,
                ink_ratio REAL NOT NULL DEFAULT 0.0,
                scanned_at TEXT NOT NULL,
                PRIMARY KEY (exam_code, packet_id, page_no)
            );

            CREATE TABLE IF NOT EXISTS grades (
                exam_code TEXT NOT NULL,
                packet_id TEXT NOT NULL,
                omr_score REAL,
                classic_score REAL,
                total_score REAL,
                grader_note TEXT NOT NULL DEFAULT '',
                graded_at TEXT NOT NULL,
                PRIMARY KEY (exam_code, packet_id)
            );

            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_code TEXT NOT NULL,
                issue_code TEXT NOT NULL,
                source_filename TEXT NOT NULL,
                source_page_idx INTEGER NOT NULL,
                detail TEXT NOT NULL,
                raw_qr TEXT,
                status TEXT NOT NULL DEFAULT 'OPEN',
                resolution_note TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                exam_code TEXT NOT NULL,
                action TEXT NOT NULL,
                actor TEXT NOT NULL,
                detail TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL
            );
            """
        )

    with _connect(IDENTITY_DB) as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS roster (
                exam_code TEXT NOT NULL,
                student_no TEXT NOT NULL,
                full_name TEXT NOT NULL,
                section TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (exam_code, student_no)
            );

            CREATE TABLE IF NOT EXISTS bindings (
                exam_code TEXT NOT NULL,
                packet_id TEXT NOT NULL,
                student_no TEXT NOT NULL,
                method TEXT NOT NULL,
                omr_confidence INTEGER,
                bound_at TEXT NOT NULL,
                PRIMARY KEY (exam_code, packet_id)
            );

            CREATE TABLE IF NOT EXISTS omr_suggestions (
                exam_code TEXT NOT NULL,
                packet_id TEXT NOT NULL,
                guess TEXT NOT NULL,
                confidence INTEGER NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (exam_code, packet_id)
            );
            """
        )


def _get_secret() -> bytes:
    ensure_storage()
    return SECRET_FILE.read_text(encoding="utf-8").strip().encode("utf-8")


def sign_qr_fields(exam_code: str, packet_id: str, booklet: str, page_spec: str) -> str:
    msg = f"v1|{exam_code}|{packet_id}|{booklet}|{page_spec}".encode("utf-8")
    return hmac.new(_get_secret(), msg, hashlib.sha256).hexdigest()[:16].upper()


def build_qr_payload(exam_code: str, packet_id: str, booklet: str, page_no: int, total_pages: int) -> str:
    page_spec = f"{page_no}/{total_pages}"
    sig = sign_qr_fields(exam_code, packet_id, booklet, page_spec)
    return f"APQR|v1|{exam_code}|{packet_id}|{booklet}|{page_spec}|{sig}"


def parse_and_verify_qr(raw_qr: str, expected_exam: str | None = None) -> dict[str, Any]:
    text = (raw_qr or "").strip()
    parts = text.split("|")
    if len(parts) != 7 or parts[0] != "APQR" or parts[1] != "v1":
        raise ValueError("BAD_FORMAT:QR metni APQR|v1 biçiminde değil.")
    _, _, q_exam, q_pkt, q_booklet, page_spec, q_sig = parts
    if expected_exam and q_exam != expected_exam:
        raise ValueError(f"WRONG_EXAM:QR kodu farklı bir sınava ait ({q_exam}).")
    expected_sig = sign_qr_fields(q_exam, q_pkt, q_booklet, page_spec)
    if not hmac.compare_digest(q_sig.upper(), expected_sig):
        raise ValueError("BAD_SIG:HMAC-SHA256 imza doğrulaması başarısız (sahte/bozuk QR).")
    try:
        p_str, t_str = page_spec.split("/", 1)
        page_no = int(p_str)
        total_pages = int(t_str)
    except ValueError:
        raise ValueError(f"INVALID_PAGE:Geçersiz sayfa bilgisi ({page_spec}).")
    if page_no < 1 or total_pages < 1 or page_no > total_pages:
        raise ValueError(f"INVALID_PAGE:Sayfa aralığı geçersiz ({page_spec}).")
    return {
        "exam_code": q_exam,
        "packet_id": q_pkt,
        "booklet": q_booklet,
        "page_no": page_no,
        "total_pages": total_pages,
        "sig": q_sig.upper(),
    }


def append_audit(exam_code: str, action: str, actor: str, detail: str = "") -> str:
    ensure_storage()
    ts = _now_iso()
    clean_detail = (detail or "").strip()[:500]
    with _connect(BLIND_DB) as con:
        row = con.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = row["entry_hash"] if row else GENESIS_HASH
        raw = f"{prev_hash}|{ts}|{exam_code}|{action}|{actor}|{clean_detail}".encode("utf-8")
        entry_hash = hashlib.sha256(raw).hexdigest().upper()
        con.execute(
            """
            INSERT INTO audit_log (ts, exam_code, action, actor, detail, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (ts, exam_code, action, actor, clean_detail, prev_hash, entry_hash),
        )
    return entry_hash


def verify_audit_chain() -> dict[str, Any]:
    ensure_storage()
    with _connect(BLIND_DB) as con:
        rows = con.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()
    prev = GENESIS_HASH
    for r in rows:
        if r["prev_hash"] != prev:
            return {"valid": False, "checked": len(rows), "head_hash": prev[:16], "broken_at_id": r["id"]}
        raw = f"{r['prev_hash']}|{r['ts']}|{r['exam_code']}|{r['action']}|{r['actor']}|{r['detail']}".encode("utf-8")
        calc = hashlib.sha256(raw).hexdigest().upper()
        if not hmac.compare_digest(calc, r["entry_hash"]):
            return {"valid": False, "checked": len(rows), "head_hash": prev[:16], "broken_at_id": r["id"]}
        prev = r["entry_hash"]
    return {"valid": True, "checked": len(rows), "head_hash": prev[:16], "broken_at_id": None}


def get_audit_entries(exam_code: str | None = None, limit: int = 40) -> dict[str, Any]:
    ensure_storage()
    chain = verify_audit_chain()
    lim = max(1, min(500, int(limit)))
    with _connect(BLIND_DB) as con:
        if exam_code:
            rows = con.execute(
                "SELECT ts, exam_code, action, actor, detail, entry_hash FROM audit_log WHERE exam_code = ? ORDER BY id DESC LIMIT ?",
                (exam_code, lim),
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT ts, exam_code, action, actor, detail, entry_hash FROM audit_log ORDER BY id DESC LIMIT ?",
                (lim,),
            ).fetchall()
    entries = [
        {
            "ts": r["ts"],
            "exam_code": r["exam_code"],
            "action": r["action"],
            "actor": r["actor"],
            "detail": r["detail"],
            "entry_hash": r["entry_hash"][:16],
        }
        for r in rows
    ]
    return {"valid": chain["valid"], "checked": chain["checked"], "head_hash": chain["head_hash"], "entries": entries}


def _get_exam_row(exam_code: str) -> sqlite3.Row:
    ensure_storage()
    with _connect(BLIND_DB) as con:
        row = con.execute("SELECT * FROM exams WHERE exam_code = ?", (exam_code,)).fetchone()
    if not row:
        raise AnonError(f"Sınav bulunamadı: {exam_code}", 404)
    return row


def _row_to_exam_dict(row: sqlite3.Row) -> dict[str, Any]:
    booklets = [b.strip() for b in row["booklets_csv"].split(",") if b.strip()] or ["A"]
    return {
        "exam_code": row["exam_code"],
        "course_name": row["course_name"],
        "term": row["term"],
        "pages_per_packet": int(row["pages_per_packet"]),
        "student_id_digits": int(row["student_id_digits"]),
        "booklets": booklets,
        "is_unblinded": bool(row["is_unblinded"]),
        "unblinded_at": row["unblinded_at"],
        "created_at": row["created_at"],
    }


def list_exams() -> list[dict[str, Any]]:
    ensure_storage()
    with _connect(BLIND_DB) as con:
        rows = con.execute("SELECT * FROM exams ORDER BY created_at DESC, exam_code ASC").fetchall()
        pkt_counts = {
            r["exam_code"]: int(r["cnt"])
            for r in con.execute("SELECT exam_code, COUNT(*) AS cnt FROM packets GROUP BY exam_code").fetchall()
        }
        scan_counts = {
            r["exam_code"]: int(r["cnt"])
            for r in con.execute(
                "SELECT exam_code, COUNT(DISTINCT packet_id) AS cnt FROM packet_pages GROUP BY exam_code"
            ).fetchall()
        }
        grade_counts = {
            r["exam_code"]: int(r["cnt"])
            for r in con.execute(
                "SELECT exam_code, COUNT(*) AS cnt FROM grades WHERE total_score IS NOT NULL GROUP BY exam_code"
            ).fetchall()
        }
    with _connect(IDENTITY_DB) as icon:
        bound_counts = {
            r["exam_code"]: int(r["cnt"])
            for r in icon.execute("SELECT exam_code, COUNT(*) AS cnt FROM bindings GROUP BY exam_code").fetchall()
        }

    out = []
    for row in rows:
        ex = _row_to_exam_dict(row)
        ec = ex["exam_code"]
        ex["counts"] = {
            "packets": pkt_counts.get(ec, 0),
            "bound": bound_counts.get(ec, 0),
            "scanned": scan_counts.get(ec, 0),
            "graded": grade_counts.get(ec, 0),
        }
        out.append(ex)
    return out


def create_exam_with_packets(
    exam_code: str,
    course_name: str,
    term: str,
    base_count: int,
    reserve_count: int,
    pages_per_packet: int,
    student_id_digits: int,
    booklets: list[str],
    actor: str = "system",
) -> dict[str, Any]:
    ensure_storage()
    code = validate_exam_code(exam_code)
    cname = (course_name or "").strip()
    tname = (term or "").strip() or "2026G"
    if len(cname) < 2:
        raise AnonError("Ders adı en az 2 karakter olmalıdır.", 400)
    if not (1 <= base_count <= 2000):
        raise AnonError("Asıl paket sayısı 1 ile 2000 arasında olmalıdır.", 400)
    if not (0 <= reserve_count <= 500):
        raise AnonError("Yedek paket sayısı 0 ile 500 arasında olmalıdır.", 400)
    if not (1 <= pages_per_packet <= 30):
        raise AnonError("Paket başı sayfa sayısı 1 ile 30 arasında olmalıdır.", 400)
    if not (5 <= student_id_digits <= 12):
        raise AnonError("Öğrenci no hane sayısı 5 ile 12 arasında olmalıdır.", 400)

    clean_booklets = [b.strip().upper()[:4] for b in (booklets or []) if b.strip()]
    if not clean_booklets:
        clean_booklets = ["A"]

    now = _now_iso()
    created_ids: list[str] = []
    with _connect(BLIND_DB) as con:
        exists = con.execute("SELECT 1 FROM exams WHERE exam_code = ?", (code,)).fetchone()
        if exists:
            raise AnonError(f"Bu sınav kodu zaten mevcut: {code}", 409)
        con.execute(
            """
            INSERT INTO exams (
                exam_code, course_name, term, pages_per_packet,
                student_id_digits, booklets_csv, is_unblinded, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (code, cname, tname, int(pages_per_packet), int(student_id_digits), ",".join(clean_booklets), now),
        )
        total = base_count + reserve_count
        rows_to_insert = []
        for seq in range(1, total + 1):
            pkt_id = f"PKT-{seq:04d}"
            booklet = clean_booklets[(seq - 1) % len(clean_booklets)]
            is_res = 1 if seq > base_count else 0
            rows_to_insert.append((code, pkt_id, seq, booklet, is_res, now))
            created_ids.append(pkt_id)
        con.executemany(
            """
            INSERT INTO packets (exam_code, packet_id, seq_no, booklet, is_reserve, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )

    append_audit(
        code,
        "EXAM_CREATE",
        actor,
        f"Asıl={base_count}, Yedek={reserve_count}, Sayfa={pages_per_packet}, Kitapçık={','.join(clean_booklets)}",
    )
    return {
        "exam_code": code,
        "first_packet": created_ids[0],
        "last_packet": created_ids[-1],
        "created_count": len(created_ids),
    }


def add_reserve_packets(exam_code: str, count: int, actor: str = "system") -> list[str]:
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    if not (1 <= count <= 500):
        raise AnonError("Eklenecek yedek paket sayısı 1 ile 500 arasında olmalıdır.", 400)
    booklets = ex["booklets"]
    now = _now_iso()
    added: list[str] = []
    with _connect(BLIND_DB) as con:
        row = con.execute(
            "SELECT COALESCE(MAX(seq_no), 0) AS mx FROM packets WHERE exam_code = ?",
            (exam_code,),
        ).fetchone()
        start_seq = int(row["mx"]) + 1
        inserts = []
        for i in range(count):
            seq = start_seq + i
            pkt_id = f"PKT-{seq:04d}"
            booklet = booklets[(seq - 1) % len(booklets)]
            inserts.append((exam_code, pkt_id, seq, booklet, 1, now))
            added.append(pkt_id)
        con.executemany(
            """
            INSERT INTO packets (exam_code, packet_id, seq_no, booklet, is_reserve, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            inserts,
        )
    append_audit(exam_code, "RESERVE_ADD", actor, f"+{count} yedek ({added[0]}..{added[-1]})")
    return added


def _decode_csv_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise AnonError("CSV karakter kodlaması okunamadı.", 400)


def _detect_delimiter(first_line: str) -> str:
    counts = {";": first_line.count(";"), ",": first_line.count(","), "\t": first_line.count("\t")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ";"


def import_roster_csv_text(exam_code: str, csv_text: str, actor: str = "system") -> dict[str, Any]:
    _get_exam_row(exam_code)
    lines = [ln for ln in (csv_text or "").splitlines() if ln.strip()]
    if not lines:
        return {"added": 0, "updated": 0, "errors": ["Metin boş."]}
    delim = _detect_delimiter(lines[0])
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
    added = 0
    updated = 0
    errors: list[str] = []
    now = _now_iso()

    with _connect(IDENTITY_DB) as icon:
        for idx, row in enumerate(reader, start=1):
            cells = [c.strip() for c in row]
            if not any(cells):
                continue
            head_low = cells[0].lower()
            if idx == 1 and any(k in head_low for k in ("ogrenci", "öğrenci", "student", "numara", "no")):
                if not cells[0].isdigit():
                    continue
            if len(cells) < 2:
                errors.append(f"Satır {idx}: öğrenci_no ve ad_soyad zorunludur.")
                continue
            s_no, full_name = cells[0], cells[1]
            section = cells[2] if len(cells) >= 3 else ""
            if len(s_no) < 3 or len(full_name) < 2:
                errors.append(f"Satır {idx}: geçersiz öğrenci no veya ad soyad.")
                continue
            existing = icon.execute(
                "SELECT 1 FROM roster WHERE exam_code = ? AND student_no = ?",
                (exam_code, s_no),
            ).fetchone()
            if existing:
                icon.execute(
                    "UPDATE roster SET full_name = ?, section = ?, updated_at = ? WHERE exam_code = ? AND student_no = ?",
                    (full_name, section, now, exam_code, s_no),
                )
                updated += 1
            else:
                icon.execute(
                    "INSERT INTO roster (exam_code, student_no, full_name, section, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (exam_code, s_no, full_name, section, now),
                )
                added += 1

    append_audit(exam_code, "ROSTER_IMPORT", actor, f"+{added} yeni, {updated} güncelleme, {len(errors)} hata")
    return {"added": added, "updated": updated, "errors": errors[:20]}


def get_roster(exam_code: str) -> list[dict[str, Any]]:
    _get_exam_row(exam_code)
    with _connect(IDENTITY_DB) as icon:
        rows = icon.execute(
            "SELECT student_no, full_name, section, updated_at FROM roster WHERE exam_code = ? ORDER BY student_no ASC",
            (exam_code,),
        ).fetchall()
    return [dict(r) for r in rows]


def _resolve_packet_id_input(exam_code: str, packet_id_or_qr: str) -> str:
    raw = (packet_id_or_qr or "").strip()
    if not raw:
        raise AnonError("Paket kodu veya QR metni boş olamaz.", 400)
    if raw.startswith("APQR|"):
        try:
            parsed = parse_and_verify_qr(raw, expected_exam=exam_code)
        except ValueError as exc:
            msg = str(exc).split(":", 1)[-1]
            raise AnonError(msg, 400)
        return parsed["packet_id"]
    pkt = raw.upper()
    if re.fullmatch(r"\d{1,6}", pkt):
        pkt = f"PKT-{int(pkt):04d}"
    return pkt


def bind_packet(
    exam_code: str,
    packet_id_or_qr: str,
    student_no: str,
    method: str = "ATTENDANCE_QR",
    allow_reassign: bool = False,
    omr_confidence: int | None = None,
    actor: str = "system",
) -> dict[str, Any]:
    _get_exam_row(exam_code)
    packet_id = _resolve_packet_id_input(exam_code, packet_id_or_qr)
    s_no = (student_no or "").strip()
    if not s_no or len(s_no) < 3 or len(s_no) > 32:
        raise AnonError("Geçerli bir öğrenci numarası girin.", 400)

    with _connect(BLIND_DB) as bcon:
        pkt_row = bcon.execute(
            "SELECT packet_id FROM packets WHERE exam_code = ? AND packet_id = ?",
            (exam_code, packet_id),
        ).fetchone()
    if not pkt_row:
        raise AnonError(f"Paket bulunamadı: {packet_id}", 404)

    warning = None
    now = _now_iso()
    with _connect(IDENTITY_DB) as icon:
        roster_row = icon.execute(
            "SELECT full_name FROM roster WHERE exam_code = ? AND student_no = ?",
            (exam_code, s_no),
        ).fetchone()
        roster_count = int(
            icon.execute("SELECT COUNT(*) AS c FROM roster WHERE exam_code = ?", (exam_code,)).fetchone()["c"]
        )
        if roster_count > 0 and not roster_row:
            warning = f"Uyarı: {s_no} sınıf listesinde (roster) bulunamadı."

        cur_pkt = icon.execute(
            "SELECT student_no FROM bindings WHERE exam_code = ? AND packet_id = ?",
            (exam_code, packet_id),
        ).fetchone()
        cur_stu = icon.execute(
            "SELECT packet_id FROM bindings WHERE exam_code = ? AND student_no = ?",
            (exam_code, s_no),
        ).fetchone()

        if cur_pkt and cur_pkt["student_no"] == s_no:
            return {
                "packet_id": packet_id,
                "student_no": s_no,
                "status": "ALREADY_MATCHED",
                "warning": warning,
            }

        if cur_pkt and cur_pkt["student_no"] != s_no and not allow_reassign:
            raise AnonError(
                f"{packet_id} zaten başka bir öğrenciye bağlı. Devretmek için üzerine yazma kutucuğunu işaretleyin.",
                409,
            )
        if cur_stu and cur_stu["packet_id"] != packet_id and not allow_reassign:
            raise AnonError(
                f"{s_no} zaten {cur_stu['packet_id']} paketine bağlı. Devretmek için üzerine yazma kutucuğunu işaretleyin.",
                409,
            )

        reassigned = False
        if cur_stu and cur_stu["packet_id"] != packet_id:
            icon.execute(
                "DELETE FROM bindings WHERE exam_code = ? AND packet_id = ?",
                (exam_code, cur_stu["packet_id"]),
            )
            reassigned = True
        if cur_pkt and cur_pkt["student_no"] != s_no:
            icon.execute(
                "DELETE FROM bindings WHERE exam_code = ? AND packet_id = ?",
                (exam_code, packet_id),
            )
            reassigned = True

        icon.execute(
            """
            INSERT INTO bindings (exam_code, packet_id, student_no, method, omr_confidence, bound_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (exam_code, packet_id, s_no, method, omr_confidence, now),
        )

    status = "REASSIGNED" if reassigned else "BOUND"
    stu_digest = hashlib.sha256(f"{exam_code}:{s_no}".encode("utf-8")).hexdigest()[:8].upper()
    append_audit(exam_code, f"BIND_{status}", actor, f"{packet_id} -> stu#{stu_digest} ({method})")
    return {"packet_id": packet_id, "student_no": s_no, "status": status, "warning": warning}


def bind_bulk_csv_text(
    exam_code: str,
    csv_text: str,
    allow_reassign: bool = False,
    method: str = "BULK_CSV",
    actor: str = "system",
) -> dict[str, Any]:
    _get_exam_row(exam_code)
    lines = [ln for ln in (csv_text or "").splitlines() if ln.strip()]
    if not lines:
        return {"bound": 0, "already_matched": 0, "errors": ["CSV içeriği boş."]}
    delim = _detect_delimiter(lines[0])
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
    bound = 0
    already = 0
    errors: list[str] = []

    for idx, row in enumerate(reader, start=1):
        cells = [c.strip() for c in row]
        if not any(cells):
            continue
        if idx == 1 and any(k in cells[0].lower() for k in ("paket", "packet", "pkt_id", "kod")):
            if not cells[0].upper().startswith(("PKT-", "APQR|")):
                continue
        if len(cells) < 2:
            errors.append(f"Satır {idx}: paket_kodu;ogrenci_no bekleniyordu.")
            continue
        try:
            res = bind_packet(
                exam_code,
                cells[0],
                cells[1],
                method=method,
                allow_reassign=allow_reassign,
                actor=actor,
            )
            if res["status"] == "ALREADY_MATCHED":
                already += 1
            else:
                bound += 1
        except AnonError as exc:
            errors.append(f"Satır {idx}: {exc.message}")
    return {"bound": bound, "already_matched": already, "errors": errors[:30]}


def bind_bulk_csv_bytes(
    exam_code: str,
    raw_bytes: bytes,
    allow_reassign: bool = False,
    actor: str = "system",
) -> dict[str, Any]:
    return bind_bulk_csv_text(
        exam_code,
        _decode_csv_bytes(raw_bytes),
        allow_reassign=allow_reassign,
        method="BULK_CSV_FILE",
        actor=actor,
    )


def _require_pdf_libs() -> None:
    if fitz is None:
        raise AnonError("PyMuPDF (fitz) kurulu değil. 'pip install pymupdf' çalıştırın.", 500)
    if qrcode is None:
        raise AnonError("qrcode kütüphanesi kurulu değil. 'pip install qrcode[pil]' çalıştırın.", 500)


def _find_tr_font() -> str | None:
    candidates = [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    return None


def _ascii_tr(text: str) -> str:
    return text.translate(str.maketrans("çÇğĞıİöÖşŞüÜ—–•", "cCgGiIoOsSuU--|"))


def _make_qr_png_bytes(payload: str, box_size: int = 6, border: int = 2) -> bytes:
    _require_pdf_libs()
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=box_size,
        border=border,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _insert_txt(page: Any, x: float, y: float, text: str, size: float, font_name: str, use_tr: bool, color=(0, 0, 0)) -> None:
    safe_txt = text if use_tr else _ascii_tr(text)
    page.insert_text(fitz.Point(x, y), safe_txt, fontsize=size, fontname=font_name, color=color)


def _get_exam_packets_rows(exam_code: str) -> list[sqlite3.Row]:
    with _connect(BLIND_DB) as con:
        return con.execute(
            "SELECT * FROM packets WHERE exam_code = ? ORDER BY seq_no ASC",
            (exam_code,),
        ).fetchall()


def generate_packets_pdf(exam_code: str, include_omr_grid: bool = True) -> bytes:
    _require_pdf_libs()
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    packets = _get_exam_packets_rows(exam_code)
    if not packets:
        raise AnonError("Bu sınavda henüz paket yok.", 400)

    font_path = _find_tr_font()
    use_tr = font_path is not None
    font_name = "TR" if use_tr else "helv"

    doc = fitz.open()
    total_pages = ex["pages_per_packet"]
    digits = ex["student_id_digits"]

    for pkt in packets:
        pkt_id = pkt["packet_id"]
        booklet = pkt["booklet"]
        res_tag = " [YEDEK]" if pkt["is_reserve"] else ""

        for p_no in range(1, total_pages + 1):
            page = doc.new_page(width=A4_W_PT, height=A4_H_PT)
            if use_tr and font_path:
                page.insert_font(fontname="TR", fontfile=font_path)

            qr_payload = build_qr_payload(exam_code, pkt_id, booklet, p_no, total_pages)
            qr_png = _make_qr_png_bytes(qr_payload, box_size=5, border=2)

            if p_no == 1:
                page.draw_rect(fitz.Rect(36, 30, A4_W_PT - 36, 122), color=(0.15, 0.2, 0.35), width=1.2, fill=(0.97, 0.98, 1.0))
                _insert_txt(page, 48, 52, f"{ex['exam_code']} — {ex['term']}{res_tag}", 11, font_name, use_tr, (0.1, 0.15, 0.3))
                _insert_txt(page, 48, 71, ex["course_name"][:58], 13, font_name, use_tr)
                _insert_txt(page, 48, 94, f"Paket: {pkt_id}   |   Kitapçık: {booklet}   |   Sayfa: {p_no}/{total_pages}", 10.5, font_name, use_tr)
                _insert_txt(page, 48, 111, "KÖR OKUMA: Bu alana adınızı / soyadınızı yazmayınız.", 8.5, font_name, use_tr, (0.6, 0.15, 0.15))

                page.insert_image(fitz.Rect(A4_W_PT - 126, 34, A4_W_PT - 42, 118), stream=qr_png)

                line_start_y = 148.0
                if include_omr_grid:
                    grid_w = digits * OMR_COL_STEP_PT + 28.0
                    grid_h = 10 * OMR_ROW_STEP_PT + 48.0
                    page.draw_rect(
                        fitz.Rect(OMR_ORIGIN_X_PT - 22, 130, OMR_ORIGIN_X_PT - 22 + grid_w, 130 + grid_h),
                        color=(0.25, 0.3, 0.45),
                        width=0.9,
                    )
                    _insert_txt(page, OMR_ORIGIN_X_PT - 14, 144, "ÖĞRENCİ NO OPTİK KODLAMA (0–9)", 8, font_name, use_tr, (0.15, 0.2, 0.35))
                    for c in range(digits):
                        cx = OMR_ORIGIN_X_PT + c * OMR_COL_STEP_PT
                        page.draw_rect(fitz.Rect(cx - 7, 148, cx + 7, 158), color=(0.45, 0.5, 0.6), width=0.5)
                        for r in range(10):
                            cy = OMR_ORIGIN_Y_PT + r * OMR_ROW_STEP_PT
                            page.draw_circle(fitz.Point(cx, cy), OMR_BUBBLE_R_PT, color=(0.2, 0.2, 0.2), width=0.7)
                            _insert_txt(page, cx - 2.3, cy + 2.6, str(r), 6.2, font_name, use_tr, (0.35, 0.35, 0.35))
                    line_start_y = 130 + grid_h + 26.0

                _insert_txt(page, 42, line_start_y - 8, "YANIT ALANI", 9, font_name, use_tr, (0.35, 0.4, 0.5))
                y = line_start_y
                while y < A4_H_PT - 52:
                    page.draw_line(fitz.Point(40, y), fitz.Point(A4_W_PT - 40, y), color=(0.82, 0.85, 0.9), width=0.6)
                    y += 22.0
            else:
                page.draw_line(fitz.Point(36, 98), fitz.Point(A4_W_PT - 36, 98), color=(0.2, 0.25, 0.4), width=0.9)
                _insert_txt(page, 40, 56, f"{ex['exam_code']} | Paket: {pkt_id} | Kitapçık: {booklet}{res_tag}", 10.5, font_name, use_tr)
                _insert_txt(page, 40, 76, f"Sayfa: {p_no}/{total_pages}  —  İsim yazmayınız.", 9, font_name, use_tr, (0.45, 0.2, 0.2))
                page.insert_image(fitz.Rect(A4_W_PT - 114, 24, A4_W_PT - 40, 96), stream=qr_png)
                y = 126.0
                while y < A4_H_PT - 52:
                    page.draw_line(fitz.Point(40, y), fitz.Point(A4_W_PT - 40, y), color=(0.82, 0.85, 0.9), width=0.6)
                    y += 22.0

            _insert_txt(page, 40, A4_H_PT - 24, f"APQR v1 | {pkt_id} | {p_no}/{total_pages}", 7.5, font_name, use_tr, (0.45, 0.45, 0.45))

    out = doc.tobytes(deflate=True)
    doc.close()
    return out


def generate_attendance_sheet_pdf(exam_code: str) -> bytes:
    """A4 başına 24 etiketlik (3x8) yoklama QR etiketi PDF'i."""
    _require_pdf_libs()
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    packets = _get_exam_packets_rows(exam_code)
    if not packets:
        raise AnonError("Bu sınavda henüz paket yok.", 400)

    font_path = _find_tr_font()
    use_tr = font_path is not None
    font_name = "TR" if use_tr else "helv"

    doc = fitz.open()
    cols, rows = 3, 8
    per_page = cols * rows
    mx, my = 24.0, 24.0
    cell_w = (A4_W_PT - 2 * mx) / cols
    cell_h = (A4_H_PT - 2 * my) / rows
    total_pages = ex["pages_per_packet"]

    page = None
    for idx, pkt in enumerate(packets):
        if idx % per_page == 0:
            page = doc.new_page(width=A4_W_PT, height=A4_H_PT)
            if use_tr and font_path:
                page.insert_font(fontname="TR", fontfile=font_path)
        pos = idx % per_page
        r, c = divmod(pos, cols)
        x0 = mx + c * cell_w + 3
        y0 = my + r * cell_h + 3
        x1 = x0 + cell_w - 6
        y1 = y0 + cell_h - 6
        page.draw_rect(fitz.Rect(x0, y0, x1, y1), color=(0.55, 0.6, 0.7), width=0.6)

        qr_payload = build_qr_payload(exam_code, pkt["packet_id"], pkt["booklet"], 1, total_pages)
        qr_png = _make_qr_png_bytes(qr_payload, box_size=4, border=1)
        qr_sz = min(cell_h - 18, 66.0)
        page.insert_image(fitz.Rect(x0 + 6, y0 + 8, x0 + 6 + qr_sz, y0 + 8 + qr_sz), stream=qr_png)

        tx = x0 + qr_sz + 12
        res_lbl = " (YEDEK)" if pkt["is_reserve"] else ""
        _insert_txt(page, tx, y0 + 22, pkt["packet_id"], 10.5, font_name, use_tr)
        _insert_txt(page, tx, y0 + 36, f"Kitapçık {pkt['booklet']}{res_lbl}", 8, font_name, use_tr, (0.25, 0.3, 0.45))
        _insert_txt(page, tx, y0 + 50, ex["exam_code"][:16], 7, font_name, use_tr, (0.45, 0.45, 0.45))
        page.draw_line(fitz.Point(tx, y0 + 70), fitz.Point(x1 - 8, y0 + 70), color=(0.5, 0.5, 0.5), width=0.5)
        _insert_txt(page, tx, y0 + 79, "Öğr. No / İmza", 6.2, font_name, use_tr, (0.45, 0.45, 0.45))

    out = doc.tobytes(deflate=True)
    doc.close()
    return out


def generate_overlay_pdf(exam_code: str, template_pdf_bytes: bytes) -> bytes:
    """Mevcut sınav şablonu PDF'ine her paket için benzersiz QR ve şerit bindirir."""
    _require_pdf_libs()
    if not template_pdf_bytes.startswith(b"%PDF-"):
        raise AnonError("Geçerli bir PDF şablonu yükleyin.", 400)
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    packets = _get_exam_packets_rows(exam_code)
    if not packets:
        raise AnonError("Bu sınavda henüz paket yok.", 400)

    src = fitz.open(stream=template_pdf_bytes, filetype="pdf")
    try:
        if len(src) != ex["pages_per_packet"]:
            raise AnonError(
                f"Yüklenen PDF {len(src)} sayfa; sınav tanımında paket başı {ex['pages_per_packet']} sayfa tanımlı.",
                400,
            )
        font_path = _find_tr_font()
        use_tr = font_path is not None
        font_name = "TR" if use_tr else "helv"

        out_doc = fitz.open()
        total_pages = ex["pages_per_packet"]

        for pkt in packets:
            base_idx = len(out_doc)
            out_doc.insert_pdf(src)
            pkt_id = pkt["packet_id"]
            booklet = pkt["booklet"]
            for p_no in range(1, total_pages + 1):
                page = out_doc[base_idx + p_no - 1]
                if use_tr and font_path:
                    page.insert_font(fontname="TR", fontfile=font_path)
                pw = page.rect.width
                qr_payload = build_qr_payload(exam_code, pkt_id, booklet, p_no, total_pages)
                qr_png = _make_qr_png_bytes(qr_payload, box_size=4, border=1)

                if p_no == 1:
                    page.draw_rect(fitz.Rect(18, 12, pw - 18, 78), color=(0.2, 0.25, 0.4), fill=(1, 1, 1), width=0.8)
                    _insert_txt(page, 26, 32, f"{ex['exam_code']}  |  Paket: {pkt_id}  |  Kitapçık: {booklet}", 10, font_name, use_tr)
                    _insert_txt(page, 26, 50, f"Sayfa {p_no}/{total_pages} — İsim yazmayınız (Kör okuma).", 8, font_name, use_tr, (0.55, 0.15, 0.15))
                    page.insert_image(fitz.Rect(pw - 82, 15, pw - 22, 75), stream=qr_png)
                else:
                    page.draw_rect(fitz.Rect(pw - 138, 12, pw - 18, 74), color=(0.3, 0.35, 0.5), fill=(1, 1, 1), width=0.7)
                    _insert_txt(page, pw - 133, 30, pkt_id, 8.5, font_name, use_tr)
                    _insert_txt(page, pw - 133, 44, f"Kitapçık {booklet}", 7.2, font_name, use_tr)
                    _insert_txt(page, pw - 133, 58, f"Sayfa {p_no}/{total_pages}", 7.2, font_name, use_tr)
                    page.insert_image(fitz.Rect(pw - 76, 15, pw - 21, 70), stream=qr_png)

        result = out_doc.tobytes(deflate=True)
        out_doc.close()
        return result
    finally:
        src.close()


def _is_blank_page(gray: np.ndarray, threshold: int = 215, min_ink_ratio: float = 0.0025) -> tuple[bool, float]:
    h, w = gray.shape[:2]
    my, mx = max(1, int(h * 0.04)), max(1, int(w * 0.04))
    crop = gray[my : h - my, mx : w - mx]
    ink_ratio = float(np.mean(crop < threshold))
    return (ink_ratio < min_ink_ratio), ink_ratio


def _try_decode_qr_single(img: np.ndarray) -> str | None:
    if pyzbar_decode is not None:
        try:
            for h in pyzbar_decode(img):
                val = h.data.decode("utf-8", errors="ignore").strip()
                if val.startswith("APQR|"):
                    return val
        except Exception:
            pass
    det = cv2.QRCodeDetector()
    try:
        ok, texts, _, _ = det.detectAndDecodeMulti(img)
        if ok and texts:
            for t in texts:
                if t and t.strip().startswith("APQR|"):
                    return t.strip()
            for t in texts:
                if t and t.strip():
                    return t.strip()
    except Exception:
        pass
    try:
        val, _, _ = det.detectAndDecode(img)
        if val and val.strip():
            return val.strip()
    except Exception:
        pass
    return None


def _decode_qr_with_rotations(gray: np.ndarray) -> tuple[str | None, np.ndarray, int]:
    rotations = [
        (0, None),
        (90, cv2.ROTATE_90_CLOCKWISE),
        (180, cv2.ROTATE_180),
        (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
    ]
    for deg, rot_code in rotations:
        cand = gray if rot_code is None else cv2.rotate(gray, rot_code)
        h, w = cand.shape[:2]
        top_right = cand[0 : int(h * 0.30), int(w * 0.58) : w]
        found = _try_decode_qr_single(top_right)
        if not found:
            _, tr_bin = cv2.threshold(top_right, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            found = _try_decode_qr_single(tr_bin)
        if not found:
            found = _try_decode_qr_single(cand)
        if not found:
            _, full_bin = cv2.threshold(cand, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            found = _try_decode_qr_single(full_bin)
        if found:
            return found, cand, deg
    return None, gray, 0


def read_student_id_omr(gray: np.ndarray, digits: int) -> tuple[str | None, int]:
    """1. sayfadaki sabit geometrili 0–9 öğrenci no optik ızgarasını okur."""
    h, w = gray.shape[:2]
    guessed: list[str] = []
    clean_cols = 0

    for c in range(digits):
        cx = int(round(((OMR_ORIGIN_X_PT + c * OMR_COL_STEP_PT) / A4_W_PT) * w))
        r_px = max(4, int(round((OMR_BUBBLE_R_PT / A4_W_PT) * w * 0.78)))
        fill_ratios: list[float] = []
        for r in range(10):
            cy = int(round(((OMR_ORIGIN_Y_PT + r * OMR_ROW_STEP_PT) / A4_H_PT) * h))
            y0, y1 = max(0, cy - r_px), min(h, cy + r_px)
            x0, x1 = max(0, cx - r_px), min(w, cx + r_px)
            patch = gray[y0:y1, x0:x1]
            fill_ratios.append(0.0 if patch.size == 0 else float(np.mean(patch < 150)))

        order = sorted(range(10), key=lambda idx: fill_ratios[idx], reverse=True)
        best_idx = order[0]
        best_val = fill_ratios[best_idx]
        second_val = fill_ratios[order[1]] if len(order) > 1 else 0.0

        if best_val >= 0.38 and (best_val - second_val) >= 0.14:
            guessed.append(str(best_idx))
            clean_cols += 1
        elif best_val >= 0.30:
            guessed.append(str(best_idx))
        else:
            guessed.append("?")

    if "?" in guessed and clean_cols == 0:
        return None, 0
    confidence = int(round((clean_cols / max(digits, 1)) * 100))
    return "".join(guessed), confidence


def _add_review(exam_code: str, issue_code: str, source_filename: str, page_idx: int, detail: str, raw_qr: str | None = None) -> None:
    with _connect(BLIND_DB) as con:
        con.execute(
            """
            INSERT INTO reviews (exam_code, issue_code, source_filename, source_page_idx, detail, raw_qr, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)
            """,
            (exam_code, issue_code, source_filename, page_idx, detail, raw_qr, _now_iso()),
        )


def scan_exam_pdf(
    exam_code: str,
    pdf_bytes: bytes,
    source_filename: str,
    read_omr_student_id: bool = True,
    auto_bind_clean_omr: bool = False,
    dpi: int = 180,
    actor: str = "system",
) -> dict[str, Any]:
    _require_pdf_libs()
    if not pdf_bytes.startswith(b"%PDF-"):
        raise AnonError("Geçerli bir PDF dosyası yükleyin.", 400)
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    t0 = time.perf_counter()

    exam_scan_dir = SCANS_DIR / exam_code
    exam_scan_dir.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    input_pages = len(doc)
    matched_pages = 0
    skipped_blank = 0
    review_added = 0
    auto_bound = 0

    try:
        for i in range(input_pages):
            src_page_num = i + 1
            pix = doc[i].get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
            gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].copy()

            is_blank, ink_ratio = _is_blank_page(gray)
            if is_blank:
                skipped_blank += 1
                continue

            raw_qr, upright, rot_deg = _decode_qr_with_rotations(gray)
            if not raw_qr:
                _add_review(exam_code, "NO_QR", source_filename, src_page_num, "QR kod okunamadı veya sayfada yok.")
                review_added += 1
                continue

            try:
                parsed = parse_and_verify_qr(raw_qr, expected_exam=exam_code)
            except ValueError as exc:
                parts = str(exc).split(":", 1)
                icode = parts[0] if len(parts) == 2 else "BAD_QR"
                idetail = parts[1] if len(parts) == 2 else str(exc)
                _add_review(exam_code, icode, source_filename, src_page_num, idetail, raw_qr)
                review_added += 1
                continue

            pkt_id = parsed["packet_id"]
            page_no = parsed["page_no"]
            total_pages = parsed["total_pages"]

            pending_review: tuple[str, str] | None = None
            saved_ok = False
            with _connect(BLIND_DB) as con:
                pkt_exists = con.execute(
                    "SELECT 1 FROM packets WHERE exam_code = ? AND packet_id = ?",
                    (exam_code, pkt_id),
                ).fetchone()
                if not pkt_exists:
                    pending_review = ("UNKNOWN_PACKET", f"Bu sınavda tanımlı olmayan paket: {pkt_id}")
                else:
                    dup = con.execute(
                        "SELECT 1 FROM packet_pages WHERE exam_code = ? AND packet_id = ? AND page_no = ?",
                        (exam_code, pkt_id, page_no),
                    ).fetchone()
                    if dup:
                        pending_review = ("DUPLICATE_PAGE", f"Çift sayfa şüphesi: {pkt_id} Sayfa {page_no} daha önce kaydedildi.")
                    else:
                        img_name = f"{pkt_id}_p{page_no}.png"
                        img_path = exam_scan_dir / img_name
                        ok_enc, buf = cv2.imencode(".png", upright)
                        if not ok_enc:
                            pending_review = ("ENCODE_ERR", "Görüntü PNG olarak kaydedilemedi.")
                        else:
                            img_path.write_bytes(buf.tobytes())
                            rel_path = f"{exam_code}/{img_name}"
                            con.execute(
                                """
                                INSERT INTO packet_pages (
                                    exam_code, packet_id, page_no, total_pages,
                                    image_relpath, rotation_applied, ink_ratio, scanned_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (exam_code, pkt_id, page_no, total_pages, rel_path, rot_deg, round(ink_ratio, 5), _now_iso()),
                            )
                            matched_pages += 1
                            saved_ok = True

            if pending_review is not None:
                _add_review(exam_code, pending_review[0], source_filename, src_page_num, pending_review[1], raw_qr)
                review_added += 1
                continue

            if saved_ok and page_no == 1 and read_omr_student_id:
                guess, conf = read_student_id_omr(upright, ex["student_id_digits"])
                if guess:
                    with _connect(IDENTITY_DB) as icon:
                        icon.execute(
                            """
                            INSERT INTO omr_suggestions (exam_code, packet_id, guess, confidence, updated_at)
                            VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT(exam_code, packet_id) DO UPDATE SET
                                guess = excluded.guess,
                                confidence = excluded.confidence,
                                updated_at = excluded.updated_at
                            """,
                            (exam_code, pkt_id, guess, conf, _now_iso()),
                        )
                    if auto_bind_clean_omr and conf == 100 and "?" not in guess:
                        try:
                            res = bind_packet(
                                exam_code,
                                pkt_id,
                                guess,
                                method="OMR_AUTO",
                                allow_reassign=False,
                                omr_confidence=conf,
                                actor=actor,
                            )
                            if res["status"] == "BOUND":
                                auto_bound += 1
                        except AnonError:
                            pass
    finally:
        doc.close()

    duration_ms = int(round((time.perf_counter() - t0) * 1000))
    append_audit(
        exam_code,
        "SCAN_PDF",
        actor,
        f"{source_filename}: sayfa={input_pages}, eşleşen={matched_pages}, boş={skipped_blank}, inceleme={review_added}, omr_oto={auto_bound}",
    )
    rec = get_reconciliation(exam_code)
    return {
        "input_pages": input_pages,
        "matched_pages": matched_pages,
        "skipped_blank_pages": skipped_blank,
        "review_added": review_added,
        "duration_ms": duration_ms,
        "auto_bound_from_omr": auto_bound,
        "reconciliation_summary": rec["summary"],
    }


def list_packets_for_grading(exam_code: str, blind: bool = True, only_scanned: bool = False) -> list[dict[str, Any]]:
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    effective_blind = True if not ex["is_unblinded"] else bool(blind)

    with _connect(BLIND_DB) as con:
        pkts = con.execute("SELECT * FROM packets WHERE exam_code = ? ORDER BY seq_no ASC", (exam_code,)).fetchall()
        pages_rows = con.execute(
            "SELECT packet_id, page_no, total_pages, rotation_applied FROM packet_pages WHERE exam_code = ? ORDER BY page_no ASC",
            (exam_code,),
        ).fetchall()
        grade_rows = con.execute("SELECT * FROM grades WHERE exam_code = ?", (exam_code,)).fetchall()

    pages_by_pkt: dict[str, list[dict[str, Any]]] = {}
    for pg in pages_rows:
        pages_by_pkt.setdefault(pg["packet_id"], []).append(
            {
                "page_no": int(pg["page_no"]),
                "total_pages": int(pg["total_pages"]),
                "rotation_applied": int(pg["rotation_applied"]),
            }
        )
    grades_by_pkt = {g["packet_id"]: g for g in grade_rows}

    identity_map: dict[str, dict[str, str]] = {}
    if not effective_blind:
        with _connect(IDENTITY_DB) as icon:
            rows = icon.execute(
                """
                SELECT b.packet_id, b.student_no, r.full_name
                FROM bindings b
                LEFT JOIN roster r ON r.exam_code = b.exam_code AND r.student_no = b.student_no
                WHERE b.exam_code = ?
                """,
                (exam_code,),
            ).fetchall()
            for r in rows:
                identity_map[r["packet_id"]] = {"student_no": r["student_no"], "full_name": r["full_name"] or ""}

    out: list[dict[str, Any]] = []
    for p in pkts:
        pid = p["packet_id"]
        pgs = pages_by_pkt.get(pid, [])
        if only_scanned and not pgs:
            continue
        g = grades_by_pkt.get(pid)
        item: dict[str, Any] = {
            "packet_id": pid,
            "booklet": p["booklet"],
            "is_reserve": bool(p["is_reserve"]),
            "scanned_page_count": len(pgs),
            "omr_score": float(g["omr_score"]) if (g and g["omr_score"] is not None) else None,
            "classic_score": float(g["classic_score"]) if (g and g["classic_score"] is not None) else None,
            "total_score": float(g["total_score"]) if (g and g["total_score"] is not None) else None,
            "grader_note": g["grader_note"] if g else "",
            "pages": pgs,
        }
        if not effective_blind and pid in identity_map:
            item["student_no"] = identity_map[pid]["student_no"]
            item["full_name"] = identity_map[pid]["full_name"]
        out.append(item)
    return out


def get_scanned_page_path(exam_code: str, packet_id: str, page_no: int) -> Path:
    _get_exam_row(exam_code)
    with _connect(BLIND_DB) as con:
        row = con.execute(
            "SELECT image_relpath FROM packet_pages WHERE exam_code = ? AND packet_id = ? AND page_no = ?",
            (exam_code, packet_id, int(page_no)),
        ).fetchone()
    if not row:
        raise AnonError("Taranmış sayfa görüntüsü bulunamadı.", 404)
    full = (SCANS_DIR / row["image_relpath"]).resolve()
    if not str(full).startswith(str(SCANS_DIR.resolve())) or not full.exists():
        raise AnonError("Görüntü dosyası diskte bulunamadı.", 404)
    return full


def save_packet_grade(
    exam_code: str,
    packet_id: str,
    omr_score: float | None,
    classic_score: float | None,
    grader_note: str = "",
    actor: str = "grader",
) -> dict[str, Any]:
    _get_exam_row(exam_code)
    with _connect(BLIND_DB) as con:
        exists = con.execute(
            "SELECT 1 FROM packets WHERE exam_code = ? AND packet_id = ?",
            (exam_code, packet_id),
        ).fetchone()
        if not exists:
            raise AnonError(f"Paket bulunamadı: {packet_id}", 404)

        for lbl, val in (("OMR puanı", omr_score), ("Klasik puan", classic_score)):
            if val is not None:
                if not math.isfinite(val) or val < 0.0 or val > 100.0:
                    raise AnonError(f"{lbl} 0 ile 100 arasında olmalıdır.", 400)

        if omr_score is None and classic_score is None:
            total = None
        else:
            total = round(
                (float(omr_score) if omr_score is not None else 0.0)
                + (float(classic_score) if classic_score is not None else 0.0),
                2,
            )
            if total > 100.0:
                raise AnonError(f"Toplam puan 100 değerini aşamaz (girilen toplam: {total}).", 400)

        note = (grader_note or "").strip()[:500]
        con.execute(
            """
            INSERT INTO grades (exam_code, packet_id, omr_score, classic_score, total_score, grader_note, graded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(exam_code, packet_id) DO UPDATE SET
                omr_score = excluded.omr_score,
                classic_score = excluded.classic_score,
                total_score = excluded.total_score,
                grader_note = excluded.grader_note,
                graded_at = excluded.graded_at
            """,
            (
                exam_code,
                packet_id,
                None if omr_score is None else round(float(omr_score), 2),
                None if classic_score is None else round(float(classic_score), 2),
                total,
                note,
                _now_iso(),
            ),
        )

    append_audit(exam_code, "GRADE_SAVE", actor, f"{packet_id}: toplam={total}")
    return {
        "packet_id": packet_id,
        "omr_score": None if omr_score is None else round(float(omr_score), 2),
        "classic_score": None if classic_score is None else round(float(classic_score), 2),
        "total_score": total,
        "grader_note": note,
    }


def get_reconciliation(exam_code: str) -> dict[str, Any]:
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    expected_pages = set(range(1, ex["pages_per_packet"] + 1))

    with _connect(BLIND_DB) as con:
        pkts = con.execute("SELECT packet_id, is_reserve FROM packets WHERE exam_code = ? ORDER BY seq_no ASC", (exam_code,)).fetchall()
        pg_rows = con.execute(
            "SELECT packet_id, page_no FROM packet_pages WHERE exam_code = ? ORDER BY page_no ASC",
            (exam_code,),
        ).fetchall()
        open_reviews = int(
            con.execute(
                "SELECT COUNT(*) AS c FROM reviews WHERE exam_code = ? AND status = 'OPEN'",
                (exam_code,),
            ).fetchone()["c"]
        )

    scanned_by_pkt: dict[str, list[int]] = {}
    for r in pg_rows:
        scanned_by_pkt.setdefault(r["packet_id"], []).append(int(r["page_no"]))

    with _connect(IDENTITY_DB) as icon:
        bound_set = {
            r["packet_id"]
            for r in icon.execute("SELECT packet_id FROM bindings WHERE exam_code = ?", (exam_code,)).fetchall()
        }
        omr_map = {
            r["packet_id"]: {"guess": r["guess"], "confidence": int(r["confidence"])}
            for r in icon.execute(
                "SELECT packet_id, guess, confidence FROM omr_suggestions WHERE exam_code = ?",
                (exam_code,),
            ).fetchall()
        }

    ok_complete = 0
    unused_reserve = 0
    bound_not_scanned: list[dict[str, Any]] = []
    unbound_scanned: list[dict[str, Any]] = []
    incomplete_pages: list[dict[str, Any]] = []

    for p in pkts:
        pid = p["packet_id"]
        is_res = bool(p["is_reserve"])
        is_bound = pid in bound_set
        sc = sorted(set(scanned_by_pkt.get(pid, [])))
        has_scan = len(sc) > 0
        is_complete = set(sc) >= expected_pages

        if is_bound and is_complete:
            ok_complete += 1
        elif is_bound and not has_scan:
            bound_not_scanned.append({"packet_id": pid})
        elif not is_bound and has_scan:
            unbound_scanned.append(
                {
                    "packet_id": pid,
                    "omr_suggestion": omr_map.get(pid),
                    "scanned_pages": sc,
                }
            )
        elif not is_bound and not has_scan and is_res:
            unused_reserve += 1

        if has_scan and not is_complete:
            missing = sorted(expected_pages - set(sc))
            incomplete_pages.append({"packet_id": pid, "missing_pages": missing})

    return {
        "summary": {
            "total_packets": len(pkts),
            "ok_complete": ok_complete,
            "bound_not_scanned": len(bound_not_scanned),
            "unbound_scanned": len(unbound_scanned),
            "incomplete_pages": len(incomplete_pages),
            "unused_reserve": unused_reserve,
            "open_reviews": open_reviews,
        },
        "bound_not_scanned": bound_not_scanned,
        "unbound_scanned": unbound_scanned,
        "incomplete_pages": incomplete_pages,
    }


def list_reviews(exam_code: str) -> list[dict[str, Any]]:
    _get_exam_row(exam_code)
    with _connect(BLIND_DB) as con:
        rows = con.execute(
            """
            SELECT id, issue_code, source_filename, source_page_idx, detail, status, created_at
            FROM reviews
            WHERE exam_code = ? AND status = 'OPEN'
            ORDER BY id DESC
            """,
            (exam_code,),
        ).fetchall()
    return [dict(r) for r in rows]


def resolve_review(exam_code: str, review_id: int, resolution_note: str = "", actor: str = "reviewer") -> dict[str, Any]:
    _get_exam_row(exam_code)
    note = (resolution_note or "").strip()[:300] or "Manuel olarak kapatıldı."
    with _connect(BLIND_DB) as con:
        cur = con.execute(
            "UPDATE reviews SET status = 'RESOLVED', resolution_note = ?, resolved_at = ? WHERE exam_code = ? AND id = ? AND status = 'OPEN'",
            (note, _now_iso(), exam_code, int(review_id)),
        )
        if cur.rowcount == 0:
            raise AnonError("Açık inceleme kaydı bulunamadı.", 404)
    append_audit(exam_code, "REVIEW_RESOLVE", actor, f"review#{review_id}: {note}")
    return {"id": int(review_id), "status": "RESOLVED"}


def compute_stats(exam_code: str, pass_threshold: float = DEFAULT_PASS_THRESHOLD) -> dict[str, Any]:
    _get_exam_row(exam_code)
    with _connect(BLIND_DB) as con:
        rows = con.execute(
            """
            SELECT p.booklet, g.total_score
            FROM packets p
            JOIN grades g ON g.exam_code = p.exam_code AND g.packet_id = p.packet_id
            WHERE p.exam_code = ? AND g.total_score IS NOT NULL
            """,
            (exam_code,),
        ).fetchall()

    scores = [float(r["total_score"]) for r in rows]
    n = len(scores)
    mean_v = round(statistics.mean(scores), 2) if n else 0.0
    med_v = round(statistics.median(scores), 2) if n else 0.0
    sd_v = round(statistics.stdev(scores), 2) if n >= 2 else 0.0
    pass_rate = round((sum(1 for s in scores if s >= pass_threshold) / n) * 100.0, 1) if n else 0.0

    buckets = [
        ("0–24", lambda s: s < 25),
        ("25–49", lambda s: 25 <= s < 50),
        ("50–69", lambda s: 50 <= s < 70),
        ("70–84", lambda s: 70 <= s < 85),
        ("85–100", lambda s: s >= 85),
    ]
    histogram = [{"label": lbl, "count": sum(1 for s in scores if cond(s))} for lbl, cond in buckets]

    by_booklet: dict[str, list[float]] = {}
    for r in rows:
        by_booklet.setdefault(r["booklet"], []).append(float(r["total_score"]))
    booklet_means = {k: round(statistics.mean(v), 1) for k, v in sorted(by_booklet.items())}

    return {
        "graded_count": n,
        "mean": mean_v,
        "median": med_v,
        "stdev": sd_v,
        "pass_rate": pass_rate,
        "pass_threshold": pass_threshold,
        "histogram": histogram,
        "booklet_means": booklet_means,
    }


def unblind_exam(exam_code: str, confirm_text: str, force: bool = False, actor: str = "admin") -> dict[str, Any]:
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    if (confirm_text or "").strip().upper() != "AC":
        raise AnonError("Onay kodu hatalı. Kilidi açmak için büyük harfle AC yazın.", 400)

    if ex["is_unblinded"]:
        return {"is_unblinded": True, "already_open": True}

    rec = get_reconciliation(exam_code)["summary"]
    warnings = []
    if rec["open_reviews"] > 0:
        warnings.append(f"{rec['open_reviews']} açık inceleme")
    if rec["bound_not_scanned"] > 0:
        warnings.append(f"{rec['bound_not_scanned']} kayıp riskli paket")
    if rec["incomplete_pages"] > 0:
        warnings.append(f"{rec['incomplete_pages']} eksik sayfalı paket")

    if warnings and not force:
        raise AnonError(
            "Açık uyarılar var: " + ", ".join(warnings) + ". Yine de açmak için 'zorla aç' seçeneğini işaretleyin.",
            409,
        )

    now = _now_iso()
    with _connect(BLIND_DB) as con:
        con.execute(
            "UPDATE exams SET is_unblinded = 1, unblinded_at = ? WHERE exam_code = ?",
            (now, exam_code),
        )
    append_audit(
        exam_code,
        "UNBLIND",
        actor,
        f"force={bool(force)}; uyarılar={', '.join(warnings) if warnings else 'yok'}",
    )
    return {"is_unblinded": True, "already_open": False, "unblinded_at": now}


def build_export_rows(exam_code: str, include_identity: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    if include_identity and not ex["is_unblinded"]:
        raise AnonError("Kimlik kilidi açılmadan (unblind) kimlikli çıktı alınamaz.", 403)
    packets = list_packets_for_grading(exam_code, blind=not include_identity, only_scanned=False)
    return ex, packets


def export_csv_bytes(exam_code: str, include_identity: bool = False) -> bytes:
    _, rows = build_export_rows(exam_code, include_identity=include_identity)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")

    headers = ["Paket Kodu", "Kitapçık", "Yedek", "Taranan Sayfa"]
    if include_identity:
        headers.extend(["Öğrenci No", "Ad Soyad"])
    headers.extend(["OMR Puanı", "Klasik Puan", "Toplam Puan", "Not"])
    writer.writerow(headers)

    for r in rows:
        line = [
            csv_safe(r["packet_id"]),
            csv_safe(r["booklet"]),
            "Evet" if r["is_reserve"] else "Hayır",
            r["scanned_page_count"],
        ]
        if include_identity:
            line.extend([csv_safe(r.get("student_no", "")), csv_safe(r.get("full_name", ""))])
        line.extend(
            [
                "" if r["omr_score"] is None else str(r["omr_score"]).replace(".", ","),
                "" if r["classic_score"] is None else str(r["classic_score"]).replace(".", ","),
                "" if r["total_score"] is None else str(r["total_score"]).replace(".", ","),
                csv_safe(r["grader_note"]),
            ]
        )
        writer.writerow(line)
    return buf.getvalue().encode("utf-8-sig")


def export_json_payload(exam_code: str, include_identity: bool = False) -> dict[str, Any]:
    ex, rows = build_export_rows(exam_code, include_identity=include_identity)
    return {
        "schema_version": "obis-anon-export-v1.0",
        "generated_at": _now_iso(),
        "include_identity": include_identity,
        "exam": ex,
        "stats": compute_stats(exam_code),
        "records": rows,
    }


def render_protocol_html(exam_code: str) -> str:
    ex = _row_to_exam_dict(_get_exam_row(exam_code))
    rec = get_reconciliation(exam_code)["summary"]
    st = compute_stats(exam_code)
    chain = verify_audit_chain()
    esc = html.escape
    status_txt = f"KİLİDİ AÇILDI ({esc(ex['unblinded_at'] or '')})" if ex["is_unblinded"] else "KÖR OKUMA (KİLİTLİ)"

    return f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<title>Resmi Sınav Tutanağı — {esc(ex['exam_code'])}</title>
<style>
  body {{ font-family: Arial, sans-serif; color: #111; margin: 32px; font-size: 13px; line-height: 1.5; }}
  h1 {{ font-size: 18px; margin-bottom: 4px; }}
  .sub {{ color: #444; margin-bottom: 20px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 14px 0; }}
  th, td {{ border: 1px solid #bbb; padding: 7px 10px; text-align: left; }}
  th {{ background: #f2f4f8; width: 34%; }}
  .sigs {{ display: flex; justify-content: space-between; margin-top: 56px; gap: 24px; }}
  .sig {{ flex: 1; text-align: center; border-top: 1px solid #333; padding-top: 8px; }}
  @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <button class="no-print" onclick="window.print()" style="margin-bottom:14px;padding:6px 12px;">Yazdır</button>
  <h1>OBİS Anonim Paket QR — Sınav Değerlendirme ve Mutabakat Tutanağı</h1>
  <div class="sub">Tarih: {esc(_now_iso())} | Durum: <strong>{status_txt}</strong></div>
  <table>
    <tr><th>Sınav Kodu / Dönem</th><td>{esc(ex['exam_code'])} / {esc(ex['term'])}</td></tr>
    <tr><th>Ders Adı</th><td>{esc(ex['course_name'])}</td></tr>
    <tr><th>Paket Sayfaları / Kitapçık</th><td>{ex['pages_per_packet']} sayfa | {', '.join(esc(b) for b in ex['booklets'])}</td></tr>
    <tr><th>Toplam / Tam Eşleşen Paket</th><td>{rec['total_packets']} / {rec['ok_complete']}</td></tr>
    <tr><th>Kayıp Riski (Bağlı, Taranmamış)</th><td>{rec['bound_not_scanned']}</td></tr>
    <tr><th>Eşleşmemiş Taranan / Eksik Sayfa</th><td>{rec['unbound_scanned']} / {rec['incomplete_pages']}</td></tr>
    <tr><th>Açık İnceleme Kaydı</th><td>{rec['open_reviews']}</td></tr>
    <tr><th>Puanlanan / Ortalama / Medyan</th><td>{st['graded_count']} / {st['mean']} / {st['median']}</td></tr>
    <tr><th>Std. Sapma / Geçme Oranı (&ge;{st['pass_threshold']})</th><td>{st['stdev']} / %{st['pass_rate']}</td></tr>
    <tr><th>Denetim Zinciri (SHA-256)</th><td>{'GEÇERLİ' if chain['valid'] else 'BOZUK'} | Kayıt: {chain['checked']} | Baş Hash: {esc(chain['head_hash'])}</td></tr>
  </table>
  <div class="sigs">
    <div class="sig">Ders Sorumlusu<br>İmza</div>
    <div class="sig">Gözetmen / Komisyon Üyesi<br>İmza</div>
    <div class="sig">Bölüm / MYO Onayı<br>İmza</div>
  </div>
</body>
</html>"""