# GraphAligner, G8 final raporu (18–20 Aralık 2026)

> Bu rapor 1. bölümü (indeks, grafik kurma, yükleme) anlatır. Hizalama daha sonra hızlandırıldı; güncel toplam sonuçlar: [`G9_FINAL_RAPOR.md`](G9_FINAL_RAPOR.md).

Her sayının kaynağı köşeli parantez içinde verilmiştir. Kısaltmalar:
- **[FM]** son matris `runs/gpu-final-summary.csv` (koşu başına `runs/gpu-final-runs.csv`), bağımsız yeniden hesabı `runs/gpu-verify/final-numbers-review/REVIEW.md`;
- **[AS:x]** değerlendirme serisi `runs/gpu-assess-x/assess_summary.csv`;
- **[NCU]** `runs/gpu-profile/ncu-g8n-*/summary.txt`;
- **[GS]** `runs/genome-sample/genome-sample-summary.csv`, `genome-sample-runs.csv`.
- **[NSYS]** `runs/gpu-profile/full339-t20-g8h/analyze_nsys.txt`.

Ayrıntılı belgeler `benchmark/gpu/` altında: OPTIMIZATION_RESULTS.md, VALIDATION.md, CUDA_AUDIT.md, REPRODUCE.md, PLAN.md §13.

## 1. Yönetici özeti

- Tam grafik, 339 okuma, 20 iş parçacığında upstream GraphAligner 340,22 sn; son hibrit sürüm **38,67 sn (8,80×)**. 8 iş parçacığında 444,66 → 48,22 sn (**9,22×**) [FM].
- Aynı kaynağın `-march=native` derlemesi 37,73 sn / 47,17 sn (9,02× / 9,43×) [FM]. Taşınabilir olmadığı için ayrı kip.
- Bütün geçerli koşularda GAF upstream CPU çıktısıyla kayıt kayıt aynı (`compare_gaf.py --require-exact`), her iş yükünde tek `sorted_gaf_sha256` [FM, REVIEW].
- Katkıların ayrıştırılması (t20) [FM]:
  - Yalnız CPU optimizasyonları (GPU yok): 108,93 sn (3,12×).
  - GPU katkısı en net indekste görülüyor: M2 → M7 arasında indeks 79,58 → 9,44 sn.
- Son sürümde kalan süre (t20): hizalama 21,29 sn (%55), indeks 9,44, grafik yükleme 4,25, grafik kurma 3,51 sn [FM].
- Hizalama (DP) GPU'ya taşınmadı: değerlendirildi, birebir aynı sonucu koruyan bir GPU sürümü bu çalışmanın kapsamını aştı (§17).
- Çalışma sırasında GPU'nun PCIe bağlantısı iki kez Gen1'e düştü. Etkilenen koşular dışlandı, yeniden başlatmadan sonra tekrarlandı (`runs/gpu-final-main-rerun*`, `runs/gpu-final-scaling2`). Tekrarda t8'de iki koşu VRAM yetmediği için reddedildi; o iki satır n=2 (§10, §18). Bağımsız kontrol: `runs/gpu-verify/rerun-scaling-review/REVIEW.md` (bütün sayılar eşleşti, 30/30 GAF tam eşit).

## 2. Başlangıçtaki problemler (G8 öncesi)

- **Doğruluk ve sağlamlık:**
  - cihaz önbelleğinde kilit dışı erişim;
  - boş kovada `log2(0)`;
  - kaynakların elle serbest bırakılması;
  - MPHF sırasının sınır kontrolü olmadan scatter'a ulaşması;
  - bellek yetmezliğinde sessiz davranış;
  - birim testlerinin eski API'ye bağlı kalması.
- **Minimizer çekirdeği:** shared bellek banka çakışması %46, ıraksama 16,2/32, 48 B yerel bellek; sayım geçişi üretimde yeniden hesaplanıyordu (PLAN 8.9).
- **Ölçüm:**
  - G2 Amdahl tavanı (2,18×) örtüşen aşamaları iki kez sayıyordu;
  - CPU koşu sayısı belgelerde farklıydı;
  - VRAM tepesi cihaz toplamıydı, süreç tepesi değil;
  - G5–G7 temiz bir seriyle ölçülmemişti.
- **Son ölçülen ikili:** G7 (`gpu-build-g7b`); tam grafik t20 ~46–47 sn, gürültülü seriden.

## 3. Doğrulanan ve yanlış çıkan bulgular

**Doğrulanan:**
- **Önbellek yarışı:** gerçekti, düzeltildi.
- **`log2(0)`:** tanımsız davranıştı. gcc -O3 64 veriyor, açık `startPosWidthFor(0)=64` ile aynı sonuç korundu.
- **MPHF:** sınır kontrolü eksikti.
- **Amdahl tavanı yanlıştı:** aralık birleşimiyle 1,905× (159,85 sn, %47,51) [`runs/analysis-f1-amdahl/amdahl_union.txt`].
- **Koşu sayısı:** 121 zamanlama + 6 A0 = 127.

**Yanlış çıkan ya da kazanç vermeyen:**
- **Yükleme/açma örtüşmesi (C) beklenen kazancı vermedi:** 45,19 / 45,06 sn, aralıklar örtüşüyor [AS:g8g]. Varsayılan kapatıldı.
- **THP önerili hedef:** birleştirmeyi yavaşlattı (8,2–8,6 GB/s, normali 12,8–13,0) [`runs/gpu-profile/hostreg/`].
- **PREPARE_SLOTS 2 ile 4:** duvar süresinde 3 tekrarla ayrışmıyor [AS:g8i]. 2 seçildi, gerekçesi RSS ve ilk kova süresi.
- **İlk bağımsız incelemenin bir notu:** "`resident.ok = true` ölü kod" doğru değildi, satır korundu.

