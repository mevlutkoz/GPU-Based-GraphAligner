# GPU aşaması planı: minimizer indeksinde konum dizilerinin kurulması

Tarih: 16 Aralık 2026. Upstream commit `3c048f29519e9818640332dc5d93b721b4e8547b` değişmeden kalır. Bütün değişiklikler geçici bir kopya üzerinde, `benchmark/gpu/` altındaki betiklerle yapılır (A0 profilindeki yöntemle aynı).

## 1. Hedef ve gerekçe (ölçülmüş değerler)

Tam grafik, 339 okuma, 20 çalışan, A0 profili (`runs/cpu-profile-a0/phase-summary.csv`):

| Aşama (`MinimizerSeeder.cpp`) | Satır | Örtüşmesiz duvar | İşçi CPU toplamı |
|---|---|---|---|
| `index_sort_unique` (sdsl üzerinde std::sort + tekilleştirme) | 427-441 | 28,51 sn | 471,5 sn |
| `index_bbhash` (BBHash kurulumu) | 442 | 13,52 sn | 0,24 sn |
| `index_positions` (2 geçiş BBHash araması + dağıtma) | 444-474 | 139,99 sn | 2.217,5 sn |

En büyük kovada (133.402.564 kayıt) `index_positions` tek işçide 121 sn sürüyor, yani kayıt başına ~0,9 µs. Bunun nedeni her kayıt için iki rastgele BBHash araması (toplam ~4,39 milyar) ve bit paketli rastgele yazım. GPU yolu `index_sort_unique` ile `index_positions`'ı birlikte değiştirir. BBHash kurulumu CPU'da aynen kalır.

## 2. Asıl kodun anlamı (kaynaktan okundu)

Her kova b için (b = kmer mod t), girişler varış sırasında tutulur: `K[i]` (15-mer, 30 bit) ve `P[i]` (`düğüm<<6 | ofset`). Tam grafikte `P` 33 bittir: log2(121.317.156)+1 = 27, buna +6 eklenir.
1. `locatorKeys` = K'nin sıralı tekil değerleri. `locator` = BBHash(locatorKeys, 1 iş parçacığı, gamma 2).
2. `startPos[m]`: MPHF sırasındaki m. grubun başlangıcı. `startPos[nbKeys]` = n. `kmerCheck[m]` = o grubun anahtarı.
3. `positions`: grup içinde **ters varış sırası**. Birinci geçiş sayar, ön ek toplamı alır, ikinci geçiş `startPos[m]`'yi azaltarak yazar.

Not: varış sırası, eşzamanlı kuyruklardan dolayı t>1'de koşudan koşuya değişebilir. Bu yüzden doğruluk kontrolü **aynı süreç içinde, aynı giriş dizileri üzerinde** yapılır.

## 3. Yeni algoritma (aynı çıktı)

1. (K, P) çiftlerini K'ye göre **kararlı** sırala. Kararlı sıralama grup içindeki varış sırasını korur.
2. Çalıştırma uzunluğu kodlaması: U = sıralı tekil anahtarlar (`locatorKeys` ile aynı vektör), C = grup boyları.
3. BBHash'i U'dan kur (aynı anahtar vektörü ve aynı parametrelerle aynı MPHF).
4. Her j grubu için m_j = lookup(U_j). Arama sayısı tekil anahtar başına 1 olur (tam grafikte 288 M), asıl yolda kayıt başına 2'ydi (4,39 milyar).
5. `startPos[m_j] = C_j`, ardından asıl koddaki ön ek döngüsü. `start_j = startPos[m_j] − C_j`. `positions[start_j + C_j − 1 − r] = Psıralı[g_j + r]` (ters sıra). Son olarak `startPos[m_j] = start_j`.

Eşdeğerlik: asıl kod i. kaydı, grubun aynı anahtarlı kalan kayıtlarının sayısı kadar sondan yazar. Kararlı sıralamadaki r. kayıt da aynı konuma (start + C − 1 − r) gider.

## 4. Çalışma kipleri (`GA_INDEX_MODE` ortam değişkeni, tek ikili)

| Kip | Anlamı |
|---|---|
| `original` (varsayılan) | Asıl kod yolu, değişmeden. Kontrol amaçlı. |
| `cpu` | Yeni algoritma, sıralama CPU'da (`std::sort` ile (anahtar<<32 \| sıra) bileşik anahtarı, kararlı sıralamaya eşdeğer). **Adil karşılaştırma için şart:** kazancın ne kadarı algoritmadan, ne kadarı GPU'dan geliyor ayrılır. |
| `gpu` | Yeni algoritma, ayrıştırma + kararlı radix sıralama + RLE GPU'da (CUB). BBHash araması ve dağıtma CPU'da. |

- `GA_INDEX_VERIFY=1`: her kovada asıl yol da çalıştırılır. `locatorKeys`, `startPos`, `kmerCheck` ve `positions` eleman eleman, **sıra dahil** karşılaştırılır. Fark varsa süreç durur.
- `GA_GPU_MAX_RECORDS=N`: GPU parti kapasitesini yapay olarak küçültür. Çok partili (anahtar aralığına bölünmüş) yolu küçük veride sınamak içindir.

## 5. GPU tasarımı (kova başına, tek GPU kilidi altında)

- Giriş: sdsl `int_vector` ham 64 bit kelimeleri olduğu gibi aktarılır (kayıt başına ~7,9 bayt, açılmış hali 12 bayt). Bit açma GPU'da yapılır, böylece ana bellekte açılmış kopya tutulmaz.
- Cihazda: açma çekirdeği → `cub::DeviceRadixSort::SortPairs` (kararlı LSD, bit 0-30) → `cub::DeviceRunLengthEncode::Encode`. RLE çıktısı sıralamanın boşalan ikinci tamponuna yazılır. Kayıt başına ~24 bayt + sıralama geçici alanı + aktarım tamponu.
- Parti kapasitesi `cudaMemGetInfo` ile hesaplanır. Kova sığmıyorsa önce anahtarın üst 16 biti üzerinden histogram çıkarılır, ardından anahtar aralıklarına bölünür. Her parti için giriş yeniden yüklenip `DeviceSelect::Flagged` ile kararlı seçilir. Partiler anahtar sırasıyla birleşir.
- Çıkış (D2H): sıralı P (8 bayt/kayıt), U ve C.
- Zamanlayıcılar (stderr, `GPUIDX` satırı): kilit bekleme, H2D, açma, sıralama, RLE, D2H, parti sayısı, cihaz bellek tepe kullanımı. CPU tarafı için `IDXB` satırı: BBHash, arama+dağıtma.

## 6. Adımlar ve kabul ölçütleri

| # | Adım | Kabul ölçütü |
|---|---|---|
| S0 | Derleme altyapısı: `build_gpu.sh` (geçici kopya, `patch_minimizer.py`, `GpuIndex.cu` nvcc, cudart statik) | İkili derlenir. `original` kipinde chr22-384 t20 GAF hash'i CPU referansıyla aynı. |
| S1 | `cpu` kipi + `GA_INDEX_VERIFY` | chr22 (384 okuma) t1, t4, t20'de bütün kovalar sıra dahil eşit. |
| S2 | `gpu` kipi, tek parti | chr22 t1, t4, t20 doğrulamada bütün kovalar eşit. |
| S3 | `gpu` kipi, çok parti (`GA_GPU_MAX_RECORDS` küçük) | chr22 doğrulamada bütün kovalar eşit, parti sayısı > 1. |
| S4 | W05 sentetik testi (`validate_synthetic.py --binary`, `gpu` kipi) | Dört durum geçer. |
| S5 | Tam grafik doğrulama koşusu (`gpu` + verify, t20, bir kez) | 20 kovanın tamamı eşit, en büyük kova dahil. |
| S6 | GAF karşılaştırması: chr22-384, chr22-1536, full-339 (t20) `compare_gaf.py --require-exact`, CPU referansına karşı | Hash eşit. Eşit değilse farkın CPU'da da görülen eşit skorlu alternatif yol olduğu gösterilir (indeks eşitliği zaten S5'te kanıtlanmış olur). |
| S7 | Zamanlama, 3 tekrar, seri koşu: chr22-1536 t20 ve full-339 t20 × {original, cpu, gpu}. Gerekirse full-339 t8. | `original` kipi arşiv medyanından ±%3 içinde (yamanın yük getirmediğinin kontrolü). Duvar süresi, indeks aşaması, tepe RSS, GPU zamanları ve cihaz belleği kaydedilir. |
| S8 | REPORT.md'ye yeni bölüm ve Excel güncellemesi. Ölçülen kazanç tavanla karşılaştırılır. | Her sayı ham dosyadan üretilir. |

## 6a. Geliştirme ilkesi: NVIDIA CUDA rehberleri ve SOTA yaklaşımlar

GPU geliştirmesi NVIDIA'nın *CUDA C++ Best Practices Guide* ve *CUDA C++ Programming Guide* rehberleri esas alınarak yapılır. Akış APOD döngüsüdür:
- **Assess:** profilden darboğazı bul.
- **Parallelize**
- **Optimize:** ölçümle doğrula.
- **Deploy**

Her çekirdek ve aktarım için aşağıdaki maddeler kontrol edilir. Sonuç Nsight Compute ve Nsight Systems ile ölçülerek raporlanır.

| Rehber maddesi | Şu anki durum | Açık iş |
|---|---|---|
| Host–cihaz aktarımını en aza indir | Kova başına bir yükleme (paketli, ~7,9 B/kayıt) ve bir indirme (paketli). Açma ve paketleme GPU'da. | — |
| Pinned bellek | Giriş ve çıkış kilit dışında `cudaHostRegister` ile pinleniyor; prefault da kilit dışında. | Ölçümle doğrula (D2H/H2D GB/s). |
| Aktarım ile hesabı örtüştür (stream, async) | Şimdilik senkron, tek stream. | Parça bazında `cudaMemcpyAsync` + 2 stream. Kovalar arası boru hattı. |
| Global bellekte coalesced erişim | Açma ve paketleme: komşu thread'ler komşu kelimeleri okuyup yazıyor. Yerleştirme: grup içinde ardışık, gruplar arası dağınık (permütasyon). | Nsight Compute "sectors per request" ile ölç. |
| Hizalı erişim ve SoA düzeni | Anahtarlar ve değerler ayrı diziler (SoA), 4/8 bayt hizalı. | — |
| Shared memory tiling | Kullanılmıyor (çok partili histogram global atomik). | Histogram için blok başına özel alt histogram. Paketlemede kelime sınırı tiling'i. |
| Occupancy ve blok boyutu | 256 thread sabit, grid-stride döngü. | `cudaOccupancyMaxPotentialBlockSize` ile ayarla, ncu ile doğrula. |
| Hazır, optimize kütüphane (CUB/Thrust) | Radix sort (onesweep), RLE, select ve scan CUB ile. | — |
| Atomik çekişmeyi azalt | MPHF eklemede `atomicOr` (bit başına çakışma ancak gerçek çarpışmada). | Warp düzeyinde birleştirme gerekirse. |
| Ayrışmayı (divergence) azalt | `levelHash` seviye sayısı kadar döngü; aktif anahtarlar her seviyede sıkıştırılıyor. | — |
| Hata denetimi | Her CUDA çağrısı `CK()` ile denetleniyor; compute-sanitizer'ın 4 aracı temiz. | Her sürümde yeniden koş. |
| Roofline / bant genişliği verimi | Ölçülmedi. | ncu ile her çekirdeğin DRAM verimini RTX 3060 tepe değerine (360 GB/s) göre raporla. |

