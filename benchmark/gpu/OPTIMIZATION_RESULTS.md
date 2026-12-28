# Optimizasyon sonuçları (G8)

> Bu belge hizalama hızlandırılmadan önceki durumu (1. bölüm) anlatır. Güncel toplam sonuçlar: [`G9_FINAL_RAPOR.md`](../G9_FINAL_RAPOR.md).

Her adım için: neden (profil kanıtı), ne yapıldı, ölçülen sonuç, doğrulama, karar. Değerlendirme serileri (assess)
tam grafik full-339, t20, doğrulama kapalı, kipler/ikililer iç içe, 3 tekrar; medyan ve [min–max] verilir. Sayılar
ilgili serinin `assess_summary.csv` dosyasından (bağımsız yeniden sayım: `runs/gpu-verify/g8hl-review/REVIEW.md`).
Makinede TeamViewer ve VS Code açıktı; mutlak süreler son matristen alınır (§1), assess serileri yalnız aynı seri
içindeki karşılaştırma için kullanılır.

## 1. Son matris (`runs/gpu-final-main`, 20 Aralık 23:21–01:35)

İkililer `runs/gpu-build-g8n` (M1–M7) ve `runs/gpu-build-g8n-native` (M7n); kip tanımları `gpu/run_final_matrix.sh`.
Doğrulama kapalı, kipler her tekrarda farklı (tohumlu) sırada iç içe (`runs/gpu-final-main/order.log`), 3 tekrar.
Özet `runs/gpu-final-summary.csv` (`gpu/summarize_final.py`); bağımsız yeniden hesap `runs/gpu-verify/final-numbers-review/`.
VRAM = süreç tepesi (GPUMIN `process_peak_mib`, GPUIDX `process_reserved_peak_mib`/`peak_reserved_mib` en büyüğü).
GAF = `compare_gaf.py --require-exact`, CPU arşivindeki upstream çıktısına göre.

**PCIe olayı:** 01:23 civarında GPU bağlantısı yine Gen1'e düştü (logdaki H2D ~1,5 GB/s). M4'ün 3. tekrarı (4 koşu) ve
M5'in full-339 3. tekrarı (2 koşu) dışlandı. Ölçekleme serisinin tamamı (`runs/gpu-final-scaling`) bu durumda
alındı ve kullanılmıyor. M1/M2 GPU kullanmadığı için etkilenmedi.

**Yeniden koşu (20 Aralık 20:31–21:13, yeniden başlatmadan sonra, aynı ikili ve matris):**
- `runs/gpu-final-main-rerun`: M4 r3 chr22-384 / chr22-1536 geçerli.
- M4 ve M5 full-339 t8 r3 reddedildi: `GPUIDX degraded reason=full_pipeline_does_not_fit`, en büyük 2 kova VRAM'e sığmadı. Bağlam sonrası VRAM kullanımı 414–427 MiB, yeniden başlatmadan önce 373–393 MiB; ana seride de M4 r01/r02, M5 r03 ve M6 r03'te birer OOM olayı vardı ama tam yol sığdı. Sığmayan kovalarda MPHF ve konumlar CPU'da; GAF doğru, süre 197,3 / 169,9 sn. Bağımsız kontrol: `runs/gpu-verify/rerun-scaling-review/`.
- Sığana kadar yeniden denenmedi (sonuç seçmek olurdu); t8'de M4/M5 n=2.
- `runs/gpu-final-main-rerun2`: o çağrı durduğu için koşmayan M4 ve M5 full-339 t20 r3.
- `runs/gpu-final-scaling2`: ölçekleme serisi, §1b. Her kipten önce PCIe 23,4–24,4 GB/s.

