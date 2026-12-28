# Hizalamanın (DP) GPU'ya taşınması: plan (G9)

Tarih: 26 Aralık 2026. Durum: plan bağımsız agent tarafından koda ve ham veriye karşı incelendi, 12 bulgu işlendi; kullanıcı D0 ve D1'i başlattı. Her aşama bir kapıyla biter: sonuç raporlanır, kullanıcı onaylamadan sonraki aşamaya geçilmez.
Upstream `3c048f2` değişmez. Ölçülen ikili `gpu-build-g8n` ve eski ölçüm dizinleri değişmez.

Etiketler: **[ölçüldü]** arşivdeki ham dosyadan, **[kod]** kaynaktan okundu, **[hipotez]** henüz ölçülmedi.

## 1. Hedef ve tavan

| | full-339 (M7, t20) | genome-4000 (M7, t20, n=2) |
|---|---|---|
| Duvar [ölçüldü] | 38,67 sn | 243,17 sn |
| Hizalama aşaması [ölçüldü] | 21,29 sn | 225,39 sn |

genome-4000 için aritmetik senaryolar (tahmin değil, "hizalama aşaması şu kadar hızlanırsa" hesabı):

| Hizalama aşaması | Duvar | M7'ye göre | M1'e göre (548,12 sn) |
|---|---|---|---|
| 2 kat hızlanırsa | 130,48 sn | 1,86× | 4,20× |
| 4 kat hızlanırsa | 74,13 sn | 3,28× | 7,39× |
| sıfıra inerse (tavan) | 17,79 sn | 13,67× | 30,82× |

- Hedef iş yükü **genome-4000**. full-339 GPU'ya uygun değil: az sayıda ve çok çarpık iş (§2).
- Aşamanın tamamı DP tablosu değil. A0 profilinde tablo, okuma başına toplam sürenin %91,4'ü (full-339) ve %91,3'ü (chr22-1536). Tohum, kümeleme ve geri izleme CPU'da kalır. genome-4000'in payı ölçülmedi (D0'da ölçülecek).

## 2. Eldeki veriler [ölçüldü, `runs/cpu-profile-a0/*/reads.csv`]

| | full-339 | chr22-1536 |
|---|---|---|
| Sütun adımı (`dp_cells`, 64 bitlik kelime) | 4,644·10⁹ | 4,155·10⁹ |
| Düğüm ziyareti | 73,05 M | 65,48 M |
| Ziyaret / dilim | 44,0 | 10,5 |
| Sütun / ziyaret | 63,6 | 63,5 |
| Süre / sütun (20 iş parçacığı yüklüyken) | 76,3 ns | 86,7 ns |
| Süre / ziyaret | 4,85 µs | 5,50 µs |
| En ağır %1 / %5 / %10 okumanın sütun payı | %6,5 / 23,9 / 38,9 | %10,2 / 31,3 / 47,1 |
| En uzun okumanın DP süresi | 9,36 sn | 5,59 sn |
| Toplam DP / 20 iş parçacığı | 17,72 sn | 18,00 sn |

Sonuçlar:
1. İş çok çarpık. Tek bir ağır okuma tek GPU şeridinde kalırsa bütün partiyi bekletir. Bu yüzden CPU ile GPU birlikte çalışmalı (§4.5).
2. Sütun başına 76–87 ns, bir Myers adımı (15 kadar 64 bit işlem) için yüksek. Sebebi ayrıştırılmadı.

## 3. Koddan çıkan ve tasarımı belirleyen olgular [kod]

1. **Assert'ler açık.** Upstream makefile `NDEBUG` tanımlamıyor. Gerçek denetimler düğüm ve birleştirme başına (sütun başına yalnız `extraSlice` etkinken) çalışıyor; bazı fonksiyonlardaki `always_inline` da yalnız `NDEBUG` ile etkin. Ölçülen `GraphAligner.cpu` ve `GraphAligner.gpu` ikililerinde assert metinleri mevcut (`strings`). Maliyeti ölçülmedi. Başarısız assert okumayı atlatıyor (`alignment failed (assertion!)`), yani davranışın parçası.
2. **Kümeler arası bağımsızlık.** Bir okumanın en çok 5 kümesinin **ileri DP tabloları** birbirinden bağımsız: `sliceMaxScores` `getMultiseedSlices`'a geçiyor ama kullanılmıyor (kullanan satır yorumda). Bağımlılık yalnız geri izlemede. 5. küme, kalan bütün kümelerin tohumlarını da alıyor (`Aligner.cpp:533-542`). Her ileri izin **geri DP'si** de bağımsız. İki fazlı parti düzeni mümkün:
   `ileri DP (GPU) → ileri iz (CPU, küme sırasıyla) → geri DP (GPU) → geri iz (CPU)`.
3. **Kuyruk sırası sonucu etkileyebilir.** Öncelik (bileşen, skor); eşitlikte sıra `std::priority_queue` yığınının ekleme geçmişine, o da `phmap` gezinme sırasına bağlı. Bant kesmesi (`newEndMinScore <= currentMinScoreAtEndRow + bandwidth`) o ana kadarki minimuma baktığından sıra, hangi düğümlerin işlendiğini değiştirebilir. `nodeMaxExactEndposScore` da bütün ziyaretlerin (erken dönenler dahil) en büyüğü olduğundan ara ziyaretlere bağlı. phmap deterministik derleniyor (`PHMAP_NON_DETERMINISTIC` tanımlı değil), dolayısıyla sıra aynen yeniden üretilebilir.
4. **Dilim içi paralellik güvenli değil** (3. madde). Paralellik işler arasında kurulur: bir iş = bir DP tablosu.
5. **Bu yol tamsayı.** `-x vg` çok tohumlu yolunda kayan noktalı öncelik cezası kullanılmıyor (yalnız `ArrayPriorityQueue` dalında). Kayan nokta farkı riski yok. `clipAmbiguousEnds=-1`, diploid sezgiseli kapalı, yani yasak düğüm listesi boş.
6. **Grafik VRAM'e sığar.** 121.229.790 normal düğüm × 16 B = 1,94 GB; 87.366 belirsiz düğüm × 32 B = 2,8 MB; 2,70 M ara düğüm ve ~4 M kenar bunun yanında küçük.
7. **Şerit başına grafik boyunda bit dizisi olmaz.** CPU'da iş parçacığı başına düğüm sayısı kadar bit tutan dört dizi var (`currentBand`, `previousBand`, `hasSeedStart`, `componentQueue.active`) (her biri ~15 MB). GPU'da yerine iş başına küçük hash tablosu gerekir.
8. **Çıktı büyük.** Düğüm kaydı 80 B (8 B anahtar ve `nodeMaxExactEndposScore` hariç); full-339'da tekil düğüm 72,59 M × 80 B = 5,81 GB (üst sınır: X-drop'ta atılan dilimler dahil), en büyük okuma ~147 MB. Tablolar parça parça aktarılmalı.
9. **Kernel süre sınırı.** GPU ekranı da sürüyor (`kernelExecTimeoutEnabled=1`). Çekirdek kısa dilimlerle çalışıp durumunu cihazda saklamalı ve kaldığı yerden devam etmeli.

## 4. Tasarım

