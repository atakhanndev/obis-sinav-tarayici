import argparse
import csv
import html
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

OUT_DIR = Path("raporlar")
IMG_DIR = OUT_DIR / "rapor_gorselleri"


def md_bar(value: float, max_value: float, width: int = 20) -> str:
    if max_value <= 0:
        return "░" * width
    filled = max(0, min(width, round((value / max_value) * width)))
    return "█" * filled + "░" * (width - filled)


def save_svg_bar_chart(
    filepath: Path, title: str, items: list[tuple[str, float]], unit: str = ""
) -> None:
    """Harici kutuphane olmadan saf SVG sutun grafigi uretir."""
    filepath.parent.mkdir(parents=True, exist_ok=True)
    width = 680
    bar_h = 34
    gap = 18
    top_pad = 64
    bottom_pad = 36
    left_pad = 170
    right_pad = 100
    chart_w = width - left_pad - right_pad
    height = top_pad + len(items) * (bar_h + gap) + bottom_pad
    max_val = max((v for _, v in items), default=0.0) or 1.0

    rows = []
    for i, (label, val) in enumerate(items):
        y = top_pad + i * (bar_h + gap)
        w = max(2.0, (val / max_val) * chart_w)
        safe_label = html.escape(str(label))
        val_text = html.escape(f"{val:.2f} {unit}".strip())
        rows.append(
            f'  <text x="{left_pad - 12}" y="{y + 22}" text-anchor="end" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="13" fill="#1f2937">{safe_label}</text>\n'
            f'  <rect x="{left_pad}" y="{y}" width="{chart_w}" height="{bar_h}" rx="4" fill="#e5e7eb" />\n'
            f'  <rect x="{left_pad}" y="{y}" width="{w:.1f}" height="{bar_h}" rx="4" fill="#2563eb" />\n'
            f'  <text x="{left_pad + w + 8:.1f}" y="{y + 22}" '
            f'font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="600" fill="#111827">{val_text}</text>'
        )

    svg = (
        f'<svg xmlns="[http://www.w3.org/2000/svg](http://www.w3.org/2000/svg)" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">\n'
        f'  <rect width="100%" height="100%" rx="8" fill="#ffffff" stroke="#e5e7eb" />\n'
        f'  <text x="24" y="36" font-family="Segoe UI, Arial, sans-serif" '
        f'font-size="16" font-weight="700" fill="#111827">{html.escape(title)}</text>\n'
        + "\n".join(rows)
        + "\n</svg>\n"
    )
    filepath.write_text(svg, encoding="utf-8")


def build_benchmark_report(records: list[dict], source_label: str) -> tuple[str, Path]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    svg_name = f"benchmark_sure_{stamp}.svg"
    svg_path = IMG_DIR / svg_name
    chart_items = [
        (f"{r['olcum']} ({r['sayfa']}s)", float(r["sure_sn"])) for r in records
    ]
    save_svg_bar_chart(svg_path, "Sayfa Sayısına Göre İşleme Süresi", chart_items, "sn")

    max_sure = max((float(r["sure_sn"]) for r in records), default=1.0)
    max_ms = max((float(r["ort_ms"]) for r in records), default=1.0)

    lines = [
        f"# OBİS Sınav Tarama — Performans Raporu",
        "",
        f"- **Üretim Tarihi:** {datetime.now().strftime('%d.%m.%Y %H:%M')}",
        f"- **Kaynak:** `{source_label}`",
        "",
        "## 1. Özet Ölçüm Tablosu",
        "",
        "| Ölçüm | Sayfa | Süre (sn) | Ort. / Sayfa (ms) | PDF (MB) | WebP (MB) | Eşleşen / İnceleme | Süre Grafiği |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | :---: | :--- |",
    ]

    for r in records:
        bar = md_bar(float(r["sure_sn"]), max_sure, 14)
        lines.append(
            f"| {r['olcum']} | {r['sayfa']} | {float(r['sure_sn']):.2f} | "
            f"{float(r['ort_ms']):.1f} | {float(r['pdf_mb']):.2f} | "
            f"{float(r['webp_mb']):.2f} | {r['eslesen']} / {r['inceleme']} | `{bar}` |"
        )

    lines += [
        "",
        "## 2. Sayfa Başı İşleme Maliyeti (ms)",
        "",
    ]
    for r in records:
        bar = md_bar(float(r["ort_ms"]), max_ms, 24)
        lines.append(f"- **{r['olcum']} ({r['sayfa']}s):** `{bar}` {float(r['ort_ms']):.1f} ms/sayfa")

    lines += [
        "",
        "## 3. Görsel Karşılaştırma (SVG)",
        "",
        f"![İşleme Süresi Karşılaştırması](rapor_gorselleri/{svg_name})",
        "",
        "## 4. Görsel Akış / Grafik (Mermaid)",
        "",
        "```mermaid",
        "xychart-beta",
        '    title "Isleme Suresi (sn)"',
        "    x-axis [" + ", ".join(f'"{r["sayfa"]} Sayfa"' for r in records) + "]",
        f'    y-axis "Sure (sn)" 0 --> {int(max_sure * 1.15) + 1}',
        "    bar [" + ", ".join(f"{float(r['sure_sn']):.2f}" for r in records) + "]",
        "```",
        "",
    ]

    md_path = OUT_DIR / f"BENCHMARK_RAPORU_{stamp}.md"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return "\n".join(lines), md_path


