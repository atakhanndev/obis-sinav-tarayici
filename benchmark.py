import argparse
import gc
import json
import math
import os
import platform
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core import (
    extract_pages_from_pdf,
    generate_exam_pdf,
    read_omr_page,
    verify_hash,
)

BENCH_DIR = BASE_DIR / "storage" / "_bench_tmp"


def fmt_tr(val: float, digits: int = 2) -> str:
    return f"{val:.{digits}f}".replace(".", ",")


def build_exam(exam_type: str) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    if exam_type == "CLASSIC":
        return {
            "exam_id": "BENCH-CLASSIC",
            "course_name": "Benchmark — Klasik Sınav",
            "exam_type": "CLASSIC",
            "total_pages": 2,
            "page_types": ["CLASSIC", "CLASSIC"],
            "question_weights": [25.0, 25.0, 25.0, 25.0],
            "question_pages": [1, 1, 2, 2],
            "question_types": ["CLASSIC", "CLASSIC", "CLASSIC", "CLASSIC"],
            "answer_key": {},
            "created_at": now,
        }
    if exam_type == "TEST":
        return {
            "exam_id": "BENCH-TEST",
            "course_name": "Benchmark — Optik Test (OMR)",
            "exam_type": "TEST",
            "total_pages": 1,
            "page_types": ["TEST"],
            "question_weights": [20.0, 20.0, 20.0, 20.0, 20.0],
            "question_pages": [1, 1, 1, 1, 1],
            "question_types": ["TEST", "TEST", "TEST", "TEST", "TEST"],
            "answer_key": {"1": "B", "2": "D", "3": "A", "4": "C", "5": "E"},
            "created_at": now,
        }
    return {
        "exam_id": "BENCH-MIXED",
        "course_name": "Benchmark — Karma Sınav (OMR + Klasik)",
        "exam_type": "MIXED",
        "total_pages": 2,
        "page_types": ["TEST", "CLASSIC"],
        "question_weights": [10.0, 10.0, 10.0, 10.0, 10.0, 25.0, 25.0],
        "question_pages": [1, 1, 1, 1, 1, 2, 2],
        "question_types": ["TEST", "TEST", "TEST", "TEST", "TEST", "CLASSIC", "CLASSIC"],
        "answer_key": {"1": "A", "2": "C", "3": "E", "4": "B", "5": "D"},
        "created_at": now,
    }


def build_students(count: int) -> list[dict]:
    return [
        {
            "student_no": f"2026{i:04d}",
            "full_name": f"Demo Ogrenci {i}",
            "department": "Kurumsal Bilisim Uzmanligi",
        }
        for i in range(1, count + 1)
    ]


def page_test_questions(exam: dict, page_num: int) -> list[int]:
    return [
        i + 1
        for i, (qp, qt) in enumerate(zip(exam["question_pages"], exam["question_types"]))
        if qp == page_num and qt == "TEST"
    ]


