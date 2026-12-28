# D0/D1 bağımsız inceleme (26 Aralık 2026)

Kendi hesabım: `recompute.py` → `recompute.txt` (yazarın özet betikleri kullanılmadı). Yeni koşu yapılmadı; yalnız arşiv dosyaları ve kaynak okundu.

## Bulgular

### Orta
1. **DP_PLAN §9 D1 "2. tekrar bütün kiplerde daha yavaş (dış yük)" yanlış.** Karşı örnekler: chr22 M7n r2 21,11 / r3 22,51; chr22 nd r2 20,86 / r3 22,06; genome M7n r2 218,92 < r1 220,60 sn. "Dış yük" nedeni de kanıtlanmadı; istemsiz bağlam değişimi çoğu r2 koşusunda yüksek (genome 290-404 bin), ama chr22 M7n/nd'de en yüksek r3.
2. **genome sütunları farklı tekrarlardan.** M7/ndn medyanı r1-r3, M7n/nd r1-r2. nd 211,99 → ndn 195,32 oranı 1,085 görünüyor; aynı tekrarlarda 1,045 ve 1,034. M7/ndn bundan az etkileniyor: aynı tekrar oranları 1,154 / 1,117 / 1,173, r1-r2 medyanıyla 1,135. Eşleştirilmiş oranlar verilmeli.
3. **"Paralellik dilim içinde kurulmalı" veriden çıkmıyor.**
   - İşin 5. kümede toplanması, okumalar arası paralelliği kaldırmaz: genome'da 4.000 büyük iş var. Belirleyici olan iş başına VRAM, tek şerit hızı ve kuyruk (en büyük iş ortalamanın 15,4 katı); hiçbiri ölçülmedi.
   - Bağlantısız bölge sayısı ve en büyük bölgenin payı hiç ölçülmedi. ~1.600 düğüm/dilim yalnız ortalama; iş başına ortalamanın p10/p50/p90'ı 338 / 1.674 / 2.421 (chr22: 17 / 301 / 729).
   - `tied_pops` ölçüldü ama §9'da yok: genome'da çekmelerin %57,9'u (chr22 %47,4, full %58,1). SCC dışındaki düğümlerin bileşen numarası tekil (AlignmentGraph.cpp:527-580, 1416-1427), yani bu çekmeler büyük olasılıkla aynı SCC içinde: bileşen sırası oradaki bölgeleri ayırmıyor, sıra skor ve yığın geçmişine kalıyor.
4. **D3'ün "X-skoru döngüsü" hedefi ölçülmüş süreye dayanmıyor.** Yalnız yineleme sayısı (6,56 / 6,77) var. Kapının istediği X-skoru / birleştirme / hash / yığın / kopya süre ayrıştırması yapılmadı. Süre payları assert'li ve `-march=native` olmayan ikiliden; hedef taban ndn.

### Düşük
5. D0 kapısının istediği **boş dilim sayısı** ve ileri/geri ayrımı §9'da yok: genome 26.056.836 / 28.704.016 dilim boş (%90,8), chr22 %83,0, full %88,6. Geri DP dilimlerin %91,4'ü, sütunların %0,7'si. `emptySlices` X-drop sıfırlamasından ÖNCE sayılıyor (instrument_d0.py:34), X-drop'un boşalttığı dilimleri içermiyor.
6. "Kuyruk + hash" etiketi kesin değil (summarize_d0.py:55): önceki dilimin taraması ve ondan yapılan kuyruk eklemeleri ayrı `scan` payında (chr22 %2,2, full %3,7, genome %4,5); buna karşılık assert döngüleri, 80 B düğüm kopyası ve ölçüm maliyeti bu payın içinde.
7. "Yalnız derleyici bayrakları farklı" (run_dp_d0d1.sh başlığı) tam doğru değil: g8n ve g9 kaynaklarında `GaIndexAlt.h` farklı (yorum + `if (check)` içindeki boş kova genişliği). Ölçülen yolu etkilemez. Native kiplerde ayrıca `-ffp-contract=off` var, §9'da yazmıyor.
8. En düşük X-skoru düğüm başına **en büyük** değerin en düşüğü; hücre alt sınırı değil. Skor da yalnız ilk/son sütundan. 32 bit sonucu makul, ama çalışma anı denetimi (§4.3) gerekli.
9. Tam sayı eşitliği yalnız chr22-384 t1'de; D0 kapısı arşivle karşılaştırma istiyordu. VALIDATION.md'de açık, §9'da belirtilmeli. A0'da olmayan sayaçların (tied, heap, max_slice_nodes, empty) dış denetimi yok; yalnız çekme = ziyaret eşitliği genome'daki her işte tutuyor.
10. D0 ölçüm maliyeti §9'da yok (t1 hizalama 58,44 → 59,21 / 59,11 sn).

