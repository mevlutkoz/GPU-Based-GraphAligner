# Doğrulama özeti (G2–G8)

Bu belge her hızlandırmanın upstream GraphAligner (3c048f2) ile aynı sonucu verdiğinin kanıtlarını toplar. Ölçüt:
GAF çıktısı `compare_gaf.py --require-exact` ile kayıt kayıt aynı (satır sırası iş parçacıkları yüzünden değişebilir,
sıralanmış içerik aynı), ayrıca her aşamanın iç verisi upstream koduyla alan alan karşılaştırılır.
Bir doğrulama başarısız olursa koşu sıfırdan farklı çıkış koduyla biter (`run_gpu.py`, `run_g8_checks.sh`).

## 1. Aşama içi doğrulama anahtarları

| Anahtar | Ne karşılaştırılır | Referans |
|---|---|---|
| `GA_INDEX_VERIFY=1` (IDXVERIFY) | Her kovada anahtar, frekans, başlangıç ofseti ve konumlar, **sıra dahil** | upstream `initMinimizers` (aynı süreçte) |
| `GA_MINIMIZER_VERIFY=1` (MINSTREAMCHECK, MINVERIFY, MINORDER) | Akış düzeni 7,67 milyar konumda; kova kayıt kümesi; kova içi sıra | upstream üretici |
| `GA_GRAPHBUILD_VERIFY=1` (GBUILDVERIFY nodes / finalize) | AlignmentGraph'ın bütün alanları (chainNumber, chainApproxPos dahil) | upstream düğüm döngüsü + upstream Finalize (`forceUpstream`, g8m'den beri findChains ve son kontroller de upstream yoldan) |
| `GA_GFALOAD_VERIFY=1` | GfaGraph alanları | upstream `LoadFromFile` |
| `GA_INDEXEXTRA_VERIFY=1` | node_offsets ve frequencies | upstream seri kod |

Tam grafikte bütün anahtarlar açıkken 66 `result=OK` satırı beklenir.

## 2. Tam grafik doğrulamaları (full-339, t20, bütün VERIFY açık, GAF referansı `runs/cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf`)

| İkili | Dizin (`runs/gpu-verify/`) | OK / FAIL | GAF `--require-exact` | Bağımsız yeniden sayım |
|---|---|---|---|---|
| g8d | `g8d-allverify-full` | 66 / 0 | rc=0 (2647/2647) | g8-review |
| g8g | `g8g-allverify-full` | 66 / 0 | rc=0 | – |
| g8i | `g8i-allverify-full` | 66 / 0 | rc=0 | g8hl-review |
| g8k | `g8k-allverify-full` | 66 / 0 | rc=0 | g8hl-review |
| g8l | `g8l-allverify-full` | 66 / 0 | rc=0 | g8hl-review |
| g8l-native | `g8l-native-allverify-full` | 66 / 0 | rc=0 | g8hl-review |
| g8n | `g8n-allverify-full` | 66 / 0 | rc=0 | – |
| g8n-native | `g8n-native-allverify-full` | 66 / 0 | rc=0 | – |

Hepsinde fallback/degraded satırı yok, `live_bytes_after_finish=0`.

## 3. chr22 senaryoları (`gpu/run_g8_checks.sh`, chr22-1536 t20, bütün VERIFY + GAF tam eşitlik)

Senaryolar: allverify, multichunk-multibatch (küçük parça/parti sınırları), sync-nocache, group, kernel-g7/striped/bitmap,
dest-zero/thp/assign-sync, upload-sync/overlap-multichunk, prepare-unlimited/one, minstream-serial, junk-alloc
(`MALLOC_CONF=junk:alloc`: yeni ayrılan bellek 0xa5 ile dolu, eksik sıfırlama görünür olur).

