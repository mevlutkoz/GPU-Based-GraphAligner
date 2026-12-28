# D5 bağımsız incelemesi: GPU DP'nin programa bağlanması (27 Aralık 2026)

İkili `runs/gpu-build-g9-dpgpu2` (kaynakları `gpu/src` ile aynı). PCIe Gen1; bütün süreler n=1, kesin değil. Ham çıktılar `out/` ve `runs/`, kod `src/`.
Kullanılmayan koşu: `*-overlapped-unused` (kendi stres koşumla çakıştı; indeks CPU'ya düştü, rc=1).

## Doğruluk: doğrulandı
| koşu | tablo | düğüm | sonuç |
|---|---|---|---|
| full-339, en çok 400 dilim | 313 | 46.618.664 | 0 fark |
| genome-4000, en çok 400 dilim | 3.802 | 580.181.166 | 0 fark |
| chr22, varsayılan kural | 1.231 | 45.928.970 | 0 fark |
| chr22, `MIN_SEEDS=1`, yoğunluk 0 (küçük ve geriye doğru işler) | 23.269 | 48.461.690 | 0 fark |

- integ1/integ2'deki 10 GAF ve benim koşularım M1 ile tam eşit (`out/gaf.txt`, `out/mutations.txt`).
- `compare()` DPSlice'ın geri izlemede okunan bütün alanlarını ve dolaşım sırasını kapsıyor.
- Hata enjeksiyonu: 22 değişiklikten 19'u yakalandı. Kalan üçü (8, 13, 14: `seedstartNodes` kuralının üç özel durumu) koddan incelemeye göre eşdeğer: tohum skoru dilim başına en çok 64 artıyor, koşul bu durumlarda zaten sağlanıyor.
- Zorla başarısızlık (her 5. iş): 247 iş CPU'ya döndü, GAF eşit.

## Eşzamanlılık: hata bulunmadı
Stres (`src/stress.cu`), her dilim upstream tablosuyla karşılaştırıldı, yanlış 0:
- normal boyut, 560 iş parçacığı: chr22 648.051 dilim, full-339 193.196 dilim;
- 16 iş / 2.048 dilimlik halka (479 iş, halka birçok kez döndü); 17.000 kayıtlık çıktı tamponu;
- 1.024 düğüm ve 1.500 kenar kapasitesi: 8.330 ve 2.003 başarısız iş; aynı iş her seferinde aynı sonucu verdi.
- Tampon tek dilimden küçükse sunucu sonsuza dek döner (denendi, takıldı). Üründe olanaksız: 16.384 düğüm < 3.145.728 kayıt. Bir `static_assert` yeter.
- 4096'lık iş numarası dönüşü normal boyutta (6.515 iş), genome'da değil, stres testinde sınandı.

Durum devri: okuyarak kayıp uyandırma ya da kilitlenme bulmadım. `-t 1`, `-t 2` (doğrulamalı), 16 şeritle başarısız başlangıç ve değişken kapalıyken: hepsi bitti, GAF eşit. Kapalıyken 15,60 sn, önceki ikili 15,62 sn. Hesap yapan iş parçacığı sayısı durum sayısıyla (`-t`) sınırlı; sunucu iş parçacığı buna ek. Upstream istisna yolu yalnız okundu, sınanmadı.

## Bulgular
**Yüksek:** yok.

**Orta**
1. `gpu/run_dp_check.sh:12-14`, `gpu/run_gpu.py`: GPU DP hiç başlamasa, işler geri dönse ya da `NOTHING COMPARED` yazsa bile rc=0. GPUDP satırları okunmuyor. Zamanlama serisinde CPU koşusu GPU diye etiketlenebilir.
2. `gpu/src/GaDpHost.h:17`: varsayılan 400 dilim genome'da 200'den yavaş (hizalama 123,87 / 99,03 sn).
3. `gpu/src/GpuDp.cu:16` (`CK`): çalışırken gelen CUDA hatası programı durduruyor; CPU'ya dönüş yok.

**Düşük**
4. `GpuDp.cu:18,32`: tampon ≥ en büyük dilim koşulu denetlenmiyor.
5. `GpuDp.cu:164` `fail()`: ayrılmış pinned bellek geri verilmiyor.
6. `kernel_ms` duvar süresi; "60 ms bütçe" yalnız yeni dilime başlamayı sınırlıyor.

32 bit sınırları, bekçi değer dönüşümü ve uygunluk koşulları doğru (`forbiddenNodes`, bant, `maxCellsPerSlice`, hata bedeli, uzunluk).

## Süre dağılımı (genome-4000, en çok 200 dilim, kendi ölçüm derlemem)
Hizalama 99,03 sn; aynı ikili yalnız CPU 151,13 sn.

- **Yazarın tahmini (tek sunucu iş parçacığı) yanlış.** `receive()` 37,0 sn (PCIe 20,4, ayırma + kopya 16,3) çekirdekle örtüşüyor; bittikten sonra sunucu çekirdeği 56,7 sn daha bekliyor. GPU'nun çalışmadığı süre 1,4 sn.
- **Şeritler boş:** 448 şeride karşılık ortalama 105,7 iş var; şerit süresinin %12,9'u dolu.
- **CPU dolu:** 20 durumdan ortalama ~1'i boş. 1.767 CPU sn'nin 1.346,7'si CPU'da kalan 644 uzun iş (>200 dilim).
- **Tur 119 ms:** bütçe dolunca bütün kart en yavaş dilimi bekliyor. İşi olan şerit zamanın yaklaşık %55'inde çalışıyor (58 / 106).
- Tabloyu kurma 40,7, hazırlama 8,2 iş parçacığı sn (20 çekirdekte ~2,5 sn).

| koşu | hizalama sn | CPU sn | ort. iş | meşgul diye CPU'ya |
|---|---|---|---|---|
| CPU | 151,13 | 2.953 | – | – |
| 200 dilim, 60 ms | 99,03 | 1.767 | 105,7 | 0 |
| 400, 60 ms | 123,87 | 1.688 | 85,2 | 1.050 |
| 400, 150 ms | 113,06 | 1.641 | 83,3 | 922 |
| 1000, 60 ms | 158,52 | 1.965 | 48,0 | 2.191 |
| 1000, 150 ms | 145,05 | 1.828 | 48,5 | 2.040 |
| full-339 CPU / 200 / 1000 | 14,40 / 16,07 / 33,98 | 266 / 188 / 59 | – / 55,1 / 49,4 | 0 |

Sınırı yükseltmek tek başına çözüm değil: uzun iş tek şeritte yavaş, sonda birkaç iş kalıyor ve CPU'lar boş bekliyor.

Başlangıç: çizge yükleme 2,6 sn (4,0 GB, Gen1'de aktarım sınırı), iş parçacıkları başlamadan, seri. full-339'daki kaybın (1,7 sn) hepsinden büyük. Tepe RSS değişmiyor: 28,55 GB, CPU 28,67 GB (KiB/10^6; tepe indekste); hizalama sırasında 24,9'a karşı 18,6.

## Öneriler, ölçülen potansiyele göre
1. Uzun işleri kuyruk sonu oluşturmadan GPU'ya vermek: uzunları önce başlatmak, okumalar biterken CPU'da tutmak. Hedef 1.347 CPU sn (20 çekirdekte 67 sn); üst sınır, GPU'nun bu işi alabilmesine bağlı.
2. Çekirdek sonundaki beklemeyi kısaltmak (dilim içinde ara verme). İş başına hız en çok ~1,8 kat. Yalnız bütçeyi 150 ms yapmak 400 dilimde 10,8 sn kazandırdı; en uzun çekirdek 382 ms.
3. Çizgeyi hizalama başladıktan sonra arka planda yüklemek: Gen1'de en çok 2,6 sn; full-339 için önemli.
4. `receive()` kopyasını dağıtmak: bugün ~0 sn. Saniyede ~10 milyon kayıttan sonra sınır olur (şimdi ~4,1).

## Karar
Doğruluk açısından hazır. Zamanlama serisi için **koşullu**: önce bulgu 1 ve 2 düzeltilmeli, PCIe sağlıklı olmalı, CPU karşılaştırması aynı seride koşulmalı. full-339'da bu sürüm yavaşlatıyor.
