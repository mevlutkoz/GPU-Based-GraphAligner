# CUDA denetimi (G8, 19 Aralık 2026)

Bu belge her GPU aşamasını NVIDIA *CUDA C++ Best Practices Guide* ve *Programming Guide* maddelerine göre denetler. Her
aşama ya ölçümle donanım sınırına yakın olduğu gösterilerek ya da bilinen en iyi yöntemle gerekçelendirilir. Sayıların
kaynağı her satırda verilmiştir; tahmin içeren satır yoktur, ölçülemeyen yerler açıkça belirtilmiştir.

Donanım: RTX 3060 (GA106, sm_86, 28 SM, 12 GiB GDDR6, 192 bit, tepe ~360 GB/s), PCIe 4.0 x16. Ölçülen PCIe:
pinned H2D 24,35–24,51 GB/s, D2H 26,22–26,24 GB/s; sayfalanabilir ~10 GB/s
(`runs/gpu-profile/pcie-bw/pcie_bw_700_32_3.txt`, `..._after_reboot.txt`).

Ölçüm ikilileri: ncu için `runs/gpu-build-prof-g8n` (glibc malloc + NVTX; kaynakları `runs/gpu-build-g8n` ile aynı,
`same_sources`), nsys için `runs/gpu-build-prof-g8h`. ncu `--set full`, varsayılan saat denetimi (taban saat), tam grafik
full-339 t20. Betikler: `gpu/profile_ncu_g8.sh`, özet `gpu/summarize_ncu.py` (çıktılar
`runs/gpu-profile/ncu-g8n-{minimizer,index,index2,count}/summary.v2.txt`; v2: süresi olmayan ya da 0 olan çağrılar geçersiz
sayılıyor ve hiçbir ortalamaya girmiyor, eksik değerler n/a, her metrik yalnız geçerli olduğu çağrıların süresiyle
ağırlıklandırılıyor; geçerli üç profilde toplamlar v1 ile aynı). **nsys sayıları g8h'ye ait, g8n'e değil**
(aradaki farklar: scatter CAS'ı, PREPARE_SLOTS, Finalize/akış/findChains). ncu süreleri (önbellek boşaltılmış tekrar,
saat denetimi) nsys süreleriyle karşılaştırılmıyor.

## 1. Çekirdek bazında Nsight Compute sonuçları

DRAM% = `gpu__dram_throughput.avg.pct_of_peak_sustained_elapsed`, SM% = `sm__throughput...`, doluluk =
`sm__warps_active.avg.pct_of_peak_sustained_active`; birden çok çağrı varsa süre ağırlıklı ortalama.

### 1a. Minimizer üretimi (G3 + G8 D)

| Çekirdek | Çağrı | Süre (ms, toplam) | DRAM % | SM % | Doluluk (ölçülen / kuramsal) | Yazmaç | Etkin iş parçacığı / warp | Yorum |
|---|---|---|---|---|---|---|---|---|
| `bitmapEmitKernel<15>` | 3 parça | 32,80 | 20,4 | 70,3 | 74,5 / 100 | 26 | 11,2 | Hesap sınırlı. Yalnız bayrağı açık konumlar yazıyor, bu yüzden warp içi etkin iş parçacığı 11,2; sıra korunarak yazmanın doğal maliyeti. |
| `packRunsKernel` | 6 | 18,95 | 72,9 | 70,9 | 62,5 / 66,7 | 54 | 26,3 | Bant genişliği ve hesap dengeli. |
| `stripedKernel<15,20,false>` (sayım) | 1 | ölçülemedi | – | – | – | – | – | Tek çağrı ~0,6 sn (nsys g8h: 603 ms). ncu çıktısında süre 0, bazı sayaçlar NaN; v2 özette geçersiz (`ncu-g8n-count`). Olası neden ekran watchdog'u; kesin kanıt yok. |

- Bitmap çekirdeğinin G7 çekirdeğine göre kazancı cihaz olay süreleriyle ölçüldü (`runs/gpu-assess-g8d`): üretim 1.243–1.249 → 267–271 ms, sayım 1.106–1.111 → 603–604 ms.
- ptxas `-v` (`runs/gpu-profile/ptxas-g8n.txt`): striped ve bitmap çekirdeklerinde yığın 0 bayt (eski `minimizerKernel<true>` 48 B).

### 1b. İndeks, kova kurulumu (G2), ilk kovalar

