# OBİS Sınav Tarama & Eşleştirme (QR + OMR Prototipi)

Klasik, optik test (OMR) ve karma sınav kağıtlarını **tek bir PDF taramasıyla** öğrenciye eşleştiren, optik şıkları otomatik okuyan, sınıf/soru istatistiklerini üreten ve öğrenci itiraz ile OBİS aktarım sözleşmesini simüle eden **yerel (on-premise) ve veritabansız kavram kanıtı (PoC)**.

> **Not:** Bu proje Aydın Adnan Menderes Üniversitesi Söke Meslek Yüksekokulu *Kurumsal Bilişim Uzmanlığı* kapsamında geliştirilen bağımsız bir prototiptir. **Resmi ADÜ OBİS servislerine bağlanmaz**; tüm öğrenci verileri sentetiktir ve oturum boyunca yalnızca yerel bellekte (RAM) tutulur.

---

## Öne Çıkan Özellikler

### Tarama, QR Doğrulama ve OMR Motoru
* **3 sınav tipi:** Klasik (`CLASSIC`), Optik Test (`TEST`) ve Karma (`MIXED` — aynı PDF içinde test + klasik sayfalar).
* **İmzalı QR kod eşleştirme:** Her sayfada sınav kodu, öğrenci no, kitapçık, sayfa numarası, sayfa tipi ve **HMAC-SHA256 imza** (`e`, `s`, `b`, `p`, `h`, `t`) doğrulanır; farklı sınav, bozuk imza ve çift sayfa şüphesi otomatik ayrılır.
* **Zorlu çekim dayanıklılığı:** Köşe ROI hızlı okuma, 180° ters sayfa düzeltme, gölgeli telefon çekimleri için aydınlatma/kontrast kurtarma ve **duplex boş arka sayfa otomatik atlama** (`< %0,25` mürekkep yoğunluğu, gerekirse incelemeye geri alınabilir).
* **OMR otomatik okuma:** Test sorularında `A/B/C/D/E` işaretlemelerini okur, çift işaretlemeleri uyarıyla ayırır; cevap anahtarı değiştirildiğinde tüm kağıtları anında yeniden puanlar.
* **Kontrol Bekleyenler havuzu:** QR'sız veya sorunlu sayfaları ön yüz ipucuyla elle doğru öğrenciye bağlama.

### Paket 3 — Sunum, Analiz ve Entegrasyon Katmanları
* **Bölünmüş ekran inceleme & Kör Okuma:** Sol tarafta döndürme/yakınlaştırmalı tarama görüntüsü, sağ tarafta OMR düzeltme ve klasik puanlama; tek tıkla **Öğrenci Kimliğini Gizle (Kör Okuma)** anahtarı.
* **Sınıf & soru istatistiği (saf SVG/CSS):** Ortalama, medyan, min/maks, geçme oranı (≥50), puan dağılım çubuk grafiği ve test sorularında `A/B/C/D/E` şık/çeldirici dağılımı.
* **Öğrenci Gözü & itiraz akışı:** Salt-okunur öğrenci ekranı simülasyonu, soru bazlı *"Bu Soruya İtiraz Et"* formu ve hemen altında akademisyen **Kabul Et / Reddet** çözümleme paneli.
* **OBİS Aktarım Önizlemesi (Mock Adaptör):** Aktarım öncesi 6 doğrulama kontrolü, denetim bayraklı (`audit_flags`) JSON yük önizlemesi/kopyalama/indirme ve SHA-256 özetli simüle işlem makbuzu (`OBIS-MOCK-...`).
* **KVKK / On-Premise şeridi & temizlik:** Dış ağ çağrısı: `0`, gerçek `.webp` dosya sayısı/boyutu ölçümü ve artık dosyaları tek tıkla temizleme.
* **Dışa aktarım & sınıf listesi:** Excel uyumlu CSV (`;` ayraçlı, `utf-8-sig`, formül enjeksiyon korumalı), tam rapor JSON ve UTF-8 / Windows-1254 (cp1254) CSV sınıf listesi içe aktarma.

---

## Proje Yapısı

```text
.
├── core.py               # PDF üretimi, QR/HMAC doğrulama, OMR, boş sayfa & gölge kurtarma motoru
├── main.py               # FastAPI arka ucu, bellek içi demo durumu, analiz & OBİS mock adaptörü
├── static/
│   └── index.html        # Tek dosyalık arayüz (saf HTML/CSS/JS + SVG grafikler)
├── benchmark.py          # 100 ve 300 sayfalık sentetik PDF hız ve WebP boyut testi betiği
├── BENCHMARK.md          # Yerel bilgisayarda üretilen gerçek benchmark çıktısı
├── DEMO_REHBERI.md       # 5 dakikalık canlı sunum akışı ve SSS rehberi
├── requirements.txt      # Python bağımlılıkları
├── baslat.bat            # Windows tek tıkla başlatma betiği
└── storage/scans/        # Geçici WebP tarama çıktıları (.gitignore ile hariç tutulur)
```

---

## Kurulum ve Çalıştırma

### Windows (Hızlı Başlat)
Proje klasöründeki `baslat.bat` dosyasını çift tıklayarak çalıştırabilirsin.

### Manuel Kurulum
```bash
python -m venv venv

# Windows
venv\Scripts\activate

# macOS / Linux
source venv/bin/activate

pip install -r requirements.txt
uvicorn main:app --reload
```

