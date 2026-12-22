<div align="center">

# OBİS Sınav Tarama & Eşleştirme

**Klasik, optik test (OMR) ve karma sınav kağıtlarını tek bir PDF taramasıyla öğrenciye eşleştiren, optik şıkları okuyan, analiz üreten ve OBİS aktarım sözleşmesini simüle eden yerel (on-premise) kavram kanıtı (PoC).**

<p>
  <img src="https://img.shields.io/badge/S%C3%BCr%C3%BCm-v0.3.0-2563eb?style=flat-square" alt="Sürüm v0.3.0" />
  <img src="https://img.shields.io/badge/Python-3.14_tested-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/OpenCV-G%C3%B6r%C3%BCnt%C3%BC_%C4%B0%C5%9Fleme-5C3EE8?style=flat-square&logo=opencv&logoColor=white" alt="OpenCV" />
  <img src="https://img.shields.io/badge/PyMuPDF-PDF_Motoru-1e3a8a?style=flat-square" alt="PyMuPDF" />
  <img src="https://img.shields.io/badge/KVKK-On--Premise-15803d?style=flat-square" alt="KVKK On-Premise" />
</p>

<p>
  <img src="https://img.shields.io/github/last-commit/atakhanndev/obis-sinav-tarayici?style=flat-square" alt="Son commit" />
  <img src="https://img.shields.io/github/stars/atakhanndev/obis-sinav-tarayici?style=flat-square" alt="Yıldız" />
  <img src="https://img.shields.io/badge/Lisans-MIT-f59e0b?style=flat-square" alt="MIT Lisansı" />
</p>

<p>
  <a href="#kurulum-ve-hizli-baslatma">Kurulum</a> •
  <a href="#sistem-akisi">Mimari Akış</a> •
  <a href="#performans-ve-depolama-olcumu">Benchmark v2.0</a> •
  <a href="#ur-ge-vizyonu-hocalar-qr-kodunu-nasil-uretecek">Ür-Ge Vizyonu</a> •
  <a href="DEMO_REHBERI.md">Demo Rehberi</a>
</p>

</div>

> **Bilgilendirme:** Bu proje **Aydın Adnan Menderes Üniversitesi Söke MYO — Kurumsal Bilişim Uzmanlığı** kapsamında geliştirilen bağımsız bir kavram kanıtı (PoC) çalışmasıdır. **Resmi ADÜ OBİS servislerine veya SSO altyapısına bağlanmaz**; tüm öğrenci verileri sentetiktir ve oturum boyunca yalnızca yerel bellekte (RAM) tutulur.

---

## Sorun ve Çözüm

| Boyut | Mevcut Manuel Süreç | Önerilen QR + OMR + OBİS Akışı |
| :--- | :--- | :--- |
| **Veri girişi** | 300 öğrenci × 20 soruluk testte **6.000 ayrı şık girişi** | Tek PDF taramasıyla otomatik eşleştirme ve OMR okuma |
| **Sınav türleri** | Klasik ve test kağıtları ayrı ayrı yürütülür | **Klasik**, **Test (OMR)** ve **Karma** sınav tek hatta işlenir |
| **Özel donanım** | Pahalı optik okuyucu ve özel form bağımlılığı | Mevcut fotokopi makinesi *PDF Tara* veya telefon kamerası yeterlidir |
| **Hata yönetimi** | QR'sız veya kayıp kağıt riski manuel aranır | **Kontrol Bekleyenler** havuzu + ön yüz ipucuyla tek tıkla kurtarma |
| **İtiraz & şeffaflık** | Fiziki dosya ve ofis kuyruğu | Salt-okunur **Öğrenci Gözü** ekranı + dijital itiraz / çözümleme |
| **Akreditasyon & analiz** | Ek Excel formülü ve el emeği | Saf SVG puan dağılım grafiği + `A/B/C/D/E` şık/çeldirici analizi |
| **KVKK & gizlilik** | Bulut/e-posta dolaşımı riski | Tamamen **on-premise**; dış ağ çağrısı `0` |

---

## Önizleme (GIF & Ekran Görüntüleri)

<!--
Görselleri docs/images/ klasörüne yükledikten sonra bu yorum satırlarını silerek aktifleştir:

<p align="center">
  <img src="docs/images/demo.gif" alt="OBİS Sınav Tarama Canlı Demo" width="880" />
</p>