| Çekirdek | Çağrı | Süre (ms) | DRAM % | SM % | Doluluk | Sınıf |
|---|---|---|---|---|---|---|
| CUB `DeviceRadixSortOnesweepKernel` | 4 | 26,94 | **92,6** | 46,6 | 74,0 / 75 | bant genişliği sınırında |
| `unpackKernel` | 3 + 6 | 5,41 + 11,49 | **92,9** | 29 | 84 / 100 | bant genişliği sınırında |
| CUB `DeviceRadixSortHistogramKernel` | 1 | 1,15 | **88,0** | 65,4 | 63,4 / 100 | bant genişliği sınırında |
| `packKernel<uint64_t>` | 1 | 3,71 | **91,4** | 49,1 | 73,2 / 100 | bant genişliği sınırında |
| `mphfClassifyKernel` | 16 | 2,52 | **87,0** | 8,8 | 85,2 / 100 | bant genişliği sınırında |
| `segmentHeadKernel` | 1 | 0,83 | 80,8 | 10,8 | 82,8 / 100 | bant genişliği |
| `packKernel<uint32_t>` | 2 | 0,82 | 73,2 | 81,7 | 87,8 / 100 | dengeli |
| CUB `DeviceSelectSweepKernel` | 15 | 0,58 | 70,9 | 39,8 | 67,9 / 75 | bant genişliği |
| CUB `DeviceReduceByKeyKernel` (RLE) | 2 | 4,38 | 64,0 | 60,8 | 80,9 / 83,3 | dengeli |
| `mphfInsertKernel` | 16 | 7,89 | 62,1 | 7,3 | 88,0 / 100 | rastgele erişim (bit dizisine `atomicOr`) |
| `placeKernel` | 1 | 13,95 | 59,7 | 9,5 | 85,5 / 100 | rastgele erişim (permütasyon yazımı) |
| `mphfRankKernel` | 2 | 12,50 | 47,0 | 3,1 | 86,8 / 100 | rastgele erişim (L2 isabet %9,7) |
| `scatterCountsKernel` | 1 | 11,00 | 27,4 | 2,5 | 81,5 / 100 | rastgele erişim (L2 isabet %84,2) |

Yorum:
- Sıralama, açma, paketleme ve sınıflama çekirdekleri DRAM tepesinin %87–93'ünde. Bunlar donanım sınırında; daha hızlı
  yapılabilmesi için okunan/yazılan bayt azaltılmalı. Bunun da yolu yok, çünkü anahtar 32 bit ve konum paketli 64 bit
  zaten en dar biçim.
- MPHF sıra (rank), yerleştirme ve sayım dağıtma çekirdekleri rastgele adreslere tek kelime yazıyor/okuyor. DRAM%
  düşük, ama SM% de çok düşük: bunlar gecikme ve sektör verimi sınırlı. İyileştirme yolu yazmaları hedefe göre
  sıralayıp birleştirmek; ancak bu ek bir sıralama geçişi (~DRAM sınırında 1 tam okuma/yazma) gerektirir. Bu
  çekirdeklerin bütün kovalardaki toplamı nsys g8h'de (20 çağrı) placeKernel 297 ms, scatterCounts 353,5 ms (CAS'lı
  sürüm; g8i'de CAS kaldırıldı, sonrası için nsys yok). Yukarıdaki tablodaki ncu süresi (scatterCounts 11,0 ms) tek bir
  çağrının ncu altındaki süresi; nsys toplamıyla karşılaştırılamaz. g8h'nin kova penceresinde GPU %77 meşgul
  (3,39 / 4,42 sn), yani bu çekirdeklerdeki her kazanç duvar süresine tam yansımaz. Üst sınır birkaç yüz ms; denenmedi.

## 2. Aktarım ve akış (Nsight Systems, `runs/gpu-profile/full339-t20-g8h/analyze_nsys.txt`)