### 4.1 Doğruluk ilkesi
Yaklaşıklık yok. GPU her işte upstream'in **aynı düğüm sırasını** işler: aynı yığın (libstdc++ `push_heap`/`pop_heap` adımları), aynı hash yerleşimi (kapasite, büyüme, yoklama, gezinme sırası). Çıktı düğümleri ilk hesaplanma sırasıyla döner; CPU `NodeSlice`'ı aynı ekleme sırası ve kapasiteyle (önceki dilimin boyu kadar `reserve`) yeniden kurar, geri izleme kodu değişmez.
Geri izlemenin ihtiyacı olan ve GPU'dan dönmesi gereken tam liste:
- düğüm başına: `startSlice`, `endSlice`, `HP`, `HN`, `minScore`, `exists`, `nodeMaxExactEndposScore`;
- dilim başına: `minScore`, `minScoreNode`, `minScoreNodeOffset`, `maxExactEndposScore/Node`, `bandwidth`, `cellsProcessed`, `scoresNotValid`, `seedstartNodes`, X-drop sıfırlaması.

INT64_MIN / INT64_MAX işaret değerleri 32 bite açıkça eşlenir. Upstream'deki `test.VP == slice.startSlice.VN` karşılaştırması (`GraphAlignerBitvectorCommon.h:1411`) hatalı görünse de aynen korunur.
Assert kuralı: GPU'da upstream assert'inin karşılığı bozulursa iş hata bayrağıyla döner ve **okuma** CPU'da upstream koduyla baştan işlenir.
D2'de sıranın sonucu etkilemediği ölçümle gösterilirse bile varsayılan yol birebir sıra olarak kalır.

### 4.2 Tek kaynak çekirdek
`GaDpCore.h`: DP adımı, birleştirme, X-skoru, yığın, hash ve dilim döngüsü `__host__ __device__` olarak bir kez yazılır. CPU'da ve GPU'da aynı kod derlenir; böylece hatanın algoritmada mı GPU'da mı olduğu ayrılır.

### 4.3 İş ve bellek
- İş girdisi: dizi (4 bit maskesi dilim başına hazır), sıralı tohumlar, başlangıç dilimi.
- İş durumu (cihazda, devam ettirilebilir): önceki ve şimdiki dilim tablosu, yığın, bekleyen kenar havuzu, dilim no, X-drop durumu.
- Küçük işler için sabit boy sınıfları; sınıfını aşan iş büyük sınıfa, o da yetmezse CPU'ya gider. Taşma sessiz olamaz, sayılır ve loglanır.
- Tablo kaydı SoA; düğüm no ve skorlar 32 bit. Skorların 32 bite sığdığı D0'da ölçülen en büyük değerle ve çalışma anı denetimiyle gösterilir.

### 4.4 Çekirdek düzeni (D4'te ölçülerek seçilir)
- (a) iş başına bir iş parçacığı: en çok eşzamanlı iş, en çok ıraksama;
- (b) aşamalı düzen: "düğüm seç" / "64 sütunu hesapla" / "komşuları ekle" ayrı evreler, warp'taki işler aynı evrede tutulur;
- (c) iş başına bir warp: tek iş içindeki paralellik az olduğundan zayıf aday.

Ölçütler: warp execution efficiency, sütun/sn, VRAM/iş.

### 4.5 CPU + GPU birlikte
- Ortak iş havuzu. Uzun işler (tohum ve dilim sayısına göre; kural D0 verisinden) CPU'dan, kısa ve orta işler GPU'dan başlar; biri bitirince diğerinin kalanını alır.
- CPU iş parçacıkları tohum, kümeleme ve geri izlemeye de baktığı için dağılım D6'da ölçülür.
- Kipler: `GA_ALIGN_MODE=original|cpu|gpu|hybrid`, varsayılan `original`; `GA_ALIGN_VERIFY=1`. Hata ya da taşmada loglu CPU yedeği; `run_gpu.py` izinsiz yedekte koşuyu reddeder.

## 5. Aşamalar ve kapılar

### D0. İş profili (CPU, yalnız ölçüm)
- A0 yöntemiyle kopya kaynak; bu kez okuma değil **iş** (tek DP tablosu) başına kayıt: yön, küme no, tohum sayısı, dilim, ziyaret, sütun, süre, dilim başına en çok düğüm, en derin yığın, en çok bekleyen kenar, eşit öncelik sayısı, en büyük skor.
- Süre ayrıştırması: sütun döngüsü / X-skoru / birleştirme / hash / yığın / dilim kopyası. Sayaçların kendi maliyeti kapalı-açık koşuyla ölçülür.
- İş yükleri: chr22-1536, full-339, genome-4000.
- **Kapı:** iş dağılımı ve bellek sınıfları tablosu; genome-4000'de DP payı; ileri ve geri DP ayrı (full-339'da dilimlerin yalnız %14,5'i ileri DP'den); boş dilim sayısı. Doğruluk: okuma başına dilim, ziyaret, sütun ve yeniden ziyaret toplamları A0 arşiviyle tam sayı olarak eşit olmalı. En uzun işin toplam işe oranı da raporlanır.

### D1. Adil CPU tabanı
- Aynı kaynak, **bütün** C++ nesneleri `-DNDEBUG` ile (nesneler şablon paylaştığından kısmi derleme karışık kod üretebilir), ayrıca `-march=native` ile. Karşılaştırma ölçütü hizalama aşaması. Ayrı kip, M1/M2/M7'nin yerine geçmez.
- Önce assert ifadelerinin yan etkisi taranır; arşiv loglarında `Alignment broke with` ve `failed. Read:` aranır (`(assertion!)` yalnız ayrıntılı kipte yazılıyor).
- **Kapı:** GAF `--require-exact`, 3 tekrar iç içe. GPU kazancı hem M7'ye hem bu tabana göre verilir; yalnız M7'ye göre vermek yanıltıcı olur.

### D2. İş dökümü ve tekrar oynatıcı
- Gerçek koşudan iş girdileri ve beklenen tablolar (düğüm sırası dahil, dilim başına özet değer) dökülür; bağımsız `dp_replay` bunları GraphAligner'sız çalıştırır.
- Sıra duyarlılığı deneyi: eşit öncelikte ters sıra, sonra GAF farkı.
- **Kapı:** upstream kodu tekrar oynatıcıda kendi dökümünü %100 üretir. Sıranın etkisi sayıyla raporlanır.

### D3. Ortak çekirdek, CPU'da
- `GaDpCore.h` CPU'da. Birim testleri: `mergeWith`, X-skoru, `changedMinScore` için rastgele + köşe durumları (upstream fonksiyonuyla karşılaştırma); yığın ve hash sırası için libstdc++/phmap ile karşılaştırma; sentetik grafikler (döngü, kabarcık, kendine kenar, belirsiz baz, 1 bp düğüm).
- `GA_ALIGN_MODE=cpu` olarak GraphAligner'a bağlanır, zamanlanır.
- **Kapı:** bütün dökümler alan alan eşit, GAF tam eşit, mutasyon testleri yakalanıyor. GPU başarısız olsa bile bu aşamanın CPU kazancı (varsa) kalır.

### D4. GPU mikro çekirdeği: devam / dur kararı
- (i) Yalnız düğüm hesabı (64 sütun), gerçek ziyaret girdileriyle: sütun/sn üst sınırı.
- (ii) Tam iş döngüsü, küçük ve orta işler, düzen (a) ve (b).
- ncu: warp verimi, bellek/ALU sınırı. Aktarım dahil ve hariç ayrı raporlanır.
- **Devam şartı:** önce çıktılar alan alan eşit olmalı. Sonra (ii), aktarım ve CPU'da `NodeSlice` yeniden kurma dahil, uzun işlerin de olduğu gerçek dağılımda, aynı işlerde D1/D3'ün **en hızlı** 20 iş parçacıklı CPU sürümünün en az **yarısı** kadar iş/sn vermeli. Hibritte CPU da çalıştığından DP tablosu bu durumda en çok 1,5× hızlanır; tablo payı %91,3 alınırsa (chr22 değeri) hizalama aşaması en çok ~1,44×; altında harcanacak emek kazancı karşılamaz.
- Şart sağlanmazsa dur: olumsuz sonuç ölçümüyle raporlanır, D3'ün CPU sürümü tek başına değerlendirilir. Eşik kullanıcıyla değiştirilebilir.