| Eşleşen Kağıtlar & Durum Paneli | Bölünmüş Ekran & Kör Okuma | Sınıf & Soru İstatistikleri |
| :---: | :---: | :---: |
| <img src="docs/images/eslesen-kagitlar.png" width="280" alt="Eşleşen Kağıtlar" /> | <img src="docs/images/bolunmus-ekran.png" width="280" alt="Bölünmüş Ekran" /> | <img src="docs/images/istatistikler.png" width="280" alt="İstatistikler" /> |
-->

> **Canlı tur notu:** Görseller eklenene kadar `baslat.bat` ile projeyi 10 saniyede yerel bilgisayarında açıp **Tek Tıkla Demo Çalıştır** butonuyla uçtan uca deneyebilirsin. Sunum akışı için [`DEMO_REHBERI.md`](DEMO_REHBERI.md) dosyasına bakabilirsin.

---

## Sistem Akışı

```mermaid
flowchart TD
    A["Taranmış PDF (Fotokopi veya Telefon)"] --> B["Sayfa Ayrıştırma (180 DPI + WebP)"]
    B --> C{"Boş Arka Sayfa mı? (mürekkep %0,25 altı)"}
    C -- "Evet (Duplex)" --> D["Otomatik Atlandı (Geri Alınabilir)"]
    C -- "Hayır" --> E["QR Okuma Hattı: Köşe ROI → 180° Düzeltme → Gölge Kurtarma"]
    E --> F{"HMAC-SHA256 İmza & Sınav Doğrulama"}
    F -- "Başarısız / QR Yok / Çift Sayfa" --> G["Kontrol Bekleyenler Havuzu (Ön Yüz İpucu)"]
    G --> H["Tek Tıkla Elle Eşleştirme"]
    F -- "Geçerli" --> I{"Sayfa Tipi"}
    H --> I
    I -- "TEST (OMR)" --> J["A/B/C/D/E Otomatik Okuma & Çift İşaret Tespiti"]
    I -- "CLASSIC" --> K["Bölünmüş Ekran Puanlama & Kör Okuma"]
    J --> L["Sonuç Havuzu: İstatistikler • Öğrenci Gözü & İtiraz • CSV/JSON • OBİS Mock"]
    K --> L
```

---

## Öne Çıkan Özellikler

* **3 sınav tipi:** `CLASSIC` (Klasik), `TEST` (Optik OMR) ve `MIXED` (aynı PDF içinde hem test hem klasik sayfalar).
* **İmzalı QR kod güvenliği:** Her sayfada sınav kodu, öğrenci no, kitapçık, sayfa no, sayfa tipi ve **HMAC-SHA256 imza** doğrulanır; başka sınavın kağıdı, bozuk imza ve çift sayfa şüphesi otomatik ayrılır (`FAR: %0.00`).
* **Zorlu çekim dayanıklılığı:** Köşe ROI hızlı tarama, 180° ters sayfa düzeltme, gölgeli telefon çekimleri için aydınlatma/kontrast kurtarma ve **duplex boş arka sayfa atlama**.
* **OMR okuma & canlı yeniden puanlama:** `A/B/C/D/E` işaretlemelerini okur, çift işaretlemeleri uyarıyla ayırır; cevap anahtarı veya soru ağırlıkları değiştiğinde tüm kağıtlar anında güncellenir.
* **Bölünmüş ekran & Kör Okuma:** Sol tarafta döndürme/yakınlaştırmalı tarama görüntüsü, sağ tarafta OMR düzeltme ve klasik puanlama; tek tıkla **Öğrenci Kimliğini Gizle (Kör Okuma)** anahtarı.
* **Sınıf & soru istatistiği (saf SVG/CSS):** Harici grafik kütüphanesi kullanmadan ortalama, medyan, min/maks, geçme oranı (≥50), puan dağılım grafiği ve OMR şık/çeldirici dağılımı.
* **Öğrenci Gözü & itiraz akışı:** Salt-okunur öğrenci ekranı simülasyonu, soru bazlı *"Bu Soruya İtiraz Et"* formu ve hemen altında akademisyen **Kabul Et / Reddet** çözümleme paneli.
* **OBİS Aktarım Önizlemesi (Mock Adaptör):** Aktarım öncesi 6 doğrulama kontrolü, denetim bayraklı (`audit_flags`) JSON yükü kopyalama/indirme ve SHA-256 özetli simüle işlem makbuzu (`OBIS-MOCK-...`).
* **KVKK / On-Premise şeridi & temizlik:** Dış ağ çağrısı `0`, gerçek `.webp` dosya sayısı/boyutu ölçümü ve artık dosyaları tek tıkla silme.
* **Dışa aktarım & sınıf listesi:** Excel uyumlu CSV (`;` ayraçlı, `utf-8-sig`, formül enjeksiyon korumalı), tam JSON raporu ve UTF-8 / Windows-1254 (`cp1254`) CSV sınıf listesi içe aktarma.