## 4. Düzeltilen kod hataları

Ayrıntı PLAN §13.1, §13.3, `runs/gpu-verify/g8-review/`, `g8hl-review/`.

- **A1 cihaz önbelleği:** yalnız GPU kilidi altında kullanılıyor; kova sayaçları kilit altında okunuyor.
- **A2 boş kova ve yaşam döngüsü:** `log2(0)` için açık davranış, `DeviceArena` RAII, `init()`/`finish()`. Bitişte `live_bytes_after_finish=0` kontrol ediliyor.
- **A4 MPHF:**
  - geçersiz sıra yazılmıyor;
  - hata bayrakları (1 sıra, 2 son sıra, 4 aralık, 16 sıfır sayım) yerleştirmeden önce okunuyor;
  - yinelenen sıra toplam kontrolüyle yakalanıyor.
- **A5/B3:**
  - OOM'da yarı kapasite, sonra CPU fallback (loglu); desteklenmeyen parametrede CPU üretici;
  - `run_gpu.py` fallback, degraded ve sızıntı durumlarında hata veriyor.
- **İnceleme bulgusu (orta):** yayım ve sayım geçişleri uyuşmazsa host dizisi taşabiliyordu. Artık her parçada kontrol var ve temiz abort ediliyor.
- **İnceleme düşük bulguları (g8g, g8n):**
  - `static_assert`;
  - OOM testi;
  - MINGEN kip etiketi;
  - sessiz düşüşlerin loglanması;
  - PREPARE_SLOTS'un sıkı ayrıştırılması;
  - semafor için RAII;
  - eski yorumlar;
  - sıfırlama hatasını yakalayan `junk-alloc` senaryosu.
- **Ölçüm betiği:**
  - `run_gpu.py` artık logdaki H2D hızı 5 GB/s altında kalan koşuyu reddediyor;
  - `run_final_matrix.sh` her kipten önce PCIe hızını kontrol ediyor;
  - G8 ortam değişkenleri koşu meta verisine yazılıyor (F5).

## 5. Uygulanan CUDA optimizasyonları

