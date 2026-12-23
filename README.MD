<div align="center">

# OBİS Sınav Tarama & Eşleştirme

<p><strong>Klasik, optik test (OMR) ve karma sınav kağıtlarını tek bir PDF taramasıyla öğrenciye eşleştiren, optik şıkları okuyan, analiz üreten ve OBİS aktarım sözleşmesini simüle eden yerel (on-premise) kavram kanıtı (PoC).</strong></p>

<p>
  <img src="https://img.shields.io/badge/S%C3%BCr%C3%BCm-v0.3.0-2563eb?style=flat-square" alt="Sürüm v0.3.0" />
  <img src="https://img.shields.io/badge/Python-3.14%20tested-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.14 tested" />
  <img src="https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI Backend" />
  <img src="https://img.shields.io/badge/OpenCV-G%C3%B6r%C3%BCnt%C3%BC%20%C4%B0%C5%9Fleme-5c3ee8?style=flat-square&logo=opencv&logoColor=white" alt="OpenCV Görüntü İşleme" />
  <img src="https://img.shields.io/badge/PyMuPDF-PDF%20Motoru-1d4ed8?style=flat-square" alt="PyMuPDF PDF Motoru" />
  <img src="https://img.shields.io/badge/KVKK-On--Premise-15803d?style=flat-square" alt="KVKK On-Premise" />
  <img src="https://img.shields.io/badge/Gemini-AI%20Destekli-8E75B2?style=flat-square&logo=googlegemini&logoColor=white" alt="Gemini AI Destekli" />
</p>

<p>
  <a href="https://github.com/atakhanndev/obis-sinav-tarayici/commits/main"><img src="https://img.shields.io/github/last-commit/atakhanndev/obis-sinav-tarayici?style=flat-square" alt="Last Commit" /></a>
  <a href="https://github.com/atakhanndev/obis-sinav-tarayici/stargazers"><img src="https://img.shields.io/github/stars/atakhanndev/obis-sinav-tarayici?style=flat-square&color=007ec6" alt="GitHub Stars" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Lisans-MIT-d97706?style=flat-square" alt="Lisans MIT" /></a>
</p>

<p>
  <a href="#kurulum">Kurulum</a> •
  <a href="#mimari-akis">Mimari Akış</a> •
  <a href="#benchmark-v20">Benchmark v2.0</a> •
  <a href="#guvenlik">Güvenlik</a> •
  <a href="DEMO_REHBERI.md">Demo Rehberi</a>
</p>

</div>

> **Bilgilendirme:** Bu proje **Aydın Adnan Menderes Üniversitesi Söke MYO — Kurumsal Bilişim Uzmanlığı** kapsamında geliştirilen bağımsız bir kavram kanıtı (PoC) çalışmasıdır. **Resmi ADÜ OBİS servislerine veya SSO altyapısına bağlanmaz;** tüm öğrenci verileri sentetiktir ve oturum boyunca yalnızca yerel bellekte (RAM) tutulur.

---

## Ön İzleme ve Problem → Çözüm

<div align="center">
  <!-- Gerçek ekran görüntüsü veya GIF yolunu güncelleyin -->
  <img src="docs/assets/onizleme.gif" alt="OBİS Sınav Tarama & Eşleştirme arayüz ön izlemesi" width="90%" />
  <br />
  <sub><em>Bölünmüş ekran inceleme, otomatik OMR sonucu ve anlık istatistik akışı (2026G-KBU102-K demo seti).</em></sub>
</div>

<br />

| Boyut | Geleneksel / Manuel Süreç | OBİS Sınav Tarama & Eşleştirme |
| :--- | :--- | :--- |
| **Optik Şık Girişi (300 öğrenci × 20 soru)** | 6.000 ayrı manuel işlem | Tek PDF yüklemesiyle **0,71 ms/kağıt** OMR okuma (`%98,7` doğruluk) |
| **Donanım İhtiyacı** | Özel ve maliyetli optik okuyucu | Fotokopi makinesi PDF'i veya telefon çekimi (**9/9 bozulma profilinde %100 QR**) |
| **Tarama ve İşleme Hızı** | Saatler süren ayırma ve kontrol | **100 sayfa:** 36,02 sn · **300 sayfa:** 95,76 sn (RAM tepe: **15,2 MB**) |
| **Güvenlik ve Gizlilik (KVKK)** | Kağıt dolaşımı veya harici bulut riski | **%0,0 FAR** HMAC-SHA256 imza, **2.115/2.115** güvenlik testi, %100 on-premise |

---

<a id="mimari-akis"></a>