def run_single_benchmark(
    target_pages: int,
    exam_type: str,
    dpi: int,
    stress: bool,
    skip_blank: bool,
) -> dict:
    exam = build_exam(exam_type)
    student_count = math.ceil(target_pages / exam["total_pages"])
    students = build_students(student_count)
    student_nos = {s["student_no"] for s in students}

    run_dir = BENCH_DIR / f"{exam_type.lower()}_{target_pages}s"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    print(f"-> {target_pages} sayfa ({student_count} öğrenci, {exam_type}) sentetik PDF üretiliyor...", flush=True)
    t0 = time.perf_counter()
    pdf_bytes = generate_exam_pdf(
        exam,
        students,
        include_broken_page=stress,
        simulate_marks=True,
        include_blank_back=stress,
        include_shadow_rotated=stress,
    )
    gen_ms = (time.perf_counter() - t0) * 1000.0
    pdf_mb = len(pdf_bytes) / (1024.0 * 1024.0)

    print(f"   PDF hazır ({fmt_tr(pdf_mb)} MB, {fmt_tr(gen_ms / 1000.0)} sn). Tarama hattı ölçülüyor...", flush=True)
    t1 = time.perf_counter()
    extracted, metrics = extract_pages_from_pdf(
        pdf_bytes,
        run_dir,
        batch_id=1,
        dpi=dpi,
        skip_blank_pages=skip_blank,
    )
    extract_ms = (time.perf_counter() - t1) * 1000.0

    # HMAC doğrulama ve OMR okuma (main.py ile aynı akış)
    t2 = time.perf_counter()
    matched = 0
    review = 0
    blank = 0
    omr_pages = 0

    for item in extracted:
        upright = item.pop("upright", None)
        if item.get("is_blank"):
            blank += 1
            continue
        raw_qr = item.get("raw_qr")
        if not raw_qr:
            review += 1
            continue
        try:
            data = json.loads(raw_qr)
            q_exam = str(data["e"])
            q_student = str(data["s"])
            q_booklet = str(data["b"])
            q_page = str(data["p"])
            q_hash = str(data["h"])
            q_type_code = str(data.get("t", ""))
            page_part = int(q_page.split("/")[0])

            if (
                q_exam == exam["exam_id"]
                and 1 <= page_part <= exam["total_pages"]
                and q_student in student_nos
                and verify_hash(q_exam, q_student, q_booklet, q_page, q_hash, q_type_code)
            ):
                matched += 1
                p_type = (
                    "TEST"
                    if q_type_code == "T"
                    else ("CLASSIC" if q_type_code == "C" else exam["page_types"][page_part - 1])
                )
                if p_type == "TEST" and upright is not None:
                    t_qs = page_test_questions(exam, page_part)
                    if t_qs:
                        read_omr_page(upright, t_qs)
                        omr_pages += 1
            else:
                review += 1
        except (json.JSONDecodeError, KeyError, ValueError, TypeError):
            review += 1

    post_ms = (time.perf_counter() - t2) * 1000.0
    actual_pages = len(extracted)
    pipeline_ms = extract_ms + post_ms

    # Diskte oluşan gerçek WebP boyutlarını ölç
    webp_sizes_bytes = [f.stat().st_size for f in run_dir.glob("*.webp") if f.is_file()]
    webp_count = len(webp_sizes_bytes)
    webp_total_bytes = sum(webp_sizes_bytes)
    webp_total_mb = webp_total_bytes / (1024.0 * 1024.0)
    webp_avg_kb = (webp_total_bytes / webp_count / 1024.0) if webp_count else 0.0
    webp_min_kb = (min(webp_sizes_bytes) / 1024.0) if webp_sizes_bytes else 0.0
    webp_max_kb = (max(webp_sizes_bytes) / 1024.0) if webp_sizes_bytes else 0.0

    avg_ms_per_page = (pipeline_ms / actual_pages) if actual_pages else 0.0
    pages_per_sec = (actual_pages / (pipeline_ms / 1000.0)) if pipeline_ms > 0 else 0.0

    result = {
        "target_pages": target_pages,
        "actual_pages": actual_pages,
        "students": student_count,
        "gen_s": gen_ms / 1000.0,
        "extract_s": extract_ms / 1000.0,
        "post_s": post_ms / 1000.0,
        "pipeline_s": pipeline_ms / 1000.0,
        "avg_ms_per_page": avg_ms_per_page,
        "pages_per_sec": pages_per_sec,
        "pdf_mb": pdf_mb,
        "webp_count": webp_count,
        "webp_total_mb": webp_total_mb,
        "webp_avg_kb": webp_avg_kb,
        "webp_min_kb": webp_min_kb,
        "webp_max_kb": webp_max_kb,
        "matched": matched,
        "review": review,
        "blank": blank,
        "omr_pages": omr_pages,
        "roi_fast_hits": metrics.get("roi_fast_hits", 0),
        "rotated_hits": metrics.get("rotated_hits", 0),
        "enhanced_hits": metrics.get("enhanced_hits", 0),
    }

    del extracted
    del pdf_bytes
    gc.collect()
    return result