---

## Performans ve Depolama Ölçümü

Ölçümler [`benchmark_v2.py`](benchmark_v2.py) (Benchmark Suite v2.0) ile yerel makinede çalıştırılmış ve sonuçlar otomatik olarak `.json`, `.md` ve grafikli `.html` raporlarına kaydedilmiştir.

**Test Ortamı:** `Windows 11` | `Python 3.14.7` | `12 çekirdek` | `OpenCV 5.1.0` | `PyMuPDF: Var` | `qrcode: Var` | `psutil: Var` | `Seed: 2026`

### 1. Ölçekleme & Darboğaz (50 / 100 / 300 sayfa, 180 DPI)

| Sayfa | Toplam | Ort. / Sayfa | p95 | QR | WebP Ort. | RAM Tepe | Aşama (`r / b / q / e / w` ms) | v0.3 Fark |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **50** | 19,06 sn | 381,0 ms | 544,7 ms | %98,0 | 77,4 KB/s | 17,8 MB | `25,96 / 3,54 / 34,25 / 10,13 / 307,1` | — |
| **100** | 36,02 sn | 360,1 ms | 423,2 ms | %99,0 | 77,4 KB/s | 15,2 MB | `25,18 / 3,19 / 23,81 / 9,40 / 298,5` | +2,1% |
| **300** | **95,76 sn** | **319,1 ms** | 401,4 ms | **%99,3** | 77,4 KB/s | **15,2 MB** | `22,79 / 2,88 / 20,67 / 8,12 / 264,6` | **-16,4%** |

*(Aşamalar: `r` = render, `b` = boş sayfa, `q` = QR, `e` = iyileştirme, `w` = WebP kodlama. Toplam sürenin büyük kısmı WebP kodlamasına gitmektedir.)*

### 2. Gerçek Dünya Bozulma Matrisi (9 profil × 16 sayfa, 180 DPI)

| Profil | QR Başarısı | Ort. (ms) | p95 (ms) | WebP Ort. | Ek Not |
| :--- |---:|---:|---:|---:| :--- |
| `clean` | %100,0 | 300,7 | 322,2 | 76,8 KB | Temiz referans |
| `rot_180` | %100,0 | 332,3 | 342,5 | 78,8 KB | 180° düzeltme: **%100,0** |
| `skew_6deg` | %100,0 | 321,0 | 327,4 | 89,7 KB | Eğik tarama |
| `phone_perspective` | %100,0 | 323,5 | 330,3 | 64,3 KB | Perspektif bozulması |
| `shadow_heavy` | %100,0 | 321,5 | 330,1 | 78,8 KB | Ağır gölge |
| `noise_lowlight` | %100,0 | 599,6 | 616,1 | 475,3 KB | Boyut şişme: **6,19×** |
| `phone_jpeg_blur` | %100,0 | 300,4 | 311,2 | 60,8 KB | JPEG + bulanıklık |
| `duplex_blank` | %100,0 | 278,6 | 370,9 | 146,9 KB | Boş sayfa: `TP:4 FP:0 FN:0` |
| `combo_hard` | %100,0 | 441,6 | 474,4 | 140,8 KB | 180° düzeltme: **%100,0** |

### 3. DPI Pareto Taraması (`combo_hard`, 12 sayfa)

| DPI | QR (%) | Ort. (ms) | WebP Ort. | Hız |
|---:|---:|---:|---:|---:|
| 120 | %91,7 | 209,7 | 70,4 KB/s | 4,77 sayfa/sn |
| **150 (Önerilen)** | **%100,0** | **304,4** | **117,3 KB/s** | **3,28 sayfa/sn** |
| 180 | %100,0 | 437,1 | 152,8 KB/s | 2,29 sayfa/sn |
| 220 | %100,0 | 724,9 | 248,2 KB/s | 1,38 sayfa/sn |
| 250 | %100,0 | 876,9 | 320,5 KB/s | 1,14 sayfa/sn |

### 4. OMR Optik Okuma Stres Testi (50 sınav × 20 soru = 1.000 soru)

* **Toplam doğruluk:** **%98,7** • **Çift işaretleme Precision / Recall:** `%89,3 / %100,0` • **Ort. süre:** `0,71 ms/kağıt`

