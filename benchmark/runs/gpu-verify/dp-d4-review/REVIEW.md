# D4 ön ölçümünün bağımsız incelemesi (27 Aralık 2026)

Ölçümler VRAM içinde, RTX 3060, her satır 5 tekrar (ilk koşu atıldı); PCIe'ye bağlı sayı yok. Model sonuçları **ölçüm değildir**.
`real-disturbed-own-process.txt`: kendi takılı kalan sürecimle aynı anda koştu (ilk sürümde, sıfırlanmış tablo damgası yüzünden sonsuz döngü vardı, düzeltildi). Kullanılmadı. Geçerli olanlar: `real1.txt` (tek koşu), `warp1.txt`, `warp2.txt` (iki koşu en çok ~%3 farklı), `warp-chr22nodes.txt`.

## 1. Yığın
- `fuzz.cpp`, `std::priority_queue`'ya karşı: 50.000 tur, 141 milyon işlem, 39 milyon eşit öncelikli çıkış, Stride 1 ve 32: fark 0. Tek/çift son çocuk durumu doğru. ASan/UBSan temiz (daha kısa koşu, son skor aralığı değişikliğinden önce).
- 8/8 mutasyon yakalandı (`fuzz.txt`). İşaret biti mutasyonunu ilk testim kaçırdı; sıfırı geçen skorlar ekleyince yakalandı.
- Düşük: `GaDpQueue.h`/`GaDpNode.h` `<cstddef>` içermiyor; tek başına derlenmiyor.

## 2. İz ve kıyaslama
- İz tamam görünüyor: 3.993 dilim (beklenen 48.036/12 = 4.003), 6.082.413 çıkış ×12 = 73,0 M (D0 profili 72,6 M), ekleme/çıkış 1,1222 (profil 1,1219). Dilim başına ortalama ziyaret 1.523 (profil 1.512). Bütün çıkışlar yeniden üretiliyor, sonda yığın boş. Zaten bekleyen düğüme yapılan eksik bir ekleme bu denetimden kaçar; oranlar eşit olduğundan olası değil.
- Yalnız full-339 izi var; genome (en büyük dilim 14.015 düğüm) ve chr22 izi yok.
- Yazarın hızları tekrarlandı: 1.024 şerit 28,6 M çıkış/sn.
- Yük eklenince (şerit başına bir iş parçacığı, 1.024 şerit, M çıkış/sn): kuyruk 28,0 → +kenar 22,3 → +grafik 20,7 → +önceki dilim ve kayıt 16,8 → +sonuç arama/karşılaştırma 14,4.
- Hâlâ eksik: önceki dilimin phmap gezinme sırasıyla taranması ve komşu bakışı, dalga sınırının (frontier) gerçek kurulması, tohumlar, X-drop, tablo aktarımı.

## 3. Asıl sorunlar
- **Yüksek: 38,6 M düğüm/sn binlerce iş parçacığı ister.** Yalnız düğüm hesabı: 1.024 iş parçacığı 6,3 · 2.048 12,6 · 4.096 23,7 · 8.192 34,4 · 14.336 41,6 M/sn. Şerit başına bir iş parçacığı düğümü kendisi hesaplarsa 1.024 şeritte toplam yalnız **2,06 M ziyaret/sn** (CPU hızlı sürüm ~5,4 M/sn).
- **Orta: aynı warp'taki 32 şerit birbirini yavaşlatıyor.** Warp başına bir şerit, yalnız kuyruk: 448 şeritte 133 M/sn (aynı iş parçacığı düzeninde 512 şerit 15,6).
- **Orta: model payı ile süre farklı sürümlerden.** Tablo payı upstream kipinden (genome %92,3), süre hızlı kipten. Düzeltilmiş: genome %90,7, full-339 %90,8, chr22 %83,0.
- **Orta: model az şeritte bütün kartın düğüm hızını veriyor**, CPU'nun en uzun tek işini, tablo aktarımını ve `NodeSlice` kurmayı saymıyor.
- Eşit paylaşım, ayrı evrelerin süreleri toplandığı için ilke olarak kullanılabilir; ama yalnız düğümler ayrı ve dolu bir çekirdekte hesaplanırsa.

## 4. Warp başına şerit (32 iş parçacığı dalgaları önceden hesaplar, 0 numaralı iş parçacığı sırayı yürütür)
Yük + düğüm hesabı birlikte ölçüldü: 4 şerit 0,34 · 112 7,0 · 224 11,6 · 448 **15,2 M ziyaret/sn** (chr22 düğümleriyle 13,2). Kesilen son dilimler yüzünden düşük yanlı; düğüm sayısından düzeltilmiş üst değer ~18 M.
Çekirdek 128 yazmaç kullanıyor; bu yüzden aynı anda yalnız ~448 warp kartta (896 şerit iki parti hâlinde koştu). 1.024 warp-şerit bir şey kazandırmaz.

## 5. Kendi modelim (`sim.py`, `sim.txt`; hizalama sn, parantezde hızlı CPU sürümüne göre)
| | genome-4000 | full-339 | chr22-1536 |
|---|---|---|---|
| Hızlı CPU | 159,8 | 14,8 | 13,1 |
| Yazarın modeli, 1.024 | 46,8 (3,41×) | 10,0 (1,49×) | 6,3 (2,10×) |
| 1.024 iş parçacığı-şerit, evreli: iyimser | 63,5 (2,5×) | 11,5 (1,3×) | 7,7 (1,7×) |
| aynı: kötümser | 86,2 (1,9×) | 12,4 (1,2×) | 8,9 (1,5×) |
| 448 warp-şerit: iyimser | 41,0 (3,9×) | 7,0 (2,1×) | 4,6 (2,9×) |
| aynı: kötümser | 61,5 (2,6×) | 9,0 (1,7×) | 6,8 (1,9×) |

Varsayımlar (ölçülmedi, `sim.py`'de işaretli): kötümserde dalgalar %30 kötü, kuyruk işi 2 kat; tablo kurma düğüm başına 150/330 ns; PCIe 24 GB/s. CPU'nun GPU'yu sürme maliyeti yok.
Genome tabloları 69 GB (88 B/düğüm): 24 GB/s'de ~3 sn, Gen1'de (1,5 GB/s) ~46 sn. PCIe düşmesi kazancın çoğunu siler.

## 6. VRAM (hesap, 14.336 düğüm sınırı)
İki dilim kaydı 2,4 MiB + iki arama tablosu 0,5 + kuyruk 0,33 + kenarlar 0,25 ≈ 3,5 MiB; ön hesap sonuçları ve girdileriyle ≈ 7,4 MiB/şerit. 448 şerit ≈ 3,2 GiB, 1.024 ≈ 7,4 GiB; ayrıca grafik 1,94 GB ve geri izleme için çıktı tamponu (tek iş en çok ~266 MB, akıtılmalı).

## 7. Öneri
**Koşullu devam**: warp başına bir şerit, ~448 şerit, kısa işler GPU'da, uzunlar CPU'da. Şerit başına bir iş parçacığı: hayır.
Tam sürümden önce küçük bir kapı: gerçek dalga kurulumuyla genome işlerinden bir örneklem, çıktı alan alan eşit ve ≥ 10 M ziyaret/sn. Altında kalırsa dur.
full-339'da toplam duvar kazancı küçük (1,2–1,3×); gerekçe genome yükü (duvar 2,2–3,0×).