### D5. Tam GPU DP'si
- Devam ettirilebilir çekirdek, boy sınıfları, sınırlı çekirdek süresi, taşma yolu, belirsiz düğümler.
- **Kapı:** chr22-1536 bütün işler alan alan eşit; compute-sanitizer (memcheck, racecheck, initcheck) 0 hata; zorlanmış taşma ve OOM testleri CPU yedeğine düşüyor ve loglanıyor.

### D6. Boru hattı ve hibrit
- İki fazlı parti (§3.2), çift tamponlu pinned aktarım, ayrı kopya stream'i, CPU+GPU ortak havuz. İndeks bittikten sonra GPU indeks önbelleği boşaltılır.
- **Kapı:** chr22-1536, full-339, genome-4000 GAF `--require-exact`; tepe VRAM ve RSS; nsys'te GPU boşta kalma payı.

### D7. Optimizasyon (yalnız ölçümün gösterdiği yer)
- Adaylar: evre ayırma, X-skoru döngüsünün dalsız biçimi, tablo sıkıştırma, geri izin GPU'ya alınıp tablo aktarımının kaldırılması (geri izde kayan nokta var: `multimapScoreFraction`, 0,05, 0,5), uzun işlerde bileşen paralelliği (yalnız kesme sırasının korunduğu ispatlanırsa).
- Her değişiklik tek başına ölçülür; kazanç vermeyen geri alınır.

### D8. Bağımsız inceleme ve son seri
- Ayrı agent kodu ve ham dosyaları kontrol eder (seri sırasında değil).
- Seri: M1, M7, D1 tabanı, `cpu`, `gpu`, `hybrid`; genome-4000 ve full-339, t20, 3 tekrar iç içe, her kipten önce `pcie_bw`. Yeni dizinler. Başlatmadan önce kullanıcıya sorulur.
- PLAN, REPORT, README, Excel.

## 6. Riskler

| Risk | Nerede görülür | Karşılık |
|---|---|---|
| Uzun kuyruk: tek iş bütün partiyi bekletir | D0 | uzun işler CPU'da; bileşen paralelliği en son çare |
| Iraksama GPU'yu yavaşlatır | D4 | düzen (b); şart sağlanmazsa dur |
| Yığın/hash emülasyonu GPU'da pahalı | D4 | küçük tablo boyları; D2 sıranın etkisiz olduğunu gösterirse daha ucuz ayrı kip |
| Tablo aktarımı ve CPU'da yeniden kurma kazancı yer | D4, D6 | sıkıştırma; geri izi GPU'ya alma (D7) |
| Assert'siz CPU sürümü farkı kapatır | D1 | açıkça raporlanır; GPU'nun değeri buna göre belirlenir |
| PCIe Gen1 düşmesi | her seri | `pcie_bw`, `--min-pcie-gbps` (var) |
| Ekran GPU'su süre sınırı | D4 | kısa çekirdek dilimleri |

