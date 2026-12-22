==============================================================================
 OBİS SINAV TARAMA & EŞLEŞTİRME — BENCHMARK SUITE v2.0
 Ortam: Windows 11 | Python 3.14.7 | 12 çekirdek | OpenCV 5.1.0
 PyMuPDF: Var | qrcode: Var | psutil: Var
 Suitler: scale, degradation, dpi, omr, security, http | Seed: 2026
==============================================================================

[SUITE 1/6] ÖLÇEKLEME & DARBOĞAZ ([50, 100, 300] sayfa, 180 DPI)
------------------------------------------------------------------------------
  •  50 sayfa:  19.06 sn | ort  381.0 ms (p95 544.7) | QR %98.0 | WebP 77.4 KB/s | RAM tepe 17.8 MB | Aşama(r/b/q/e/w): 25.96/3.54/34.25/10.13/307.1 ms
  • 100 sayfa:  36.02 sn | ort  360.1 ms (p95 423.2) | QR %99.0 | WebP 77.4 KB/s | RAM tepe 15.2 MB | Aşama(r/b/q/e/w): 25.18/3.19/23.81/9.4/298.5 ms | v0.3 fark: +2.1%
  • 300 sayfa:  95.76 sn | ort  319.1 ms (p95 401.4) | QR %99.3 | WebP 77.4 KB/s | RAM tepe 15.2 MB | Aşama(r/b/q/e/w): 22.79/2.88/20.67/8.12/264.6 ms | v0.3 fark: -16.4%

[SUITE 2/6] GERÇEK DÜNYA BOZULMA MATRİSİ (9 profil × 16 sayfa, 180 DPI)
------------------------------------------------------------------------------
  • clean           : QR %100.0 | ort  300.7 ms | p95  322.2 ms | WebP  76.8 KB
  • rot_180         : QR %100.0 | ort  332.3 ms | p95  342.5 ms | WebP  78.8 KB | 180°:%100.0
  • skew_6deg       : QR %100.0 | ort  321.0 ms | p95  327.4 ms | WebP  89.7 KB
  • phone_perspective: QR %100.0 | ort  323.5 ms | p95  330.3 ms | WebP  64.3 KB
  • shadow_heavy    : QR %100.0 | ort  321.5 ms | p95  330.1 ms | WebP  78.8 KB
  • noise_lowlight  : QR %100.0 | ort  599.6 ms | p95  616.1 ms | WebP 475.3 KB
  • phone_jpeg_blur : QR %100.0 | ort  300.4 ms | p95  311.2 ms | WebP  60.8 KB
  • duplex_blank    : QR %100.0 | ort  278.6 ms | p95  370.9 ms | WebP 146.9 KB | Boş(TP:4 FP:0 FN:0)
  • combo_hard      : QR %100.0 | ort  441.6 ms | p95  474.4 ms | WebP 140.8 KB | 180°:%100.0
  => Boyut şişme uyarısı: 'noise_lowlight' temiz sayfaya göre 6.19x (76.8 -> 475.3 KB/sayfa)

[SUITE 3/6] DPI PARETO TARAMASI ([120, 150, 180, 220, 250] DPI, combo_hard profil, 12 sayfa)
------------------------------------------------------------------------------
  • 120 DPI: QR %91.7  | ort  209.7 ms | WebP  70.4 KB/s | 4.77 sayfa/sn
  • 150 DPI: QR %100.0 | ort  304.4 ms | WebP 117.3 KB/s | 3.28 sayfa/sn
  • 180 DPI: QR %100.0 | ort  437.1 ms | WebP 152.8 KB/s | 2.29 sayfa/sn
  • 220 DPI: QR %100.0 | ort  724.9 ms | WebP 248.2 KB/s | 1.38 sayfa/sn
  • 250 DPI: QR %100.0 | ort  876.9 ms | WebP 320.5 KB/s | 1.14 sayfa/sn
  => Önerilen DPI: 150 DPI (QR %100.0, 304.4 ms/s, 117.3 KB/s)

[SUITE 4/6] OMR OPTİK OKUMA STRES TESTİ (50 sınav × 20 soru = 1000 soru)
------------------------------------------------------------------------------
  • solid_dark     :  393/ 393  (%100.0)
  • faint_pencil   :  146/ 146  (%100.0)
  • partial_mark   :  110/ 110  (%100.0)
  • erased_smudge  :   83/  96  (%86.5)
  • double_mark    :  108/ 108  (%100.0)
  • blank_q        :  147/ 147  (%100.0)
  => Toplam Doğruluk: %98.7 | Çift İşaretleme Precision/Recall: %89.3 / %100.0 | Süre: ort 0.71 ms/kağıt

[SUITE 5/6] GÜVENLİK, SAHTECİLİK & AUDIT LOG ZİNCİRİ TESTİ
------------------------------------------------------------------------------
  [OK  ] valid_signed_accept           : 1000/1000
  [OK  ] sig_tamper_1char_reject       :  250/ 250
  [OK  ] payload_tamper_reject         :  250/ 250
  [OK  ] cross_exam_replay_reject      :  200/ 200
  [OK  ] malformed_reject              :  210/ 210
  [OK  ] duplicate_page_detect         :  100/ 100
  [OK  ] missing_page_detect           :  100/ 100
  [OK  ] double_bind_same_pkt_reject   :    1/   1
  [OK  ] double_bind_same_stu_reject   :    1/   1
  [OK  ] audit_chain_intact            :    1/   1
  [OK  ] audit_chain_tamper_detect     :    1/   1
  [OK  ] blind_read_no_pii_leak        :    1/   1
  => False Accept Rate: %0.0 | HMAC hız: 268,183 imza/sn | Audit hız: 256,753 kayıt/sn

[SUITE 6/6] CANLI HTTP/HTTPS YÜK TESTİ (http://127.0.0.1:8000, eşzamanlılık: [1, 5, 10, 20])
------------------------------------------------------------------------------
  [SAĞLIK] GET /              -> 0 (60.6 ms) | Remote end closed connection without response
  [SAĞLIK] GET /anon          -> 0 (6.5 ms) | Remote end closed connection without response
  [SAĞLIK] GET /openapi.json  -> 0 (16.2 ms) | Remote end closed connection without response
  [ATLANDI] Sunucuya ulaşılamadı. 

==============================================================================
 RAPORLAR HAZIR:
   • JSON : raporlar\run_20261222_225118.json
   • MD   : raporlar\report_20261222_225118.md
   • HTML : raporlar\report_20261222_225118.html
==============================================================================