def parse_score(raw: str) -> float | None:
    text = str(raw).strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def find_score_column(headers: list[str], preferred: str | None) -> str:
    if preferred and preferred in headers:
        return preferred
    candidates = ("puan", "toplam", "not", "score", "total")
    for h in headers:
        hl = h.lower().strip()
        if any(k in hl for k in candidates):
            return h
    raise ValueError(
        f"Puan sütunu otomatik bulunamadı. Mevcut sütunlar: {headers}. "
        f"--puan-sutunu ile açıkça belirt."
    )


def load_scores(input_path: Path, score_col: str | None) -> tuple[list[float], str]:
    suffix = input_path.suffix.lower()
    scores: list[float] = []

    if suffix == ".csv":
        content = input_path.read_text(encoding="utf-8-sig")
        first_line = content.splitlines()[0] if content.splitlines() else ""
        delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","
        reader = csv.DictReader(content.splitlines(), delimiter=delimiter)
        if not reader.fieldnames:
            raise ValueError("CSV başlık satırı boş.")
        col = find_score_column(list(reader.fieldnames), score_col)
        for row in reader:
            val = parse_score(row.get(col, ""))
            if val is not None:
                scores.append(val)
        return scores, col

    if suffix == ".json":
        data = json.loads(input_path.read_text(encoding="utf-8"))
        rows = data if isinstance(data, list) else data.get("sonuclar", data.get("students", []))
        if not rows:
            raise ValueError("JSON içinde puan kaydı bulunamadı.")
        col = find_score_column(list(rows[0].keys()), score_col)
        for row in rows:
            val = parse_score(row.get(col, ""))
            if val is not None:
                scores.append(val)
        return scores, col

    raise ValueError("Yalnızca .csv veya .json dosyası destekleniyor.")