| Kategori | Doğru / Toplam | Doğruluk |
| :--- |---:|---:|
| `solid_dark` | 393 / 393 | **%100,0** |
| `faint_pencil` | 146 / 146 | **%100,0** |
| `partial_mark` | 110 / 110 | **%100,0** |
| `erased_smudge` | 83 / 96 | %86,5 |
| `double_mark` | 108 / 108 | **%100,0** |
| `blank_q` | 147 / 147 | **%100,0** |

### 5. Güvenlik, Sahtecilik & Audit Log Zinciri (12/12 PASS)

* **False Accept Rate (FAR):** **`%0,0`** • **HMAC hız:** **`268.183 imza/sn`** • **Audit hız:** **`256.753 kayıt/sn`**

| Test | Sonuç | Durum |
| :--- |---:| :---: |
| `valid_signed_accept` | 1000 / 1000 | PASS |
| `sig_tamper_1char_reject` | 250 / 250 | PASS |
| `payload_tamper_reject` | 250 / 250 | PASS |
| `cross_exam_replay_reject` | 200 / 200 | PASS |
| `malformed_reject` | 210 / 210 | PASS |
| `duplicate_page_detect` | 100 / 100 | PASS |
| `missing_page_detect` | 100 / 100 | PASS |
| `double_bind_same_pkt_reject` | 1 / 1 | PASS |
| `double_bind_same_stu_reject` | 1 / 1 | PASS |
| `audit_chain_intact` | 1 / 1 | PASS |
| `audit_chain_tamper_detect` | 1 / 1 | PASS |
| `blind_read_no_pii_leak` | 1 / 1 | PASS |

*(Canlı HTTP/HTTPS yük testi `Suite 6/6`, çalıştırma sırasında `127.0.0.1:8000` kapalı olduğu için otomatik atlanmıştır.)*

Kendi bilgisayarında tekrar ölçmek ve raporları (`json`, `md`, `html`) üretmek için:

```bash
# Tüm suite'leri çalıştır ve raporlar/ klasörüne kaydet
python benchmark_v2.py --suite all --out-dir raporlar

# Hızlı kontrol modu
python benchmark_v2.py --suite all --out-dir raporlar --quick
```

---

## Kurulum ve Hızlı Başlatma

### Windows (Tek Tıkla)
Depoyu indirip proje klasöründeki **`baslat.bat`** dosyasına çift tıkla.

### Manuel Kurulum
```bash
git clone https://github.com/atakhanndev/obis-sinav-tarayici.git
cd obis-sinav-tarayici

python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
uvicorn main:app --reload
```

Tarayıcıda **`http://127.0.0.1:8000`** adresini aç.

### Hazır Demo Verileri
Uygulama açıldığında bellekte **4 sentetik öğrenci** (`2026001` – `2026004`) ve **3 örnek sınav** hazır gelir:

| Sınav Kodu | Ders / Tür | Yapı |
| :--- | :--- | :--- |
| `2026G-KBU101-V` | Bilgi Teknolojileri Temelleri — Klasik Vize | 2 sayfa, 4 klasik soru × 25p |
| `2026G-KBU102-K` | Algoritma ve Programlama — Karma Sınav | 2 sayfa: S1 (5 OMR × 10p) + S2 (2 klasik × 25p) |
| `2026G-KBU103-T` | Ağ Temelleri — Optik Test (OMR) | 1 sayfa, 5 OMR soru × 20p |

---

<details>
<summary><strong>Proje Yapısı</strong> (görmek için tıkla)</summary>

```text
obis-sinav-tarayici/
├── core.py               # PDF üretimi, QR/HMAC doğrulama, OMR, boş sayfa & gölge kurtarma motoru
├── main.py               # FastAPI arka ucu, bellek içi demo durumu, analiz & OBİS mock adaptörü
├── static/
│   └── index.html        # Tek dosyalık arayüz (saf HTML/CSS/JS + SVG grafikler)
├── benchmark.py          # v1 hız ve WebP boyut testi betiği
├── benchmark_v2.py       # Benchmark Suite v2.0 (ölçekleme, bozulma, DPI, OMR, güvenlik, HTTP)
├── raporlar/             # Üretilen JSON / MD / HTML benchmark raporları (.gitignore ile hariç tutulur)
├── BENCHMARK.md          # Yerel bilgisayarda üretilen ham benchmark raporu
├── DEMO_REHBERI.md       # 5 dakikalık canlı sunum akışı ve SSS rehberi
├── requirements.txt      # Python bağımlılıkları
├── baslat.bat            # Windows tek tıkla başlatma betiği
├── .gitignore            # Sanal ortam, geçici tarama ve önbellek hariç tutma kuralları
└── storage/scans/        # Geçici WebP tarama çıktıları (.gitignore ile hariç tutulur)
```

