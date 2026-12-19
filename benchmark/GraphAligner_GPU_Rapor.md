# GraphAligner'ın GPU ile hızlandırılması: ara rapor

18 Aralık 2026

CPU ölçümlerinden sonra indeksin en ağır iki aşamasını CUDA'ya taşıdım ve RTX 3060 üzerinde ölçtüm. Aşağıda neyi taşıdığımı, doğruluğu nasıl kontrol ettiğimi, ölçtüğüm süreleri ve sıradaki işi yazdım.

## Neyi GPU'ya taşıdım

İlk adımda (G2) indeksin konum dizilerini kova kova GPU'da kuruyorum. Kayıtların sıralanması, BBHash ile bit bit aynı karma fonksiyonun kurulması ve konumların yerleştirilmesi her kova için GPU'da yapılıyor. İkinci adımda (G3) minimizer üretimini taşıdım. Grafik düğümlerini baz başına 2 bitlik sıkı bir akışa çeviriyorum. GPU bu akıştan minimizer'ları üretiyor, CUB radix sort ile kovalara ayırıyor ve indeksin beklediği bit düzeninde paketliyor.

## Doğruluk

36 koşuluk zamanlama serisinin 36'sında da hizalama çıktısı (GAF) CPU referansıyla birebir aynı çıktı (`compare_gaf --require-exact`, etkilenen okuma sayısı 0). Tam grafikte GPU'nun ürettiği 2.195.162.877 minimizer kaydını upstream'in ürettikleriyle kova kova karşılaştırdım. 20 kovanın 20'sinde de kayıtlar aynı. Birim testi de GPU çıktısını doğrudan upstream kodunun kendisiyle karşılaştırıyor (15 durumun 15'i geçti).

## Süreler

Tam grafik, 339 okuma. Her değer 3 tekrarın medyanı. Kipleri her tekrarda sırayla, iç içe çalıştırdım.

| Çalışan | CPU, asıl kod | GPU (G2 + G3) | Hızlanma | <br />İndeks aşaması |
| ---------- | -------------- | ------------- | --------- | ----------------------- |
| 20         | 346,27 sn      | 149,23 sn     | 2,32×    | 221,99 → 25,05 sn      |
| 8          | 453,40 sn      | 159,04 sn     | 2,85×    | 319,17 → 25,37 sn      |

chr22 alt grafiğinde (1.536 okuma, 20 çalışan) kazanç küçük kalıyor: 27,43 sn'den 25,23 sn'ye (1,09×). Orada sürenin büyük kısmı hizalamaya gidiyor.

Kazancın nereden geldiğini görmek için ara kipleri de ölçtüm (tam grafik, 20 çalışan):

| Kip                           | Süre     | Bir önceki kipe göre kazanç |
| ----------------------------- | --------- | ------------------------------ |
| Asıl kod (CPU)               | 346,27 sn |                                |
| Kova kurulumu GPU'da (G2)     | 191,13 sn | 155,1 sn                       |
| Yeni üretim yöntemi, CPU'da | 169,63 sn | 21,5 sn                        |
| Üretim GPU'da (G3)           | 149,23 sn | 20,4 sn                        |

Kazancın çoğu kova kurulumundan geliyor. Üretimde yeni yöntem CPU'da bile 21,5 sn kazandırıyor, GPU'ya taşımak bunun üstüne 20,4 sn daha getiriyor.

Daha önce verdiğim 1,26× ve 1,71× rakamları yalnız konum dizisi aşaması içindi: aşama iki kat hızlanırsa 1,26×, tamamen ortadan kalkarsa 1,71×. Ölçtüğüm 2,32× bunların üstünde, çünkü GPU'ya taşıdığım iş o aşamadan daha geniş oldu. G2'de konum dizileriyle birlikte kayıtların sıralanması ve BBHash kurulumu da GPU'ya geçti (yalnız G2 ile 1,81×), G3'te de minimizer üretimi hızlandı.

## Profil

Tam grafik, 20 çalışanlı GPU koşusunun Nsight Systems ve Nsight Compute profillerini aldım. Radix sort ve konum paketleme çekirdekleri bellek bant genişliği sınırına yakın çalışıyor (DRAM tepe değerinin %86–88'i), bunlarda kazanılacak pek bir şey yok. Üretim çekirdeği ise donanım sınırında değil. Warp içi ıraksama (32 iş parçacığından ortalama 16,2'si aktif), shared bellek bank çakışmaları (%46) ve %56 doluluk verimi düşürüyor. Yine de iki üretim çekirdeğinin gerçek koşudaki toplam süresi 2,28 sn. Bunlar tamamen sıfırlansa bile uçtan uca kazanç en fazla %1,5 olur. Ana makine tarafında kalan iyileştirmeler (parçaları örtüştürmek, sayım geçişini kaldırmak, pinned bellekle yükleme) de toplamda en fazla 2–3 sn civarında.

## Süre şu an nereye gidiyor

GPU sürümünde (tam grafik, 20 çalışan) 149,23 sn'nin 85,20 sn'si grafik kurma (%57), 25,05 sn'si indeks, 20,49 sn'si hizalama, 18,16 sn'si grafik yükleme. İndeks artık ana darboğaz değil, en büyük pay grafik kurmada.

## Sıradaki adımlar

Şu an kalan en büyük aşama olan grafik kurma üzerinde çalışıyorum. Ondan sonra üretim çekirdeğindeki küçük iyileştirmelere geçeceğim. DP/hizalama tarafının GPU'da kazanç verip vermeyeceği hâlâ belirsiz, onu sonraya bıraktım.

Donanım ve yazılım: Intel i7-12700F, NVIDIA RTX 3060 12 GiB, CUDA 12.9.1, sürücü 595.112.07; GraphAligner upstream commit 3c048f2.