Rehberlerin ayrıntılı okuması ve kodumuza uyarlanmış öncelikli iyileştirme listesi (C1–C8): [`CUDA_GUIDE_NOTES.md`](CUDA_GUIDE_NOTES.md). Zamanlama serisi (S7) bittikten sonraki optimizasyon sırası şöyle; her adım ayrı ölçülür ve doğrulanır:
- **C1:** kalıcı cihaz belleği. chr22'de kilit içi sürenin %60'ı `cudaMalloc`/`cudaFree`.
- **C2:** pinned ya da önceden dokunulmuş D2H hedefleri.
- **C4, C5:** MPHF döngüsü ve yerleştirme.
- **C3:** stream'lerle kovalar arası örtüşme.
- **C6–C8:** gerekirse.

Bu sıra, NVIDIA'nın APOD kuralına uyar: yüksek öncelikli maddeler bitmeden düşüklere geçilmez.

SOTA ölçütü: her aşama ya donanım sınırına yakın olduğunu gösteren bir ölçümle (bant genişliği, PCIe hızı) ya da bilinen en iyi yöntemle (ör. CUB onesweep radix sort) gerekçelendirilir. "Daha hızlı oldu" demek yeterli değildir.

## 6b. Tasarım revizyonu (G2: tam-GPU hattı) — ölçüme dayalı

G1'in (yalnız gruplama GPU'da) tam grafik keşif koşusu (`runs/gpu-dev/g1-full339-gpu`, t20, tek koşu): duvar 218,1 sn, indeks 91,9 sn, GAF hash'i referansla aynı. Darboğaz CPU'da kalan iş oldu:
- kova başına BBHash araması ~10 sn (anahtar başına ~485 ns),
- dağıtma ~10 sn,
- sayfalanabilir bellek D2H'si 2,1 GB/s.

PCIe mikro ölçümü (`scratchpad/pcie`):
- pinned bellek 24–25 GB/s,
- dokunulmuş sayfalanabilir bellek ~10 GB/s,
- ilk dokunuşta sayfa hatası veren bellek ~3 GB/s.

Bu ölçümlere göre G2 tasarımı:
- **Bütün kova tek kilit içinde GPU'da kurulur:** açma, radix sıralama, RLE, BBHash ile bit bit aynı MPHF, MPHF araması, sayım ve ön ek toplamları, segment kimlikleri, yerleştirme, sdsl bit paketleme. Bir yükleme (~7,9 bayt/kayıt) ve bir indirme (~4,1 bayt/kayıt + küçük diziler) yeterli olur.
- **MPHF:** BBHash seviye bit dizileri anahtar işleme sırasından bağımsızdır (bir bit, yalnız tek anahtar o konuma düştüyse 1). GPU'da aynı hash zinciri (h0, h1, xorshift `next`), `fastrange64` ve seviye boyları (`setup()` ile aynı ifadeler) kullanılır. Sonuç `mphf::save()` bayt düzeninde yazılır, CPU'da `mphf::load()` ile yüklenir.
- **Kilit dışında, kovalar arasında paralel:** çıktı belleği ayrılıp önceden dokunulur (prefault), giriş ve çıkış `cudaHostRegister` ile pinlenir.
- **Kova sığmazsa:** G1 yolu (gruplama GPU'da, kuyruk CPU'da) yedek olarak kalır. `GA_GPU_PIPELINE=group` bu yolu zorlar.

Ek doğrulama katmanları:
- `gpu/test/test_gpu_index.cpp`: upstream algoritma ve gerçek `BooPHF.h` referanslı birim testi. Tek kayıt, u=n, tek anahtar, 64 bit konum, 32 bit anahtar, çarpık gruplar ve 40 M kayıt × {tam, grup, çok parti} durumlarını kapsar.
- `compute-sanitizer` memcheck, initcheck, racecheck ve synccheck: hepsi 0 hata (`runs/gpu-verify/sanitizer/`).
- `GA_INDEX_VERIFY=1` kipinde CPU'da kurulan BBHash ile GPU'da kurulan MPHF'nin serileştirilmiş baytları ve bütün aramaları karşılaştırılır.
- **Sınanmamış yol:** BBHash son seviye (final hash) yolu. Bir anahtarın 24 seviyede de çakışma olasılığı ~0,39^24 ≈ 1,6·10⁻¹⁰, bu yüzden hiçbir testte tetiklenmedi. Kod yolu mevcut, doğrulama kipi ve `final_hash_keys` sayacı bunu raporlar.

## 6c. Sonraki optimizasyon adayları (G2 ölçümünden sonra sıralanacak)