</details>

<details>
<summary><strong>Temel API Uç Noktaları</strong> (görmek için tıkla)</summary>

| Grup | Uç Nokta | Açıklama |
| :--- | :--- | :--- |
| Sistem | `GET /api/system/status`, `POST /api/system/cleanup-orphans`, `POST /api/reset` | Yerel disk/WebP durumu, artık dosya temizliği, demo sıfırlama |
| Öğrenci | `GET/POST /api/students`, `DELETE /api/students/{student_no}`, `GET /api/students/template-csv`, `POST /api/students/import-csv` | Sınıf listesi CRUD ve CSV içe aktarma |
| Sınav | `GET/POST /api/exams`, `PUT /api/exams/{exam_id}/weights`, `PUT /api/exams/{exam_id}/answer-key` | Sınav tanımı, ağırlık (toplam = 100) ve cevap anahtarı |
| Tarama | `GET /api/exams/{exam_id}/sample-pdf`, `POST /api/exams/{exam_id}/run-quick-demo`, `POST /api/exams/{exam_id}/upload-scan` | Örnek PDF üretimi, tek tık demo ve PDF tarama hattı |
| İnceleme | `POST /api/review/{page_id}/assign`, `POST /api/blank/{page_id}/restore` | Elle sayfa eşleştirme ve atlanan boş sayfayı geri alma |
| Puanlama | `POST /api/papers/{paper_id}/scores`, `POST /api/papers/{paper_id}/omr-override` | Klasik puan kaydı ve OMR şık düzeltme |
| İtiraz | `POST /api/papers/{paper_id}/objections`, `POST /api/objections/{objection_id}/resolve` | Öğrenci itirazı oluşturma ve akademisyen çözümleme |
| Çıktı & Mock | `GET /api/exams/{exam_id}/results`, `GET .../export-csv`, `GET .../export-json`, `GET .../obis-export`, `POST .../obis-mock-sync` | Sonuçlar, CSV/JSON rapor ve simüle OBİS aktarımı |

</details>

---

## Ür-Ge Vizyonu: Hocalar QR Kodunu Nasıl Üretecek?

Gerçek saha kullanımında hiçbir akademisyenin Word'e tek tek QR yapıştırması beklenmez. Bu prototipin üretime taşınması için üç saha modeli planlanmaktadır:

| Model | Nasıl Çalışır? | Güçlü Yönü |
| :--- | :--- | :--- |
| **1. PDF Kalıp Bindirme (Overlay)** | Hoca normal PDF sınavını yükler; sistem sayfayı otomatik küçültüp üst şeride öğrenci adı, no, kitapçık ve imzalı QR basarak baskıya hazır tek PDF verir. | Sıfır şablon öğrenme, küçük-orta sınıflarda çok pratik. |
| **2. ÖSYM Tipi QR Etiket (Sticker)** | Soru kitapçığı değişmez; sınıf listesinden 24'lü / 40'lı A4 QR etiket PDF'i üretilip yoklama sırasında yapıştırılır. | Fotokopi akışına hiç dokunmaz, yedek etiket esnektir. |
| **3. Anonim Paket QR** | QR'da öğrenci no değil benzersiz paket kodu (`PKT-0482`) yazar; kağıtlar rastgele dağıtılır, 1. sayfadaki öğrenci no eşleşmesiyle tüm sayfalar toplanır. | Gelmeyen/eklenen öğrenci kaosu sıfır, **gerçek kör okuma** sağlar. |

---

## Üretim (v1) Yol Haritası

- [ ] **PDF Kalıp Bindirme (Overlay)** ve/veya **Anonim Paket QR** üretim modülü
- [ ] Bellek içi yapı yerine **SQLite / PostgreSQL** kalıcı veri katmanı
- [ ] HMAC gizli anahtarının ortam değişkeninden (`.env`) okunması
- [ ] Kurumsal **SSO ve rol bazlı yetkilendirme** (akademisyen / gözetmen / öğrenci)
- [ ] Çok çekirdekli (multiprocess) toplu tarama hızlandırması
- [ ] Yetki ve API şeması kapsamında gerçek **OBİS entegrasyon adaptörü**
- [ ] `pytest` otomatik duman ve birim testleri

---

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır. *(Depoya `LICENSE` dosyasını eklediğinde bu bağlantı otomatik aktif olur.)*

---

<div align="center">
  Geliştirici: <strong>Atakhan Özfidan</strong> • <a href="https://github.com/atakhanndev">github.com/atakhanndev</a>
</div>