### full-339, 20 iş parçacığı
| Kip | n | Duvar medyan [aralık] (sn) | Yükleme | Kurma | İndeks | Hizalama | RSS (GiB) | VRAM (MiB) | Hızlanma | GAF |
|---|---|---|---|---|---|---|---|---|---|---|
| M1 | 3 | 340,22 [338,87–350,03] | 17,27 | 80,52 | 221,39 | 20,95 | 30,18 | 0 | 1,00× | 3/3 |
| M2 | 3 | 108,93 [108,29–109,39] | 4,25 | 3,52 | 79,58 | 21,36 | 46,71 | 0 | 3,12× | 3/3 |
| M3 | 3 | 185,96 [184,43–185,98] | 17,54 | 81,05 | 66,20 | 20,78 | 26,58 | 5077 | 1,83× | 3/3 |
| M4 | 3 | 164,06 [162,98–164,28] | 17,87 | 81,77 | 43,10 | 20,86 | 32,79 | 5636 | 2,07× | 3/3 |
| M5 | 3 | 140,18 [139,81–140,68] | 17,56 | 81,33 | 20,04 | 20,82 | 24,60 | 7797 | 2,43× | 3/3 |
| M6 | 3 | 62,79 [61,57–62,84] | 17,55 | 3,58 | 20,20 | 21,02 | 24,63 | 7797 | 5,42× | 3/3 |
| M7 | 3 | 38,67 [38,58–38,89] | 4,25 | 3,51 | 9,44 | 21,29 | 25,34 | 7797 | 8,80× | 3/3 |
| M7n | 3 | 37,73 [37,45–37,80] | 4,23 | 3,56 | 9,34 | 20,30 | 25,18 | 7797 | 9,02× | 3/3 |

### full-339, 8 iş parçacığı (P çekirdekleri, fiziksel)
| Kip | n | Duvar medyan [aralık] (sn) | Yükleme | Kurma | İndeks | Hizalama | RSS (GiB) | VRAM (MiB) | Hızlanma | GAF |
|---|---|---|---|---|---|---|---|---|---|---|
| M1 | 3 | 444,66 [440,67–448,21] | 17,52 | 80,90 | 316,30 | 29,80 | 31,01 | 0 | 1,00× | 3/3 |
| M2 | 3 | 141,42 [139,67–142,20] | 4,12 | 3,64 | 103,21 | 30,27 | 43,00 | 0 | 3,14× | 3/3 |
| M3 | 3 | 207,52 [205,11–207,59] | 17,53 | 81,04 | 78,45 | 30,04 | 28,47 | 10642 | 2,14× | 3/3 |
| M4 | 2 | 181,34 [176,81–185,88] | 18,59 | 83,19 | 48,79 | 30,43 | 30,10 | 11371 | 2,45× | 2/2 |
| M5 | 2 | 149,94 [149,42–150,46] | 17,61 | 81,23 | 20,71 | 30,09 | 26,47 | 10595 | 2,97× | 2/2 |
| M6 | 3 | 72,13 [71,20–72,55] | 17,51 | 3,68 | 20,58 | 30,07 | 26,58 | 10728 | 6,17× | 3/3 |
| M7 | 3 | 48,22 [47,96–48,26] | 4,09 | 3,63 | 10,08 | 30,08 | 27,07 | 10642 | 9,22× | 3/3 |
| M7n | 3 | 47,17 [46,41–47,56] | 4,13 | 3,69 | 9,93 | 29,04 | 27,32 | 10462 | 9,43× | 3/3 |

