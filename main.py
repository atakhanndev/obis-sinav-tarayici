import json
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core import extract_pages_from_pdf, generate_exam_pdf, verify_hash

BASE_DIR = Path(__file__).resolve().parent
SCANS_DIR = BASE_DIR / "storage" / "scans"
STATIC_DIR = BASE_DIR / "static"

SCANS_DIR.mkdir(parents=True, exist_ok=True)

# Veritabansız bellek içi (in-memory) demo durumu
STUDENTS: dict[str, dict] = {}
EXAMS: dict[str, dict] = {}
BATCHES: list[dict] = []
PAPERS: dict[int, dict] = {}
PAGES: dict[int, dict] = {}
COUNTERS = {"batch": 0, "paper": 0, "page": 0}


def seed_demo_data() -> None:
    """Tüm bellek içi veriyi temizler ve örnek tanıtım kayıtlarını yükler."""
    STUDENTS.clear()
    EXAMS.clear()
    BATCHES.clear()
    PAPERS.clear()
    PAGES.clear()
    COUNTERS["batch"] = 0
    COUNTERS["paper"] = 0
    COUNTERS["page"] = 0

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
    ]
    for s_no, name, dept in demo_students:
        STUDENTS[s_no] = {"student_no": s_no, "full_name": name, "department": dept}

    EXAMS["2026G-KBU101-V"] = {
        "exam_id": "2026G-KBU101-V",
        "course_name": "Bilgi Teknolojileri Temelleri — Vize (Demo)",
        "exam_type": "CLASSIC",
        "total_pages": 2,
        "created_at": datetime.now().isoformat(timespec="seconds"),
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


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed_demo_data()
    yield


app = FastAPI(title="OBİS Sınav Tarama — Veritabansız Prototip", lifespan=lifespan)
app.mount("/scans", StaticFiles(directory=SCANS_DIR), name="scans")


class StudentCreate(BaseModel):
    student_no: str = Field(min_length=3, max_length=20)
    full_name: str = Field(min_length=2, max_length=100)
    department: str = Field(default="Kurumsal Bilişim Uzmanlığı", max_length=100)


class ExamCreate(BaseModel):
    exam_id: str = Field(min_length=3, max_length=40)
    course_name: str = Field(min_length=3, max_length=150)
    exam_type: Literal["CLASSIC", "TEST"]
    total_pages: int = Field(ge=1, le=20)


class ManualAssignRequest(BaseModel):
    student_no: str
    booklet: str = Field(default="K", max_length=5)
    page_num: int = Field(ge=1, le=20)


class DemoScoresRequest(BaseModel):
    scores: dict[str, float]


@app.get("/")
def serve_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/reset")
def reset_demo():
    seed_demo_data()
    return {"ok": True, "message": "Demo verileri sıfırlandı."}


@app.get("/api/students")
def list_students():
    return sorted(STUDENTS.values(), key=lambda x: x["student_no"])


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
    return item


@app.get("/api/exams")
def list_exams():
    out = []
    for exam in sorted(EXAMS.values(), key=lambda x: x["created_at"], reverse=True):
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
    exam = {
        "exam_id": exam_id,
        "course_name": payload.course_name.strip(),
        "exam_type": payload.exam_type,
        "total_pages": payload.total_pages,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    EXAMS[exam_id] = exam
    return exam


@app.get("/api/exams/{exam_id}/sample-pdf")
def download_sample_pdf(exam_id: str, include_broken: bool = True):
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")
    students = sorted(STUDENTS.values(), key=lambda x: x["student_no"])
    if not students:
        raise HTTPException(status_code=400, detail="Önce en az bir öğrenci ekleyin.")

    pdf_bytes = generate_exam_pdf(exam, students, include_broken_page=include_broken)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in exam_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}_ornek_sinav.pdf"'},
    )


@app.post("/api/exams/{exam_id}/upload-scan")
async def upload_scan(exam_id: str, file: UploadFile = File(...)):
    pdf_bytes = await file.read()
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Geçerli bir PDF dosyası yükleyin.")
    exam = EXAMS.get(exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="Sınav bulunamadı.")

    COUNTERS["batch"] += 1
    batch_id = COUNTERS["batch"]
    extracted = extract_pages_from_pdf(pdf_bytes, SCANS_DIR, batch_id, dpi=180)

    matched_count = 0
    review_count = 0

    for item in extracted:
        raw_qr = item["raw_qr"]
        reason = None
        paper_id = None
        page_num = None
        status = "NEEDS_REVIEW"

        if not raw_qr:
            reason = "QR kod okunamadı veya sayfada yok"
        else:
            try:
                data = json.loads(raw_qr)
                q_exam = str(data["e"])
                q_student = str(data["s"])
                q_booklet = str(data["b"])
                q_page = str(data["p"])
                q_hash = str(data["h"])

                page_part = int(q_page.split("/")[0])
                if not (1 <= page_part <= exam["total_pages"]):
                    reason = f"Geçersiz sayfa numarası: {q_page}"
                elif q_exam != exam_id:
                    reason = f"Farklı sınavın QR kodu: {q_exam}"
                elif not verify_hash(q_exam, q_student, q_booklet, q_page, q_hash):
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
                        status = "MATCHED"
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
            "image_filename": item["image_filename"],
            "status": status,
            "reason": reason,
            "raw_qr": raw_qr,
        }

        if status == "MATCHED" and paper_id is not None:
            matched_count += 1
            refresh_paper_status(paper_id)
        else:
            review_count += 1

    batch = {
        "batch_id": batch_id,
        "exam_id": exam_id,
        "filename": file.filename or "tarama.pdf",
        "total_pages": len(extracted),
        "matched_count": matched_count,
        "review_count": review_count,
        "uploaded_at": datetime.now().isoformat(timespec="seconds"),
    }
    BATCHES.append(batch)
    return batch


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
    batches = sorted(
        (b for b in BATCHES if b["exam_id"] == exam_id),
        key=lambda x: x["batch_id"],
        reverse=True,
    )
    return {
        "exam": exam,
        "papers": papers,
        "needs_review": needs_review,
        "batches": batches,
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


@app.post("/api/review/{page_id}/assign")
def assign_review_page(page_id: int, payload: ManualAssignRequest):
    pg = PAGES.get(page_id)
    if not pg:
        raise HTTPException(status_code=404, detail="Sayfa bulunamadı.")
    if pg["status"] != "NEEDS_REVIEW":
        raise HTTPException(status_code=400, detail="Bu sayfa zaten eşleştirilmiş.")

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

    pg["paper_id"] = paper["paper_id"]
    pg["page_num"] = payload.page_num
    pg["status"] = "MANUAL_MATCHED"
    pg["reason"] = None
    refresh_paper_status(paper["paper_id"])

    return {"ok": True, "paper_id": paper["paper_id"], "page_id": page_id}


@app.post("/api/papers/{paper_id}/scores")
def save_demo_scores(paper_id: int, payload: DemoScoresRequest):
    paper = PAPERS.get(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Kağıt bulunamadı.")

    clean_scores: dict[str, float] = {}
    for k, v in payload.scores.items():
        if v < 0 or v > 100:
            raise HTTPException(status_code=400, detail="Puan 0 ile 100 arasında olmalıdır.")
        clean_scores[str(k)] = round(float(v), 2)

    paper["scores"] = clean_scores
    paper["total_score"] = round(sum(clean_scores.values()), 2) if clean_scores else None
    return {"ok": True, "paper_id": paper_id, "total_score": paper["total_score"]}