# D2 bağımsız inceleme (26 Aralık 2026)

Kendi kodum: `recompute.py`, `analyze_rev.py`, `bounds.py` (çıktıları `.txt`), `instrument_rev.py` (kendi derlemem `build/`), `run_rev.sh` (koşular `runs/`, yalnız chr22-1536). Yazarın özet betikleri kullanılmadı. Süre iddiası yok; aşağıdaki üst sınırlar D0 sürelerinden aritmetiktir (assert'li, native olmayan derleme).

## Bulgular

### Yüksek
Yok.

### Orta
1. **§10 sıra tablosu yalnız GAF'ı veriyor; tabloların kendisi neredeyse her büyük işte değişiyor.** 5. kümede tablo özeti farklı iş sayısı:
   - LIFO: chr22 1.429/1.536, full 338/339, genome 3.885/4.000;
   - dalga sonu kesme: 1.536/1.536, 339/339, 4.000/4.000.
   full-339'da LIFO GAF farkı 0, ama 339 tablonun 338'i farklı. "GAF aynı" tablo eşitliği gibi okunmamalı.
2. **Tablo değerleri aynı olsa bile düğüm sırası GAF'ı değiştiriyor.** Dalga döngüsünü ayrı yazdım (dalga içi sıra ters). 7.680/7.680 ileri tablo özeti yazarın wave2'si ile aynı, GAF ise 24 okumada farklı. GPU değerleri doğru üretse de ekleme sırası ve eşitlikte ilk gelen kuralı ayrıca korunmalı.
3. **`wrong=0` yalnız ilk ziyaretleri sınıyor.** Ön hesap her düğümü boş durumdan (ya da tohum durumundan) kuruyor; yeniden ziyaretin anahtarı hiçbir zaman eşleşmiyor (chr22: 388.846 yeniden ziyarette 0 isabet). Erken dönüş ve eski değerle birleştirme dalları bu testle sınanmıyor. §10 bunu söylemiyor. Boşluğu kendi testimle kapattım (aşağıda, saflık), yalnız chr22'de.
4. **D3 üst sınırı §10'da yok.** GPU ve arama maliyeti sıfır sayılırsa:

   | | düğüm hesabı payı (5. küme) | CPU'da kalan | 5. küme tablosu | okuma süresi |
   |---|---|---|---|---|
   | chr22-1536 | %85,8 | %17,2 | 5,82× | 3,71× |
   | full-339 | %77,1 | %24,3 | 4,12× | 3,20× |
   | genome-4000 | %76,2 | %24,9 | 4,02× | 3,09× |

   genome duvarı en iyi 243,17 → 90,7 sn (M7'ye göre 2,68×). Gerçek kazanç altında kalır. ndn tabanında düğüm payı ölçülmedi.

### Düşük
5. `wrong` sıralı ve çoklu küme isabetlerini ayrı ayrı topluyor (aynı hata iki kez sayılabilir) ve `cellsProcessed`'i karşılaştırmıyor.
6. Her eksik alanı yakalamıyor: `skipFirst`/`forceCalculation` anahtardan çıkarılınca wrong yine 0. Sıfır, tek başına anahtarın tam olduğunu kanıtlamaz.
7. 64 bit özet deney için yeterli; üretimde girdiler alan alan karşılaştırılmalı.
8. "Bölge" yalnız kesmeyi geçen kenarlardan kuruluyor; bölgeler ortak minimum üzerinden yine bağlı, yani "bağımsız" değil.

## Doğrulananlar
- **Kontrol kipi upstream ile aynı.** key=0 iken karşılaştırma aynı; döngü ekleri wave=0'da etkisiz. Kontrol ile D0 koşusunun iş başına 7 sayacı üç iş yükünde 27.494 / 7.414 / 109.909 işin hepsinde eşit; GAF farkı 0. İki chr22 kontrolünün tablo özetleri aynı.
- **Dalga kipinde hata bulunmadı.** Bağımsız yazdığım döngü 7.680/7.680 aynı tablo ve düğüm kümesi verdi. Ertelenen kenarların kaybolabileceği tek yol (`extraSize==0` → `continue`) bu kuyrukta oluşmuyor.
- **Tablolar:** GAF farkları, bölge, en büyük bölge, dalga, SCC payı ve ön hesap satırlarının hepsi ham dosyadan aynı çıktı.
- **Saflık.** Kodda gizli girdi yok: `previousBand`, önceki dilim kaydı, `extraSlice`, EqV ve j dilim boyunca sabit, harita da dilime özel; `slice.minScore` ve kenarın `priority`/`slice` alanları okunmuyor. Ölçüm: 65.476.011 ziyaretin hepsi (yeniden ziyaretler ve geri DP dahil) yalnız anahtar alanlarından, öbür alanlara çöp yazılıp kenar sırası ters çevrilerek yeniden hesaplandı: 0 fark (`cellsProcessed` dahil).
- **Mutasyonlar** (chr22, slack 0), wrong: kenar VP/VN çıkarıldı 2.600 · scoreEnd çıkarıldı 353 · durum çıkarıldı 1.214 · önceki dilim yok sayıldı 16.699.516 · extraSlice yok sayıldı 60.366.171 · 1.000'de bir bozuk sonuç 59.472 · skipFirst çıkarıldı 0.
- **Sızıntı yok.** Ön hesap yerel; D0 sayaçları spec koşularında da işlerin hepsinde aynı. Ön hesapta patlayan bir assert okumayı düşürürdü; olmadı (GAF aynı).
- **D3 fikri çalışıyor.** Saklanan sonuçları sıralı döngüde gerçekten kullandım: 60.165.096 hesap atlandı; tablo, sıra ve konum özetleri 0 fark, GAF 0 fark.

## D3/D4 önerisi
- **Dilim başına CPU–GPU gidiş gelişi zayıf aday.** Bir sonraki dilimin girdisi sıralı döngünün sonucuna bağlı. genome'da ortalama 123, ortanca 73, en çok 1.777 dilim var; 4.000 okuma tek kilit adımda yürürse şeritlerin ortalama %6,9'u dolu (okuma bitince yenisi alınmalı). Ön hesap çıktısı 80 B/kayıt ile ~74 GB; ayrıca her dilimde düzeltmeler geri yüklenmeli.
- **Sıralı döngü de GPU'da olmalı:** dalga hesabı + sıralı oynatma cihazda, yalnız son tablo (~63 GB, sıkıştırılmadan) eşzamansız iner. En ağır iş 3,03 M ziyaret (ortalamanın 15 katı); uzun işler CPU'da kalmalı.
- "Sıradan etkilenmeyen dilimleri atla" kısayolu işe yaramaz: chr22'de böyle dilimler ziyaretlerin yalnız %4,5'i.

Tam GPU sürümünden önce ölçülmesi gerekenler:
1. ndn tabanında düğüm hesabı / kalan payı ve saklanan sonuçla oynatmanın gerçek CPU maliyeti (alan alan karşılaştırma dahil);
2. GPU'da yalnız düğüm hesabı, gerçek girdilerle, dalga başına çekirdek çağrısı dahil;
3. tek GPU şeridinde sıralı oynatma (yığın + hash) hızı ve ıraksaması; ıskalar yerinde hesaplanarak;
4. iş başına VRAM ve aynı anda dolu şerit sayısı;
5. sağlam PCIe ile tablo aktarımı ve `NodeSlice` kurma süresi.

3. madde yavaş çıkarsa oynatmanın CPU'da kaldığı yolun üst sınırı yukarıdaki 3,09× ile bellidir; dur kararı buna göre verilmeli.
