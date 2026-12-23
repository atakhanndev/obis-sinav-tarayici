import hashlib
import hmac
import html
import io
import json
import math
import os
import time
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import qrcode
from PIL import Image

SECRET_KEY = os.environ.get("OBIS_QR_SECRET", "dev-degistir-gizli-anahtar")

A4_W = 595.0
A4_H = 842.0
OMR_OPTIONS = ("A", "B", "C", "D", "E")
BLANK_INK_THRESHOLD = 0.0025  # %0,25 altı mürekkep yoğunluğu = boş arka sayfa
OMR_FILL_THRESHOLD = 0.38     # İç dairede %38+ koyu piksel = işaretli şık


def format_tr_points(val: float | int) -> str:
    """Puanı gereksiz .0 olmadan Türkçe ondalık biçimde döndürür."""
    d = Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def make_hash(
    exam_id: str,
    student_no: str,
    booklet: str,
    page_str: str,
    page_type_code: str = "",
) -> str:
    raw = (
        f"{exam_id}|{student_no}|{booklet}|{page_str}|{page_type_code}"
        if page_type_code
        else f"{exam_id}|{student_no}|{booklet}|{page_str}"
    )
    return hmac.new(
        SECRET_KEY.encode("utf-8"),
        raw.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:6]


def verify_hash(
    exam_id: str,
    student_no: str,
    booklet: str,
    page_str: str,
    incoming: str,
    page_type_code: str = "",
) -> bool:
    expected = make_hash(exam_id, student_no, booklet, page_str, page_type_code)
    return hmac.compare_digest(expected, incoming)


