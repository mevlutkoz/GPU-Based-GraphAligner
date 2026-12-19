# GPU-Based-GraphAligner

[GraphAligner](https://github.com/maickrau/GraphAligner)'ın (Rautiainen ve Marschall, 2020) CPU'da ayrıntılı ölçülmesi ve ölçümde öne çıkan darboğazların CUDA ile hızlandırılması.

Çalışmanın sırası: makale incelemesi → CPU benchmark'ı → darboğazların GPU'ya taşınması → CPU–GPU karşılaştırması. Upstream kod `GraphAligner/` altında submodule olarak, `3c048f2` commit'ine sabit. Yapılan değişiklikler upstream'e derleme sırasında yama olarak uygulanır (`benchmark/gpu/patch_*.py`).

## Sonuçlar

Tam HPRC CHM13 SV pangenom grafiği, 339 ONT okuması (HG00096), `-x vg`. Değerler 3 tekrarın medyanı. Her seri kendi CPU kontrolünü aynı tekrarlarda, iç içe ölçtü.

| Adım | Ne değişti | 20 çalışan | 8 çalışan | Seri |
|---|---|---|---|---|
| G2 | İndeks kova kurulumu GPU'da (sıralama, BBHash, konum dizileri) | 348,15 → 191,55 sn (1,82×) | 454,75 → 214,07 sn | `runs/gpu-timing/` |
| G3 | + minimizer üretimi GPU'da | 346,27 → 149,23 sn (2,32×) | 453,40 → 159,04 sn (2,85×) | `runs/gpu-timing-g3/` |
| G4 | + grafik kurma: çok iş parçacıklı CPU hızlı yolu | 345,38 → 71,01 sn (4,86×) | 450,63 → 80,47 sn (5,60×) | `runs/gpu-timing-g4/` |

- İndeks aşaması (20 çalışan): 221,99 → 25,05 sn.
- **Sürüyor (G5–G8):** GFA yükleme (ISA-L ile açma, paralel kodlama), indeksteki seri adımlar, GPU bellek yönetimi ve aktarım örtüşmesi, yeni minimizer çekirdeği. Hepsi uygulandı ve doğrulandı (GAF tam eşit). Son zamanlama serisi henüz koşulmadı. Uçtan uca süreler o seriden sonra eklenecek. Ayrıntı: `benchmark/gpu/PLAN.md` bölüm 10–13.
- **Doğruluk:** her zamanlama koşusunun GAF çıktısı CPU referansıyla birebir aynı (`compare_gaf.py --require-exact`; G3'te 36/36, G4'te 27/27). Tam grafikte GPU'nun ürettiği 2.195.162.877 minimizer kaydı 20 kovanın 20'sinde upstream ile aynı küme. Birim testleri 15/15, compute-sanitizer 0 hata.
- **Profil:** Nsight Systems ve Nsight Compute sonuçları `benchmark/runs/gpu-profile/` altında. Radix sort ve konum paketleme çekirdekleri DRAM bant genişliğinin %86–88'inde.

Ayrıntılar:
- [`benchmark/REPORT.md`](benchmark/REPORT.md): CPU benchmark'ı ve GPU sonuçları
- [`benchmark/gpu/PLAN.md`](benchmark/gpu/PLAN.md): tasarım ve sonuç günlüğü
- [`benchmark/GraphAligner_GPU_Rapor.md`](benchmark/GraphAligner_GPU_Rapor.md): ara rapor

## Donanım ve yazılım

- Intel i7-12700F (8P + 4E, 20 mantıksal), 125 GiB RAM, Ubuntu 22.04, çekirdek 6.8.0
- NVIDIA RTX 3060 12 GiB, sürücü 595.112.07, CUDA Toolkit 12.9.1, `sm_86`

## Dizin yapısı

```
benchmark/
  *.py                  CPU koşu, toplama, denetim, GAF karşılaştırma, Excel üretimi
  cpu_*_matrix.json     her CPU ölçüm serisinin deney matrisi
  inputs/               chr22 alt grafiği, 384/1536 okumalık FASTA'lar, manifest (SHA-256)
  profile/              A0 aşama profili (enstrümantasyon ve betikler)
  gpu/
    src/                CUDA ve C++ kaynakları (GpuIndex.cu, GpuMinimizer.cu, Ga*.h)
    patch_*.py          upstream'e uygulanan yamalar
    build_gpu.sh        derleme
    run_gpu.py          koşu
    run_timing*.sh      zamanlama serileri
    test/               birim testleri
    third_party/        ISA-L 2.30.0 (gzip çözme)
  runs/                 tüm ölçüm ve doğrulama koşularının ham kayıtları
data/HG00096/           339 okumalık pilot FASTA (tam grafik koşularının girdisi)
GraphAligner/           upstream (submodule, 3c048f2)
```

Depoda olmayanlar:
- **Derlenmiş ikililer:** SHA-256 değerleri her serinin `environment.json` dosyasında. Kaynaktan yeniden derlenebilir.
- **GAF çıktıları:** yer kazanmak için `.gaf.gz` olarak sıkıştırıldı. `compare_gaf.py` ile kullanmadan önce `gunzip -k` ile açın.
- **Büyük girdiler:** aşağıdaki "Veri" bölümüne bakın.

## Veri

| Dosya | Kaynak | SHA-256 |
|---|---|---|
| `hprc-v2.0-mc-chm13.sv.gfa.gz` (proje kökü, 897 MB) | [HPRC veri kataloğu](https://data.humanpangenome.org/alignments) | `550ee634…f092` |
| `data/HG00096/HG00096.t2t.cram` (+ `.crai`) | [1kg-ont-vienna](https://github.com/1kg-ont-vienna/sv-analysis#data-collection) | |

CRAM yalnız `prepare_inputs.py` ile okuma kümelerini yeniden çıkarmak için gerekli. Hazır FASTA'lar depoda. Tam SHA-256 değerleri `benchmark/inputs/manifest.json` içinde.

## Derleme

```bash
git clone --recursive https://github.com/mevlutkoz/GPU-Based-GraphAligner.git
cd GPU-Based-GraphAligner

# 1. Upstream'i derle (CPU referansı; GPU derlemesi buradaki obj/ dosyalarını kullanır)
mamba create --prefix "$PWD/.graphaligner-build-env" \
  --file GraphAligner/CondaEnvironment_linux.yml \
  --override-channels -c conda-forge -c bioconda -y
build_env="$PWD/.graphaligner-build-env"
CPLUS_INCLUDE_PATH="$build_env/include:$build_env/include/bamtools" \
  LIBRARY_PATH="$build_env/lib" \
  conda run --no-capture-output --prefix "$build_env" \
  make -C GraphAligner -j 8 bin/GraphAligner

# 2. CUDA ortamı
mamba create --prefix "$PWD/.graphaligner-cuda-env" --override-channels \
  --channel-priority flexible -c nvidia/label/cuda-12.9.1 -c nvidia -c conda-forge \
  cuda-toolkit=12.9.1 -y

# 3. GPU ikilisi (sm_86 için; başka GPU'da build_gpu.sh içindeki -arch değerini değiştirin)
bash benchmark/gpu/build_gpu.sh benchmark/runs/gpu-build-local
```

Profil ikilisi için (Nsight altında jemalloc çöktüğünden): `NO_JEMALLOC=1 bash benchmark/gpu/build_gpu.sh <dizin>`.

## Çalıştırma ve doğrulama

```bash
# CPU ölçüm serisi
python3 benchmark/run_cpu.py --matrix benchmark/cpu_matrix.json --output benchmark/runs/<seri>
python3 benchmark/summarize_cpu.py --runs benchmark/runs/<seri>

# GPU zamanlama serileri
bash benchmark/gpu/run_timing_g4.sh

# İki GAF çıktısını karşılaştır
python3 benchmark/compare_gaf.py cpu.gaf gpu.gaf \
  --graph benchmark/inputs/hprc-chm13-chr22.gfa.gz --check-paths --require-exact
```

Tam grafik koşusu ~30 GiB RAM kullanır. Ölçüm sırasında makinede başka ağır iş çalıştırmayın.

## Lisans

GraphAligner MIT lisanslıdır (`GraphAligner/LICENSE.md`). ISA-L BSD-3 lisanslıdır (`benchmark/gpu/third_party/isa-l-2.30.0/licenses/LICENSE`).
