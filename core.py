import hashlib
import hmac
import html
import io
import json
import os
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import qrcode
from PIL import Image

SECRET_KEY = os.environ.get("OBIS_QR_SECRET", "dev-degistir-gizli-anahtar")


def make_hash(exam_id: str, student_no: str, booklet: str, page_str: str) -> str:
    raw = f"{exam_id}|{student_no}|{booklet}|{page_str}"
    return hmac.new(
        SECRET_KEY.encode("utf-8"),
        raw.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:6]


def verify_hash(
    exam_id: str, student_no: str, booklet: str, page_str: str, incoming: str
) -> bool:
    expected = make_hash(exam_id, student_no, booklet, page_str)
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


def generate_exam_pdf(
    exam: dict, students: list[dict], include_broken_page: bool = True
) -> bytes:
    exam_id = exam["exam_id"]
    course_name = exam["course_name"]
    exam_type = exam["exam_type"]
    total_pages = int(exam["total_pages"])

    css = """
    * { font-family: sans-serif; color: #111; }
    h2 { font-size: 14pt; margin: 0 0 6pt 0; }
    p { font-size: 10pt; margin: 3pt 0; line-height: 1.4; }
    .box { border: 1px solid #999; padding: 8pt; margin-top: 10pt; }
    """

    with pymupdf.open() as doc:
        for idx, student in enumerate(students):
            booklet = "K" if exam_type == "CLASSIC" else ("A" if idx % 2 == 0 else "B")
            for p_num in range(1, total_pages + 1):
                page = doc.new_page(width=595, height=842)  # A4
                page_str = f"{p_num}/{total_pages}"
                payload = {
                    "e": exam_id,
                    "s": student["student_no"],
                    "b": booklet,
                    "p": page_str,
                    "h": make_hash(exam_id, student["student_no"], booklet, page_str),
                }
                qr_bytes = make_qr_png(payload)

                header_html = f"""
                <h2>{html.escape(course_name)}</h2>
                <p><b>Sınav Kodu:</b> {html.escape(exam_id)} &nbsp;|&nbsp;
                   <b>Tür:</b> {"Klasik" if exam_type == "CLASSIC" else "Test"} &nbsp;|&nbsp;
                   <b>Kitapçık:</b> {html.escape(booklet)}</p>
                <p><b>Öğrenci No:</b> {html.escape(student["student_no"])} &nbsp;|&nbsp;
                   <b>Ad Soyad:</b> {html.escape(student["full_name"])}</p>
                <p><b>Bölüm:</b> {html.escape(student["department"])} &nbsp;|&nbsp;
                   <b>Sayfa:</b> {page_str}</p>
                """
                page.insert_htmlbox(pymupdf.Rect(36, 28, 442, 145), header_html, css=css)
                page.insert_image(pymupdf.Rect(452, 24, 562, 134), stream=qr_bytes)

                # Örnek soru alanı
                if exam_type == "CLASSIC":
                    body_html = f"""
                    <div class="box">
                      <p><b>Soru {p_num * 2 - 1} (25 puan):</b> Örnek klasik sınav sorusu — cevap alanı.</p>
                      <p style="color:#777; margin-top:210pt;">(Bu alan el yazısı cevap için ayrılmıştır.)</p>
                    </div>
                    <div class="box">
                      <p><b>Soru {p_num * 2} (25 puan):</b> Örnek ikinci soru — cevap alanı.</p>
                      <p style="color:#777; margin-top:210pt;">(Bu alan el yazısı cevap için ayrılmıştır.)</p>
                    </div>
                    """
                else:
                    body_html = f"""
                    <div class="box">
                      <p><b>Test Soruları ({page_str}):</b></p>
                      <p>1) Örnek soru metni &nbsp; [A] [B] [C] [D] [E]</p>
                      <p>2) Örnek soru metni &nbsp; [A] [B] [C] [D] [E]</p>
                      <p>3) Örnek soru metni &nbsp; [A] [B] [C] [D] [E]</p>
                      <p>4) Örnek soru metni &nbsp; [A] [B] [C] [D] [E]</p>
                    </div>
                    """
                page.insert_htmlbox(pymupdf.Rect(36, 165, 559, 800), body_html, css=css)

        if include_broken_page:
            extra = doc.new_page(width=595, height=842)
            extra_html = f"""
            <h2>{html.escape(course_name)} — YEDEK KAĞIT</h2>
            <p><b>Durum:</b> Bu örnek sayfada bilerek QR kod bırakılmamıştır.</p>
            <p>PDF yüklendiğinde bu sayfa otomatik olarak <b>Kontrol Bekleyenler</b> havuzuna düşer.</p>
            <p>Elle eşleştirme ekranından bir öğrenci seçip bu sayfayı ona bağlayabilirsiniz.</p>
            """
            extra.insert_htmlbox(pymupdf.Rect(36, 40, 559, 300), extra_html, css=css)

        doc.subset_fonts()
        return doc.tobytes(garbage=3, deflate=True)


def decode_qr(gray_img: np.ndarray) -> tuple[str | None, np.ndarray]:
    """
    0, 90, 180, 270 derecelerde QR arar. Bulduğu anda dik konumdaki
    gri tonlamalı görüntüyü de geri döndürür.
    """
    detector = cv2.QRCodeDetector()
    rotations = [
        None,
        cv2.ROTATE_90_CLOCKWISE,
        cv2.ROTATE_180,
        cv2.ROTATE_90_COUNTERCLOCKWISE,
    ]

    for rot in rotations:
        img = gray_img if rot is None else cv2.rotate(gray_img, rot)
        try:
            data, _, _ = detector.detectAndDecode(img)
            if data:
                return data, img

            # Yedek: düşük kontrastlı taramalar için Otsu eşikleme
            _, thresh = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            data, _, _ = detector.detectAndDecode(thresh)
            if data:
                return data, img
        except cv2.error:
            continue

    return None, gray_img


def extract_pages_from_pdf(
    pdf_bytes: bytes, output_dir: Path, batch_id: int, dpi: int = 180
) -> list[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for index, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
            gray_img = (
                np.frombuffer(pix.samples, dtype=np.uint8)
                .reshape(pix.height, pix.stride)[:, : pix.width]
                .copy()
            )

            raw_qr, upright = decode_qr(gray_img)
            image_filename = f"b{batch_id}_p{index:04d}.webp"
            save_path = output_dir / image_filename
            Image.fromarray(upright).save(save_path, format="WEBP", quality=75)

            results.append(
                {
                    "batch_page": index,
                    "image_filename": image_filename,
                    "raw_qr": raw_qr,
                }
            )

    return results