| Adım | Ne | Ölçülen etki |
|---|---|---|
| D1–D4, D7 (bitmap çekirdeği) | Şeritli konumlar, warp ballot + shuffle önek; sayım geçişi bitmap yazıyor, üretim bitmap'ten okuyor; k=15/w=20 derleme zamanı örnekleri | Üretim aralığı 1.243–1.249 → 267–271 ms, sayım çekirdeği 1.106–1.111 → 603–604 ms, GPU meşgul 3,52 → 2,98 sn [`runs/gpu-assess-g8d`]. Üretim aralığı CUDA olaylarıyla ölçülüyor ve emit çekirdeğinin yanında CUB önek toplamını ve küçük bir memset'i de içeriyor (saf çekirdek süresi değil); tanım üç çekirdekte aynı. |
| B4 | D2D kopya yerine yerinde CUB InclusiveScan | Doğruluk ve bellek; süre ayrıca ölçülmedi |
| Scatter CAS'sız (g8i) | Düz yazma; yinelenen sıra toplam kontrolüyle | Etkisi aynı araçla ölçülmedi. Kaldırma kararının dayanağı: nsys'te 20 çağrının toplamı g6b'de (CAS yok) 217,1 ms, g8h'de (CAS'lı) 353,5 ms; iki ikili arasında başka farklar da var. CAS'sız sürüm için nsys profili yok. |
| `GA_GPUMIN_DEST=assign` | Hedef sıfırlanmıyor | MINGEN 6.058 → 5.253 ms, duvar 45,76 → 45,19 sn [AS:g8g] |
| `GA_GPUIDX_PREPARE_SLOTS=2` | Aynı anda kilitlenen kova sayısı sınırlı | İlk kova 473 → 155 ms, tepe RSS 28,04 → 25,19 GiB [AS:g8i] |

GPU'ya taşınmayan ama ölçümle seçilen CPU adımları (§7):
- Finalize kontrollerinin paralelleştirilmesi;
- akış dizilerinin paralel sıfırlanması;
- paralel `findChains`;
- `-march=native`.

## 6. Bellek hiyerarşisi optimizasyonları

- **Shared bellek:** striped/bitmap çekirdeğinde konum düzeni banka çakışmasını kaldırmak için değişti. Kalan çakışma çağrı başına ~3,2·10⁵ (oran değil, sayı) [NCU minimizer].
- **Yazmaç ve yerel bellek:** striped/bitmap çekirdeklerinde yığın 0 B, taşma yok; eski `minimizerKernel<true>` 48 B. Yazmaç: bitmap 26–27, striped 35–46 [`runs/gpu-profile/ptxas-g8n.txt`].
- **Global bellek:** sıralama, açma, paketleme ve sınıflama DRAM tepesinin %87–93'ünde [NCU index]. Rastgele erişimli MPHF sırası, yerleştirme ve scatter %27–62'de, algoritma gereği.

## 7. Bellek yönetimi optimizasyonları

- **G7'den gelen:**
  - sınırlı cihaz blok önbelleği; t20'de 245 malloc'a karşı 335 önbellek isabeti [FM log, M7 r01];
  - 2 yuvalı pinned sonuç havuzu.
- **G8:**
  - **RAII arena:** sızıntı kontrolü her koşuda.
  - **Hedef dizilerin sıfırlanmaması:** GPUMIN alloc 958–998 → 8–9 ms [AS:g8g].
  - **Akış dizileri:** başlatmasız ayırıcı + paralel `memset`; MINSTREAM build 1.900–1.933 → 1.040–1.068 ms [AS:g8l].
  - **Aynı anda kilitlenen kova sayısının sınırlanması:** RSS −2,85 GiB.
- **Pinned bellek:**
  - minimizer 1.008 MiB sabit havuz;
  - indeks tepe 131,8 MiB (t20), 333,8 MiB (t8) [FM M7].
- **VRAM süreç tepesi:** t20 7.797 MiB; t8 10,5–11,4 GB (8 büyük kova). t8'de birkaç koşuda tek bir `cudaMalloc` başarısız olup önbellekten karşılandı (retries=0, fallback yok) [REVIEW]. t8 12 GB sınırında çalışıyor.

## 8. Çekirdek bazında önce/sonra

| Çekirdek | Önce | Sonra | Kaynak |
|---|---|---|---|
| Minimizer üretim | 1.243–1.249 ms (g7) | 267–271 ms (bitmap) | `runs/gpu-assess-g8d` |
| Minimizer sayım | 1.106–1.111 ms | 603–604 ms | aynı |
| scatterCounts | nsys, 20 çağrı: g6b 217,1 ms (ort. 10,85), g8h 353,5 ms (ort. 17,68, CAS'lı) | g8n (CAS'sız): nsys yok | `full339-t20-g6b`, `full339-t20-g8h` `stats_cuda_gpu_kern_sum.csv` |
| Onesweep radix sort | – | DRAM %92,6, değişmedi (CUB) | NCU index |

- Süreler CUDA olay aralıkları (minimizer) ya da nsys zaman çizelgesi; ncu süreleri bunlarla karşılaştırılmıyor, çünkü ncu her çağrıyı önbellekler boşaltılarak ve saat denetimiyle yeniden oynatıyor. Örneğin g8n'de tek bir scatterCounts çağrısı ncu altında 11,0 ms (DRAM %27,4), ama bu ne bir nsys çağrı süresiyle ne de 20 çağrının toplamıyla kıyaslanabilir. (Raporun ilk sürümünde bu satır nsys'teki 20 çağrı toplamını ncu'daki tek çağrıyla yan yana koyuyordu; hatalıydı, düzeltildi.)
- Son ikilideki çekirdek tablosu (DRAM %, SM %, doluluk, yazmaç): CUDA_AUDIT.md §1.

## 9. CPU–GPU aktarımları, önce/sonra

- **Önce (G1, 16 Aralık):** sayfalanabilir bellekle D2H 2,1 GB/s (PLAN 6b).
- **Sonra (M7, t20, CUDA olayları, 3 koşunun medyanı) [FM runs]:**

| Aktarım | Bayt | Süre | Hız |
|---|---|---|---|
| Minimizer akışı H2D | 4,92 GB | 452 ms* | ≥10,9 GB/s* |
| Minimizer kayıtları D2H | 17,29 GB | 1.483 ms | ~11,7 GB/s |
| İndeks H2D (20 kova) | 17,29 GB | 819 ms | ~21,1 GB/s |
| İndeks D2H | 11,35 GB | 624 ms | ~18,2 GB/s |

- \* Minimizer yükleme aralığı, aktarımın yanında o aşamadaki cihaz bellek ayırmalarını da içeriyor (`GpuMinimizer.cu` ~742–752). Süre üst sınır, hız alt sınır; saf aktarım hızı bu ölçümden çıkarılamıyor.
- Ölçülen pinned tepe: H2D 24,4 / D2H 26,2 GB/s [`runs/gpu-profile/pcie-bw/`]. İndeks aktarımları tepeye yakın.
- Minimizer aktarımları parça başına hesapla örtüşüyor: GPU meşgul 2.838 ms, boşta 212 ms [FM].
- D2D bayt sayacı yok (kaydedilmedi). B6 (minimizer → host → indeks gidiş-dönüşünü kaldırma) hesaplandı, uygulanmadı: 17,6 GB 12 GB VRAM'e sığmıyor.

## 10. CPU, GPU ve hibrit uçtan uca sonuçlar

**Aynı koşullar** (son matris, `runs/gpu-final-main`; M4 ve M5'in 3. tekrarı PCIe arızası yüzünden 20 Aralık akşamı yeniden başlatmadan sonra `runs/gpu-final-main-rerun2`'de koşuldu): ikili g8n / g8n-native, doğrulama kapalı, kipler her tekrarda farklı sırada iç içe, 3 tekrar, full-339 t20 [FM]. "G2"–"G4" satırları ilgili aşamaları son ikilide açarak ölçüldü; G7/G8 GPU varsayılanları bu satırlarda da açık.

| Aşama | Kip | Wall (sn) | Index | Graph Build | Alignment | CPU RSS (GiB) | VRAM (MiB) | Speedup | GAF |
|---|---|---|---|---|---|---|---|---|---|
| Original CPU | M1 | 340,22 | 221,39 | 80,52 | 20,95 | 30,18 | 0 | 1,00× | 3/3 |
| Optimized CPU | M2 | 108,93 | 79,58 | 3,52 | 21,36 | 46,71 | 0 | 3,12× | 3/3 |
| G2 (GPU indeks) | M3 | 185,96 | 66,20 | 81,05 | 20,78 | 26,58 | 5.077 | 1,83× | 3/3 |
| G2 + optimize CPU üretici | M4 | 164,06 | 43,10 | 81,77 | 20,86 | 32,79 | 5.637 | 2,07× | 3/3 |
| G3 (GPU üretici) | M5 | 140,18 | 20,04 | 81,33 | 20,82 | 24,60 | 7.797 | 2,43× | 3/3 |
| G4 (grafik kurma) | M6 | 62,79 | 20,20 | 3,58 | 21,02 | 24,63 | 7.797 | 5,42× | 3/3 |
| G5 + G6 = Final hybrid | M7 | **38,67** | 9,44 | 3,51 | 21,29 | 25,34 | 7.797 | **8,80×** | 3/3 |
| Final hybrid, -march=native | M7n | 37,73 | 9,34 | 3,56 | 20,30 | 25,18 | 7.797 | 9,02× | 3/3 |

- **G5 ve G6:** son matriste M6 → M7 farkı yalnız G5 ve G6. Grafik yükleme 17,55 → 4,25 sn (G5), indeks 20,20 → 9,44 sn (G6) [FM].
- **G7:** ayrı bir kip olarak ölçülmedi; M3–M7'de varsayılan açık.
- **Sonraki optimize sürümler (G8 adımları):** aynı gün, aynı koşullarda iç içe ölçüldü, ama son matristen ayrı seriler. Mutlak değerler son matrisle doğrudan karşılaştırılmamalı.

| Seri | Karşılaştırma | Duvar medyanı (sn) |
|---|---|---|
| [AS:g8g] | g7b-ref / assign-sync | 46,28 / 45,19 |
| [AS:g8l] | g8j / g8l | 44,81 / 41,79 |
| [AS:g8n2] | g8l / g8n | 41,15 / 40,34 |

**Farklı koşullarda, eski ikililerle ölçülen tarihsel değerler** (son matrisle doğrudan karşılaştırılamaz):

| Aşama | İkili | Wall (sn) | Kaynak |
|---|---|---|---|
| G2 | gpu-build (S7) | 191,55 | `runs/gpu-timing/` |
| G3 | gpu-build-g3 (M6) | 149,23 | `runs/gpu-timing-g3/` |
| G4 | gpu-build-g4b | 71,01 | `runs/gpu-timing-g4/` |
| G5+G6 | gpu-build-g6b | 47,43 (tek temiz tekrar) | `runs/gpu-timing-g6/` |

**t8, alt grafik ve ölçekleme [FM]:**
- **t8:** M1 444,66 · M2 141,42 · M3 207,52 · M4 181,34 (n=2) · M5 149,94 (n=2) · M6 72,13 · M7 48,22 · M7n 47,17 sn. M4/M5'in t8 3. tekrarı yeniden koşuda VRAM yetmediği için reddedildi (§18); sığana kadar tekrar denenmedi.
- **Alt grafik (chr22, t20):** hizalama baskın, kazanç küçük.
  - chr22-1536: 28,55 → 22,60 sn (1,26×), native 21,37 sn (1,34×).
  - chr22-384: 12,12 → 6,75 sn (1,80×), native 6,39 sn (1,90×).
- **Ölçekleme** (son hibrit; t8/t20 `runs/gpu-final-main`, t4/t12/t16 ve full-1536 `runs/gpu-final-scaling2`, 20 Aralık 20:37–21:06, 3 tekrar, M7/M7n iç içe) [FM]:

| İş yükü | İş parçacığı | M7 (sn) | M7n (sn) | İndeks | Hizalama | Upstream arşiv (sn) | Arşive göre |
|---|---|---|---|---|---|---|---|
| full-339 | 4 | 122,81 | 122,24 | 58,82 | 55,98 | 718,14 | 5,85× |
| full-339 | 8 | 48,22 | 47,17 | 10,08 | 30,08 | 449,47 | 9,32× |
| full-339 | 12 | 42,02 | 41,31 | 9,70 | 24,28 | 407,01 | 9,69× |
| full-339 | 16 | 42,66 | 41,02 | 9,70 | 24,90 | 386,29 | 9,06× |
| full-339 | 20 | 38,67 | 37,73 | 9,44 | 21,29 | 350,36 | 9,06× |
| full-1536 | 20 | 79,94 | 76,95 | 9,37 | 62,46 | 392,60 | 4,91× |

  - "Arşive göre" sütunu seri dışı bir karşılaştırma: t20'de 9,06×, aynı serideki M1'e göre 8,80×; t8'de 9,32×, aynı seride 9,22×. Bu iki değer birbirinin yerine kullanılmamalı. Sütun, farklı günde ölçülen upstream CPU serileriyle (`runs/cpu-full-postreboot`, `runs/cpu-full-gaps`) karşılaştırma; aynı seride ölçülen M1 yalnız t8/t20'de var (340,22 / 444,66 sn, arşivden −%2,9 / −%1,1).
  - t4'te kovalar (~450–640 milyon kayıt) tek partiye sığmıyor; 4 kovanın 4'ü de tasarım gereği çok partili yolda: GPU yalnız gruplıyor, BBHash ve konumlar CPU'da. Bu yüzden t4'te indeks 58,8 sn; t4 noktası "kısmi GPU". Ayrıca hızlı yükleme ve kurma yolları t4'te de 8 iş parçacığı kullanıyor (CPU kümesine göre boyutlanıyor). t8–t20 ve full-1536'da bütün kovalar tamamen GPU'da (koşu başına `idx_buckets_partial_gpu`, `runs/gpu-final-runs.csv`).
  - Son hibritte t4 → t20 3,18× (upstream 2,05×). t12, t16 ve t20 arasındaki fark küçük; t16 yerleşimi (8 P çekirdek + SMT) ile t12 yerleşimi (12 fiziksel çekirdek) farklı olduğu için t16'nın t12'den biraz yavaş olmasının nedenini ayrıca ölçmedim.
  - full-1536'da (1.536 okuma) hizalama 62,46 sn, toplamın %78'i; kazanç bu yüzden 4,91×.
  - Gürültü: full-1536 koşularında istemsiz bağlam değişimi 95–111 bin (makinede VS Code ve TeamViewer açıktı), ama tekrarlar arası aralık dar (79,75–80,05 sn).
**Genom geneli rastgele örnek (21 Aralık, `runs/genome-sample/`)** [GS]:
- HG00096'da 10.112.631 birincil okuma; 9.534.180'i T2T'ye hizalanmış. Bütün genomdan, chr22 girdileriyle aynı kuralla (sha256(tuz + ad) sırası) 4.000 hizalanmış birincil okuma seçildi (`prepare_genome_sample.py`, `inputs/genome_sample_manifest.json`): 25 kromozomun hepsi, 31,39 Mb.
- 4.000 okumanın 4.000'i, her kromozomda, hem M1 hem M7'de hizalama verdi (`runs/genome-sample/sample_chrom.tsv`).
- 20 iş parçacığı, 2 tekrarın medyanı (sn):

| Kip | Duvar | Yükleme + kurma + indeks | Hizalama | Hızlanma | GAF M1 ile |
|---|---|---|---|---|---|
| M1 | 548,12 | 325,90 | 222,06 | 1,00× | referans |
| M2 | 317,88 | 90,66 | 227,07 | 1,72× | 2/2 |
| M7 | 243,17 | 17,45 | 225,39 | 2,25× | 2/2 |

- 3. tekrarda PCIe üçüncü kez Gen1'e düştü (`pcie_check` 1,64 GB/s); seri M2 r3'ten sonra kendini durdurdu, M2 r3 aynı tekrarın M1 referansı olmadığı için kuralla dışlandı. Kipler üç tekrarda da aynı sırada koştu (M2, M7, M1; tohumlu karıştırma 3 kip için aynı sırayı verdi), bu yüzden sıra etkisi ayrıştırılamıyor; tekrarlar arası fark M7'de 0,25 sn, M1'de 8,1 sn.
- Hizalama M7'de toplamın %93'ü. Tam HG00096 örnekteki okumanın ~2.500 katı; orada uçtan uca kazanç hizalama hızlanmadıkça 1×'e yaklaşır (ölçülmedi).
- Referans: 23 kromozom CHM13 v2.0 analysis set, chrY (PAR'lar N) ve chrM (rCRS) EBI CRAM servisinden MD5 ile; 25'i de CRAM başlığındaki MD5 ve uzunlukla doğrulandı (`data/HG00096/ref-download/`, depoda değil).
- **M1'in CPU arşiviyle uyumu:** t20'de −%2,9 (340,22 / 350,36), t8'de −%1,1 (444,66 / 449,47) [REVIEW].

## 11. GAF doğrulama sonuçları

- **Son matris:** 120 koşunun hepsi arşivdeki upstream çıktısıyla `--require-exact` eşit, PCIe arızasında alınanlar dahil [REVIEW]. Yeniden koşular ve ölçekleme serileriyle birlikte `runs/gpu-final-runs.csv`'deki 150 koşunun 150'si eşit (dışlananlar dahil).
- **Tam grafik, bütün VERIFY anahtarları açık:** g8d, g8g, g8i, g8k, g8l, g8l-native, g8n, g8n-native. Hepsinde 66 OK / 0 FAIL, GAF 2647/2647 [`runs/gpu-verify/*-allverify-full`].
- **chr22 senaryoları:** her G8 ikilisinde GAF tam eşit.
- **W05 sentetik:** son iki ikilide 4 durum doğru, 12 OK / 0 FAIL [`runs/gpu-verify/g8n-w05-final`].
- **Assess serileri:** her koşuda tam eşit.
- **Mutasyon testleri:** VALIDATION.md §5.
- **G8 sonrası düzeltme turu (21 Aralık, doğrulama ikilisi `gpu-build-g8q`; ölçülen ikili g8n değişmedi):** chr22 5 senaryo, her biri 66 OK / 0 FAIL; W05 4 durum doğru, 12 OK; tam grafik bütün VERIFY 66 OK / 0 FAIL, GAF 2647/2647. Gerçek boş kova testinde (150 bazlık grafik, -t 20) VERIFY açıkken 20/20 kova doğrulandı, GAF upstream kipiyle eşit [VALIDATION §6b].

## 12. Compute Sanitizer sonuçları

memcheck, racecheck, initcheck ve synccheck:
- indeks testinde (g8a, g8f ile overlap yolu dahil) 0 hata, 0 sızıntı;
- minimizer testinde (g8d striped/bitmap, g8e çöp hedef) 0 hata.

Kaynak: `runs/gpu-verify/g8a-sanitizer`, `g8d-sanitizer-minimizer`, `g8f-sanitizer-index`.

21 Aralık'ta birim testleri güncel kaynaktan (g8n'in `GpuIndex.cu`/`GpuMinimizer.cu` dosyaları) yeniden derlenip 4 aracın hepsiyle koşuldu: 8/8 temiz, 0 hata, 0 sızıntı, testler PASSED (`runs/gpu-verify/post-g8-tests/sanitizer/summary.txt`). Testler `--quick` kipte: 40 milyon kayıtlık büyük vaka sanitizer altında koşulmuyor ve eşzamanlılık testi 8 iş parçacığı × 5 kova yerine 4 × 3 ile koşuyor. `GaIndexAlt.h` (CPU tarafı) birim testlerinin kapsamında değil; o, tam grafik VERIFY ve boş kova testiyle doğrulanıyor.

## 13. Nsight Compute sonuçları

`ncu --set full`, profil ikilisi `gpu-build-prof-g8n` [NCU]:
- **Bant genişliği sınırında:**
  - onesweep radix sort DRAM %92,6;
  - unpack %92,9;
  - pack<u64> %91,4;
  - histogram %88;
  - MPHF sınıflama %87.
- **Rastgele erişim:**
  - mphfInsert %62,1;
  - place %59,7;
  - mphfRank %47,0;
  - scatterCounts %27,4.
- **Minimizer üretimi:**
  - bitmapEmit SM %70,3, DRAM %20,4, etkin iş parçacığı/warp 11,2;
  - packRuns DRAM %72,9.
- **Sayım çekirdeği:** ölçülemedi. ncu çıktısında süre 0 ve bazı sayaçlar NaN; `summary.v2.txt` bu çağrıyı geçersiz sayıyor ve hiçbir ortalamaya katmıyor. Olası neden ekran watchdog'u (tek çağrı ~0,6 sn, kart ekranı da sürüyor); bunun kesin kanıtı yok.
- **Sayılar ve performans kaybı:** bitmapEmit'teki 11,2 etkin iş parçacığı/warp ve banka çakışması sayısı tek başına bir kayıp yüzdesine çevrilmedi.
- Ayrıntı ve yorum: CUDA_AUDIT.md.

## 14. Nsight Systems sonuçları

Profil g8h [NSYS], profil ikilisi `gpu-build-prof-g8h`. **Bu sayılar g8n'e ait değil.** g8h ile g8n arasında scatter CAS'ının kaldırılması, `PREPARE_SLOTS=2`, Finalize kontrolleri, akış sıfırlama ve `findChains` farkları var:
- **İndeks penceresi:** 11,48 sn.
- **Kova penceresi:** 4,42 sn. GPU meşgul 3,39 sn (çekirdek 2,115 + memcpy 1,233 + memset 0,042; profil sqlite'ından yeniden hesaplandı), yani %77.
- **Aktarımlar:**
  - H2D 17,29 GB @ 23,0 GB/s;
  - D2H 28,4 GB @ 13,9 GB/s.
- **Profilin gösterdiği tek iş parçacıklı CPU adımları:** Finalize kontrolleri 2,1 sn, akış kurulumu 1,89 sn, findChains. Üçü g8k–g8n'de paralelleştirildi.

g8n için nsys profili alınmadı. Son ikilinin GPU zamanları CUDA olay aralıklarıyla her koşuda kaydediliyor [FM]. Bu aralıklar saf çekirdek süresi değil: indeks "çekirdek" aralığı MPHF memset'lerini, D2D kopyayı, seviye başına skaler D2H'leri ve senkronizasyonu da içeriyor. Özet CSV'deki alan adı bu yüzden `*_kernel_span_ms` olarak değiştirildi. Saf çekirdek, memcpy ve memset ayrımı ancak nsys zaman çizelgesinden yapılabilir. D2D baytları sayılmıyor.

## 15. Denenip başarısız olan ya da tutulmayan optimizasyonlar

- **İndeks yüklemesinde parça örtüşmesi** (`GA_GPUIDX_UPLOAD=overlap`): kazanç yok, olay H2D artıyor [AS:g8g].
- **THP önerili hedef:** birleştirme yavaşladı.
- **PREPARE_SLOTS 0 ve 4:** 2'den iyi değil [AS:g8i].
- **`-march=native`:**
  - hizalamada −0,64…−1,04 sn kazanç (assess ve son matris);
  - Finalize kontrolleri native'de daha yavaş (209 → 238 ms);
  - ikili taşınabilir değil, ana sürüm yapılmadı (M7n ayrı kip).

## 16. Benchmark metodolojisindeki düzeltmeler

- **F1:** Amdahl aralık birleşimiyle.
- **F2:** VRAM süreç tepesi (cihaz toplamı değil).
- **F3:** CUDA olay süreleri.
- **F4:** koşu sayısı 127.
- **F5:** G8 kipleri meta veride.
- **F6:** her ikili ayrı dizinde, kaynak arşivi ve SHA-256 ile.
- **Son matris düzeni:**
  - kipler her tekrarda tohumlu karışık sırada;
  - doğrulama kapalı;
  - seri sürerken başka iş yok;
  - koşulan betik arşivde (`runs/gpu-final-main/run_final_matrix.as-run.sh`).
- **PCIe sağlığı:** her koşunun logundan hesaplanıyor. Arıza koşuları otomatik dışlanıyor ve reddediliyor.
- **Ortak kabul kuralı (21 Aralık):** `summarize_final.py` bir koşuyu ancak bütün kontroller geçerse medyana katıyor. Kontroller: `run_gpu.py` kabulü (`index_stats.json`), kip, ikili SHA, VERIFY kapalı, girdi SHA, eksik aşama, GPU istatistiği, sızıntı, PCIe, degraded/fallback, OOM sonrası parti ve GAF (arşive ve aynı ailedeki M1'e; eşit değil / referans yok / araç hatası ayrı). Gerekçeler `exclusion_reasons` sütununda. Yineleme kuralı önceden sabit: listedeki ilk seri kazanır, en hızlı kopya seçilmez. Medyanlar yalnız aynı seri ailesi, yerleşim ve iş parçacığı içinde; oranlar ham medyanlardan. Negatif testler: `gpu/test/test_summarize_final.py`. Gerçek serilerde 40 grubun hepsi öncekiyle aynı çıktı.
- **Kova sınıflaması:** kipe göre (cpu / tam GPU / planlı çok partili / grup / degraded / OOM sonrası / fallback). Önceki sayaç `full=0`'ı saydığı için yalnız CPU'da çalışan M2'yi "20/20 kısmi GPU" gösteriyordu; düzeltildi.
- **Seri betikleri:** alt komut hatası artık çıkış koduna yansıyor (hata 1, PCIe 3); her tekrar açıkça yalnız kendi tekrarını koşuyor (önce önceki tekrarların atlanmasına dayanıyordu); atlanan koşu `SKIPPED` diye yazılıyor; ikililer açıkça seçiliyor.
- **Gürültü:**
  - G8 ikilileri daha çok iş parçacığı kullanıyor; boş makinede de 90–120 bin istemsiz bağlam değişimi görülebiliyor (assess);
  - son matriste M5–M7n en fazla 25,2 bin;
  - M4 chr22 r01 264 bin ile gürültülü [REVIEW].

## 17. Kalan darboğazlar

| Aşama (M7, t20) | Süre | Durum |
|---|---|---|
| Hizalama (DP) | 21,29 sn | İş parçacıkları dengeli (19,0–20,3 sn/iş parçacığı), %91'i DP tablosu. Okuma içi paralellik dar: dilim başına ortalama 44 düğüm ziyareti. GPU'da birebir aynı sonuç için bant ve eşit skor seçimi korunmalı. Tavan: hizalama sıfırlanırsa 38,67 / 17,38 = 2,23×, yarıya inerse 1,38× (iki ayrı senaryo) |
| İndeks | 9,44 sn | g8h nsys profilinde (g8n için yok) minimizer üretimi 5,25 sn (MINGEN; NVTX 5,35 sn), kova penceresi 4,42 sn; g8n'in son matris M7 koşularında MINGEN 4,16–4,21 sn. Raporun ilk sürümündeki "~4,4 sn" kaynakla uyuşmuyordu, GPU %77 meşgul; bant sınırlı çekirdekler tepede (ncu, g8n) |
| GFA yükleme | 4,25 sn | Tek gzip akışını açma ~2,8 sn, tek iş parçacığı |
| Grafik kurma | 3,51 sn | Kalan seri adımlar fc_tips 0,38, fin_replace_edges ~0,5, fin_renumber_ambiguous ~0,3 sn |

## 18. Hâlâ mevcut teknik sınırlamalar

- **PCIe arızası:** RTX 3060'ın PCIe bağlantısı uzun yük altında iki kez Gen1'e düştü (19 Aralık ~16:10, 20 Aralık ~01:23). Çekirdek günlüğünde iz yok; yeniden başlatma düzeltiyor. Donanım ya da BIOS tarafı incelenmeli. Ölçüm betiği artık bu durumda duruyor.
- **PCIe arızasının etkisi:** ilk ölçekleme serisi ve 6 ana koşu geçersiz oldu. Yeniden başlatmadan sonra tekrarlandı; ancak bu koşular ana seriden ~19 saat sonra, aynı ikili ve girdiyle alındı.
- **Ekran watchdog'u:** GPU ekranı da sürüyor (`kernelExecTimeoutEnabled=1`), uzun çekirdekler ncu'da ölçülemiyor.
- **t8 ve VRAM:** t8'de en büyük kovalar (~355 milyon kayıt) için tam GPU yolu 12 GB'a ancak sığıyor. Ana seride sığdı (birkaç koşuda önbellekten karşılanan tek bir `cudaMalloc` hatasıyla). Yeniden koşuda ekran tarafı daha fazla VRAM tutuyordu (bağlam sonrası 414–427 MiB, yeniden başlatmadan önce 373–393 MiB). M4 ve M5'in t8 3. tekrarında iki kova sığmadı ve o kovalarda MPHF ve konumlar CPU'ya düştü (`GPUIDX degraded`, sonuç doğru, süre 197,3 / 169,9 sn). Ölçüm betiği bu koşuları reddetti. Ekranı süren bir kartta t8'in tam GPU yolunda kalması garanti değil. Kalıcı çözüm, tam yol sığmayınca çok partili GPU yoluna geçmek olurdu; uygulanmadı.
- **Kesik gzip:** upstream kısmi yüklüyor, hızlı yol hata veriyor (G5).
- **Denenmeyenler:**
  - D5 (O(1) pencere minimumu), D6 (blok ayarı);
  - rastgele erişimli indeks çekirdeklerinde hedefe göre sıralama;
  - kovalar arası GPU örtüşmesi ve BBHash seviye başına skaler D2H'ler;
  - paralel gzip açma;
  - DP'nin GPU'ya taşınması.

## 19. Güncellenen dosyalar

- **Kaynak** (`benchmark/gpu/`):
  - `src/GpuIndex.cu`, `GaIndexAlt.h`, `GpuMinimizer.cu/.h`, `GaMinimizer.h`, `GaGraphBuild.h`;
  - `patch_graphbuild.py`, `build_gpu.sh`, `run_gpu.py`, `run_g8_checks.sh`;
  - `test/test_gpu_minimizer.cpp`, `test/hostreg/`;
  - 21 Aralık düzeltme turu: `src/GaIndexAlt.h` (VERIFY yolu), `test/test_gpu_index.cpp`, `test/run_sanitizers.sh`, yeni `test/run_empty_bucket.sh`, `test/test_summarize_final.py`, `summarize_final.py`, `summarize_ncu.py`, `run_final_matrix.sh`, `run_final_rerun.sh`, `run_gpu.py`.
- **Yeni betikler:**
  - `run_assess_g8*.sh`, `summarize_assess_g8.py`;
  - `run_final_matrix.sh`, `run_final_rerun.sh`, `summarize_final.py`;
  - `profile_ncu_g8.sh`, `summarize_ncu.py`;
  - `../analysis_amdahl_union.py`, `../build_cpu_gpu_excel.py`.
- **Belgeler:**
  - `gpu/PLAN.md` §13, `REPORT.md` G8;
  - `gpu/CUDA_AUDIT.md`, `gpu/OPTIMIZATION_RESULTS.md`, `gpu/VALIDATION.md`, `gpu/REPRODUCE.md`;
  - `AGENTS.md`;
  - bu rapor.
- **Excel:**
  - `GraphAligner_CPU_GPU_Benchmark.xlsx` (9 sayfa), `GraphAligner_CPU_GPU_Ozet.xlsx` (tek sayfa);
  - eski `GraphAligner_CPU_*.xlsx` dosyaları arşiv olarak değiştirilmedi.
- **Ham veriler:**
  - `runs/gpu-assess-g8*`, `runs/gpu-final-*`;
  - `runs/gpu-verify/g8*`, `final-modes-smoke`, `final-numbers-review`;
  - `runs/gpu-profile/ncu-g8n-*`, `full339-t20-g8h`, `ptxas-g8n.txt`, `pcie-bw`.

## 20. Final ikili ve kaynak konumları

- **Final (taşınabilir):** `benchmark/runs/gpu-build-g8n/GraphAligner.gpu`, SHA-256 3c19cd8d6aee…
  - yamalı kaynak `source/`, `patched-src.tar.gz`, `BUILDINFO.txt`, `SHA256SUMS`.
- **Native:** `benchmark/runs/gpu-build-g8n-native/GraphAligner.gpu` (b66b1d8a9eb1…), kaynakları g8n ile aynı.
- **Profil:** `benchmark/runs/gpu-build-prof-g8n` (glibc + NVTX, aynı kaynak).
- **Doğrulama ikilisi (21 Aralık):** `benchmark/runs/gpu-build-g8q/GraphAligner.gpu` (18b80e52…). Kaynağı g8n'den yalnız `GaIndexAlt.h`'nin VERIFY yolunda farklı. Ölçülmedi; ölçülen yol g8n ile aynı kod. Sonraki bir ölçüm bu kaynakla yapılacaksa g8q kullanılmalı; o zaman `summarize_final.py`'deki `BINARY_SHA`/`MODE_BINARY` tablosuna g8q eklenmeli, yoksa koşular `binary_mismatch` ile dışlanır (bilerek sabit: yanlış ikiliyle alınan koşu sessizce kabul edilmesin). (`gpu-build-g8p` bir yorum değişikliğinden önce derlendi, kullanılmadı.)
- **Geri dönüş noktaları:** önceki ikililer (g7b … g8l) ve `runs/source-snapshots/gpu-g7b-baseline.tar.gz` korunuyor.
- **Upstream:** `GraphAligner/` (3c048f2) değiştirilmedi.

## 21. Yeniden üretim komutları

Tamamı `benchmark/gpu/REPRODUCE.md`'de. Kısaca:

```bash
cd benchmark
GPU_BUILD_JOBS=8 bash gpu/build_gpu.sh runs/gpu-build-<ad>
bash gpu/run_g8_checks.sh runs/gpu-build-<ad>/GraphAligner.gpu runs/gpu-verify/<ad>-chr22 allverify junk-alloc multichunk-multibatch
# birim testleri, sanitizer, boş kova, özet kabul testleri: REPRODUCE.md §4 (build_test.sh ve build_test_minimizer.sh ayrı çağrılır)
gpu/test/pcie/pcie_bw 700 32 3            # pinned H2D ~24 GB/s olmalı
bash gpu/run_final_matrix.sh main && bash gpu/run_final_matrix.sh scaling
python3 gpu/summarize_final.py && python3 build_cpu_gpu_excel.py
```

Son hibrit kip: `GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu GA_GRAPHBUILD_MODE=cpu GA_GFALOAD_MODE=fast GA_INDEXEXTRA_MODE=fast`.

## 22. Kısa sonuç metni

Depo dışında tutuluyor.

## Kabul kriterleri (bölüm 16)

| Kriter | Durum |
|---|---|
| Kaynak temiz derleniyor | Evet: g8n, native, prof derlemeleri rc=0 |
| Birim testleri güncel kaynaktan | Evet: 21 Aralık'ta güncel kaynaktan yeniden derlendi; indeks testi PASSED (0 failure), her vakada beklenen yolu denetliyor; yanlış yola zorlanınca (`TEST_FORCE_PIPELINE=group`) `--quick` kipte 35, tam kipte 64 FAIL, rc=1; minimizer testi üç çekirdekte PASSED |
| Doğruluk problemleri düzeltildi | Evet (§4) |
| Data race giderildi | Evet (A1); racecheck 0 hata |
| Kaynak temizliği | Evet: `live_bytes_after_finish=0` her koşuda |
| Boş kova | Evet (A2); VERIFY yolundaki `log2(0)` da 21 Aralık'ta düzeltildi, gerçek boş kova testi eklendi |
| Sınır kontrolleri | Evet (A4) |
| CUDA hata yönetimi | Evet |
| Compute Sanitizer | Evet: güncel kaynakta 4 araç × 2 test temiz (`--quick`; büyük vaka hariç) (§12) |
| Bellek hiyerarşisi, shared çakışma, yerel bellek/yazmaç, ıraksama | İncelendi: ncu + ptxas (§6, §13) |
| Blok/tile ayarı | Kısmen: occupancy API ile grid; D6 denenmedi |
| Cihaz belleği yeniden kullanımı | Evet (önbellek isabetleri) |
| Pinned bellek | Değerlendirildi (hostreg, PCIe ölçümü) |
| Stream/olay bağımlılıkları, gerçek örtüşme | Ölçüldü: `copy_compute_overlap_ms`, GPU meşgul/boşta |
| Gereksiz senkron/aktarım | Değerlendirildi; B6 hesaplandı, uygulanmadı (§9) |
| Önemli çekirdekler profillendi | Evet, sayım çekirdeği hariç (ncu'da süre 0/NaN, geçersiz sayıldı; olası neden watchdog). g8n için nsys yok, nsys sayıları g8h'ye ait |
| Final CPU referansıyla karşılaştırıldı, GAF tam eşit | Evet |
| CPU-only ve GPU katkıları ayrıştırıldı | Evet (M1–M7) |
| Ölçüm hataları, Amdahl, VRAM tepesi düzeltildi | Evet |
| Yeni seriler arşivlendi | Evet |
| Tekrarlanabilir derleme/koşu | Evet (REPRODUCE.md) |
| Rapor ve Excel güncellendi | Evet (ölçekleme dahil) |
| En iyi doğrulanmış sürüm final seçildi | Evet: g8n (taşınabilir), g8n-native ayrı |
| AGENTS.md güncellendi | Evet |
