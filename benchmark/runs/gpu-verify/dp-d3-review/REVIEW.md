# D3 bağımsız inceleme (26 Aralık 2026)

Testler `test/`, profil `d0fast/`, mutasyonlar `mutants.txt` ve `mutrun/`. Yazarın dosyaları değiştirilmedi; upstream temiz (`3c048f2`).

## Sonuç
Hesap hatası bulunmadı. İki orta (yorum) ve birkaç düşük bulgu var.

## Bulgular
**Orta**
1. **GPU 0,40–0,48 ns/sütun ile CPU 16,5–18,5 ns/sütun yan yana okunmamalı** (biri bütün kart, öteki tek iş parçacığı). Programdaki hızlı kipte 20 iş parçacığının toplamı chr22 46,4/20 = 2,3, full 39,7/20 = 2,0, genome 41,6/20 = 2,1 ns/sütun. Ham üstünlük ~35–40 kat değil, ~5 kat.
2. **§11'deki okuma tavanları (4,4 / 3,8 / 3,6×) orijinal kipe göre.** D4'ün tabanı hızlı kip olacaksa düğüm hesabı sıfırlansa kalan tavan 3,2 / 2,9 / 2,8× (`d0fast/`).

**Düşük**
3. `GA_ALIGN_VERIFY=1`, `GA_ALIGN_MODE=fast` olmadan hiçbir şey yapmıyor ve uyarmıyor (`mutrun/upstream-v1-m2`: çıkış 0). errorCost > 400 iken (`--precise-clipping` > 0,75) X-skoru yolu ve denetimi sessizce kapanıyor. Karşılaştırma sayısı basılmıyor; `run_gpu.py` ve `run_dp_d3b.sh` "verify=1" aramıyor. Mevcut iki koşunun günlüğünde satır var, sonuç geçerli.
4. GAF eşitliği tek başına yetmiyor: maskeye konan bir hata (GA_MUT=1) chr22'de GAF'ı değiştirmedi, VERIFY yakaladı. int8 korumasını gevşeten hata (GA_MUT=4) gerçek chr22 verisinde hiç tetiklenmedi; onu yalnız birim testi yakalıyor.
5. Yazarın birim testi maliyeti en çok 400 aldığından yamadaki 400 sınırının büyütülmesini yakalamıyor.
6. "Tohum ~69, diğer ~13 ns" farklı sürümleri karıştırıyor görünüyor: 12,7 geniş + AVX2 sürümünün değeri. İki örnekten çözünce skaler sürümde ~71 ve ~18 çıkıyor. 69 ns ve "X-skoru tek başına ~%10" için ham kayıt yok.