## Mimari ve Çalışma Akışı

```mermaid
flowchart LR
    A["1. Tek PDF Yükleme<br/>(Fotokopi / Telefon)"] --> B["2. Ön İşleme<br/>150–180 DPI gri tonlama · .webp<br/>Yön, gölge ve boş sayfa kontrolü"]
    B --> C{"3. İmzalı QR Doğrulama<br/>(HMAC-SHA256)"}
    C -->|Geçerli| D["4. Puanlama & Çıktı<br/>Otomatik OMR + Bölünmüş Ekran"]
    C -->|Bozuk / İmzasız / Çift| E["Kontrol Bekleyenler<br/>Havuzu"]
    E --> D
    D --> F["Saf SVG İstatistikler<br/>Audit Log · CSV / JSON / OBİS Önizleme"]
```

---

## Öne Çıkan Özellikler

* **Çoklu Sınav Desteği:** Klasik, optik test (OMR) ve karma sınav kağıtlarını tek PDF akışında öğrenciyle eşleştirir.
* **Saha Koşullarına Dayanıklı Ön İşleme:** 180° ters sayfaları otomatik düzeltir (`%100,0`), gölgeli/eğik/bulanık çekimlerde QR bütünlüğünü korur ve çift taraflı boş arka sayfaları sıfır hatayla (`TP:4 FP:0 FN:0`) ayıklar.
* **Kriptografik QR & Kurcalama Koruması:** HMAC-SHA256 imza, sınav/sayfa/kitapçık bağlama ve özet zincirli (audit chain) kayıt yapısı ile sahte veya tekrarlı (replay) kağıtları yakalar.
* **Bölünmüş Ekran & Kör Okuma:** Sol panelde taranmış kağıt, sağ panelde otomatik OMR ve klasik puanlama; kimlik sızıntısız (`blind_read_no_pii_leak`) kör okuma desteği.
* **Harici Kütüphanesiz Analiz & Çıktı:** Ortalama, medyan, geçme oranı ve soru bazlı dağılımlar saf SVG ile hesaplanır; Excel uyumlu CSV, JSON ve simüle OBİS aktarımı üretilir.

---

<a id="benchmark-v20"></a>

## Benchmark Suite v2.0 — Performans & Doğrulama Raporu

<div align="center">

<p>
  <img src="https://img.shields.io/badge/300%20Sayfa-95.76%20sn%20(-16.4%25)-2563eb?style=for-the-badge" alt="300 Sayfa Süresi" />
  <img src="https://img.shields.io/badge/Bozulma%20Matrisi-9%2F9%20QR%20%25100-15803d?style=for-the-badge" alt="Bozulma Matrisi QR" />
  <img src="https://img.shields.io/badge/OMR%20Stres%20Testi-%2598.7%20Doğruluk-7c3aed?style=for-the-badge" alt="OMR Doğruluk" />
</p>
<p>
  <img src="https://img.shields.io/badge/G%C3%BCvenlik%20Matrisi-12%2F12%20%7C%20FAR%20%250.0-059669?style=for-the-badge" alt="Güvenlik 12/12" />
  <img src="https://img.shields.io/badge/RAM%20Tepe%20Kullan%C4%B1m%C4%B1-15.2%20MB-0891b2?style=for-the-badge" alt="RAM Tepe" />
  <img src="https://img.shields.io/badge/Önerilen%20DPI-150%20DPI%20(3.28%20s%2Fsn)-d97706?style=for-the-badge" alt="Önerilen DPI" />
</p>

<sub><b>Test Ortamı:</b> Windows 11 · Python 3.14.7 · 12 mantıksal çekirdek · OpenCV 5.1.0 · PyMuPDF / qrcode / psutil: Var · <code>Seed: 2026</code> · Koşum: <code>2026-12-22 22:51:18</code></sub>

</div>

### Suite 1/6 — Ölçekleme & Darboğaz Analizi (`180 DPI`)

| Paket | Toplam Süre | Hız | Ort. / Sayfa | p95 | QR Başarısı | WebP | RAM Tepe | Aşama `r / b / q / e / w` (ms) | v0.3 Farkı |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **50 sayfa** | 19,06 sn | 2,62 s/sn | 381,0 ms | 544,7 ms | `%98,0` | 77,4 KB/s | 17,8 MB | `25,96 / 3,54 / 34,25 / 10,13 / 307,1` | — |
| **100 sayfa** | 36,02 sn | 2,78 s/sn | 360,1 ms | 423,2 ms | `%99,0` | 77,4 KB/s | **15,2 MB** | `25,18 / 3,19 / 23,81 / 9,4 / 298,5` | `+2,1%` |
| **300 sayfa** | **95,76 sn** | **3,13 s/sn** | **319,1 ms** | **401,4 ms** | **`%99,3`** | 77,4 KB/s | **15,2 MB** | `22,79 / 2,88 / 20,67 / 8,12 / 264,6` | **`-16,4%`** |

