# 5 Dakikalık Canlı Demo & Sunum Rehberi

OBİS Sınav Tarama & Eşleştirme prototipini (Paket 3) hocaya, jüriye veya ekip arkadaşlarına akıcı bir şekilde göstermek için adım adım senaryo.

---

## Sunum Öncesi Ön Hazırlık

1. `baslat.bat` (veya `uvicorn main:app --reload`) ile uygulamayı başlat, `http://127.0.0.1:8000` adresini aç.
2. Önceki denemelerden veri kaldıysa sağ üstteki **Demo'yu Sıfırla** butonuna basıp temiz başla.
3. Tarayıcı yakınlaştırmasını `%100–%110` arasında tut.
4. *(Önerilen B planı)* Önceden **Örnek PDF İndir** ile alınmış bir `2026G-KBU102-K_ornek_sinav.pdf` dosyasını masaüstünde yedek bulundur.
5. Varsa **1 adet gerçek kağıt / telefondan çekilmiş PDF** hazırla; sentetik test sonrası 10 saniyelik ekstra güven etkisi yaratır.
6. Benchmark sayılarını sunmadan önce `BENCHMARK.md` dosyasını açık sekmede tut.

---

## Canlı Gösterim Akışı (5 Dakika)

### 0:00 – 0:30 | Problem & Güvenlik Çerçevesi
* Üstteki yeşil **KVKK / Yerel Barındırma (On-Premise)** şeridine dikkat çek: *"Öğrenci verisi buluta çıkmaz, dış ağ çağrısı sıfırdır."*
* Kısa bir cümleyle **Mimari & KVKK** sekmesini açıp manuel veri girişiyle (ör. 300 öğrenci × 20 soru = 6.000 şık) önerilen akışı karşılaştır.