def build_markdown_report(results: list[dict], args: argparse.Namespace) -> str:
    sys_line = (
        f"Sistem: {platform.platform()} | Python {platform.python_version()} | "
        f"{os.cpu_count() or '?'} mantıksal çekirdek | Sınav: `{args.exam_type}` | "
        f"DPI: {args.dpi} | Stres modu: {'Açık' if args.stress else 'Kapalı'}"
    )
    lines = [
        "### Sentetik PDF Hız ve WebP Boyut Ölçümü",
        "",
        sys_line,
        "",
        "| Sayfa | PDF Üretim | İşleme (QR+OMR+WebP) | Ort. / Sayfa | Hız | PDF Boyutu | WebP Toplam | Ort. WebP / Sayfa | Eşleşen / OMR / Boş / İnceleme |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r['actual_pages']} | {fmt_tr(r['gen_s'])} sn | {fmt_tr(r['pipeline_s'])} sn | "
            f"{fmt_tr(r['avg_ms_per_page'], 1)} ms | {fmt_tr(r['pages_per_sec'], 1)} sayfa/sn | "
            f"{fmt_tr(r['pdf_mb'])} MB | {fmt_tr(r['webp_total_mb'])} MB ({r['webp_count']} dosya) | "
            f"{fmt_tr(r['webp_avg_kb'], 1)} KB (min {fmt_tr(r['webp_min_kb'], 1)} / maks {fmt_tr(r['webp_max_kb'], 1)}) | "
            f"{r['matched']} / {r['omr_pages']} / {r['blank']} / {r['review']} |"
        )
    lines.extend(
        [
            "",
            "> **Not:** Ölçümler temiz sentetik PDF'ler üzerinden yerel tek çekirdek/iş parçacığı akışıyla alınmıştır. "
            "Gerçek fotokopi makinesi veya gölgeli telefon taramalarında arka plan gürültüsü nedeniyle WebP boyutu ve ortalama işlem süresi daha yüksek çıkabilir.",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="OBİS Sınav Tarama — sentetik PDF hız ve WebP boyut testi")
    parser.add_argument("--pages", type=int, nargs="+", default=[100, 300], help="Test edilecek sayfa sayıları")
    parser.add_argument("--exam-type", choices=["MIXED", "CLASSIC", "TEST"], default="MIXED")
    parser.add_argument("--dpi", type=int, default=180, help="Tarama çözünürlüğü (varsayılan: 180)")
    parser.add_argument("--stress", action="store_true", help="Bozuk QR, boş arka sayfa ve ters/gölgeli test sayfalarını dahil et")
    parser.add_argument("--no-skip-blank", action="store_true", help="Boş arka sayfa otomatik atlamayı kapat")
    parser.add_argument("--keep-files", action="store_true", help="Test sonunda storage/_bench_tmp dosyalarını silme")
    parser.add_argument("--save-md", type=str, default=None, help="Markdown raporunu dosyaya kaydet (ör. BENCHMARK.md)")
    args = parser.parse_args()

    results = []
    try:
        for p in args.pages:
            r = run_single_benchmark(
                target_pages=p,
                exam_type=args.exam_type,
                dpi=args.dpi,
                stress=args.stress,
                skip_blank=not args.no_skip_blank,
            )
            results.append(r)
            print(
                f"   Tamamlandı: {r['actual_pages']} sayfa -> {fmt_tr(r['pipeline_s'])} sn "
                f"({fmt_tr(r['avg_ms_per_page'], 1)} ms/sayfa, WebP ort. {fmt_tr(r['webp_avg_kb'], 1)} KB, "
                f"ROI: {r['roi_fast_hits']}, Ters: {r['rotated_hits']}, Gölge: {r['enhanced_hits']})\n",
                flush=True,
            )
    finally:
        if not args.keep_files and BENCH_DIR.exists():
            shutil.rmtree(BENCH_DIR, ignore_errors=True)

    md = build_markdown_report(results, args)
    print("\n" + md)

    if args.save_md:
        out_path = BASE_DIR / args.save_md
        out_path.write_text(md, encoding="utf-8")
        print(f"\nRapor kaydedildi: {out_path}")


if __name__ == "__main__":
    main()