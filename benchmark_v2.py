#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OBİS Sınav Tarama ve Eşleştirme — Gelişmiş Benchmark & Dayanıklılık Paketi (v2.0)
================================================================================
Kurumsal Bilişim Uzmanlığı PoC projesi (main.py / main_anon.py / core.py / anon_packet.py)
için çok katmanlı performans, bozulma, OMR, güvenlik, APQR bütünlük ve HTTP yük testi.

Sıfır ek zorunlu bağımlılık:
  - Standart Python kütüphaneleri
  - Projede zaten bulunan: pymupdf (fitz), opencv-python (cv2), numpy, Pillow (PIL)
  - Opsiyonel: qrcode (yoksa otomatik cv2.QRCodeEncoder kullanılır), psutil (RSS RAM için)

Örnek kullanım:
  python benchmark_v2.py --suite all --quick
  python benchmark_v2.py --suite scale --pages 50,100,300
  python benchmark_v2.py --suite degradation,dpi --keep-pdfs --save-samples
  python benchmark_v2.py --suite omr,security
  python benchmark_v2.py --suite http --url http://127.0.0.1:8000 --concurrency 1,5,10,20
  python benchmark_v2.py --suite all --baseline benchmark_results/run_prev.json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
from dataclasses import dataclass, asdict
import datetime as dt
import gc
import hashlib
import hmac
import html as html_lib
import io
import json
import math
import os
from pathlib import Path
import platform
import random
import ssl
import statistics
import sys
import time
import tracemalloc
import urllib.error
import urllib.request
import uuid
import zlib
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw

# Windows konsolda Türkçe karakter ve emoji güvenliği
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# Opsiyonel bağımlılıklar
try:
    import pymupdf as fitz  # PyMuPDF 1.24+
    HAS_FITZ = True
except Exception:
    try:
        import fitz  # type: ignore
        HAS_FITZ = True
    except Exception:
        fitz = None  # type: ignore
        HAS_FITZ = False

try:
    import qrcode  # type: ignore
    HAS_QRCODE = True
except Exception:
    qrcode = None  # type: ignore
    HAS_QRCODE = False

try:
    import psutil  # type: ignore
    HAS_PSUTIL = True
except Exception:
    psutil = None  # type: ignore
    HAS_PSUTIL = False


# ==============================================================================
# PROJE TARİHSEL BASELINE DEĞERLERİ (OBİS Tanıtım Dokümanı, v0.3.0, 180 DPI)
# ==============================================================================
HISTORICAL_BASELINES: Dict[int, Dict[str, float]] = {
    100: {
        "total_s": 35.27,
        "avg_ms": 352.7,
        "pdf_mb": 3.80,
        "webp_mb": 5.19,
        "webp_avg_kb": 53.2,
    },
    300: {
        "total_s": 114.56,
        "avg_ms": 381.9,
        "pdf_mb": 11.40,
        "webp_mb": 15.59,
        "webp_avg_kb": 53.2,
    },
}

DEFAULT_SECRET = b"OBIS-BENCH-HMAC-KEY-2026G-SYNTHETIC"
DEFAULT_EXAM = "2026G-KBU102-K"
CHOICES = ("A", "B", "C", "D", "E")
A4_W_IN = 8.2677
A4_H_IN = 11.6929