def make_qr_png(payload: dict) -> bytes:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=4,
    )
    qr.add_data(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def compute_omr_layout(page_q_nums: list[int]) -> dict:
    """
    PDF üretimi ile OpenCV okuyucunun birebir aynı koordinatları kullanması için
    A4 (595x842 pt) üzerinde optik kutucuk geometrisini hesaplar.
    """
    n = len(page_q_nums)
    card = (42.0, 178.0, 553.0, 786.0)
    header_y = 236.0
    rows = []

    if n <= 12:
        opt_xs = [210.0, 274.0, 338.0, 402.0, 466.0]
        dy = float(min(40, max(28, int(470 / max(1, n)))))
        start_y = 272.0
        radius = 10.5
        col_headers = [{"xs": opt_xs, "y": header_y}]
        for i, q_num in enumerate(page_q_nums):
            cy = start_y + i * dy
            rows.append(
                {
                    "q_num": q_num,
                    "label_rect": (56.0, cy - 10.0, 184.0, cy + 10.0),
                    "cy": cy,
                    "radius": radius,
                    "bubbles": {opt: (x, cy) for opt, x in zip(OMR_OPTIONS, opt_xs)},
                }
            )
    else:
        half = math.ceil(n / 2)
        left_xs = [114.0, 148.0, 182.0, 216.0, 250.0]
        right_xs = [368.0, 402.0, 436.0, 470.0, 504.0]
        dy = float(min(38, max(28, int(470 / max(1, half)))))
        start_y = 268.0
        radius = 8.5
        col_headers = [
            {"xs": left_xs, "y": header_y},
            {"xs": right_xs, "y": header_y},
        ]
        for i, q_num in enumerate(page_q_nums):
            is_right = i >= half
            row_idx = i - half if is_right else i
            cy = start_y + row_idx * dy
            xs = right_xs if is_right else left_xs
            lx0, lx1 = (298.0, 352.0) if is_right else (48.0, 98.0)
            rows.append(
                {
                    "q_num": q_num,
                    "label_rect": (lx0, cy - 9.0, lx1, cy + 9.0),
                    "cy": cy,
                    "radius": radius,
                    "bubbles": {opt: (x, cy) for opt, x in zip(OMR_OPTIONS, xs)},
                }
            )

    return {"card": card, "col_headers": col_headers, "rows": rows}


def resolve_booklet_answer_key(exam: dict, booklet: str) -> dict[str, str]:
    """Kitapçığa özel cevap anahtarını döndürür; yoksa ana answer_key'e düşer."""
    booklet_keys = exam.get("booklet_answer_keys") or {}
    if booklet in booklet_keys and booklet_keys[booklet]:
        return booklet_keys[booklet]
    return exam.get("answer_key") or {}


def _demo_student_marks(
    student_idx: int, page_q_nums: list[int], answer_key: dict[str, str]
) -> dict[int, list[str]]:
    """
    30 kişilik sınıf için deterministik ve gerçekçi doğru / yanlış / boş / çift işaret
    dağılımı üretir. Madde güçlüğü (p) ve ayırt edicilik (r) anlamlı çıkar.
    """
    # Öğrenci sırasına göre dağınık yetenek profili (0 = en zayıf, 29 = en güçlü)
    ability_order = (
        28, 22, 16, 19, 10, 26, 4, 15, 29, 12,
        7, 24, 2, 18, 13, 27, 9, 21, 0, 17,
        25, 11, 6, 23, 14, 8, 20, 5, 1, 3,
    )
    ability = ability_order[student_idx % len(ability_order)] / 29.0
    n_q = max(1, len(page_q_nums))
    marks: dict[int, list[str]] = {}

    for pos, q_num in enumerate(page_q_nums):
        correct = answer_key.get(str(q_num), OMR_OPTIONS[q_num % 5])
        c_idx = OMR_OPTIONS.index(correct) if correct in OMR_OPTIONS else 0
        wrong_1 = OMR_OPTIONS[(c_idx + 1) % 5]
        wrong_2 = OMR_OPTIONS[(c_idx + 2) % 5]
        wrong_3 = OMR_OPTIONS[(c_idx + 3) % 5]

        # Örneklemde 3 adet çift işaretleme (inceleme + elle düzeltme demosu için)
        if (student_idx % 30 == 3 and pos == 0) or (
            student_idx % 30 == 14 and pos == min(2, n_q - 1)
        ) or (student_idx % 30 == 25 and pos == min(1, n_q - 1)):
            marks[q_num] = [correct, wrong_2]
            continue

        # Soru güçlük eşiği: ilk soru daha kolay, son sorular daha zor
        diff_rank = (pos / (n_q - 1)) if n_q > 1 else 0.5
        threshold = 0.16 + 0.62 * diff_rank
        jitter = (((student_idx * 7 + pos * 13) % 11) - 5) * 0.032

        if ability + jitter >= threshold:
            marks[q_num] = [correct]
        elif (student_idx + pos * 3) % 9 == 0 and ability < 0.72:
            marks[q_num] = []  # Boş bırakılmış soru
        else:
            distractor = (wrong_1, wrong_2, wrong_3)[(student_idx + pos) % 3]
            marks[q_num] = [distractor]
    return marks


def _draw_omr_page(
    page: pymupdf.Page,
    page_q_nums: list[int],
    weights: list[float],
    css: str,
    marks: dict[int, list[str]] | None = None,
) -> None:
    layout = compute_omr_layout(page_q_nums)
    x0, y0, x1, y1 = layout["card"]

    page.draw_rect(pymupdf.Rect(x0, y0, x1, y1), color=(0.55, 0.60, 0.68), width=0.9)
    # 4 köşe hizalama kareleri
    sq = 9.0
    for rx, ry in (
        (x0 + 6, y0 + 6),
        (x1 - 6 - sq, y0 + 6),
        (x0 + 6, y1 - 6 - sq),
        (x1 - 6 - sq, y1 - 6 - sq),
    ):
        page.draw_rect(
            pymupdf.Rect(rx, ry, rx + sq, ry + sq),
            color=(0.08, 0.08, 0.08),
            fill=(0.08, 0.08, 0.08),
        )

    page.insert_htmlbox(
        pymupdf.Rect(x0 + 22, y0 + 8, x1 - 22, y0 + 36),
        '<p style="font-size:10.5pt;margin:0;text-align:center;"><b>OPTİK CEVAP FORMU (OMR)</b> — Her soru için tek bir daireyi koyu doldurunuz.</p>',
        css=css,
    )

    for hdr in layout["col_headers"]:
        hy = hdr["y"]
        for opt, cx in zip(OMR_OPTIONS, hdr["xs"]):
            page.insert_htmlbox(
                pymupdf.Rect(cx - 12, hy - 10, cx + 12, hy + 10),
                f'<p style="font-size:9.5pt;font-weight:bold;text-align:center;margin:0;color:#1e293b;">{opt}</p>',
                css=css,
            )

    for row in layout["rows"]:
        q_num = row["q_num"]
        pts = format_tr_points(weights[q_num - 1])
        lx0, ly0, lx1, ly1 = row["label_rect"]
        is_compact = len(page_q_nums) > 12
        label_txt = f"{q_num}. ({pts}p)" if is_compact else f"Soru {q_num} ({pts}p)"
        page.insert_htmlbox(
            pymupdf.Rect(lx0, ly0, lx1, ly1),
            f'<p style="font-size:{"8.5" if is_compact else "9.8"}pt;margin:0;"><b>{label_txt}</b></p>',
            css=css,
        )

        # Hafif yatay kılavuz çizgisi
        page.draw_line(
            pymupdf.Point(x0 + 16, row["cy"] + row["radius"] + 5),
            pymupdf.Point(x1 - 16, row["cy"] + row["radius"] + 5),
            color=(0.90, 0.92, 0.95),
            width=0.5,
        )

        chosen = set(marks.get(q_num, [])) if marks else set()
        r = row["radius"]
        for opt in OMR_OPTIONS:
            cx, cy = row["bubbles"][opt]
            page.draw_circle(
                pymupdf.Point(cx, cy),
                r,
                color=(0.15, 0.15, 0.15),
                fill=(1, 1, 1),
                width=1.1,
            )
            if opt in chosen:
                page.draw_circle(
                    pymupdf.Point(cx, cy),
                    r - 1.2,
                    color=(0.05, 0.05, 0.05),
                    fill=(0.07, 0.07, 0.07),
                    width=0.5,
                )


def _apply_shadow_and_rotate(page: pymupdf.Page, dpi: int = 180) -> bytes:
    """Telefon kamerası testi: sayfayı 180° çevirir ve çapraz gölge gradyanı uygular."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    gray = (
        np.frombuffer(pix.samples, dtype=np.uint8)
        .reshape(pix.height, pix.stride)[:, : pix.width]
        .copy()
    )
    rotated = cv2.rotate(gray, cv2.ROTATE_180)
    h, w = rotated.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    grad = 0.48 + 0.52 * (0.55 * (xx / max(1, w - 1)) + 0.45 * (yy / max(1, h - 1)))
    shadowed = np.clip(rotated.astype(np.float32) * grad, 0, 255).astype(np.uint8)

    buf = io.BytesIO()
    Image.fromarray(shadowed).save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def _make_blank_back_png() -> bytes:
    """Duplex boş arka sayfa simülasyonu (hafif tarayıcı tozu + kenar gölgesi)."""
    w, h = 1190, 1684
    arr = np.full((h, w), 252, dtype=np.uint8)
    rng = np.random.default_rng(42)
    ys = rng.integers(30, h - 30, size=32)
    xs = rng.integers(30, w - 30, size=32)
    for y, x in zip(ys, xs):
        arr[y : y + 2, x : x + 2] = 175
    arr[0:10, :] = 215
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def generate_exam_pdf(
    exam: dict,
    students: list[dict],
    include_broken_page: bool = True,
    simulate_marks: bool = True,
    include_blank_back: bool = True,
    include_shadow_rotated: bool = True,
) -> bytes:
    exam_id = exam["exam_id"]
    course_name = exam["course_name"]
    exam_type = exam["exam_type"]
    total_pages = int(exam["total_pages"])
    page_types = list(exam.get("page_types") or [exam_type] * total_pages)
    weights = list(exam.get("question_weights") or [25.0] * (total_pages * 2))
    q_pages = list(exam.get("question_pages") or [])
    answer_key = exam.get("answer_key") or {}

    if len(q_pages) != len(weights):
        per_page = max(1, math.ceil(len(weights) / total_pages))
        q_pages = [min(total_pages, (i // per_page) + 1) for i in range(len(weights))]

    css = """
    * { font-family: sans-serif; color: #111; }
    h2 { font-size: 13.5pt; margin: 0 0 5pt 0; }
    p { font-size: 9.8pt; margin: 3pt 0; line-height: 1.38; }
    .box { border: 1px solid #999; padding: 8pt; margin-top: 8pt; }
    """

    type_tr = {"CLASSIC": "Klasik", "TEST": "Test (OMR)", "MIXED": "Karma"}
    shadow_target_idx = 1 if len(students) >= 2 else 0
    blank_inserted = False

    with pymupdf.open() as doc:
        for idx, student in enumerate(students):
            booklet = "K" if exam_type == "CLASSIC" else ("A", "B", "C", "D")[idx % 4]
            for p_num in range(1, total_pages + 1):
                p_type = page_types[p_num - 1]
                t_code = "T" if p_type == "TEST" else "C"
                page_str = f"{p_num}/{total_pages}"
                payload = {
                    "e": exam_id,
                    "s": student["student_no"],
                    "b": booklet,
                    "p": page_str,
                    "t": t_code,
                    "h": make_hash(exam_id, student["student_no"], booklet, page_str, t_code),
                }
                qr_bytes = make_qr_png(payload)

                # Sayfa içeriğini ayrı temp sayfada çiz (gölge+180° testi için temiz)
                use_shadow = include_shadow_rotated and idx == shadow_target_idx and p_num == 1
                target_doc = pymupdf.open() if use_shadow else doc
                page = target_doc.new_page(width=A4_W, height=A4_H)

                header_html = f"""
                <h2>{html.escape(course_name)}</h2>
                <p><b>Sınav Kodu:</b> {html.escape(exam_id)} &nbsp;|&nbsp;
                   <b>Tür:</b> {type_tr.get(exam_type, exam_type)} ({ "OMR Test" if p_type == "TEST" else "Klasik" }) &nbsp;|&nbsp;
                   <b>Kitapçık:</b> {html.escape(booklet)}</p>
                <p><b>Öğrenci No:</b> {html.escape(student["student_no"])} &nbsp;|&nbsp;
                   <b>Ad Soyad:</b> {html.escape(student["full_name"])}</p>
                <p><b>Bölüm:</b> {html.escape(student["department"])} &nbsp;|&nbsp;
                   <b>Sayfa:</b> {page_str}</p>
                """
                page.insert_htmlbox(pymupdf.Rect(36, 26, 434, 152), header_html, css=css)

                # QR güvenli alan çerçevesi
                page.draw_rect(
                    pymupdf.Rect(444, 20, 566, 142),
                    color=(0.55, 0.60, 0.68),
                    width=0.8,
                    dashes="[3 2] 0",
                )
                page.insert_image(pymupdf.Rect(450, 26, 560, 136), stream=qr_bytes)
                page.insert_htmlbox(
                    pymupdf.Rect(436, 143, 574, 162),
                    '<p style="font-size:6.2pt;color:#64748b;text-align:center;margin:0;">Bu alana yazmayınız / zımbalamayınız</p>',
                    css=css,
                )

                page_q_nums = [i + 1 for i, qp in enumerate(q_pages) if qp == p_num]

                if p_type == "TEST" and page_q_nums:
                    active_key = resolve_booklet_answer_key(exam, booklet)
                    marks = _demo_student_marks(idx, page_q_nums, active_key) if simulate_marks else None
                    _draw_omr_page(page, page_q_nums, weights, css, marks=marks)
                elif page_q_nums:
                    area_h = max(48, int((520 - len(page_q_nums) * 28) / len(page_q_nums)))
                    boxes = []
                    for q_num in page_q_nums:
                        pts = format_tr_points(weights[q_num - 1])
                        boxes.append(
                            f"""
                            <div class="box">
                              <p><b>Soru {q_num} ({pts} puan):</b> Örnek klasik sınav sorusu — cevap alanı.</p>
                              <p style="color:#777; margin-top:{area_h}pt;">(Bu alan el yazısı cevap için ayrılmıştır.)</p>
                            </div>
                            """
                        )
                    page.insert_htmlbox(pymupdf.Rect(36, 174, 559, 804), "".join(boxes), css=css)
                else:
                    page.insert_htmlbox(
                        pymupdf.Rect(36, 174, 559, 804),
                        '<div class="box"><p style="color:#666;">Ek cevap ve not alanı.</p></div>',
                        css=css,
                    )

                if use_shadow:
                    target_doc.subset_fonts()
                    jpg_bytes = _apply_shadow_and_rotate(page, dpi=180)
                    target_doc.close()
                    out_page = doc.new_page(width=A4_W, height=A4_H)
                    out_page.insert_image(pymupdf.Rect(0, 0, A4_W, A4_H), stream=jpg_bytes)

                # İlk öğrencinin 1. sayfasından sonra duplex boş arka sayfa ekle
                if include_blank_back and not blank_inserted and idx == 0 and p_num == 1:
                    blank_inserted = True
                    b_page = doc.new_page(width=A4_W, height=A4_H)
                    b_page.insert_image(
                        pymupdf.Rect(0, 0, A4_W, A4_H), stream=_make_blank_back_png()
                    )

        if include_broken_page:
            extra = doc.new_page(width=A4_W, height=A4_H)
            extra_html = f"""
            <h2>{html.escape(course_name)} — YEDEK KAĞIT</h2>
            <p><b>Durum:</b> Bu örnek sayfada bilerek QR kod bırakılmamıştır.</p>
            <p>PDF yüklendiğinde bu sayfa otomatik olarak <b>Kontrol Bekleyenler</b> havuzuna düşer.</p>
            <p>Elle eşleştirme ekranından öğrenci, kitapçık (A/B/C/D/K) ve sayfa numarası seçip bağlayabilirsiniz.</p>
            """
            extra.insert_htmlbox(pymupdf.Rect(36, 40, 559, 300), extra_html, css=css)

        doc.subset_fonts()
        return doc.tobytes(garbage=3, deflate=True)


def illumination_normalize(gray_img: np.ndarray) -> np.ndarray:
    """
    Gölgeli ve düzensiz ışıklı telefon taramalarını hızlıca eşitler.
    1/4 ölçekte morphological closing ile metin/QR/baloncuğu silip arka planı tahmin eder.
    """
    h, w = gray_img.shape[:2]
    sw, sh = max(1, w // 4), max(1, h // 4)
    small = cv2.resize(gray_img, (sw, sh), interpolation=cv2.INTER_AREA)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
    bg_small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)
    bg_small = cv2.GaussianBlur(bg_small, (0, 0), sigmaX=3, sigmaY=3)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)
    bg = np.maximum(bg, 1)
    return cv2.divide(gray_img, bg, scale=255)


def measure_ink_ratio(gray_img: np.ndarray) -> float:
    """Dış %4 tarayıcı kenarını dışlayıp aydınlatma düzeltilmiş mürekkep oranını döndürür."""
    norm = illumination_normalize(gray_img)
    h, w = norm.shape[:2]
    my, mx = max(1, int(h * 0.04)), max(1, int(w * 0.04))
    crop = norm[my : h - my, mx : w - mx]
    return float(np.mean(crop < 165))


def _try_cv_qr(
    detector: cv2.QRCodeDetector, img: np.ndarray, enhanced: bool = False
) -> str | None:
    try:
        data, _, _ = detector.detectAndDecode(img)
        if data:
            return data
        _, thresh = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        data, _, _ = detector.detectAndDecode(thresh)
        if data:
            return data
        if enhanced:
            adapt = cv2.adaptiveThreshold(
                img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 10
            )
            data, _, _ = detector.detectAndDecode(adapt)
            if data:
                return data
    except cv2.error:
        pass
    return None


def decode_qr(gray_img: np.ndarray) -> tuple[str | None, np.ndarray, str, int, bool]:
    """
    1) 4 köşe ROI (ham/Otsu)
    2) 4 köşe ROI (aydınlatma normalizasyonu + adaptive threshold — telefon/gölge kurtarma)
    3) Tam sayfa yedek (ham/Otsu)
    4) Tam sayfa yedek (aydınlatma normalizasyonu)
    Dönüş: (qr_text, dik_goruntu, yontem, duzeltilen_aci, golge_iyilestirme_kullanildi_mi)
    """
    h, w = gray_img.shape[:2]
    detector = cv2.QRCodeDetector()
    ry = max(1, int(h * 0.36))
    rx = max(1, int(w * 0.44))

    def build_rois(src: np.ndarray):
        return [
            (src[0:ry, w - rx : w], None, 0),
            (src[h - ry : h, w - rx : w], cv2.ROTATE_90_COUNTERCLOCKWISE, 90),
            (src[h - ry : h, 0:rx], cv2.ROTATE_180, 180),
            (src[0:ry, 0:rx], cv2.ROTATE_90_CLOCKWISE, 270),
        ]

    # 1) Hızlı ham köşe ROI
    for crop, fix_rot, deg in build_rois(gray_img):
        cand = crop if fix_rot is None else cv2.rotate(crop, fix_rot)
        data = _try_cv_qr(detector, cand, enhanced=False)
        if data:
            upright = gray_img if fix_rot is None else cv2.rotate(gray_img, fix_rot)
            return data, upright, "roi_fast", deg, False

    # 2) Gölge/kontrast düzeltmeli köşe ROI
    norm_img = illumination_normalize(gray_img)
    for crop, fix_rot, deg in build_rois(norm_img):
        cand = crop if fix_rot is None else cv2.rotate(crop, fix_rot)
        data = _try_cv_qr(detector, cand, enhanced=True)
        if data:
            upright = gray_img if fix_rot is None else cv2.rotate(gray_img, fix_rot)
            return data, upright, "roi_enhanced", deg, True

    # 3) Tam sayfa ham yedek
    rotations = [
        (None, 0),
        (cv2.ROTATE_90_COUNTERCLOCKWISE, 90),
        (cv2.ROTATE_180, 180),
        (cv2.ROTATE_90_CLOCKWISE, 270),
    ]
    for fix_rot, deg in rotations:
        upright = gray_img if fix_rot is None else cv2.rotate(gray_img, fix_rot)
        data = _try_cv_qr(detector, upright, enhanced=False)
        if data:
            return data, upright, "full_fallback", deg, False

    # 4) Tam sayfa gölge/kontrast yedek
    for fix_rot, deg in rotations:
        norm_up = norm_img if fix_rot is None else cv2.rotate(norm_img, fix_rot)
        data = _try_cv_qr(detector, norm_up, enhanced=True)
        if data:
            upright = gray_img if fix_rot is None else cv2.rotate(gray_img, fix_rot)
            return data, upright, "full_enhanced", deg, True

    return None, gray_img, "none", 0, False


def read_omr_page(upright_gray: np.ndarray, page_q_nums: list[int]) -> dict[str, dict]:
    """
    Aydınlatma düzeltilmiş dik görüntüde sabit koordinatlı OMR kutucuklarını okur.
    Her soru için {marked, raw_status, ratios, manual_override} döndürür.
    """
    if not page_q_nums:
        return {}
    norm = illumination_normalize(upright_gray)
    h, w = norm.shape[:2]
    sx = w / A4_W
    sy = h / A4_H
    layout = compute_omr_layout(page_q_nums)
    results: dict[str, dict] = {}

    for row in layout["rows"]:
        q_num = row["q_num"]
        r_px = max(3, int(round(row["radius"] * 0.65 * min(sx, sy))))
        ratios: dict[str, float] = {}
        marked_opts: list[str] = []

        for opt in OMR_OPTIONS:
            cx_pt, cy_pt = row["bubbles"][opt]
            px = int(round(cx_pt * sx))
            py = int(round(cy_pt * sy))
            x0, x1 = max(0, px - r_px), min(w, px + r_px + 1)
            y0, y1 = max(0, py - r_px), min(h, py + r_px + 1)
            patch = norm[y0:y1, x0:x1]
            if patch.size == 0:
                ratios[opt] = 0.0
                continue
            yy, xx = np.ogrid[y0:y1, x0:x1]
            mask = (xx - px) ** 2 + (yy - py) ** 2 <= r_px ** 2
            ratio = float(np.mean(patch[mask] < 165)) if np.any(mask) else 0.0
            ratios[opt] = round(ratio, 3)
            if ratio >= OMR_FILL_THRESHOLD:
                marked_opts.append(opt)

        if len(marked_opts) == 0:
            raw_status = "BLANK"
            marked_val = None
        elif len(marked_opts) == 1:
            raw_status = "SINGLE"
            marked_val = marked_opts[0]
        else:
            raw_status = "MULTIPLE"
            marked_val = ",".join(marked_opts)

        results[str(q_num)] = {
            "marked": marked_val,
            "raw_status": raw_status,
            "ratios": ratios,
            "manual_override": False,
        }

    return results


def read_gray_unicode_safe(path: Path) -> np.ndarray:
    """Windows'ta Türkçe karakter içeren klasör yollarında cv2.imread sorununu önler."""
    with Image.open(path) as im:
        return np.array(im.convert("L"))