| İkili | Dizin | Senaryo sayısı | Sonuç |
|---|---|---|---|
| g8a | `g8a-chr22` | 4 | hepsi rc=0, GAF tam eşit |
| g8d | `g8d-chr22` | 7 | aynı |
| g8e / g8f | `g8e-chr22`, `g8f-chr22` | 6 / 5 | aynı |
| g8g | `g8g-chr22` | 9 | aynı |
| g8i, g8j, g8j-native, g8k, g8l, g8l-native | ilgili dizinler | 1–3 | aynı |
| g8m | `g8m-chr22` | 1 | aynı (findChains upstream'le eşit, 109 → 48 ms) |
| g8n | `g8n-chr22` | 5 (allverify, junk-alloc, multichunk-multibatch, prepare-one, prepare-unlimited) | aynı |
| g8n-native | `g8n-native-chr22` | 1 | aynı |

Son matristen önce 8 kipin hepsi chr22-384'te bir kez koşuldu (`runs/gpu-verify/final-modes-smoke/`): her kipte
istenen aşamalar etkin (GPUIDX, MINGEN, GBUILDFAST, GFALOADFAST, INDEXEXTRA satırları) ve 8/8 GAF
`runs/cpu-baseline/chr22-384-all-t20-r01/alignment.gaf` ile tam eşit.

## 3b. W05 sentetik test (son ikililer)

`validate_synthetic.py` (bilinen yollar, ters okuma, eşit skorlu alternatif), bütün hızlı yollar ve bütün VERIFY açık:
`runs/gpu-verify/g8n-w05-final`, `g8n-native-w05-final`. İkisinde de rc=0, 4 durum beklenen yolda
(forward `>1>2>4`, reverse `<4<2<1`, alternative `>1>3>4`, equal_score `>4>6`), 12 OK / 0 FAIL; GPUIDX, MINGEN gpu,
GBUILDFAST, GBUILDCHAINS, GFALOADFAST, INDEXEXTRA satırları mevcut.

## 4. Birim testleri, sanitizer

- Minimizer birim testi (`gpu/test/test_gpu_minimizer.cpp`): üç çekirdekle 31/31 (bitmap 32/32). Hedef diziler
  çöp (0xA5…) ile doldurulup sıfırlanmayan kelime kontrol ediliyor; OOM durumunda yarı parça ve bitmap → striped
  geçişi test ediliyor.
- İndeks birim testi ve compute-sanitizer: memcheck, racecheck, initcheck, synccheck 0 hata, 0 sızıntı
  (`g8a-sanitizer`, `g8d-sanitizer-minimizer`, `g8f-sanitizer-index`).

## 5. Mutasyon ve negatif testler

Kod bilerek bozulup doğrulamanın yakaladığı gösterildi.

| Mutant | Yakalayan | Kaynak |
|---|---|---|
| ballot_index, striped/bitmap_inclusive, lane_mask_inclusive, halo_short | minimizer birim testi | `g8-review/REVIEW.md` §3 |
| bitmap_read_index | g8g'den beri "passes disagree" abort (önce heap bozulması) | g8-review bulgu 1, düzeltme g8g |
| scan_exclusive | indeks birim testi (illegal address) | g8-review |
| corrupt_dup (yinelenen MPHF sırası) | CAS'sız sürümde toplam kontrolü (`total=999 n=1000`, rc=134); tam grafikte `total=2677862 n=2678516` | g8-review, g8hl-review |
| corrupt_rank | sıra koruması / aralık kontrolü | g8-review |
| run_gpu fallback'i yok sayan | run_gpu kontrolü (rc=1) | g8-review |
| "her zaman OR" birleştirme | birim testi 18 FAIL | kendi testim (g8e) |
| poke_seq / poke_invalid / poke_slotStart (akış dizisine hata) | MINSTREAMCHECK / slot sayısı kontrolü | g8hl-review |
| skip_seq / skip_invalid (sıfırlama atlanır) | normal koşuda **yakalanmıyor** (sıfır sayfa); junk:alloc altında MINSTREAMCHECK yakalıyor → `junk-alloc` senaryosu eklendi | g8hl-review L1 |
| Finalize son kontrollerinde bir assert'in bozulması (iki farklı mutant + benimki) | assert abort, rc=134 (cpu kipinde) | g8hl-review, kendi testim |
| findChains birleştirme sırası ters | GBUILDVERIFY `chainNumber FAIL` + GAF farklı | kendi testim (g8m) |
| `GA_GPUIDX_PREPARE_SLOTS=abc` | abort rc=134 + açıklayıcı mesaj | g8n negatif test |
| OOM enjeksiyonu (`GA_GPUIDX_FAULT_OOM`, `GA_GPUMIN_FAULT_OOM`) | yarı kapasite / CPU fallback, loglu; run_gpu fallback'te rc=1 | g8a, g8-review |

## 6. Zamanlama serilerinde GAF

Bütün değerlendirme serilerinde (`runs/gpu-assess-g8{d,g,i,j,l,l-native,n,n2}`) her koşunun GAF'ı referansla tam
eşit; g8hl-review 36/36 assess koşusunu bağımsız olarak yeniden saydı. Son matris (`runs/gpu-final-main`,
`runs/gpu-final-scaling`): 120 koşunun hepsinde (yeniden koşular ve ölçeklemeyle 150/150) GAF arşivdeki upstream çıktısıyla tam eşit, her iş yükünde tek
`sorted_gaf_sha256` (bağımsız: `runs/gpu-verify/final-numbers-review/compare_gaf.log`).

## 6b. G8 sonrası düzeltme turu (21 Aralık 2026; dış inceleme `benchmark/G8_INCELEME_VE_UYGULAMA_PROMPTU.md`, depoda değil)

Bütün kanıtlar `runs/gpu-verify/post-g8-tests/` altında. Ölçülen ikili değişmedi (g8n); kaynak değişikliği yalnız
VERIFY yolunda, doğrulama ikilisi `runs/gpu-build-g8q` (SHA-256 18b80e52…, kaynağı g8n'den yalnız `GaIndexAlt.h`'de farklı).

| Konu | Ne yapıldı | Sonuç |
|---|---|---|
| `log2(0)` (VERIFY referansı, `GaIndexAlt.h`) | Boş kova için genişlik açıkça 64; n ≥ 1 için upstream ifadesi bağımsız kopya olarak korunuyor | `log2zero-probe`: gcc 14.1 -O3, çalışma zamanında n=0 → genişlik 64 (kodda iddia edilip kanıtı kayıp olan sonuç artık ölçülü); UBSan n=0'da "-inf unsigned char aralığı dışında" yakalıyor, n=5'te temiz; n=1023/1024/1025 → 10/11/11 |
| Gerçek boş kova | `gpu/test/run_empty_bucket.sh`: 150 bazlık tek düğüm, -t 20 | `empty-bucket-g8q`: gpu/cpu kiplerinde 1/20 kova boş; VERIFY açıkken 20/20 IDXVERIFY OK (boş kova dahil), 3 kipin GAF'ı upstream kipiyle tam eşit |
| Birim testi beklenen yol | `test_gpu_index.cpp`: her vakada beklenen tam/grup, parti sayısı aralığı ve retries denetleniyor; ikinin kuvvetleri çevresi (3…65537) ve aynı konumlar eklendi; `failures` sayacı atomik (eşzamanlılık testinde yarış vardı) | PASSED: 0 failure(s) (bağımsız incelemede yeniden koşuldu). `TEST_FORCE_PIPELINE=group` (her vaka yanlış yola): `--quick` 35 FAIL, rc=1 (`mutant_force_group.log`); tam kip 64 FAIL, rc=1 (`post-g8-review`). Yalnız bu yön mutasyonla sınandı. "OK" satır sayısı vaka sayısı değil: eşzamanlılık testinin çıktısı iç içe geçiyor |
| Minimizer birim testi | g7 / striped / bitmap | üçü PASSED (0 failures) |
| Sanitizer | `run_sanitizers.sh` artık rc, PASSED satırı ve sanitizer hata sayısını denetleyip başarısızlıkta 1 ile çıkıyor | 4 araç × 2 test, `--quick` (40M vaka yok, eşzamanlılık 4 × 3): 0 hata, 0 sızıntı, PASSED (`sanitizer/summary.txt`); sahte CUDA programlarıyla her koşul ayrı ayrı yakalanıyor (`script-failpaths`) |
| chr22 (g8q) | 5 senaryo, bütün VERIFY | her biri 66 OK / 0 FAIL, GAF tam eşit (`g8q-chr22`) |
| W05 (g8q) | bütün hızlı yollar + VERIFY | 4 durum beklenen yolda, 12 OK (`g8q-w05`) |
| Tam grafik (g8q) | full-339 t20, bütün VERIFY | 66 OK / 0 FAIL (IDXVERIFY 20, MINVERIFY 20, MINORDER 20, MINSTREAMCHECK, GBUILDVERIFY 2, GFALOADVERIFY, INDEXEXTRAVERIFY 2), GAF 2647/2647, `live_bytes_after_finish=0` (`g8q-allverify-full`) |
| Özet kabul kuralları | `summarize_final.py`: gerekçe listesi (`exclusion_reasons`), GAF eşit değil / referans yok / araç hatası ayrı, `index_stats.json` zorunlu (run_gpu.py'nin kabul işareti), kip/ikili/VERIFY/girdi SHA kontrolü, sızıntı, `.pcie-degraded` dizinleri, seri ailesi içinde yineleme kuralı, kova sınıflaması (cpu / tam GPU / çok partili / grup / degraded / OOM sonrası / fallback), medyan grubunda aile + yerleşim | `test_summarize_final.py`: 23 bozuk/temiz sahte koşu beklenen gerekçeyle sonuçlandı, PASSED (`test_summarize_final.log`); gerçek serilerde 40 grubun medyanları öncekiyle aynı (gösterim yuvarlamasının ötesinde 0 fark), 118 kabul / 32 ret değişmedi (`summary-before/`) |
| Seri betikleri | `run_final_matrix.sh`: hata 1, PCIe 3, eksik ikili 2 ile çıkıyor; tekrar `--repetition-from N --repetitions N`; ikililer `BIN_OVERRIDE`/`BIN_NATIVE_OVERRIDE`; `run_gpu.py` atlanan koşuyu `SKIPPED` yazıyor | bozuk matris → rc=1, eksik ikili → rc=2 (`script-failpaths/summary.txt`) |

**Bağımsız inceleme** (`runs/gpu-verify/post-g8-review/REVIEW.md`): yüksek önemde bulgu yok; ham dosyalardan medyanlar
(M1 340,2234, M7 38,6689, t8 M4 181,3431 / M5 149,9365, n=2), 118 kabul / 32 ret, kova sınıfları, g8q–g8n kaynak farkı,
log2(0) düzeltmesinin n ≥ 1'de upstream'le aynılığı, testler ve GAF'lar yeniden üretildi. Bulgular ve yapılanlar:
- Orta: `run_empty_bucket.sh` hata sayımı `grep -ci FAIL` yerele bağlıydı (C yerelinde `register_failures=0`'ı sayıp temiz
  koşuyu FAIL gösteriyordu; tr_TR'de I/ı katlaması yüzünden geçiyordu). Büyük/küçük harf duyarlı, `LC_ALL=C`,
  `result=FAIL|FAILED|MISMATCH` yapıldı; yayımlanan kanıt geçerli (tr_TR yeniden koşusu aynı).
- Orta: rapor §17'deki "minimizer ~4,4 sn" g8h kaynağıyla uyuşmuyordu (5,25 sn); düzeltildi.
- Düşük, düzeltildi: "92 vaka" ifadesi (OK satırı sayısı, çıktı iç içe), mutantın `--quick` olduğu, sanitizer `--quick`'in
  eşzamanlılık testini de küçülttüğü, kova penceresinde memset 0,042 sn, "120 koşu" (150/150), ncu watchdog ifadesi (olası
  neden), `run_g8_checks.sh` hep 0 ile çıkıyordu, REPRODUCE'daki `set -e`/`exit` etkileşimli kabuğu kapatıyordu,
  `run_final_matrix.sh` `cd`'den sonra `$0`'ı özetliyordu.
- Düşük, belgelendi: `summarize_final.py` ikili SHA'larını sabit tutuyor (g8q ile ölçüm yapılırsa tabloya eklenmeli);
  birim testinde eşzamanlı `setenv`/`getenv` yarışı (bu turdan önce de vardı, düzeltilmedi).

**Yapılmayanlar** (kapsam dışı bırakıldı, kullanıcı kararı): minimizer sayım/üretim uyuşmazlığının yazmadan önce
denetlenmesi (`GpuMinimizer.cu` ~934–946; bugün yazmadan sonra, host tarafında denetleniyor), scatter'da hatalı MPHF için
tanı sürümü, VRAM/pinned bütçesi, D2D bayt sayacı, yeni nsys/ncu profilleri.

## 7. Bilinen farklar ve sınırlar

- Kesik gzip girdisinde upstream sessizce kısmi yüklüyor, hızlı GFA yolu hata verip duruyor (G5).
- `-march=native -ffp-contract=off` ikilileri yalnız bu işlemci ailesinde çalışır. Sonuçları tam eşit (FMA kapalı,
  fast-math yok).
- Upstream'de `assert()` açık (NDEBUG tanımlı değil); hızlı yollar bu kontrolleri kaldırmadı, paralel çalıştırdı.
