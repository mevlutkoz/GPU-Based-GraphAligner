# Yeniden üretim (G8 sonu)

> **Son sürüm (G9, hizalama dahil):** derleme, tek komutluk önce/sonra karşılaştırması ve kendi verisiyle kullanım [README.md](../../README.md) içinde; bütün ortam değişkenleri `benchmark/graphaligner-gpu.sh` içinde. Hizalama kodu için derleme `GA_CXX_EXTRA="-DNDEBUG -march=native -ffp-contract=off"` ister. Ek değişkenler: `GA_ALIGN_MODE=fast`, `GA_ALIGN_NODE=fast`, `GA_ALIGN_GPU=448` (varsayılan kapalı), `GA_ALIGN_VERIFY=1` (GPU tablolarını CPU ile karşılaştırır, yavaş). Aşağısı 1. bölümün belgesidir.

Bütün komutlar depo kökünün altındaki `benchmark/` dizininden çalıştırılır. Upstream GraphAligner (`GraphAligner/`,
commit 3c048f2) değiştirilmez; derleme betiği kaynağı geçici bir dizine kopyalayıp yamaları orada uygular.

## 1. Ortam

- Ubuntu, çekirdek 6.8.0-149-generic; NVIDIA sürücü 595.112.07; RTX 3060 12 GiB (sm_86).
- Conda ortamları: `.graphaligner-build-env` (C++ derleme), `.graphaligner-cuda-env` (CUDA 12.9.1, CUB 2.8.2).
- ISA-L 2.30: `gpu/third_party/isa-l-2.30.0` (SHA-256 paket manifestiyle aynı).
- Girdiler: `inputs/manifest.json` (SHA-256'lar `run_gpu.py` tarafından her koşuda denetlenir).
- PCIe kontrolü (ölçümden önce): `gpu/test/pcie/pcie_bw 700 32 3` → pinned H2D ~24,4 GB/s olmalı.
  19 Aralık'ta bağlantı Gen1'de takılı kaldı (1,6 GB/s); yeniden başlatma düzeltti.

## 2. Derleme

```bash
GPU_BUILD_JOBS=8 bash gpu/build_gpu.sh runs/gpu-build-<ad>                       # ölçülen ikili (jemalloc)
GA_CXX_EXTRA="-march=native -ffp-contract=off" bash gpu/build_gpu.sh runs/gpu-build-<ad>-native
NO_JEMALLOC=1 bash gpu/build_gpu.sh runs/gpu-build-prof-<ad>                       # nsys/ncu/sanitizer için (glibc + NVTX)
```

Her derleme dizininde `GraphAligner.gpu`, `BUILDINFO.txt`, `SHA256SUMS`, `source/` (yamalı kaynak),
`patched-src.tar.gz` ve `scripts/` bulunur. İki derlemenin aynı kaynaktan olduğu `source/` ağaçlarının SHA-256
listeleri karşılaştırılarak gösterilir.

Son ikililer: `runs/gpu-build-g8n` (taşınabilir) ve `runs/gpu-build-g8n-native`; profil `runs/gpu-build-prof-g8n`.

## 3. Kipler (ortam değişkenleri; `run_gpu.py` bayrakları)

| Aşama | Değişken | Değerler (varsayılan kalın) |
|---|---|---|
| İndeks kova kurulumu (G2) | `GA_INDEX_MODE` | **original**, cpu, gpu |
| Minimizer üretimi (G3) | `GA_MINIMIZER_MODE` | **original**, cpu, gpu |
| Grafik kurma (G4, G8 Finalize) | `GA_GRAPHBUILD_MODE` | **original**, cpu |
| GFA yükleme (G5) | `GA_GFALOAD_MODE` | **original**, fast |
| node_offsets/frequencies (G6) | `GA_INDEXEXTRA_MODE` | **original**, fast |
| Minimizer parça örtüşmesi (G7) | `GA_GPUMIN_PIPELINE` | **overlap**, sync |
| Cihaz blok önbelleği (G7) | `GA_GPUIDX_CACHE` | **1**, 0 |
| Minimizer çekirdeği (G8) | `GA_GPUMIN_KERNEL` | g7, striped, **bitmap** |
| Minimizer hedefi (G8) | `GA_GPUMIN_DEST` | zero, **assign**, thp |
| İndeks yüklemesi (G8) | `GA_GPUIDX_UPLOAD` | overlap, **sync** |
| Aynı anda hazırlanan kova (G8) | `GA_GPUIDX_PREPARE_SLOTS` | **2**; 0 = sınırsız |
| Akış dizilerinin sıfırlanması (G8) | `GA_MINSTREAM_ZERO` | **parallel**, serial |
| Doğrulamalar | `GA_*_VERIFY=1` | kapalı |

Son hibrit kip (M7): `--mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast`.

## 4. Doğrulama

```bash
bash gpu/run_g8_checks.sh runs/gpu-build-g8n/GraphAligner.gpu runs/gpu-verify/<ad> \
     allverify junk-alloc multichunk-multibatch prepare-one prepare-unlimited     # chr22-1536, bütün VERIFY + GAF
python3 gpu/run_gpu.py --binary runs/gpu-build-g8n/GraphAligner.gpu --matrix gpu/matrices/full339_t20_once.json \
     --output runs/gpu-verify/<ad>-allverify-full --mode gpu --verify --minimizer-mode gpu --minimizer-verify \
     --graphbuild-mode cpu --graphbuild-verify --gfaload-mode fast --gfaload-verify --indexextra-mode fast --indexextra-verify
python3 compare_gaf.py runs/cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf \
     runs/gpu-verify/<ad>-allverify-full/full-339-all-t20-r01/alignment.gaf --require-exact
```

Birim testleri, sanitizer ve kabul testleri (benchmark/ altından; çıktı dizini daha önce kullanılmamış olmalı). Eski
belgedeki `bash gpu/test/build_test*.sh` yanlıştı: glob iki dosyaya genişliyor ve ikinci dosya adı birinci betiğe
argüman (çıktı dizini) oluyor, minimizer testi hiç derlenmiyordu.

```bash
# Etkileşimli kabuğu kapatmamak için alt kabukta: ilk hatada durur, çıkış kodu 0 değilse bir adım başarısız
( set -euo pipefail
out=$(mktemp -d "$PWD/runs/gpu-verify/post-g8.XXXXXXXX")
bash gpu/test/build_test.sh "$out/bin"                   # GpuIndex birim testi
bash gpu/test/build_test_minimizer.sh "$out/bin"         # GpuMinimizer birim testi
"$out/bin/test_gpu_index"                                # her vakada beklenen yol (tam/grup, parti, retries) denetleniyor
if TEST_FORCE_PIPELINE=group "$out/bin/test_gpu_index" --quick; then echo "HATA: mutant yakalanmadı"; false; fi   # testin testi
for kernel in g7 striped bitmap; do GA_GPUMIN_KERNEL="$kernel" "$out/bin/test_gpu_minimizer"; done
TEST_BIN="$out/bin" bash gpu/test/run_sanitizers.sh "$out/sanitizer"   # 4 araç × 2 test, --quick; hata varsa rc=1
bash gpu/test/run_empty_bucket.sh runs/gpu-build-<ad>/GraphAligner.gpu "$out/empty-bucket"   # gerçek boş kova
python3 gpu/test/test_summarize_final.py "$out/summarize-fixtures"     # özet betiğinin kabul kuralları (negatif testler)
echo "hepsi geçti: $out" )
```

`run_g8_checks.sh` 21 Aralık'tan beri herhangi bir senaryo başarısızsa (rc ≠ 0, GAF farkı ya da eksik, FAIL satırı, hiç OK
satırı yok) 1 ile çıkıyor; `summary.txt`'nin son satırı `overall:`.

