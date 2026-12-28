# D3 sonrası bağımsız inceleme: kuyruk, süre dökümü, `GA_ALIGN_NODE=fast` (27 Aralık 2026)

Yazarın dosyaları değiştirilmedi. Kendi ikilim `build/` (`mutate_hook.py`: mutasyonlar, geri dönüş sayaçları ve AVX2 yardımcıları kapalı doğrulama referansı).

## Sonuç
Ölçülen verilerde hesap hatası yok, tablolardaki sayılar doğru. Yüksek bulgu yok; 2 orta (yorum), 5 düşük.

## Orta
1. **Süre dökümü kuyruk değişikliğinin neden kazandırmadığını göstermiyor, yalnız tavanını sınırlıyor.** Kuyrukla ilgili bölümler (yığın + çıkarma/kayıt + komşu ekleme + `clear()`'ı da içeren dilim dışı pay, 77 / 86 ns) ziyaretin en çok %9,9'u (chr22) ve %13,3'ü (full). Tamamı sıfırlansa kazanç 1,11× / 1,15× olurdu. Yeni depolamayla döküm alınmadı; bu maliyetin neden inmediği ölçülmedi. `clear()` ayrı bölüm değil, "döngü dışı" içinde. n=1.
2. **M7'den bu yana toplam kazanç tek seride ölçülmedi.** 227,21 → 152,64 sn (1,49×) iki seriyi karıştırıyor: D1'de genome istemsiz bağlam değişimi 127–293 bin, yeni seride 74–81 bin.

| hizalama | M7/ndn (D1) | upstream/fast (d3b) | önce/sonra (d3d) | zincir | doğrudan (karışık) |
|---|---|---|---|---|---|
| chr22-1536 | 1,168 | 1,359 | 1,119 | 1,78 | 1,77 |
| full-339 | 1,144 | 1,233 | 1,036 | 1,46 | 1,56 |
| genome-4000 | 1,163 | 1,179 | 1,046 | 1,43 | 1,49 |

   Aynı seriden desteklenen yalnız üç ayrı oran. Zincir bir tahmindir. Tek sayı için M7 / ndn / fast / fast+node aynı seride, iç içe koşulmalı. Duvar süreleri (244,81 → 198,66 sn) hiç karşılaştırılamaz: yeni seri PCIe Gen1'de.

## Düşük
3. **32 bit koruması sonuçları kapsamıyor.** Skor < 2^30 kabul ediliyor, ama `before × maliyet` int32'de. `guard_test.txt`: skor 7,4 milyonda maliyet 294 ve 400 ile maxX taşıyor, `node` yine de `true` dönüyor. Pratikte erişilmiyor: skor en çok yaklaşık dizi konumu kadar, `seqOffset` < 2,68 milyon; ölçülen en büyük skor 38.729. Skor sınırı da `Big / 400` olmalı. `prev.start.end + 64` taşmıyor.
4. INT64_MAX önceki dilim için ve own/gelen kenar için de "yok" sayılıp kabul ediliyor; gelen kenarda sonuca 2147483647 yazılıyor. 936 milyon hesapta hiç görülmedi; yalnız `extra` için kabul edilmeli.
5. **Geri dönüş sayılmıyor.** Bütün düğümler orijinal koda gitse de günlükte "ALIGN node=fast" yazar. Bu verilerde geri dönüş 0 (aşağıda).
6. Sürüm sorgusu da "ALIGNVERIFY OK masks=0 xscores=0 nodes=0" basıyor; sıfır karşılaştırmada "OK" yazmamalı.
7. İş parçacığı serisi `alignfast` ikilisiyle, node kipi olmadan, her tekrarda aynı sırayla (t16, t20, t12), n=2. "t20 kalıyor" o kip için geçerli; genome'da t16 ile t20 farkı tekrar farkından küçük.

## Doğrulananlar
- **GaDpNode.h** önceki incelemedekiyle aynı (SHA-256 19e9ddef…).
- **Entegrasyon.** `minScore`'a dokunulmuyor, own yoksa erken dönüş yok, tohum düğümünde own upstream'deki gibi, thread_local kenar dizisi yalnız okunuyor ve yeniden girilmiyor. Kip kapalıyken düğüm başına yalnız bir dal ekleniyor.
- **VERIFY gerçek upstream mantığına karşı.** Referans AVX2 yardımcılarını kullanıyor ama her çağrıları upstream döngüsüyle ayrıca karşılaştırılıyor. Yardımcıları kapatıp yeniden baktım: fark 0.

| | düğüm hesabı | geri dönüş | GAF |
|---|---|---|---|
| chr22-1536 | 65.476.011 | 0 | 13.099/13.099 |
| full-339 | 73.045.993 (+42 belirsiz) | 0 | 2.647/2.647 |
| genome-4000 | 797.756.699 | 0 | 47.469/47.469 |

- **genome-4000 yazarın ikilisiyle** VERIFY=1: 797.756.699 düğüm, fark 0, GAF eşit.
- **Mutasyon.** 13/13 VERIFY'da yakalandı (`mutants.txt`). VERIFY'sız singleInBand=false GAF'ı hiç değiştirmedi; GAF tek başına yetmez.
- **Sayılar.** 11. bölümün bu kısmındaki bütün süreler, oranlar ve döküm satırları ham dosyalardan aynen çıktı. GAF: iş parçacığı 12/12, kuyruk 18/18 + 2/2, node 18/18 + 8/8 + 2/2, döküm 4/4.
- **node kazancı.** Kipler iç içe, sıra tekrarlar arasında değişiyor. Üç iş yükünde de aralıklar örtüşmüyor. chr22'nin 1,119'u r2'deki 15,67 sn'lik aykırı değerden etkileniyor; eşli 1,06–1,23. Ön denemede yük yaklaşık iki kat (16–26 bin, kesin seride 7–12 bin).
- **Döküm.** Bölüm sınırları doğru. 7 `rdtsc` ziyaret başına ~38 ns, D0 sayaçlarıyla birlikte toplamın ~%1–2'si; "yığın" ve "diğer" sütunlarının yaklaşık üçte biri ile yarısı ölçüm maliyeti.
- **Kuyruk testi** yeniden: 15.097.635 ekleme, 9.206.758 çıkarma, fark 0, ASan/UBSan temiz. Kod derlemeden çıkarılmış.