| Ölçüm | Değer |
|---|---|
| D2H (pinned hedef) | 28,4 GB @ 13,9 GB/s |
| H2D (pinned kaynak) | 17,29 GB @ 23,0 GB/s (PCIe tepe ölçümünün %94'ü) |
| İndeks penceresi | 11,48 sn |
| Kova penceresi | 4,42 sn; GPU meşgul 3,39 sn (çekirdek 2,115 + memcpy 1,233) |
| İlk kova | 607 ms (meşgul 138 ms) → g8i PREPARE_SLOTS ile ilk kovanın hazır olma süresi 473 → 155 ms |

- H2D, PCIe sınırına yakın.
- D2H 13,9 GB/s, ölçülen pinned tepe 26,2 GB/s'nin altında. Sebebi, D2H'nin kova başına küçük parçalar halinde ve
  hesapla eşzamanlı çalışması. Toplam D2H 28,4 GB / 26,2 GB/s = 1,08 sn alt sınırdır.

## 3. Rehber maddeleri: durum tablosu (G8 sonu)

| Rehber maddesi | Durum | Kanıt |
|---|---|---|
| Aktarımı en aza indir | Kova başına bir paketli yükleme ve bir paketli indirme; açma/paketleme GPU'da. Minimizer akışı 4,92 GB bir kez yükleniyor. | GPUMIN `h2d_bytes=4921183064` |
| Pinned bellek | Kova giriş/çıkışı `cudaHostRegister`, minimizer çıkışı pinned yuvalar. Kayıt ve dokunma kilit dışında, en fazla 2 kova aynı anda (PREPARE_SLOTS). | hostreg mikro ölçümü (`runs/gpu-profile/hostreg/`), assess g8i |
| Aktarım/hesap örtüşmesi | Minimizer parçaları çift tampon + kopya stream'i + birleştirme iş parçacığı (G7). İndeks yüklemesinde parça örtüşmesi denendi, kazanç yok (H2D olay süresi 807–853 → 960–977 ms), varsayılan sync. | `runs/gpu-assess-g8g` |
| Coalesced erişim | Akış/sıralama/paketleme çekirdekleri ardışık; DRAM %87–93 ile doğrulandı. Rastgele erişim yalnız MPHF/yerleştirmede (algoritma gereği). | §1b |
| SoA, hizalı erişim | Anahtar ve değer ayrı diziler; akış 2 bit/baz kelime dizileri. | kaynak |
| Shared memory | Bitmap çekirdeği warp sözcüklerini ve önek toplamını shared'da tutuyor; banka çakışması G7'de %46 idi, şimdi çağrı başına ~3,2·10⁵ çakışma (sayı, oran değil). | §1a, PLAN 8.9 |
| Yerel bellek / yazmaç taşması | Yeni çekirdeklerde yığın 0 B. | ptxas `-v` çıktısı (`runs/gpu-profile/ptxas-g8n.txt`) |
| Doluluk | Bant sınırlı çekirdeklerde ≥%63; onesweep kuramsal sınırda (75). | §1 |
| Iraksama | Sayımda ballot + popc ile dalsız; yazımda bayrağa bağlı (11,2/32 etkin), sıranın korunması gereği. | §1a |
| Atomik çekişme | Scatter'daki CAS kaldırıldı (g8i), yinelenen sıra toplam kontrolüyle yakalanıyor (mutant: `total=999 n=1000`, rc=134). | `runs/gpu-verify/g8hl-review/` |
| Hazır kütüphaneler | CUB 2.8.2: onesweep radix sort, RLE, select, yerinde InclusiveScan (B4). | kaynak |
| Bellek yönetimi | Sınırlı cihaz blok önbelleği (G7), RAII, OOM → yarı kapasite → CPU fallback (G8 A); süreç VRAM tepesi loglanıyor. | `runs/gpu-verify/g8a-*` |
| Hata denetimi | Her CUDA çağrısı denetleniyor; compute-sanitizer memcheck/racecheck/initcheck/synccheck 0 hata. | `runs/gpu-verify/g8a-sanitizer`, `g8f-sanitizer-*` |

## 4. Ölçülemeyen ya da denenmeyenler

- Sayım çekirdeği (~0,6 sn tek çağrı) ncu'da ölçülemedi: GPU ekranı da sürdüğü için sürücünün çekirdek süre sınırı
  (`kernelExecTimeoutEnabled=1`) tekrar geçişlerinde çekirdeği durduruyor. Bölünerek (parça başına çağrı) ölçülebilir,
  yapılmadı.
- D5 (O(1) kayan pencere minimumu) ve D6 (blok ayarı) denenmedi. Sayım çekirdeği 0,6 sn; GPU meşgul süresinin
  ~%20'si, duvara etkisi örtüşme nedeniyle daha az.
- Rastgele erişimli indeks çekirdeklerinde hedefe göre sıralayarak birleştirme denenmedi (§1b).
- DP hizalamanın GPU'ya taşınması değerlendirildi, prototip yapılmadı (bkz. OPTIMIZATION_RESULTS.md, H).
