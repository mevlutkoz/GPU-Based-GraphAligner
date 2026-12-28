# D5 ikinci bağımsız inceleme: dpgpu2 → dpgpu5 (27 Aralık 2026)

İkili `runs/gpu-build-g9-dpgpu5` (sha256 c9e3e906…); `patched-src.tar.gz` içindeki GPU DP kaynakları `gpu/src` ile aynı. PCIe Gen1 (1,71 GB/s): süreler n=1 ve kesin değil. Ham çıktılar `out/`, `runs/`; testler `code/`. Zamanlama serisi koşulmadı.

## Tablo doğrulaması ve GAF
| koşu | tablo | düğüm | GPU'ya verilen uzun okuma | sonuç |
|---|---|---|---|---|
| chr22-1536, varsayılan | 1.156 | 38.018.754 | 0 | 0 fark |
| full-339, varsayılan | 289 | 35.383.093 | 0 | 0 fark |
| genome-4000, varsayılan | 3.652 | 494.715.146 | 0 | 0 fark |
| chr22-1536, `KEEP_LONG=0 LONG_CPUS=1` | 1.282 | 56.223.692 | 135 | 0 fark |
| full-339, `KEEP_LONG=0 LONG_CPUS=1` | 303 | 56.663.029 | 39 | 0 fark |

Varsayılan doğrulama koşularında uzun okuma GPU'ya hiç gitmedi; bu yol için son iki koşu eklendi. Genome'da bu yol yalnız GAF ile sınandı (doğrulamasız koşu, 17 uzun okuma, GAF eşit).
Bütün koşuların GAF'ı M1 ile tam eşit (`out/gaf-*.txt`, `out/plain-full.txt`).

## 1. Okuma sırası ve durum devri: doğrulandı
- Koddan: kayıp uyandırma, kilitlenme ya da sahipsiz okuma yolu bulmadım. Toplama sırasında kilidin tutulması kilitlenme yapmaz; yalnız okuyucu iş parçacığına bağlı.
- `code/sched.cpp` (GPU yerine bekleyen taklit): 540 koşu (60'ı ThreadSanitizer ile; 0/1 okuma, `-t 1`, geç açılan ve sonradan kapanan GPU, yavaş akış) ve pencere 2^20'ye indirilmiş 25 TSan koşusu. Her okuma tam bir kez, çalışan ≤ `-t`, uyarı 0. Gerçek 2^32 pencere sınanmadı.
- Gerçek program: 0 okuma, 1 okuma, `-t 1`, `-t 2`, uzunlar GPU'ya, `-t 1` + hata, yavaş akış, görünür GPU yok: hepsi bitti, CPU ile eşit.
- Davranış değişikliği: GPU kipinde hizalama, girdi bitene ya da 2^32 baz dolana kadar başlamıyor. 60 okuma yavaş akışla: ilk çıktı CPU'da 3 sn, GPU kipinde 13 sn. Dosyadan okumada önemsiz.

## 2. Arka planda başlatma ve kapanış: doğrulandı
`finish()` önce başlatıcıyı bekliyor, sonra sunucuyu durduruyor; çizge çağıran işlevde yaşıyor. Tek okumada başlangıç işten geç bitse de sorunsuz kapandı.

## 3. CUDA hatası: benzetimle doğrulandı
`GA_DP_FAIL_AT` 0, 1, 10, 25 (chr22), 5 (full-339), 3 (`-t 1`): bütün işler CPU'ya döndü, GAF eşit. Gerçek (yapışkan) bir CUDA hatası sınanmadı.

## 4. Varsayılanlar: doğrulandı
Günlükte 448 şerit, 300 dilim; kodda `KEEP_LONG=5`, 120 ms. Bütçe yalnız dilim sınırında bakılıyor: en uzun çekirdek benim koşularımda 363 ms, `integ4/g300-k10`'da 423 ms. `GA_DP_KERNEL_MS` 300'e kadar izinli; bu değer 0,5 sn'yi aşabilir (denenmedi).

## 5. Betikler
- `check_dp_runs.py`: eksik, yinelenen, değişmiş, boş, olmayan GAF'ı yakalıyor; satır sırasını önemsemiyor. `metrics.json`'u olmayan ya da hiç olmayan koşuyu, yanında başka koşu varsa, sessizce atlıyor.
- `run_dp_check.sh`: GPU çalışmadığında 3 döndürüyor (denendi).
- `run_dp_d5final.sh` taklit programlarla sınandı (`out/series-stub.txt`): üç türün ortak ayarları aynı, dışarıdan gelen `GA_DP_*`/`GA_ALIGN_*` siliniyor, sıra her tekrarda dönüyor (her tür her konumda bir kez), hata/0 iş/GPU yok/çökme/PCIe durumlarında duruyor, kaldığı yerden sürüyor.
- M7 taşınabilir derleme; cpu ve gpu `-DNDEBUG -march=native`. GPU katkısı yalnız gpu/cpu oranından okunmalı.

## Bulgular
**Yüksek:** yok.

**Orta**
1. `gpu/run_dp_d5final.sh` `run()`: PCIe yalnız koşudan önce denetleniyor. `run_gpu.py`'nin koşu içi denetimi indeks aktarımlarına bakıyor. Bağlantı hizalama sırasında düşerse koşu `done` sayılıyor; sonraki denetim seriyi durdursa da o koşu kalıyor, son koşudan sonra hiç denetim yok. Öneri: `touch $out/done` öncesinde `pcie_bw`'yi yinelemek.

**Düşük**
2. `gpu/check_dp_runs.py`: eksik koşular bildirilmiyor; seri dizininde `.incomplete-*` koşuları da listeleniyor. Seri için özet betiği henüz yok.
3. `gpu/run_dp_d5final.sh`: `inputs.sha256` ekleniyor ama devam ederken karşılaştırılmıyor; ikili değişirse fark edilmez.
4. `gpu/src/GaDpHost.h` `startNow`: buradaki `bad_alloc` yakalanmıyor, program sonlanır.
5. `gpu/src/GpuDp.cu` `startUnchecked`: `CK` istisnasında `Server` ve kart belleği geri verilmiyor; `cudaSetDevice` başarısızsa hiçbir ileti yok (görünür GPU olmadan denendi).
6. `GA_DP_FAIL_AT` boş dizgeyse 0 sayılıyor ve ilk çekirdekte hata üretiyor (koddan).
7. `gpu/run_dp_check.sh`: aynı dizine ikinci koşu ölçülmeden eski sonucu gösterebilir (`SKIPPED` yalnız `<tür>.txt` içinde; koddan).

## DP_PLAN §14 sonundaki sayılar
Hepsi `integ3`/`integ4` ile uyuşuyor: chr22 8,58 / 8,46; full-339 12,22; genome 101,40, 89,79, 94,29, 88,22, 91,30; dokuz GAF eşit. Eksik bilgi: `integ3` dpgpu3, `integ4` dpgpu4 ile koşuldu; chr22 ve full-339 sayıları 200 dilimle, seçilen 300 ile değil. dpgpu5 varsayılanlarıyla benim tek koşularım: chr22 7,85, full-339 12,39, genome 85,12 sn. Bölüm başlığındaki "inceleme sürüyor" ve "ikili dpgpu2" eski.

## Karar
İkili seri için hazır. Betik, bulgu 1 düzeltildikten sonra hazır; seri yeniden başlatma ve sağlam PCIe istiyor.