### chr22-1536, 20 iş parçacığı
| Kip | n | Duvar medyan [aralık] (sn) | Yükleme | Kurma | İndeks | Hizalama | RSS (GiB) | VRAM (MiB) | Hızlanma | GAF |
|---|---|---|---|---|---|---|---|---|---|---|
| M1 | 3 | 28,55 [27,68–28,79] | 0,55 | 2,37 | 3,65 | 21,91 | 1,70 | 0 | 1,00× | 3/3 |
| M2 | 3 | 23,50 [23,48–24,24] | 0,20 | 0,15 | 2,17 | 21,00 | 2,24 | 0 | 1,22× | 3/3 |
| M3 | 3 | 26,81 [26,34–27,00] | 0,55 | 2,38 | 2,30 | 21,40 | 1,79 | 413 | 1,06× | 3/3 |
| M4 | 3 | 26,32 [26,25–29,08] | 0,56 | 2,49 | 1,81 | 21,32 | 2,32 | 418 | 1,08× | 3/3 |
| M5 | 3 | 25,33 [25,32–26,20] | 0,56 | 2,39 | 1,25 | 20,95 | 1,81 | 2230 | 1,13× | 3/3 |
| M6 | 3 | 23,20 [23,17–23,85] | 0,55 | 0,15 | 1,20 | 21,11 | 1,82 | 2230 | 1,23× | 3/3 |
| M7 | 3 | 22,60 [22,38–23,11] | 0,21 | 0,15 | 0,81 | 21,26 | 1,78 | 2230 | 1,26× | 3/3 |
| M7n | 3 | 21,37 [20,89–21,49] | 0,21 | 0,15 | 0,78 | 20,06 | 1,80 | 2230 | 1,34× | 3/3 |

### chr22-384, 20 iş parçacığı
| Kip | n | Duvar medyan [aralık] (sn) | Yükleme | Kurma | İndeks | Hizalama | RSS (GiB) | VRAM (MiB) | Hızlanma | GAF |
|---|---|---|---|---|---|---|---|---|---|---|
| M1 | 3 | 12,12 [11,91–12,25] | 0,55 | 2,37 | 3,59 | 5,51 | 1,51 | 0 | 1,00× | 3/3 |
| M2 | 3 | 8,05 [7,91–8,08] | 0,21 | 0,15 | 2,18 | 5,49 | 2,26 | 0 | 1,51× | 3/3 |
| M3 | 3 | 10,80 [10,74–10,81] | 0,56 | 2,38 | 2,29 | 5,52 | 1,59 | 414 | 1,12× | 3/3 |
| M4 | 3 | 10,40 [10,20–11,14] | 0,59 | 2,49 | 1,82 | 5,42 | 2,30 | 418 | 1,17× | 3/3 |
| M5 | 3 | 9,75 [9,63–9,79] | 0,56 | 2,38 | 1,26 | 5,48 | 1,71 | 2230 | 1,24× | 3/3 |
| M6 | 3 | 7,50 [7,41–7,56] | 0,55 | 0,15 | 1,27 | 5,46 | 1,71 | 2230 | 1,62× | 3/3 |
| M7 | 3 | 6,75 [6,73–6,79] | 0,20 | 0,15 | 0,88 | 5,46 | 1,72 | 2230 | 1,80× | 3/3 |
| M7n | 3 | 6,39 [6,34–6,47] | 0,21 | 0,15 | 0,87 | 5,09 | 1,72 | 2230 | 1,90× | 3/3 |

Gözlemler (aynı tablolardan):
- Son hibrit (M7) tam grafikte t20'de 340,22 → 38,67 sn (8,80×), t8'de 444,66 → 48,22 sn (9,22×). M7n 9,02× / 9,43×.
- Kalan süre (M7, t20): hizalama 21,29 sn (%55), indeks 9,44, yükleme 4,25, kurma 3,51 sn.
- Yalnız CPU optimizasyonları (M2) 3,12× / 3,14× veriyor; GPU'nun indeks üzerindeki payı M2 → M7 farkında görülüyor
  (indeks 79,58 → 9,44 sn, t20).