```mermaid
pie showData
    title 300 Sayfa Aşama Süre Dağılımı (ort. 319,1 ms / sayfa)
    "w (WebP)" : 264.6
    "r" : 22.79
    "q (QR)" : 20.67
    "e" : 8.12
    "b" : 2.88
```

> **Darboğaz Bulgusu:** Toplam sürenin yaklaşık **%82,9**'u `w` aşamasında (`264,6 / 319,1 ms`) harcanmaktadır. RAM tüketimi 50 sayfadan 300 sayfaya çıkarken artış göstermemiş (**15,2 MB** tepe değeri korunmuştur).

---

### Suite 2/6 — Gerçek Dünya Bozulma Matrisi (`9 profil × 16 sayfa · 180 DPI`)

| Bozulma Profili | QR Başarısı | Ort. Süre | p95 | WebP Boyutu | Özel Metrik / Durum |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `clean` | `%100,0` | 300,7 ms | 322,2 ms | 76,8 KB | Referans profil |
| `rot_180` | `%100,0` | 332,3 ms | 342,5 ms | 78,8 KB | `180° düzeltme: %100,0` |
| `skew_6deg` | `%100,0` | 321,0 ms | 327,4 ms | 89,7 KB | Eğim toleransı tam |
| `phone_perspective` | `%100,0` | 323,5 ms | 330,3 ms | 64,3 KB | Perspektif düzeltme tam |
| `shadow_heavy` | `%100,0` | 321,5 ms | 330,1 ms | 78,8 KB | Ağır gölge altında tam |
| `noise_lowlight` | `%100,0` | 599,6 ms | 616,1 ms | **475,3 KB** | `6,19×` boyut şişmesi uyarısı |
| `phone_jpeg_blur` | `%100,0` | **300,4 ms** | **311,2 ms** | **60,8 KB** | Sıkıştırma + bulanıklık tam |
| `duplex_blank` | `%100,0` | **278,6 ms** | 370,9 ms | 146,9 KB | `Boş sayfa: TP:4 · FP:0 · FN:0` |
| `combo_hard` | `%100,0` | 441,6 ms | 474,4 ms | 140,8 KB | `180° düzeltme: %100,0` |

> **⚠️ Depolama Notu:** Düşük ışık ve yüksek gürültü içeren `noise_lowlight` profilinde WebP boyutu temiz sayfaya kıyasla **6,19×** büyümektedir (`76,8 KB` → `475,3 KB/sayfa`).

---

### Suite 3/6 — DPI Pareto Taraması (`combo_hard · 12 sayfa`)

```mermaid
xychart-beta
    title "DPI vs. Ortalama İşleme Süresi (combo_hard profili)"
    x-axis ["120 DPI", "150 DPI (Önerilen)", "180 DPI", "220 DPI", "250 DPI"]
    y-axis "Ort. Süre (ms / sayfa)" 0 --> 950
    bar [209.7, 304.4, 437.1, 724.9, 876.9]
    line [209.7, 304.4, 437.1, 724.9, 876.9]
```

