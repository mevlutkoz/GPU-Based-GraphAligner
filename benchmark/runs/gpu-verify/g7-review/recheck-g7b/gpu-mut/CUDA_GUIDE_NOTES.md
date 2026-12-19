# NVIDIA CUDA rehberlerinden çıkarılan geliştirme notları

Kaynaklar (16 Aralık 2026'da indirilip okundu):
- [CUDA C++ Best Practices Guide](https://docs.nvidia.com/cuda/pdf/CUDA_C_Best_Practices_Guide.pdf), Release 13.5 (BPG)
- [CUDA Programming Guide](https://docs.nvidia.com/cuda/cuda-programming-guide/pdf/cuda-programming-guide.pdf), Release 13.5 (PG)

Bölüm numaraları bu sürümlere aittir. Aşağıdaki ölçüm sayıları ham loglardan alındı ve tekrar kontrol edildi:
- G1: `runs/gpu-dev/g1-full339-gpu/full-339-all-t20-r01`, kova 8
- G2: `runs/gpu-verify/c2-gpu-full-verify/chr22-384-all-t20-r01`, kova 5

## A. Yöntem ve ölçüm

**APOD döngüsü (BPG 2.2, 8)**
- **Assess:** sıcak noktayı bul ve Amdahl tavanını hesapla (2.2.1, 4.1.3.1).
- **Parallelize:** önce hazır kütüphane kullan (6.1; PG 2.3.5 CCCL/CUB).
- **Optimize:** tek değişiklik yap, ölç, doğrula (2.2.3).
- **Deploy:** sonucu başta hesaplanan tavanla karşılaştır (2.2.4).
- Yüksek öncelikli maddeler bitmeden düşüklere geçilmez (2.3).
- Karar gerçekçi iş yüküyle verilir (4.1.1): geliştirme chr22'de, karar full-339'da.
- Doğruluk: CPU referansıyla karşılaştırma her performans adımında sürer (7.1.1–7.1.2).

**Zamanlama (BPG 9.1; PG 2.5.3.3, 3.1.3)**
- CPU zamanlayıcısıyla ölçerken başta ve sonda senkronizasyon gerekir.
- CUDA event'lerinin çözünürlüğü ~0,5 µs.
- Yalnız bağımlılık kurmak için kullanılan event'ler `cudaEventDisableTiming` ile oluşturulur.

**Bant genişliği (BPG 9.2, yüksek öncelik)**
- Teorik: RTX 3060 için 15 Gbps × 192 bit / 8 = 360 GB/s.
- Etkin: (Br + Bw) / süre.
- "Donanım sınırına yakın" %100 demek değildir. Rehberin örneğinde hizalı kopya tepe değerin ~%88'ine ulaşır (BPG 10.2.1.3).
- Ölçüt: bu kartta basit bir D2D kopya ölçülür, her çekirdek o değere oranlanır.
- PCIe: rehberde pinned aktarım tepe değerin ~%75'i (BPG 10.1.1). Ölçtüğümüz 24–25 GB/s (Gen4 x16) aynı orana denk düşüyor.

**Mevcut çekirdeklerin ölçülen etkin bant genişliği (G1, kova 8, 133,4 M kayıt)**

| Aşama | Hesap | Sonuç | Tepe değere oranı |
|---|---|---|---|
| Açma (unpack) | (1,05 GB okuma + 1,60 GB yazma) / 8,27 ms | ≈ 320 GB/s | %89 |
| Radix sort | 4 geçiş × 24 B/kayıt ≈ 12,8 GB / 45,4 ms | ≈ 282 GB/s | %78 |

İki çekirdek de sınıra yakın. Asıl kayıp etraflarında: bellek ayırma, sayfalanabilir aktarım ve senkronizasyon.

**Araçlar**
- `ncu` bölümleri: SpeedOfLight, MemoryWorkloadAnalysis (request başına sector), Occupancy, LaunchStats (register/spill), WarpStateStats (long scoreboard), SourceCounters.
- Metrik adları `ncu --query-metrics` ile doğrulanmalı.
- `nsys` ortamda yok, kurulmalı. Örtüşme, memcpy türü (Pageable/Pinned) ve `cudaMalloc`/`cudaFree` sürelerini gösterir.
- Derleme zaten `-lineinfo` ile yapılıyor (PG 2.7.4.5).

## B. Kontrol listesi (öncelik sırasıyla)

1. **Host–cihaz aktarımını azalt** (BPG 10.1, 3.2).
   - Kova başına 1 yükleme + 1 indirme: doğru.
   - Çok partili yol girişi her partide yeniden yüklüyor: düzeltilmeli.
2. **Pinned bellek** (BPG 10.1.1; PG 2.6.3).
   - `cudaHostRegister` ağır bir işlem, süresi ölçülmeli.
   - `sink.allocate` dizileri (kilit içinde) ve grup yolu dizileri pinned değil.
3. **Async kopya, stream ve örtüşme** (BPG 10.1.2, 11.5; PG 2.5.6, 2.5.8).
   - Legacy default stream her şeyi serileştirir: non-blocking stream kullanılmalı.
   - Kazanç ≈ tE + tT/nStreams. `asyncEngineCount` sorgulanmalı.
4. **Cihaz belleği** (BPG 10.3; PG 4.3.1, 4.3.4.2).
   - `cudaMalloc`/`cudaFree` pahalı ve senkronlayıcı.
   - Kalıcı arena ya da `cudaMallocAsync` + pool (release threshold `UINT64_MAX`) kullanılmalı.
5. **Coalescing ve hizalama** (BPG 10.2.1; PG 2.3.4.1).
   - Açma, paketleme ve scan iyi.
   - `placeKernel` yazmaları segment içinde ters ardışık (permütasyon), sorun değil.
   - `scatterCountsKernel` rastgele 4 B yazıyor: ölçülmeli.
6. **Shared memory ve bank conflict** (BPG 10.2.3; PG 2.3.3.8).
   - `histogramKernel`: 2¹⁶ bin × 4 B = 256 KiB, sm_86'nın blok başına 99 KB sınırını aşıyor.
   - Seçenekler: 2¹⁴ binlik özel histogram ya da `cub::DeviceHistogram`.
7. **Occupancy ve launch** (BPG 11.1–11.3; PG 2.3.7, 5.4.3.2).
   - 256'lık blokta %100 occupancy için thread başına en fazla 40 register.
   - `__launch_bounds__(256)` ekle, `--resource-usage` ile register ve lmem'i kontrol et. Düşük öncelik.
8. **Register ve local memory** (BPG 10.2.4): `levelHash` için lmem = 0 olduğu doğrulanmalı.
9. **Atomikler** (PG 2.3.5): az kullanılmalı (MPHF eklemesi için C8'e bakın).
10. **Divergence** (BPG 13.1): mevcut çekirdeklerde sorun yok.
11. **Warp primitifleri** (PG 5.4.6): DP ve minimizer çekirdeklerinde kullanılacak.
12. **Salt okunur erişim** (PG 5.4.1.4): `const T* __restrict__` (`ld.global.nc`). Texture önerilmiyor.
13. **CUDA Graphs** (PG 4.2): MPHF seviye döngüsü aday, önce host gidiş-dönüşleri kaldırılmalı.
14. **Komut düzeyi** (BPG 12.1.4–12.1.5): `packKernel`'deki 64 bit bölme, bellek sınırlı olduğu sürece önemsiz.
15. **Hata denetimi** (BPG 17.2): `CK()` + `compute-sanitizer` her sürümde koşulur.

## C. Mevcut koda somut iyileştirmeler (beklenen etkiye göre)

Kanıt (G2, chr22, kova 5):
- Kilit içi süre 16,3 ms. Bunun 9,8 ms'i (%60) bellek ayırma ve serbest bırakma: `plan_ms` 4,4 + `free_ms` 5,4.
- Hesap 3,6 ms.
- H2D 15,8 GB/s, D2H 13,3 GB/s.

| # | İyileştirme | Gerekçe | Doğrulama |
|---|---|---|---|
| C1 | Kalıcı cihaz belleği (init'te bir kez ayrılan arena ya da `cudaMallocAsync` pool). CUB geçici alan sorguları ve kapasite önbelleğe alınır. | BPG 10.3; PG 4.3.1, 4.3.4.2 | `plan_ms + free_ms` → ~0; nsys'te `cudaMalloc`/`cudaFree` kaybolur |
| C2 | D2H hedefleri pinned ve önceden dokunulmuş olur: kalıcı `cudaHostAlloc` staging tamponu ya da kilit dışında önceden ayırma ve dokunma. Grup yolu dizileri de dahil. | BPG 10.1.1; PG 2.6.3 | memcpy "Pinned", ~24 GB/s |
| C3 | Kovalar arası boru hattı: thread başına non-blocking stream, `cudaMemcpyAsync`, mutex yerine bellek slotu semaforu (ör. 2 slot), `cudaStreamSynchronize`. | BPG 10.1.2, 11.5; PG 2.5.6 | nsys'te GPU boşta kalma oranı. C1 ve C2'den sonra yapılır. |
| C4 | MPHF döngüsünde host gidiş-dönüşlerini kaldır: `active` sayısı ve `offset` cihazda tutulur, döngü CUDA Graph'a capture edilir. | PG 4.2, 3.1.3 | `mphf_ms`, çekirdekler arası boşluklar |
| C5 | `placeKernel`: tekil anahtar başına ön hesap, base_j = start[m_j] + C_j − 1 + g_j. Böylece kayıt başına tek gather kalır. Segment dizisinin D2D kopyası kaldırılır. | BPG 10.2.1, 12.2 | ncu DRAM bayt sayısı, `place_ms` |
| C6 | Çok partili yol: paketli girdi bir kez yüklenip tutulur, tek seçim + gather, histogram shared memory'de özelleştirilir. | BPG 10.1; PG 2.3.3.8 | `h2d_bytes`, `hist_ms` |
| C7 | `const __restrict__`, `__launch_bounds__(256)` | PG 5.4.1.4, 5.4.3.2 | SASS'te `LDG.E.CONSTANT`, spill = 0 |
| C8 | MPHF eklemesi: seen ve collision aynı kelimede iç içe ya da L2 persistence. Yalnız ncu tam grafikte MPHF'in kayda değer pay aldığını gösterirse. | PG 2.3.5, 4.15; BPG 10.2.2 | ncu L2 isabet oranı |

Dokunulmamalı: açma (%89) ve CUB sıralama (%78) sınıra yakın.

## D. Gelecek çekirdekler

**DP (bit-paralel bant içi hizalama)**
- Amdahl: tam grafikte tavan 1,06×. Yalnız alt grafikte anlamlı.
- Okuma başına bir warp; okumalar partiler halinde, atomik sayaçlı iş kuyruğuyla dağıtılır (PG 4.14; BPG 11.1.1).
- Bit taşıma `__ballot_sync`/`__shfl_sync` ile. sm_86 verim tablosu (BPG Tablo 5): `popc` 16, `shfl` 32 işlem/saat/SM.
- DPX sm_86'da yalnız emülasyon, yerel destek sm_90'da (PG Tablo 32).
- Grafik cihazda kalıcı tutulur: 2 bit paketli dizi, CSR, SoA, `const __restrict__`.
- Bant durumu shared memory'de tutulur (local memory'e düşmemesi için).
- Doğrulama: `__host__ __device__` ortak fonksiyonlar, `compare_gaf --require-exact`.

**Minimizer çıkarımı**
- Halo'lu shared-memory tile kullanılır (BPG 10.2.3.2), `memcpy_async` ile çift tamponlama (PG 3.2.5, 4.13).
- Pencere minimumu warp shuffle ile hesaplanır, eşitlik kuralı CPU ile birebir aynı tutulur.
- Çıktı: ballot + `__popc` ile warp başına tek atomik, ya da CUB select. Ardından sayım + scan + scatter ile kovalara dağıtılır.
- En büyük fırsat: minimizer'lar cihazda üretilirse K/P'nin H2D aktarımı ve host'taki kova dizileri ortadan kalkar (BPG 10.1, 19.1).
- Tüm kayıtlar 24,5 GiB ve cihaza sığmıyor, bu yüzden kova grupları için birkaç geçişte yeniden hesaplanır.
- Upstream'de kova içi sıra belirsiz olduğu için doğrulama grup içinde multiset eşitliğiyle yapılır.