- M2'nin tepe RSS'i 46,7 GiB (t20), 43,0 GiB (t8); GPU kiplerinde 24,6–33,0 GiB. Nedeni (CPU gruplamanın kova başı tamponları olabilir) ölçülmedi.
- t8'de VRAM süreç tepesi 10,5–11,4 GB (t20'de 5,1–7,8 GB); fallback/OOM satırı yok.
- M1 (GPU ikilisinin upstream kipi) CPU arşivinden t20'de %2,9 (340,22 / 350,36), t8'de %1,1 (444,66 / 449,47) hızlı.
- t8'de 8 kova var (en büyüğü ~355 milyon kayıt), t20'de 20 küçük kova; bu yüzden t8 VRAM tepesi 12 GB'a yakın. M4 t8 r01/r02 ve M6 t8 r03'te birer `oom_events=1` var: başarısız bir `cudaMalloc` önbellekten karşılandı (retries=0, fallbacks=0, live bytes 0), koşular geçerli ve GAF tam eşit. t8 VRAM sınırında çalışıyor.
- Gürültü: ana seride M5–M7n'de istemsiz bağlam değişimi en fazla 22,5–25,2 bin. Serinin ilk iki koşusu olan M4 chr22 r01 264 bin / 57 bin ile gürültülü; yeniden koşulan r03 ile M4 chr22 medyanları 26,32 / 10,40 sn (r03 chr22-1536 119 bin, chr22-384 20 bin). M1 full-339 t20 r01 162 bin (350,03 sn) medyanı etkilemiyor.
- Bağımsız yeniden hesap (`runs/gpu-verify/final-numbers-review/REVIEW.md`): 32 grubun hepsi eşleşti (yalnız gösterim yuvarlaması farkı); dışlanan küme birebir doğru; 114 chr22/full-339 koşusunun hepsi ve 6 full-1536 koşusu GAF tam eşit (PCIe arızası doğruluğu etkilemedi, yalnız süreyi).
- Seri sırasında kullanılan betik `runs/gpu-final-main/run_final_matrix.as-run.sh` (SHA-256 eb46e644…, `inputs.sha256` ile aynı); PCIe kontrolü seriden sonra eklendi.
- Alt grafikte (chr22) hizalama baskın olduğu için kazanç küçük: chr22-1536 1,26× (M7) / 1,34× (M7n), chr22-384 1,80× / 1,90×.


## 1b. Ölçekleme (son hibrit)

t8/t20 `runs/gpu-final-main`; t4/t12/t16 ve full-1536 `runs/gpu-final-scaling2` (20 Aralık 20:37–21:06, M7/M7n iç içe, 3 tekrar, GAF 3/3 her satırda). Upstream değerleri farklı günde ölçülen CPU arşivinden (`runs/cpu-full-postreboot`, `runs/cpu-full-gaps`).

| İş yükü | t | M7 medyan [aralık] | M7n | İndeks | Hizalama | RSS (GiB) | VRAM (MiB) | Kısmi GPU kova | Upstream arşiv | Arşive göre |
|---|---|---|---|---|---|---|---|---|---|---|
| full-339 | 4 | 122,81 [121,77–123,08] | 122,24 | 58,82 | 55,98 | 35,69 | 11.000 | 4/4 | 718,14 | 5,85× |
| full-339 | 8 | 48,22 [47,96–48,26] | 47,17 | 10,08 | 30,08 | 27,07 | 10.642 | 0/8 | 449,47 | 9,32× |
| full-339 | 12 | 42,02 [41,99–42,06] | 41,31 | 9,70 | 24,28 | 25,73 | 9.209 | 0/12 | 407,01 | 9,69× |
| full-339 | 16 | 42,66 [42,65–43,34] | 41,02 | 9,70 | 24,90 | 25,48 | 7.963 | 0/16 | 386,29 | 9,06× |
| full-339 | 20 | 38,67 [38,58–38,89] | 37,73 | 9,44 | 21,29 | 25,34 | 7.797 | 0/20 | 350,36 | 9,06× |
| full-1536 | 20 | 79,94 [79,75–80,05] | 76,95 | 9,37 | 62,46 | 25,20 | 7.797 | 0/20 | 392,60 | 4,91× |