## Doğrulananlar
- **Aralıklar.** Fark satırları [d−down, d+up] içinde; ara toplamlar mod 256 taşsa da son değer int8'e sığıyor. X-skoru cost ≤ 400 için −19.200 … 32.000, int16'ya sığıyor. `cells` < 64 maskesi kancadan önce uygulanıyor. Skor farkı upstream'de de int'e kesiliyor, kanca aynı int'i alıyor.
- **Kendi testim.** 746.674.605 tüketici durum (5 satırlık bütün örüntüler, 9 konum, 5 dolgu, fark −140…140; yedide biri hücre hücre de) ve 400 milyon rastgele durum (64 bit skor, 1–64 hücre, maliyet 0–100.000): fark 0.
- **Mutasyon.** 12/12 kendi testimde ve VERIFY'da yakalandı; yazarın test_align_fast'i 11/12. Gerçek ikilide VERIFY 3/4 (kalan: madde 4).
- **genome-4000 VERIFY** (yazar koşmamıştı): hatasız, GAF 47.469/47.469.
- **Kip kapalıyken / AVX2'siz:** önişlemden geçmiş WordSlice sınıfı upstream ile aynı; AVX2'siz derlemede `fast` açık hatayla çıkıyor. AVX2'li derlemede kapalı kip yalnız bir dal ekliyor.
- **GaDpNode.h portu.** Upstream'den kelimesi kelimesine çıkarılan `calculateNodeInner<true>` ile 100 milyon rastgele girdi: fark 0. Son daldaki erken dönüş ~3,0 milyon, extra + önceki 33,3 milyon, 64'ten kısa düğüm 86,3 milyon kez.
- **Yakalanan örneğin kapsamı** (138.922): son daldaki erken dönüş 0, tek komşulu erken dönüş 9, extra + önceki 1.268, kısa düğüm 1.956. Belirsiz düğümler ve geri izlemedeki `<false>` sürümü portta yok (belirsiz ziyaret: chr22 0, full 42, genome 1.052 / 798 milyon; CPU'ya bırakılabilir). Geri işler örnekte ayrıca işaretlenmemiş.
- **genome'un yakalanmaması** doğruluk için önemli değil; hız için önemli, çünkü ns/sütun tohum payına bağlı (sütunda chr22 %47, full %31).
- **D3a payları ve D3b tablosu** ham dosyalardan aynen çıktı. GAF 18/18, 2/2, 6/6. Kipler iç içe. Aynı ikilinin kapalı kipi D1 ndn'e göre +%3,1 / −%3,1 / −%1,2: adil taban.

## Program içi kazanç neden az?
Aynı ikili D0 profiliyle (genome n=1, diğerleri n=2), 5. küme, ns/sütun:

| | upstream | fast | oran | düğüm dışı, ns/ziyaret |
|---|---|---|---|---|
| chr22 | 68,1 | 46,4 | 1,47× | 630 → 674 |
| full-339 | 55,8 | 39,7 | 1,41× | 899 → 984 |
| genome | 56,1 | 41,6 | 1,35× | 940 → 1.042 |

Yakalanan girdilerde (`nodebench.txt`, `nodebench-smt.txt`; upstream → aynı kod + hızlı kanca, ns/sütun):

| | 1 iş parç. | 8 P, SMT'siz | tek çekirdekte 2 | 20 |
|---|---|---|---|---|
| chr22 | 45,4 → 20,7 | 48,1 → 22,0 | 66,6 → 35,0 | 72,9 → 42,6 |
| full-339 | 36,4 → 17,9 | 37,7 → 18,9 | 53,5 → 30,8 | 58,2 → 40,0 |

Ana neden yük altında çekirdek kazancının 2,0–2,2×'ten 1,5–1,7×'e inmesi. SMT'siz 8 çekirdekte kazanç korunuyor, bir çekirdeği iki iş parçacığı paylaşınca düşüyor; 20'de E çekirdekleri de var. full'da test değerleri programdakiyle neredeyse aynı. Kalanı Amdahl payı ve düğüm dışı işin ~%7–11 yavaşlaması. Hangi yürütme biriminin paylaşıldığı ölçülmedi (perf kapalı).
Hızlı çekirdeğin toplam hızı 12 ve 20 iş parçacığında yaklaşık aynı (full 0,54 / 0,50 sütun/ns).

## GPU rakamı
Tekrar ölçüm: 0,39–0,46 ns/sütun, fark 0. Ham çekirdek hızı olarak doğru. Dışında kalanlar: kuyruk ve sıralı yürütme, dalga başlatma, küçük dalgalar (burada tek seferde ~2 milyon bağımsız düğüm), fazladan ön hesap (%7–17), ıskalar, `NodeSlice` kurma, aktarım, genome dağılımı. Tohum ve diğer düğümler ayrı çalıştırılınca toplam süre 61,3 → 42,9 ms (chr22) ve 58,2 → 33,7 ms (full): türe göre ayırmak 1,4–1,7× kazandırabilir.

## Öneri
1. Önce sıralı yürütmenin maliyetini ölç (CPU'da ve GPU şeridinde); çekirdek artık darboğaz adayı değil.
2. GPU ölçümünü gerçek dalga boylarıyla, türe göre ayrılmış ve genome girdisiyle yinele; tabanı 20 iş parçacıklı hızlı kip olsun.
3. VERIFY'a karşılaştırma sayacı ve kip kapalıyken hata ekle.
4. Ucuz deneme: hızlı kipte `-t 12` ile `-t 20`.