1. `index_generate_distribute` (tam grafik t20'de 47,4 sn örtüşmesiz, 947 işçi saniyesi): düğüm dizilerinde minimizer çıkarımı GPU'ya uygun (kayan pencere minimumu). Asıl kodda kova içi varış sırası zaten belirsiz, bu yüzden doğrulama grup içinde multiset eşitliğine dayanmak zorunda.
2. `index_frequencies` (7,5 sn, tek iş parçacığında 288 M sayının sıralanması): aynı nicelik değeri, sayım histogramından tam olarak bulunabilir. Bu bir CPU algoritma iyileştirmesi, raporda öyle etiketlenmeli.
3. Nsight Compute ile her çekirdeğin bellek bant genişliği verimi (RTX 3060 tepe: 360 GB/s).
4. DP (bit-paralel bant içi hizalama): ikinci büyük aday. Alt grafikte hizalama %75,8.

## 7. Riskler

- **Kazancın kaynağı:** yeni algoritma CPU'da da büyük kazanç verebilir. Bunun için `cpu` kipi raporlanır. GPU katkısı `cpu` ile `gpu` arasındaki fark üzerinden söylenir.
- **Ana bellek:** sıralı P (8n bayt) kova başına tutulur. `gpu`/`cpu` kiplerinde sdsl giriş dizileri iş bitince serbest bırakılır. Tepe RSS ölçülüp raporlanır.
- **Cihaz belleği:** t8 için kova ~275 M kayıt, tek partiye sığmayabilir. Çok parti yolu bunun için var (S3).
- **PCIe:** sdsl belleği sayfalanabilir (pinned değil). Bant genişliği ölçülür, gerekirse pinned ara tampon eklenir.
- **Araç zinciri:** `.cu` dosyası nvcc 12.9 + gcc 13.4 ile, geri kalan gcc 14.1 ile derlenir. Arayüz yalnız düz C türleri kullanır.

## 6d. S7 zamanlama serisi ve nsys profili (16 Aralık 2026, ham dosyalardan)

- `runs/gpu-timing/timing_summary.csv` (`summarize_timing.py`): tam grafik t20 duvar medyanı original 348,15 / cpu 238,21 / gpu 191,55 sn (1,82×). t8'de 454,75 → 214,07 sn (2,12×). original kipi arşivle ±%1,2 içinde. 24 koşunun hepsi `compare_gaf --require-exact` ile referansa eşit.
- `runs/gpu-profile/full339-t20-gpu/` (NVTX'li, glibc malloc'lu profil ikilisi; jemalloc libcupti ile çöktüğü için): indeks penceresi 64,62 sn.
  - düğüm ofsetleri 3,70
  - **minimizer üretimi ve dağıtımı 46,41 (%72)**
  - kova kurulumu 6,24 (GPU etkin 3,71)
  - frekanslar 7,76 sn
- Karar (kullanıcı onayıyla): C1–C4 ertelendi (en fazla ~2,5 sn), minimizer üretimi GPU'ya taşınıyor (bölüm 8).

## 8. G3: minimizer üretiminin GPU'ya taşınması

### 8.1 Asıl kodun anlamı (MinimizerSeeder.cpp 105–192, 320–388)

- Her büyük-grafik (bigraph) düğümünün dizisi `BigraphNodeSeq` ile ayrı ayrı işlenir. Düğümler arası pencere yoktur.
- ACGT/acgt dışındaki karakter dizimi böler. Geçerli bir parça ancak en az W=`windowSize` karakter uzunluğundaysa minimizer verir.
- k-mer kodu ilk karakter en anlamlı olacak şekilde 2 bitliktir. `hash` ters çevrilebilir 64 bit karıştırıcıdır, yani eşit hash ⇔ eşit k-mer.
- **Seçim kuralı:** k-mer j, onu içeren tam bir pencerenin (W−k+1 ardışık geçerli k-mer) minimum hash'ine eşitse raporlanır, eşitlikler dahil. Deque algoritmasının (`iterateMinimizersReal`) her minimizer'ı bir kez ve konum sırasıyla verdiği bu kurala göre gerekçelendirildi. Upstream'in `EXTRACORRECTNESSASSERTIONS` kipindeki `iterateMinimizersSimple` de aynı kuralı kullanır. Bu denklik birim testinde (V1) ve gerçek grafikte (V2) ayrıca sınanır.
- **Filtre ve kayıt:**
  - `pos < nodeMinimizerStart[node]` olan kayıtlar atlanır.
  - Kayıt = (anahtar = k-mer, değer = `dinode << 6 | (pos − NodeOffset(dinode))`).
  - Kova = `kmer % t`.
- **Sıra:** kova içindeki varış sırası t>1'de belirsizdir (eşzamanlı kuyruklar). Bu yüzden upstream'le karşılaştırma kova başına multiset eşitliğiyle yapılır.
- **`-x vg`:** k=15, W=20 (pencerede 6 k-mer). Anahtar 30 bit, değer tam grafikte 33 bit, yani bir kayıt 63 bit ve tek `uint64` içine sığar.

### 8.2 Tasarım

1. **Akış (stream) düzeni, ana makinede ve paralel:** bütün düğüm dizileri düğüm sırasıyla tek bir konum uzayında birleştirilir. Düğümler arasına bir geçersiz ayırıcı konur, böylece düğüm sınırı da geçersiz karakter kuralıyla kesilir. SoA diziler:
   - 2 bitlik baz kodu (karakter başına);
   - geçersizlik bit maskesi;
   - dinode başlangıç bit maskesi ve 64 konumluk kelime başına rank (uint32);
   - dinode başına `dinode id` (uint32) ve `minOffset` (uint8; `nodeMinimizerStart` filtresi dinode yerel ofsetine çevrilmiş hali).

   Kaynak `NodeChunks`/`AmbiguousNodeChunks`: kelime düzeyinde kopyalanır, karakter karakter `std::string` kurulmaz.
2. **GPU üretim çekirdeği (tiling):**
   - Her blok bir konum karosunu (tile) halo ile paylaşılan belleğe birleşik (coalesced) okur: solda W−1, sağda W−k konum.
   - k-mer ve hash paylaşılan bellekte hesaplanır. Pencere minimumu, sonra "minimizer mi" işareti çıkarılır.
   - Kayıtlar blok içi tarama (CUB BlockScan) ile konum sırasında sıkıştırılır.
3. **Kovaya bölme:** parça (chunk) kayıtları kova numarasına göre kararlı radix sıralamayla bölünür (CUB). Kova içinde konum sırası korunur, yani çıktı deterministiktir.
4. **Aktarım:**
   - parça girdisi pinned tamponla yüklenir;
   - kovalara bölünmüş kayıtlar pinned ara tampona indirilir;
   - işçi iş parçacıkları kendi kova dilimini kova dizisine kopyalar;
   - iki tampon ve iki stream ile yükleme, hesap ve indirme örtüşür.
5. **Kova kurulumu:** mevcut G2 hattı, girdisi `uint64` kayıt dizisi olacak şekilde genişletilir (açma çekirdeği anahtar/değer ayırır). Bayt/kayıt aynı kalır (63 bit).
6. **Adil ayrıştırma:** aynı akış düzeni ve aynı kural CPU'da da yazılır (`GA_MINIMIZER_MODE=cpu`). Kazancın ne kadarının algoritma/veri düzeninden, ne kadarının GPU'dan geldiği ayrı raporlanır.

### 8.3 Kipler

- `GA_MINIMIZER_MODE=original|cpu|gpu` (varsayılan original). `GA_INDEX_MODE`'dan bağımsızdır: üretici upstream'in kullandığı `kmerPerBucket`/`positionPerBucket` sdsl dizilerini doldurur, sonraki kova kurulumu (upstream dahil) değişmeden çalışır. Desteklenmeyen parametrelerde (k>16, W>32, t>256, anahtar+değer >64 bit; ör. varsayılan k=19 ön ayarı) upstream üreticiye geri dönülür ve log'a `MINGEN mode=original reason=unsupported` yazılır.
- `GA_MINIMIZER_VERIFY=1`: upstream üretimi de çalıştırılır ve kova başına multiset karşılaştırması yapılır. Ayrıca cpu ve gpu çıktıları sıra dahil öğe öğe karşılaştırılır.

### 8.4 Adımlar ve kabul ölçütleri

| Adım | İş | Kabul ölçütü |
|---|---|---|
| M1 | Akış düzeni kurucusu | chr22'de her düğümün dizisi `BigraphNodeSeq` ile ve her konumun (dinode, ofset) eşlemesi `GetDigraphNode`/`NodeOffset` ile birebir. Tam grafikte örneklemeyle. |
| M2 | CPU üretici (yeni kural) | chr22'de kova başına (anahtar, değer) multiset'i upstream ile eşit. |
| M3 | GPU üretim çekirdeği + bölme + aktarım | Birim testi (V1): upstream `iterateMinimizersReal` (kaynaktan kelimesi kelimesine alınır) ile rastgele dizi, N, tekrar (eşitlik), kısa düğüm ve filtre durumlarında aynı liste. GPU çıktısı CPU üreticiyle öğe öğe ve sıra dahil eşit. compute-sanitizer 4 araçta 0 hata. |
| M4 | Kova kurulumu için `uint64` kayıt girişi | IDXVERIFY bütün kovalarda OK. |
| M5 | Bütünleşik doğrulama | chr22 t1/t4/t20, W05 ve tam grafik t20 verify. GAF `--require-exact`. Fark çıkarsa eşit skorlu alternatif olup olmadığı `--check-paths` ile ayrıca raporlanır, gizlenmez. |
| M6 | Zamanlama | Ana ikili (jemalloc) ile 3 tekrar, kipler iç içe sırayla. Tam grafik t20 ve t8, chr22-1536 t20. Kontrol olarak original ×1 ile S7 arşivi karşılaştırılır. |
| M7 | Profil | nsys aşama dökümü ve ncu ile üretim çekirdeğinin bellek/hesap verimi. Tavanla karşılaştırma. |

### 8.5 Riskler

- **Kova içi sıra:** yeni sıra (konum sırası) upstream'deki belirsiz sıradan farklıdır. Grup içi konum sırası tohum sırasını etkileyebilir, bu da eşit skorlu alternatif yol seçimine yol açabilir. S7'de upstream'in kendi tekrarları arasında böyle farklar görülmüştü (2/35 yapılandırma). GAF farkı çıkarsa nedeni kanıtlanarak raporlanır.
- **Ana bellek:** akış düzeni tam grafikte ~5 GB (tahmin, M1'de ölçülecek).
- **Cihaz belleği:** üretim yalnız parça boyu kadar alan kullanır. Kova kurulumu üretim bittikten sonra başlar, aynı anda tutulmaz.

### 8.6 Doğrulama sonuçları (16 Aralık 2026, ikili `runs/gpu-build-g3`, sha256 7fc510b4…)

- **V1 birim testi** (`test/test_gpu_minimizer.cpp`): referans, upstream `iterateMinimizersReal` (derleme anında kaynaktan aynen çıkarılır). 15/15 durum öğe öğe ve sıra dahil eşit. Kapsam:
  - eşitlik ağırlıklı diziler, N/R, W'den kısa düğümler, 200 kb'lik düğüm;
  - 1/7/20/256 kova; k=5…16, W=9…32;
  - 136 parçaya kadar zorlanmış çok parçalı işleme.

  compute-sanitizer memcheck/initcheck/racecheck/synccheck: 0 hata (`runs/gpu-verify/sanitizer-minimizer/`).
- **chr22-384, t1/t4/t20** (`gpu/run_g3_checks.sh`, `runs/gpu-verify/m0…m5`): 15 koşunun hepsinde GAF `41a990ef`.
  - MINSTREAMCHECK OK;
  - MINVERIFY (upstream ile multiset) her kovada OK;
  - MINORDER (GPU = CPU üretici) her kovada OK;
  - IDXVERIFY her kovada OK;
  - kombinasyonlar: GPU üretici + upstream indeks (m3) ve 67 parçalı zorlama (m4) dahil;
  - W05: 4/4 yönlü yol doğrulandı.
- **Tam grafik t20** (`runs/gpu-verify/f2-mingpu-idxgpu-verify`):
  - 7.667.694.946 konumda dizi/eşleme uyuşmazlığı 0;
  - 8.291.210 geçersiz konum (2.700.128 düğüm ayırıcı + 5.591.082 N/IUPAC);
  - MINVERIFY 20/20, MINORDER 20/20, IDXVERIFY 20/20;
  - 2.195.162.877 kayıt;
  - GAF `313830ca`, `compare_gaf --require-exact` etkilenen okuma 0.

  Doğrulama kipinde duvar süresi 430,0 sn ve RSS 68,7 GiB'dir; bunlar zamanlama değildir. Aynı koşuda akış düzeni 1,84 sn, GPU üretimi 5,82 sn sürdü (33 parça, cihaz tepe 6.797 MiB, D2H 17,3 GB / 0,66 sn, ana makinede birleştirme 1,08 sn).
- **M6 notu:** ilk zamanlama denemesi, ölçüm sürerken çalıştırılan bir özet betiği (`compare_gaf`) yüzünden durduruldu ve `runs/gpu-timing-g3-aborted/` altında saklandı. Seri baştan başlatıldı.

### 8.7 M6 zamanlama sonuçları (`runs/gpu-timing-g3/timing_summary.csv`, 36 koşu, 3 tekrar, kipler iç içe)

Kipler:
- `original`: upstream;
- `min-original`: upstream üretici + GPU kova kurulumu (S7 `gpu` kipi);
- `min-cpu`: yeni üretici CPU'da + GPU kova kurulumu;
- `min-gpu`: yeni üretici GPU'da + GPU kova kurulumu.

36/36 GAF `--require-exact` geçti; her yapılandırmada tek özet değeri (tam grafik `313830ca`, chr22 `b633fc54`).

Duvar süresi medyanı (min–maks, sn) ve original'e göre hızlanma:

| Yük | original | min-original | min-cpu | min-gpu |
|---|---|---|---|---|
| full-339 t20 | 346,27 (346,04–346,41) | 191,13 (189,67–191,84) 1,81× | 169,63 (169,28–170,28) 2,04× | 149,23 (149,19–149,31) **2,32×** |
| full-339 t8 | 453,40 (451,95–453,55) | 212,66 (212,56–212,92) 2,13× | 184,39 (184,15–185,87) 2,46× | 159,04 (159,02–159,14) **2,85×** |
| chr22-1536 t20 | 27,43 (27,19–28,09) | 26,44 1,04× | 25,86 1,06× | 25,23 1,09× |

İndeks medyanı (sn):

| Yük | original | min-original | min-cpu | min-gpu |
|---|---|---|---|---|
| full-339 t20 | 221,99 | 66,45 | 45,24 | 25,05 (8,86×) |
| full-339 t8 | 319,17 | 78,89 | 50,07 | 25,37 (12,58×) |

Tepe RSS medyanı (GiB), full t20: original 30,23 · min-original 29,07 · min-cpu 32,61 · min-gpu 27,30.

Kontroller:
- original, arşive göre: full t20 −1,17 %, full t8 +0,87 %, chr22 −0,84 %.
- S7'ye göre: original full t20 348,15 → 346,27; S7 `gpu` 191,55 ile min-original 191,13 aynı yapılandırma.

Ayrıştırma (full t20 duvar):
- min-original → min-cpu: −21,5 sn (yeni üretim kuralı ve veri düzeni);
- min-cpu → min-gpu: −20,4 sn (üretimin GPU'ya taşınması).

Üretim süresi medyanı: min-cpu 27,52 sn, min-gpu 7,63 sn.

min-gpu full t20, üç koşunun GPUMIN satırları (ms):
- akış düzeni 1825–1841 (CPU);
- GPU tarafı 5782–5812 (33 parça, 2.195.162.877 kayıt, cihaz tepe 6.773–6.795 MiB). Dağılımı:
  - count 1081–1085, gen 1196–1198, partition 133, pack 167;
  - alloc 857–891, merge 1079, d2h 658, h2d 452–455, plan 100, free 52.
- D2H 17,29 GB / 0,658 sn = 26,3 GB/s (pinned);
- H2D 4,92 GB / 0,453 sn = 10,9 GB/s, yani pinned D2H hızının altında (M7'de bakılacak).

min-gpu full t20 aşama medyanları:
- grafik kurma 85,20 sn (duvarın %57'si);
- indeks 25,05 sn;
- hizalama 20,49 sn;
- grafik yükleme 18,16 sn.

### 8.8 M7 nsys profili (18 Aralık 2026, `runs/gpu-profile/full339-t20-mingpu`)

Profil ikilisi: `runs/gpu-build-prof-g3`, glibc malloc + NVTX. Kaynak dosyaları `runs/gpu-build-g3` ile SHA-256 olarak aynı. Profil koşusunun GPUMIN değerleri zamanlama serisiyle aynı (toplam 5.789 ms), GAF `--require-exact` etkilenen okuma 0.

İndeks penceresi 25,85 sn. Dağılımı:

| Aralık | sn | Not |
|---|---|---|
| index_node_offsets | 3,76 | CPU |
| min_build_stream | 1,83 | CPU |
| gpu_minimizer_generate | 5,79 | GPU meşgul 3,68 sn (çekirdek 2,58 + memcpy 1,11), boşta 2,11 sn |
| index_bucket_build | 6,12 | GPU kova kurulumu |
| index_frequencies | 7,73 | CPU |

`gpu_minimizer_generate` içi:
- yükleme 0,45 sn (pageable H2D, 11,0 GB/s);
- sayım çekirdeği 1,081 sn;
- ayırma ve planlama ~0,97 sn (GPU boşta);
- 33 parça 3,24 sn, bu sürede GPU 2,15 sn meşgul.

Çekirdekler:
- üretim çekirdeği 33 × ort. 36,2 ms = 1,195 sn;
- radix sort ~0,16 sn;
- paketleme 66 × 2,55 ms = 0,168 sn.

Sayım çekirdeği (1,081 sn) ile üretim çekirdeği (1,195 sn) neredeyse aynı süredeyse, maliyet yazma değil, hash ve pencere minimumu hesabı. Bunu ncu ile doğrulayacağım.

Kalan kazanç fırsatları (üst sınır, ölçüme dayalı):
- parçaları iki stream ile örtüştürmek: ~1 sn boşta birleştirme ve D2H;
- sayım geçişini kaldırmak: 1,08 sn;
- pinned yükleme: ~0,2 sn.

Üretimin tamamı sıfırlansa bile full t20 duvar süresi 149,2 sn'den en fazla 7,6 sn azalır (≈1,05×). Kalan en büyük aşamalar:
- grafik kurma 85,2 sn;
- hizalama 20,5 sn;
- grafik yükleme 18,2 sn;
- index_frequencies 7,7 sn;
- node_offsets 3,8 sn.

### 8.9 M7 ncu sonuçları (18 Aralık 2026, `runs/gpu-profile/ncu-full339-t20-mingpu`)

Ölçüm koşulları:
- ncu 2025.2.1, `--set full`, varsayılan saat kilidi. SM yaklaşık 1,32 GHz'de kilitli olduğundan süreler gerçek koşudakinden uzun; oranlar (% tepe) karşılaştırılabilir.
- Ölçülen 16 çağrı: ilk iki parçanın üretim, radix sort ve paketleme çekirdekleri. İki parçanın değerleri birbirinin aynısı.
- Sayım çekirdeği (1,08 sn) ekran watchdog'u yüzünden ölçülemedi (`runs/gpu-profile/ncu-attempt-watchdog/`). Aynı kodu çalıştırdığı için bulgular ona da uygulanır.

| Çekirdek | Süre (base saat) | SM % | DRAM % | Not |
|---|---|---|---|---|
| minimizerKernel (üretim) | 52,3 ms | 66,0 | 6,8 | ALU hattı %66,1 · IPC 2,26 · issue %56,9 |
| DeviceRadixSortDownsweep | 3,98 ms | 40,9 | **87,5** | 1,22 GB / 3,98 ms ≈ 306 GB/s; kartın teorik bant genişliği 360 GB/s |
| DeviceRadixSortUpsweep | 0,40 ms | 87,6 | 48,6 | L1 %88,7 |
| packRunsKernel (konum) | 2,71 ms | 67,0 | **86,0** | |
| packRunsKernel (anahtar) | 3,61 ms | 73,9 | 63,2 | ALU %73,9 |

Bulgular:
- **Bellek sınırında olanlar:** Radix sort (CUB) ve konum paketleme bellek bant genişliği sınırına yakın (%86–88). Bunlarda kazanç yok.
- **minimizerKernel hesap sınırlı, ama donanım sınırında değil.** DRAM yalnız %6,8 kullanılıyor; yük tamsayı ALU'da (%66). Verimi düşüren üç ölçülmüş neden:
  1. **Iraksama:** komut başına ortalama 16,2/32 aktif iş parçacığı. Her iş parçacığı 4 ardışık konumu işliyor ve minimizer olmayanlarda (%71) `continue` ile ayrılıyor.
  2. **Shared bellek bank çakışması:** 683,8 M wavefront'un 313,5 M'i çakışma (%46). Bunun kaynağı, `threadIdx.x*4 + r` adımlı 64 bit okumaların (sHash, sMin, sValid) 8 yollu çakışması.
  3. **Doluluk:** blok başına 24,5 KB shared bellek, SM başına 4 blok; teorik doluluk %66,7, gerçekleşen %56,1.

  Başlıca bekleme nedenleri (issue başına): wait 2,71, long_scoreboard 1,77, barrier 1,49, short_scoreboard 1,37, math_pipe_throttle 1,22.
- **Bilinen iyileştirmeler (henüz ölçülmedi, hipotez):**
  - konum eşlemesini `r*kBlock + threadIdx.x` yapmak: çakışmasız, birleşik erişim; konum sırası korunur;
  - minimizer adaylarını warp ballot ile sıkıştırıp slot aramasını dolu warp'larla yapmak;
  - kayan pencere minimumu için O(1) blok-min (van Herk/Gil-Werman);
  - sayım geçişini kaldırmak.
- **Üst sınır:** gerçek saatte iki üretim çekirdeğinin toplamı 2,28 sn (nsys: 1,081 + 1,195). Tamamı sıfırlansa bile full t20 duvar süresi 149,2 sn'den en fazla 2,3 sn azalır (%1,5). Kullanıcıya sorulmadan yapılmayacak.

## 9. G4: grafik kurma (Assess, 18 Aralık 2026)

Ölçüm koşusu: `runs/gpu-assess-g4/` (ikili `runs/gpu-build-g4a`, G3 + `patch_graphbuild.py` lap zamanlayıcıları, `GBUILD` satırları), tam grafik t20 min-gpu, 1 koşu.
- Duvar süresi 148,44 sn; M6 medyanı 149,23 sn, yani zamanlayıcıların maliyeti ölçülemeyecek kadar küçük.
- GAF `--require-exact` etkilenen okuma 0.

| Alt aşama | ms | Not |
|---|---|---|
| gg_load_gfa (GfaGraph::LoadFromFile) | 18.886,5 | `load_graph` aşaması; gzip açma + ayrıştırma, tek iş parçacığı |
| gb_breakpoints | 176,8 | |
| **gb_add_nodes** | **77.587,8** | 2.700.128 bigraph düğümü (iki yön birlikte, MINSTREAM), 7,67 G konum ≈ 10,1 ns/konum |
| gb_add_edges | 345,4 | |
| Finalize toplam | 5.028,3 | ön assert'ler 69,0 · RenumberAmbiguousToEnd 298,7 · dinode eşleme 11,2 · componentOrder 187,1 · findChains 1.751,6 · sparsen 257,2 · kenar değiştirme 464,9 · son assert'ler 1.988,6 |
| gg_build_from_gfa | 83.161,0 | `build_graph` aşaması 83,23 sn duvar, 83,22 sn CPU, yani tek iş parçacığı |
| GfaGraph serbest bırakma | ≈ 65 | gg_get_graph_total 102.112,7 − load − build |

Upstream makefile `-DNDEBUG` kullanmıyor, assert'ler ölçülen ikilide açık. Finalize içindeki assert döngüleri toplam ~2,06 sn tutuyor; derleme bayrağına dokunulmayacak.

`gb_add_nodes` içinde her bigraph düğümü için:
- ad dizgisi kopyalanıyor;
- kırılma noktaları kopyalanıp sıralanıyor;
- ters yön için `DNAString::reverseComplement()` çalışıyor (tüm dizi yeniden kuruluyor);
- her 64 bazlık dinode için `DNAString::substr` karakter karakter `std::string` üretiyor;
- belirsizlik taraması karakter başına `switch` ile yapılıyor;
- `AddNormalDinode` her karakteri `switch` ile tekrar 2 bite çeviriyor.

İş baz başına tekrarlanan dönüşüm ve tek iş parçacığında çalışıyor.

Gözlemler:
- DNAString'in 2 bitlik blokları ve NodeChunkSequence aynı kodlamayı (A0 C1 G2 T3) aynı yönde (LSB'den başlayarak) kullanıyor. Fark yalnız blok başına baz sayısı: 31 bit çifti + işaret bitine karşı 32 baz/64 bit.
  - Dönüşüm sözcük düzeyinde kaydırmayla yapılabilir.
  - Ters tümleyen 2 bitlik grupları ters çevirip XOR 3 ile yapılabilir.
  - 4 bitlik (belirsiz baz içeren) bloklar nadir; karakter yolu onlar için kalır.
- Düğümler birbirinden bağımsız. Sıralı numaralar (nodeSequences, ambiguousNodeSequences ve ara düğüm indeksleri) iki geçişle verilebilir: düğüm başına sayım, önek toplamı, paralel doldurma. Sonuç upstream ile birebir aynı olur.
- Çıktı ~7,67 G baz × 2 bit ≈ 1,9 GB. İş bellek hareketi ve bit kaydırma. GPU'ya taşımak H2D/D2H aktarımı ekler; ara düğüm ve kenar listeleri (vector<vector>) CPU'da kalmak zorunda.

### 9.1 G4 CPU hızlı yolu (`src/GaGraphBuild.h`, `GA_GRAPHBUILD_MODE=cpu`)

- Düğüm ekleme döngüsü iki geçişe ayrıldı:
  1. Her bigraph düğümü için ara düğüm, normal ve belirsiz dinode sayıları paralel sayılır.
  2. Önek toplamlarıyla upstream'in sıralı numaraları aynen verilir.
  3. Vektörler bir kez büyütülür, doldurma paralel yapılır. İş parçacığı başına 256 düğümlük atomik partiler kullanılır.
- Yalnız 2 bitlik bloklardan oluşan düğümler karakter karakter çözülmez:
  - DNAString'in 31 bazlık blokları sözcük düzeyinde kaydırmayla 32 baz/sözcük düzenine taşınır.
  - Ters tümleyen sözcük başına bit çifti ters çevirme ve tümleme ile yapılır.
- Belirsiz baz içeren düğümlerde upstream `reverseComplement()` (W↔S tuhaflığı dahil) ve karakter yolu kullanılır.
- Upstream'in aralıklar arası kenarı önceki aralığın ilk ara düğümünden çekme davranışı korunur.
- `GA_GRAPHBUILD_VERIFY=1` upstream döngüsüyle ayrı bir referans grafik kurar. Düğüm ekleme ve `Finalize` sonrasında tüm üyeleri karşılaştırır ve `GBUILDVERIFY` satırını yazar.

### 9.2 Doğrulama (bağımsız agent, ikili `runs/gpu-build-g4b`, sha256 bf2dec43…d525, `runs/gpu-verify/g4-review/`)

- chr22: iki aşama OK; GAF 13.099/13.099 tam eşit.
- Tam grafik: `GBUILDVERIFY stage=nodes result=OK bigraph_nodes=2700128 intermediates=2700136 normal_dinodes=121229790 ambiguous_dinodes=87366`; finalize OK; GAF 2.647/2.647 tam eşit.
- 12 sentetik grafik: tüm IUPAC harfleri, küçük harf, 64 baz sınırında belirsizlik, örtüşmeli kenarlar. 72 doğrulama satırı OK, 48 GAF karşılaştırması tam eşit; 1 ve 20 iş parçacığında aynı sonuç.
- Bağımsız C++ test düzeneği: 820 karşılaştırma, 0 fark.
- Kontrolün hatayı gerçekten yakaladığını görmek için koda bilerek 8 hata eklendi; 8'i de yakalandı.
- Hata olmayan riskler:
  - işçi iş parçacığında istisna `std::terminate` ile sonlanır;
  - 4 bitlik düğümler iki kez çözülür;
  - doğrulama FAIL'i çıkış koduna yansımaz. `run_gpu.py`, `--graphbuild-verify` ile 2 OK satırı ister.

### 9.3 G4 zamanlama serisi (`runs/gpu-timing-g4/`, 27 koşu, 3 tekrar, kipler iç içe; ham dosyalardan bağımsız agent doğruladı)

Duvar süresi medyanı (sn):

| Yük | original | min-gpu | g4-cpu | g4-cpu / original | g4-cpu / min-gpu |
|---|---|---|---|---|---|
| full-339 t20 | 345,38 | 145,97 | **71,01** | 4,86× | 2,06× |
| full-339 t8 | 450,63 | 155,64 | **80,47** | 5,60× | 1,93× |
| chr22-1536 t20 | 28,04 | 26,17 | 23,64 | 1,19× | 1,11× |

- build_graph aşaması full t20'de 81,46 → 6,49 sn.
  - gb_add_nodes koşu başına 75,53–75,96 → 0,789–0,798 sn.
  - GBUILDFAST: count ~55, size ~523, fill ~197 ms. Vektör büyütme (`size`) en büyük parça.
- Duvar farkı 74,95 sn, kurma farkı 74,97 sn. İndeks (25,20 sn) ve hizalama (20,77 / 20,81 sn) değişmedi.
- Tepe RSS min-gpu ile g4-cpu'da aynı: 27,26 GiB (t20), 27,37–27,38 GiB (t8).
- 27/27 GAF `--require-exact`.
- original kontrolü arşivden +%1,35 (chr22), +%0,26 (full t8), −%1,42 (full t20) sapıyor.
- g4-cpu full t20 aralığı 70,95–71,21 sn.

g4-cpu'da full t20'de kalan süre:

| Kalem | Süre |
|---|---|
| İndeks | 25,2 sn |
| Hizalama | 20,8 sn |
| gg_load_gfa | 18,2 sn |
| Finalize | 5,09 sn (assert_post 2,07; find_chains 1,73) |
| gb_add_nodes | 0,79 sn |

Bu yüzden düğüm eklemenin GPU sürümü en fazla ~0,8 sn kazandırabilir (üst sınır). Sıradaki aday grafik yükleme.

## 10. G5: GFA yükleme (Assess ve tasarım, 18 Aralık 2026)

### 10.1 Assess (`gpu/test/gfaload/load_assess`, upstream `GfaGraph.o` ve `DNAString.o` nesneleriyle bağlandı, ölçülen ikiliyle aynı nesneler)

Tam grafik: `hprc-v2.0-mc-chm13.sv.gfa.gz`, 897 MB sıkıştırılmış, 4.027.036.900 bayt açılmış. İçinde 1.350.064 S satırı (3.833.847.473 baz) ve 1.987.038 L satırı var. Tek gzip üyesi, BGZF değil.

| Ölçüm | Süre | Not |
|---|---|---|
| Upstream `LoadFromFile(.gz)` | 18,64 / 18,58 sn | gg_load_gfa ile uyumlu (18,2 sn) |
| Upstream `LoadFromFile(.gfa)`, /dev/shm | 11,46 / 11,44 sn | açma yok, yalnız ayrıştırma ve kodlama |
| Yalnız zlib açma (zstr, 1 MiB okuma) | 7,61 / 7,59 / 7,62 sn | |
| Yalnız `getline` (açılmış dosya) | 0,65 / 0,63 / 0,64 sn | satır bölme ucuz |
| GNU `zcat` | 13,79 sn | |
| ISA-L `igzip -dc` | 3,07 / 3,04 sn (kullanıcı 2,23 sn) | |

Bulgular:
- Yüklemenin ~7,6 sn'si zlib ile açma.
- ~10,8 sn'si satır başına stringstream ve `DNAString` kodlaması; ikisi de tek iş parçacığında.
- Düğümler birbirinden bağımsız, ama ad → kimlik ataması ve kenar sırası dosya sırasına bağlı.
- Tek üyeli gzip akışı doğası gereği seri açılır. ISA-L bilinen en hızlı tek akış açıcı.

### 10.2 Tasarım (`src/GaGfaLoad.h`, `patch_gfaload.py`, `GA_GFALOAD_MODE=fast`)

- **Üretici iş parçacığı:** ISA-L `isal_inflate` ile 64 MiB'lık, satır sınırında kesilen parçalar üretir.
  - Parça tamponları havuzdan yeniden kullanılır. Bu, ilk dokunuş sayfa hatasını önler: açma 3,59 sn'den 2,75 sn'ye indi.
  - Ardışık gzip üyeleri desteklenir, zstr gibi.
- **Ana iş parçacığı:** satırları dosya sırasıyla yürür.
  - Ad → kimlik ataması için upstream'in `getNameId` fonksiyonunu doğrudan çağırır.
  - L satırı kodu birebir kopyadır.
  - Hata sırası korunur: önceki satırın kodlama hatası önce atılır.
- **Kodlayıcılar (iş parçacığı sayısı − 2):** S dizilerini upstream `DNAString::operator=` ile kodlar. Sonuçlar dosya sırasıyla `result.nodes`'a taşınır, aynı ada ait sonraki S satırı kazanır.
- **Son kontroller, sıralama ve tekilleştirme:** upstream kodunun birebir kopyası.
- **Yedek yol:** zlib sarmalı `.gz` dosyası ve açılamayan dosya upstream yükleyicisine gider.
- **Doğrulama:** `GA_GFALOAD_VERIFY=1` upstream ile tüm alanları karşılaştırır ve `GFALOADVERIFY` satırını yazar.
- **Bağımlılık:** ISA-L 2.30.0 `third_party/` altında. Conda paket önbelleğinden kopyalandı; SHA-256 değerleri paket manifestiyle aynı.

Harness ölçümü (tam grafik, 3 tekrar): toplam 4,17–4,22 sn, tepe RSS 2,41 GB (upstream 1,85 GB).

| Kalem | Süre |
|---|---|
| Açma (üretici) | 2,75 sn |
| Ana iş parçacığı | 1,76 sn (açmayla eş zamanlı) |
| Son işlemler | 0,47 sn |

Derlenmiş ikilide doğrulama koşusu `runs/gpu-verify/g5-selfcheck-full`:
- GFALOADVERIFY OK;
- GBUILDVERIFY OK ×2;
- GAF `--require-exact` etkilenen okuma 0.

## 11. G6: indeksteki iki seri CPU adımı (18 Aralık 2026)

Kaynak: nsys M7 (`runs/gpu-profile/full339-t20-mingpu`); index_node_offsets 3,76 sn, index_frequencies 7,73 sn, ikisi de tek iş parçacığı.

- **node_offsets (`initMinimizers`):**
  - Upstream 121 M dinode için iki `operator[]` ile bir `unordered_map` dolduruyor.
  - Hızlı yolda maksimum değerler paralel hesaplanıyor (atomik maksimum) ve aynı anahtar/değer çiftleri haritaya ekleniyor.
  - Haritanın tek kullanımı arama: GaMinimizer.h'de `find`/`at`, upstream iş parçacığı kodunda `.at`. Ekleme sırası bu yüzden önemsiz.
- **frequencies (`initMaxCount`):**
  - Upstream 288 M sayıyı sıralayıp tek bir öğe okuyor.
  - Aynı sıra istatistiği paralel histogramla (<65536) ve kalan büyük değerlerde `nth_element` ile hesaplanıyor.
  - Bu bir CPU algoritma iyileştirmesi, GPU işi değil.
- **Doğrulama:** `GA_INDEXEXTRA_VERIFY=1` upstream kodunu da koşturup karşılaştırır ve `INDEXEXTRAVERIFY` satırını yazar.

Doğrulama koşusu `runs/gpu-verify/g6-selfcheck-full` (tam grafik, t20, bütün doğrulamalar açık):

| Adım | Hızlı yol | Upstream (aynı koşuda) | Sonuç |
|---|---|---|---|
| node_offsets | 205,1 ms | 3.478,8 ms | OK, 2.700.128 anahtar |
| frequencies | 109,4 ms | 8.179,3 ms | OK, max_count = 298 |

- GAF `--require-exact` etkilenen okuma 0.
- Gerçek veride bütün node_offsets değerleri 0 (nonzero=0). Sıfırdan farklı değer yolu yalnız sentetik testte sınanabilir.

### 11.1 Bağımsız inceleme (G5 + G6, `runs/gpu-verify/g5g6-review/`)

Geçerli girdide iki bileşen de upstream ile aynı sonucu veriyor:
- **G5:**
  - 60 uç durum × 3 iş parçacığı ayarı;
  - 24 büyük dosya (200 MiB çok satırlı, 100 MiB tek satır);
  - tam grafik özeti aynı.
- **G6:**
  - sentetik grafiklerde node_offsets değerleri sıfırdan farklı (nonzero 687–70.008); 1–64 iş parçacığıyla OK;
  - gerçek ikiliyle 48 koşu: INDEXEXTRAVERIFY OK, GAF upstream CPU ikilisiyle `--require-exact` 48/48;
  - `maxCount` birim testi 132/132, 68'i ≥65536 dalında.
- **Mutasyon testi:** G5 7/7 ve G6 7/7 yakalandı.

Bulunan ve düzeltilen hata (yalnız bozuk girdide):
- Geçersiz karakterli bir S satırından sonra, aynı 64 MiB'lık parçada ana iş parçacığında hata veren bir satır varsa hızlı yol ikinci hatayı fırlatıyordu.
- Düzeltme: parça döngüsünde hata olursa o parçanın bekleyen dizileri hemen kodlanır ve önceki satırın hatası kazanır.
- Düzeltilmiş ikili `runs/gpu-build-g6b`; zamanlama bu ikiliyle yapılır.

Belgelenen davranış farkları (yalnız bozuk girdide, upstream ile aynı değil):
- **Kesik gzip:** upstream (zstr) kesilmiş dosyayı sessizce kısmi grafik olarak yüklüyor. Hızlı yol `truncated gzip input` hatasıyla duruyor.
- **assert hatası:** upstream `GfaGraph.o` glibc `assert` ile abort ediyor, hızlı yol `ThreadReadAssertion` ile duruyor. Çıkış kodu aynı (134), mesaj farklı.
- **Bozuk CRC, sonda çöp veri:** iki yol da hata veriyor, mesajlar farklı.
- **gzip üyesinden sonra zlib akışı:** upstream yüklüyor, hızlı yol hata veriyor.

İş parçacığı sayısı `-t`'den değil CPU affinity maskesinden alınıyor (G4 ile aynı). Ölçümlerde `taskset` maskesi kullanıldığı için t8 koşuları 8 CPU ile çalışır.

## 12. G7: GPU bellek yönetimi ve aktarım örtüşmesi (18 Aralık 2026)

### 12.1 Assess (nsys, `runs/gpu-profile/full339-t20-g6b`, profil ikilisi `gpu-build-prof-g6b`, GAF tam eşit)

İndeks penceresi 15,09 sn; M7'de 25,85 sn idi.

| Aralık | Kilit içi süre | GPU meşgul | GPU boşta |
|---|---|---|---|
| Kova kurulumu (`gpu_process_bucket`, 20 kova, seri) | 5,79 sn | 3,91 sn | 1,88 sn |
| Minimizer üretimi (`gpu_minimizer_generate`) | 5,83 sn | 3,71 sn | 2,12 sn |
| Üretimin parça döngüsü (`gpu_min_chunk`, 33 parça) | 3,26 sn | 2,16 sn | 1,10 sn |

**Kova kurulumu, kilit içindeki API süreleri:**
- `cudaFree` 0,575 sn;
- `cudaMemGetInfo` 0,542 sn (çağrı başına 8,5 ms, başka iş parçacıklarının `cudaHostRegister` çağrılarıyla sürücü kilidinde bekliyor);
- `cudaMalloc` 0,303 sn.

**Aktarım hızları:**
- startPos/kmerCheck sonuçları sayfalanabilir ve yeni ayrılmış belleğe iniyor: 2,32 GB, 3,7 GB/s.
- Pinned (kayıtlı) aktarımlar: H2D 18,9 GB/s, D2H 26,1 GB/s.

**Minimizer üretimi:**
- Parça başına indirme ve CPU birleştirmesi sırasında GPU boşta kalıyor.
- Sayım ile ilk parça arasında ~0,97 sn ana bellek ayırma ve planlama var.

### 12.2 Tasarım (CUDA Best Practices: bellek yönetimi, pinned bellek, stream ile örtüşme)

- **Minimizer üretimi (`GpuMinimizer.cu`, `GA_GPUMIN_PIPELINE=overlap`, varsayılan; `sync` G3 döngüsü):**
  - Paketlenmiş çıktı ve pinned staging çift tamponlu.
  - D2H ayrı bir non-blocking stream'de; sıralama event'lerle sağlanıyor (packDone/copyDone).
  - Birleştirme ayrı bir iş parçacığında, parça sırasıyla yapılıyor.
  - Hedef dizilerin ayrılması da birleştirme iş parçacığına taşındı ve ilk parçalarla örtüşüyor.
  - Çıktı baytları değişmiyor.
- **Kova kurulumu (`GpuIndex.cu`, `GA_GPUIDX_CACHE=1`, varsayılan; `0` eski davranış):**
  - **Cihaz blok önbelleği:** kovalar arasında yeniden kullanılıyor. Best fit, yalnız ≤ 2×istek + 1 MiB olan bloklar arasında yapılıyor. Kaçırmada istekten küçük boş bloklar serbest bırakılıyor. Boşta tutulan toplam, en yüksek canlı kullanımı geçemiyor. Son kovadan sonra hepsi serbest bırakılıyor.
  - **Cihaz kullanım istatistiği:** `cudaMemGetInfo` yerine ayırıcı sayaçlarından hesaplanıyor. Kova başına tek `cudaMemGetInfo` kaldı (kapasite planı).
  - **Küçük sonuçlar:** startPos/kmerCheck 2 yuvalı pinned havuza iniyor. Sink dizilerine kopyalama GPU kilidi bırakıldıktan sonra yapılıyor.

### 12.3 Doğrulama

**Kendi koşularım:**
- chr22, bütün doğrulamalar açık: 1, 9 ve 67 parçalı denemeler ile `--max-records 1000003` (çok batch'li yol).
  - MINVERIFY/MINORDER 20/20, IDXVERIFY 20/20.
  - GAF tam eşit.
- Tam grafik, bütün doğrulamalar açık: 66 OK, 0 FAIL, GAF tam eşit (`runs/gpu-verify/g7-selfcheck-full`, `g7b-selfcheck-full`).

**Bağımsız inceleme (`runs/gpu-verify/g7-review/`):**
- Birim testleri: overlap/sync ve önbellek 1/0 PASSED.
- compute-sanitizer memcheck, initcheck, synccheck, racecheck: 0 hata, 0 bayt sızıntı.
  - initcheck temiz; yani hiçbir çekirdek sıfırlanmış belleğe güvenmiyor.
- Önbellek blokları ve pinned yuvalar çöple dolduruldu, gecikme eklendi; sonuç değişmedi.
- 4 mutantın hepsi yakalandı:
  - pack öncesi `copyDone` beklemesi kaldırılınca;
  - birleştirme beklemesi kaldırılınca;
  - `packDone` beklemesi kaldırılınca;
  - pinned yuva erken bırakılınca.
- Tam grafik, zehirli ikili: GAF tam eşit.

**İnceleme bulgusu ve düzeltmesi:**
- İlk sürümde (`gpu-build-g7`) önbellek VRAM'i 11,6 GB'a kadar dolduruyordu; ekranı da süren kartta OOM ve çökme riski vardı.
- Sınırlı sürüm `gpu-build-g7b`: tam grafikte tepe 4.879 MiB (g6b 4.832 MiB). Yeniden incelendi: hata yok.

**Notlar:**
- `device_used_peak_mib` artık ayırıcı sayaçlarından geliyor.
- Overlap kipinde `gen/partition/pack_ms` yalnız başlatma süresi, `d2h_ms` ana iş parçacığının birleştirmeyi bekleme süresi. GPU süreleri için nsys kullanılmalı.

## 13. G8: otonom doğruluk, bellek ve çekirdek çalışması (18–19 Aralık 2026, sürüyor)

Kullanıcının "otonom CUDA optimizasyonu, hata düzeltme ve final doğrulama" talimatıyla yürütülüyor. Kaynak anlık görüntüsü (başlangıç): `runs/source-snapshots/gpu-g7b-baseline.tar.gz` (sha256 6383aedec9b3…). Son ölçülen ikili hâlâ `gpu-build-g7b`; G8 ikilileri henüz zamanlama serisine girmedi.

| İkili | sha256 (ilk 16) | İçerik |
|---|---|---|
| `gpu-build-g8a` | 74ae3e2829792e49 | A aşaması (doğruluk) |
| `gpu-build-g8d` | f83ab2bf8e7c7904 | + D aşaması (striped/bitmap çekirdek) |
| `gpu-build-g8e` | 971821f139e50972 | + `GA_GPUMIN_DEST` |
| `gpu-build-g8f` | 1fa7cb66d42e7e3e | + `GA_GPUIDX_UPLOAD` |
| `gpu-build-g8g` | 0855a2780d66c1fc | + bağımsız inceleme düzeltmeleri (güncel aday) |
| `gpu-build-prof-g8e` | ce05271ae21dca25 | profil ikilisi (glibc malloc + NVTX), g8e kaynakları |

`build_gpu.sh` artık bütün nesneleri kaynaktan derliyor (önceden AlignerMain.o ve vg.pb.o bağlantıyla alınıyordu). Her derleme dizininde `BUILDINFO.txt`, `scripts/`, `patched-src.tar.gz` ve `SHA256SUMS` var (F6).

### 13.1 A: doğruluk düzeltmeleri (g8a)
- DeviceCache yalnız GPU kilidi altında kullanılıyor (A1); kova başına sayaçlar kilit altında okunuyor (`BucketAccounting`).
- Boş kova: upstream `startPos.width(log2(0)+1)` tanımsız davranış; gcc 14.1 -O3 ile 64 veriyor, `startPosWidthFor(0)=64` aynısını açıkça yapıyor (A2). `DeviceArena` RAII; `init()`/`finish()` yaşam döngüsü, bitişte `live_bytes_after_finish` 0 olmalı.
- MPHF: `rank >= unique` yazılmıyor, hata bayrağı (1, 2); scatter çekirdeği aralık dışı (4), tekrar (8, atomicCAS), sıfır sayım (16) işaretliyor; bayrak yerleştirmeden önce okunuyor (A4).
- OOM: tek parti ayrılamazsa yarı kapasiteyle çok partili yol, sonra CPU (`GPUIDX fallback reason=…`, `GAINDEX … fallback=cpu_group`). Minimizer: desteklenmeyen parametre/boş akış/OOM'da `generate()` false döner, CPU üretici çalışır (`MINGEN fallback=cpu`) (A5, B3). Test kancaları `GA_GPUIDX_FAULT_OOM`, `GA_GPUMIN_FAULT_OOM`.
- `cudaHostRegister` hataları sınıflandırıldı (A6). `run_gpu.py` herhangi bir fallback/degraded satırında, özet satırı yoksa ya da sızıntıda hata verir (`--allow-fallback` hariç).
- B4: `segment → segmentScanned` D2D kopyası yerine yerinde `InclusiveScan` (CUB 2.8.2 belgeliyor).
- F3: CUDA olaylarıyla cihaz süreleri (`event_h2d/kernel/d2h_ms`, minimizerde `gpu_busy_ms`, `copy_compute_overlap_ms`); F2: süreç VRAM tepesi (`process_live/reserved_peak_mib`) ayrı.

Doğrulama: birim testleri PASSED; compute-sanitizer 4 araç × 2 test 0 hata, 0 bayt sızıntı (`runs/gpu-verify/g8a-sanitizer/`); chr22 4 senaryo GAF tam eşit (`g8a-chr22`).

### 13.2 D: minimizer çekirdeği (g8d, `GA_GPUMIN_KERNEL=g7|striped|bitmap`, varsayılan bitmap)
- striped: konumlar `r*kBlock+threadIdx.x` düzeninde (shared bank çakışması yok); sıra, warp ballot sözcükleri (`r*kWarps+warp = local/32`) ve warp içi shuffle prefix ile korunuyor. Kayıt dizileri yazmaçta: ptxas yerel bellek 48 bayt → 0 (D1–D3).
- bitmap: sayım geçişi aday bit haritasını da yazıyor; yayım geçişi yalnız işaretli konumların k-mer ve slotunu okuyor (D4). k=15, w=20 derleme zamanı örnekleri (D7).
- Tam grafik t20, 2 tekrar, iç içe (`runs/gpu-assess-g8d/`), bağımsız agent doğruladı:

| Çekirdek | event_gen_ms | event_count_ms | gpu_busy_ms | süreç VRAM tepesi |
|---|---|---|---|---|
| g7 | 1242,8–1248,6 | 1105,6–1110,6 | 3520,6–3566,5 | 6882,8 MiB |
| striped | 694,0–696,7 | 597,7–599,4 | 3010,6–3012,3 | 6882,8 MiB |
| bitmap | 266,6–270,6 | 603,0–604,4 | 2977,8–2990,5 | 7797,2 MiB |

  Wall 46,6–48,7 sn, ama istemsiz bağlam değişimi 74–109 bin (temiz 24–35 bin): uçtan uca etki bu seriden iddia edilmiyor.
- Doğrulama: birim testi 3 çekirdekte 31/31; sanitizer 4 araç × striped/bitmap 0 hata (`g8d-sanitizer-minimizer`); chr22 7 senaryo GAF tam eşit (`g8d-chr22`); tam grafik bütün doğrulamalar açık: MINORDER/MINVERIFY/IDXVERIFY 20/20, 0 FAIL, GAF 2647/2647 tam eşit, `live_bytes_after_finish=0` (`g8d-allverify-full`).

### 13.3 Bağımsız inceleme (`runs/gpu-verify/g8-review/REVIEW.md`)
Ölçülen yolda doğruluk hatası yok. Mutasyonlar (ballot indeksi, prefix, lane maskesi, halo, yerinde scan, CAS/rank/aralık korumaları enjekte bozulmayla, run_gpu fallback denetimi) yakalandı. Bulgular ve düzeltmeler (g8g):
1. (orta) Yayım geçişi sayım geçişiyle uyuşmazsa host dizisi son kontrolden önce taşabiliyordu → her parçada `issued + chunkCounts <= counts` ve parça toplamı kontrolü; inceleyicinin `bitmap_read_index` mutantı artık "passes disagree" ile temiz abort.
2. `static_assert` (kTile = kPer·kBlock, kBlock % 32 = 0, kWords = 32).
3. OOM testi bitmap'te 9. ayırmayı hedefliyor, `retries > 0` ve bitmap→striped düşüşü (`kernel=1`) test ediliyor.
4. Fallback sonrası `MINGEN mode=gpu_fallback_cpu`.
5. `run_gpu.py`: `GPUIDX summary` satırı yoksa hata.
6. Sessiz düşüşler loglanıyor ve fallback gibi reddediliyor: `GPUIDX degraded reason=full_pipeline_does_not_fit`, `GPUMIN degraded reason=bitmap_does_not_fit`.
- İnceleyicinin "`resident.ok = true` ölü kod" notu yanlış: `alloc()` başarısızlıkta `ok=false` yapıyor, satır gerekli ve korundu.

### 13.4 B/C: bellek ve aktarım (g8e–g8g)
- PCIe (`runs/gpu-profile/pcie-bw/`, 700 MiB, 32 MiB parça): pinned H2D 24,35 / D2H 26,22 GB/s; pageable 10,36 / 9,78 GB/s; hostRegister 33,2 ms.
- Hedef bellek seçenekleri (`gpu/test/hostreg`, `runs/gpu-profile/hostreg/hostreg_4g_t20.txt`, 4,29 GB, 20 iş parçacığı, 2 tekrar):
  - pinned tampondan dokunulmamış hedefe birleştirme 330–336 ms (12,8–13,0 GB/s);
  - dokunulmamış belleği kaydetme 648–665 ms (doğrudan D2H yolu daha yavaş);
  - THP önerili hedefe birleştirme 8,2–8,6 GB/s (daha yavaş).
- `GA_GPUMIN_DEST=zero|assign|thp` (varsayılan assign): hedef diziler sıfırlanmıyor; run'ın ilk sözcüğü sözcük sınırındaysa atanıyor, değilse aynı kovanın önceki parçasının tam yazılmış sözcüğüne OR'lanıyor. Birim testi hedefi 0xA5 çöpüyle dolduruyor ve son kayıttan sonraki bitlerin sıfır olduğunu da kontrol ediyor; "her zaman OR" mutantı 18 FAIL ile yakalandı.
- `GA_GPUIDX_UPLOAD=overlap|sync` (varsayılan overlap): tek partili kovada paketli veri non-blocking kopya stream'iyle doğrudan keysB/valuesB'ye parça parça yükleniyor, açma çekirdeği parçanın olayını bekliyor; parça başına host senkronu ve staging tamponları kalktı. Sanitizer 4 araç 0 hata (`g8f-sanitizer-index`).
- chr22 (g8g, `runs/gpu-verify/g8g-chr22/summary.txt`): 9 senaryo (allverify, multichunk-multibatch, upload-sync, dest-zero, dest-assign-sync, sync-nocache, group, kernel-g7, kernel-striped) `run_rc=0`, GAF tam eşit, 66 OK / 0 FAIL.
- B6 (hesap, ölçüm değil): 2,195 milyar kayıt × 8 B = 17,6 GB, 12 GB VRAM'e sığmıyor; minimizer→host→indeks gidiş-dönüşünü kaldırmak için kova grubu başına yeniden yayım gerekir (her geçiş ~0,27 sn). Uygulanmadı.

### 13.5 F: ölçüm düzeltmeleri
- F1: G2'nin taşıdığı üç aşamanın (sort_unique, bbhash, positions) aralık birleşimi 159,85 sn / %47,51 / tavan 1,905× (eski 182,02 sn / %54,1 / 2,18× örtüşmeyi iki kez sayıyordu). t8: 240,67 sn / %54,41 / 2,194×; t12: 198,31 sn / %51,67 / 2,069×. `analysis_amdahl_union.py`, `runs/analysis-f1-amdahl/amdahl_union.txt`.
- F4: 121 CPU zamanlama koşusu (120 trials.csv satırı + 1 GNU time) + 6 A0 = 127.

### 13.6 g8g–g8l: doğrulama, zamanlama ve yeni CPU adımları (19 Aralık 2026)

Bütün tam grafik doğrulamaları: full-339 t20, bütün VERIFY açık, `runs/gpu-verify/<ikili>-allverify-full/`. Hepsinde 66 OK / 0 FAIL, fallback yok, GAF `--require-exact` rc=0 (`cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf` referans). İkililer: g8g, g8i, g8k, g8l, g8l-native. chr22 kontrolleri (`run_g8_checks.sh`) g8i/g8j/g8j-native/g8k/g8l/g8l-native için hepsi tam eşit.

Zamanlama değerlendirmeleri (full-339 t20, doğrulama kapalı, iç içe, 3 tekrar, makinede TeamViewer/VS Code açık: istemsiz bağlam değişimi 86–110 bin; sonuçlar *karşılaştırma* içindir, son matris ayrıca koşulacak):

| Seri | Karşılaştırma | Wall medyan (sn) | Ana fark |
|---|---|---|---|
| `gpu-assess-g8g` | g7b-ref / zero-sync / assign-sync / assign-overlap | 46,28 / 45,76 / 45,19 / 45,06 | DEST=assign MINGEN −0,79 sn (alloc 958–998 → 8–9 ms); UPLOAD=overlap kazanç yok (olay H2D 807–853 → 960–977 ms) → varsayılan **sync** (g8h) |
| `gpu-assess-g8i` | g8h / g8i p0 / p2 / p4 | 45,45 / 45,20 / 45,09 / 45,25 | scatter CAS kaldırıldı (nsys g8h'de scatterCounts 354 ms, g6b 217 ms); PREPARE_SLOTS=2 ilk kova hazır 473 → 155 ms → varsayılan 2 (g8j) |
| `gpu-assess-g8j` | g8j / g8j-native | 44,61 / 44,10 | native hizalama 22,06 → 21,19 sn, ama fin_asserts_post 2,09 → 2,46 sn |
| `gpu-assess-g8l` | g8j / g8l zero=serial / g8l | 44,81 / 42,76 / **41,79** | paralel Finalize kontrolleri: fin_asserts_post ~2.110 → ~211 ms, build 6,82 → 4,92 sn; paralel akış sıfırlama: MINSTREAM build_ms ~1.916 → ~1.052 ms, indeks 10,92 → 10,10 sn |
| `gpu-assess-g8l-native` | g8l / g8l-native | 41,90 / 41,31 | hizalama 21,98 → 21,34 sn (−0,64); GAF 3/3 tam eşit |

Yeni adımlar:
- **g8k, Finalize sonu kontrolleri paralel** (`GaGraphBuild::parallelPostAsserts`, yalnız `GA_GRAPHBUILD_MODE=cpu`). Upstream'in aynı assert ifadeleri, durum salt okunur, dinamik bloklarla. Upstream derlemesinde assert'ler açık (NDEBUG yok), kaldırılmadı, paralelleştirildi. Mutant (bir assert'in üst yarıda başarısız olması) cpu kipinde abort rc=134 ile yakalandı, original kipte upstream bloğu çalıştığı için rc=0.
- **g8l, minimizer akış dizilerinin paralel sıfırlanması** (`GA_MINSTREAM_ZERO=parallel|serial`, varsayılan parallel). 4,92 GB dizi `assign` yerine başlatmasız ayırma + 1 MiB bloklarla paralel `memset`. MINSTREAM satırında `zero_ms` (tam grafik 255,7 ms). MINSTREAMCHECK tam grafikte 7,67 milyar konumda 0 uyumsuzluk.
- **`-march=native -ffp-contract=off`** (`GA_CXX_EXTRA`, `build_gpu.sh`): g8j-native ve g8l-native aynı kaynaklar (`same_sources`). GAF tam eşit, hizalamada ~0,65–0,85 sn kazanç. İkili bu makineye bağlı olduğundan ana ikili taşınabilir derleme kalır; native ayrı kip olarak raporlanır.

nsys (`runs/gpu-profile/full339-t20-g8h`, prof-g8h): indeks penceresi 11,48 sn; kova penceresi 4,42 sn, GPU meşgul 3,39 sn (çekirdek 2,115 + memcpy 1,233 + memset 0,042); ilk kova 607 ms (meşgul 138 ms); D2H pinned 28,4 GB @ 13,9 GB/s, H2D 17,29 GB @ 23,0 GB/s. Bu profilde Finalize kontrolleri (2,1 sn) ve akış kurulumu (1,89 sn) tek iş parçacıklı görünüyordu, g8k/g8l bu ikisini hedefledi.

**Bağımsız inceleme g8h–g8l** (`runs/gpu-verify/g8hl-review/REVIEW.md`): yüksek/orta önemde doğruluk hatası yok; bütün tam grafik/chr22/assess sayıları ham dosyalardan yeniden hesaplanıp eşleşti (36/36 assess koşusunda GAF tam eşit). Orta: ortam gürültüsü (istemsiz bağlam değişimi 85–110 bin; mutlak duvarlar son değil). Düşük bulgular ve g8n'deki karşılığı:
- L1 sıfırlama atlanırsa sıfır sayfa yüzünden yakalanmıyor → `run_g8_checks.sh junk-alloc` (jemalloc `MALLOC_CONF=junk:alloc`), g8n'de geçti;
- L2 PREPARE_SLOTS sayı değilse sessizce 0 → artık abort + `GAINDEX prepare_slots=N` satırı (negatif test rc=134);
- L3 semafor RAII değil → `PrepareSlotGuard`;
- L4 eski yorumlar düzeltildi;
- L5 (özet kontrolü yalnız G8 ikilisinde), L6 (2 ile 4 farkı 3 tekrarla ayrışmıyor), L7 (medyan aralıkları örtüşüyor), L8 (native ikili taşınabilir değil, fin_asserts_post native'de yavaş) belgelendi.
- Mutasyonlar: poke_seq/poke_invalid/poke_slotStart, iki assert mutantı, yinelenen sıra hepsi yakalandı.

**g8m/g8n, paralel `findChains`** (`GaGraphBuild::findChains`, `GA_GRAPHBUILD_MODE=cpu`): chainTips/chainCycles upstream; her düğüm için findBubble + chainBubble gezisi salt okunur olduğundan paralel hesaplanıp birleştirmeler upstream sırasıyla seri uygulanıyor; union-find aynı (rank + tam yol sıkıştırma, yığın ayırmasız); chainApproxPos zincirler bağımsız olduğundan zincir başına paralel. `GA_GRAPHBUILD_VERIFY=1` artık referans grafiği upstream Finalize yoluyla (`forceUpstream`) kurup chainNumber/chainApproxPos dahil bütün alanları karşılaştırıyor.
- chr22: 109 → 48 ms, GBUILDVERIFY finalize OK; mutant (birleştirme sırası ters) `chainNumber FAIL` + GAF farklı → yakalandı.
- Tam grafik (`runs/gpu-verify/g8n-allverify-full`): 66 OK / 0 FAIL, GAF tam eşit; fin_find_chains 1.947 (upstream, aynı koşu) → 759 ms (fc_tips 383, bubbles 92+49, approx_pos 98 ms).
- `gpu-assess-g8n` (g8l / g8n, 3 tekrar): fin_find_chains 1.864–1.898 → 721–738 ms, build_s 4,91–4,97 → 3,77–3,79 sn. **Bu serinin duvar ve GPU süreleri kullanılmaz:** PCIe bağlantısı Gen1'e düştü (aşağıda).

**PCIe sorunu (19 Aralık ~16:05–16:25 arasında başladı):** GPU bağlantısı yük altında da 2,5 GT/s (Gen1) kalıyor; pinned H2D 1,60 GB/s (önceden 24,35). Kanıt `runs/gpu-profile/pcie-bw/pcie_bw_700_32_3_degraded_1639.txt`, `link_state_degraded.txt`; çekirdek günlüğünde hata yok. Son sağlam ölçüm `gpu-assess-g8l-native` (15:56) ve `g8l-native-allverify-full` (16:04, h2d 503 ms). Kullanıcı müdahalesi (yeniden başlatma) gerekiyor; düzelene kadar GPU zamanlaması yapılmaz.

### 13.7 Kalanların durumu (20 Aralık 2026)
1. PCIe kontrolü ve g8n serisinin tekrarı: yapıldı (`gpu-assess-g8n2`, 13.6).
2. ncu: yapıldı (`runs/gpu-profile/ncu-g8n-*`, CUDA_AUDIT.md); sayım çekirdeği watchdog yüzünden ölçülemedi.
3. Kalan tek iş parçacıklı adımlar (fc_tips, fin_replace_edges, fin_renumber_ambiguous, gzip açma): yapılmadı, final rapor §17.
4. C kovalar arası örtüşme, BBHash skaler D2H; E rastgele erişimli çekirdekler: yapılmadı, final rapor §18.
5. G kontrol kipleri M1–M7n: son matriste. H: DP değerlendirildi (OPTIMIZATION_RESULTS §3), taşınmadı.
6. Son matris (`gpu-final-main`), PCIe arızası sonrası yeniden koşular (`gpu-final-main-rerun`, `-rerun2`, `gpu-final-scaling2`), bağımsız sayı kontrolleri, belgeler, Excel'ler, final rapor (`benchmark/G8_FINAL_RAPOR.md`): yapıldı.
7. Açık: t8'de en büyük kovalar için tam GPU yolu VRAM sınırında; sığmazsa grouping-only'ye düşüyor (`GPUIDX degraded`). Çok partili GPU yoluna geçiş uygulanmadı.

### 13.8 G8 sonrası düzeltme turu (21 Aralık 2026)
Dış inceleme (`benchmark/G8_INCELEME_VE_UYGULAMA_PROMPTU.md`, depoda değil) kodda tek tek kontrol edildi; iddiaların çoğu doğru çıktı, hiçbiri yayımlanan bir sayıyı değiştirmiyor. Kullanıcıyla kararlaştırılan kapsam yapıldı (ayrıntı ve kanıtlar VALIDATION.md §6b):
- `GaIndexAlt.h` VERIFY referansında boş kova için açık genişlik 64; kodda kaynağı kayıp olan "gcc -O3 → 64" iddiası ölçüldü (`log2zero-probe`). Gerçek boş kova testi (`run_empty_bucket.sh`). Doğrulama ikilisi `gpu-build-g8q` (`gpu-build-g8p` yorum değişikliğinden önce derlendi, kullanılmadı).
- Birim testi beklenen yolu denetliyor; yanlış yola zorlanan çalışma `--quick` 35, tam kip 64 FAIL. Sanitizer betiği başarısızlığı çıkış koduyla bildiriyor.
- `summarize_final.py` ortak kabul kuralları; `test_summarize_final.py` negatif testleri. Seri betikleri hata kodunu taşıyor; tekrar seçimi açık.
- Rapor düzeltmeleri: scatterCounts karşılaştırması (nsys 20 çağrı toplamı ile ncu tek çağrı yan yana konmuştu), nsys sayılarının g8h'ye ait olduğu, olay aralıklarının saf çekirdek süresi olmadığı (`*_kernel_span_ms`), minimizer yükleme aralığının tahsisleri içermesi, ncu sayım satırının geçersiz sayılması (`summarize_ncu.py`, `summary.v2.txt`), M2'nin "kısmi GPU" görünmesi.
- Kapsam dışı: t8 VRAM yeniden düzeni / global MPHF'li parçalı yol, pinned bütçesi, yeni nsys/ncu, P2 optimizasyonları, DP, minimizer yazma öncesi denetimi.

### 13.9 Genom geneli örnek ve depo temizliği (21 Aralık 2026)
- Genom geneli 4.000 okuma (25 kromozom): M1 548,12 / M2 317,88 / M7 243,17 sn (2,25×), n=2, GAF 2/2 eşit, 4.000/4.000 hizalandı. Ayrıntı final rapor §10. PCIe 3. kez Gen1'e düştü (20:55).
- `summarize_final.py`: arşivi olmayan iş yükünde referans aynı tekrarın M1'i (yoksa dışlanır), `SUMMARY_PREFIX`; `run_gpu.py --extra-inputs`; `run_final_matrix.sh genome`.
- Depo: ham profil dosyaları (`*.nsys-rep`, `*.sqlite`, `*.ncu-rep`) depoya gitmiyor; nsys bütün ortam değişkenlerini (oturum token'ları dahil), ncu bilgisayar adı ve yerel IP'yi saklıyor. Push edilmemiş yerel commit'ten de çıkarıldı.