- Kısmi GPU kova: GPU'da yalnız gruplanan (MPHF ve konumlar CPU'da) kova sayısı. t4'te kovalar 450–640 milyon kayıt, tek partiye (kapasite ~448 milyon) sığmıyor; tasarım gereği çok partili yol (`full=0`, fallback değil). t4 indeksinin 58,8 sn olması bundan.
- Son hibritte t4 → t20 3,18× (upstream arşivde 2,05×).
- t16 (8 P + SMT, 0–15) t12'den (12 fiziksel) biraz yavaş; yerleşim farklı, nedeni ayrıca ölçülmedi.
- full-1536'da hizalama toplamın %78'i.
- Gürültü: full-1536 koşularında istemsiz bağlam değişimi 95–111 bin (VS Code ve TeamViewer açık), diğer ölçekleme koşularında 1,4–12,7 bin. Aralıklar dar.

## 2. Adım adım

### 2.1 Minimizer çekirdeği: bitmap (G8 D, `GA_GPUMIN_KERNEL`)
- Neden: ncu (PLAN 8.9) G7 üretim çekirdeğinde shared banka çakışması %46, ıraksama 16,2/32, 48 B yerel bellek; sayım
  geçişi üretimde baştan hesaplanıyordu.
- Ne: konumlar şeritli işleniyor, warp `__ballot_sync` sözcükleri + shuffle önek toplamı; sayım geçişi bayrak bitmap'i
  yazıyor, üretim geçişi bitmap'ten okuyor (hash yeniden hesaplanmıyor). Sıra korunuyor.
- Sonuç (`runs/gpu-assess-g8d`, cihaz olay süreleri): üretim 1.243–1.249 → 267–271 ms; sayım 1.106–1.111 → 603–604 ms;
  GPU meşgul 3.521–3.567 → 2.978–2.991 ms; VRAM tepesi 6.883 → 7.797 MiB.
- Doğrulama: birim testi, MINORDER 20/20 tam grafikte, sanitizer 0 hata, 7 mutant.
- Karar: varsayılan bitmap. Bitmap ayrılamazsa striped çekirdeğe (bitmapsiz) loglu geçiş.

### 2.2 Minimizer hedefi: sıfırlamadan atama (`GA_GPUMIN_DEST=assign`)
- Neden: kova dizileri sıfırlanıp sonra üzerine yazılıyordu; ana iş parçacığı 897–930 ms bekliyordu.
- Ne: hedef `resize` ile ayrılıp sıfırlanmıyor; ilk kelime atamayla, sonrakiler OR ile yazılıyor; yalnız kuyruk bitleri
  temizleniyor.
- Sonuç (`gpu-assess-g8g`): zero-sync 45,76 → assign-sync 45,19 sn; MINGEN 6.058 → 5.253 ms; GPUMIN alloc 958–998 →
  8–9 ms. THP seçeneği hostreg mikro ölçümünde birleştirmeyi yavaşlattı (8,2–8,6 GB/s, normal 12,8–13,0 GB/s;
  `runs/gpu-profile/hostreg/`), varsayılan yapılmadı.
- Doğrulama: birim testinde hedef çöp ile dolu; "her zaman OR" mutantı 18 FAIL.

### 2.3 İndeks yüklemesinde parça örtüşmesi (`GA_GPUIDX_UPLOAD`) — denendi, tutulmadı
- Sonuç (`gpu-assess-g8g`): assign-sync 45,19 / assign-overlap 45,06 sn (aralıklar örtüşüyor: 44,73–46,98 ve
  44,84–45,11). Kova başına olay H2D medyanı 807–853 → 960–977 ms (tekil koşular örtüşüyor: sync 786–1.212, overlap
  828–1.071).
- Karar: varsayılan sync (g8h); overlap seçenek olarak kaldı ve doğrulandı.