| Çözünürlük | QR Başarısı | Ort. / Sayfa | WebP / Sayfa | İşleme Hızı | Değerlendirme |
| :---: | :---: | :---: | :---: | :---: | :--- |
| `120 DPI` | `%91,7` | 209,7 ms | 70,4 KB/s | 4,77 sayfa/sn | QR kaybı başlıyor |
| **`150 DPI` ★** | **`%100,0`** | **304,4 ms** | **117,3 KB/s** | **3,28 sayfa/sn** | **Önerilen Pareto optimum** |
| `180 DPI` | `%100,0` | 437,1 ms | 152,8 KB/s | 2,29 sayfa/sn | Yüksek güvenlik payı |
| `220 DPI` | `%100,0` | 724,9 ms | 248,2 KB/s | 1,38 sayfa/sn | Gereksiz maliyet artışı |
| `250 DPI` | `%100,0` | 876,9 ms | 320,5 KB/s | 1,14 sayfa/sn | Süre **2,88×**, boyut **2,73×** (150 DPI'a göre) |

---

### Suite 4/6 — OMR Optik Okuma Stres Testi (`50 sınav × 20 soru = 1.000 soru`)

| İşaretleme Senaryosu | Başarı | Oran | Görsel Dağılım |
| :--- | :---: | :---: | :--- |
| `solid_dark` *(Koyu / tam)* | `393 / 393` | **`%100,0`** | `██████████` |
| `faint_pencil` *(Silik kalem)* | `146 / 146` | **`%100,0`** | `██████████` |
| `partial_mark` *(Kısmi işaret)* | `110 / 110` | **`%100,0`** | `██████████` |
| `double_mark` *(Çift işaret)* | `108 / 108` | **`%100,0`** | `██████████` |
| `blank_q` *(Boş bırakılmış)* | `147 / 147` | **`%100,0`** | `██████████` |
| `erased_smudge` *(Silinti izi)* | `83 / 96` | **`%86,5`** | `████████▋░` |

> **Özet:** Toplam Doğruluk **`%98,7` (987 / 1.000)** · Çift İşaretleme Precision / Recall: **`%89,3` / `%100,0`** · Hız: **`0,71 ms / kağıt`**. Hiçbir çift işaretleme kaçırılmamış (`Recall %100,0`); 13 yanlış pozitifin tamamı silinti izi (`erased_smudge`) vakalarından kaynaklanarak güvenli biçimde insan kontrolüne yönlendirilmektedir.

---

<a id="guvenlik"></a>

### Suite 5/6 — Güvenlik, Sahtecilik & Audit Log Zinciri (`12/12 Geçti`)

| # | Güvenlik Kontrolü | Sonuç | Vektör |
| :---: | :--- | :---: | :---: |
| 1 | `valid_signed_accept` *(Geçerli imzalı QR kabul)* | `✅ OK` | `1.000 / 1.000` |
| 2 | `sig_tamper_1char_reject` *(1 karakter imza bozulması)* | `✅ OK` | `250 / 250` |
| 3 | `payload_tamper_reject` *(İçerik kurcalama reddi)* | `✅ OK` | `250 / 250` |
| 4 | `cross_exam_replay_reject` *(Sınavlar arası tekrar saldırısı)* | `✅ OK` | `200 / 200` |
| 5 | `malformed_reject` *(Bozuk / geçersiz format reddi)* | `✅ OK` | `210 / 210` |
| 6 | `duplicate_page_detect` *(Mükerrer sayfa tespiti)* | `✅ OK` | `100 / 100` |
| 7 | `missing_page_detect` *(Eksik sayfa tespiti)* | `✅ OK` | `100 / 100` |
| 8 | `double_bind_same_pkt_reject` *(Aynı paket çift bağlama)* | `✅ OK` | `1 / 1` |
| 9 | `double_bind_same_stu_reject` *(Aynı öğrenci çift bağlama)* | `✅ OK` | `1 / 1` |
| 10 | `audit_chain_intact` *(Denetim zinciri bütünlüğü)* | `✅ OK` | `1 / 1` |
| 11 | `audit_chain_tamper_detect` *(Denetim zinciri müdahale tespiti)* | `✅ OK` | `1 / 1` |
| 12 | `blind_read_no_pii_leak` *(Kör okumada kimlik sızıntısı yok)* | `✅ OK` | `1 / 1` |

> **Kriptografik Performans:** **`2.115 / 2.115`** doğrulama vektörü geçti · **False Accept Rate (FAR): `%0,0`** · HMAC hızı: **`268.183 imza/sn`** · Audit zinciri hızı: **`256.753 kayıt/sn`**.

---

### Suite 6/6 — Canlı HTTP/HTTPS Yük Testi

| Uç Nokta | Durum Kodu | Yanıt | Not |
| :--- | :---: | :---: | :--- |
| `GET /` | `0` | 60,6 ms | `Remote end closed connection without response` |
| `GET /anon` | `0` | 6,5 ms | `Remote end closed connection without response` |
| `GET /openapi.json` | `0` | 16,2 ms | `Remote end closed connection without response` |

> **Durum:** `ATLANDI` — `http://127.0.0.1:8000` adresindeki sunucuya koşum sırasında ulaşılamadığı için `[1, 5, 10, 20]` eşzamanlılık yük testi pas geçildi. Rapor çıktıları: `raporlar\run_20261222_225118.json`, `report_20261222_225118.md`, `report_20261222_225118.html`.

---

<a id="kurulum"></a>

## Hızlı Kurulum ve Çalıştırma

### 1. Tek Tıkla Başlatma (Windows)

```bat
baslat.bat
```

> *İlk çalıştırmada sanal ortamı oluşturur, bağımlılıkları kurar ve yerel sunucuyu başlatır (dosya adı farklıysa güncelleyin).*

### 2. Manuel Kurulum

```bash
git clone [https://github.com/atakhanndev/obis-sinav-tarayici.git](https://github.com/atakhanndev/obis-sinav-tarayici.git)
cd obis-sinav-tarayici

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn main:app --reload
```

Uygulama varsayılan olarak `http://127.0.0.1:8000` adresinde açılır (`GET /` ana arayüz, `GET /anon` anonim mod, `GET /openapi.json` OpenAPI şeması).

---

## Teknik Detaylar

<details>
<summary><b>Klasör Yapısı</b></summary>

```text
obis-sinav-tarayici/
├── main.py                # FastAPI sunucu (ana mod)
├── main_anon.py           # Anonim paket / kör okuma modu
├── benchmarkv2.py         # 6 suitli Benchmark Suite v2.0 (dosya adını güncelleyin)
├── baslat.bat             # Tek tıkla başlatma betiği (Windows)
├── requirements.txt       # Python bağımlılıkları
├── raporlar/              # run_*.json, report_*.md, report_*.html çıktıları
├── docs/assets/           # README ön izleme GIF / ekran görüntüleri
├── DEMO_REHBERI.md        # Adım adım demo akışı
├── ROADMAP.md             # Yol haritası
└── CHANGELOG.md           # Sürüm değişiklik günlüğü
```

</details>

<details>
<summary><b>Teknoloji Yığını ve Konfigürasyon</b></summary>

* **Arka Uç:** Python 3.14.7, FastAPI (veritabansız bellek içi demo yapısı)
* **Görüntü & PDF İşleme:** OpenCV 5.1.0, PyMuPDF, Pillow, `qrcode`, `psutil`
* **Arayüz:** Tek dosya HTML/CSS/JS, harici kütüphanesiz saf SVG grafikler
* **Dışa Aktarım:** Excel uyumlu CSV, JSON, simüle OBİS aktarım önizlemesi

| Ortam Değişkeni | Örnek Değer | Açıklama |
| :--- | :---: | :--- |
| `HMAC_SECRET` | `local-dev-secret` | İmzalı QR doğrulama anahtarı *(varsa güncelleyin)* |
| `SCAN_DPI` | `150` | Pareto optimum önerilen DPI (`180` yüksek pay) |
| `STORAGE_MODE` | `memory` | Yerel bellek (RAM) oturum modu |

</details>

<details>
<summary><b>API Uçları</b></summary>

| Yöntem | Uç Nokta | Açıklama |
| :---: | :--- | :--- |
| `GET` | `/` | Ana uygulama arayüzü |
| `GET` | `/anon` | Anonim mod arayüzü |
| `GET` | `/openapi.json` | FastAPI OpenAPI şeması |
| `POST` | `/api/upload` | Tek PDF yükleme ve ayrıştırma *(gerçek yol ile güncelleyin)* |
| `GET` | `/api/export/csv` | Excel uyumlu CSV çıktı *(gerçek yol ile güncelleyin)* |
| `GET` | `/api/export/json` | Simüle OBİS aktarım sözleşmesi *(gerçek yol ile güncelleyin)* |

</details>

---

## Yardımcı Dokümanlar, Katkı ve Lisans

* **Demo Akışı:** [`DEMO_REHBERI.md`](DEMO_REHBERI.md)
* **Yol Haritası:** [`ROADMAP.md`](ROADMAP.md)
* **Değişiklik Günlüğü:** [`CHANGELOG.md`](CHANGELOG.md)
* **Katkı:** Hata bildirimi veya geliştirme önerileri için GitHub Issue / Pull Request açabilirsiniz.
* **Lisans:** Bu proje [`MIT`](LICENSE) lisansı ile sunulmaktadır.

---

<div align="center">

<p><strong>Atakhan Özfidan</strong> · ADÜ Söke MYO — Kurumsal Bilişim Uzmanlığı</p>

<p>
  <a href="https://github.com/atakhanndev">
    <img src="https://img.shields.io/badge/GitHub-atakhanndev-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub atakhanndev" />
  </a>
  <a href="mailto:atakhanozfidan6@gmail.com">
    <img src="https://img.shields.io/badge/E--posta-atakhanozfidan6%40gmail.com-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="E-posta" />
  </a>
</p>

<sub><a href="https://github.com/atakhanndev">github.com/atakhanndev</a> • <a href="mailto:atakhanozfidan6@gmail.com">atakhanozfidan6@gmail.com</a></sub>

</div>