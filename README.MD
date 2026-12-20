# OBİS Sınav Tarama & Otomatik Eşleştirme (Prototip)

Çok sayıda öğrencinin katıldığı sınavlarda tek tek şık veya not girmek yerine, sınav kağıtlarını toplu tarayıp imzalı QR kodlar üzerinden öğrencilere otomatik tanımlayan **veritabansız kavram kanıtı (PoC)** prototipi.

## Problem ve Çözüm
* **Problem:** 300 öğrencinin girdiği 20 soruluk bir testte soru bazlı veri girişi 6.000 ayrı işlem demektir; klasik sınavlar için ise doğrudan dijital arşivleme akışı yoktur.
* **Çözüm:** Her kağıda sınav kodu, öğrenci no, kitapçık türü, sayfa numarası ve kısa HMAC-SHA256 doğrulama imzası içeren bir QR kod basılır. Toplu taranan PDF tek seferde yüklenir; sistem ters/yan sayfaları düzeltir, gri tonlamalı WebP olarak kaydeder ve okunamayan evrakları **Kontrol Bekleyenler** havuzuna ayırır.

## Öne Çıkan Özellikler
* **Veritabansız (RAM İçi) Demo:** Harici veritabanı kurulumu gerektirmez; tek tıkla sıfırlanabilir.
* **İmzalı QR Kodlu PDF Üretimi:** Sentetik demo öğrenciler için Türkçe karakter destekli çok sayfalı PDF üretir.
* **Yön Düzeltme & WebP Sıkıştırma:** OpenCV 0°/90°/180°/270° açılarda QR arar ve sayfaları düşük boyutta saklar.
* **Hata İzolasyonu:** QR'sız, bozuk imzalı veya çift sayfa şüphesi taşıyan evraklar süreci durdurmadan ayrı kuyruğa düşer.
* **Bölünmüş Ekran İnceleme:** Solda yakınlaştırmalı/döndürmeli taranmış kağıt, sağda demo soru puanlama paneli.
* **Offline Uyumlu Arayüz:** Harici CDN veya font bağımlılığı içermez.

## Kurulum ve Çalıştırma

```bash
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload
```

Tarayıcıda **`http://127.0.0.1:8000`** adresini açın.

## Hızlı Demo Akışı
1. **Örnek PDF İndir** butonuna basarak 4 sentetik öğrenci × 2 sayfa + 1 QR'sız yedek sayfadan oluşan PDF'i indirin.
2. İndirdiğiniz PDF'i sürükle-bırak alanına yükleyin.
3. **Eşleşen Kağıtlar** sekmesinden bir öğrencide **Kağıdı İncele** diyerek bölünmüş ekranı ve demo puan hesabını deneyin.
4. **Kontrol Bekleyenler** sekmesinde QR'sız yedek sayfayı bir öğrenciye elle bağlayın.

## Not
Bu proje yalnızca **tanıtım ve fikir doğrulama** amaçlıdır. Tüm öğrenci kayıtları sentetiktir.