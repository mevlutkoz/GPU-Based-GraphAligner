# GraphAligner hızlandırma: baştan sona sonuç raporu (28 Aralık 2026)

Makine: i7-12700F (20 iş parçacığı), 125 GiB RAM, RTX 3060 12 GiB. Süreler saniye, 3 tekrarın ortancası.

## 1. Toplam sonuç

Hiç değiştirilmemiş orijinal program ile son sürüm, aynı seride dönüşümlü koşuldu (`runs/gpu-dp-upstream/`):

| Veri | Orijinal | Son sürüm | Hızlanma |
|---|---|---|---|
| Genom örneği: tam grafik, bütün kromozomlardan rastgele 4.000 okuma | 541,70 | **101,35** | **5,3 kat** |
| Tam grafik, chr22'nin 100 kb'lik bölgesinden 339 okuma | 347,83 | **28,22** | **12,3 kat** |
| Yalnız chr22 grafiği, 1.536 okuma | 28,90 | **8,71** | **3,3 kat** |

18 koşunun 18'inde çıktı (GAF) orijinalle kayıt kayıt aynı. Tekrar tekrar bakınca hızlanma genom örneğinde 5,33–5,37, tam grafikte 12,2–12,5, chr22'de 3,0–3,5 kat. 12,3 kat, okuma az olduğunda geçerli: orada sürenin çoğu bir kez yapılan indeks kurmadır. Okuma arttıkça hizalama ağır basar; genom örneği buna daha yakındır.

## 2. Aşama aşama: neydi, ne oldu

Genom örneği, 4.000 okuma:

| Aşama | Orijinal | Son sürüm | Hızlanma | Ne yapıldı |
|---|---|---|---|---|
| Grafik yükleme | 18,09 | 4,13 | 4,4 kat | Açma ayrı iş parçacığında, kodlama paralel (CPU) |
| Grafik kurma | 81,58 | 2,99 | 27 kat | Düğüm ekleme çok iş parçacıklı yazıldı (CPU) |
| İndeks | 226,53 | 9,35 | 24 kat | Minimizer üretimi ve konum tabloları GPU'da, kalan seri adımlar paralel |
| Hizalama | 215,61 | 84,27 | 2,6 kat | Büyük işler GPU'da, CPU kodu da hızlandırıldı |
| **Toplam** | **541,70** | **101,35** | **5,3 kat** | |

339 okumada aşamalar: yükleme 18,13 → 4,12; grafik kurma 81,49 → 2,98; indeks 226,83 → 9,52; hizalama 21,07 → 11,34.

Her satır ayrı ortanca olduğu ve program açılış/kapanışı dahil olmadığı için aşamaların toplamı toplam süreyle tam tutmaz.

## 3. İki bölümün katkısı

- **Birinci bölüm:** indeks, grafik kurma, yükleme (16–21 Aralık).
- **İkinci bölüm:** hizalama (26–28 Aralık).

| Toplam süre | Orijinal | Birinci bölümden sonra | + yeni CPU hizalama kodu | + GPU'da hizalama |
|---|---|---|---|---|
| Genom örneği | 541,70 | 247,11 | 173,01 | 102,16 |
| Tam grafik, 339 okuma | 347,83 | 39,72 | 31,20 | 28,21 |
| chr22, 1.536 okuma | 28,90 | 23,93 | 14,38 | 8,78 |

"Orijinal" sütunu §1'deki seriden, diğerleri aynı akşam ondan hemen önceki seriden (`runs/gpu-dp-d5final/`). Son sürüm iki seride de var: ortancaları arasındaki fark en çok %0,8.

| Hızlanma (toplam süre) | Birinci bölüm | İkinci bölüm |
|---|---|---|
| Genom örneği | 2,2 kat | 2,4 kat |
| Tam grafik, 339 okuma | 8,8 kat | 1,4 kat |
| chr22, 1.536 okuma | 1,2 kat | 2,7 kat |

Birinci bölüm bir kez yapılan işi kısalttı, bu yüzden az okumada etkisi büyük. İkinci bölüm okuma başına işi kısalttı, bu yüzden çok okumada etkisi büyük.

### Birinci bölüm, adım adım
Tam grafik, 339 okuma; `runs/gpu-final-main/`, 19–20 Aralık. 2. ve 3. adımın üçüncü tekrarı PCIe arızası nedeniyle yeniden başlatmadan sonra koşuldu (`runs/gpu-final-main-rerun2/`). Buradaki "Orijinal", aynı ikilinin orijinal kod yoludur:

| Sıra | Adım | Nerede | Toplam süre |
|---|---|---|---|
| 0 | Orijinal | CPU | 340,22 |
| 1 | İndeks konum tabloları | GPU | 185,96 |
| 2 | Minimizer üretimi, yeni yöntem | CPU | 164,06 |
| 3 | Minimizer üretimi | GPU | 140,18 |
| 4 | Grafik kurma | CPU | 62,79 |
| 5 | Grafik yükleme ve indeksin seri adımları | CPU | 38,67 |

Aynı seride GPU hiç kullanılmadan, yalnız CPU iyileştirmeleriyle süre 108,93 sn (3,1 kat).

### İkinci bölüm, yalnız hizalama süresi

| Veri | Birinci bölümden sonra | Yeni CPU kodu | GPU | Yalnız GPU'nun katkısı | Toplam |
|---|---|---|---|---|---|
| Genom örneği | 229,15 | 156,09 | 85,28 | 1,83 kat | 2,7 kat |
| chr22, 1.536 okuma | 22,65 | 13,19 | 7,53 | 1,75 kat | 3,0 kat |
| Tam grafik, 339 okuma | 22,01 | 14,50 | 11,53 | 1,26 kat | 1,9 kat |

- Orijinal programa göre hizalama hızlanması genom örneğinde 2,6, chr22'de 3,0, tam grafikte 1,9 kat (§1'deki seri).
- "Yeni CPU kodu" AVX2 ile yazılmış birleştirme ve düğüm hesabının yanında derleme ayarlarını da içerir (işlemciye özel derleme, assert denetimleri kapalı). Bu adımdaki kazancın kabaca %30–40'ı derleme ayarlarından; bu pay ayrı serilerden tahmindir. "GPU" okumaların uzundan kısaya sıralanmasını da içerir.
- Hizalamanın zorluğu işin sırasının sonucu etkilemesi. GPU düğümleri önceden paralel hesaplıyor, sonra orijinal sırayı yeniden oynatıp yalnız girdisi aynı olan sonuçları kullanıyor. Çıktının birebir aynı kalması buna bağlı.

## 4. Doğruluk
- Son iki seride 27 + 18 koşunun hepsinde GAF, orijinalin çıktısıyla kayıt kayıt aynı.
- Ayrı doğrulama koşularında GPU'nun hesapladığı tablolar CPU'nunkilerle karşılaştırıldı: genom 494,7, chr22 38,0, tam grafik 35,4 milyon düğüm, 0 fark.
- Bilerek bozulan 22 kod sürümünün (son ikiliden önceki sürümde sınandı) 19'u testlerce yakalandı; kalan 3'ü kod okumasına göre sonucu değiştirmiyor.
- GPU hatası taklit edildiğinde (chr22 ve tam grafik) işler CPU'ya dönüyor, çıktı yine aynı.

## 5. Sınırlar
- Hizalamanın tamamı GPU'da değil. Genom örneğinde 3.200–3.300 büyük iş GPU'ya gidiyor; GPU doluyken gelen 400–500 büyük iş, yaklaşık 105.000 küçük ve 300 çok uzun iş CPU'da kalıyor.
- Genom örneğinde kalan sürenin %83'ü hâlâ hizalama.
- Bütün genom verisi (10,1 milyon okuma) koşulmadı; ölçülen, referansa hizalanmış 9,53 milyon okumadan rastgele seçilen 4.000 okuma.
- GPU'lu hizalama chr22'de tepe belleği 1,7'den 6,4 GiB'a çıkarıyor; genom örneğinde birinci bölümden sonraki 25,1'den 29,8 GiB'a (orijinal 30,2).
- GPU kipinde hizalama, okumalar belleğe alındıktan sonra başlıyor (çok büyük dosyada parça parça).
- GPU'lu hizalama varsayılan olarak kapalı; `GA_ALIGN_GPU=448` ile açılıyor. Ölçülen sürümün bütün ayarları `gpu/run_dp_upstream.sh` içinde.

## 6. Yeniden üretim
`bash gpu/run_dp_upstream.sh <yeni dizin>` (~55 dk), `bash gpu/run_dp_d5final.sh <yeni dizin>` (~35 dk), ardından `python3 gpu/check_dp_runs.py <dizin>`. Özetler: `gpu/summarize_dp_upstream.py` ve `gpu/summarize_dp_d5final.py`. Son sürümün ikilisi `runs/gpu-build-g9-dpgpu5`, birinci bölümünki `runs/gpu-build-g8n`, orijinal `runs/cpu-baseline/GraphAligner.cpu`. Tasarım: `gpu/DP_PLAN.md`; birinci bölümün ayrıntısı: `G8_FINAL_RAPOR.md`.