Tarayıcıda **`http://127.0.0.1:8000`** adresini aç.

---

## Hazır Demo Verileri ve İlk Test

Uygulama açıldığında bellekte **4 sentetik öğrenci** (`2026001` – `2026004`) ve **3 örnek sınav** hazır gelir:

| Sınav Kodu | Ders / Tür | Yapı |
|---|---|---|
| `2026G-KBU101-V` | Bilgi Teknolojileri Temelleri — Klasik Vize | 2 sayfa, 4 klasik soru × 25p |
| `2026G-KBU102-K` | Algoritma ve Programlama — Karma Sınav | 2 sayfa: S1 (5 OMR × 10p) + S2 (2 klasik × 25p) |
| `2026G-KBU103-T` | Ağ Temelleri — Optik Test (OMR) | 1 sayfa, 5 OMR soru × 20p |

1. Sağ üstten **`2026G-KBU102-K [Karma]`** sınavını seç.
2. Stres testi kutucukları açıkken **Tek Tıkla Demo Çalıştır** butonuna bas.
3. Sırasıyla **Kontrol Bekleyenler**, **Kağıdı İncele** (Kör Okuma), **İstatistikler**, **Öğrenci Gözü** ve **OBİS Aktarım (Mock)** sekmelerini incele.
4. İşin bittiğinde sağ üstteki **Demo'yu Sıfırla** butonuyla bellek içi verileri ve geçici `.webp` dosyalarını temizle.

---

## Performans ve WebP Boyut Testi

Kendi donanımında sentetik 100 ve 300 sayfalık test çalıştırmak için:

```bash
# Varsayılan: 100 ve 300 sayfa Karma sınav ölçümü
python benchmark.py --save-md BENCHMARK.md

# Stres sayfaları dahil Optik Test (OMR) ölçümü
python benchmark.py --exam-type TEST --stress --pages 100 300
```

Güncel yerel ölçüm tablosu için **[`BENCHMARK.md`](BENCHMARK.md)** dosyasına bakabilirsin.

> *Ölçümler düz beyaz arka planlı sentetik PDF'ler üzerinden alınmıştır. Gerçek fotokopi veya telefon taramalarında arka plan gürültüsü nedeniyle WebP boyutu ve ortalama sayfa süresi daha yüksek çıkabilir.*

---

## Temel API Uç Noktaları

| Grup | Uç Nokta | Açıklama |
|---|---|---|
| Sistem | `GET /api/system/status`, `POST /api/system/cleanup-orphans`, `POST /api/reset` | Yerel disk/WebP durumu, artık dosya temizliği, demo sıfırlama |
| Öğrenci | `GET/POST /api/students`, `DELETE /api/students/{student_no}`, `POST /api/students/import-csv` | Sınıf listesi CRUD ve CSV içe aktarma (`template-csv` dahil) |
| Sınav | `GET/POST /api/exams`, `PUT /api/exams/{exam_id}/weights`, `PUT /api/exams/{exam_id}/answer-key` | Sınav tanımı, ağırlık (toplam = 100) ve cevap anahtarı |
| Tarama | `GET /api/exams/{exam_id}/sample-pdf`, `POST .../run-quick-demo`, `POST .../upload-scan` | Örnek PDF üretimi, tek tık demo ve PDF tarama hattı |
| İnceleme | `POST /api/review/{page_id}/assign`, `POST /api/blank/{page_id}/restore` | Elle sayfa eşleştirme ve atlanan boş sayfayı geri alma |
| Puanlama | `POST /api/papers/{paper_id}/scores`, `POST /api/papers/{paper_id}/omr-override` | Klasik puan kaydı ve OMR şık düzeltme |
| İtiraz | `POST /api/papers/{paper_id}/objections`, `POST /api/objections/{objection_id}/resolve` | Öğrenci itirazı oluşturma ve akademisyen çözümleme |
| Çıktı & Mock | `GET .../results`, `GET .../export-csv`, `GET .../export-json`, `GET .../obis-export`, `POST .../obis-mock-sync` | Sonuçlar, CSV/JSON rapor ve simüle OBİS aktarımı |

---

## KVKK, Güvenlik ve Üretim (v1) Yol Haritası

* **Yerel barındırma:** Üçüncü parti bulut API'si kullanılmaz; görüntü işleme ve raporlama tamamen yerel sunucuda gerçekleşir.
* **Denetim izi:** Elle eşleştirilen sayfalar ve manuel OMR düzeltmeleri OBİS mock JSON yükünde `audit_flags` alanında işaretlenir.
* **İleri aşama (canlıya geçiş):**
  1. Bellek içi yapı yerine SQLite / PostgreSQL kalıcı katmanı.
  2. HMAC gizli anahtarının ortam değişkeninden (`.env`) okunması.
  3. Kurumsal SSO ve rol bazlı yetkilendirme (öğrenci / akademisyen).
  4. Yetki ve API şeması kapsamında gerçek OBİS entegrasyon adaptörü.
  5. `pytest` ile otomatik duman/birim testleri (ağırlık toplamı = 100, HMAC doğrulama, çift sayfa engeli, OMR puan hesabı).

---

## Geliştirici

**Atakhan Özfidan** — GitHub: [@atakhanndev](https://github.com/atakhanndev)