## 5. Ölçüm

```bash
bash gpu/run_final_matrix.sh main      # 8 kip × (chr22-384, chr22-1536 t20; full-339 t20, t8) × 3 tekrar, iç içe
bash gpu/run_final_matrix.sh scaling   # M7, M7n × (full-339 t4/t12/t16, full-1536 t20) × 3 tekrar
python3 gpu/summarize_final.py         # runs/gpu-final-runs.csv (koşu başına), runs/gpu-final-summary.csv (medyanlar)
```

- İkililer açıkça seçilir: `BIN_OVERRIDE=... BIN_NATIVE_OVERRIDE=... OUT_OVERRIDE=runs/<yeni-seri>`; varsayılan ölçülen
  g8n / g8n-native. Seçilen ikililer ve betiklerin SHA-256'sı `inputs.sha256`'ya, yollar `order.log`'a yazılır.
- Çıkış kodu: PCIe kontrolü başarısızsa 3 (seri durur), herhangi bir `run_gpu.py` çağrısı başarısızsa 1 (seri sürer,
  başarısızlar `order.log`'un son satırında). Her tekrar `--repetition-from N --repetitions N` ile yalnız o tekrarı
  koşar; var olan bir koşu atlanırsa `run_gpu.py` `SKIPPED` yazar ve `order.log`'a uyarı düşer.
- Kabul: `summarize_final.py` bir koşuyu ancak bütün kontroller geçerse medyana katar. Gerekçeler
  `gpu-final-runs.csv` → `exclusion_reasons` sütununda; liste betiğin başındaki açıklamada. Medyanlar yalnız aynı seri
  ailesi, yerleşim ve iş parçacığı sayısı içinde alınır; oranlar ham medyanlardan hesaplanır.

Ölçüm sırasında makinede başka iş çalıştırılmaz. Gürültü göstergesi: her koşunun `metrics.json` dosyasındaki
`involuntary_switches`. G8 ikilileri daha çok iş parçacığı kullandığından boş makinede de 90–120 bin görülür;
eski ikililerin 24–35 bin değeriyle karşılaştırılmaz.

## 6. Profil

```bash
bash gpu/profile_nsys.sh ...                               # nsys, NVTX aralıkları (profil ikilisi)
bash gpu/profile_ncu_g8.sh minimizer index index2 count    # ncu --set full; sudo gerekmez (RmProfilingAdminOnly=0)
python3 gpu/summarize_ncu.py runs/gpu-profile/ncu-g8n-<x>/raw.csv
```

ncu ASCII yoldaki kopyadan çalıştırılır (`/home/ubuntu/.local/nsight-compute-2025.2.1/ncu`); CSV dışa aktarımı
`LC_ALL=C` ile yapılır (Türkçe yerel ayarda sayılar "11.557.649" biçiminde gelir).