## Doğrulananlar
- Upstream temiz (3c048f2, git status boş). Enstrümantasyon yalnız ekleme: kod akışı, kuyruk sırası ve sonuç değişmiyor; D0 GAF özetleri M7 ile aynı. `direction`, `cluster`, `read` her çağrıdan önce atanıyor, eski değer kalmıyor. `Job` sayaçları sıfırlıyor.
- cluster==4 & direction==0 = birleştirilmiş 5. küme: A0'da chr22-1536 ve full-339 okumalarının hepsinde ham küme sayısı > 5. genome için doğrudan kayıt yok.
- check_d0.py dürüst: tolerans yok, A0 sütunları doğru. t1: 384 × 5 = 1.920 değer, 0 fark, iki koşu. İki negatif örneğim yakalandı.
- A0 t20'de kendinden farklı: 310 okumada ziyaret, 321'de sütun, 0'da dilim. Ek kanıt: GPU indeksiyle iki D0 koşusu (süre / sayaç derlemesi) t20'de chr22 ve full-339'da okuma okuma tam aynı; bu, nedenin indeks sırası olduğu açıklamasıyla uyumlu.
- §9 D0 tablosundaki bütün sayılar tsv'den yeniden üretildi.
- D1: 34 koşu, eksik M7n/nd genome r3; medyanlar doğru (yalnız genome M7 227,2147: 227,22 değil 227,21); GAF 34/34 sıralı satır olarak M1 ile aynı; sıra karışık (order.log), ikili SHA'ları inputs.sha256 ile aynı. nd/ndn'de çekirdek assert metni yok. Yön kesin: her eşleşmede M7 > nd > ndn.

## Dilim içi paralellik: D2'nin ölçmesi gerekenler
Olanaksız değil, ama bugünkü haliyle birebir değil: `currentMinScoreAtEndRow` o ana kadar çekilen BÜTÜN bölgelerin minimumu (Banded.h:439, 522, 540). Bölge kendi minimumunu kullanırsa kesme gevşer, fazladan ziyaret yapılabilir. `nodeMaxExactEndposScore` erken dönüşler dahil her ziyaretin maksimumu (517) ve iz başlangıçlarını seçiyor (Common.h:391-473). `minScoreNode`/`maxExactEndposNode` eşitliğini ilk gelen kazanıyor (559-569); ekleme sırası sonraki dilimin hash gezinmesini, dolayısıyla kuyruğunu belirliyor. `maxCellsPerSlice` engel değil: vg önayarında sınırsız (AlignerMain.cpp:119, 169-177; en büyük dilim 900.064 sütun).

D2 şunları kaydetmeli:
1. dilim başına bağlantısız bölge sayısı, en büyük bölgenin sütun payı, en uzun bağımlılık zinciri;
2. kesme kararının genel ve bölgesel minimumla farklı çıktığı sayı, bunun etkilediği dilim ve iş sayısı;
3. bölge bölge ve ters eşitlik sırasında: düğüm kümesi, düğüm kayıtları, `nodeMaxExactEndposScore`, sonra GAF farkı;
4. SCC içindeki sütun payı ve yeniden ziyaretler;
5. karşı aday için: iş başına VRAM ve okumalar arası paralellikle ulaşılabilir eşzamanlı iş.