def build_exam_report(input_path: Path, passing: float, score_col: str | None) -> tuple[str, Path]:
    scores, col = load_scores(input_path, score_col)
    if not scores:
        raise ValueError("Geçerli sayısal puan bulunamadı.")

    count = len(scores)
    avg = statistics.mean(scores)
    med = statistics.median(scores)
    std = statistics.stdev(scores) if count > 1 else 0.0
    passed = sum(1 for s in scores if s >= passing)
    pass_rate = (passed / count) * 100

    buckets = [
        ("0 - 19", 0),
        ("20 - 39", 0),
        ("40 - 59", 0),
        ("60 - 79", 0),
        ("80 - 100", 0),
    ]
    bucket_counts = [0, 0, 0, 0, 0]
    for s in scores:
        idx = max(0, min(4, int(s // 20)))
        bucket_counts[idx] += 1
    dist_items = [(buckets[i][0], float(bucket_counts[i])) for i in range(5)]

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    svg_name = f"not_dagilimi_{stamp}.svg"
    svg_path = IMG_DIR / svg_name
    save_svg_bar_chart(svg_path, "Not Aralığı Dağılımı (Öğrenci Sayısı)", dist_items, "kişi")

    max_b = max(bucket_counts) or 1
    lines = [
        "# Sınav Değerlendirme Raporu",
        "",
        f"- **Üretim Tarihi:** {datetime.now().strftime('%d.%m.%Y %H:%M')}",
        f"- **Kaynak Dosya:** `{input_path.name}` (Sütun: `{col}`)",
        f"- **Geçme Eşiği:** {passing:.0f}",
        "",
        "## 1. Temel İstatistikler",
        "",
        "| Metrik | Değer |",
        "| :--- | ---: |",
        f"| Katılan / Okunan Kağıt | {count} |",
        f"| Ortalama | {avg:.2f} |",
        f"| Medyan | {med:.2f} |",
        f"| Standart Sapma | {std:.2f} |",
        f"| En Düşük / En Yüksek | {min(scores):.2f} / {max(scores):.2f} |",
        f"| Geçen / Kalan | {passed} / {count - passed} (%{pass_rate:.1f}) |",
        "",
        "## 2. Not Dağılımı (Metin Çubuk)",
        "",
        "| Aralık | Kişi | Oran | Grafik |",
        "| :--- | ---: | ---: | :--- |",
    ]
    for label, val in dist_items:
        pct = (val / count) * 100
        lines.append(f"| {label} | {int(val)} | %{pct:.1f} | `{md_bar(val, max_b, 18)}` |")

    lines += [
        "",
        "## 3. Görsel Dağılım (SVG)",
        "",
        f"![Not Dağılımı](rapor_gorselleri/{svg_name})",
        "",
        "## 4. Geçme / Kalma Oranı (Mermaid)",
        "",
        "```mermaid",
        "pie showData",
        f'    title "Gecme Durumu (Esik: {passing:.0f})"',
        f'    "Gecen" : {passed}',
        f'    "Kalan" : {count - passed}',
        "```",
        "",
    ]

    md_path = OUT_DIR / f"SINAV_RAPORU_{stamp}.md"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return "\n".join(lines), md_path


def main() -> None:
    parser = argparse.ArgumentParser(description="OBİS Markdown & SVG Rapor Üretici")
    parser.add_argument("--mod", choices=["demo", "benchmark", "sinav"], default="demo")
    parser.add_argument("--girdi", type=Path, help="JSON veya CSV giriş dosyası")
    parser.add_argument("--gecme", type=float, default=50.0, help="Sınav geçme notu (varsayılan: 50)")
    parser.add_argument("--puan-sutunu", type=str, default=None, help="CSV/JSON puan sütunu adı")
    args = parser.parse_args()

    if args.mod == "demo":
        # v0.3.0 Tanıtım Dokümanındaki gerçek yerel ölçüm verileri
        demo_records = [
            {
                "olcum": "Karma Sınav",
                "sayfa": 100,
                "sure_sn": 35.27,
                "ort_ms": 352.7,
                "pdf_mb": 3.80,
                "webp_mb": 5.19,
                "eslesen": 100,
                "inceleme": 0,
            },
            {
                "olcum": "Karma Sınav",
                "sayfa": 300,
                "sure_sn": 114.56,
                "ort_ms": 381.9,
                "pdf_mb": 11.40,
                "webp_mb": 15.59,
                "eslesen": 300,
                "inceleme": 0,
            },
        ]
        _, md_path = build_benchmark_report(demo_records, "v0.3.0 Demo Ölçümleri (180 DPI)")
    elif args.mod == "benchmark":
        if not args.girdi:
            parser.error("--mod benchmark için --girdi <dosya.json> gerekli.")
        data = json.loads(args.girdi.read_text(encoding="utf-8"))
        _, md_path = build_benchmark_report(data, args.girdi.name)
    else:
        if not args.girdi:
            parser.error("--mod sinav için --girdi <dosya.csv|json> gerekli.")
        _, md_path = build_exam_report(args.girdi, args.gecme, args.puan_sutunu)

    print(f"Rapor hazır: {md_path.resolve()}")


if __name__ == "__main__":
    main()