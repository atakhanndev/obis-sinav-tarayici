### Sentetik PDF Hız ve WebP Boyut Ölçümü

Sistem: Windows-11-10.0.26300-SP0 | Python 3.14.7 | 12 mantıksal çekirdek | Sınav: `MIXED` | DPI: 180 | Stres modu: Kapalı

| Sayfa | PDF Üretim | İşleme (QR+OMR+WebP) | Ort. / Sayfa | Hız | PDF Boyutu | WebP Toplam | Ort. WebP / Sayfa | Eşleşen / OMR / Boş / İnceleme |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 5,48 sn | 35,27 sn | 352,7 ms | 2,8 sayfa/sn | 3,80 MB | 5,19 MB (100 dosya) | 53,2 KB (min 47,5 / maks 58,7) | 100 / 50 / 0 / 0 |
| 300 | 31,95 sn | 114,56 sn | 381,9 ms | 2,6 sayfa/sn | 11,40 MB | 15,59 MB (300 dosya) | 53,2 KB (min 47,5 / maks 58,7) | 300 / 150 / 0 / 0 |

> **Not:** Ölçümler temiz sentetik PDF'ler üzerinden yerel tek çekirdek/iş parçacığı akışıyla alınmıştır. Gerçek fotokopi makinesi veya gölgeli telefon taramalarında arka plan gürültüsü nedeniyle WebP boyutu ve ortalama işlem süresi daha yüksek çıkabilir.