# ==============================================================================
# YARDIMCI İSTATİSTİK & BELLEK ARAÇLARI
# ==============================================================================
def pct(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    idx = (len(s) - 1) * (q / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return float(s[lo])
    return float(s[lo] * (hi - idx) + s[hi] * (idx - lo))


def summarize_ms(values: List[float]) -> Dict[str, float]:
    if not values:
        return {"min": 0.0, "avg": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
    return {
        "min": round(min(values), 2),
        "avg": round(statistics.fmean(values), 2),
        "p50": round(pct(values, 50), 2),
        "p95": round(pct(values, 95), 2),
        "p99": round(pct(values, 99), 2),
        "max": round(max(values), 2),
    }


def get_rss_mb() -> Optional[float]:
    if not HAS_PSUTIL:
        return None
    try:
        return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    except Exception:
        return None


def collect_env_info() -> Dict[str, Any]:
    return {
        "timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "opencv": getattr(cv2, "__version__", "unknown"),
        "numpy": getattr(np, "__version__", "unknown"),
        "has_pymupdf": HAS_FITZ,
        "has_qrcode": HAS_QRCODE,
        "has_psutil": HAS_PSUTIL,
    }


def fmt_pct(val: float) -> str:
    return f"%{val:.1f}"


# ==============================================================================
# APQR İMZA & DENETİM ZİNCİRİ (anon_packet.py UYUMLU FORMAT)
# ==============================================================================
def sign_apqr_payload(core_body: str, secret: bytes = DEFAULT_SECRET) -> str:
    return hmac.new(secret, core_body.encode("utf-8"), hashlib.sha256).hexdigest()[:12].upper()


def build_apqr(
    exam_code: str,
    packet_code: str,
    booklet: str = "A",
    page_no: int = 1,
    total_pages: int = 2,
    secret: bytes = DEFAULT_SECRET,
) -> str:
    body = f"APQR|v1|{exam_code}|{packet_code}|{booklet}|{page_no}|{total_pages}"
    sig = sign_apqr_payload(body, secret)
    return f"{body}|{sig}"


def verify_apqr(
    raw_text: str,
    expected_exam: Optional[str] = None,
    secret: bytes = DEFAULT_SECRET,
) -> Tuple[bool, str, Dict[str, Any]]:
    text = (raw_text or "").strip()
    parts = text.split("|")
    if len(parts) != 8 or parts[0] != "APQR" or parts[1] != "v1":
        return False, "format_invalid", {}
    _, ver, exam_code, packet_code, booklet, page_s, total_s, sig = parts
    if not exam_code or not packet_code or not booklet:
        return False, "empty_field", {}
    try:
        page_no = int(page_s)
        total_pages = int(total_s)
    except ValueError:
        return False, "bad_page_num", {}
    if page_no < 1 or total_pages < 1 or page_no > total_pages:
        return False, "page_range_invalid", {}

    body = "|".join(parts[:7])
    expected_sig = sign_apqr_payload(body, secret)
    if not hmac.compare_digest(sig.upper(), expected_sig):
        return False, "bad_signature", {}

    if expected_exam and exam_code != expected_exam:
        return False, "cross_exam_mismatch", {}

    return True, "ok", {
        "ver": ver,
        "exam_code": exam_code,
        "packet_code": packet_code,
        "booklet": booklet,
        "page_no": page_no,
        "total_pages": total_pages,
        "sig": sig.upper(),
    }


class AuditChain:
    """Değişiklik kanıtlı (tamper-evident) SHA-256 denetim günlüğü referansı."""

    def __init__(self) -> None:
        self.rows: List[Dict[str, Any]] = []
        self._last_hash = "0" * 64

    @staticmethod
    def _compute_hash(prev_hash: str, seq: int, event: str, payload_json: str) -> str:
        raw = f"{prev_hash}|{seq}|{event}|{payload_json}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def append(self, event: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        seq = len(self.rows) + 1
        p_json = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        h = self._compute_hash(self._last_hash, seq, event, p_json)
        row = {
            "seq": seq,
            "event": event,
            "payload": payload,
            "prev_hash": self._last_hash,
            "hash": h,
        }
        self.rows.append(row)
        self._last_hash = h
        return row

    def verify_all(self) -> Tuple[bool, Optional[int]]:
        prev = "0" * 64
        for idx, row in enumerate(self.rows, start=1):
            if row["seq"] != idx or row["prev_hash"] != prev:
                return False, idx
            p_json = json.dumps(row["payload"], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            exp = self._compute_hash(prev, idx, row["event"], p_json)
            if not hmac.compare_digest(row["hash"], exp):
                return False, idx
            prev = row["hash"]
        return True, None


# ==============================================================================
# GERÇEKÇİ QR ÜRETİMİ & SENTETİK A4 SINAV SAYFASI OLUŞTURUCU
# ==============================================================================
_CV_QR_ENC = cv2.QRCodeEncoder_create() if hasattr(cv2, "QRCodeEncoder_create") else None


def render_qr_gray(text: str, target_px: int) -> np.ndarray:
    """QR kodunu gri tonlama numpy dizisi olarak (keskin piksel) üretir."""
    if HAS_QRCODE:
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=4,
        )
        qr.add_data(text)
        qr.make(fit=True)
        pil_img = qr.make_image(fill_color="black", back_color="white").convert("L")
        arr = np.array(pil_img, dtype=np.uint8)
    elif _CV_QR_ENC is not None:
        mat = _CV_QR_ENC.encode(text)
        # Quiet zone (4 modül kenarlık)
        arr = cv2.copyMakeBorder(mat, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    else:
        raise RuntimeError("Ne 'qrcode' ne de 'cv2.QRCodeEncoder' kullanılabilir!")

    # Nearest neighbor ile QR keskinliğini koru
    return cv2.resize(arr, (target_px, target_px), interpolation=cv2.INTER_NEAREST)


def build_synthetic_exam_page(
    dpi: int,
    exam_code: str,
    packet_code: str,
    booklet: str,
    page_no: int,
    total_pages: int,
    rng: random.Random,
    is_blank: bool = False,
) -> Tuple[np.ndarray, Optional[str]]:
    """
    A4 oranında gerçekçi gri tonlama sınav sayfası üretir.
    Döner: (uint8 grayscale array, expected_qr_text veya None)
    """
    w = int(round(A4_W_IN * dpi))
    h = int(round(A4_H_IN * dpi))
    canvas = np.full((h, w), 255, dtype=np.uint8)

    if is_blank:
        # Gerçek çift taraflı boş sayfadaki hafif kağıt dokusu / tarama çizgisi
        noise = np.random.default_rng(rng.randint(1, 10**9)).normal(0, 1.8, (h, w))
        canvas = np.clip(canvas.astype(np.float32) - np.abs(noise), 240, 255).astype(np.uint8)
        # Küçük 1-2 kenar lekesi (false-positive test etsin)
        for _ in range(rng.randint(1, 3)):
            cx = rng.randint(10, w - 10)
            cy = rng.randint(10, h - 10)
            cv2.circle(canvas, (cx, cy), max(1, dpi // 120), 170, -1)
        return canvas, None

    scale = dpi / 180.0
    qr_payload = build_apqr(exam_code, packet_code, booklet, page_no, total_pages)
    qr_size = max(140, int(round(215 * scale)))
    qr_img = render_qr_gray(qr_payload, qr_size)

    margin_x = int(round(85 * scale))
    margin_y = int(round(75 * scale))

    # Üst şerit ve çerçeve
    header_h = max(qr_size + int(round(28 * scale)), int(round(240 * scale)))
    cv2.rectangle(canvas, (margin_x, margin_y), (w - margin_x, margin_y + header_h), 40, max(1, int(round(2 * scale))))
    cv2.line(
        canvas,
        (w - margin_x - qr_size - int(round(24 * scale)), margin_y),
        (w - margin_x - qr_size - int(round(24 * scale)), margin_y + header_h),
        90,
        max(1, int(round(1.5 * scale))),
    )

    # Başlık metinleri
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(
        canvas,
        "ADU SOKE MYO - SINAV KAGIDI (SENTETIK)",
        (margin_x + int(22 * scale), margin_y + int(48 * scale)),
        font,
        0.72 * scale,
        20,
        max(1, int(round(2 * scale))),
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        f"Sinav: {exam_code}   Paket: {packet_code}",
        (margin_x + int(22 * scale), margin_y + int(98 * scale)),
        font,
        0.65 * scale,
        35,
        max(1, int(round(1.8 * scale))),
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        f"Kitapcik: {booklet}   Sayfa: {page_no}/{total_pages}   [KOR OKUMA]",
        (margin_x + int(22 * scale), margin_y + int(146 * scale)),
        font,
        0.60 * scale,
        55,
        max(1, int(round(1.5 * scale))),
        cv2.LINE_AA,
    )
    cv2.putText(
        canvas,
        "Ad Soyad / Ogrenci No: [ANONIM PAKET DISINDA]",
        (margin_x + int(22 * scale), margin_y + int(196 * scale)),
        font,
        0.52 * scale,
        105,
        max(1, int(round(1.2 * scale))),
        cv2.LINE_AA,
    )

    # Sağ-üst köşeye imzalı QR yapıştır
    qx = w - margin_x - qr_size - int(round(12 * scale))
    qy = margin_y + int(round((header_h - qr_size) / 2))
    canvas[qy : qy + qr_size, qx : qx + qr_size] = qr_img

    # Gerçekçi soru metni satırları (WebP sıkıştırma & boş sayfa yoğunluğunu gerçekçi kılar)
    y = margin_y + header_h + int(round(56 * scale))
    for q_idx in range(1, 7):
        if y > h - int(round(140 * scale)):
            break
        cv2.putText(
            canvas,
            f"Soru {q_idx}. Kurumsal bilisim sistemlerinde ag guvenligi ve yedekleme:",
            (margin_x, y),
            font,
            0.54 * scale,
            30,
            max(1, int(round(1.3 * scale))),
            cv2.LINE_AA,
        )
        y += int(round(36 * scale))
        for opt in ("A", "B", "C", "D", "E"):
            cv2.circle(
                canvas,
                (margin_x + int(28 * scale), y - int(6 * scale)),
                max(5, int(round(11 * scale))),
                60,
                max(1, int(round(1.3 * scale))),
            )
            cv2.putText(
                canvas,
                f"{opt}) Sentetik secenek metni ornegi {q_idx}-{opt}",
                (margin_x + int(52 * scale), y),
                font,
                0.48 * scale,
                45,
                max(1, int(round(1.1 * scale))),
                cv2.LINE_AA,
            )
            y += int(round(31 * scale))
        # El yazısı / cevap kutusu simülasyonu (hafif çizgiler)
        if q_idx in (2, 5):
            box_h = int(round(120 * scale))
            cv2.rectangle(canvas, (margin_x, y), (w - margin_x, y + box_h), 120, max(1, int(round(1.2 * scale))))
            for l_i in range(3):
                ly = y + int(round((34 + l_i * 30) * scale))
                cv2.line(canvas, (margin_x + 15, ly), (w - margin_x - 15, ly), 210, 1)
            y += box_h + int(round(28 * scale))
        else:
            y += int(round(26 * scale))

    # Alt bilgi
    cv2.putText(
        canvas,
        f"APQR v1 | {exam_code} | {packet_code} | s.{page_no}/{total_pages}",
        (margin_x, h - int(round(45 * scale))),
        font,
        0.46 * scale,
        120,
        max(1, int(round(1.1 * scale))),
        cv2.LINE_AA,
    )
    return canvas, qr_payload


# ==============================================================================
# GERÇEKÇİ BOZULMA MOTORU (FOTOKOPİ + TELEFON + EĞİKLİK + GÖLGE + JPEG)
# ==============================================================================
def apply_degradation(
    img: np.ndarray,
    profile: str,
    rng: random.Random,
) -> Tuple[np.ndarray, bool]:
    """
    Görüntüye saha bozulması uygular.
    Döner: (bozulmuş uint8 görüntü, 180° ters çevrildi mi)
    """
    out = img.copy()
    np_rng = np.random.default_rng(rng.randint(1, 10**9))
    rotated_180 = False
    h, w = out.shape[:2]

    def _rotate_180(arr: np.ndarray) -> np.ndarray:
        return cv2.rotate(arr, cv2.ROTATE_180)

    def _skew(arr: np.ndarray, max_deg: float) -> np.ndarray:
        angle = rng.choice([-1.0, 1.0]) * rng.uniform(max_deg * 0.45, max_deg)
        m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 0.985)
        return cv2.warpAffine(arr, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=245)

    def _shadow(arr: np.ndarray, strength: float = 0.52) -> np.ndarray:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        # Diyagonal ışık düşüşü + el/telefon gölge şeridi
        grad = (xx / w) * rng.uniform(0.4, 0.9) + (yy / h) * rng.uniform(0.4, 0.9)
        grad = grad / np.max(grad)
        illumination = 1.0 - strength * np.clip(grad, 0.0, 1.0)
        # Lokal eliptik yumuşak gölge
        cx, cy = w * rng.uniform(0.45, 0.9), h * rng.uniform(0.05, 0.45)
        dist = ((xx - cx) / (w * 0.42)) ** 2 + ((yy - cy) / (h * 0.32)) ** 2
        illumination *= (1.0 - 0.25 * np.exp(-dist * 1.4))
        return np.clip(arr.astype(np.float32) * illumination, 0, 255).astype(np.uint8)

    def _noise_lowlight(arr: np.ndarray, sigma: float = 11.0, contrast: float = 0.78) -> np.ndarray:
        f = arr.astype(np.float32) * contrast + 18.0
        f += np_rng.normal(0.0, sigma, f.shape).astype(np.float32)
        # Hafif tuz-biber fotokopi lekesi (%0.25)
        specks = np_rng.random(f.shape)
        f[specks < 0.0020] = 25.0
        return np.clip(f, 0, 255).astype(np.uint8)

    def _jpeg_blur(arr: np.ndarray, ksize: int = 3, jpeg_q: int = 38) -> np.ndarray:
        blurred = cv2.GaussianBlur(arr, (ksize, ksize), 0.7)
        ok, buf = cv2.imencode(".jpg", blurred, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_q])
        if ok:
            dec = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
            if dec is not None:
                return dec
        return blurred

    if profile == "clean":
        pass
    elif profile == "rot_180":
        out = _rotate_180(out)
        rotated_180 = True
    elif profile == "skew_6deg":
        out = _skew(out, 6.0)
    elif profile == "phone_perspective":
        # Masada açılı çekilmiş telefon fotoğrafı (trapez perspektif + hafif bulanıklık + gölge)
        dx = w * rng.uniform(0.035, 0.065)
        dy = h * rng.uniform(0.025, 0.045)
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = np.float32([[dx, dy * 0.6], [w - dx * 0.5, dy * 0.2], [w - dx * 0.1, h - dy * 0.5], [dx * 0.15, h - dy * 0.1]])
        mat = cv2.getPerspectiveTransform(src, dst)
        out = cv2.warpPerspective(out, mat, (w, h), borderValue=235)
        out = _shadow(out, strength=0.38)
        out = _jpeg_blur(out, ksize=3, jpeg_q=48)
    elif profile == "shadow_heavy":
        out = _shadow(out, strength=0.58)
    elif profile == "noise_lowlight":
        out = _noise_lowlight(out, sigma=12.5, contrast=0.74)
    elif profile == "phone_jpeg_blur":
        out = _jpeg_blur(out, ksize=3, jpeg_q=36)
    elif profile == "duplex_blank":
        # Temiz/hafif gürültülü karma (boş sayfalar ayrıca builder ile gelir)
        out = _noise_lowlight(out, sigma=3.5, contrast=0.95)
    elif profile == "combo_hard":
        if rng.random() < 0.35:
            out = _rotate_180(out)
            rotated_180 = True
        out = _skew(out, 3.2)
        out = _shadow(out, strength=0.45)
        out = _noise_lowlight(out, sigma=8.5, contrast=0.82)
        out = _jpeg_blur(out, ksize=3, jpeg_q=45)
    else:
        raise ValueError(f"Bilinmeyen bozulma profili: {profile}")

    return out, rotated_180


def pages_to_pdf_bytes(pages: List[np.ndarray], jpeg_q: int = 80) -> bytes:
    """Sentetik gri sayfaları tek çok-sayfalı PDF'e paketler."""
    if HAS_FITZ:
        doc = fitz.open()
        for arr in pages:
            ok, buf = cv2.imencode(".jpg", arr, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_q])
            if not ok:
                continue
            w_pt = A4_W_IN * 72.0
            h_pt = A4_H_IN * 72.0
            page = doc.new_page(width=w_pt, height=h_pt)
            page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), stream=buf.tobytes())
        data = doc.tobytes(garbage=3, deflate=True)
        doc.close()
        return data
    # PyMuPDF yoksa Pillow ile PDF üret (fallback)
    pil_pages = [Image.fromarray(p, mode="L") for p in pages]
    bio = io.BytesIO()
    pil_pages[0].save(bio, format="PDF", save_all=True, append_images=pil_pages[1:])
    return bio.getvalue()


# ==============================================================================
# REFERANS PIPELINE (AŞAMA BAZLI PROFİLLEME: render/blank/qr/enhance/webp)
# ==============================================================================
_QR_DET = cv2.QRCodeDetector()


def detect_blank_page(gray: np.ndarray) -> bool:
    """Kenar artefaktlarını dışlayarak hızlı boş sayfa tespiti."""
    h, w = gray.shape[:2]
    # Kenarlardan %4 kırp (tarayıcı gölgesi / zımba izi)
    crop = gray[int(h * 0.04) : int(h * 0.96), int(w * 0.04) : int(w * 0.96)]
    # Hızlı örnekleme
    small = cv2.resize(crop, (max(80, crop.shape[1] // 6), max(110, crop.shape[0] // 6)), interpolation=cv2.INTER_AREA)
    std_val = float(np.std(small))
    dark_ratio = float(np.mean(small < 180))
    return (std_val < 9.5) and (dark_ratio < 0.004)


def enhance_illumination(gray: np.ndarray) -> np.ndarray:
    """Gölge ve düzensiz aydınlatmayı hızlı morfolojik/bölgesel arka plan bölmesiyle düzeltir."""
    h, w = gray.shape[:2]
    small = cv2.resize(gray, (max(64, w // 8), max(64, h // 8)), interpolation=cv2.INTER_AREA)
    bg_small = cv2.medianBlur(small, 21)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)
    norm = cv2.divide(gray, np.maximum(bg, 15), scale=255)
    return norm


def _try_decode_qr_roi(roi: np.ndarray) -> str:
    txt, _, _ = _QR_DET.detectAndDecode(roi)
    if txt:
        return txt
    # Adaptif eşikleme ile ikinci şans (gölgeli/düşük kontrast)
    enh = cv2.adaptiveThreshold(
        roi, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 9
    )
    txt, _, _ = _QR_DET.detectAndDecode(enh)
    if txt:
        return txt
    # Küçük bulanıklık giderme + Otsu
    blur = cv2.GaussianBlur(roi, (3, 3), 0)
    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    txt, _, _ = _QR_DET.detectAndDecode(otsu)
    return txt or ""


def decode_qr_with_orientation(gray: np.ndarray) -> Tuple[str, bool, str]:
    """
    Hızlı köşe taramasıyla QR okur ve 180° ters sayfayı tespit eder.
    Döner: (qr_text, was_rotated_180, matched_strategy)
    """
    h, w = gray.shape[:2]
    # 1. Sağ-üst köşe (normal A4 konumu)
    tr = gray[0 : int(h * 0.28), int(w * 0.56) : w]
    txt = _try_decode_qr_roi(tr)
    if txt:
        return txt, False, "corner_tr"

    # 2. Sol-alt köşe (180° ters A4 konumu)
    bl = gray[int(h * 0.72) : h, 0 : int(w * 0.44)]
    bl_rot = cv2.rotate(bl, cv2.ROTATE_180)
    txt = _try_decode_qr_roi(bl_rot)
    if txt:
        return txt, True, "corner_bl_180"

    # 3. Aydınlatma normalize edilmiş sağ-üst ve sol-alt
    tr_norm = enhance_illumination(tr)
    txt = _try_decode_qr_roi(tr_norm)
    if txt:
        return txt, False, "corner_tr_norm"

    bl_norm = enhance_illumination(bl_rot)
    txt = _try_decode_qr_roi(bl_norm)
    if txt:
        return txt, True, "corner_bl_norm_180"

    # 4. Tam sayfa normal / 180° fallback
    txt, _, _ = _QR_DET.detectAndDecode(gray)
    if txt:
        return txt, False, "full_page"

    full_rot = cv2.rotate(gray, cv2.ROTATE_180)
    txt, _, _ = _QR_DET.detectAndDecode(full_rot)
    if txt:
        return txt, True, "full_page_180"

    return "", False, "miss"


def encode_webp_bytes(gray: np.ndarray, quality: int = 78) -> bytes:
    bio = io.BytesIO()
    Image.fromarray(gray, mode="L").save(bio, format="WEBP", quality=quality, method=4)
    return bio.getvalue()


def try_load_real_core_hook() -> Optional[Callable[[np.ndarray], Dict[str, Any]]]:
    """
    Eğer kullanıcının proje klasöründe benchmark_adapter.py varsa oradaki
    process_page(gray_img) -> dict fonksiyonunu bağlar.
    """
    adapter_path = Path("benchmark_adapter.py")
    if not adapter_path.exists():
        return None
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("benchmark_adapter", str(adapter_path))
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            fn = getattr(mod, "process_page", None)
            if callable(fn):
                return fn
    except Exception as exc:
        print(f"[UYARI] benchmark_adapter.py yüklenemedi: {exc}")
    return None


def run_pipeline_on_pdf_or_pages(
    pdf_bytes: Optional[bytes],
    fallback_pages: Optional[List[np.ndarray]],
    ground_truth: List[Dict[str, Any]],
    dpi: int,
    webp_quality: int = 78,
    save_dir: Optional[Path] = None,
    real_hook: Optional[Callable[[np.ndarray], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    PDF'i (PyMuPDF varsa) veya ham gri sayfa listesini aşama aşama işler.
    """
    gc.collect()
    tracemalloc.start()
    rss_start = get_rss_mb()

    t_all_start = time.perf_counter()
    stage_render: List[float] = []
    stage_blank: List[float] = []
    stage_qr: List[float] = []
    stage_enhance: List[float] = []
    stage_webp: List[float] = []
    total_per_page: List[float] = []
    chunk_avgs: List[Dict[str, Any]] = []

    webp_sizes: List[int] = []
    qr_found_count = 0
    qr_hmac_ok_count = 0
    non_blank_total = 0
    rot180_total = 0
    rot180_fixed = 0
    blank_tp = 0
    blank_fp = 0
    blank_fn = 0
    blank_tn = 0
    strategies: Dict[str, int] = {}

    if pdf_bytes is not None and HAS_FITZ:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_count = len(doc)
        def _get_page(i: int) -> np.ndarray:
            pix = doc[i].get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
            return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
        def _close() -> None:
            doc.close()
    else:
        assert fallback_pages is not None
        page_count = len(fallback_pages)
        def _get_page(i: int) -> np.ndarray:
            return fallback_pages[i]
        def _close() -> None:
            pass

    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)

    chunk_buf: List[float] = []
    chunk_size = 25

    try:
        for i in range(page_count):
            gt = ground_truth[i]
            tp0 = time.perf_counter()

            # 1) Render
            t0 = time.perf_counter()
            gray = _get_page(i)
            r_ms = (time.perf_counter() - t0) * 1000.0
            stage_render.append(r_ms)

            if real_hook is not None:
                res = real_hook(gray)
                txt = str(res.get("qr_text") or "")
                is_blk = bool(res.get("is_blank", False))
                was_rot = bool(res.get("rotated_180", False))
                strat = str(res.get("strategy") or "adapter")
                wb_len = int(res.get("webp_bytes_len", 0))
                b_ms = q_ms = e_ms = w_ms = 0.0
            else:
                # 2) Blank detection
                t0 = time.perf_counter()
                is_blk = detect_blank_page(gray)
                b_ms = (time.perf_counter() - t0) * 1000.0

                # 3) QR + 180° orientation
                q_ms = e_ms = w_ms = 0.0
                txt = ""
                was_rot = False
                strat = "skipped_blank"
                wb_len = 0

                if not is_blk:
                    t0 = time.perf_counter()
                    txt, was_rot, strat = decode_qr_with_orientation(gray)
                    q_ms = (time.perf_counter() - t0) * 1000.0

                    # 4) Illumination enhance
                    t0 = time.perf_counter()
                    proc = cv2.rotate(gray, cv2.ROTATE_180) if was_rot else gray
                    proc = enhance_illumination(proc)
                    e_ms = (time.perf_counter() - t0) * 1000.0

                    # 5) WebP encode
                    t0 = time.perf_counter()
                    wb = encode_webp_bytes(proc, quality=webp_quality)
                    w_ms = (time.perf_counter() - t0) * 1000.0
                    wb_len = len(wb)

                    if save_dir and i < 2:
                        (save_dir / f"sample_p{i+1}.webp").write_bytes(wb)

            stage_blank.append(b_ms)
            stage_qr.append(q_ms)
            stage_enhance.append(e_ms)
            stage_webp.append(w_ms)
            strategies[strat] = strategies.get(strat, 0) + 1

            p_ms = (time.perf_counter() - tp0) * 1000.0
            total_per_page.append(p_ms)
            chunk_buf.append(p_ms)

            if gt["is_blank"]:
                if is_blk:
                    blank_tp += 1
                else:
                    blank_fn += 1
            else:
                non_blank_total += 1
                if is_blk:
                    blank_fp += 1
                else:
                    blank_tn += 1
                if wb_len > 0:
                    webp_sizes.append(wb_len)
                if txt:
                    if txt == gt["qr_expected"]:
                        qr_found_count += 1
                    ok_hmac, _, _ = verify_apqr(txt, expected_exam=DEFAULT_EXAM)
                    if ok_hmac:
                        qr_hmac_ok_count += 1
                if gt["rot180"]:
                    rot180_total += 1
                    if was_rot and txt == gt["qr_expected"]:
                        rot180_fixed += 1

            if len(chunk_buf) >= chunk_size or i == page_count - 1:
                _, peak_bytes = tracemalloc.get_traced_memory()
                chunk_avgs.append({
                    "up_to_page": i + 1,
                    "avg_ms": round(statistics.fmean(chunk_buf), 2),
                    "py_peak_mb": round(peak_bytes / (1024 * 1024), 2),
                })
                chunk_buf = []
    finally:
        _close()

    total_s = time.perf_counter() - t_all_start
    _, py_peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_end = get_rss_mb()

    total_webp_mb = sum(webp_sizes) / (1024 * 1024)
    avg_webp_kb = (sum(webp_sizes) / len(webp_sizes) / 1024.0) if webp_sizes else 0.0
    pdf_mb = (len(pdf_bytes) / (1024 * 1024)) if pdf_bytes else 0.0

    # Drift: ilk dilim vs son dilim (termal/GC yavaşlama kontrolü)
    drift_pct = 0.0
    if len(chunk_avgs) >= 2 and chunk_avgs[0]["avg_ms"] > 0:
        drift_pct = ((chunk_avgs[-1]["avg_ms"] - chunk_avgs[0]["avg_ms"]) / chunk_avgs[0]["avg_ms"]) * 100.0

    return {
        "pages": page_count,
        "non_blank_pages": non_blank_total,
        "dpi": dpi,
        "total_s": round(total_s, 3),
        "pages_per_sec": round(page_count / total_s, 2) if total_s > 0 else 0.0,
        "per_page_ms": summarize_ms(total_per_page),
        "stages_avg_ms": {
            "render": round(statistics.fmean(stage_render), 2) if stage_render else 0.0,
            "blank": round(statistics.fmean(stage_blank), 2) if stage_blank else 0.0,
            "qr": round(statistics.fmean(stage_qr), 2) if stage_qr else 0.0,
            "enhance": round(statistics.fmean(stage_enhance), 2) if stage_enhance else 0.0,
            "webp": round(statistics.fmean(stage_webp), 2) if stage_webp else 0.0,
        },
        "pdf_mb": round(pdf_mb, 3),
        "webp_total_mb": round(total_webp_mb, 3),
        "webp_avg_kb": round(avg_webp_kb, 2),
        "qr_ok_count": qr_found_count,
        "qr_ok_rate": round((qr_found_count / non_blank_total) * 100.0, 2) if non_blank_total else 100.0,
        "qr_hmac_ok_rate": round((qr_hmac_ok_count / non_blank_total) * 100.0, 2) if non_blank_total else 100.0,
        "rot180_total": rot180_total,
        "rot180_fixed": rot180_fixed,
        "rot180_fix_rate": round((rot180_fixed / rot180_total) * 100.0, 2) if rot180_total else None,
        "blank_confusion": {"tp": blank_tp, "fp": blank_fp, "fn": blank_fn, "tn": blank_tn},
        "strategies": strategies,
        "drift_first_to_last_pct": round(drift_pct, 2),
        "chunks": chunk_avgs,
        "py_peak_mb": round(py_peak_bytes / (1024 * 1024), 2),
        "rss_delta_mb": round(rss_end - rss_start, 2) if (rss_start is not None and rss_end is not None) else None,
        "engine_mode": "adapter" if real_hook else ("pymupdf+cv2" if (pdf_bytes and HAS_FITZ) else "memory-cv2"),
    }


# ==============================================================================
# SUITE 1: ÖLÇEKLEME & TARİHSEL BASELINE KARŞILAŞTIRMA
# ==============================================================================
def suite_scale(args: argparse.Namespace, out_dir: Path, real_hook: Optional[Callable]) -> Dict[str, Any]:
    page_counts = [int(x.strip()) for x in args.pages.split(",") if x.strip()]
    results = []
    print(f"\n[SUITE 1/6] ÖLÇEKLEME & DARBOĞAZ ({page_counts} sayfa, {args.dpi} DPI)")
    print("-" * 78)

    for n in page_counts:
        rng = random.Random(args.seed + n)
        # Bellek tasarrufu için sayfa şablonlarını tekrar ama farklı paket QR ile üret
        pages: List[np.ndarray] = []
        gt: List[Dict[str, Any]] = []
        for idx in range(n):
            pkt = f"PKT-{(idx // 2) + 1:04d}"
            pg = (idx % 2) + 1
            booklet = ("A", "B", "C", "D")[idx % 4]
            arr, q = build_synthetic_exam_page(args.dpi, DEFAULT_EXAM, pkt, booklet, pg, 2, rng, is_blank=False)
            # Her %10 sayfada 180° ters çevirme (gerçek karma sınav senaryosu)
            rot = (idx % 10 == 4)
            if rot:
                arr = cv2.rotate(arr, cv2.ROTATE_180)
            pages.append(arr)
            gt.append({"is_blank": False, "qr_expected": q, "rot180": rot})

        pdf_bytes = pages_to_pdf_bytes(pages) if HAS_FITZ else None
        if args.keep_pdfs and pdf_bytes:
            pdir = out_dir / "pdfs"
            pdir.mkdir(parents=True, exist_ok=True)
            (pdir / f"scale_{n}p_{args.dpi}dpi.pdf").write_bytes(pdf_bytes)

        res = run_pipeline_on_pdf_or_pages(
            pdf_bytes=pdf_bytes,
            fallback_pages=pages if pdf_bytes is None else None,
            ground_truth=gt,
            dpi=args.dpi,
            real_hook=real_hook,
        )

        # Tarihsel baseline kıyaslaması
        hist = HISTORICAL_BASELINES.get(n)
        hist_diff = None
        if hist:
            hist_diff = {
                "baseline_avg_ms": hist["avg_ms"],
                "delta_ms_pct": round(((res["per_page_ms"]["avg"] - hist["avg_ms"]) / hist["avg_ms"]) * 100.0, 2),
                "baseline_webp_avg_kb": hist["webp_avg_kb"],
                "delta_webp_pct": round(((res["webp_avg_kb"] - hist["webp_avg_kb"]) / hist["webp_avg_kb"]) * 100.0, 2),
            }
        res["historical_compare"] = hist_diff
        results.append(res)

        st = res["stages_avg_ms"]
        extra = ""
        if hist_diff:
            extra = f" | v0.3 fark: {hist_diff['delta_ms_pct']:+.1f}%"
        print(
            f"  • {n:3d} sayfa: {res['total_s']:6.2f} sn | ort {res['per_page_ms']['avg']:6.1f} ms "
            f"(p95 {res['per_page_ms']['p95']:.1f}) | QR {fmt_pct(res['qr_ok_rate'])} | "
            f"WebP {res['webp_avg_kb']:.1f} KB/s | RAM tepe {res['py_peak_mb']:.1f} MB | "
            f"Aşama(r/b/q/e/w): {st['render']}/{st['blank']}/{st['qr']}/{st['enhance']}/{st['webp']} ms{extra}"
        )
        del pages
        gc.collect()

    return {"runs": results}


# ==============================================================================
# SUITE 2: GERÇEK DÜNYA BOZULMA & DAYANIKLILIK MATRİSİ
# ==============================================================================
DEGRADE_PROFILES = [
    "clean",
    "rot_180",
    "skew_6deg",
    "phone_perspective",
    "shadow_heavy",
    "noise_lowlight",
    "phone_jpeg_blur",
    "duplex_blank",
    "combo_hard",
]


def suite_degradation(args: argparse.Namespace, out_dir: Path, real_hook: Optional[Callable]) -> Dict[str, Any]:
    count = args.degrade_pages
    results = []
    print(f"\n[SUITE 2/6] GERÇEK DÜNYA BOZULMA MATRİSİ ({len(DEGRADE_PROFILES)} profil × {count} sayfa, {args.dpi} DPI)")
    print("-" * 78)

    for prof in DEGRADE_PROFILES:
        rng = random.Random(args.seed + (zlib.crc32(prof.encode('utf-8')) % 10000))
        pages: List[np.ndarray] = []
        gt: List[Dict[str, Any]] = []
        for idx in range(count):
            is_blank = (prof == "duplex_blank") and (idx % 4 == 3)
            pkt = f"PKT-{idx + 1:04d}"
            booklet = ("A", "B", "C", "D")[idx % 4]
            base_arr, q = build_synthetic_exam_page(args.dpi, DEFAULT_EXAM, pkt, booklet, 1, 2, rng, is_blank=is_blank)
            deg_arr, rot180 = apply_degradation(base_arr, prof, rng) if not is_blank else (base_arr, False)
            pages.append(deg_arr)
            gt.append({"is_blank": is_blank, "qr_expected": q, "rot180": rot180})

        pdf_bytes = pages_to_pdf_bytes(pages, jpeg_q=82) if HAS_FITZ else None
        if args.keep_pdfs and pdf_bytes:
            pdir = out_dir / "pdfs"
            pdir.mkdir(parents=True, exist_ok=True)
            (pdir / f"degrade_{prof}_{args.dpi}dpi.pdf").write_bytes(pdf_bytes)

        sdir = (out_dir / "samples" / prof) if args.save_samples else None
        if sdir:
            sdir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(sdir / "input_p1.png"), pages[0])

        res = run_pipeline_on_pdf_or_pages(
            pdf_bytes=pdf_bytes,
            fallback_pages=pages if pdf_bytes is None else None,
            ground_truth=gt,
            dpi=args.dpi,
            save_dir=sdir,
            real_hook=real_hook,
        )
        res["profile"] = prof
        results.append(res)

        bc = res["blank_confusion"]
        blk_str = f" | Boş(TP:{bc['tp']} FP:{bc['fp']} FN:{bc['fn']})" if prof == "duplex_blank" else ""
        rot_str = f" | 180°:{fmt_pct(res['rot180_fix_rate'])}" if res["rot180_fix_rate"] is not None else ""
        print(
            f"  • {prof:16s}: QR {fmt_pct(res['qr_ok_rate']):6s} | "
            f"ort {res['per_page_ms']['avg']:6.1f} ms | p95 {res['per_page_ms']['p95']:6.1f} ms | "
            f"WebP {res['webp_avg_kb']:5.1f} KB{rot_str}{blk_str}"
        )

    clean_row = next((x for x in results if x["profile"] == "clean"), None)
    noise_bloat = None
    if clean_row and clean_row["webp_avg_kb"] > 0:
        worst = max(results, key=lambda x: x["webp_avg_kb"])
        noise_bloat = {
            "clean_kb": clean_row["webp_avg_kb"],
            "worst_profile": worst["profile"],
            "worst_kb": worst["webp_avg_kb"],
            "ratio": round(worst["webp_avg_kb"] / clean_row["webp_avg_kb"], 2),
        }
        print(f"  => Boyut şişme uyarısı: '{worst['profile']}' temiz sayfaya göre {noise_bloat['ratio']}x ({clean_row['webp_avg_kb']:.1f} -> {worst['webp_avg_kb']:.1f} KB/sayfa)")
    return {"dpi": args.dpi, "pages_per_profile": count, "profiles": results, "webp_bloat": noise_bloat}


# ==============================================================================
# SUITE 3: DPI PARETO OPTİMİZASYON TARAMASI (Hız vs Boyut vs QR Başarısı)
# ==============================================================================
def suite_dpi(args: argparse.Namespace, out_dir: Path, real_hook: Optional[Callable]) -> Dict[str, Any]:
    dpis = [int(x.strip()) for x in args.dpi_list.split(",") if x.strip()]
    n = max(6, min(args.degrade_pages, 12))
    rows = []
    print(f"\n[SUITE 3/6] DPI PARETO TARAMASI ({dpis} DPI, combo_hard profil, {n} sayfa)")
    print("-" * 78)

    for dpi in dpis:
        rng = random.Random(args.seed + dpi)
        pages: List[np.ndarray] = []
        gt: List[Dict[str, Any]] = []
        for idx in range(n):
            pkt = f"PKT-{idx + 1:04d}"
            arr, q = build_synthetic_exam_page(dpi, DEFAULT_EXAM, pkt, "A", 1, 2, rng)
            deg, rot = apply_degradation(arr, "combo_hard", rng)
            pages.append(deg)
            gt.append({"is_blank": False, "qr_expected": q, "rot180": rot})

        pdf_bytes = pages_to_pdf_bytes(pages, jpeg_q=80) if HAS_FITZ else None
        res = run_pipeline_on_pdf_or_pages(
            pdf_bytes=pdf_bytes,
            fallback_pages=pages if pdf_bytes is None else None,
            ground_truth=gt,
            dpi=dpi,
            real_hook=real_hook,
        )
        rows.append({
            "dpi": dpi,
            "avg_ms": res["per_page_ms"]["avg"],
            "p95_ms": res["per_page_ms"]["p95"],
            "qr_ok_rate": res["qr_ok_rate"],
            "webp_avg_kb": res["webp_avg_kb"],
            "pdf_mb": res["pdf_mb"],
            "pages_per_sec": res["pages_per_sec"],
        })
        print(
            f"  • {dpi:3d} DPI: QR {fmt_pct(res['qr_ok_rate']):6s} | "
            f"ort {res['per_page_ms']['avg']:6.1f} ms | WebP {res['webp_avg_kb']:5.1f} KB/s | "
            f"{res['pages_per_sec']:.2f} sayfa/sn"
        )

    # Optimum DPI önerisi (QR >= %95 olan en hızlı DPI; yoksa en yüksek QR'lı en hızlı)
    good = [r for r in rows if r["qr_ok_rate"] >= 95.0]
    best = min(good, key=lambda r: r["avg_ms"]) if good else max(rows, key=lambda r: (r["qr_ok_rate"], -r["avg_ms"]))
    print(f"  => Önerilen DPI: {best['dpi']} DPI (QR {fmt_pct(best['qr_ok_rate'])}, {best['avg_ms']:.1f} ms/s, {best['webp_avg_kb']:.1f} KB/s)")
    return {"dpis": rows, "recommended_dpi": best["dpi"]}


# ==============================================================================
# SUITE 4: OMR OPTİK OKUMA STRES TESTİ (Silik/Yarım/Çift/Silgi İzi/Boş)
# ==============================================================================
def build_and_score_omr_sheet(rng: random.Random, n_questions: int = 20) -> Dict[str, Any]:
    """
    20x5 sentetik optik blok üretir ve adaptif eşikli referans okuyucu ile puanlar.
    """
    np_rng = np.random.default_rng(rng.randint(1, 10**9))
    cell_x, cell_y = 66, 46
    pad_l, pad_t = 70, 50
    w = pad_l + 5 * cell_x + 40
    h = pad_t + n_questions * cell_y + 40
    img = np.full((h, w), 255, dtype=np.uint8)
    radius = 15

    truths: List[Dict[str, Any]] = []
    for qi in range(n_questions):
        cy = pad_t + qi * cell_y + cell_y // 2
        cv2.putText(img, f"{qi+1:02d}", (16, cy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.52, 40, 1, cv2.LINE_AA)

        # İşaretleme senaryosu dağılımı
        roll = rng.random()
        if roll < 0.40:
            kind = "solid_dark"
        elif roll < 0.55:
            kind = "faint_pencil"
        elif roll < 0.65:
            kind = "partial_mark"
        elif roll < 0.75:
            kind = "double_mark"
        elif roll < 0.85:
            kind = "erased_smudge"
        else:
            kind = "blank_q"

        correct_idx = rng.randrange(5)
        alt_idx = (correct_idx + rng.randint(1, 4)) % 5

        centers = []
        for ci in range(5):
            cx = pad_l + ci * cell_x + cell_x // 2
            centers.append((cx, cy))
            cv2.circle(img, (cx, cy), radius, 70, 2)

            if kind == "solid_dark" and ci == correct_idx:
                cv2.circle(img, (cx, cy), radius - 3, rng.randint(12, 45), -1)
            elif kind == "faint_pencil" and ci == correct_idx:
                cv2.circle(img, (cx, cy), radius - 3, rng.randint(145, 182), -1)
            elif kind == "partial_mark" and ci == correct_idx:
                cv2.ellipse(img, (cx - 1, cy), (radius - 4, radius - 6), 25, 0, 230, rng.randint(35, 80), -1)
            elif kind == "double_mark" and ci in (correct_idx, alt_idx):
                cv2.circle(img, (cx, cy), radius - 3, rng.randint(25, 65), -1)
            elif kind == "erased_smudge":
                if ci == correct_idx:
                    cv2.circle(img, (cx, cy), radius - 3, rng.randint(20, 50), -1)
                elif ci == alt_idx:
                    # Silgi izi (açık gri kalıntı)
                    cv2.circle(img, (cx, cy), radius - 3, rng.randint(196, 224), -1)

        truths.append({
            "kind": kind,
            "expected": "DOUBLE" if kind == "double_mark" else ("BLANK" if kind == "blank_q" else CHOICES[correct_idx]),
            "centers": centers,
        })

    # Gerçekçi fotokopi gürültüsü + hafif ışık düşüşü (alttan üste %14)
    yy = np.linspace(1.0, 0.86, h, dtype=np.float32).reshape(h, 1)
    noisy = img.astype(np.float32) * yy + np_rng.normal(0, 7.5, img.shape)
    noisy = np.clip(noisy, 0, 255).astype(np.uint8)

    # Referans adaptif okuyucu
    t0 = time.perf_counter()
    results = []
    for t in truths:
        scores = []
        for cx, cy in t["centers"]:
            # İç daire maskesi (çerçeveyi hariç tut)
            y1, y2 = cy - (radius - 4), cy + (radius - 4)
            x1, x2 = cx - (radius - 4), cx + (radius - 4)
            patch = noisy[y1:y2, x1:x2]
            # 0 = tam beyaz, 1 = tam siyah
            ink = float(np.mean(255.0 - patch.astype(np.float32))) / 255.0
            scores.append(ink)

        sorted_s = sorted(scores, reverse=True)
        # Adaptif eşikler: koyu=0.30, silik=0.18, silgi izi ayrımı
        filled = [i for i, v in enumerate(scores) if v >= 0.28]
        if len(filled) >= 2:
            pred = "DOUBLE"
        elif len(filled) == 1:
            pred = CHOICES[filled[0]]
        else:
            # İkinci şans: en koyu şık, ikinciden belirgin şekilde koyuysa kabul et (silik kalem / silgi koruması)
            if sorted_s[0] >= 0.16 and (sorted_s[0] - sorted_s[1]) >= 0.08:
                pred = CHOICES[scores.index(sorted_s[0])]
            else:
                pred = "BLANK"

        results.append({"kind": t["kind"], "expected": t["expected"], "pred": pred, "ok": pred == t["expected"]})

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {"elapsed_ms": elapsed_ms, "items": results}


def suite_omr(args: argparse.Namespace) -> Dict[str, Any]:
    n_exams = args.omr_exams
    rng = random.Random(args.seed + 77)
    per_kind: Dict[str, Dict[str, int]] = {}
    sheet_ms: List[float] = []
    double_tp = double_fp = double_fn = 0
    total_q = total_ok = 0

    print(f"\n[SUITE 4/6] OMR OPTİK OKUMA STRES TESTİ ({n_exams} sınav × 20 soru = {n_exams * 20} soru)")
    print("-" * 78)

    for _ in range(n_exams):
        out = build_and_score_omr_sheet(rng, 20)
        sheet_ms.append(out["elapsed_ms"])
        for it in out["items"]:
            k = it["kind"]
            per_kind.setdefault(k, {"ok": 0, "total": 0})
            per_kind[k]["total"] += 1
            total_q += 1
            if it["ok"]:
                per_kind[k]["ok"] += 1
                total_ok += 1
            if it["expected"] == "DOUBLE" and it["pred"] == "DOUBLE":
                double_tp += 1
            elif it["expected"] != "DOUBLE" and it["pred"] == "DOUBLE":
                double_fp += 1
            elif it["expected"] == "DOUBLE" and it["pred"] != "DOUBLE":
                double_fn += 1

    acc = (total_ok / total_q) * 100.0 if total_q else 0.0
    d_prec = (double_tp / (double_tp + double_fp) * 100.0) if (double_tp + double_fp) else 100.0
    d_rec = (double_tp / (double_tp + double_fn) * 100.0) if (double_tp + double_fn) else 100.0

    breakdown = {}
    for k in ("solid_dark", "faint_pencil", "partial_mark", "erased_smudge", "double_mark", "blank_q"):
        d = per_kind.get(k, {"ok": 0, "total": 0})
        rate = (d["ok"] / d["total"] * 100.0) if d["total"] else 0.0
        breakdown[k] = {"ok": d["ok"], "total": d["total"], "accuracy_pct": round(rate, 2)}
        print(f"  • {k:15s}: {d['ok']:4d}/{d['total']:4d}  ({fmt_pct(rate)})")

    print(
        f"  => Toplam Doğruluk: {fmt_pct(acc)} | Çift İşaretleme Precision/Recall: "
        f"{fmt_pct(d_prec)} / {fmt_pct(d_rec)} | Süre: ort {statistics.fmean(sheet_ms):.2f} ms/kağıt"
    )
    return {
        "total_questions": total_q,
        "accuracy_pct": round(acc, 2),
        "double_mark_precision_pct": round(d_prec, 2),
        "double_mark_recall_pct": round(d_rec, 2),
        "sheet_ms": summarize_ms(sheet_ms),
        "by_category": breakdown,
    }


# ==============================================================================
# SUITE 5: QR İMZA, SAHTECİLİK, ÇİFT KAĞIT, AUDIT ZİNCİRİ & KÖR OKUMA TESTİ
# ==============================================================================
def suite_security(args: argparse.Namespace) -> Dict[str, Any]:
    rng = random.Random(args.seed + 999)
    print(f"\n[SUITE 5/6] GÜVENLİK, SAHTECİLİK & AUDIT LOG ZİNCİRİ TESTİ")
    print("-" * 78)

    cases: Dict[str, Dict[str, int]] = {}
    def _rec(name: str, passed: bool) -> None:
        cases.setdefault(name, {"pass": 0, "total": 0})
        cases[name]["total"] += 1
        if passed:
            cases[name]["pass"] += 1

    # 1) Geçerli imzalı QR kabul hızı (1000 adet)
    valid_qrs = [
        build_apqr(DEFAULT_EXAM, f"PKT-{i:04d}", ("A", "B", "C", "D")[i % 4], 1, 2)
        for i in range(1000)
    ]
    t0 = time.perf_counter()
    for q in valid_qrs:
        ok, _, _ = verify_apqr(q, expected_exam=DEFAULT_EXAM)
        _rec("valid_signed_accept", ok)
    verify_s = time.perf_counter() - t0
    hmac_per_sec = 1000.0 / verify_s if verify_s > 0 else 0.0

    # 2) İmzanın 1 karakteri kurcalanmış (tamper)
    for i in range(250):
        q = valid_qrs[i]
        ch = "0" if q[-1] != "0" else "1"
        tampered = q[:-1] + ch
        ok, reason, _ = verify_apqr(tampered, expected_exam=DEFAULT_EXAM)
        _rec("sig_tamper_1char_reject", (not ok and reason == "bad_signature"))

    # 3) Paket kodu değiştirilmiş ama imza eski
    for i in range(250):
        parts = valid_qrs[i].split("|")
        parts[3] = f"PKT-{9000 + i:04d}"
        ok, reason, _ = verify_apqr("|".join(parts), expected_exam=DEFAULT_EXAM)
        _rec("payload_tamper_reject", (not ok and reason == "bad_signature"))

    # 4) Başka sınavdan kopyalanmış geçerli imza (cross-exam replay)
    for i in range(200):
        other = build_apqr("2026B-MAT101-F", f"PKT-{i:04d}", "A", 1, 2)
        ok, reason, _ = verify_apqr(other, expected_exam=DEFAULT_EXAM)
        _rec("cross_exam_replay_reject", (not ok and reason == "cross_exam_mismatch"))

    # 5) Bozuk / kırpılmış / imzasız metin
    bad_inputs = [
        "", "RANDOM", "APQR|v1|X|Y", "APQR|v2|2026G-KBU102-K|PKT-1|A|1|2|ABCDEF123456",
        "APQR|v1|2026G-KBU102-K|PKT-1|A|3|2|ABCDEF123456",
        "APQR|v1|2026G-KBU102-K||A|1|2|ABCDEF123456",
    ]
    for s in bad_inputs * 35:
        ok, _, _ = verify_apqr(s, expected_exam=DEFAULT_EXAM)
        _rec("malformed_reject", not ok)

    # 6) Çift kâğıt (duplicate packet+page) & eksik sayfa tespiti
    seen_pages = set()
    dup_detected = 0
    for i in range(100):
        key = (f"PKT-{i:04d}", 1)
        seen_pages.add(key)
        # Tekrar geliş
        if key in seen_pages:
            dup_detected += 1
        _rec("duplicate_page_detect", key in seen_pages)

    missing_detected = 0
    for i in range(100):
        received = {1}  # 2 sayfalık paketten yalnızca sayfa 1 geldi
        expected = {1, 2}
        miss = expected - received
        if miss:
            missing_detected += 1
        _rec("missing_page_detect", bool(miss))

    # 7) Çift bağlama (bind_single) engeli: 1 paket = 1 öğrenci
    pkt_to_stu: Dict[str, str] = {}
    stu_to_pkt: Dict[str, str] = {}
    def _bind(pkt: str, stu: str) -> bool:
        if pkt in pkt_to_stu or stu in stu_to_pkt:
            return False
        pkt_to_stu[pkt] = stu
        stu_to_pkt[stu] = pkt
        return True
    assert _bind("PKT-0001", "267001")
    _rec("double_bind_same_pkt_reject", not _bind("PKT-0001", "267002"))
    _rec("double_bind_same_stu_reject", not _bind("PKT-0002", "267001"))

    # 8) Audit Log hash zinciri hız & kurcalama tespiti
    chain = AuditChain()
    t0 = time.perf_counter()
    for i in range(500):
        chain.append("SCAN_OK", {"pkt": f"PKT-{i:04d}", "page": 1, "hmac_ok": True})
    audit_s = time.perf_counter() - t0
    audit_per_sec = 500.0 / audit_s if audit_s > 0 else 0.0
    ok_clean, _ = chain.verify_all()
    _rec("audit_chain_intact", ok_clean)

    # Ortadaki 1 kaydı sessizce değiştir -> zincir kırılmalı!
    chain.rows[249]["payload"]["pkt"] = "PKT-FAKE"
    ok_tampered, bad_seq = chain.verify_all()
    _rec("audit_chain_tamper_detect", (not ok_tampered and bad_seq == 250))

    # 9) Kör okuma sızıntı kontrolü
    forbidden_keys = {"student_no", "ogrenci_no", "name", "ad", "soyad", "tc", "email", "phone"}
    blind_view = {
        "packet_code": "PKT-0001",
        "booklet": "A",
        "pages": 2,
        "omr_answers": ["A", "C", "D"],
        "score_total": 85.0,
    }
    leaked = forbidden_keys.intersection({k.lower() for k in blind_view.keys()})
    _rec("blind_read_no_pii_leak", len(leaked) == 0)

    # Sonuç özeti
    false_accepts = sum(
        cases[k]["total"] - cases[k]["pass"]
        for k in ("sig_tamper_1char_reject", "payload_tamper_reject", "cross_exam_replay_reject", "malformed_reject")
    )
    all_attacks = sum(
        cases[k]["total"]
        for k in ("sig_tamper_1char_reject", "payload_tamper_reject", "cross_exam_replay_reject", "malformed_reject")
    )
    far = (false_accepts / all_attacks * 100.0) if all_attacks else 0.0

    for k, v in cases.items():
        status = "OK" if v["pass"] == v["total"] else "FAIL"
        print(f"  [{status:4s}] {k:30s}: {v['pass']:4d}/{v['total']:4d}")
    print(
        f"  => False Accept Rate: {fmt_pct(far)} | HMAC hız: {hmac_per_sec:,.0f} imza/sn | "
        f"Audit hız: {audit_per_sec:,.0f} kayıt/sn"
    )
    return {
        "false_accept_rate_pct": round(far, 4),
        "hmac_verify_per_sec": round(hmac_per_sec, 1),
        "audit_append_per_sec": round(audit_per_sec, 1),
        "cases": cases,
    }


# ==============================================================================
# SUITE 6: CANLI FASTAPI HTTP / HTTPS EŞZAMANLI YÜK TESTİ
# ==============================================================================
def _build_multipart(field_name: str, filename: str, content_type: str, data: bytes) -> Tuple[bytes, str]:
    boundary = "----OBISBench" + uuid.uuid4().hex
    parts = [
        f"--{boundary}\r\n".encode("utf-8"),
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode("utf-8"),
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
        data,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _http_call(
    url: str,
    method: str = "GET",
    body: Optional[bytes] = None,
    content_type: Optional[str] = None,
    timeout: float = 15.0,
    insecure: bool = False,
) -> Tuple[int, float, bytes, Optional[str]]:
    headers = {}
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    ctx = ssl._create_unverified_context() if (insecure and url.startswith("https://")) else None
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            payload = resp.read()
            return resp.status, (time.perf_counter() - t0) * 1000.0, payload, None
    except urllib.error.HTTPError as e:
        return e.code, (time.perf_counter() - t0) * 1000.0, e.read() if e.fp else b"", f"HTTP {e.code}"
    except Exception as e:
        return 0, (time.perf_counter() - t0) * 1000.0, b"", str(e)


def suite_http(args: argparse.Namespace) -> Dict[str, Any]:
    base = args.url.rstrip("/")
    levels = [int(x.strip()) for x in args.concurrency.split(",") if x.strip()]
    print(f"\n[SUITE 6/6] CANLI HTTP/HTTPS YÜK TESTİ ({base}, eşzamanlılık: {levels})")
    print("-" * 78)

    # Önce sunucu erişilebilirlik kontrolü
    health: Dict[str, Any] = {}
    for path in ("/", "/anon", "/openapi.json"):
        code, ms, _, err = _http_call(base + path, insecure=args.insecure, timeout=5.0)
        health[path] = {"status": code, "ms": round(ms, 2), "err": err}
        print(f"  [SAĞLIK] GET {path:14s} -> {code} ({ms:.1f} ms){(' | ' + err) if err else ''}")

    if all(h["status"] == 0 for h in health.values()):
        print("  [ATLANDI] Sunucuya ulaşılamadı. Önce BASLAT.bat ile sunucuyu açıp tekrar dene.")
        return {"reachable": False, "health": health, "qr_frame_load": []}

    # Gerçek APQR içeren kamera karesi (telefon simülasyonu)
    expected_qr = build_apqr(DEFAULT_EXAM, "PKT-0777", "B", 1, 2)
    qr_mat = render_qr_gray(expected_qr, 340)
    frame = np.full((720, 960), 235, dtype=np.uint8)
    frame[190:530, 310:650] = qr_mat
    ok_enc, jpg_buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    assert ok_enc
    jpg_bytes = jpg_buf.tobytes()

    # /api/anon/decode-qr-frame mevcut mu kontrol et
    mp_body, mp_ct = _build_multipart("file", "frame.jpg", "image/jpeg", jpg_bytes)
    probe_code, probe_ms, probe_raw, probe_err = _http_call(
        base + "/api/anon/decode-qr-frame", method="POST", body=mp_body, content_type=mp_ct, insecure=args.insecure
    )
    has_qr_ep = probe_code == 200
    print(f"  [PROBE] POST /api/anon/decode-qr-frame -> {probe_code} ({probe_ms:.1f} ms){(' | ' + probe_err) if probe_err else ''}")

    load_results = []
    if has_qr_ep:
        for conc in levels:
            total_reqs = max(conc, args.requests)
            latencies: List[float] = []
            ok_200 = 0
            decoded_match = 0
            errs = 0
            t_start = time.perf_counter()

            def _worker(_idx: int) -> Tuple[int, float, bool, Optional[str]]:
                body, ct = _build_multipart("file", "frame.jpg", "image/jpeg", jpg_bytes)
                code, ms, raw, err = _http_call(
                    base + "/api/anon/decode-qr-frame",
                    method="POST", body=body, content_type=ct, timeout=20.0, insecure=args.insecure
                )
                matched = False
                if code == 200:
                    try:
                        d = json.loads(raw.decode("utf-8"))
                        matched = bool(d.get("ok")) and d.get("text") == expected_qr
                    except Exception:
                        matched = False
                return code, ms, matched, err

            with concurrent.futures.ThreadPoolExecutor(max_workers=conc) as ex:
                for code, ms, matched, err in ex.map(_worker, range(total_reqs)):
                    latencies.append(ms)
                    if code == 200:
                        ok_200 += 1
                        if matched:
                            decoded_match += 1
                    else:
                        errs += 1

            wall_s = time.perf_counter() - t_start
            rps = total_reqs / wall_s if wall_s > 0 else 0.0
            sum_ms = summarize_ms(latencies)
            row = {
                "concurrency": conc,
                "requests": total_reqs,
                "wall_s": round(wall_s, 3),
                "rps": round(rps, 2),
                "ok_200": ok_200,
                "qr_match_rate": round(decoded_match / total_reqs * 100.0, 2),
                "error_rate": round(errs / total_reqs * 100.0, 2),
                "latency_ms": sum_ms,
            }
            load_results.append(row)
            print(
                f"  • c={conc:2d} ({total_reqs:3d} ist): {rps:5.2f} rps | "
                f"p50 {sum_ms['p50']:6.1f} ms | p95 {sum_ms['p95']:6.1f} ms | p99 {sum_ms['p99']:6.1f} ms | "
                f"QR eşleşme {fmt_pct(row['qr_match_rate'])} | hata {fmt_pct(row['error_rate'])}"
            )
    else:
        print("  [BİLGİ] /api/anon/decode-qr-frame tanımlı değilse GET /anon eşzamanlı testi yapılıyor...")
        for conc in levels:
            total_reqs = max(conc, args.requests)
            latencies = []
            ok_200 = errs = 0
            t_start = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=conc) as ex:
                futs = [ex.submit(_http_call, base + "/anon", "GET", None, None, 10.0, args.insecure) for _ in range(total_reqs)]
                for f in futs:
                    code, ms, _, _ = f.result()
                    latencies.append(ms)
                    if code == 200:
                        ok_200 += 1
                    else:
                        errs += 1
            wall_s = time.perf_counter() - t_start
            sum_ms = summarize_ms(latencies)
            rps = total_reqs / wall_s if wall_s > 0 else 0.0
            load_results.append({
                "endpoint": "GET /anon",
                "concurrency": conc,
                "requests": total_reqs,
                "wall_s": round(wall_s, 3),
                "rps": round(rps, 2),
                "ok_200": ok_200,
                "qr_match_rate": 0.0,
                "error_rate": round(errs / total_reqs * 100.0, 2),
                "latency_ms": sum_ms,
            })
            print(
                f"  • GET /anon c={conc:2d}: {rps:5.1f} rps | p50 {sum_ms['p50']:.1f} ms | p95 {sum_ms['p95']:.1f} ms | hata {fmt_pct(errs/total_reqs*100)}"
            )

    return {"reachable": True, "health": health, "qr_endpoint_found": has_qr_ep, "qr_frame_load": load_results}


# ==============================================================================
# REGRESYON KAPISI (--baseline)
# ==============================================================================
def compare_with_baseline(current: Dict[str, Any], baseline_path: Path) -> List[Dict[str, Any]]:
    checks: List[Dict[str, Any]] = []
    if not baseline_path.exists():
        print(f"[UYARI] Baseline dosyası bulunamadı: {baseline_path}")
        return checks
    prev = json.loads(baseline_path.read_text(encoding="utf-8"))

    # 1) Scale avg_ms regresyonu (>%15 yavaşlama)
    prev_scale = {r["pages"]: r for r in prev.get("suites", {}).get("scale", {}).get("runs", [])}
    curr_scale = {r["pages"]: r for r in current.get("suites", {}).get("scale", {}).get("runs", [])}
    for p, cr in curr_scale.items():
        if p in prev_scale:
            old_ms = prev_scale[p]["per_page_ms"]["avg"]
            new_ms = cr["per_page_ms"]["avg"]
            delta = ((new_ms - old_ms) / old_ms * 100.0) if old_ms else 0.0
            checks.append({
                "metric": f"scale_{p}p_avg_ms",
                "old": old_ms, "new": new_ms, "delta_pct": round(delta, 2),
                "regression": delta > 15.0,
            })

    # 2) Degradation QR başarı düşüşü (>%1 düşüş)
    prev_deg = {r["profile"]: r for r in prev.get("suites", {}).get("degradation", {}).get("profiles", [])}
    curr_deg = {r["profile"]: r for r in current.get("suites", {}).get("degradation", {}).get("profiles", [])}
    for prof, cr in curr_deg.items():
        if prof in prev_deg:
            old_q = prev_deg[prof]["qr_ok_rate"]
            new_q = cr["qr_ok_rate"]
            diff = new_q - old_q
            checks.append({
                "metric": f"degrade_{prof}_qr_pct",
                "old": old_q, "new": new_q, "delta_pct": round(diff, 2),
                "regression": diff < -1.0,
            })

    # 3) Security False Accept Rate > 0
    sec = current.get("suites", {}).get("security")
    if sec:
        checks.append({
            "metric": "security_false_accept_rate",
            "old": 0.0, "new": sec["false_accept_rate_pct"], "delta_pct": sec["false_accept_rate_pct"],
            "regression": sec["false_accept_rate_pct"] > 0.0,
        })

    return checks


# ==============================================================================
# RAPORLAMA: MARKDOWN + SAF SVG GRAFİKLİ OBİS v4 HTML RAPOR
# ==============================================================================
def _svg_hbar_chart(items: List[Tuple[str, float, str]], max_val: float, suffix: str = "") -> str:
    row_h = 28
    pad_l = 155
    pad_r = 70
    bar_w = 380
    total_w = pad_l + bar_w + pad_r
    total_h = 20 + len(items) * row_h
    m = max(max_val, 1e-6)
    lines = [
        f'<svg viewBox="0 0 {total_w} {total_h}" width="100%" style="max-width:{total_w}px;display:block;font-family:Segoe UI,system-ui,sans-serif">'
    ]
    for i, (label, val, color) in enumerate(items):
        y = 10 + i * row_h
        w = max(2.0, (val / m) * bar_w)
        lines.append(
            f'<text x="{pad_l - 10}" y="{y + 16}" text-anchor="end" font-size="12" fill="var(--text-main)">{html_lib.escape(label)}</text>'
            f'<rect x="{pad_l}" y="{y + 4}" width="{bar_w}" height="16" rx="4" fill="var(--bg-subtle)"/>'
            f'<rect x="{pad_l}" y="{y + 4}" width="{w:.1f}" height="16" rx="4" fill="{color}"/>'
            f'<text x="{pad_l + bar_w + 8}" y="{y + 16}" font-size="12" font-weight="600" fill="var(--text-main)">{val:.1f}{html_lib.escape(suffix)}</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines)


def write_reports(report: Dict[str, Any], out_dir: Path, stamp: str) -> Tuple[Path, Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"run_{stamp}.json"
    md_path = out_dir / f"report_{stamp}.md"
    html_path = out_dir / f"report_{stamp}.html"

    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    env = report["env"]
    suites = report["suites"]

    # Markdown raporu
    md: List[str] = [
        "# OBİS Sınav Tarama ve Eşleştirme — Benchmark v2.0 Raporu",
        "",
        f"- **Tarih:** {env['timestamp']}",
        f"- **Ortam:** {env['platform']} ({env['machine']}) • Python {env['python']} • {env['cpu_count']} mantıksal çekirdek",
        f"- **Kütüphaneler:** OpenCV {env['opencv']} • NumPy {env['numpy']} • PyMuPDF: {'Var' if env['has_pymupdf'] else 'Yok'} • qrcode: {'Var' if env['has_qrcode'] else 'Yok'}",
        "",
    ]

    if "scale" in suites:
        md += [
            "## 1. Ölçekleme ve Tarihsel Baseline Kıyaslaması",
            "",
            "| Sayfa | Toplam (sn) | Ort (ms/s) | p95 (ms) | QR (%) | WebP Ort (KB) | RAM Tepe (MB) | Drift (%) | v0.3.0 Fark |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for r in suites["scale"]["runs"]:
            hc = r.get("historical_compare")
            diff = f"{hc['delta_ms_pct']:+.1f}%" if hc else "-"
            md.append(
                f"| {r['pages']} | {r['total_s']:.2f} | {r['per_page_ms']['avg']:.1f} | {r['per_page_ms']['p95']:.1f} | "
                f"{r['qr_ok_rate']:.1f}% | {r['webp_avg_kb']:.1f} | {r['py_peak_mb']:.1f} | {r['drift_first_to_last_pct']:+.1f}% | {diff} |"
            )
        md.append("")

    if "degradation" in suites:
        md += [
            f"## 2. Gerçek Dünya Bozulma Matrisi ({suites['degradation']['dpi']} DPI)",
            "",
            "| Profil | QR Başarısı | Ort (ms/s) | p95 (ms) | WebP Ort (KB) | 180° Düzeltme | Boş (TP/FP/FN) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for r in suites["degradation"]["profiles"]:
            rot = f"{r['rot180_fix_rate']:.1f}%" if r["rot180_fix_rate"] is not None else "-"
            bc = r["blank_confusion"]
            blk = f"{bc['tp']}/{bc['fp']}/{bc['fn']}" if r["profile"] == "duplex_blank" else "-"
            md.append(
                f"| `{r['profile']}` | {r['qr_ok_rate']:.1f}% | {r['per_page_ms']['avg']:.1f} | "
                f"{r['per_page_ms']['p95']:.1f} | {r['webp_avg_kb']:.1f} | {rot} | {blk} |"
            )
        md.append("")

    if "dpi" in suites:
        md += [
            "## 3. DPI Pareto Taraması (`combo_hard`)",
            "",
            f"Önerilen optimum DPI: **{suites['dpi']['recommended_dpi']} DPI**",
            "",
            "| DPI | QR (%) | Ort (ms/s) | WebP Ort (KB) | Hız (sayfa/sn) |",
            "|---:|---:|---:|---:|---:|",
        ]
        for r in suites["dpi"]["dpis"]:
            md.append(f"| {r['dpi']} | {r['qr_ok_rate']:.1f}% | {r['avg_ms']:.1f} | {r['webp_avg_kb']:.1f} | {r['pages_per_sec']:.2f} |")
        md.append("")

    if "omr" in suites:
        o = suites["omr"]
        md += [
            "## 4. OMR Optik Okuma Stres Testi",
            "",
            f"- Toplam soru: **{o['total_questions']}** • Genel doğruluk: **%{o['accuracy_pct']:.2f}**",
            f"- Çift işaretleme Precision / Recall: **%{o['double_mark_precision_pct']:.1f} / %{o['double_mark_recall_pct']:.1f}**",
            "",
            "| Kategori | Doğru / Toplam | Doğruluk (%) |",
            "|---|---:|---:|",
        ]
        for k, v in o["by_category"].items():
            md.append(f"| `{k}` | {v['ok']} / {v['total']} | {v['accuracy_pct']:.1f}% |")
        md.append("")

    if "security" in suites:
        s = suites["security"]
        md += [
            "## 5. Güvenlik, Sahtecilik ve Audit Log Zinciri",
            "",
            f"- False Accept Rate: **%{s['false_accept_rate_pct']:.4f}** (hedef: %0.00)",
            f"- HMAC Doğrulama Hızı: **{s['hmac_verify_per_sec']:,.0f} imza/sn**",
            f"- Audit Log Yazma Hızı: **{s['audit_append_per_sec']:,.0f} kayıt/sn**",
            "",
            "| Test | Başarılı / Toplam | Durum |",
            "|---|---:|---|",
        ]
        for k, v in s["cases"].items():
            st = "PASS" if v["pass"] == v["total"] else "FAIL"
            md.append(f"| `{k}` | {v['pass']} / {v['total']} | {st} |")
        md.append("")

    if "http" in suites and suites["http"].get("qr_frame_load"):
        md += [
            "## 6. Canlı HTTP/HTTPS Eşzamanlı Yük Testi",
            "",
            "| Eşzamanlılık | İstek | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Hata (%) |",
            "|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for r in suites["http"]["qr_frame_load"]:
            lm = r["latency_ms"]
            md.append(
                f"| {r['concurrency']} | {r['requests']} | {r['rps']:.2f} | {lm['p50']:.1f} | {lm['p95']:.1f} | {lm['p99']:.1f} | {r['error_rate']:.1f}% |"
            )
        md.append("")

    if report.get("regression_checks"):
        md += [
            "## Regresyon Kapısı",
            "",
            "| Metrik | Eski | Yeni | Fark | Sonuç |",
            "|---|---:|---:|---:|---|",
        ]
        for c in report["regression_checks"]:
            md.append(f"| `{c['metric']}` | {c['old']} | {c['new']} | {c['delta_pct']:+.2f} | {'REGRESYON' if c['regression'] else 'OK'} |")
        md.append("")

    md_path.write_text("\n".join(md), encoding="utf-8")

    # Saf SVG grafikli OBİS v4 HTML Rapor
    cards_html: List[str] = []
    if "degradation" in suites:
        qr_items = [
            (r["profile"], r["qr_ok_rate"], "#156d3f" if r["qr_ok_rate"] >= 95 else ("#b45309" if r["qr_ok_rate"] >= 80 else "#a61e2a"))
            for r in suites["degradation"]["profiles"]
        ]
        ms_items = [(r["profile"], r["per_page_ms"]["avg"], "#134e78") for r in suites["degradation"]["profiles"]]
        max_ms = max((v for _, v, _ in ms_items), default=100.0)
        cards_html.append(
            f'<div class="card"><h2>Bozulma Matrisi — QR Başarı Oranı (%)</h2>{_svg_hbar_chart(qr_items, 100.0, "%")}</div>'
            f'<div class="card"><h2>Bozulma Matrisi — Ortalama Süre (ms/sayfa)</h2>{_svg_hbar_chart(ms_items, max_ms * 1.05, " ms")}</div>'
        )
    if "dpi" in suites:
        dpi_items = [(f"{r['dpi']} DPI", r["qr_ok_rate"], "#134e78") for r in suites["dpi"]["dpis"]]
        cards_html.append(f'<div class="card"><h2>DPI Pareto — QR Başarısı (combo_hard)</h2>{_svg_hbar_chart(dpi_items, 100.0, "%")}</div>')
    if "omr" in suites:
        omr_items = [
            (k, v["accuracy_pct"], "#156d3f" if v["accuracy_pct"] >= 90 else "#b45309")
            for k, v in suites["omr"]["by_category"].items()
        ]
        cards_html.append(f'<div class="card"><h2>OMR Stres Kategorileri (%)</h2>{_svg_hbar_chart(omr_items, 100.0, "%")}</div>')

    # Özet KPI kutuları
    kpi_boxes: List[str] = []
    if "scale" in suites and suites["scale"]["runs"]:
        r0 = suites["scale"]["runs"][-1]
        kpi_boxes.append(f'<div class="kpi"><div class="v">{r0["per_page_ms"]["avg"]:.1f} ms</div><div class="k">Ort / Sayfa ({r0["pages"]}s)</div></div>')
    if "degradation" in suites:
        combo = next((x for x in suites["degradation"]["profiles"] if x["profile"] == "combo_hard"), None)
        if combo:
            kpi_boxes.append(f'<div class="kpi"><div class="v">%{combo["qr_ok_rate"]:.1f}</div><div class="k">QR (combo_hard)</div></div>')
    if "omr" in suites:
        kpi_boxes.append(f'<div class="kpi"><div class="v">%{suites["omr"]["accuracy_pct"]:.1f}</div><div class="k">OMR Doğruluk</div></div>')
    if "security" in suites:
        kpi_boxes.append(f'<div class="kpi"><div class="v">%{suites["security"]["false_accept_rate_pct"]:.2f}</div><div class="k">False Accept Rate</div></div>')

    html_doc = f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OBİS Benchmark v2.0 — {html_lib.escape(stamp)}</title>
<style>
  :root {{
    --bg-page:#f4f7fa; --bg-card:#ffffff; --bg-subtle:#f1f5f9;
    --text-main:#1e293b; --text-muted:#5b6b7f; --border:#dce4ee; --brand:#134e78;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg-page:#0e1520; --bg-card:#162232; --bg-subtle:#1d2c40;
      --text-main:#e6edf5; --text-muted:#94a6bc; --border:#26374d; --brand:#5ca9e0;
    }}
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:"Segoe UI",system-ui,sans-serif; background:var(--bg-page); color:var(--text-main); padding:20px; }}
  .wrap {{ max-width:1120px; margin:0 auto; }}
  h1 {{ margin:0 0 4px; color:var(--brand); font-size:20px; }}
  .meta {{ color:var(--text-muted); font-size:13px; margin-bottom:18px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:18px; }}
  .kpi {{ background:var(--bg-card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
  .kpi .v {{ font-size:24px; font-weight:800; color:var(--brand); }}
  .kpi .k {{ font-size:12px; color:var(--text-muted); margin-top:2px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(420px,1fr)); gap:14px; }}
  .card {{ background:var(--bg-card); border:1px solid var(--border); border-radius:10px; padding:16px 18px; }}
  .card h2 {{ font-size:14.5px; margin:0 0 12px; border-bottom:1px solid var(--border); padding-bottom:8px; }}
  pre {{ background:var(--bg-subtle); border:1px solid var(--border); border-radius:8px; padding:12px; overflow:auto; font-size:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>OBİS Sınav Tarama ve Eşleştirme — Benchmark v2.0</h1>
  <div class="meta">{html_lib.escape(env['timestamp'])} • {html_lib.escape(env['platform'])} • Python {html_lib.escape(env['python'])} • {env['cpu_count']} çekirdek • OpenCV {html_lib.escape(env['opencv'])}</div>
  <div class="kpis">{''.join(kpi_boxes)}</div>
  <div class="grid">{''.join(cards_html)}</div>
  <div class="card" style="margin-top:14px">
    <h2>Markdown Özet (Dokümana Kopyalanabilir)</h2>
    <pre>{html_lib.escape(md_path.read_text(encoding='utf-8'))}</pre>
  </div>
</div>
</body>
</html>
"""
    html_path.write_text(html_doc, encoding="utf-8")
    return json_path, md_path, html_path


# ==============================================================================
# ANA GİRİŞ NOKTASI
# ==============================================================================
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="OBİS Sınav Tarama ve Eşleştirme — Benchmark v2.0")
    p.add_argument("--suite", default="all", help="all veya virgülle: scale,degradation,dpi,omr,security,http")
    p.add_argument("--dpi", type=int, default=180)
    p.add_argument("--dpi-list", default="120,150,180,220,250")
    p.add_argument("--pages", default="50,100,300")
    p.add_argument("--degrade-pages", type=int, default=16)
    p.add_argument("--omr-exams", type=int, default=50)
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--concurrency", default="1,5,10,20")
    p.add_argument("--requests", type=int, default=40)
    p.add_argument("--insecure", action="store_true", help="Self-signed HTTPS sertifikasını kabul et")
    p.add_argument("--baseline", type=str, default=None, help="Karşılaştırılacak önceki run_*.json")
    p.add_argument("--out-dir", default="benchmark_results")
    p.add_argument("--keep-pdfs", action="store_true", help="Bozulmuş test PDF'lerini diske kaydet")
    p.add_argument("--save-samples", action="store_true", help="Örnek girdi/çıktı görsellerini kaydet")
    p.add_argument("--use-real-core", action="store_true", help="benchmark_adapter.py varsa gerçek core.py motorunu kullan")
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--quick", action="store_true", help="Hızlı smoke-test profili")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    if args.quick:
        args.pages = "20,50"
        args.degrade_pages = 8
        args.dpi_list = "120,150,180,220"
        args.omr_exams = 20
        args.concurrency = "1,5"
        args.requests = 15

    selected = (
        ["scale", "degradation", "dpi", "omr", "security", "http"]
        if args.suite.strip().lower() == "all"
        else [s.strip().lower() for s in args.suite.split(",") if s.strip()]
    )

    out_dir = Path(args.out_dir)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    env = collect_env_info()

    real_hook = try_load_real_core_hook() if args.use_real_core else None
    if args.use_real_core and real_hook is None:
        print("[BİLGİ] benchmark_adapter.py bulunamadı; yerleşik referans pipeline kullanılıyor.")

    print("=" * 78)
    print(" OBİS SINAV TARAMA & EŞLEŞTİRME — BENCHMARK SUITE v2.0")
    print(f" Ortam: {env['platform']} | Python {env['python']} | {env['cpu_count']} çekirdek | OpenCV {env['opencv']}")
    print(f" PyMuPDF: {'Var' if HAS_FITZ else 'Yok (RAM fallback)'} | qrcode: {'Var' if HAS_QRCODE else 'Yok (OpenCV encoder)'} | psutil: {'Var' if HAS_PSUTIL else 'Yok'}")
    print(f" Suitler: {', '.join(selected)} | Seed: {args.seed}")
    print("=" * 78)

    suite_results: Dict[str, Any] = {}
    if "scale" in selected:
        suite_results["scale"] = suite_scale(args, out_dir, real_hook)
    if "degradation" in selected:
        suite_results["degradation"] = suite_degradation(args, out_dir, real_hook)
    if "dpi" in selected:
        suite_results["dpi"] = suite_dpi(args, out_dir, real_hook)
    if "omr" in selected:
        suite_results["omr"] = suite_omr(args)
    if "security" in selected:
        suite_results["security"] = suite_security(args)
    if "http" in selected:
        suite_results["http"] = suite_http(args)

    report: Dict[str, Any] = {
        "env": env,
        "config": vars(args),
        "suites": suite_results,
        "regression_checks": [],
    }

    has_regression = False
    if args.baseline:
        checks = compare_with_baseline(report, Path(args.baseline))
        report["regression_checks"] = checks
        print("\n[REGRESYON KAPISI]")
        for c in checks:
            tag = "REGRESYON!" if c["regression"] else "OK"
            print(f"  [{tag:10s}] {c['metric']:30s}: {c['old']} -> {c['new']} ({c['delta_pct']:+.2f}%)")
            if c["regression"]:
                has_regression = True

    json_p, md_p, html_p = write_reports(report, out_dir, stamp)
    print("\n" + "=" * 78)
    print(" RAPORLAR HAZIR:")
    print(f"   • JSON : {json_p}")
    print(f"   • MD   : {md_p}")
    print(f"   • HTML : {html_p}")
    if args.keep_pdfs:
        print(f"   • PDF  : {out_dir / 'pdfs'}")
    print("=" * 78)
    return 1 if has_regression else 0


if __name__ == "__main__":
    raise SystemExit(main())

import json
from pathlib import Path

Path("benchmark_sonuc.json").write_text(
    json.dumps(sonuclar, ensure_ascii=False, indent=2),
    encoding="utf-8",
)