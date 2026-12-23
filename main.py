import csv
import hashlib
import io
import json
import math
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core import (
    OMR_OPTIONS,
    extract_pages_from_pdf,
    generate_exam_pdf,
    read_gray_unicode_safe,
    read_omr_page,
    verify_hash,
)

from main_anon import anon_router


BASE_DIR = Path(__file__).resolve().parent
SCANS_DIR = BASE_DIR / "storage" / "scans"
STATIC_DIR = BASE_DIR / "static"

SCANS_DIR.mkdir(parents=True, exist_ok=True)

BookletType = Literal["K", "A", "B", "C", "D"]
ExamKind = Literal["CLASSIC", "TEST", "MIXED"]
ChoiceType = Literal["A", "B", "C", "D", "E"]
ObjectionDecision = Literal["APPROVED", "REJECTED"]
MAX_CSV_BYTES = 1_048_576  # 1 MB
MAX_CSV_ROWS = 1000
DEMO_PASS_THRESHOLD = 50.0

# Veritabansız bellek içi (in-memory) demo durumu
STUDENTS: dict[str, dict] = {}
EXAMS: dict[str, dict] = {}
BATCHES: list[dict] = []
PAPERS: dict[int, dict] = {}
PAGES: dict[int, dict] = {}
OBJECTIONS: list[dict] = []
SYNC_LOGS: list[dict] = []
COUNTERS = {"batch": 0, "paper": 0, "page": 0, "objection": 0, "sync": 0}


def to_decimal(val: object) -> Decimal:
    try:
        d = Decimal(str(val).strip().replace(",", "."))
    except (InvalidOperation, ValueError, AttributeError):
        raise ValueError("Geçersiz sayısal değer.")
    if not d.is_finite():
        raise ValueError("Sayı sonlu olmalıdır.")
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_tr_decimal(val: float | int | None) -> str:
    if val is None:
        return ""
    d = Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def csv_safe(val: object) -> str:
    s = "" if val is None else str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def default_question_weights(q_count: int) -> list[float]:
    if q_count < 1 or q_count > 100:
        raise ValueError("Soru sayısı 1 ile 100 arasında olmalıdır.")
    base, rem = divmod(100, q_count)
    return [float(base + (1 if i < rem else 0)) for i in range(q_count)]


def validate_weights(weights: list[float] | None, q_count: int) -> list[float]:
    if not weights:
        return default_question_weights(q_count)
    if len(weights) != q_count:
        raise HTTPException(
            status_code=400,
            detail=f"Girilen ağırlık sayısı ({len(weights)}) soru sayısıyla ({q_count}) eşleşmiyor.",
        )
    dec_list: list[Decimal] = []
    for idx, w in enumerate(weights, start=1):
        try:
            d = to_decimal(w)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Soru {idx} ağırlığı geçersiz.")
        if d <= Decimal("0.00") or d > Decimal("100.00"):
            raise HTTPException(
                status_code=400,
                detail=f"Soru {idx} ağırlığı 0'dan büyük ve en fazla 100 olmalıdır.",
            )
        dec_list.append(d)

    total = sum(dec_list, Decimal("0.00"))
    if total != Decimal("100.00"):
        raise HTTPException(
            status_code=400,
            detail=f"Soru puan ağırlıkları toplamı tam 100 olmalıdır (girilen toplam: {format_tr_decimal(float(total))}).",
        )
    return [float(d) for d in dec_list]