### 0:30 – 1:15 | Tek Tıkla Karma Sınav Demosu
* Sağ üstten **`2026G-KBU102-K [Karma]`** sınavını seç.
* Stres testi kutucuklarını göster (QR'sız sayfa, OMR işaretleme, duplex boş arka sayfa, 180° ters & gölgeli sayfa) ve **Tek Tıkla Demo Çalıştır** butonuna bas.
* Çıkan performans çubuğunu yüksek sesle oku: toplam süre, sayfa başı ortalama ms, **Köşe ROI**, **Ters düzeltme**, **Gölge kurtarma**, **OMR okunan sayfa** ve **Boş atlandı** sayıları.

### 1:15 – 2:00 | Hata ve İstisna Yönetimi
* **Kontrol Bekleyenler** sekmesine geç.
* QR'sız yedek sayfanın sistemi kilitlemeden ayrı havuza düştüğünü göster.
* Ön yüz ipucu etiketini işaret edip **Öğrenciye Bağla** ile tek tıkla eşleştir.
* Alttaki **Atlanan Boş Arka Sayfalar (Duplex)** bölümünü aç: *"Düşük mürekkepli arka yüzleri çöpe atmıyor; gerekirse incelemeye geri alabiliyoruz."*

### 2:00 – 2:50 | Bölünmüş Ekran Puanlama & Kör Okuma
* **Eşleşen Kağıtlar** sekmesinden bir öğrenci için **Kağıdı İncele**'ye bas.
* Sağ üstteki **Öğrenci Kimliğini Gizle (Kör Okuma)** kutusunu açıp başlığın anonimleştiğini göster.
* OMR bölümünde şıkların otomatik okunduğunu, çift işaretleme varsa **Düzelt** listesinden değiştirilebildiğini göster.
* Klasik sorulara puan girip canlı toplamın 100 üzerinden hesaplandığını göster ve **Klasik Puanları Kaydet**'e bas.

### 2:50 – 3:40 | Sınıf ve Soru Analizi
* **İstatistikler** sekmesine geç.
* KPI kutularını (ortalama, medyan, min/maks, geçme oranı ≥50) ve harici kütüphanesiz **SVG puan dağılım grafiğini** göster.
* Test sorularındaki `A/B/C/D/E` şık dağılımına dikkat çek: *"Akreditasyon ve çeldirici analizi için ek Excel emeği gerekmiyor."*

### 3:40 – 4:25 | Öğrenci Gözü & İtiraz Süreci
* **Öğrenci Gözü** sekmesine geç.
* Salt-okunur öğrenci ekranını gösterip bir soruda **Bu Soruya İtiraz Et** formunu doldur ve gönder.
* Hem sekme rozetinin hem *Eşleşen Kağıtlar* tablosunun uyarı verdiğini işaret et.
* Alttaki **Akademisyen İtiraz Kutusu**'ndan kısa bir not yazıp **Kabul Et** veya **Reddet** diyerek süreci kapat.

### 4:25 – 5:00 | OBİS Aktarım Önizlemesi & Kapanış
* **OBİS Aktarım (Mock)** sekmesine geç.
* 6 maddelik aktarım öncesi kontrol listesini (eksik sayfa, çift işaret, açık itiraz vb.) göster.
* **OBİS'e Aktarımı Simüle Et**'e basıp `OBIS-MOCK-001` makbuzunu ve `audit_flags` alanını göster.
* Kapanışta üstteki **Excel (CSV)** çıktısını ve yeşil şeritteki **Artık Dosyaları Temizle** butonunu anarak bitir.

---

## Sık Sorulan Sorular ve Kısa Yanıtlar

* **QR kod yırtılır, karalanır veya okunmazsa ne olur?**
  > Sayfa kaybolmaz; **Kontrol Bekleyenler** havuzuna düşer. Ön yüz eşleştiyse sistem ön yüz ipucuyla öğrenciyi önceden seçili getirir, tek tıkla elle bağlanır.

* **Özel optik okuyucu almak şart mı?**
  > Hayır. Bölümdeki çok işlevli fotokopi makinesinin *PDF Tara* özelliği yeterlidir. Telefon çekiminden gelen ters ve gölgeli sayfalar için yön düzeltme ve gölge kurtarma hattı eklidir.

* **Klasik el yazısı puanlarını yapay zeka mı veriyor?**
  > Hayır, kasıtlı olarak notu akademisyen verir. Sistem kağıdı doğru öğrenciyle eşleştirip bölünmüş ekranda önüne getirir, test (OMR) şıklarını ise otomatik okur.

* **Biri başka sınavın QR'ını veya çift sayfa koyarsa?**
  > Her QR kodda sınav kodu ve HMAC-SHA256 imza bulunur. Yanlış sınav, bozuk imza veya aynı öğrencinin aynı sayfa numarasından ikinci bir kopyası otomatik reddedilip inceleme havuzuna atılır.

* **KVKK açısından buluta veri gidiyor mu?**
  > Hayır. Sistem tamamen kurum içi (on-premise) çalışacak şekilde tasarlandı; dış ağ çağrısı yoktur. Geçici `.webp` taramaları itiraz süresi bitiminde temizlenebilir.

* **Gerçek OBİS'e bağlı mı?**
  > Bu prototip güvenlik ve yetki gereği gerçek OBİS'e bağlanmaz; **OBİS Aktarım (Mock)** sekmesi canlıya geçişte kullanılacak JSON/CSV sözleşmesini ve doğrulama kurallarını kanıtlar.

* **Hız ve depolama performansı nasıl?**
  > Yerel makinede alınan 100 ve 300 sayfalık sentetik ölçüm sonuçları `BENCHMARK.md` dosyasında yer alır. Gerçek taramalarda gürültü nedeniyle WebP boyutu ve süre biraz daha yüksek olabilir.

* **Neden veritabanı kullanılmadı?**
  > Prototipin kurulum gerektirmeden tek tıkla denenebilmesi ve demo sonrası diskte kalıcı öğrenci verisi bırakmaması için bellek içi tutuldu. Üretim sürümünde SQLite/PostgreSQL katmanı eklenecektir.

---

## Aksilik Durumunda B Planı

* **Tablo/ekran karışırsa:** Sağ üstteki **Demo'yu Sıfırla** butonuna bas ve `Ctrl + F5` ile yenile.
* **PDF yükleme testinde dosya aramak istemezsen:** Masaüstündeki yedek `2026G-KBU102-K_ornek_sinav.pdf` dosyasını sürükleyip bırak.
* **Gerçek kamera çekiminde bir şık çift/yanlış okunursa:** *"Gerçek hayatta silgi izi olabiliyor"* deyip bölünmüş ekrandaki **Düzelt** menüsünün nasıl 1 saniyede müdahale imkanı verdiğini göster.