def extract_pages_from_pdf(
    pdf_bytes: bytes,
    output_dir: Path,
    batch_id: int,
    dpi: int = 180,
    skip_blank_pages: bool = True,
) -> tuple[list[dict], dict]:
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    roi_fast_hits = 0
    full_fallback_hits = 0
    enhanced_hits = 0
    rotated_hits = 0
    blank_skipped_hits = 0
    batch_start = time.perf_counter()

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for index, page in enumerate(doc, start=1):
            p_start = time.perf_counter()
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
            gray_img = (
                np.frombuffer(pix.samples, dtype=np.uint8)
                .reshape(pix.height, pix.stride)[:, : pix.width]
                .copy()
            )

            raw_qr, upright, method, rot_deg, enhanced_used = decode_qr(gray_img)
            ink_ratio = measure_ink_ratio(upright)
            is_blank = bool(skip_blank_pages and raw_qr is None and ink_ratio < BLANK_INK_THRESHOLD)

            if is_blank:
                blank_skipped_hits += 1
            else:
                if method in ("roi_fast", "roi_enhanced"):
                    roi_fast_hits += 1
                elif method in ("full_fallback", "full_enhanced"):
                    full_fallback_hits += 1
                if enhanced_used:
                    enhanced_hits += 1
                if rot_deg != 0:
                    rotated_hits += 1

            image_filename = f"b{batch_id}_p{index:04d}.webp"
            save_path = output_dir / image_filename
            Image.fromarray(upright).save(save_path, format="WEBP", quality=75)

            page_ms = round((time.perf_counter() - p_start) * 1000, 1)
            results.append(
                {
                    "batch_page": index,
                    "image_filename": image_filename,
                    "raw_qr": raw_qr,
                    "decode_method": method,
                    "rotation_deg": rot_deg,
                    "enhanced_used": enhanced_used,
                    "ink_percent": round(ink_ratio * 100.0, 3),
                    "is_blank": is_blank,
                    "decode_ms": page_ms,
                    "upright": upright,  # main.py içinde OMR okuyup bellekten atılır
                }
            )

    total_ms = round((time.perf_counter() - batch_start) * 1000, 1)
    page_count = len(results)
    metrics = {
        "total_ms": total_ms,
        "avg_ms_per_page": round(total_ms / page_count, 1) if page_count else 0.0,
        "roi_fast_hits": roi_fast_hits,
        "full_fallback_hits": full_fallback_hits,
        "enhanced_hits": enhanced_hits,
        "rotated_hits": rotated_hits,
        "blank_skipped_hits": blank_skipped_hits,
    }
    return results, metrics

    