def build_exam_plan(
    exam_type: ExamKind,
    total_pages: int,
    q_count: int,
    test_page_count: int = 1,
    test_question_count: int | None = None,
) -> tuple[list[str], list[int], list[str]]:
    if exam_type == "CLASSIC":
        page_types = ["CLASSIC"] * total_pages
        per_page = max(1, math.ceil(q_count / total_pages))
        q_pages = [min(total_pages, (i // per_page) + 1) for i in range(q_count)]
        q_types = ["CLASSIC"] * q_count
        return page_types, q_pages, q_types

    if exam_type == "TEST":
        if q_count > total_pages * 24:
            raise HTTPException(
                status_code=400,
                detail="Optik (OMR) sayfa başına en fazla 24 soru desteklenir.",
            )
        page_types = ["TEST"] * total_pages
        per_page = max(1, math.ceil(q_count / total_pages))
        q_pages = [min(total_pages, (i // per_page) + 1) for i in range(q_count)]
        q_types = ["TEST"] * q_count
        return page_types, q_pages, q_types

    # MIXED (Karma Sınav)
    if total_pages < 2:
        raise HTTPException(
            status_code=400,
            detail="Karma sınav (TEST + KLASİK) için en az 2 sayfa gerekir.",
        )
    if not (1 <= test_page_count < total_pages):
        raise HTTPException(
            status_code=400,
            detail=f"Test sayfa sayısı 1 ile {total_pages - 1} arasında olmalıdır.",
        )
    classic_page_count = total_pages - test_page_count
    page_types = ["TEST"] * test_page_count + ["CLASSIC"] * classic_page_count

    if test_question_count is None:
        test_question_count = max(
            1, min(q_count - 1, round(q_count * (test_page_count / total_pages)))
        )
    if not (1 <= test_question_count < q_count):
        raise HTTPException(
            status_code=400,
            detail="Karma sınavda en az 1 Test ve en az 1 Klasik soru olmalıdır.",
        )
    if test_question_count > test_page_count * 24:
        raise HTTPException(
            status_code=400,
            detail="Test sayfaları için sayfa başına en fazla 24 soru sığar.",
        )

    classic_q_count = q_count - test_question_count
    t_per_page = max(1, math.ceil(test_question_count / test_page_count))
    c_per_page = max(1, math.ceil(classic_q_count / classic_page_count))

    q_pages: list[int] = []
    q_types: list[str] = []
    for i in range(test_question_count):
        q_pages.append(min(test_page_count, (i // t_per_page) + 1))
        q_types.append("TEST")
    for i in range(classic_q_count):
        q_pages.append(test_page_count + min(classic_page_count, (i // c_per_page) + 1))
        q_types.append("CLASSIC")
    return page_types, q_pages, q_types


def default_answer_key(q_types: list[str]) -> dict[str, str]:
    key: dict[str, str] = {}
    for idx, qt in enumerate(q_types):
        if qt == "TEST":
            key[str(idx + 1)] = OMR_OPTIONS[(idx * 2) % 5]
    return key


def shift_answer_key(base_key: dict[str, str], shift: int) -> dict[str, str]:
    shifted: dict[str, str] = {}
    for q_key, opt in base_key.items():
        if opt in OMR_OPTIONS:
            idx = OMR_OPTIONS.index(opt)
            shifted[q_key] = OMR_OPTIONS[(idx + shift) % len(OMR_OPTIONS)]
        else:
            shifted[q_key] = opt
    return shifted


def default_booklet_answer_keys(base_key: dict[str, str]) -> dict[str, dict[str, str]]:
    if not base_key:
        return {}
    return {
        "A": dict(base_key),
        "B": shift_answer_key(base_key, 1),
        "C": shift_answer_key(base_key, 2),
        "D": shift_answer_key(base_key, 3),
    }


def get_exam_answer_key(exam: dict, booklet: str | None = None) -> dict[str, str]:
    b_keys = exam.get("booklet_answer_keys") or {}
    if booklet and booklet in b_keys and b_keys[booklet]:
        return b_keys[booklet]
    if "A" in b_keys and b_keys["A"]:
        return b_keys["A"]
    return exam.get("answer_key", {})


def exam_has_distinct_booklet_keys(exam: dict) -> bool:
    b_keys = exam.get("booklet_answer_keys") or {}
    if len(b_keys) < 2:
        return False
    first = None
    for b in ("A", "B", "C", "D"):
        if b in b_keys and b_keys[b]:
            if first is None:
                first = b_keys[b]
            elif b_keys[b] != first:
                return True
    return False


def _pearson_r(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    vx = sum(a * a for a in dx)
    vy = sum(b * b for b in dy)
    if vx <= 1e-12 or vy <= 1e-12:
        return None
    r = sum(a * b for a, b in zip(dx, dy)) / math.sqrt(vx * vy)
    return round(max(-1.0, min(1.0, r)), 2)


def _difficulty_label(p: float | None) -> str:
    if p is None:
        return "Hesaplanamadı"
    if p >= 0.80:
        return "Çok Kolay"
    if p >= 0.60:
        return "Kolay"
    if p >= 0.40:
        return "Orta (İdeal)"
    if p >= 0.20:
        return "Zor"
    return "Çok Zor"


def _discrimination_label(r: float | None) -> str:
    if r is None:
        return "Yetersiz veri"
    if r >= 0.40:
        return "Çok İyi"
    if r >= 0.30:
        return "İyi"
    if r >= 0.20:
        return "Geliştir"
    if r >= 0.00:
        return "Zayıf"
    return "Ters (İncele)"


def recompute_paper_scores(paper: dict, exam: dict) -> None:
    weights = exam["question_weights"]
    q_types = exam["question_types"]
    answer_key = get_exam_answer_key(exam, paper.get("booklet"))
    omr_results = paper.setdefault("omr_results", {})
    manual_scores = paper.setdefault("manual_scores", {})
    paper.setdefault("manual_notes", {})

    combined: dict[str, float] = {}
    omr_total = Decimal("0.00")
    classic_total = Decimal("0.00")
    has_omr_graded = False
    has_classic_graded = False
    omr_issue_count = 0

    for idx, qt in enumerate(q_types):
        q_key = str(idx + 1)
        max_dec = to_decimal(weights[idx])

        if qt == "TEST":
            rec = omr_results.get(q_key)
            if not rec:
                continue
            raw_marked = rec.get("marked")
            rec["max"] = float(max_dec)
            correct = answer_key.get(q_key)
            rec["correct_answer"] = correct
            rec["booklet"] = paper.get("booklet")

            if rec.get("raw_status") == "MULTIPLE" and not rec.get("manual_override"):
                rec["status"] = "MULTIPLE"
                rec["earned"] = 0.0
                omr_issue_count += 1
                combined[q_key] = 0.0
                has_omr_graded = True
            elif not raw_marked:
                rec["status"] = "BLANK"
                rec["earned"] = 0.0
                combined[q_key] = 0.0
                has_omr_graded = True
            elif not correct:
                rec["status"] = "UNKEYED"
                rec["earned"] = None
            elif raw_marked == correct:
                rec["status"] = "OK"
                rec["earned"] = float(max_dec)
                combined[q_key] = float(max_dec)
                omr_total += max_dec
                has_omr_graded = True
            else:
                rec["status"] = "WRONG"
                rec["earned"] = 0.0
                combined[q_key] = 0.0
                has_omr_graded = True
        else:
            if q_key in manual_scores:
                val_dec = min(max_dec, max(Decimal("0.00"), to_decimal(manual_scores[q_key])))
                combined[q_key] = float(val_dec)
                classic_total += val_dec
                has_classic_graded = True

    paper["scores"] = combined
    paper["omr_score"] = float(omr_total) if has_omr_graded else None
    paper["classic_score"] = float(classic_total) if has_classic_graded else None
    paper["omr_issue_count"] = omr_issue_count
    if has_omr_graded or has_classic_graded:
        paper["total_score"] = float(min(Decimal("100.00"), omr_total + classic_total))
    else:
        paper["total_score"] = None


def seed_demo_data() -> None:
    STUDENTS.clear()
    EXAMS.clear()
    BATCHES.clear()
    PAPERS.clear()
    PAGES.clear()
    OBJECTIONS.clear()
    SYNC_LOGS.clear()
    COUNTERS["batch"] = 0
    COUNTERS["paper"] = 0
    COUNTERS["page"] = 0
    COUNTERS["objection"] = 0
    COUNTERS["sync"] = 0

    for webp in SCANS_DIR.glob("*.webp"):
        try:
            webp.unlink()
        except OSError:
            pass

    demo_students = [
        ("2026001", "Ahmet Yılmaz", "Kurumsal Bilişim Uzmanlığı"),
        ("2026002", "Zeynep Demir", "Kurumsal Bilişim Uzmanlığı"),
        ("2026003", "Mehmet Kaya", "Kurumsal Bilişim Uzmanlığı"),
        ("2026004", "Elif Şahin", "Kurumsal Bilişim Uzmanlığı"),
        ("2026005", "Deniz Arslan", "Kurumsal Bilişim Uzmanlığı"),
        ("2026006", "Buse Aydın", "Kurumsal Bilişim Uzmanlığı"),
        ("2026007", "Emre Çelik", "Kurumsal Bilişim Uzmanlığı"),
        ("2026008", "Selin Koç", "Kurumsal Bilişim Uzmanlığı"),
        ("2026009", "Kerem Yıldız", "Kurumsal Bilişim Uzmanlığı"),
        ("2026010", "Melis Öztürk", "Kurumsal Bilişim Uzmanlığı"),
        ("2026011", "Burak Aksoy", "Kurumsal Bilişim Uzmanlığı"),
        ("2026012", "Ece Korkmaz", "Kurumsal Bilişim Uzmanlığı"),
        ("2026013", "Yusuf Erdoğan", "Kurumsal Bilişim Uzmanlığı"),
        ("2026014", "İrem Özdemir", "Kurumsal Bilişim Uzmanlığı"),
        ("2026015", "Caner Polat", "Kurumsal Bilişim Uzmanlığı"),
        ("2026016", "Nazlı Yavuz", "Kurumsal Bilişim Uzmanlığı"),
        ("2026017", "Furkan Şimşek", "Kurumsal Bilişim Uzmanlığı"),
        ("2026018", "Sude Kara", "Kurumsal Bilişim Uzmanlığı"),
        ("2026019", "Mert Can Tekin", "Kurumsal Bilişim Uzmanlığı"),
        ("2026020", "Yağmur Doğan", "Kurumsal Bilişim Uzmanlığı"),
        ("2026021", "Onur Kılıç", "Kurumsal Bilişim Uzmanlığı"),
        ("2026022", "Damla Aslan", "Kurumsal Bilişim Uzmanlığı"),
        ("2026023", "Batuhan Güneş", "Kurumsal Bilişim Uzmanlığı"),
        ("2026024", "Cansu Bulut", "Kurumsal Bilişim Uzmanlığı"),
        ("2026025", "Emirhan Kurt", "Kurumsal Bilişim Uzmanlığı"),
        ("2026026", "Eylül Aktaş", "Kurumsal Bilişim Uzmanlığı"),
        ("2026027", "Arda Keskin", "Kurumsal Bilişim Uzmanlığı"),
        ("2026028", "Beyza Çetin", "Kurumsal Bilişim Uzmanlığı"),
        ("2026029", "Tarık Koçak", "Kurumsal Bilişim Uzmanlığı"),
        ("2026030", "Aslıhan Özkan", "Kurumsal Bilişim Uzmanlığı"),
    ]
    for s_no, name, dept in demo_students:
        STUDENTS[s_no] = {"student_no": s_no, "full_name": name, "department": dept}

    now = datetime.now().isoformat(timespec="seconds")

    # 1) Klasik Vize
    EXAMS["2026G-KBU101-V"] = {
        "exam_id": "2026G-KBU101-V",
        "course_name": "Bilgi Teknolojileri Temelleri — Klasik Vize",
        "exam_type": "CLASSIC",
        "total_pages": 2,
        "page_types": ["CLASSIC", "CLASSIC"],
        "question_weights": [25.0, 25.0, 25.0, 25.0],
        "question_pages": [1, 1, 2, 2],
        "question_types": ["CLASSIC", "CLASSIC", "CLASSIC", "CLASSIC"],
        "answer_key": {},
        "booklet_answer_keys": {},
        "created_at": now,
    }

    # 2) Karma Sınav (Sayfa 1: 5 Test x 10p = 50p, Sayfa 2: 2 Klasik x 25p = 50p)
    EXAMS["2026G-KBU102-K"] = {
        "exam_id": "2026G-KBU102-K",
        "course_name": "Algoritma ve Programlama — Karma Sınav",
        "exam_type": "MIXED",
        "total_pages": 2,
        "page_types": ["TEST", "CLASSIC"],
        "question_weights": [10.0, 10.0, 10.0, 10.0, 10.0, 25.0, 25.0],
        "question_pages": [1, 1, 1, 1, 1, 2, 2],
        "question_types": ["TEST", "TEST", "TEST", "TEST", "TEST", "CLASSIC", "CLASSIC"],
        "answer_key": {"1": "A", "2": "C", "3": "E", "4": "B", "5": "D"},
        "booklet_answer_keys": default_booklet_answer_keys(
            {"1": "A", "2": "C", "3": "E", "4": "B", "5": "D"}
        ),
        "created_at": now,
    }

    # 3) Test (OMR) Deneme (5 soru x 20p = 100p)
    EXAMS["2026G-KBU103-T"] = {
        "exam_id": "2026G-KBU103-T",
        "course_name": "Ağ Temelleri — Optik Test (OMR)",
        "exam_type": "TEST",
        "total_pages": 1,
        "page_types": ["TEST"],
        "question_weights": [20.0, 20.0, 20.0, 20.0, 20.0],
        "question_pages": [1, 1, 1, 1, 1],
        "question_types": ["TEST", "TEST", "TEST", "TEST", "TEST"],
        "answer_key": {"1": "B", "2": "D", "3": "A", "4": "C", "5": "E"},
        "booklet_answer_keys": default_booklet_answer_keys(
            {"1": "B", "2": "D", "3": "A", "4": "C", "5": "E"}
        ),
        "created_at": now,
    }


def get_or_create_paper(exam_id: str, student_no: str, booklet: str) -> dict:
    for p in PAPERS.values():
        if p["exam_id"] == exam_id and p["student_no"] == student_no:
            return p
    COUNTERS["paper"] += 1
    pid = COUNTERS["paper"]
    paper = {
        "paper_id": pid,
        "exam_id": exam_id,
        "student_no": student_no,
        "booklet": booklet,
        "status": "INCOMPLETE",
        "scores": {},
        "manual_scores": {},
        "manual_notes": {},
        "omr_results": {},
        "omr_score": None,
        "classic_score": None,
        "omr_issue_count": 0,
        "total_score": None,
    }
    PAPERS[pid] = paper
    return paper


def has_duplicate_page(paper_id: int, page_num: int) -> bool:
    return any(
        pg["paper_id"] == paper_id
        and pg["page_num"] == page_num
        and pg["status"] in ("MATCHED", "MANUAL_MATCHED")
        for pg in PAGES.values()
    )


def refresh_paper_status(paper_id: int) -> None:
    paper = PAPERS.get(paper_id)
    if not paper:
        return
    exam = EXAMS[paper["exam_id"]]
    matched_nums = {
        pg["page_num"]
        for pg in PAGES.values()
        if pg["paper_id"] == paper_id
        and pg["status"] in ("MATCHED", "MANUAL_MATCHED")
        and pg["page_num"] is not None
    }
    paper["status"] = "COMPLETE" if len(matched_nums) >= exam["total_pages"] else "INCOMPLETE"


def _page_test_questions(exam: dict, page_num: int) -> list[int]:
    return [
        i + 1
        for i, (qp, qt) in enumerate(zip(exam["question_pages"], exam["question_types"]))
        if qp == page_num and qt == "TEST"
    ]


def get_system_status() -> dict:
    files = list(SCANS_DIR.glob("*.webp")) if SCANS_DIR.exists() else []
    referenced = {pg["image_filename"] for pg in PAGES.values() if pg.get("image_filename")}
    orphans = [f for f in files if f.name not in referenced]
    total_bytes = sum(f.stat().st_size for f in files if f.exists())
    orphan_bytes = sum(f.stat().st_size for f in orphans if f.exists())
    return {
        "storage_mode": "RAM + Yerel Disk (On-Premise Demo)",
        "external_network_calls": 0,
        "webp_file_count": len(files),
        "webp_total_kb": round(total_bytes / 1024.0, 1),
        "orphan_count": len(orphans),
        "orphan_kb": round(orphan_bytes / 1024.0, 1),
        "active_students": len(STUDENTS),
        "active_papers": len(PAPERS),
        "pending_objections_total": sum(1 for o in OBJECTIONS if o["status"] == "PENDING"),
    }


def build_analytics(exam: dict, papers: list[dict]) -> dict:
    graded = [p for p in papers if p["total_score"] is not None]
    scores = sorted(float(p["total_score"]) for p in graded)
    n = len(scores)

    if n == 0:
        avg_score = None
        median_score = None
        std_dev = None
        min_score = None
        max_score = None
        pass_rate = None
        relative_bands = {
            "available": False,
            "low_cut": None,
            "high_cut": None,
            "below_count": 0,
            "middle_count": 0,
            "above_count": 0,
        }
    else:
        raw_mean = sum(scores) / n
        avg_score = round(raw_mean, 2)
        if n % 2 == 1:
            median_score = round(scores[n // 2], 2)
        else:
            median_score = round((scores[n // 2 - 1] + scores[n // 2]) / 2.0, 2)
        if n >= 2:
            sample_var = sum((s - raw_mean) ** 2 for s in scores) / (n - 1)
            std_dev = round(math.sqrt(sample_var), 2)
        else:
            std_dev = 0.0
        min_score = round(scores[0], 2)
        max_score = round(scores[-1], 2)
        pass_count = sum(1 for s in scores if s >= DEMO_PASS_THRESHOLD)
        pass_rate = round((pass_count / n) * 100.0, 1)
        if n >= 2 and std_dev > 0:
            low_cut = round(max(0.0, raw_mean - std_dev), 2)
            high_cut = round(min(100.0, raw_mean + std_dev), 2)
            relative_bands = {
                "available": True,
                "low_cut": low_cut,
                "high_cut": high_cut,
                "below_count": sum(1 for s in scores if s < low_cut),
                "middle_count": sum(1 for s in scores if low_cut <= s <= high_cut),
                "above_count": sum(1 for s in scores if s > high_cut),
            }
        else:
            relative_bands = {
                "available": False,
                "low_cut": None,
                "high_cut": None,
                "below_count": 0,
                "middle_count": 0,
                "above_count": 0,
            }

    bucket_defs = [
        ("0–24", lambda s: s < 25),
        ("25–49", lambda s: 25 <= s < 50),
        ("50–69", lambda s: 50 <= s < 70),
        ("70–84", lambda s: 70 <= s < 85),
        ("85–100", lambda s: s >= 85),
    ]
    distribution = []
    for label, cond in bucket_defs:
        cnt = sum(1 for s in scores if cond(s))
        pct = round((cnt / n) * 100.0, 1) if n else 0.0
        distribution.append({"label": label, "count": cnt, "percent": pct})

    q_stats = []
    for idx, (max_w, qt) in enumerate(zip(exam["question_weights"], exam["question_types"])):
        q_num = idx + 1
        q_key = str(q_num)
        q_vals = [float(p["scores"][q_key]) for p in papers if q_key in p["scores"]]
        q_graded = len(q_vals)
        raw_q_avg = (sum(q_vals) / q_graded) if q_graded else None
        q_avg = round(raw_q_avg, 2) if raw_q_avg is not None else None
        q_pct = round((raw_q_avg / float(max_w)) * 100.0, 1) if (raw_q_avg is not None and max_w > 0) else None
        difficulty_p = round(raw_q_avg / float(max_w), 2) if (raw_q_avg is not None and max_w > 0) else None

        # Düzeltilmiş madde-toplam korelasyonu (soru puanı vs diğer soruların toplamı)
        item_xs: list[float] = []
        rest_ys: list[float] = []
        for p in papers:
            if q_key in p["scores"] and p["total_score"] is not None:
                iv = float(p["scores"][q_key])
                rv = float(p["total_score"]) - iv
                item_xs.append(iv)
                rest_ys.append(rv)
        disc_r = _pearson_r(item_xs, rest_ys)

        item = {
            "q_num": q_num,
            "q_type": qt,
            "max_points": float(max_w),
            "graded_count": q_graded,
            "avg_score": q_avg,
            "success_pct": q_pct,
            "difficulty_p": difficulty_p,
            "difficulty_label": _difficulty_label(difficulty_p),
            "discrimination_r": disc_r,
            "discrimination_label": _discrimination_label(disc_r),
        }

        if qt == "TEST":
            opt_counts = {opt: 0 for opt in OMR_OPTIONS}
            correct_count = 0
            wrong_count = 0
            blank_count = 0
            multiple_count = 0
            for p in papers:
                rec = p.get("omr_results", {}).get(q_key)
                if not rec:
                    continue
                if rec.get("raw_status") == "MULTIPLE" and not rec.get("manual_override"):
                    multiple_count += 1
                elif not rec.get("marked"):
                    blank_count += 1
                else:
                    mk = rec["marked"]
                    if mk in opt_counts:
                        opt_counts[mk] += 1
                    if rec.get("status") == "OK":
                        correct_count += 1
                    elif rec.get("status") == "WRONG":
                        wrong_count += 1
            b_keys = exam.get("booklet_answer_keys") or {}
            per_booklet = {
                b: b_keys[b].get(q_key)
                for b in ("A", "B", "C", "D")
                if b in b_keys and b_keys[b].get(q_key)
            }
            if not per_booklet and exam.get("answer_key", {}).get(q_key):
                per_booklet = {"A": exam["answer_key"][q_key]}
            distinct_vals = set(per_booklet.values())
            item.update(
                {
                    "correct_answer": per_booklet.get("A") or exam.get("answer_key", {}).get(q_key),
                    "booklet_keys": per_booklet,
                    "keys_differ_by_booklet": len(distinct_vals) > 1,
                    "correct_count": correct_count,
                    "wrong_count": wrong_count,
                    "blank_count": blank_count,
                    "multiple_count": multiple_count,
                    "option_counts": opt_counts,
                }
            )
        q_stats.append(item)

    low_sample_warning = bool(0 < n < 10)
    return {
        "total_papers": len(papers),
        "graded_count": n,
        "pass_threshold": DEMO_PASS_THRESHOLD,
        "avg_score": avg_score,
        "median_score": median_score,
        "std_dev": std_dev,
        "std_dev_label": "Örneklem (n-1)" if n >= 2 else ("Tek kayıt" if n == 1 else "—"),
        "min_score": min_score,
        "max_score": max_score,
        "pass_rate": pass_rate,
        "low_sample_warning": low_sample_warning,
        "low_sample_note": (
            f"Düşük örneklem (n={n} < 10): standart sapma ve ayırt edicilik (r) yalnızca ön fikir verir."
            if low_sample_warning
            else None
        ),
        "relative_bands": relative_bands,
        "distinct_booklet_keys": exam_has_distinct_booklet_keys(exam),
        "distribution": distribution,
        "questions": q_stats,
    }


def build_obis_preview(exam: dict, papers: list[dict], needs_review: list[dict], exam_objections: list[dict]) -> dict:
    exam_id = exam["exam_id"]
    incomplete_count = sum(1 for p in papers if p["status"] != "COMPLETE")
    ungraded_count = sum(1 for p in papers if p["total_score"] is None)
    omr_issues = sum(int(p.get("omr_issue_count") or 0) for p in papers)
    pending_obj = sum(1 for o in exam_objections if o["status"] == "PENDING")

    pending_obj_by_paper = {
        o["paper_id"] for o in exam_objections if o["status"] == "PENDING"
    }

    checks = [
        {
            "key": "has_papers",
            "label": "Aktarılacak eşleşmiş sınav kağıdı var",
            "status": "ok" if papers else "blocker",
            "detail": f"{len(papers)} öğrenci kağıdı hazır." if papers else "Henüz tarama çalıştırılmadı.",
        },
        {
            "key": "incomplete",
            "label": "Tüm kağıtların sayfa bütünlüğü tam",
            "status": "ok" if incomplete_count == 0 and papers else ("warn" if papers else "warn"),
            "detail": "Eksik sayfa yok." if incomplete_count == 0 else f"{incomplete_count} kağıtta eksik sayfa var.",
        },
        {
            "key": "review_queue",
            "label": "Kontrol Bekleyenler havuzu temiz",
            "status": "ok" if not needs_review else "warn",
            "detail": "Bekleyen sorunlu sayfa yok." if not needs_review else f"{len(needs_review)} sayfa elle inceleme bekliyor.",
        },
        {
            "key": "omr_issues",
            "label": "Çift işaretli OMR şıkkı kalmadı",
            "status": "ok" if omr_issues == 0 else "warn",
            "detail": "Sorunlu OMR işareti yok." if omr_issues == 0 else f"{omr_issues} soruda çift işaretleme düzeltilmedi.",
        },
        {
            "key": "graded",
            "label": "Tüm kağıtların puanı hesaplandı",
            "status": "ok" if (papers and ungraded_count == 0) else "warn",
            "detail": "Puanlanmamış kağıt yok." if (papers and ungraded_count == 0) else (
                f"{ungraded_count} kağıtta henüz puan yok." if papers else "Puanlama verisi bekleniyor."
            ),
        },
        {
            "key": "objections",
            "label": "Açık öğrenci itirazı bulunmuyor",
            "status": "ok" if pending_obj == 0 else "warn",
            "detail": "Bekleyen itiraz yok." if pending_obj == 0 else f"{pending_obj} adet açık itiraz sonuçlanmadı.",
        },
    ]

    records = []
    for p in papers:
        manual_match_used = any(pg["status"] == "MANUAL_MATCHED" for pg in p["pages"])
        omr_override_used = any(
            bool(rec.get("manual_override")) for rec in p.get("omr_results", {}).values()
        )
        records.append(
            {
                "student_no": p["student_no"],
                "full_name": p["full_name"],
                "booklet": p["booklet"],
                "paper_status": p["status"],
                "omr_score": p["omr_score"],
                "classic_score": p["classic_score"],
                "total_score": p["total_score"],
                "question_scores": p["scores"],
                "question_notes": p.get("manual_notes", {}),
                "audit_flags": {
                    "manual_match_used": manual_match_used,
                    "omr_override_used": omr_override_used,
                    "has_manual_notes": bool(p.get("manual_notes")),
                    "has_pending_objection": p["paper_id"] in pending_obj_by_paper,
                },
            }
        )

    payload = {
        "schema_version": "obis-adapter-mock-v1.1",
        "distinct_booklet_keys": exam_has_distinct_booklet_keys(exam),
        "simulated": True,
        "target_endpoint": "POST https://obis.kurum.edu.tr/api/v2/exams/grades/batch [MOCK]",
        "on_premise_source": "local-scan-node-01",
        "exam_id": exam_id,
        "course_name": exam["course_name"],
        "exam_type": exam["exam_type"],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "record_count": len(records),
        "records": records,
    }

    exam_logs = [log for log in SYNC_LOGS if log["exam_id"] == exam_id]
    exam_logs.sort(key=lambda x: x["created_at"], reverse=True)
    return {
        "checks": checks,
        "warning_count": sum(1 for c in checks if c["status"] == "warn"),
        "blocker_count": sum(1 for c in checks if c["status"] == "blocker"),
        "payload": payload,
        "sync_logs": exam_logs[:10],
    }


def process_scan_pdf_bytes(
    exam_id: str,
    pdf_bytes: bytes,
    filename: str,
    skip_blank_pages: bool = True,
) -> dict:
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")

    COUNTERS["batch"] += 1
    batch_id = COUNTERS["batch"]
    extracted, metrics = extract_pages_from_pdf(
        pdf_bytes, SCANS_DIR, batch_id, dpi=180, skip_blank_pages=skip_blank_pages
    )

    matched_count = 0
    review_count = 0
    blank_count = 0
    omr_read_pages = 0
    last_matched_front: tuple[str, int] | None = None

    for item in extracted:
        upright = item.pop("upright", None)
        raw_qr = item["raw_qr"]
        reason = None
        paper_id = None
        page_num = None
        page_type = None
        status = "NEEDS_REVIEW"
        hint_student = None
        hint_text = None

        if item["is_blank"]:
            status = "BLANK_SKIPPED"
            reason = f"Boş arka sayfa otomatik atlandı (mürekkep: %{format_tr_decimal(item['ink_percent'])})"
            if last_matched_front:
                hint_student = last_matched_front[0]
                hint_text = f"{hint_student} — Sayfa {last_matched_front[1]} arka yüzü"
            last_matched_front = None
        elif not raw_qr:
            reason = "QR kod okunamadı veya sayfada yok"
            if last_matched_front:
                hint_student = last_matched_front[0]
                hint_text = f"Ön yüz önerisi: {hint_student} (Sayfa {last_matched_front[1]} arka yüzü)"
            last_matched_front = None
        else:
            last_matched_front = None
            try:
                data = json.loads(raw_qr)
                q_exam = str(data["e"])
                q_student = str(data["s"])
                q_booklet = str(data["b"])
                q_page = str(data["p"])
                q_hash = str(data["h"])
                q_type_code = str(data.get("t", ""))

                page_part = int(q_page.split("/")[0])
                if not (1 <= page_part <= exam["total_pages"]):
                    reason = f"Geçersiz sayfa numarası: {q_page}"
                elif q_exam != exam_id:
                    reason = f"Farklı sınavın QR kodu: {q_exam}"
                elif not verify_hash(q_exam, q_student, q_booklet, q_page, q_hash, q_type_code):
                    reason = "QR imza doğrulaması başarısız (bozuk veya sahte kod)"
                elif q_student not in STUDENTS:
                    reason = f"Öğrenci demo listesinde yok: {q_student}"
                else:
                    paper = get_or_create_paper(exam_id, q_student, q_booklet)
                    if has_duplicate_page(paper["paper_id"], page_part):
                        reason = f"Çift sayfa şüphesi: {q_student} için Sayfa {page_part} zaten kayıtlı"
                    else:
                        paper_id = paper["paper_id"]
                        page_num = page_part
                        if q_type_code == "T":
                            page_type = "TEST"
                        elif q_type_code == "C":
                            page_type = "CLASSIC"
                        else:
                            page_type = exam["page_types"][page_part - 1]
                        status = "MATCHED"
                        last_matched_front = (q_student, page_part)

                        if page_type == "TEST" and upright is not None:
                            t_qs = _page_test_questions(exam, page_part)
                            if t_qs:
                                omr_data = read_omr_page(upright, t_qs)
                                paper["omr_results"].update(omr_data)
                                omr_read_pages += 1
                                recompute_paper_scores(paper, exam)
            except (json.JSONDecodeError, KeyError, ValueError, TypeError):
                reason = "QR veri formatı geçersiz"

        COUNTERS["page"] += 1
        page_id = COUNTERS["page"]
        PAGES[page_id] = {
            "page_id": page_id,
            "batch_id": batch_id,
            "exam_id": exam_id,
            "paper_id": paper_id,
            "batch_page": item["batch_page"],
            "page_num": page_num,
            "page_type": page_type,
            "image_filename": item["image_filename"],
            "status": status,
            "reason": reason,
            "raw_qr": raw_qr,
            "decode_method": item["decode_method"],
            "rotation_deg": item["rotation_deg"],
            "enhanced_used": item["enhanced_used"],
            "ink_percent": item["ink_percent"],
            "decode_ms": item["decode_ms"],
            "hint_student_no": hint_student,
            "hint_text": hint_text,
        }

        if status == "MATCHED" and paper_id is not None:
            matched_count += 1
            refresh_paper_status(paper_id)
        elif status == "BLANK_SKIPPED":
            blank_count += 1
        else:
            review_count += 1

    batch = {
        "batch_id": batch_id,
        "exam_id": exam_id,
        "filename": filename,
        "total_pages": len(extracted),
        "matched_count": matched_count,
        "review_count": review_count,
        "blank_count": blank_count,
        "omr_read_pages": omr_read_pages,
        "uploaded_at": datetime.now().isoformat(timespec="seconds"),
        **metrics,
    }
    BATCHES.append(batch)
    return batch


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed_demo_data()
    yield


app = FastAPI(title="OBİS Sınav Tarama — v0.4.0 Akademik Prototip", lifespan=lifespan)
app.include_router(anon_router)
app.mount("/scans", StaticFiles(directory=SCANS_DIR), name="scans")


class StudentCreate(BaseModel):
    student_no: str = Field(min_length=3, max_length=20)
    full_name: str = Field(min_length=2, max_length=100)
    department: str = Field(default="Kurumsal Bilişim Uzmanlığı", max_length=100)


class ExamCreate(BaseModel):
    exam_id: str = Field(min_length=3, max_length=40)
    course_name: str = Field(min_length=3, max_length=150)
    exam_type: ExamKind
    total_pages: int = Field(ge=1, le=20)
    question_count: int = Field(default=4, ge=1, le=50)
    test_page_count: int = Field(default=1, ge=1, le=19)
    test_question_count: int | None = Field(default=None, ge=1, le=49)
    question_weights: list[float] | None = None


class WeightsUpdateRequest(BaseModel):
    question_weights: list[float]


class AnswerKeyUpdateRequest(BaseModel):
    answer_key: dict[str, ChoiceType]
    booklet: Literal["A", "B", "C", "D"] | None = None


class ManualAssignRequest(BaseModel):
    student_no: str
    booklet: BookletType = "K"
    page_num: int = Field(ge=1, le=20)


class DemoScoresRequest(BaseModel):
    scores: dict[str, float]
    notes: dict[str, str] | None = None


class OmrOverrideRequest(BaseModel):
    question_num: int = Field(ge=1, le=50)
    choice: Literal["A", "B", "C", "D", "E", "BLANK"]


class ObjectionCreateRequest(BaseModel):
    question_num: int = Field(ge=1, le=50)
    message: str = Field(min_length=3, max_length=500)


class ObjectionResolveRequest(BaseModel):
    decision: ObjectionDecision
    resolution_note: str = Field(default="", max_length=300)


@app.get("/")
def serve_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/reset")
def reset_demo():
    seed_demo_data()
    return {"ok": True, "message": "Demo verileri sıfırlandı."}


@app.get("/api/system/status")
def system_status():
    return get_system_status()


@app.post("/api/system/cleanup-orphans")
def cleanup_orphan_scans():
    """Aktif sayfalarda referansı olmayan geçici .webp dosyalarını diskten temizler."""
    if not SCANS_DIR.exists():
        return {"ok": True, "deleted_count": 0, "freed_kb": 0.0, "system_status": get_system_status()}
    referenced = {pg["image_filename"] for pg in PAGES.values() if pg.get("image_filename")}
    deleted_count = 0
    freed_bytes = 0
    for f in SCANS_DIR.glob("*.webp"):
        if f.name in referenced:
            continue
        try:
            sz = f.stat().st_size
            f.unlink()
            deleted_count += 1
            freed_bytes += sz
        except OSError:
            pass
    return {
        "ok": True,
        "deleted_count": deleted_count,
        "freed_kb": round(freed_bytes / 1024.0, 1),
        "system_status": get_system_status(),
    }


@app.get("/api/students")
def list_students():
    out = []
    for stu in sorted(STUDENTS.values(), key=lambda x: x["student_no"]):
        paper_count = sum(1 for p in PAPERS.values() if p["student_no"] == stu["student_no"])
        out.append({**stu, "paper_count": paper_count})
    return out


@app.post("/api/students", status_code=201)
def create_student(payload: StudentCreate):
    s_no = payload.student_no.strip()
    if s_no in STUDENTS:
        raise HTTPException(status_code=409, detail="Bu öğrenci numarası zaten kayıtlı.")
    item = {
        "student_no": s_no,
        "full_name": payload.full_name.strip(),
        "department": payload.department.strip(),
    }
    STUDENTS[s_no] = item
    return {**item, "paper_count": 0}


@app.delete("/api/students/{student_no}")
def delete_student(student_no: str, force: bool = Query(default=True)):
    if student_no not in STUDENTS:
        raise HTTPException(status_code=404, detail="Öğrenci bulunamadı.")

    linked_papers = [pid for pid, p in PAPERS.items() if p["student_no"] == student_no]
    if linked_papers and not force:
        raise HTTPException(
            status_code=409,
            detail="Bu öğrencinin eşleşmiş sınav kağıdı var.",
        )

    linked_set = set(linked_papers)
    removed_pages = 0
    for pid in linked_papers:
        page_ids = [pgid for pgid, pg in PAGES.items() if pg["paper_id"] == pid]
        for pgid in page_ids:
            fname = PAGES[pgid].get("image_filename")
            if fname:
                try:
                    (SCANS_DIR / fname).unlink(missing_ok=True)
                except OSError:
                    pass
            del PAGES[pgid]
            removed_pages += 1
        del PAPERS[pid]

    OBJECTIONS[:] = [o for o in OBJECTIONS if o["paper_id"] not in linked_set]

    for pg in PAGES.values():
        if pg.get("hint_student_no") == student_no:
            pg["hint_student_no"] = None
            pg["hint_text"] = None

    del STUDENTS[student_no]
    return {
        "ok": True,
        "deleted_papers": len(linked_papers),
        "deleted_pages": removed_pages,
    }


@app.get("/api/students/template-csv")
def download_students_template():
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["ogrenci_no", "ad_soyad", "bolum"])
    writer.writerow(["2026031", "Oğuzhan Yalçın", "Kurumsal Bilişim Uzmanlığı"])
    writer.writerow(["2026032", "Serra Tan", "Kurumsal Bilişim Uzmanlığı"])
    writer.writerow(["2026033", "Eren Toprak", "Kurumsal Bilişim Uzmanlığı"])
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ornek_sinif_listesi.csv"'},
    )


@app.post("/api/students/import-csv")
async def import_students_csv(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(status_code=400, detail="CSV dosyası en fazla 1 MB olabilir.")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1254")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail="Dosya kodlaması okunamadı. UTF-8 veya Türkçe Windows (cp1254) CSV yükleyin.",
            )

    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise HTTPException(status_code=400, detail="CSV dosyası boş.")

    first = lines[0]
    delimiter = ";" if first.count(";") >= max(first.count(","), first.count("\t")) else (
        "\t" if first.count("\t") >= first.count(",") else ","
    )

    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
    added_count = 0
    skipped_count = 0
    errors: list[str] = []

    for row_idx, row in enumerate(reader, start=1):
        if row_idx > MAX_CSV_ROWS + 1:
            errors.append(f"En fazla {MAX_CSV_ROWS} satır işlendi.")
            break
        cells = [c.strip() for c in row]
        if not any(cells):
            continue

        if row_idx == 1:
            head_low = cells[0].lower()
            if any(k in head_low for k in ("ogrenci", "öğrenci", "student", "numara")) or head_low == "no":
                continue

        if len(cells) < 2:
            errors.append(f"Satır {row_idx}: En az öğrenci no ve ad soyad gerekli.")
            continue

        s_no = cells[0]
        full_name = cells[1]
        dept = cells[2] if len(cells) >= 3 and cells[2] else "Kurumsal Bilişim Uzmanlığı"

        if not (3 <= len(s_no) <= 20):
            errors.append(f"Satır {row_idx}: Geçersiz öğrenci no ({s_no}).")
            continue
        if not (2 <= len(full_name) <= 100):
            errors.append(f"Satır {row_idx}: Geçersiz ad soyad.")
            continue
        if s_no in STUDENTS:
            skipped_count += 1
            continue

        STUDENTS[s_no] = {"student_no": s_no, "full_name": full_name, "department": dept}
        added_count += 1

    return {
        "ok": True,
        "added_count": added_count,
        "skipped_count": skipped_count,
        "errors": errors[:10],
        "total_students": len(STUDENTS),
    }


@app.get("/api/exams")
def list_exams():
    out = []
    for exam in sorted(EXAMS.values(), key=lambda x: x["exam_id"]):
        eid = exam["exam_id"]
        paper_count = sum(1 for p in PAPERS.values() if p["exam_id"] == eid)
        review_count = sum(
            1 for pg in PAGES.values() if pg["exam_id"] == eid and pg["status"] == "NEEDS_REVIEW"
        )
        out.append({**exam, "paper_count": paper_count, "review_count": review_count})
    return out


@app.post("/api/exams", status_code=201)
def create_exam(payload: ExamCreate):
    exam_id = payload.exam_id.strip()
    if exam_id in EXAMS:
        raise HTTPException(status_code=409, detail="Bu sınav kodu zaten mevcut.")

    page_types, q_pages, q_types = build_exam_plan(
        payload.exam_type,
        payload.total_pages,
        payload.question_count,
        payload.test_page_count,
        payload.test_question_count,
    )
    weights = validate_weights(payload.question_weights, payload.question_count)

    base_key = default_answer_key(q_types)
    exam = {
        "exam_id": exam_id,
        "course_name": payload.course_name.strip(),
        "exam_type": payload.exam_type,
        "total_pages": payload.total_pages,
        "page_types": page_types,
        "question_weights": weights,
        "question_pages": q_pages,
        "question_types": q_types,
        "answer_key": base_key,
        "booklet_answer_keys": default_booklet_answer_keys(base_key),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    EXAMS[exam_id] = exam
    return exam


@app.put("/api/exams/{exam_id}/weights")
def update_exam_weights(exam_id: str, payload: WeightsUpdateRequest):
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")
    q_count = len(payload.question_weights)
    if exam["exam_type"] in ("TEST", "MIXED") and q_count != len(exam["question_weights"]):
        raise HTTPException(
            status_code=400,
            detail=f"Optik şablonlu sınavlarda soru sayısı sabit kalmalıdır ({len(exam['question_weights'])} soru).",
        )
    if not (1 <= q_count <= 50):
        raise HTTPException(status_code=400, detail="Soru sayısı 1 ile 50 arasında olmalıdır.")

    new_weights = validate_weights(payload.question_weights, q_count)

    for p in PAPERS.values():
        if p["exam_id"] != exam_id:
            continue
        for q_key, val in p["manual_scores"].items():
            qi = int(q_key) - 1
            if qi >= q_count:
                raise HTTPException(
                    status_code=409,
                    detail=f"{p['student_no']} için Soru {q_key} puanı kayıtlı; soru sayısı küçültülemedi.",
                )
            if Decimal(str(val)) > Decimal(str(new_weights[qi])):
                raise HTTPException(
                    status_code=409,
                    detail=f"{p['student_no']} için Soru {q_key} puanı ({format_tr_decimal(val)}) yeni maksimumu ({format_tr_decimal(new_weights[qi])}) aşıyor.",
                )

    exam["question_weights"] = new_weights
    if exam["exam_type"] == "CLASSIC" and q_count != len(exam["question_pages"]):
        _, q_pages, q_types = build_exam_plan("CLASSIC", exam["total_pages"], q_count)
        exam["question_pages"] = q_pages
        exam["question_types"] = q_types
        for p in PAPERS.values():
            if p["exam_id"] == exam_id and p.get("manual_notes"):
                p["manual_notes"] = {
                    k: v for k, v in p["manual_notes"].items() if k.isdigit() and 1 <= int(k) <= q_count
                }

    for p in PAPERS.values():
        if p["exam_id"] == exam_id:
            recompute_paper_scores(p, exam)

    return {"ok": True, "exam": exam}


@app.put("/api/exams/{exam_id}/answer-key")
def update_answer_key(exam_id: str, payload: AnswerKeyUpdateRequest):
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")
    test_qs = {str(i + 1) for i, qt in enumerate(exam["question_types"]) if qt == "TEST"}
    if not test_qs:
        raise HTTPException(status_code=400, detail="Bu sınavda test (OMR) sorusu bulunmuyor.")

    target_booklet = payload.booklet or "A"
    b_keys = exam.setdefault("booklet_answer_keys", default_booklet_answer_keys(exam.get("answer_key", {})))
    base_for_booklet = dict(b_keys.get(target_booklet) or exam.get("answer_key", {}))
    for k, v in payload.answer_key.items():
        if str(k) not in test_qs:
            raise HTTPException(status_code=400, detail=f"Soru {k} bir test sorusu değil.")
        base_for_booklet[str(k)] = v

    b_keys[target_booklet] = base_for_booklet
    if target_booklet == "A":
        exam["answer_key"] = dict(base_for_booklet)

    regraded = 0
    for p in PAPERS.values():
        if p["exam_id"] == exam_id and p["omr_results"]:
            recompute_paper_scores(p, exam)
            regraded += 1
    return {
        "ok": True,
        "booklet": target_booklet,
        "answer_key": exam["answer_key"],
        "booklet_answer_keys": b_keys,
        "regraded_papers": regraded,
    }


@app.get("/api/exams/{exam_id}/sample-pdf")
def download_sample_pdf(
    exam_id: str,
    include_broken: bool = True,
    simulate_marks: bool = True,
    include_blank: bool = True,
    include_shadow: bool = True,
):
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")
    students = sorted(STUDENTS.values(), key=lambda x: x["student_no"])
    if not students:
        raise HTTPException(status_code=400, detail="Önce en az bir öğrenci ekleyin.")

    pdf_bytes = generate_exam_pdf(
        exam,
        students,
        include_broken_page=include_broken,
        simulate_marks=simulate_marks,
        include_blank_back=include_blank,
        include_shadow_rotated=include_shadow,
    )
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in exam_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_ornek_sinav.pdf"'},
    )


@app.post("/api/exams/{exam_id}/run-quick-demo")
def run_quick_demo(
    exam_id: str,
    include_broken: bool = Query(default=True),
    simulate_marks: bool = Query(default=True),
    include_blank: bool = Query(default=True),
    include_shadow: bool = Query(default=True),
    skip_blank: bool = Query(default=True),
):
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")
    students = sorted(STUDENTS.values(), key=lambda x: x["student_no"])
    if not students:
        raise HTTPException(status_code=400, detail="Önce en az bir öğrenci ekleyin.")

    pdf_bytes = generate_exam_pdf(
        exam,
        students,
        include_broken_page=include_broken,
        simulate_marks=simulate_marks,
        include_blank_back=include_blank,
        include_shadow_rotated=include_shadow,
    )
    return process_scan_pdf_bytes(
        exam_id, pdf_bytes, f"{exam_id}_hizli_demo.pdf", skip_blank_pages=skip_blank
    )


@app.post("/api/exams/{exam_id}/upload-scan")
async def upload_scan(
    exam_id: str,
    file: UploadFile = File(...),
    skip_blank: bool = Query(default=True),
):
    pdf_bytes = await file.read()
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Geçerli bir PDF dosyası yükleyin.")
    return process_scan_pdf_bytes(
        exam_id, pdf_bytes, file.filename or "tarama.pdf", skip_blank_pages=skip_blank
    )


def build_exam_results(exam_id: str) -> dict:
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")

    papers = []
    for p in sorted(
        (x for x in PAPERS.values() if x["exam_id"] == exam_id),
        key=lambda x: x["student_no"],
    ):
        stu = STUDENTS.get(p["student_no"], {"full_name": "Bilinmeyen", "department": ""})
        pgs = sorted(
            (pg for pg in PAGES.values() if pg["paper_id"] == p["paper_id"]),
            key=lambda x: (x["page_num"] if x["page_num"] is not None else 999, x["batch_page"]),
        )
        papers.append(
            {
                **p,
                "full_name": stu["full_name"],
                "department": stu["department"],
                "pages": pgs,
            }
        )

    needs_review = sorted(
        (pg for pg in PAGES.values() if pg["exam_id"] == exam_id and pg["status"] == "NEEDS_REVIEW"),
        key=lambda x: (-x["batch_id"], x["batch_page"]),
    )
    blank_skipped = sorted(
        (pg for pg in PAGES.values() if pg["exam_id"] == exam_id and pg["status"] == "BLANK_SKIPPED"),
        key=lambda x: (-x["batch_id"], x["batch_page"]),
    )
    batches = sorted(
        (b for b in BATCHES if b["exam_id"] == exam_id),
        key=lambda x: x["batch_id"],
        reverse=True,
    )
    exam_objections = sorted(
        (o for o in OBJECTIONS if o["exam_id"] == exam_id),
        key=lambda x: x["objection_id"],
        reverse=True,
    )
    return {
        "exam": exam,
        "papers": papers,
        "needs_review": needs_review,
        "blank_skipped": blank_skipped,
        "batches": batches,
        "objections": exam_objections,
        "analytics": build_analytics(exam, papers),
        "obis_preview": build_obis_preview(exam, papers, needs_review, exam_objections),
        "system_status": get_system_status(),
    }


@app.get("/api/exams/{exam_id}/results")
def get_exam_results(exam_id: str):
    return build_exam_results(exam_id)


@app.get("/api/exams/{exam_id}/export-json")
def export_exam_json(exam_id: str):
    data = build_exam_results(exam_id)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in exam_id)
    return JSONResponse(
        content=data,
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_demo_rapor.json"'},
    )


@app.get("/api/exams/{exam_id}/obis-export")
def export_obis_mock_json(exam_id: str):
    data = build_exam_results(exam_id)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in exam_id)
    return JSONResponse(
        content=data["obis_preview"]["payload"],
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_obis_mock_payload.json"'},
    )


@app.post("/api/exams/{exam_id}/obis-mock-sync")
def simulate_obis_sync(exam_id: str):
    """Gerçek bir sunucuya bağlanmaz; OBİS aktarım sözleşmesini bellekte simüle eder."""
    data = build_exam_results(exam_id)
    preview = data["obis_preview"]
    if preview["payload"]["record_count"] == 0:
        raise HTTPException(
            status_code=400,
            detail="Simülasyon için önce en az bir eşleşmiş sınav kağıdı olmalıdır.",
        )

    COUNTERS["sync"] += 1
    raw_bytes = json.dumps(preview["payload"], sort_keys=True, ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()[:10].upper()
    receipt = {
        "sync_id": f"OBIS-MOCK-{COUNTERS['sync']:03d}",
        "exam_id": exam_id,
        "simulated": True,
        "http_status": 200,
        "record_count": preview["payload"]["record_count"],
        "warning_count": preview["warning_count"],
        "payload_sha256_short": digest,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    SYNC_LOGS.append(receipt)
    return {"ok": True, "receipt": receipt}


@app.get("/api/exams/{exam_id}/export-csv")
def export_exam_csv(exam_id: str):
    data = build_exam_results(exam_id)
    exam = data["exam"]
    weights = exam["question_weights"]
    q_types = exam["question_types"]

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")

    headers = [
        "Öğrenci No",
        "Ad Soyad",
        "Bölüm",
        "Kitapçık",
        "Durum",
        "Eşleşen Sayfa",
        "Toplam Sayfa",
        "Elle Eşleştirme",
    ]
    for i, (w, qt) in enumerate(zip(weights, q_types), start=1):
        tag = "OMR" if qt == "TEST" else "Klasik"
        headers.append(f"Soru {i} [{tag}] (maks {format_tr_decimal(w)})")
    headers.extend(["OMR Toplam", "Klasik Toplam", "Genel Toplam (100)", "Klasik Gerekçe Notları"])
    writer.writerow(headers)

    for p in data["papers"]:
        has_manual = "Evet" if any(pg["status"] == "MANUAL_MATCHED" for pg in p["pages"]) else "Hayır"
        status_label = "Tam" if p["status"] == "COMPLETE" else "Eksik Sayfa"
        row = [
            csv_safe(p["student_no"]),
            csv_safe(p["full_name"]),
            csv_safe(p["department"]),
            csv_safe(p["booklet"]),
            status_label,
            len(p["pages"]),
            exam["total_pages"],
            has_manual,
        ]
        for i, qt in enumerate(q_types, start=1):
            val = p["scores"].get(str(i))
            if qt == "TEST":
                rec = p.get("omr_results", {}).get(str(i))
                mark_txt = f" ({rec['marked']})" if rec and rec.get("marked") else ""
                row.append(
                    f"{format_tr_decimal(val)}{mark_txt}" if val is not None else (mark_txt.strip() or "")
                )
            else:
                row.append(format_tr_decimal(val) if val is not None else "")
        row.append(format_tr_decimal(p["omr_score"]) if p["omr_score"] is not None else "")
        row.append(format_tr_decimal(p["classic_score"]) if p["classic_score"] is not None else "")
        row.append(format_tr_decimal(p["total_score"]) if p["total_score"] is not None else "")
        notes_map = p.get("manual_notes") or {}
        note_parts = [
            f"S{i}: {notes_map[str(i)]}"
            for i, qt in enumerate(q_types, start=1)
            if qt == "CLASSIC" and notes_map.get(str(i))
        ]
        row.append(csv_safe(" | ".join(note_parts)))
        writer.writerow(row)

    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in exam_id)
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_not_listesi.csv"'},
    )


@app.post("/api/review/{page_id}/assign")
def assign_review_page(page_id: int, payload: ManualAssignRequest):
    pg = PAGES.get(page_id)
    if not pg:
        raise HTTPException(status_code=404, detail="Sayfa bulunamadı.")
    if pg["status"] != "NEEDS_REVIEW":
        raise HTTPException(status_code=400, detail="Bu sayfa eşleştirme havuzunda değil.")

    exam = EXAMS[pg["exam_id"]]
    if payload.page_num > exam["total_pages"]:
        raise HTTPException(
            status_code=400,
            detail=f"Sayfa numarası {exam['total_pages']} değerinden büyük olamaz.",
        )
    if payload.student_no not in STUDENTS:
        raise HTTPException(status_code=404, detail="Öğrenci bulunamadı.")

    paper = get_or_create_paper(pg["exam_id"], payload.student_no, payload.booklet)
    if has_duplicate_page(paper["paper_id"], payload.page_num):
        raise HTTPException(
            status_code=409,
            detail=f"{payload.student_no} için Sayfa {payload.page_num} zaten eşleşmiş.",
        )

    p_type = exam["page_types"][payload.page_num - 1]
    pg["paper_id"] = paper["paper_id"]
    pg["page_num"] = payload.page_num
    pg["page_type"] = p_type
    pg["status"] = "MANUAL_MATCHED"
    pg["reason"] = None
    refresh_paper_status(paper["paper_id"])

    if p_type == "TEST":
        t_qs = _page_test_questions(exam, payload.page_num)
        img_path = SCANS_DIR / pg["image_filename"]
        if t_qs and img_path.exists():
            gray = read_gray_unicode_safe(img_path)
            paper["omr_results"].update(read_omr_page(gray, t_qs))
            recompute_paper_scores(paper, exam)

    return {"ok": True, "paper_id": paper["paper_id"], "page_id": page_id}


@app.post("/api/blank/{page_id}/restore")
def restore_blank_page(page_id: int):
    pg = PAGES.get(page_id)
    if not pg:
        raise HTTPException(status_code=404, detail="Sayfa bulunamadı.")
    if pg["status"] != "BLANK_SKIPPED":
        raise HTTPException(status_code=400, detail="Bu sayfa boş atlananlar listesinde değil.")
    pg["status"] = "NEEDS_REVIEW"
    pg["reason"] = "Otomatik boş atlamadan geri alındı — elle kontrol edilmeli"
    return {"ok": True, "page_id": page_id}


@app.post("/api/papers/{paper_id}/scores")
def save_demo_scores(paper_id: int, payload: DemoScoresRequest):
    paper = PAPERS.get(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Kağıt bulunamadı.")

    exam = EXAMS[paper["exam_id"]]
    weights = exam["question_weights"]
    q_types = exam["question_types"]

    clean_manual: dict[str, float] = {}
    for k, v in payload.scores.items():
        if not str(k).isdigit():
            raise HTTPException(status_code=400, detail=f"Geçersiz soru anahtarı: {k}")
        qi = int(k)
        if not (1 <= qi <= len(weights)):
            raise HTTPException(
                status_code=400,
                detail=f"Soru {qi} bu sınavda tanımlı değil (1–{len(weights)}).",
            )
        if q_types[qi - 1] != "CLASSIC":
            continue
        try:
            score_dec = to_decimal(v)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Soru {qi} puanı geçersiz.")
        max_dec = to_decimal(weights[qi - 1])
        if score_dec < Decimal("0.00") or score_dec > max_dec:
            raise HTTPException(
                status_code=400,
                detail=f"Soru {qi} puanı 0 ile {format_tr_decimal(float(max_dec))} arasında olmalıdır.",
            )
        clean_manual[str(qi)] = float(score_dec)

    if payload.notes is not None:
        clean_notes: dict[str, str] = {}
        for k, raw_note in payload.notes.items():
            if not str(k).isdigit():
                raise HTTPException(status_code=400, detail=f"Geçersiz not soru anahtarı: {k}")
            qi = int(k)
            if not (1 <= qi <= len(weights)):
                raise HTTPException(
                    status_code=400,
                    detail=f"Soru {qi} bu sınavda tanımlı değil (1–{len(weights)}).",
                )
            if q_types[qi - 1] != "CLASSIC":
                continue
            note_txt = str(raw_note or "").strip()
            if not note_txt:
                continue
            if len(note_txt) > 400:
                raise HTTPException(
                    status_code=400,
                    detail=f"Soru {qi} gerekçe notu en fazla 400 karakter olabilir.",
                )
            clean_notes[str(qi)] = note_txt
        paper["manual_notes"] = clean_notes
    else:
        paper.setdefault("manual_notes", {})

    paper["manual_scores"] = clean_manual
    recompute_paper_scores(paper, exam)
    return {
        "ok": True,
        "paper_id": paper_id,
        "omr_score": paper["omr_score"],
        "classic_score": paper["classic_score"],
        "total_score": paper["total_score"],
        "notes": paper["manual_notes"],
    }


@app.post("/api/papers/{paper_id}/omr-override")
def override_omr_answer(paper_id: int, payload: OmrOverrideRequest):
    paper = PAPERS.get(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Kağıt bulunamadı.")
    exam = EXAMS[paper["exam_id"]]
    qi = payload.question_num
    if not (1 <= qi <= len(exam["question_types"])) or exam["question_types"][qi - 1] != "TEST":
        raise HTTPException(status_code=400, detail=f"Soru {qi} bu sınavda test sorusu değil.")

    q_key = str(qi)
    rec = paper["omr_results"].setdefault(q_key, {"ratios": {}})
    rec["marked"] = None if payload.choice == "BLANK" else payload.choice
    rec["raw_status"] = "MANUAL"
    rec["manual_override"] = True
    recompute_paper_scores(paper, exam)
    return {
        "ok": True,
        "paper_id": paper_id,
        "question_num": qi,
        "total_score": paper["total_score"],
        "omr_score": paper["omr_score"],
        "omr_issue_count": paper["omr_issue_count"],
    }


@app.post("/api/papers/{paper_id}/objections", status_code=201)
def create_objection(paper_id: int, payload: ObjectionCreateRequest):
    paper = PAPERS.get(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Kağıt bulunamadı.")
    exam = EXAMS[paper["exam_id"]]
    q_count = len(exam["question_weights"])
    if not (1 <= payload.question_num <= q_count):
        raise HTTPException(
            status_code=400, detail=f"Soru numarası 1 ile {q_count} arasında olmalıdır."
        )
    msg = payload.message.strip()
    if len(msg) < 3:
        raise HTTPException(status_code=400, detail="İtiraz gerekçesi en az 3 karakter olmalıdır.")

    duplicate = any(
        o["paper_id"] == paper_id
        and o["question_num"] == payload.question_num
        and o["status"] == "PENDING"
        for o in OBJECTIONS
    )
    if duplicate:
        raise HTTPException(
            status_code=409,
            detail=f"Soru {payload.question_num} için zaten açık bir itiraz talebiniz bulunuyor.",
        )

    stu = STUDENTS.get(paper["student_no"], {"full_name": "Bilinmeyen"})
    COUNTERS["objection"] += 1
    obj = {
        "objection_id": COUNTERS["objection"],
        "exam_id": paper["exam_id"],
        "paper_id": paper_id,
        "student_no": paper["student_no"],
        "full_name": stu["full_name"],
        "question_num": payload.question_num,
        "message": msg,
        "status": "PENDING",
        "resolution_note": None,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "resolved_at": None,
    }
    OBJECTIONS.append(obj)
    return {"ok": True, "objection": obj}


@app.post("/api/objections/{objection_id}/resolve")
def resolve_objection(objection_id: int, payload: ObjectionResolveRequest):
    target = next((o for o in OBJECTIONS if o["objection_id"] == objection_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="İtiraz kaydı bulunamadı.")
    target["status"] = payload.decision
    target["resolution_note"] = payload.resolution_note.strip() or (
        "İnceleme sonucu puan yeniden değerlendirildi."
        if payload.decision == "APPROVED"
        else "Mevcut puanlamada değişiklik yapılmadı."
    )
    target["resolved_at"] = datetime.now().isoformat(timespec="seconds")
    return {"ok": True, "objection": target}

from pathlib import Path
from fastapi.responses import FileResponse, RedirectResponse

_BASE_DIR = Path(__file__).resolve().parent

def _find_html(filename: str) -> Path:
    for p in (_BASE_DIR / "static" / filename, _BASE_DIR / filename):
        if p.exists():
            return p
    return _BASE_DIR / filename

try:
    import main_anon

    if __name__ == "__main__":
        print("")
    elif hasattr(main_anon, "app"):
        _skip = {
            "/", "/anon", "/klasik", "/static",
            "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc",
        }
        _existing = {
            (getattr(r, "path", None), tuple(sorted(getattr(r, "methods", None) or [])))
            for r in app.router.routes
        }
        for _r in main_anon.app.router.routes:
            _path = getattr(_r, "path", None)
            _methods = tuple(sorted(getattr(_r, "methods", None) or []))
            if _path in _skip or (_path, _methods) in _existing:
                continue
            app.router.routes.append(_r)
        app.openapi_schema = None
except Exception as _exc:
    print(f"[UYARI] main_anon.py baglanamadi: {_exc}")

@app.get("/anon", include_in_schema=False)
def _page_anon():
    return FileResponse(_find_html("anon.html"))

@app.get("/klasik", include_in_schema=False)
def _page_klasik():
    return RedirectResponse(url="/")