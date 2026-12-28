# gpu-dp-d3final bağımsız incelemesi (27 Aralık 2026)

Hesap: `recompute.py` (yalnız metrics.json, graphaligner.log, GAF, environment.json; yazarın betikleri kullanılmadı). Çıktı: `recompute.txt`. Zamanlama koşusu yapılmadı.

## Sonuç
DP_PLAN §12'deki bütün medyan, aralık ve oranlar ham dosyalardan aynen çıkıyor. Yüksek ya da orta düzeyde hata yok.

## Bulgular
**Düşük**
1. `gpu/run_dp_d3final.sh`: son GAF/kip döngüsü `| tee` arkasında, alt kabukta çalışıyor; içindeki `rc=1` kayboluyor. GAF farkını sonraki `grep` yakalar, yanlış kip ya da sıfırdan farklı fallback'i yakalamaz. Bu seride etkisi yok: betik daha önce PCIe nedeniyle durdu (çıkış 3), kontrolü `summarize_dp_d3final.py` ve bu inceleme yaptı.
2. genome-4000 yalnız n=2; "medyan" iki koşunun ortalaması. Metinde n=2 yazılmalı.
3. §12 "neden belirlenmedi" diyor. Sistem günlüğünde Firefox 10:55:33'te açılmış, genome M7 r1 sırasında (10:57:10–11:01:08) masaüstü/Firefox kayıtları ve anacron (10:59) var. Eşzamanlılık, kanıtlanmış neden değil.
4. §12 bayrak payını sayı olarak vermiyor (aşağıda).

## 1–2. Sayılar ve GAF
- 16/16 koşu: sıralı tam satırlar arşiv M1 r01 ile aynı (13.099 / 2.647 / 47.469 kayıt, farklı satır 0). Girdi SHA'ları M1 ile aynı.

## 3. İkililer ve kipler
- `inputs.sha256` 5/5 tutuyor. M7 = `3c19cd8d…`; 38,67 sn (gpu-final-main) ve 243,17 sn (genome-sample) koşularının ikilisiyle aynı SHA. Arşiv M1 de aynı ikilinin original kipi.
- Yeni = `247eb1e0…`; 8/8 koşuda `ALIGN mode=fast`, `ALIGN node=fast`, `fallbacks=0`. 8/8 M7 koşusunda ALIGN satırı yok.
- 16/16 koşu: 20/20 kova GPU'da, full=1, tek parti, fallback=none; fallback/oom/retry/register hatası 0, degraded yok.

## 4. PCIe ve yük
- Koşu öncesi 23,88–24,36 GB/s. Günlükteki minimizer yüklemesi 9,5–11,0 GB/s; arşiv M7'de de 10,1–11,1 (bu yol pinned tepe hızına çıkmıyor). Düşüş son koşudan sonraki kontrolde görüldü (2,98); full-339 yeni r3'ün indeks süresi normal.
- genome M7 r1 (827 bin) M7 r2'den **hızlı** (218,50 / 228,35 sn). Eşli oran r1 1,371, r2 1,426. r1 atılırsa kazanç büyür.
- Ters risk: yük r1'i yavaşlattıysa gerçek oran 1,371'in altındadır. Hizalama CPU süresi / 20 = 207,7 sn; bütün boşluk yüke yazılsa bile oran 1,30 (kaba sınır; yükün CPU süresini de şişirmesi hesaba katılmadı). Sonucun yönü değişmiyor.
- chr22 M7 r1 de yüklü (97 bin; CPU doluluğu %88, diğerleri %94–95): 1,798 yukarı sapmış olabilir, 1,717 / 1,723 daha güvenilir.

## 5. Aşamalar (medyan sn, M7 → yeni)
| | chr22-1536 | full-339 | genome-4000 (n=2) |
|---|---|---|---|
| grafik yükleme | 0,208 → 0,201 | 4,190 → 4,095 | 4,211 → 4,150 |
| grafik kurma | 0,150 → 0,126 | 3,466 → 2,993 | 3,488 → 3,017 |
| indeks | 0,808 → 0,790 | 9,492 → 9,358 | 9,498 → 9,761 |
| hizalama | 22,56 → 13,14 | 22,20 → 14,83 | 223,43 → 159,75 |
| hizalama dışı toplam | 1,335 → 1,189 | 17,45 → 16,70 | 17,50 → 17,24 |

Hizalama dışında tek tutarlı fark grafik kurma (~1,16–1,19×). Yalnız bayrakların değiştiği D1'de de 1,18–1,19×, yani bayrak etkisiyle uyumlu. full-339'da 8,1 sn'lik toplam kazancın ~0,75 sn'si hizalama dışından. İndeks farkı gürültü düzeyinde.

## 6. Bayrak ve yeni kod (hizalama, aynı seri içi eşli oranların geometrik ortalaması)
| | bayrak (D1) | AVX2 (D3b) | düğüm (D3d) | çarpım | doğrudan | bayrağın log payı |
|---|---|---|---|---|---|---|
| chr22-1536 | 1,195 | 1,377 | 1,124 | 1,850 | 1,745 | ~%30 |
| full-339 | 1,143 | 1,235 | 1,043 | 1,472 | 1,500 | ~%33–35 |
| genome-4000 | 1,148 | 1,178 | 1,044 | 1,412 | 1,398 | ~%40 |

- Kabaca üçte biri–beşte ikisi bayraklardan, kalanı yeni koddan. Dolaylı tahmin: üç ayrı seri, D3d `alignnode` ikilisiyle (ölçülen `alignnode2`), M7 / ndn / yeni aynı seride koşmadı.
- Çarpım doğrudan ölçümle %1–6 içinde tutuyor.
- Toplam sürede bayraklar tek başına D1'de full-339 1,10×, genome 1,16× (medyan; eşli 1,11–1,16).

## 7. Arşiv M1 ile birleştirme
Aynı girdi, aynı ikili, aynı çekirdek sürümü, eşit GAF; ama başka gün ve başka seri. M7 kayması full-339 +%2,5 (38,67 → 39,64), genome −%0,9.
- full-339: 340,22 / 31,53 = 10,79×; M7 üzerinden zincir 11,06×.
- genome-4000: 548,12 / 176,99 = 3,10×; zincir 3,07×.

Kabul edilebilir, koşulla: "yaklaşık", ayrı seri olduğu ve genome n=2 açıkça yazılacak; küçük değerler (10,8 / 3,1) kullanılacak; aynı seride ölçülmüş gibi sunulmayacak.

## İzin verilen metin
> Hizalama kodunu CPU'da hızlandırdım (GPU'ya taşınmadı). Aynı seride ölçtüm: tam grafik, 339 okumada hizalama 22,2 → 14,8 sn (1,50×), toplam 39,6 → 31,5 sn (1,26×), 3 tekrar. Genom geneli 4.000 okumada hizalama 223 → 160 sn (1,40×), toplam 241 → 177 sn (1,36×), 2 tekrar. Çıktı orijinal programla birebir aynı. Hizalama kazancının kabaca üçte biri ile beşte ikisi derleyici ayarlarından, kalanı yeni koddan geliyor; bu pay ayrı serilerden tahmin.
> Daha önce ayrı bir seride ölçtüğüm orijinal programa göre (340 sn ve 548 sn) toplam hızlanma yaklaşık 10,8× ve 3,1×.

Söylenmemeli: "hizalama GPU'da hızlandı", "11×", genome için n=3, 10,8×/3,1×'in aynı seride ölçüldüğü, bütün kazancın yeni koddan geldiği.
