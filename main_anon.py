"""
OBİS Anonim Paket QR — FastAPI Router ve Bağımsız Uygulama (v1.0.0)
Hem main_2.py / main.py içine router olarak bağlanabilir,
hem de 'uvicorn main_anon:app' ile tek başına çalıştırılabilir.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

import anon_packet as ap


BASE_DIR = Path(__file__).resolve().parent
anon_router = APIRouter(tags=["Anonim Paket QR"])


def _find_anon_html() -> Path:
    candidates = [
        BASE_DIR / "static" / "anon.html",
        BASE_DIR / "anon.html",
    ]
    for p in candidates:
        if p.exists():
            return p
    raise HTTPException(
        status_code=404,
        detail="anon.html dosyası static/ veya proje kök dizininde bulunamadı.",
    )


def _handle_err(exc: ap.AnonError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)

import cv2, numpy as np
from fastapi import File, UploadFile

@anon_router.post("/api/anon/decode-qr-frame")
async def decode_qr_frame(file: UploadFile = File(...)):
    img = cv2.imdecode(np.frombuffer(await file.read(), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return {"ok": False, "text": None}
    det = cv2.QRCodeDetector()
    text, _, _ = det.detectAndDecode(img)
    if not text:
        text, _, _ = det.detectAndDecode(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    return {"ok": bool(text), "text": text or None}


class ExamCreateReq(BaseModel):
    exam_code: str = Field(min_length=2, max_length=64)
    course_name: str = Field(min_length=2, max_length=200)
    term: str = Field(default="2026G", max_length=32)
    base_count: int = Field(default=30, ge=1, le=2000)
    reserve_count: int = Field(default=10, ge=0, le=500)
    pages_per_packet: int = Field(default=2, ge=1, le=30)
    student_id_digits: int = Field(default=9, ge=5, le=12)
    booklets: list[str] = Field(default_factory=lambda: ["A", "B", "C", "D"])


class ReserveAddReq(BaseModel):
    count: int = Field(ge=1, le=500)


class RosterTextReq(BaseModel):
    csv_text: str


class BindSingleReq(BaseModel):
    packet_id_or_qr: str
    student_no: str
    method: str = "ATTENDANCE_QR"
    allow_reassign: bool = False


class BindBulkTextReq(BaseModel):
    csv_text: str
    allow_reassign: bool = False


class GradeReq(BaseModel):
    omr_score: float | None = None
    classic_score: float | None = None
    grader_note: str = ""


class ReviewResolveReq(BaseModel):
    resolution_note: str = ""


class UnblindReq(BaseModel):
    confirm_text: str
    force: bool = False


@anon_router.get("/anon")
def serve_anon_ui():
    return FileResponse(_find_anon_html())


@anon_router.get("/api/anon/health")
def anon_health():
    ap.ensure_storage()
    chain = ap.verify_audit_chain()
    return {
        "ok": True,
        "audit": {
            "valid": chain["valid"],
            "checked": chain["checked"],
            "head_hash": chain["head_hash"],
        },
    }


@anon_router.get("/api/anon/exams")
def anon_list_exams():
    return {"ok": True, "exams": ap.list_exams()}


@anon_router.post("/api/anon/exams", status_code=201)
def anon_create_exam(payload: ExamCreateReq):
    try:
        res = ap.create_exam_with_packets(
            exam_code=payload.exam_code,
            course_name=payload.course_name,
            term=payload.term,
            base_count=payload.base_count,
            reserve_count=payload.reserve_count,
            pages_per_packet=payload.pages_per_packet,
            student_id_digits=payload.student_id_digits,
            booklets=payload.booklets,
        )
        return {"ok": True, **res}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/packets.pdf")
def anon_packets_pdf(exam_code: str, include_omr_grid: bool = Query(default=True)):
    try:
        pdf_bytes = ap.generate_packets_pdf(exam_code, include_omr_grid=include_omr_grid)
        safe = ap.sanitize_filename_ascii(exam_code)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe}_ANON_PAKETLER.pdf"'},
        )
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/attendance-sheet.pdf")
def anon_attendance_pdf(exam_code: str):
    try:
        pdf_bytes = ap.generate_attendance_sheet_pdf(exam_code)
        safe = ap.sanitize_filename_ascii(exam_code)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe}_YOKLAMA_QR_ETIKET.pdf"'},
        )
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/overlay.pdf")
async def anon_overlay_pdf(exam_code: str, file: UploadFile = File(...)):
    try:
        raw = await file.read()
        pdf_bytes = ap.generate_overlay_pdf(exam_code, raw)
        safe = ap.sanitize_filename_ascii(exam_code)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe}_BINDIRME.pdf"'},
        )
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/reserve")
def anon_add_reserve(exam_code: str, payload: ReserveAddReq):
    try:
        added = ap.add_reserve_packets(exam_code, payload.count)
        return {"ok": True, "added": added}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/roster")
def anon_get_roster(exam_code: str):
    try:
        return {"ok": True, "roster": ap.get_roster(exam_code)}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/roster/import-text")
def anon_import_roster_text(exam_code: str, payload: RosterTextReq):
    try:
        return {"ok": True, **ap.import_roster_csv_text(exam_code, payload.csv_text)}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/bind")
def anon_bind_single(exam_code: str, payload: BindSingleReq):
    try:
        res = ap.bind_packet(
            exam_code=exam_code,
            packet_id_or_qr=payload.packet_id_or_qr,
            student_no=payload.student_no,
            method=payload.method,
            allow_reassign=payload.allow_reassign,
        )
        return {"ok": True, **res}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/bind-bulk-text")
def anon_bind_bulk_text(exam_code: str, payload: BindBulkTextReq):
    try:
        return {
            "ok": True,
            **ap.bind_bulk_csv_text(exam_code, payload.csv_text, allow_reassign=payload.allow_reassign),
        }
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/bind-bulk-file")
async def anon_bind_bulk_file(
    exam_code: str,
    file: UploadFile = File(...),
    allow_reassign: str = Form(default="false"),
):
    try:
        raw = await file.read()
        flag = allow_reassign.strip().lower() in ("true", "1", "yes", "evet")
        return {"ok": True, **ap.bind_bulk_csv_bytes(exam_code, raw, allow_reassign=flag)}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/scan")
async def anon_scan_pdf(
    exam_code: str,
    file: UploadFile = File(...),
    read_omr_student_id: str = Form(default="true"),
    auto_bind_clean_omr: str = Form(default="false"),
):
    try:
        raw = await file.read()
        read_omr = read_omr_student_id.strip().lower() in ("true", "1", "yes", "evet")
        auto_bind = auto_bind_clean_omr.strip().lower() in ("true", "1", "yes", "evet")
        res = ap.scan_exam_pdf(
            exam_code=exam_code,
            pdf_bytes=raw,
            source_filename=file.filename or "tarama.pdf",
            read_omr_student_id=read_omr,
            auto_bind_clean_omr=auto_bind,
        )
        return {"ok": True, **res}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/packets")
def anon_list_packets(
    exam_code: str,
    blind: bool = Query(default=True),
    only_scanned: bool = Query(default=False),
):
    try:
        pkts = ap.list_packets_for_grading(exam_code, blind=blind, only_scanned=only_scanned)
        return {"ok": True, "packets": pkts}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/packets/{packet_id}/pages/{page_no}/image")
def anon_page_image(exam_code: str, packet_id: str, page_no: int):
    try:
        path = ap.get_scanned_page_path(exam_code, packet_id, page_no)
        return FileResponse(path, media_type="image/png")
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/packets/{packet_id}/grade")
def anon_save_grade(exam_code: str, packet_id: str, payload: GradeReq):
    try:
        res = ap.save_packet_grade(
            exam_code=exam_code,
            packet_id=packet_id,
            omr_score=payload.omr_score,
            classic_score=payload.classic_score,
            grader_note=payload.grader_note,
        )
        return {"ok": True, **res}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/reconciliation")
def anon_reconciliation(exam_code: str):
    try:
        return {"ok": True, **ap.get_reconciliation(exam_code)}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/reviews")
def anon_reviews(exam_code: str):
    try:
        return {"ok": True, "reviews": ap.list_reviews(exam_code)}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.post("/api/anon/exams/{exam_code}/reviews/{review_id}/resolve")
def anon_resolve_review(exam_code: str, review_id: int, payload: ReviewResolveReq):
    try:
        res = ap.resolve_review(exam_code, review_id, payload.resolution_note)
        return {"ok": True, **res}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/stats")
def anon_stats(exam_code: str):
    try:
        return {"ok": True, **ap.compute_stats(exam_code)}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/audit")
def anon_audit(exam_code: str | None = Query(default=None), limit: int = Query(default=40, ge=1, le=500)):
    return {"ok": True, **ap.get_audit_entries(exam_code=exam_code, limit=limit)}


@anon_router.post("/api/anon/exams/{exam_code}/unblind")
def anon_unblind(exam_code: str, payload: UnblindReq):
    try:
        res = ap.unblind_exam(exam_code, payload.confirm_text, force=payload.force)
        return {"ok": True, **res}
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/export.csv")
def anon_export_csv(exam_code: str, include_identity: bool = Query(default=False)):
    try:
        data = ap.export_csv_bytes(exam_code, include_identity=include_identity)
        safe = ap.sanitize_filename_ascii(exam_code)
        tag = "FINAL" if include_identity else "KOR"
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe}_{tag}.csv"'},
        )
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/export.json")
def anon_export_json(exam_code: str, include_identity: bool = Query(default=False)):
    try:
        payload: dict[str, Any] = ap.export_json_payload(exam_code, include_identity=include_identity)
        safe = ap.sanitize_filename_ascii(exam_code)
        tag = "FINAL" if include_identity else "KOR"
        return JSONResponse(
            content=payload,
            headers={"Content-Disposition": f'attachment; filename="{safe}_{tag}.json"'},
        )
    except ap.AnonError as exc:
        raise _handle_err(exc)


@anon_router.get("/api/anon/exams/{exam_code}/protocol.html", response_class=HTMLResponse)
def anon_protocol_html(exam_code: str):
    try:
        return HTMLResponse(content=ap.render_protocol_html(exam_code))
    except ap.AnonError as exc:
        raise _handle_err(exc)


# Bağımsız çalıştırma modu: uvicorn main_anon:app
app = FastAPI(title="OBİS Anonim Paket QR — v1.0.0 Yerel")
app.include_router(anon_router)


@app.get("/")
def serve_anon_root():
    return FileResponse(_find_anon_html())

from pathlib import Path
from fastapi.responses import FileResponse

_ANON_BASE_DIR = Path(__file__).resolve().parent

def _find_page(filename: str) -> Path:
    for p in (_ANON_BASE_DIR / "static" / filename, _ANON_BASE_DIR / filename):
        if p.exists():
            return p
    return _ANON_BASE_DIR / filename

@app.get("/klasik", include_in_schema=False)
def _go_klasik():
    return FileResponse(_find_page("index.html"))

@app.get("/anon", include_in_schema=False)
def _go_anon():
    return FileResponse(_find_page("anon.html"))