## 7. Literatür
Kısa bir web aramasında GraphAligner'ın bit-paralel DP'sinin CUDA sürümüne rastlanmadı (kapsamlı tarama değil).
- Algoritma: Rautiainen, Mäkinen, Marschall 2019, [Bit-parallel sequence-to-graph alignment](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6761980/).
- Bit-vektörlü hizalamanın GPU örneği (grafiksiz): [Scrooge](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10191611/); GPU sürümü kendi CPU sürümüne göre 4,0× bildiriyor. Bellek ayak izini küçültme fikri D7 için kaynak. Farklı problem, bizim kazancımızın göstergesi değil.
- Grafik + bit-vektör, özel donanım: [SeGraM/BitAlign](https://arxiv.org/pdf/2205.05883).

## 8. İlk adım
D0 ve D1. İkisi de CPU'da, küçük ve kararı belirleyici. D0 profil koşusu ve D1 serisi başlamadan önce kullanıcı onayı alınır.

## 9. D0 ve D1 sonuçları (26 Aralık 2026; bağımsız inceleme `runs/gpu-verify/dp-d0d1-review/REVIEW.md`, bulguları işlendi)

### D1: assert'siz CPU tabanı (`runs/gpu-dp-d1/dp-d1-summary.csv`, t20, GAF 34/34 koşuda orijinalle tam eşit)
Hizalama aşaması medyanı, sn. nd = `-DNDEBUG`, ndn = `-DNDEBUG -march=native`.

| İş yükü | M7 | M7n | nd | ndn | M7/ndn |
|---|---|---|---|---|---|
| chr22-1536 | 22,57 | 21,11 | 20,86 | 19,32 | 1,17 |
| full-339 | 22,31 | 20,88 | 20,11 | 19,50 | 1,14 |
| genome-4000 | 227,21 | 219,76 (n=2) | 211,99 (n=2) | 195,32 | 1,16 |

- genome-4000 r3'te nd ve M7n yok: PCIe bağlantısı Gen1'e düştü (4. kez), seri durdu.
- genome'da n farklı olduğundan medyanlar yerine aynı tekrarın oranlarına bakılmalı: M7/ndn 1,154 / 1,117 / 1,173; nd/ndn 1,045 / 1,034. M7 > nd > ndn sırası eşleşen her tekrarda aynı; istemsiz bağlam değişimi tekrarlar arasında eşit değil (genome 101–404 bin).
- İkililer bayrak dışında `GaIndexAlt.h`'de de ayrılıyor (yalnız yorum ve VERIFY yolu). Native derlemelerde `-ffp-contract=off` da var.
- Assert'ler sütun maliyetini açıklamıyor: kazanç sınırlı. **GPU'nun karşılaştırılacağı CPU tabanı ndn.**

### D0: iş profili (`runs/gpu-dp-d0/d0-*.csv`, doğrulama `runs/gpu-dp-d0/VALIDATION.md`)

| | chr22-1536 | full-339 | genome-4000 |
|---|---|---|---|
| DP tablosu / okuma süresi | %91,4 | %91,4 | %91,3 |
| İş (DP tablosu) sayısı | 27.494 | 7.414 | 109.909 |
| Sütun | 4,16·10⁹ | 4,64·10⁹ | 50,77·10⁹ |
| 5. kümenin sütun payı | %95,5 | %99,4 | %98,9 |
| 5. küme: iş sayısı | 1.536 | 339 | 4.000 |
| 5. küme: düğüm / dilim (ortalama) | 328 | 1.503 | 1.593 |
| Tek dilimde en çok düğüm | 7.016 | 9.882 | 14.015 |
| En uzun tek DP (yüklü CPU) | 5,34 sn | 9,82 sn | 16,06 sn |
| Düğüm hesabı / tablo süresi | %84,2 | %76,8 | %75,6 |
| Boş dilim (X-drop sıfırlamasından önce) | %83,0 | %88,6 | %90,8 |
| Eşit öncelikli çıkış (`tied_pops`) | %47,4 | %58,1 | %57,9 |
| Kuyruk + hash | %11,6 | %17,6 | %17,8 |

- Süre payları assert'li, native olmayan derlemeden. "Kuyruk + hash" önceki dilimin taranmasını (%2–5) içermez.
- A0 ile tam eşitlik yalnız chr22-384, t1'de sınandı.
- İç döngü: sütun başına X-skoru döngüsü ortalama 6,6 (chr22) ve 6,8 (full-339) kez dönüyor.
- Skorlar ve X-skorları 32 bite sığıyor: en büyük skor 38.745, X-skoru −37.342 … 7.754.562.

### Tasarıma etkisi
- §4'teki "bir iş = bir DP, paralellik işler arasında" varsayımı yanlış ağırlıktaydı. İşin ~%99'u okuma başına **tek** büyük DP'de ve o DP'nin her diliminde ortalama ~1.600 düğüm var. İki aday var: dilim içi paralellik (birbirine bağlı olmayan bölgeler) ve 4.000 büyük işi yan yana yürütmek. Seçim için bölge sayısı/boyu, iş başına VRAM ve tek şerit hızı gerekiyor; henüz ölçülmedi.
- Engel: bant kesmesi kuyruk sırasındaki o anki minimuma bakıyor (§3.3). D2'de ölçülecek: kesme kuralı gerçekte kaç kez sonucu değiştiriyor ve bölgeler sıradan bağımsız işlendiğinde tablo ve GAF değişiyor mu.
- Diğer 1–4. kümeler ve geri DP'ler toplam işin ~%1'i: CPU'da kalabilir. İki fazlı GPU partisine (§3.2) gerek yok; aktarım ve yeniden kurma yalnız 5. küme için.
- D3'ün CPU çekirdeğinde ilk hedef düğüm hesabı. X-skoru döngüsü aday; süre payı ölçülmedi (yalnız dönüş sayısı biliniyor).

## 10. D2 sonuçları: işlem sırası ve ön hesap (26 Aralık 2026; bağımsız inceleme `runs/gpu-verify/dp-d2-review/REVIEW.md`)
Araçlar: `profile/D2Order.h`, `instrument_d2.py`, `instrument_d2spec.py`; koşular `runs/gpu-dp-d2/`, `runs/gpu-dp-d2spec/` (`results.txt`). Doğruluk ölçümü, zamanlama değil. Planlanan iş dökümü + `dp_replay` yerine deney gerçek GraphAligner içinde yapıldı; ayrı döküm aracı henüz yok.

### Sıra (çıktısı orijinalden farklı okuma sayısı)
| | chr22-1536 | full-339 | genome-4000 |
|---|---|---|---|
| Orijinal sıra | 0 | 0 | 0 |
| Eşitlikte LIFO | 12 | 0 | 12 |
| Dalga, kesme dalga sonunda | 33 | 4 | 76 |

chr22'de ayrıca FIFO 11, düğüm no artan 12, azalan 15, dalga başı kesme 79. Karar: varsayılan yol orijinal sırayı birebir izler.

### Bölgeler (5. küme, orijinal sıra; dilim başına ortalama)
| | chr22-1536 | full-339 | genome-4000 |
|---|---|---|---|
| Bağlantısız bölge | 196,2 | 691,7 | 690,2 |
| En büyük bölge (düğüm) | 4,3 | 9,7 | 7,5 |
| Dalga sayısı (dalga kipi) | 2,86 | 3,84 | 3,62 |
| Döngüsel bileşendeki ziyaret payı | %54,1 | %78,7 | %81,6 |

### Ön hesap: dalgalarla hesapla, orijinal döngüyü aynen yürüt
Orijinal döngünün her düğüm hesabı için aynı girdiyle önceden yapılmış hesap aranıyor (5. küme). Sayılar `runs/gpu-dp-d2spec/results.txt`:
```
chr22-1536 slack=0 run_rc=0 gaf_rc=0 jobs=1536 visits=62365413 hit_ordered=0.964719 hit_multiset=0.964970 hit_cells=0.965652 misses=2184682 wrong=0 extra_cells=0.0746 waves/slice=2.91 max_waves=25 max_width=4087 capped=0 jobs_without_miss=1
chr22-1536 slack=5 run_rc=0 gaf_rc=0 jobs=1536 visits=62365413 hit_ordered=0.974860 hit_multiset=0.975122 hit_cells=0.975752 misses=1551530 wrong=0 extra_cells=0.1485 waves/slice=3.06 max_waves=33 max_width=4087 capped=0 jobs_without_miss=1
chr22-1536 slack=10 run_rc=0 gaf_rc=0 jobs=1536 visits=62365413 hit_ordered=0.979376 hit_multiset=0.979643 hit_cells=0.980258 misses=1269600 wrong=0 extra_cells=0.2190 waves/slice=3.15 max_waves=34 max_width=4087 capped=0 jobs_without_miss=1
full-339 slack=0 run_rc=0 gaf_rc=0 jobs=339 visits=72625712 hit_ordered=0.981151 hit_multiset=0.981563 hit_cells=0.982187 misses=1339027 wrong=0 extra_cells=0.1445 waves/slice=3.91 max_waves=46 max_width=6326 capped=0 jobs_without_miss=0
genome-4000 slack=0 run_rc=0 gaf_rc=0 jobs=4000 visits=788683673 hit_ordered=0.985293 hit_multiset=0.985509 hit_cells=0.986123 misses=11428469 wrong=0 extra_cells=0.1738 waves/slice=3.67 max_waves=103 max_width=7915 capped=0 jobs_without_miss=0
```
`wrong`: aynı girdi özeti (64 bit) bulunduğu hâlde sonucu farklı olanlar.

### Bağımsız incelemenin ekledikleri
- **GAF az değişse de DP tabloları neredeyse hep değişiyor.** 5. kümede tablosu değişen iş, LIFO: 1429/1536, 338/339, 3885/4000; dalga: hepsi. full-339 LIFO'da GAF farkı 0, tablo farkı 338.
- **Tablo değerlerinin eşitliği yetmiyor.** Ayrı yazılmış bir dalga döngüsü 7680/7680 ileri tabloda aynı değeri verdi ama GAF 24 okumada farklı. Düğüm ekleme sırası ve "ilk gelen kazanır" eşitlikleri de aynen üretilmeli.
- **`wrong=0` yalnız ilk ziyaretleri sınıyor**, yeniden ziyaretler hiç eşleşmiyor (chr22: 388.846'da 0). Anahtarın eksiksizliğini de tek başına kanıtlamıyor. Asıl kanıt ayrı saflık testi: chr22'de 65.476.011 ziyaret (yeniden ziyaretler ve geri DP dahil) yalnız anahtardaki alanlardan yeniden hesaplandı, fark 0. Mutasyonlar yakalandı.
- **İlke chr22'de çalıştı:** hazır sonuçlar gerçekten kullanılıp 60.165.096 hesap atlandı; tablo, sıra, konum özetleri ve GAF aynı. Kalıcı kod girdileri 64 bit özetle değil alan alan karşılaştırmalı.
- **Üst sınır (kuyruk CPU'da kalırsa, GPU ve arama maliyeti sıfır sayılarak; assert'li derlemenin payları):** okuma süresi en fazla chr22 3,71×, full-339 3,20×, genome 3,09×; genome duvar süresi en iyi 243,17 → 90,7 sn (M7'ye göre 2,68×).

### Sonraki adım (D3'ten önce ölçülecekler)
1. ndn derlemesinde düğüm hesabının payı ve hazır sonuçla sıralı yürütmenin gerçek CPU maliyeti.
2. GPU düğüm hesabı hızı (gerçek girdi, dalga başına başlatma maliyeti dahil).
3. Sıralı yürütmenin GPU şeridindeki hızı. **Tasarımı bu belirler:** yeterliyse dalgalar + sıralı yürütme GPU'da, yalnız son tablolar geri gelir; değilse yukarıdaki üst sınır geçerlidir ve durma kararı ona göre verilir.
4. İş başına VRAM ve dolu şerit sayısı (genome'da dilim sayısı ort. 123, medyan 73, en çok 1.777; biten okumanın yeri doldurulmalı).
5. Tablo aktarımı ve `NodeSlice` kurma süresi, sağlam PCIe ile.

## 11. D3 ilk sonuçları (26 Aralık 2026; bağımsız inceleme `runs/gpu-verify/dp-d3-review/REVIEW.md`)

### Hızlı derlemede paylar (`runs/gpu-dp-d3a/`, ndn bayrakları, 2 koşu, GAF 6/6 eşit; `profile/summarize_d3a.py`)
| | chr22-1536 | full-339 | genome-4000 |
|---|---|---|---|
| Düğüm hesabı / 5. küme tablo süresi | %87,0 / 86,9 | %79,2 / 79,3 | %78,4 / 78,6 |
| Yalnız düğüm hesabı sıfırlansa okuma süresi | 4,39 / 4,37× | 3,77 / 3,78× | 3,62 / 3,65× |

### Düğüm çekirdeği (`gpu/src/GaDpNode.h`, gerçek girdiler `runs/gpu-dp-d3cap/`)
- CPU ve GPU'da aynı kaynak. 138.922 kayıtlı düğüm hesabında (chr22 65.664, full-339 73.258) orijinalle fark 0; bozuk girdi yakalanıyor.
- Tohum düğümleri sütun başına ~69 ns, diğerleri ~13 ns: her sütunda `extraSlice` ile genel birleştirme yapılıyor.
- `extraSlice`'ın +1 rampası olduğu varsayımı yanlış çıktı (0 / 53.090); o kısayol silindi. X-skoru döngüsünü AVX2'ye almak tek başına ~%10.
- AVX2 birleştirme + X-skoru, tek iş parçacığı: chr22 42,8 → 18,5; full-339 34,1 → 16,5 ns/sütun.
- RTX 3060 ham çekirdek hızı (veri VRAM'de; kuyruk, dalga, aktarım yok): 0,40–0,48 ns/sütun.

### Gerçek programda (`GA_ALIGN_MODE=fast`, `gpu/src/GaAlignFast.h`, `patch_alignfast.py`; `runs/gpu-dp-d3b/timing/summary.csv`)
Aynı ikili (ndn), t20, 3 tekrar iç içe, hizalama aşaması medyanı (en az–en çok) sn. GAF 18/18 eşit. PCIe Gen1 olduğu için duvar süresi verilmiyor.

| | upstream | fast | oran | eşli oranlar |
|---|---|---|---|---|
| chr22-1536 | 19,91 (18,63–20,75) | 14,66 (13,70–14,68) | 1,36× | 1,360 / 1,413 / 1,359 |
| full-339 | 18,89 (18,63–18,93) | 15,32 (15,05–15,36) | 1,23× | 1,238 / 1,233 / 1,232 |
| genome-4000 | 192,95 (191,61–195,06) | 163,71 (163,01–165,28) | 1,18× | 1,170 / 1,197 / 1,167 |

- Doğrulama: `GA_ALIGN_VERIFY=1` chr22-1536 ve full-339'da hatasız; orijinal `WordSlice.h`'ye karşı 20 milyon rastgele durumda fark 0.
- Kazanç tek iş parçacığı çekirdek hızının (2,1–2,3×) vereceğinden az. Neden aşağıda.
- D4'ün karşılaştırma tabanı artık bu kip.

### Bağımsız incelemenin ekledikleri
- Hesap hatası yok: 747 milyon tam kapsamlı + 400 milyon rastgele durum, `GaDpNode.h` için 100 milyon rastgele girdi, genome-4000 `GA_ALIGN_VERIFY=1`; hepsinde fark 0.
- **Kazanç neden az:** programda düğüm hesabı kazancı chr22 1,47×, full-339 1,41×, genome 1,35× (n=1). Tek iş parçacığındaki ~2× kazanç 20 iş parçacığında 1,71× / 1,46×'e iniyor; SMT'siz 8 P çekirdekte korunuyor. Ana neden aynı çekirdeği iki iş parçacığının paylaşması.
- **GPU ham hızı bütün kart, CPU'nun 16,5–18,5 ns'si tek iş parçacığı.** 20 iş parçacığı toplamda 2,0–2,3 ns/sütun: ham GPU üstünlüğü ~5×, ~35× değil.
- Hızlı kip taban alınırsa yalnız düğüm hesabını sıfırlamanın okuma süresi tavanı 3,2 / 2,9 / 2,8× (yukarıdaki 4,4 / 3,8 / 3,6× upstream kipine göre).
- "Tohum ~69 / diğer ~13 ns" AVX2 X-skoru açıkken ölçüldü; "X-skoru tek başına ~%10" da ekran çıktısıydı, ham kaydı saklanmadı.
- Düzeltildi (`runs/gpu-build-g9-alignfast2`): VERIFY hızlı kip olmadan hata veriyor, karşılaştırma sayısı yazılıyor ve sıfırsa betik kalıyor, maliyet > 400'de günlüğe not düşüyor. `runs/gpu-dp-d3b/verify2`: chr22 2,03 milyar maske + 4,26 milyar X-skoru, full-339 1,48 + 4,66 milyar karşılaştırma, fark 0.

### İş parçacığı sayısı (`runs/gpu-dp-d3-threads/`, `GA_ALIGN_MODE=fast`, 2 tekrar, hizalama sn, GAF 12/12 eşit)
| | t12 | t16 | t20 |
|---|---|---|---|
| full-339 | 15,96 / 15,93 | 15,16 / 15,20 | 14,74 / 14,72 |
| genome-4000 | 169,42 / 169,85 | 164,48 / 169,39 | 164,05 / 166,07 |

Daha az iş parçacığı kazandırmıyor; t20 kalıyor.

### Kuyruk depolaması (`GA_ALIGN_QUEUE=fast`, `gpu/src/GaExtras.h`, `patch_alignqueue.py`, ikili `runs/gpu-build-g9-alignq`)
- Upstream her dilimin sonunda düğüm başına kenar listelerini ve hash tablosunu bırakıp yeniden ayırıyor. Yeni depolama bunları tekrar kullanıyor, yığındaki kayıt listesinin yerini tutuyor. Yığın, karşılaştırma ve kenar sırası aynı.
- Test: 15.097.635 ekleme / 9.206.758 çıkarma, orijinal başlığa karşı fark 0; ASan/UBSan temiz; chr22-1536 ve full-339 VERIFY + GAF eşit. Zamanlama `runs/gpu-dp-d3c/timing/`: kazanç **yok** (oranlar 1,003 / 1,001 / 0,999, 3 tekrar, GAF 18/18 eşit). Değişiklik derlemeden çıkarıldı, kaynaklar `runs/gpu-dp-d3c/dropped/`.

### Ziyaret başına süre dökümü (`profile/instrument_d3split.py`, `runs/gpu-dp-d3split/`, `GA_ALIGN_MODE=fast`, t20, n=1, ns)
| | yığın | yeni düğüm | önceki dilim | düğüm hesabı | çıkarma + kayıt | komşu ekleme | diğer | döngü dışı | toplam |
|---|---|---|---|---|---|---|---|---|---|
| chr22-1536 | 17 | 111 | 64 | 2.935 | 143 | 125 | 12 | 247 | 3.653 |
| full-339 | 16 | 151 | 83 | 2.568 | 182 | 196 | 17 | 396 | 3.608 |

- Düğüm hesabı hâlâ %80 / %71. Kuyruk depolamasının neden kazandırmadığı buradan görülüyor.
- `MALLOC_CONF=thp:always` fark yaratmadı (n=1; büyük sayfaların gerçekten kullanıldığı ayrıca kontrol edilmedi).

### Bütün düğüm hesabı yeni çekirdekle (`GA_ALIGN_NODE=fast`, ikili `runs/gpu-build-g9-alignnode`)
- `GA_ALIGN_VERIFY=1`: chr22 65.476.011, full-339 73.045.993 düğüm hesabı, fark 0, GAF eşit. 32 bit sınırını aşan değer orijinal koda gider.
- Ön deneme (2 tekrar, hizalama sn): chr22 13,90 / 14,27 → 12,88 / 13,04; full-339 15,09 / 14,88 → 14,45 / 14,45. Kesin seri `runs/gpu-dp-d3d/timing/`.

Kesin seri (3 tekrar, iç içe, GAF 18/18 eşit), hizalama medyanı (en az–en çok) sn; "önce" = yalnız AVX2 yardımcıları:

| | önce | sonra | oran | eşli oranlar |
|---|---|---|---|---|
| chr22-1536 | 14,27 (13,48–15,67) | 12,76 (12,69–13,13) | 1,119 | 1,063 / 1,229 / 1,087 |
| full-339 | 14,85 (14,65–15,15) | 14,34 (14,07–14,42) | 1,036 | 1,041 / 1,036 / 1,051 |
| genome-4000 | 159,73 (156,97–161,07) | 152,64 (151,58–153,23) | 1,046 | 1,028 / 1,063 / 1,042 |

### Bağımsız incelemenin ekledikleri (`runs/gpu-verify/dp-d3d-review/REVIEW.md`)
- genome-4000 VERIFY: 797.756.699 düğüm, fark 0, GAF 47.469/47.469. 13/13 mutasyon VERIFY ile yakalandı; `singleInBand` hatası GAF'ı değiştirmedi, yani GAF eşitliği tek başına yetmez.
- Döküm tablosu kuyruk değişikliğinin neden kazandırmadığını kanıtlamıyor, yalnız tavanı veriyor (en çok 1,11× / 1,15×); yeni depolamayla döküm alınmadı. rdtsc maliyeti ziyaret başına ~38 ns.
- chr22'deki 1,119 bir aykırı koşudan (15,67 sn) etkileniyor; eşli oranlar 1,06–1,23.
- **M7'ye göre toplam (genome 227,21 → 152,64, ~1,49×) iki ayrı seriden.** Aynı seri içindeki oranların çarpımı 1,43×. Kesin sayı için M7 ve son sürüm aynı seride, yeniden başlatmadan sonra (sağlam PCIe) ölçülecek; duvar süresi de o zaman verilecek.
- Düzeltildi (`runs/gpu-build-g9-alignnode2`): skor sınırı X-skoru taşmasını da kapsıyor, boş skor yalnız `extra`'da kabul, geri dönüşler sayılıyor, karşılaştırmasız VERIFY "OK" yazmıyor.

### Yeniden başlatmadan sonra
1. `gpu/test/pcie/pcie_bw 700 32 3` (≥ 20 GB/s beklenir).
2. M7 (`gpu-build-g8n`) ile `gpu-build-g9-alignnode2` + `GA_ALIGN_MODE=fast GA_ALIGN_NODE=fast` iç içe, 3 tekrar, 3 iş yükü; hizalama ve duvar süresi.
3. D4: sıralı yürütme + dalgaların GPU şeridindeki hızı.

## 12. M7 ve yeni sürüm aynı seride (27 Aralık 2026; `runs/gpu-dp-d3final/summary.csv`; bağımsız inceleme `runs/gpu-verify/dp-d3final-review/REVIEW.md`: orta/yüksek bulgu yok)
M7 = `gpu-build-g8n`; yeni = `gpu-build-g9-alignnode2` (`-DNDEBUG -march=native`, `GA_ALIGN_MODE=fast GA_ALIGN_NODE=fast`). t20, sıra dönüşümlü, sağlam PCIe (23,9–24,4 GB/s). GAF 16/16 eşit.

| | aşama | n | M7 sn | yeni sn | oran | eşli oranlar |
|---|---|---|---|---|---|---|
| chr22-1536 | hizalama | 3 | 22,56 (22,02–22,66) | 13,14 (12,25–13,15) | 1,717 | 1,798 / 1,717 / 1,723 |
| chr22-1536 | toplam duvar | 3 | 23,86 (23,36–24,0) | 14,33 (13,41–14,36) | 1,665 | 1,742 / 1,665 / 1,671 |
| full-339 | hizalama | 3 | 22,2 (20,66–22,47) | 14,83 (13,74–14,98) | 1,497 | 1,504 / 1,497 / 1,500 |
| full-339 | toplam duvar | 3 | 39,64 (38,11–39,98) | 31,53 (30,33–31,73) | 1,257 | 1,256 / 1,257 / 1,260 |
| genome-4000 | hizalama | 2 | 223,43 (218,5–228,35) | 159,75 (159,34–160,17) | 1,399 | 1,371 / 1,426 |
| genome-4000 | toplam duvar | 2 | 240,92 (236,04–245,81) | 176,99 (176,96–177,02) | 1,361 | 1,334 / 1,389 |

- genome r3 yok: yeniden başlatmadan ~21 dk sonra (11:15) PCIe 5. kez Gen1'e düştü, seri durdu. Yerine değer konmadı.
- genome M7 r1'de istemsiz bağlam değişimi 827 bin (diğerleri 153–257 bin): dış yük var, neden belirlenmedi.
- Yeni sürüm AVX2 isteyen, bu işlemciye özel bir derleme; kazancın bir kısmı derleme bayraklarından (D1).
- İnceleme: derleyici bayraklarının hizalama kazancındaki payı kabaca chr22 %30, full-339 %33–35, genome %40 (ayrı serilerden tahmin). Arşivdeki M1 ile oran ancak "ayrı seri, yaklaşık" diye verilebilir: full-339 ~10,8×, genome ~3,1×.

## 13. D4: GPU uygunluk ölçümleri (27 Aralık 2026)
Kullanıcı 27 Aralık'ta G9'a komut beklemeden devam edilmesini istedi; D4 kararı da bu kapsamda.

### Orijinal sıralı kuyruk GPU'da (`gpu/src/GaDpQueue.h`, `gpu/test/dpqueue/bench_dp_queue.cu`, iz `runs/gpu-dp-d4/full-339.trace`)
- full-339'dan 3.993 dilimin bütün kuyruk işlemleri (6.825.735 ekleme, 6.082.413 çıkarma) kaydedildi. Bütün koşularda GPU'nun çıkardığı her düğüm upstream ile aynı; değiştirilmiş iz yakalanıyor.
- Şerit = bir iş parçacığı, bitişik düzen: 512 / 1.024 / 2.048 / 4.096 şeritte 15,3 / 27,8 / 42,5 / 56,5 milyon çıkarma/sn; 8.192'de artmıyor. Aynı kod CPU'da tek iş parçacığında 47,6 ns/çıkarma.
- Dışarıda kalanlar: düğüm hesabı, kenar içeriği, sonuç arama, çizge okuma, tablo yazma, aktarım. Yani gerçek şerit daha yavaş olur.

### Hesap modeli (ölçüm değil, iyimser; `gpu/model_dp_d4.py`)
| | hizalama CPU sn | en iyi CPU+GPU paylaşımı sn | oran | hepsi GPU'da sn |
|---|---|---|---|---|
| genome-4000 | 159,75 | 46,8 | 3,41× | 127,7 |
| full-339 | 14,83 | 10,0 | 1,49× | 63,3 |
| chr22-1536 | 13,14 | 6,3 | 2,10× | 30,9 |

Uzun okumalar CPU'da kalmalı: tek şerit yavaş, en uzun iş 3,03 milyon ziyaret.

### Yığının tepesinden toplu hesap (`lookahead_dp_queue.cpp`, `runs/gpu-dp-d4/lookahead-full-339.txt`)
32 iş parçacıklı grupta ortalama doluluk yalnız 3,5; 128'de 4,0. **Bu tasarım elendi.** Bağlantılı düğümler yığında art arda duruyor. Düğüm hesabı D2'deki dalgalarla (genome %98,6 isabet, dilim başına ~3,7 dalga) toplanmalı.

### Tam sürüm için kaynak okumasından çıkan şartlar
- Önceki dilimin düğümleri kuyruğa `phmap` dolaşım sırasıyla giriyor; eşitlikler için GPU'da phmap'in yerleşimi (kapasite, `phmap_mix`, 16'lı grup, yeniden boyutlanma) aynen üretilmeli.
- CPU'ya dönen tablo aynı ekleme sırası ve aynı `reserve` ile kurulmalı.
- `forbiddenNodes` boş değilse iş CPU'da kalır.

### Bağımsız inceleme (`runs/gpu-verify/dp-d4-review/REVIEW.md`): koşullu devam
- Kuyruk 141 milyon rastgele işlemde `std::priority_queue` ile aynı, 8/8 hatalı sürüm yakalandı.
- **Yukarıdaki model düzeltildi:** kartın tam düğüm hızı (38,6 M/sn) binlerce iş parçacığı ister. Şerit başına tek iş parçacığıyla 1.024 şerit yalnız 2,06 M ziyaret/sn verir. Şerit başına 32 iş parçacığı (warp) gerekir.
- 448 warp şeridi için tahmin (ölçüm değil): genome 41,0–61,5 sn, full-339 7,0–9,0 sn, chr22 4,6–6,8 sn.
- Genome tabloları toplam 69 GB: PCIe Gen1'de kazancın çoğu gider.
- Koşul: gerçek dalgalarla alan alan eşitlik ve en az 10 M ziyaret/sn.

### Tam dilim hesabı (`gpu/src/GaDpSlice.h`, `gpu/test/dpslice/`, iş dökümü `profile/instrument_d4jobs.py`)
- CPU'da: chr22'den her 24. iş, 64 iş, 7.988 dilim, 2.796.508 düğüm kaydı; dilim değerleri, kayıtlar ve phmap dolaşım sırası upstream tablosuyla aynı (0 fark).
- Hata enjeksiyonu 5/7 yakalandı. Yakalanmayan ikisi (kenar sırasını ters çevirme, `changedMinScore` ilk biti) eşdeğer mi, incelemede bakılacak.
- GPU'da (şerit = 32 iş parçacığı: başlangıç, dalgalarla ön hesap, orijinal sırayla tekrar, sonraki sıra): aynı 64 işte 0 fark, isabet %95,1, dilim başına 2,93 dalga.
- Hız, chr22'nin kısa 48 işi çoğaltılarak, bütün şeritler doluyken: 224 / 448 / 672 / 896 şeritte ~9,0 / 10,7 / 12,4 / 14,0 M ziyaret/sn. Bitişteki boş şeritler dahil edilince 6,7 / 8,6 / 9,4 / 10,1.
- 64 işin hepsiyle yalnız ~2,9 M/sn: en uzun iş tek şeritte 6,7 sn sürüyor. Uzun işler CPU'da kalmalı.
- Sürenin %47'si sıralı tekrar, %38'i dalgalar. Tabloların CPU'ya aktarımı bu ölçümde yok.

### Genome işleri (her 80. iş, 50 iş, `runs/gpu-dp-d4/bench-slice-genome*.txt`; bağımsız inceleme: `runs/gpu-verify/dp-d4slice-review/REVIEW.md`)
- CPU'da 49/50 iş, 5.010 dilim: 0 fark. job3360 belirsiz düğüm nedeniyle bırakıldı (programda CPU'ya döner).
- GPU'da 47 iş (en büyük ikisi verilmedi): 0 fark; isabet %97,6, dilim başına 3,80 dalga.
- Hız, 37 kısa iş çoğaltılarak, bütün şeritler doluyken: 448 şeritte 11,8–12,0, 768 şeritte 14,5–14,7 M ziyaret/sn; bitişteki boş şeritler dahil 9,4–9,7 ve 11,6–11,7. Eşik (10 M/sn) 768 şeritte geçildi.
- 896 şerit çizge ve karşılaştırma verisiyle birlikte VRAM'e sığmadı. Tablo aktarımı ve CPU'da yeniden kurma hâlâ ölçülmedi.

### Dilim hesabının incelemesi: koşullu devam, yüksek bulgu yok
- 0 fark, tam yükte de (genome'un en büyük iki işi dahil); hızlar yeniden üretildi. Yakalanmayan iki hata enjeksiyonu eşdeğer.
- Gerçekçi tahmin (ölçüm değil, sağlıklı PCIe): genome 62 sn (2,6×), full-339 8,9 sn (1,7×), chr22 6,2 sn (2,1×).
- Düzeltilenler: damga sayacını yalnız iş parçacığı 0 artırıyor; iş başına durum kodu (`Slots/Edges/Phmap`); hata sonrası tablo temizliği; **belirsiz düğümler GPU'da destekleniyor** (full-339 ziyaretlerinin %23,9'u artık CPU'ya dönmüyor); tam yük denetimi ve döngülü sentetik çizgeler kalıcı testte (`gen_dp_jobs.cpp`, `DP_CHECK_ONLY`).
- Düzeltme sonrası (`bench-slice-v3.txt`): CPU'da full-339 84 iş, chr22 128 iş, job3360: 0 fark. GPU'da sentetik 3 küme, chr22 48, genome 37, full-339 60 iş (×8): 0 fark. Hız korundu: genome 448 şerit 11,9–12,0, chr22 896 şerit 14,3–14,5 M/sn.
- `bench-slice-v2*.txt` ara sürüm: değişmeyen düğümün komşuları gereksiz hesaplanıyordu (6,07 dalga). Sayıları kullanılmaz; doğruluk sonuçları geçerli (full-339 79 iş, bütün isabetler yeniden hesaplandı, 0 fark).
- Kalan şartlar: tablo akıtma (`seedstartNodes` CPU'da girdiden kurulur), `forbiddenNodes` / bant ≠ 10 / `--tangle-effort` işleri CPU'da.

### Entegrasyon tasarımı
- Çok sayıda hizalama iş parçacığı, 20 CPU jetonu: GPU'yu bekleyen iş parçacığı jetonunu bırakır; böylece yüzlerce iş aynı anda GPU'da olur.
- Şerit, biten dilimin tablosunu ortak VRAM tamponuna yazar; yer yoksa dilim bekler. CPU her çekirdek arasında tamponu boşaltır.
- Uzun işler ve GPU'da kapasiteyi aşanlar CPU'da upstream yoluyla hesaplanır.

### Tablo akıtma (`runs/gpu-dp-d4/bench-slice-output.txt`; bağımsız inceleme bekliyor)
- Biten dilimler ortak VRAM tamponuna, oradan CPU'ya; CPU'nun aldığı tablolar upstream ile karşılaştırıldı: chr22 63.904 dilim (tam yük), genome 2.006, sentetik 5.320 dilim: 0 yanlış ya da tekrarlı. 2.000 kayıtlık tamponla (sürekli dolu) da doğru.
- Hızı: genome 448 şerit 11,6–11,7 (öncesi 11,9–12,0), chr22 896 şerit 13,7–14,2 (öncesi 14,3–14,5) M ziyaret/sn. PCIe aktarımı bu sürelerde yok (bağlantı Gen1'de).

## 14. D5: GPU hizalamasının programa bağlanması (27 Aralık 2026; bağımsız incelendi: `runs/gpu-verify/dp-d5-review/`, `dp-d5b-review/`)
Kaynak: `gpu/src/GaDpKernel.cuh` (test ve program ortak), `GpuDp.h/.cu` (iş sunucusu), `GaDpHost.h`, `gpu/patch_dpgpu.py`; koşu `gpu/run_dp_check.sh`. İkili `runs/gpu-build-g9-dpgpu2`.
- `GA_ALIGN_GPU=<şerit>` açar (varsayılan kapalı). `GA_ALIGN_VERIFY=1` her GPU işini CPU'da da hesaplayıp bütün tabloyu karşılaştırır.
- GPU'ya giden işler: en az 1.000 ve dilim başına en az 16 başlangıç noktası, en çok `GA_DP_MAX_SLICES` dilim. Diğerleri, `forbiddenNodes`, bant ≠ 10, `--tangle-effort` ve kapasite aşımı CPU'da.
- 20 büyük çalışma alanı iş parçacıkları arasında elden ele geçiyor; GPU'yu bekleyen alanını bırakıyor.

Doğrulama (chr22, tablo karşılaştırması): ilk kuralla 23.269 tablo / 48.461.690 düğüm (geriye doğru işler dahil), son kuralla 1.231 tablo / 45.928.970 düğüm: 0 fark. Aşağıdaki bütün koşularda GAF M1 ile tam eşit.

Tek koşular, PCIe Gen1'de (kesin zamanlama değil; `runs/gpu-dp-d4/integ1`, `integ2`), saniye:

| | en çok dilim | hizalama | karşılaştırma |
|---|---|---|---|
| chr22-1536 | 100 / 200 / 400 | 10,81 / 9,84 / 12,61 | aynı ikili, CPU: 12,42 |
| genome-4000 | 200 | 101,05 | başka seri, CPU: 159,75 (n=2) |
| full-339 | 200 | 16,32 | başka seri, CPU: 14,83 (n=3) |

- İlk kural (en az 8 dilim) chr22'de 21,92 sn verdi: 18.110 küçük iş şeritleri doldurdu.
- Genome'da GPU 394 M ziyareti 95,8 sn'de yaptı (~4,1 M/sn; tek başına testte ~11,7). Bir tur 60 ms yerine ortalama 121 ms. Olası neden (ölçülmedi): tek sunucu iş parçacığı 389 M kaydı (~33 GB) alıp kopyalıyor; yalnız PCIe kopyası 20,5 sn. Sıradaki iyileştirme bu.
- full-339'da kazanç yok: çizgenin GPU'ya yüklenmesi 2,6 sn, 339 okuma şeritleri doldurmuyor.

### D5 incelemesi (`runs/gpu-verify/dp-d5-review/REVIEW.md`) ve sonrası
- Yüksek bulgu yok. Tablo karşılaştırması full-339 (46,6 M düğüm), genome (580 M) ve chr22'de 0 fark; GAF hepsinde eşit; 22 hatalı sürümün 19'u yakalandı, 3'ü kod okumasına göre eşdeğer.
- **Yukarıdaki "sunucu iş parçacığı darboğazı" tahmini yanlış.** Genome'da şeritlerin yalnız %12,9'u doluydu; CPU 200 dilimden uzun 644 işle doluydu (1.767 CPU sn'nin 1.347'si).
- Yapılanlar: okumalar uzunluğa göre sıralanıyor (birkaç iş parçacığı en uzunlarda, diğerleri GPU'yu besliyor); çizge arka planda yükleniyor; koşu ortasındaki CUDA hatasında kalan işler CPU'ya dönüyor (`GA_DP_FAIL_AT` ile sınandı, GAF eşit); `run_dp_check.sh` GPU çalışmadıysa hata veriyor.
- Tek koşular, PCIe Gen1 (`runs/gpu-dp-d4/integ3`, `integ4`), hizalama sn; GAF hepsinde eşit: chr22 8,46–8,58; full-339 12,22; genome 200 dilim 101,40, 300 dilim 89,79, kısa uzunlar da GPU'ya 200/300: 94,29 / 88,22, `KEEP_LONG=10`: 91,30.
- Seçilen: 300 dilim, `KEEP_LONG=5`, 120 ms. İkili `runs/gpu-build-g9-dpgpu5`. Kesin seri: `gpu/run_dp_d5final.sh` (M7 / CPU / GPU, 3 tekrar), yeniden başlatmadan sonra.
- Son değişikliklerin incelemesi (`runs/gpu-verify/dp-d5b-review/REVIEW.md`): yüksek bulgu yok, ikili dpgpu5 ölçüme hazır. Tablo karşılaştırması chr22 38,0 M, full-339 35,4 M, genome 494,7 M düğüm: 0 fark. Yukarıdaki tek koşular dpgpu3/4 ile (chr22 ve full-339'da 200 dilim); dpgpu5 varsayılanlarıyla, yine Gen1'de tek koşu: 7,85 / 12,39 / 85,12 sn.
- Seri betiği düzeltildi: PCIe koşudan sonra da denetleniyor, sürdürmede girdi özetleri karşılaştırılıyor. M7 taşınabilir derleme, diğer ikisi `-march=native`; GPU'nun katkısı yalnız gpu/cpu oranından okunur.
- Bilinen kısıt: GPU kipinde okumalar sıralandığı için hizalama girdi bitince (ya da 2^32 baz dolunca) başlar.

## 15. Kesin sonuçlar (28 Aralık 2026, PCIe 24 GB/s; rapor `G9_FINAL_RAPOR.md`)
- `runs/gpu-dp-d5final/` (M7 / CPU / GPU, 3 tekrar, 27/27 GAF eşit): hizalama M7 → CPU → GPU: chr22 22,65 → 13,19 → 7,53; full-339 22,01 → 14,50 → 11,53; genome 229,15 → 156,09 → 85,28 sn. Bağımsız yeniden hesap `runs/gpu-verify/dp-d5final-review/`: bütün sayılar tuttu, yüksek bulgu yok.
- `runs/gpu-dp-upstream/` (dokunulmamış upstream ikilisi / GPU, 3 tekrar, 18/18 GAF eşit): toplam chr22 28,90 → 8,71 (3,32×); full-339 347,83 → 28,22 (12,33×); genome 541,70 → 101,35 sn (5,35×). M1 yerine asıl upstream ikilisi, genome dahil.
- M7 → GPU oranı derleme bayraklarını ve CPU kodunu da içerir; GPU'nun katkısı yalnız CPU → GPU'dan okunur.
