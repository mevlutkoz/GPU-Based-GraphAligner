# D4 dilim hesabının bağımsız incelemesi (27 Aralık 2026)

Ham çıktılar `out/`, kod `src/`. `out/first-try/` kullanılmadı: ilk fuzz sürümünde `minScoreOf` beklentim yanlıştı (upstream sözcükten önceki satırı saymıyor), ilk tam yük koşusunu da benim 200 çekirdek sınırım kesti. PCIe şu an Gen1; aktarım hızı ölçülmedi. Süreler tek makinede 3 tekrar (`timing2` 1–2).

## İddialar
1. **CPU kodu: doğru.** chr22 64 iş / 7.988 dilim / 2.796.508 düğüm: 0 fark. Genome 49/50 iş, 5.010 dilim: 0 fark. job3360 **belirsiz düğümde** duruyor (düğüm 121.268.202 ≥ 121.229.790; o anda 14 düğüm, kapasite dolmamış), dilim 57.
2. **GPU kodu: doğru, daha geniş sınandı.** Yazarın denetim geçişinde iş sayısı şeritten az, yani tam yükte denetim yoktu. Bütün şeritler dolu ve her isabet gerçek kenarlarla yeniden hesaplanarak: chr22 64×14 iş (896 şerit) 111.832 dilim; genome 49×9 iş (en büyük ikisi dahil, 448 şerit) 44.577 dilim: 0 yanlış dilim, 0 yanlış isabet.
3. **Hız: tekrarlandı**, yazarınkinden %3–5 yüksek (M ziyaret/sn, dolu / boş kuyruk dahil): chr22 448 şerit 11,0 / 8,9; 896 şerit 14,6 / 10,3. Genome 448 şerit 12,3 / 10,1; 768 şerit 15,1 / 12,1.

## a. Karşılaştırma
- Döküm upstream'in kendi `result.slices` tablosundan; `GaDpSlice.h` yalnız tür tanımı için kullanılıyor. Döküm koşularının GAF özeti M1 ile aynı (13.099 ve 47.469 kayıt).
- Dolaşım sırası, kayıtların bütün alanları ve dilim değerleri karşılaştırılıyor. `seedstartNodes` karşılaştırılmıyor ama geri izleme kullanıyor (`GraphAlignerBitvectorCommon.h:499, 735`). Girdiden türettim: bütün dilimlerde sayı tutuyor (küme içeriği değil, sayı).
- Zamanlama geçişi aynı şablon; yalnız karşılaştırma yok. Ziyaret, isabet ve sütun sayıları denetim geçişinin tam katı.
- Yalnız ileri yönlü 5. küme işleri dökülmüş.