### 2.4 Scatter'da CAS'ın kaldırılması (g8i)
- Neden: nsys'te 20 çağrının toplamı g8h'de `scatterCountsKernel` 353,5 ms, g6b'de 217,1 ms (çağrı başına 17,68 / 10,85 ms); fark G8 A'da eklenen CAS tabanlı yinelenen sıra kontrolüne bağlandı (iki ikili arasında başka farklar da var). CAS'ın kaldırılmasının etkisi aynı araçla ölçülmedi.
- Ne: düz yazma; yinelenen sıra, sayımların toplamı n'den küçük kaldığı için toplam kontrolünde yakalanıyor (sayımlar
  ≥1 ve toplamları n).
- Doğrulama: corrupt_dup mutantı `total=999 n=1000` rc=134; tam grafik mutantı `total=2677862 n=2678516`.

### 2.5 Aynı anda hazırlanan kova sayısı (`GA_GPUIDX_PREPARE_SLOTS`, g8i/g8j)
- Neden: nsys g8h'de 20 kova iş parçacığı ~11 GB'ı aynı anda dokunup kilitliyordu; ilk kova GPU'ya 0,51 sn sonra
  ulaşıyordu.
- Sonuç (`gpu-assess-g8i`): duvar g8h 45,45 / p0 45,20 / p2 45,09 / p4 45,25 sn; ilk kovanın hazır olması 473 → 155 ms
  (p2); tepe RSS p0 28,04 → p2 25,19 GiB.
- Karar: varsayılan 2. Duvar farkı 3 tekrarla 2 ile 4 arasında ayrışmıyor (bağımsız inceleme L6); seçimi RSS ve ilk
  kova süresi destekliyor.

### 2.6 Finalize sonu kontrollerinin paralel çalışması (g8k)
- Neden: `fin_asserts_post` tek iş parçacığında 2,09–2,12 sn (upstream'de assert'ler açık, NDEBUG yok).
- Ne: aynı 30 assert ifadesi, durum salt okunur, dinamik bloklarla bütün iş parçacıklarında (`GaGraphBuild::parallelPostAsserts`,
  yalnız `GA_GRAPHBUILD_MODE=cpu`). Kontroller kaldırılmadı.
- Sonuç (`gpu-assess-g8l`, g8l içinde): 2.106–2.117 → 207–215 ms.
- Doğrulama: assert mutantları abort; bağımsız inceleme ifadelerin upstream ile aynı olduğunu satır satır gösterdi.

### 2.7 Minimizer akış dizilerinin paralel sıfırlanması (g8l, `GA_MINSTREAM_ZERO`)
- Neden: akış kurulumu 1,90–1,93 sn; 4,92 GB dizi tek iş parçacığıyla `assign` ediliyordu.
- Ne: başlatmasız ayırıcı + 1 MiB bloklarla paralel `memset` (ilk dokunma ve sayfa hataları paralel).
- Sonuç (`gpu-assess-g8l`): MINSTREAM build_ms 1.900–1.933 → 1.040–1.068; indeks 10,92 → 10,10 sn. Duvar g8j 44,81 →
  g8l 41,79 sn (2.6 ile birlikte); yalnız 2.6 etkin (zero=serial) 42,76 sn.
- Doğrulama: MINSTREAMCHECK 7,67 milyar konumda 0 uyumsuzluk; junk:alloc senaryosu.

### 2.8 Paralel `findChains` (g8m/g8n)
- Neden: `fin_find_chains` 1,86–1,90 sn tek iş parçacığı.
- Ne: bubble araması ve gezisi her düğüm için paralel (salt okunur), birleştirmeler upstream sırasıyla seri; zincir
  konumları zincir başına paralel. Union-find aynı kurallarla.
- Sonuç (`gpu-assess-g8n2`, yeniden başlatmadan sonra): fin_find_chains → 721–738 ms; build 4,91 → 3,77 sn; duvar
  g8l 41,15 [41,09–41,75] → g8n 40,34 [40,25–40,41] sn.
- Doğrulama: GBUILDVERIFY finalize upstream yoluyla (chainNumber, chainApproxPos dahil) tam grafikte OK; ters sıra
  mutantı yakalandı.
