# OBİS Sınav Tarama & Otomatik Eşleştirme (PoC)

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-QR%20%26%20G%C3%B6r%C3%BCnt%C3%BC%20%C4%B0%C5%9Fleme-5C3EE8?logo=opencv&logoColor=white)
![PyMuPDF](https://img.shields.io/badge/PyMuPDF-PDF%20Motoru-E11D48)
![Durum](https://img.shields.io/badge/Durum-Veritabans%C4%B1z%20Demo%20(PoC)-0EA5E9)

Aydın Adnan Menderes Üniversitesi (ADÜ) OBİS'teki soru bazlı sınav giriş yükünü azaltmak amacıyla hazırlanmış, **veritabansız kavram kanıtı (PoC)** prototipi.

Amaç, tüm sınav kâğıtlarını tarayıcıdan toplu olarak yükleyip tek hamlede doğru öğrencilere tanımlamak ve hem **test** hem **klasik** sınavları dijital arşive dahil etmektir.

---

## Bu Proje Neden Çıktı?

Üniversitede sınav notları için konuşulan yeni soru bazlı veri giriş sisteminde pratik açıdan ciddi bir iş yükü sorunu görünüyor:

* Örneğin **300 öğrencinin** girdiği **20 soruluk bir test sınavında**, öğretim elemanının her öğrenci için işaretlenen şıkkı ve doğru şıkkı tek tek sisteme girmesi **6.000 ayrı veri girişi** anlamına geliyor.
* Bu yaklaşım hocalar için açık bir zaman kaybı ve hata kaynağı oluşturuyor.
* Üstelik **klasik (açık uçlu) sınav** yapan hocalar için benzer bir dijital iş akışı düşünülmüş görünmüyor.

**İlk çözüm fikrim:** Klasik ve test kâğıtlarının tamamını tarayıcı aracılığıyla sisteme yüklemek; her sınav kâğıdının köşesinde yazılı olan öğrenci numarasını tarayıp inceleyen bir araç sayesinde tüm kâğıtları tek seferde öğrencilere tanımlamak.

---

## Fikir Nasıl Gelişti? (İlk Fikir → Geliştirilen Sistem)

Başlangıç fikrini gerçek üniversite koşullarında daha hatasız ve güvenli çalışacak şekilde birlikte genişlettik:

| Konu | İlk Fikir / Eski Yaklaşım | Bu Prototipte Geliştirilen Çözüm |
| :--- | :--- | :--- |
| **Kâğıt tanıma** | Köşedeki öğrenci numarasını metin (OCR) olarak okumak | Zımba, kıvrılma, leke ve ters taramaya dayanıklı, **HMAC-SHA256 imzalı QR kod** (`ERROR_CORRECT_H`) |
| **Yön ve okunabilirlik** | Kâğıdın düz taranmasını beklemek | OpenCV ile **0° / 90° / 180° / 270°** otomatik döndürme ve düşük kontrast için **Otsu eşikleme** |
| **Sınav türleri** | Test için soru bazlı tek tek manuel şık girişi | **Klasik ve test** kâğıtlarını aynı tarama hattına alma; klasikte bölünmüş ekranla soru bazlı puanlama demosu |
| **Sorunlu / yedek kâğıtlar** | Hatalı okuma tüm süreci bozabilir | QR'sız, bozuk imzalı veya çift sayfa şüphesi taşıyan evrakları **Kontrol Bekleyenler** havuzunda izole etme |
| **Sahtecilik / karışıklık** | Sadece numara kontrolü | QR içine `sınav_kodu`, `öğrenci_no`, `kitapçık`, `sayfa_no` ve 6 karakterlik sunucu imzası gömme |
| **Depolama boyutu** | Büyük renkli tarama dosyaları | 180 DPI **gri tonlamalı WebP** sıkıştırma (`quality=75`) |
| **Kurulum ve sunum** | Veritabanı gerektiren yapı | Tanıtım için SQLite/MySQL gerektirmeyen, **bellekte (RAM) çalışan** ve tek tıkla sıfırlanabilen demo |

---

## Mevcut Sistem vs. Önerilen Sistem

| Kriter | Mevcut Manuel Yaklaşım | Önerilen QR Tarama Akışı |
| :--- | :--- | :--- |
| **300 öğrenci × 20 soru iş yükü** | 6.000 ayrı manuel giriş | Tek toplu PDF yükleme |
| **Klasik sınav desteği** | Doğrudan tarama/eşleştirme akışı yok | Kâğıt öğrenciye bağlanır, bölünmüş ekranda puanlanır |
| **Hata ve yedek kâğıt yönetimi** | Toplu kontrol zor | Yalnızca sorunlu 3–5 kâğıt ayrı sekmeden elle atanır |
| **İtiraz ve kâğıt görme** | Fiziki dilekçe ve ofis trafiği | Taranmış kâğıt dijitalde saklanır (öğrenci ekranı yol haritasında) |
| **Akreditasyon / soru analizi** | Yoğun manuel veri girişine bağlı | Eşleşme sonrası otomatik raporlanabilir altyapı |

---

## Ne İşe Yarar?

Bu prototip, fikrin teknik olarak gerçekten çalışabildiğini uçtan uca gösterir:

### Şu An Çalışan Özellikler (PoC)
* **İmzalı QR kodlu PDF üretimi:** Demo öğrenciler için Türkçe karakter destekli, çok sayfalı klasik veya test sınav PDF'i oluşturur; istenirse test amaçlı 1 adet QR'sız yedek sayfa ekler.
* **Toplu PDF parçalama ve eşleştirme:** Yüklenen PDF'i sayfalara ayırır, ters/yan sayfaları düzeltir, WebP olarak kaydeder ve HMAC imzasını doğrulayarak öğrenciye bağlar.
* **Hata izolasyonu:** QR kodu okunamayan, başka sınava ait olan, imzası geçersiz olan veya aynı öğrenciye ikinci kez düşen sayfaları otomatik olarak **Kontrol Bekleyenler** sekmesine ayırır.
* **Elle eşleştirme:** Sorunlu kâğıtları açılır listeden öğrenci, kitapçık ve sayfa numarası seçerek tek tıkla ilgili öğrenciye bağlar.
* **Bölünmüş ekran inceleme:** Solda yakınlaştırmalı ve 90° döndürmeli taranmış kâğıt, sağda doğrulama bilgisi ve klasik sınavlar için canlı toplam not hesaplayan demo puanlama paneli sunar.
* **Rapor ve sıfırlama:** Eşleşme sonuçlarını **JSON** olarak indirir; **Demo'yu Sıfırla** butonuyla tüm oturumu başlangıç haline döndürür.
* **İnternetsiz (offline) arayüz:** Harici CDN veya font çekmez; sunum ortamında internet olmadan da aynı görünümle açılır.

### Kapsam Dışı / Gelecek Sürümde Olması Gerekenler
Bu depo bir **ürün değil, fikir tanıtım prototipidir**. Gerçek üniversite sistemine dönüşürse şu katmanlar eklenmelidir:
* Test sınavları için otomatik optik kutucuk okuma (OMR) ve cevap anahtarı karşılaştırması.
* Öğrenci tarafında kâğıt görüntüleme ve dijital itiraz ekranı.
* Kalıcı veritabanı, kurumsal kimlik doğrulama (SSO) ve gerçek OBİS entegrasyonu.

---

## Kimin İşine Yarar?

* **Öğretim Elemanları (Hocalar):** Yüzlerce öğrenci için tek tek şık veya not girmekten kurtulur; yalnızca okunamayan birkaç istisna kâğıtla ilgilenir. Klasik sınavları da ekranı ikiye bölerek hızlıca puanlayıp arşivler.
* **Öğrenciler:** Gelecekteki öğrenci ekranıyla kendi taranmış sınav kâğıdını şeffaf biçimde görebilir, puanlama hatalarına gereksiz ofis ve dilekçe trafiği olmadan itiraz edebilir.
* **Bölüm ve Üniversite Yönetimi (Akreditasyon Kurulları):** Soru bazlı başarı istatistiklerini ve ders öğrenme çıktısı (akreditasyon) verilerini hocalara ekstra angarya çıkarmadan üretebilir; sınav evraklarını düşük boyutlu dijital arşivde saklar.

---

## QR Kod Yapısı

Her sayfanın sağ üst köşesine, zımba ve kıvrılma payından uzak olacak şekilde yüksek hata düzeltmeli bir QR kod basılır:

```json
{
  "e": "2026G-KBU101-V",
  "s": "2026001",
  "b": "K",
  "p": "1/2",
  "h": "8f3a1c"
}
```

* **`e`** — Sınav kodu (dönem, ders, tür)
* **`s`** — Öğrenci numarası
* **`b`** — Kitapçık türü (`A`, `B` veya klasik için `K`)
* **`p`** — Sayfa sırası / toplam sayfa
* **`h`** — Gizli anahtarla üretilen **HMAC-SHA256** imzasının ilk 6 karakteri (sahte veya bozuk QR üretimini engellemek için)

---

## Klasör Yapısı

```text
obis-sinav-tarayici/
├── .gitignore
├── README.md
├── requirements.txt
├── core.py          # HMAC-SHA256 QR üretme, PDF oluşturma, OpenCV tarama ve WebP dönüştürme
├── main.py          # FastAPI sunucusu ve veritabansız (RAM içi) REST API
├── baslat.bat       # Windows için tek tıkla başlatma kısayolu (isteğe bağlı)
└── static/
    └── index.html   # Harici bağımlılıksız, tek dosya yönetim ve sunum arayüzü
```

---

## Kurulum ve Çalıştırma

### 1) Depoyu indir
```bash
git clone [https://github.com/atakhanndev/obis-sinav-tarayici.git](https://github.com/atakhanndev/obis-sinav-tarayici.git)
cd obis-sinav-tarayici
```

### 2) Gerekli paketleri kur
```bash
python -m pip install -r requirements.txt
```
*(Windows'ta `python` komutu bulunamazsa başına `py` koyarak `py -m pip install -r requirements.txt` yazabilirsiniz.)*

### 3) Sunucuyu başlat
```bash
python -m uvicorn main:app --reload
```

Tarayıcıda **`http://127.0.0.1:8000`** adresini açın. (Otomatik API dokümantasyonu: `http://127.0.0.1:8000/docs`)

---

## 1 Dakikalık Demo Akışı

1. **Örnek PDF İndir** butonuna tıklayarak 4 sentetik öğrenci × 2 sayfa + 1 QR'sız yedek sayfadan oluşan **9 sayfalık** test PDF'ini indirin.
2. İndirdiğiniz PDF'i sürükle-bırak yükleme alanına bırakın.
3. **Eşleşen Kağıtlar** sekmesinden bir öğrencide **Kağıdı İncele** diyerek bölünmüş ekranı, döndürme/yakınlaştırma araçlarını ve canlı puan toplamını deneyin.
4. **Kontrol Bekleyenler** sekmesine geçip QR'sız yedek sayfayı bir öğrenciye elle bağlayın (aynı sayfa numarası seçildiğinde çift sayfa uyarısı da test edilebilir).
5. İsterseniz **Eski Sistem vs Öneri** sekmesini sunum özeti olarak kullanın ve **JSON Raporu** ile çıktıyı indirin.

---

## Veri ve Demo Notu

* Proje **veritabansız** çalışır; öğrenci, sınav ve demo puan kayıtları yalnızca RAM'de tutulur.
* İşlenen sayfa görselleri önizleme için geçici olarak `storage/scans/` klasörüne `WebP` olarak yazılır; **Demo'yu Sıfırla** tıklandığında veya sunucu yeniden başladığında otomatik temizlenir.
* İçerideki tüm öğrenci kayıtları (`2026001`–`2026004`) **tamamen sentetiktir**, gerçek öğrenci verisi içermez.
* `core.py` içindeki varsayılan `OBIS_QR_SECRET` değeri yalnızca demo amaçlıdır; gerçek kullanımda ortam değişkeni üzerinden güçlü bir anahtarla değiştirilmelidir.

---

## Kim Tarafından Yapıldı?

* **Atakhan Özfidan** ([@atakhanndev](https://github.com/atakhanndev)) — Aydın Adnan Menderes Üniversitesi, Söke Meslek Yüksekokulu, Kurumsal Bilişim Uzmanlığı.  
  *Fikir sahibi, problem tespiti, çözüm kurgusu, test ve proje yayını.*
* **Yapay Zekâ Desteği — Gemini (Google)**  
  *Teknik mimari önerileri (QR/HMAC doğrulama, hata havuzu ve işlem hattı), Python/FastAPI/OpenCV prototip kodlarının hazırlanması, arayüz geliştirme ve dokümantasyon desteği.*

---

## Sorumluluk Reddi

Bu çalışma Aydın Adnan Menderes Üniversitesi'nin veya OBİS'in **resmi bir projesi/ürünü değildir**. Öğrenci gözünden geliştirilmiş, tanıtım ve fikir doğrulama amaçlı bağımsız bir kavram kanıtı (PoC) çalışmasıdır.