## b. Çekirdek
- İsabet koşulu doğru: bir kaynak hedefe kenar başına bir kez bağlanıyor; sayı eşitliği + her kaynağın bulunması + sürüm eşitliği girdilerin aynı olmasını gerektiriyor. Kenar sırası sonucu değiştirmiyor (bkz. c). Döngülü, kendine kenarlı, çift kenarlı sentetik grafiklerde (119.860 dilim, isabet yalnız ~%30) yanlış isabet 0. Sentetik beklenen değerler CPU sürümünden.
- **Orta, `bench_dp_slice.cu:121`:** `++st.stamp` paylaşımlı bellekte 32 iş parçacığınca atomiksiz yapılıyor (SASS: hepsi LDS, +1, STS). Bugün yalnız warp birlikte ilerlediği için doğru. Artırmayı 0 numara yapmalı, sonra bariyer.
- Zararsız yarış: `sh.width` okunurken 0 numara yazabiliyor; değer yalnız X-drop'ta değişiyor ve o zaman kullanılmıyor.
- Başarısız işten sonra durum temiz: belirsiz düğümlü işlerle 5 ve 448 şerit, 1.024 düğüm kapasiteyle 3 ve 448 şerit, sonraki işlerde 0 yanlış. job3360 öteki işlerle birlikte: 6/6 başarısız, ötekiler doğru.
- Düşük: phmap adımı başarısız olursa yeni dilimin tablosu silinmez (`:375`, `sh.width = 0`). T = 2N iken olanaksız; T ayrı seçilirse sorun olur.
- Damga taşması 2^32 dilimde; pratikte yok. Çekirdek yeniden başlatmaları doğru (genome'da 737 çekirdek).

## c. Hata enjeksiyonu
- **Kenar sırasını ters çevirme: eşdeğer.** `merge` satır satır minimum, gösterim tek (VP ve VN ayrık); 30 milyon üçlüde sıra farkı 0, upstream ile fark 0.
- **`| 1`: eşdeğer.** VP'nin 0. biti 1 ise satır 0'ın yeni küçük olması başlangıcın da küçük olmasını gerektirir ve başlangıç zaten sayılıyor. Değilse satır 0'ın değeri ya ilk yükselişten önceki satırda ya küçük bloğun son satırında ya da en üst bitte zaten aday. 60 milyon rastgele + 1.240.029 düşük satır taraması: 0 fark.
- CPU: 8 değişiklikten 4'ü yakalandı; kalanlar yukarıdaki ikisi, `Top`'suz sürüm ve reserve 0 yerine 1.
- GPU: 15 değişiklikten 9'u yakalandı: bağlantı sayısı, sürüm denetimi, sürüm artışı, kaynağın bulunması, ıska kaynağı, bağlandı işareti, xBest, reserve, bütün koşullar. **Kaynağın bulunması ve bağlandı işareti yalnız benim sentetik grafiklerimde yakalandı; chr22 yakalamıyor.** Yakalanmayan 6'sı ya yalnız hızı etkiliyor ya da gereksiz denetim.
- Sonsuz döngüye girebilecek değişiklikler (tablo silinmemesi, damga artmaması) ekran kartında koşulmadı.

## d. PhmapOrder
Gerçek `phmap::flat_hash_map` ile 15.000 harita (yarıya yakını reserve sonrası büyüdü, NDEBUG açık/kapalı): 0 fark. Reserve kaynağı doğru: önceki dilimin düğüm sayısı, X-drop sonrası 0; dökümdeki 196 sıfırlamadan sonra da sıra tutuyor.

## e. Hız ve tahmin
- Çoğaltma sonucu şişirmiyor: 16 ayrı grafik/girdi kopyasıyla 11,2, tek kopyayla 11,0 M/sn.
- Daha uzun genome işleri de aynı hızda: 448 şerit 12,7 M/sn. Ama 224 şerit 12,0: bu işlerde 448'in getirisi küçük. Tek şerit 0,12 M/sn.
- **full-339'da 35 iş belirsiz düğüme uğruyor ve ziyaretlerin %23,9'unu taşıyor** (toplam yalnız 42 belirsiz ziyaret). Genome: 43 iş, %2,7. chr22: 0. Kapasite: en büyük dilim 14.015 düğüm, sınır 16.384.
- CPU'da tabloları yeniden kurma (ölçüldü, silme dahil): 20 iş parçacığında 69 M düğüm/sn; genome'un tamamı için ~11 sn × 20 iş parçacığı.
- VRAM: genome'da 448 şerit ~3,9 GiB + grafik 4,0 GB. Uçuştaki tablolar iş başına ortalama ~16 MB, 448 işte ~7,4 GB: sığmaz, dilim dilim akıtılmalı. Bu yol yazılmadı.

Tahmin (**ölçüm değil**, `src/estimate.py`), hizalama sn:
| | hızlı CPU | iyimser | gerçekçi | kötümser | gerçekçi, PCIe Gen1 |
|---|---|---|---|---|---|
| genome-4000 | 159,75 | 45 (3,5×) | 62 (2,6×) | 69 (2,3×) | 81 (2,0×) |
| full-339 | 14,83 | 7,6 (2,0×) | 8,9 (1,7×) | 9,9 (1,5×) | 9,5 (1,6×) |
| chr22-1536 | 13,14 | 5,3 (2,5×) | 6,2 (2,1×) | 7,1 (1,9×) | 7,3 (1,8×) |

Ölçülen: şerit hızları, CPU süreleri, iş dağılımı, yeniden kurma. Varsayım: PCIe 24/12/1,5 GB/s, GPU'da tablo yazma kaybı %0/10/20, zamanlama kaybı %0/5/15, belirsiz işin yarısı boşa. İyimserde yeniden kurma yok ve 768 şerit var; genome'da bu VRAM'e zor sığar.

## Karar: koşullu devam
Önce:
1. Damga artışını tek iş parçacığına al.
2. İş başına durum/hata nedeni döndür (şimdi yalnız sayaç var); başarısız iş CPU'ya gitsin.
3. Belirsiz düğümleri GPU'da destekle ya da full-339 kazancının sınırlı kalacağını kabul et.
4. Tablo akıtma yolunu yaz ve sağlıklı PCIe'de ölç; `seedstartNodes`'u üret ve karşılaştır.
5. Şu durumlarda CPU'da kal: `forbiddenNodes` dolu, `bandwidth` ≠ 10, `maxCellsPerSlice` sınırlı (`--tangle-effort`; upstream döngüyü erken kesiyor, `GraphAlignerBitvectorBanded.h:578`, yeni kodda karşılığı yok).
6. Sentetik döngülü grafik testini ve tam yükte denetimi kalıcı teste ekle.