- Not: ilk deneme serisi `gpu-assess-g8n` PCIe Gen1 arızası sırasında alındı, kullanılmaz
  (`runs/gpu-assess-g8n/NOTE_PCIE_DEGRADED.txt`).

### 2.9 `-march=native -ffp-contract=off` (ayrı derleme)
- Sonuç: `gpu-assess-g8j` 44,61 → 44,10 sn (hizalama 22,06 → 21,19); `gpu-assess-g8l-native` 41,90 → 41,31 sn
  (hizalama 21,98 → 21,34). Finalize kontrolleri native derlemede daha yavaş (g8l içinde 209 → 238 ms).
- GAF tam eşit (FMA kapalı, fast-math yok). İkili taşınabilir değil; ana ikili taşınabilir derleme, native ayrı kip (M7n).

## 3. H: DP hizalamanın GPU değerlendirmesi

Kaynak: A0 profili, tam grafik full-339 t20 (`runs/cpu-profile-a0/full-339-all-t20-r01/reads.csv`; hizalama işi
kiplere göre değişmez).

| Ölçüm | Değer |
|---|---|
| Okuma başına duvar toplamı | 387,8 iş parçacığı·sn (339 okuma) |
| DP tablosu | 354,4 sn (%91,4) |
| İş parçacığı başına toplam | 19,0–20,3 sn (20 iş parçacığı): yük dengeli |
| En uzun okuma / medyan | 10,29 sn / 0,589 sn |
| Hücre (bit-paralel sütun-kelime) | 4,64·10⁹; sütun başına 76,3 ns |
| Düğüm ziyareti | 73,0 milyon; dilim başına ortalama 44, okuma medyanı 174 |
| Yeniden ziyaret | %0,63 |

Değerlendirme:
- Hizalama, son ikilide duvarın en büyük parçası (g8n assess: 21,65 / 40,34 sn).
- İş parçacıkları dengeli olduğundan kayıp yük dengesizliğinden gelmiyor; iş DP'nin kendisi.
- GraphAligner'ın DP'si bit-paralel ve dinamik bantlı: her dilimde işlenecek düğüm kümesi skora göre değişiyor.
  Bir okumanın içindeki paralellik dilim başına ortalama 44 düğüm ziyareti, yani çok dar. GPU tasarımı ancak okumalar
  arası (blok/warp başına okuma) olabilir. 339 okumanın iş dağılımı da çok çarpık (10,29 sn'ye karşı 0,59 sn medyan).
- Sonucun upstream ile birebir aynı kalması için bant kararları, eşit skorlu yolların seçimi ve dilim sınırları aynen
  korunmalı. Bu, DP'nin yeniden yazılmasını gerektiriyor.
- Karar: bu çalışmanın kapsamında prototip yapılmadı. Ölçülen tavan (Amdahl, g8n assess medyanları): hizalama
  sıfıra inerse 40,34 / 18,69 = 2,16×, iki kat hızlanırsa 40,34 / 29,52 = 1,37×. İki ayrı senaryo.
- CPU tarafında ölçülen tek kazanç `-march=native` (hizalama −0,64…−0,87 sn).

## 4. Denenmeyen ya da yarım kalanlar

- Sayım çekirdeği için O(1) kayan pencere minimumu (D5) ve blok boyutu ayarı (D6).
- Rastgele erişimli indeks çekirdeklerinde (place, scatter, MPHF rank) hedefe göre sıralayıp birleştirme.
- Kovalar arası GPU örtüşmesinin artırılması (g8h nsys profilinde kova penceresinde GPU %77 meşgul; g8n için ölçülmedi) ve BBHash seviye başına skaler D2H'ler.
- GFA açma (2,78 sn) tek gzip akışı olduğu için tek iş parçacığında; paralel gzip açma (ör. blok sınırı tahmini) denenmedi.
- Grafik kurmada kalan seri adımlar: fc_tips 0,38 sn, fin_replace_edges ~0,50 sn, fin_renumber_ambiguous ~0,33 sn.
