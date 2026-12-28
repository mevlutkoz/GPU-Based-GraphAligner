# GraphAligner CPU benchmark raporu

> Bu belge hizalama hızlandırılmadan önceki durumu (1. bölüm) anlatır. Güncel toplam sonuçlar: [`G9_FINAL_RAPOR.md`](G9_FINAL_RAPOR.md).

4 Aralık 2026 güncellemesi. Bu çalışma, GraphAligner'ın CPU'da iş parçacığı sayısına göre ölçeklenmesini ve sürenin hangi aşamalarda harcandığını ölçer. Sonuçlar, aynı girdiler ve ayarlarla çalıştırılacak CUDA sürümü için performans ve çıktı referansıdır.

Toplam **121 CPU zamanlama koşusu** arşivlendi: ana seri 29, chr22 doğrulama 6, tam grafik tekrarı 6, kontrollü 67, tam grafik ölçekleme tamamlaması 12 (cpu-full-gaps) ve GNU time çapraz kontrolü 1 (ilk 120'si `runs/cpu-*/trials.csv` satırı). Ek olarak A0 profili için 6 koşu (t8, t12, t20); hepsi birlikte 127. (G8 F4 düzeltmesi: önceki metin 127'yi yalnız zamanlama koşusu olarak veriyordu.) Tam grafikte 20 çalışanla üç tekrarın medyanı 350,36 saniye; 4 → 20 çalışan hızlanma 2,05×. 1.536 okumalık chr22 deneyinde hizalama en uzun aşamaydı. [Tam grafik ham ölçümleri](runs/cpu-full-postreboot/trials.csv) · [Chr22 ham ölçümleri](runs/cpu-postreboot/trials.csv) · [Kontrollü seri](runs/cpu-controlled/trials.csv) · [Tam grafik ölçekleme tamamlaması](runs/cpu-full-gaps/trials.csv)

## 4 Aralık 2026 güncellemesi — CPU tarafı tamamlanması

Bu oturumda CPU tarafındaki eksikler kapandı. Ayrıntılar aşağıdaki "Sonuçlar" bölümünde yeni alt başlıklar halinde eklenmiştir.

- **Tam grafik ölçekleme eğrisi (full-339, 3 tekrar her ayar):** 4 → 20 çalışanda medyanlar 718,14 / 449,47 / 407,01 / 386,29 / 350,36 sn. Hızlanma yalnız 2,05×. Aralıklar: t4 [679,24–725,01], t8 [448,21–470,39], t12 [392,26–411,23], t16 [383,44–404,08], t20 [346,76–351,08]. Tepe RSS her ayarda ~30 GiB. [Ham veriler](runs/cpu-full-gaps/trials.csv)
- **full-1536 tam grafik (3 tekrar):** medyan 392,60 sn, aralık [389,55–408,17], indeks 226,25 sn, hizalama 62,72 sn. Hizalama payı burada toplam sürenin ~%16'sı (339 pilota göre 3×). [Ham veriler](runs/cpu-full-gaps/trials.csv)
- **GNU time -v çapraz kontrolü (full-339 20 çalışan):** wall 357,26 sn · user 4.306,67 + sys 57,05 = 4.363,72 CPU sn · tepe RSS 30,18 GiB · CPU oranı 1.221%. Ölçüm script'imizin medyan 350,36 sn / 4.334 CPU sn / 30,23 GiB değerleriyle %2'den az fark; ölçüm metodu bağımsız kaynakla doğrulandı. [Çıktı](runs/cpu-full-gaps/gnutime-full-339/time.txt)
- **A0 profili t8 ve t12:** `index_positions` örtüşmesiz duvarı t8 → t12 → t20 için 212,15 → 174,84 → 139,99 sn. İşçi süre toplamı t8'de 1.199,84 sn, t20'de 2.233,35 sn ile CPU bütçesinin yarısı. `index_sort_unique` 52,53 → 47,41 → 28,51 sn; `index_generate_distribute` 61,57 → 51,60 → 47,37 sn; `index_bbhash` 25,03 → 18,47 → 13,52 sn. [Ek aşama özeti](runs/cpu-profile-a0-gaps/phase-summary.csv)
- **Paylaşım dosyaları:** [Hocaya tek sayfalık özet](GraphAligner_CPU_Ozet.xlsx) · [Detay 13 sayfalık çalışma kitabı](GraphAligner_CPU_Benchmark.xlsx)
- **Tam grafik aşama payları (20 çalışan, 3 tekrar medyanı, ham CSV'den yeniden hesaplandı):** indeks 224,18 sn (%64,0), grafik kurma 83,10 sn (%23,7), grafik yükleme 18,68 sn (%5,3), hizalama 20,86 sn (%6,0), toplam 350,36 sn. Chr22 alt grafik 1.536 okumada hizalama payı %75,8. DP tablosu uzatma işçi süresinin %97'si.
- **Tavan hesabının doğru okunuşu:** konum dizisi aşamasının 139,99 sn'lik örtüşmesiz duvar süresi A0 koşusunun 336,47 sn'sinin %41,6'sıdır. Aşamalar kısmen eş zamanlı olduğundan bu bir üst sınırdır. Aşama 2 kat hızlanırsa uçtan uca 1,26×, tamamen ortadan kalkarsa 1,71× olur. Bunlar iki ayrı senaryodur ve GPU sonucu değil hesaplanmış sınırlardır. Aktarım maliyeti ve CPU'da kalan BBHash çözümleme bu kazancı düşürür.
- **Henüz ölçülmeyen, hipotez olarak kalanlar:** 4 → 20 çalışanda 2,05× ile sınırlı ölçeklemenin bellek bant genişliğinden kaynaklanması (donanım sayaçları `perf_event_paranoid=4` ile kapalı) ve DP aşamasının GPU'da kazanç vermesi.

## Kayıt denetimi ve sonraki CPU deneyleri

Ana serideki 29 ve çekirdek güncellemesi sonrasındaki 6 CPU koşusu, deney matrisleri, ham JSON, CSV, günlükler ve GAF çıktıları üzerinden denetlendi. Her iki serinin ikili dosya SHA-256 değeri aynı. Linux çekirdeği ana seride `6.8.0-124-generic`, sonraki seride `6.8.0-149-generic`. Sonraki seride `chr22-1536` için 8 ve 20 çalışan medyanları sırasıyla 38,60 ve 27,66 saniye. Her yapılandırma üç kez çalıştırılmış. Altı GAF çıktısı, ana serideki çoğunluk çıktısıyla satır sırası bağımsız tam hash düzeyinde eşleşti. [Yeniden başlatma sonrası ham koşular](runs/cpu-postreboot/trials.csv)

Bağımsız denetim ikili ve girdi SHA-256 değerlerini, matris anahtarlarını, komutları, CSV ve JSON alanlarını, log aşamalarını, GAF okuma uzunluklarını, sorgu/hedef koordinatlarını, CIGAR tüketimini ve kayıt sırasından bağımsız hash’leri yeniden kontrol etti. İlk `chr22-1536` serisindeki tek farkta sorgu `629–712` ve yönü `+` olarak kaldı. Yönlü hedef `<s456597` ile `>s456419` arasında değişti. Her yol hedefte `2722–2805` aralığını, aynı 83 bazlık yönlendirilmiş diziyi, aynı CIGAR’ı, `NM=17`, `AS=33,02` ve `MAPQ=2` değerlerini verdi. İki graf konumu çıktı olarak ayrı kalır. [Denetim betiği](audit_cpu.py) · [Arşiv denetim kaydı](runs/cpu-controlled/archive-audit.log) · [GAF farkı](runs/cpu-audit-checks/chr22-legacy-gaf-difference.json)

`-t`, hizalama çalışanlarıyla birlikte minimizer indeksindeki kova sayısını belirliyor. `Align` ile `Alignment finished` arasındaki süre G/Ç, tohum arama, kümeleme, uzatma ve temizlik içeriyor. [Ölçülen kaynak](https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/Aligner.cpp#L950-L1007) · [Minimizer kurulumu](https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/MinimizerSeeder.cpp#L297-L348)

Güncel çalışma kitabı serilerin karşılaştırmasını, aşama dağılımlarını, CPU tarafındaki açık/kapanan kalemleri ve kaynak referanslarını içeriyor. [Detay 13 sayfalık çalışma kitabı](GraphAligner_CPU_Benchmark.xlsx) · [Hocaya tek sayfalık özet](GraphAligner_CPU_Ozet.xlsx)

## Makale ve deneylerin kapsamı

Rautiainen ve Marschall’ın 2020 tarihli makalesinin tam metni açık erişimlidir. Yazarlar GraphAligner 1.0.11’i doğrusal eşlemede minimap2, varyasyon grafiğinde vg ile karşılaştırdı. Varyasyon grafiği deneyi GRCh37 kromozom 22 ve 1000 Genomes Phase 3 varyantlarıyla oluşturulan grafiği ve simüle edilmiş okumaları kullandı. Tablo 2’de GraphAligner için indeksleme dahil 19 dakika 30 saniye CPU süresi ve makalenin “Gb” etiketli sütununda 3,6 tepe bellek bildirilmiş. Makalenin deney düzeninde her araca 40 iş parçacığı verildi. Bizim ölçümümüz gerçek ONT girdilerinde 1–20 çalışan iş parçacığına göre ölçeklenmeye, aşama maliyetlerine ve CPU çekirdek yerleşimine odaklanıyor. Veri, donanım ve GraphAligner sürümü farklı olduğundan yerel sürelerle yapılan karşılaştırmanın kapsamı bu çalışmanın kendi iş yükleridir. [Makale ve deney düzeni](https://doi.org/10.1186/s13059-020-02157-2) · [Makale Tablo 2](https://pmc.ncbi.nlm.nih.gov/articles/PMC7513500/#e2)

Algoritma grafiğin iki yönünü hizalama için yönlü bir temsile dönüştürür. Kayan pencerelerden seçilen minimizer’lar düğümlerdeki kısa eşleşmeleri bulur. İndeksleme sırasında iş parçacıkları düğümleri paylaşır ve bulunan minimizer’ları ayrı bölümlere dağıtır. Okuma işçileri tohum eşleşmelerini kümeler, adayları bit-paralel dinamik programlamayla uzatır ve sonuçları yazıcıya iletir. Dinamik bant, grafiğin farklı kollarına yayılabildiğinden her okuma veya tohum için iş yükü değişebilir. GPU’da bağımsız işler toplu yürütülebilir. Düzensiz graf gezinimi, bellek erişimi ve iş yükü dengesizliği ayrıca ölçülmelidir. [Makalenin yöntem bölümü](https://link.springer.com/article/10.1186/s13059-020-02157-2#Sec13)

Bit-paralel yöntemin 2019 makalesi tam dinamik programlama tablosunun bit vektörleriyle hesaplanmasını inceler. Buradaki GraphAligner sürümü tohumlarla başlatılan dinamik bant içinde çalışır. Tam tablo için makaledeki karmaşıklık ve hızlanma sonuçları bu benchmark’a aktarılmadı. [2019 bit-paralel yöntem makalesi](https://academic.oup.com/bioinformatics/article/35/19/3599/5372677) · [Bantlı DP kaynak kodu](https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/GraphAlignerBitvectorBanded.h#L79)

## Girdiler

| İş yükü | Grafik | Okuma | Girdi bazı | Amaç |
| --- | --- | ---: | ---: | --- |
| `chr22-384` | CHM13 chr22 alt grafiği | 384 | 3.182.374 | İş parçacığına göre ölçeklenme |
| `chr22-1536` | Aynı chr22 alt grafiği | 1.536 | 12.060.469 | Okuma yükü arttığında hizalama maliyeti |
| `full-339` | Tam HPRC CHM13 SV grafiği | 339 | 3.063.371 | Tam grafikte bellek ve indeksleme maliyeti |

Alt grafik CHM13 chr22 referans düğümlerini ve başka kromozomların referans düğümlerinden geçmeden bunlara bağlanan alternatif düğüm bileşenlerini içerir. Toplam 86.650 düğüm, 127.681 bağlantı ve 116.589.059 düğüm bazı içerir. Bölgesel okumalar, HG00096 CRAM dosyasının `chr22:18000001-24000000` aralığına düşen birincil kayıtlardan çıkarıldı. Okuma adları sabit bir tuzla SHA-256’ya göre sıralandı. Küçük girdi büyük girdinin ilk 384 okumasını kullanıyor. Tam grafik deneyi önceki pilotun 339 okumasını koruyor. Aralığı ve okuma kümesi farklı olan bu deney, grafik boyutunun tek başına etkisini ölçmüyor. [HPRC veri kataloğu](https://data.humanpangenome.org/alignments) · [HG00096 veri kaynağı](https://github.com/1kg-ont-vienna/sv-analysis#data-collection) · [Girdi manifesti](inputs/manifest.json)

## Ölçüm protokolü

- Donanım Intel Core i7-12700F, 8 P çekirdeği, 4 E çekirdeği, 20 mantıksal CPU ve 125 GiB RAM. İşletim sistemi Ubuntu 22.04.5, çekirdek `6.8.0-124-generic` ve CPU frekans yöneticisi `performance`.
- Kaynak commit’i `3c048f29519e9818640332dc5d93b721b4e8547b`. Projenin Conda derleme ortamı ve kendi `-O3 -g` Makefile ayarları kullanıldı. Komut, yürütülebilir dosyanın SHA-256’sı, alt modül commit’leri ve paketler kaydedildi. [Derleme kaydı](cpu-build.log) · [Çalışma ortamı](runs/cpu-baseline/environment.json)
- Çalışan sayısı `-t` ile, CPU yerleşimi `taskset` ile belirlendi. 1/2/4/8 çalışan için aynı sekiz fiziksel P çekirdeği havuzu kullanıldı. 12 koşulu 8P+4E fiziksel çekirdek, 16 koşulu yalnızca P çekirdekleri ve SMT, 20 koşulu tüm mantıksal CPU’ları kullanır. Girdi ve GAF yazımı için ayrı iş parçacıkları da aynı CPU havuzundadır. [Deney matrisi](cpu_matrix.json)
- Koşular seri çalıştırıldı. Her tekrar grubu içinde yapılandırma sırası sabit tohumla karıştırıldı. Her koşudan hemen önce girdi dosyaları işletim sistemi önbelleğine okundu ve bu ön okuma ölçüm dışı bırakıldı. Her koşuda indeks yeniden kuruldu. Tüm koşular `-x vg` ve GAF çıktısı kullandı.
- Toplam süre monotonik saatten, toplam CPU süresi kullanıcı ve sistem zamanlarının toplamından, tepe RAM Linux sürecinin `ru_maxrss` değerinden alındı. Aşama süreleri GraphAligner’ın günlük işaretleriyle, aşama RSS tepe değerleri ise 100 ms aralıklarla alınan örneklerle ölçüldü. RSS, aşama sırasında sürecin toplam yerleşik belleğini gösterir. Hizalama aşaması okuma, tohum arama, uzatma ve GAF yazımını kapsar. Çekirdek performans sayaçları mevcut izinlerle kapalıydı.
- Saniyede baz hesabında girdi baz sayısı kullanıldı. Hizalama hızı için yalnızca hizalama süresi, uçtan uca hız için sürecin toplam süresi paydadır. Hızlanma, aynı iş yükündeki referans koşulun medyan toplam süresinin ilgili medyana oranıdır. Tek çalışanlı seride paralel verim, bu hızlanmanın çalışan sayısına bölümüdür.
- `-x vg` çözümlemesi uzunluk 15, pencere 20, tohum yoğunluğu 10, grafikte en sık minimizer’ların üst %0,1’ini ayırma, en çok 5 seed kümesi uzatma ve bant genişliği 10. Ölçülen GFA/minimizer yolunda `MinimizerSeeder` süreç başına oluşturulur. Disk önbelleği seçeneği ayrı MUM/MEM tohumlayıcısı içindir. [Preset kodu](https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/AlignerMain.cpp#L169-L177) · [Tohumlayıcı seçimi](https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/Aligner.cpp#L860-L899) · [Çözülmüş koşu günlüğü](runs/cpu-full-postreboot/full-339-all-t20-r01/graphaligner.log)

## Yeniden çalıştırma

Proje kökünden aşağıdaki komutlar kullanılabilir. Kaynak sürümünü korumak için yukarıdaki commit ve alt modüllerle başla. Bilgisayar değişirse `cpu_matrix.json` içindeki işlemci maskelerini yeni topolojiye göre ayarla ve yeni bir sonuç dizini kullan.

```bash
git -C GraphAligner submodule update --init --recursive
mamba create --prefix "$PWD/.graphaligner-build-env" \
  --file GraphAligner/CondaEnvironment_linux.yml \
  --override-channels -c conda-forge -c bioconda -y
build_env="$PWD/.graphaligner-build-env"
CPLUS_INCLUDE_PATH="$build_env/include:$build_env/include/bamtools" \
  LIBRARY_PATH="$build_env/lib" \
  conda run --no-capture-output --prefix "$build_env" \
  make -C GraphAligner -j 8 bin/GraphAligner
python3 benchmark/prepare_inputs.py \
  --samtools /home/ubuntu/miniconda3/envs/somatic/bin/samtools
python3 benchmark/run_cpu.py --output benchmark/runs/cpu-recheck
python3 benchmark/summarize_cpu.py --runs benchmark/runs/cpu-recheck
```

Derleme komutundaki ek arama yolları, çalışma alanındaki Türkçe karakterli yolun Makefile’ın `pkg-config` çağrılarında yanlış kaçışlanması nedeniyle eklendi. Ölçüm betiği girdi SHA-256 değerlerini kontrol eder. Aynı sonuç diziniyle yeniden başlatıldığında önceki ortam ve matris eşleşirse tamamlanmış koşuları atlar.

Ölçülen [CPU ikilisi](runs/cpu-baseline/GraphAligner.cpu), sonraki derlemeler sırasında referansı korumak için kopyalandı. SHA-256 değeri ortam manifestiyle eşleşiyor ve ikili aynı Conda derleme ortamının kitaplıklarını kullanıyor. Elindeki ikiliyle tekrar ölçmek için `run_cpu.py` komutuna `--binary benchmark/runs/cpu-baseline/GraphAligner.cpu` ekle.

## CUDA karşılaştırma protokolü

1. CPU referansı için iş yüküne göre en hızlı ölçülen yapılandırmayı kullan. GPU deneylerinde aynı SHA-256’lı girişler ve aynı hizalama ayarlarıyla CPU referansını yeniden ölç. Sürücü ve CUDA sürümünü, GPU modelini ve GPU bellek kapasitesini kaydet.
2. GPU çekirdeğinin süresini, CPU–GPU kopyalarını, toplam geçen süreyi, tepe CPU RSS ve tepe GPU belleğini raporla. İlk çalıştırma ve tekrarlar için indeksin yeniden kurulup kurulmadığını belirt.
3. GAF kayıt sırasından bağımsız olarak okuma kimliğini, sorgu koordinatlarını, graf yolunu ve CIGAR’ı karşılaştır. Referans dosyalarının tam sıralı hash’i puan ve etiket farklarını da yakalar. Hash farkı çıkarsa etkilenen hizalamaları incele. Bu kontrol CPU ve GPU tutarlılığını ölçer. Biyolojik konum doğruluğu için bilinen doğru konumlara sahip ayrıca bir iş yükü gerekir.

`python3 benchmark/compare_gaf.py cpu.gaf gpu.gaf --graph benchmark/inputs/hprc-chm13-chr22.gfa.gz --check-paths --require-exact` tam eşleşen kayıtları sayar ve sıfır örtüşmeli GFA’da kullanılan yönlü kenarlarla hedef koordinatlarını denetler. Yol değişikliklerinde hizalanan hedef diziyi karşılaştırır. Tam kayıt farkı varsa `--require-exact` sıfır dışı çıkış kodu döndürür. Aynı hedef dizisiyle farklı konuma giden kayıtlar ayrıca sayılır. Bu alternatifler ancak yönlü yol, koordinatlar, skorlar, etiketler ve eşleşen okuma kapsamı kontrol edildikten sonra değerlendirilebilir. [GAF denetim betiği](compare_gaf.py)

## Sonuçlar

### Chr22 alt grafiği ve 384 okuma

Her yapılandırma için üç koşu. Süre sütunları saniye cinsinden medyanı, RSS sütunu üç koşunun en yüksek süreç RSS değerini gösterir.

| Çalışan | Yerleşim | Toplam sn [min–maks] | CPU sn | İndeks sn | Hizalama sn | Tepe RSS GiB | Hızlanma | Paralel verim |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | P | 90,12 [89,91–90,75] | 90,16 | 28,86 | 58,19 | 0,98 | 1,00× | %100 |
| 2 | P | 48,67 [48,53–48,92] | 93,45 | 16,01 | 29,65 | 0,99 | 1,85× | %93 |
| 4 | P | 27,58 [27,54–27,74] | 96,89 | 9,36 | 15,25 | 0,94 | 3,27× | %82 |
| 8 | P | 16,19 [16,19–16,20] | 100,36 | 5,26 | 7,84 | 1,02 | 5,57× | %70 |
| 12 | 8P+4E | 13,59 [13,49–13,61] | 116,66 | 4,26 | 6,31 | 1,18 | 6,63× | %55 |
| 16 | P+SMT | 13,57 [13,50–13,60] | 151,31 | 4,08 | 6,46 | 1,32 | 6,64× | %42 |
| 20 | P+SMT+E | 12,26 [12,09–12,26] | 160,79 | 3,66 | 5,54 | 1,51 | 7,35× | %37 |

20 çalışanlı koşul, 8 çalışana göre medyan toplam süreyi %24 kısalttı ve toplam CPU zamanını %60 artırdı. 12 ve 16 çalışanın toplam süre aralıkları örtüşüyor. 12 çalışanlı yerleşim aynı iş yükünü daha az toplam CPU zamanı ve daha düşük tepe RSS ile tamamladı. Bütün koşularda 384 okuma hizalandı. Satır sırasından bağımsız tam GAF hash’i 21 koşunun tamamında aynıydı.

### Chr22 alt grafiği ve 1.536 okuma

Her yapılandırma için iki koşu. Hızlanmanın referansı dört çalışanlı P çekirdeği koşuludur.

| Çalışan | Yerleşim | Toplam sn [min–maks] | CPU sn | İndeks sn | Hizalama sn | Hizalama Mbaz/sn | Tepe RSS GiB | Hızlanma |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | P | 69,40 [69,39–69,40] | 264,29 | 9,27 | 57,12 | 0,211 | 0,94 | 1,00× |
| 8 | P | 38,14 [38,04–38,23] | 272,24 | 5,25 | 29,89 | 0,404 | 1,04 | 1,82× |
| 20 | P+SMT+E | 28,09 [27,86–28,31] | 456,72 | 3,68 | 21,41 | 0,563 | 1,72 | 2,47× |

20 çalışanla hizalama, bu iş yükünün medyan toplam süresinin yaklaşık %76’sını aldı. Altı koşunun tamamı 1.536 okumayı hizaladı ve 13.099 kayıt üretti. 20 çalışanlı koşunun ilk tekrarında tek bir GAF kaydı farklı bir graf düğümüne yerleşti. Okuma aralığı, hizalanan 83 bazlık hedef dizi, CIGAR, eşleşme sayısı, hizalama skoru ve MAPQ aynıydı. Diğer 13.098 kayıt eşleşti. CUDA karşılaştırmasında bu gözlem, tam hash farklı olduğunda kayıt düzeyine inmeyi gerektiriyor. [GAF karşılaştırma betiği](compare_gaf.py)

### Tam pangenom grafiği ve 339 okuma

Her yapılandırma için bir koşu. Hızlanma aynı kaynak ikilisi ve aynı verilerle ölçülen 8 çalışanlı koşuya göre hesaplandı.

| Çalışan | Yerleşim | Toplam sn | CPU sn | Grafiği okuma sn | Hizalama grafiğini kurma sn | İndeks sn | Hizalama sn | Tepe RSS GiB | Hızlanma |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | P | 456,21 | 2.459,99 | 18,52 | 83,06 | 324,49 | 30,00 | 31,00 | 1,00× |
| 20 | P+SMT+E | 354,40 | 4.388,11 | 18,66 | 83,42 | 230,40 | 21,78 | 30,16 | 1,29× |

20 çalışan toplam süreyi %22 kısalttı ve toplam CPU zamanını %78 artırdı. Bu koşuda toplam sürenin %65’i indekslemeye, %24’ü hizalama grafiğinin kurulmasına ve %6’sı hizalamaya gitti. Sadece hizalamayı hızlandıran bir GPU sürümünün bu tam grafik ve küçük okuma iş yükündeki uçtan uca teorik kazancı, hizalama süresi sıfıra inse bile yaklaşık 1,07× ile sınırlı. 1.536 okumalık bölgesel koşuda hizalamanın payı daha yüksek olduğu için aynı değişiklik farklı bir uçtan uca etki yaratabilir. Tam grafik ölçümü bir okuma alt kümesine ve her CPU yerleşimi için bir gözleme dayanıyor.

Her iki koşu 339 okumayı hizaladı ve 2.647 GAF kaydının tamamı eşleşti.

### Yeni çekirdekte tam grafik tekrarı

`6.8.0-149-generic` altında arşiv CPU ikilisi, tam HPRC grafiği ve 339 okumalık aynı FASTA kullanıldı. Her ayar üç kez çalıştırıldı. RAM, indeks ve hizalama sütunları medyandır. [Ham CSV](runs/cpu-full-postreboot/trials.csv) · [Özet CSV](runs/cpu-full-postreboot/summary.csv) · [Koşu sırası](cpu-full-postreboot.log)

| Çalışan | CPU havuzu | Toplam sn [min–maks] | Tepe RSS GiB | İndeks sn | Hizalama sn |
| ---: | --- | ---: | ---: | ---: | ---: |
| 8 | 8 fiziksel P | 449,47 [448,21–470,39] | 31,00 | 318,00 | 29,76 |
| 20 | P+SMT+E | 350,36 [346,76–351,08] | 30,21 | 224,18 | 20,86 |

20 çalışanla medyan hızlanma 8 çalışanlı ayara göre 1,28×. Bu karşılaştırmada çalışan sayısı ve CPU havuzu birlikte değişir. Altı yeni koşunun her biri 339 okumayı hizaladı ve 2.647 GAF kaydı üretti. Kayıt çokluğu korunarak hesaplanan sıra bağımsız SHA-256, iki eski tam grafik koşusunun çıktısıyla da eşleşti. [Koşu kimlikleri ve hash’ler](runs/cpu-full-postreboot/trials.csv)

### Sabit çalışan sayısıyla P/E/SMT karşılaştırması

Aynı çekirdek, arşiv ikilisi, sıcak dosya önbelleği ve 384 okumada 12 ayar ayrı ayrı beş kez çalıştırıldı. Maske süreçteki bütün iş parçacıklarının çalışabileceği CPU havuzunu belirler. Tek işçili referansın medyanı 87,29 sn. Sabit sekiz fiziksel P havuzunda 2, 4 ve 8 çalışan medyanları sırasıyla 48,05, 27,19 ve 16,03 sn. Tüm mantıksal CPU’larda 20 çalışan 12,06 sn ile ölçülen en düşük medyanı verdi. Tek çalışan referansına göre 7,24× hızlanma ve %36,2 paralel verim. 60 koşunun GAF hash’i eşleşti. [Ham koşular](runs/cpu-controlled/trials.csv) · [Ayar ve maskeler](cpu_controlled_matrix.json) · [Koşu sırası](runs/cpu-controlled/run.log)

| Çalışan | A ve maskesi | A medyan sn [min–maks] | B ve maskesi | B medyan sn [min–maks] | B / A süre |
| ---: | --- | ---: | --- | ---: | ---: |
| 4 | 4P, `0,2,4,6` | 27,08 [27,05–27,42] | 4E, `16-19` | 48,17 [47,99–48,25] | 1,78× |
| 8 | 8P, `0,2,4,6,8,10,12,14` | 16,03 [15,94–16,12] | 4P×2 SMT, `0-7` | 21,60 [21,50–21,99] | 1,35× |
| 8 | 8P, `0,2,4,6,8,10,12,14` | 16,03 [15,94–16,12] | Tüm CPU’lar, `0-19` | 16,07 [15,94–16,17] | 1,00× |
| 12 | 8P+4E, `0,2,4,6,8,10,12,14,16,17,18,19` | 13,36 [13,35–13,52] | 6P×2 SMT, `0-11` | 16,12 [16,01–16,30] | 1,21× |

Sekiz işçide dört fiziksel P çekirdeğine SMT ile sığdırmak bu iş yükünde süreyi artırdı. Sekizden dört fiziksel çekirdeğe inildiği için oran, SMT ile birlikte fiziksel çekirdek sayısının da etkisini içerir. On iki işçili eşleşmede de fiziksel çekirdek sayısı farklıdır. Sekiz işçinin P havuzu ile tüm CPU havuzu arasındaki süre aralıkları örtüşür. [Ham koşular](runs/cpu-controlled/trials.csv)

### Aynı 339 okumada alt ve tam grafik

İki grafik için aynı FASTA SHA-256’sı, çekirdek, CPU maskesi ve `-x vg` kullanıldı. Her hücre üç koşunun medyanı. 20 çalışanda tam grafik alt grafiğe göre 28,26× uzun sürdü. İndeks süresi 3,61 saniyeden 224,18 saniyeye, grafiği kurma süresi 2,34 saniyeden 83,10 saniyeye çıktı. [Alt grafik ham kayıtları](runs/cpu-controlled/trials.csv) · [Tam grafik ham kayıtları](runs/cpu-full-postreboot/trials.csv)

| Çalışan | Grafik | Toplam sn | Grafiği kurma sn | İndeks sn | Hizalama sn | Medyan tepe RSS GiB |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 8 | chr22 alt grafiği | 16,61 | 2,34 | 5,24 | 8,45 | 1,01 |
| 8 | Tam HPRC | 449,47 | 82,95 | 318,00 | 29,76 | 31,00 |
| 20 | chr22 alt grafiği | 12,40 | 2,34 | 3,61 | 5,79 | 1,51 |
| 20 | Tam HPRC | 350,36 | 83,10 | 224,18 | 20,86 | 30,21 |

Her iki grafikte 339 okuma hizalandı. Alt grafikte koşu başına 1.634, tam grafikte 2.647 GAF kaydı çıktı. Grafik kapsamı hizalama adaylarını da değiştiriyor. Alt grafiğin 20 çalışanlı ilk tekrarında bir okumanın üç kaydı farklı geçerli yollardaydı. Hedef dizileri, sorgu ölçüleri ve tüm hizalama etiketleri eşleşti. [Alt grafik GAF farkı](runs/cpu-audit-checks/chr22-339-gaf-difference.json)

### Tam grafikte okuma hacmi keşfi

Tam grafikte 1.536 okumalık FASTA ile 20 çalışanda bir keşif koşusu tamamlandı. Toplam süre 384,92 sn, tepe RSS 30,18 GiB ve süreç CPU zamanı 5.116,96 sn. İndeks 224,47 sn, hizalama 61,79 sn sürdü. 1.536 okumanın tamamı hizalandı ve 18.936 GAF kaydı üretildi. Aynı FASTA’nın alt grafik serisinde 20 çalışan medyanı 27,66 sn ve hizalama medyanı 20,97 sn. Tam grafik keşfinde üç katına yakın hizalama süresine rağmen indeks en uzun aşama olarak kaldı. Bu tek keşif süresi, 5 CPU tekrarı için yaklaşık 32 dakika hesaplama bütçesi verir. [Keşif ham kaydı](runs/cpu-controlled/full-1536-all-t20-r01/metrics.json) · [Aynı FASTA ile chr22 koşuları](runs/cpu-postreboot/trials.csv)

### A0 profilinin ölçüm sınırları

Profil betiği sabit kaynak commit’inden ayrı bir ikili oluşturur. Monotonik duvar saati ve iş parçacığı CPU saati graf kurma, indeks düğüm ofsetleri, üretim ve kovaya dağıtım, kuyruk boşaltma, sıralama ve tekilleştirme, BBHash, konum dizileri ve frekans eşiğini ayrı izler. Sütunlardaki duvar kapsaması aynı aşamadaki işçilerin zaman aralıklarının birleşimidir. Ayrı aşamaların kapsaması aynı anda gerçekleşebilir. BBHash satırında CPU süresi çağıran kova işçisine aittir. Yardımcı işçilerin CPU zamanı süreç kaydına girer. [Profil derleme betiği](profile/build_a0.sh) · [Ölçüm noktaları](profile/instrument_a0.py) · [BBHash iş parçacıkları](https://github.com/maickrau/BBHash/blob/618b39f1849023677f70b3928075bddb642a8406/BooPHF.h#L1395-L1462)

Okuma kaydı tohum arama, kümeleme, uzatma, DP tablosu, iz sürme, seçim ve GAF biçimleme ile kuyruğa gönderme sürelerini tutar. DP sayaçları işlenen dilim, düğüm ziyareti, yeniden ziyaret, hücre, taranan yönlü kenar, birden fazla çıkışın görüldüğü tarama ve kuyruğa giren uzak kenarları içerir. Uzak kenar için yönlü parça düğümü kimlikleri arasında en az 64 fark kullanıldı. Bu, grafın yerleşim vekilidir. Donanım önbelleği ve dallanma sayaçlarına erişim `perf_event_paranoid=4` ile kapalıydı. `/proc` görev örnekleri CPU zamanı, son CPU ve bağlam değişimi sayaçlarını yaklaşık 200 ms aralıklarla kaydeder. Görülen CPU değişimleri, örnekler arasındaki hareketlerin alt sınırıdır. [Profil çalıştırıcısı](profile/run_a0.py) · [Sayaç erişim kaydı](runs/cpu-profile-a0/perf-access.log)

### A0 profil sonuçları

20 çalışanla `chr22-1536` ve `full-339` için birer tanı koşusu yapıldı. Sıra bağımsız tam GAF karşılaştırmasında sırasıyla 13.099 ve 2.647 kayıt CPU referanslarıyla eşleşti. Aynı oturumda chr22 arşiv ikilisi 27,24 sn, A0 yalnız zamanlayıcılarla 27,31 sn, A0 görev örnekleri açıkken 27,11 sn sürdü. Tek gözlemler gözlemci maliyetini kesinleştirmek için yetersiz. Zamanlama sonuçları normal arşiv ikilisi serisinden alındı. [A0 koşuları](runs/cpu-profile-a0/trials.csv) · [Arşiv kalibrasyonu](runs/cpu-profile-a0/calibration/archive/trials.csv) · [Zamanlayıcı kalibrasyonu](runs/cpu-profile-a0/calibration/timers-only/trials.csv)

| Ölçüm | chr22-1536 | full-339 |
| --- | ---: | ---: |
| Toplam sn | 27,11 | 336,47 |
| İndeks toplam sn | 3,43 | 218,33 |
| İndeks düğüm ofsetleri, duvar sn | 0,10 | 3,14 |
| Üretim ve kovalara dağıtım, duvar kapsaması sn | 1,37 | 47,37 |
| Kalan kuyruğu boşaltma, duvar kapsaması sn | 0,01 | 0,13 |
| Sıralama ve tekilleştirme, duvar kapsaması sn | 0,71 | 28,51 |
| BBHash kurma, duvar kapsaması sn | 0,30 | 13,52 |
| Minimizer konum dizilerini kurma, duvar kapsaması sn | 1,16 | **139,99** |
| Frekans eşiği, duvar sn | 0,27 | 7,47 |
| Tohum arama, işçi süre toplamı sn | 7,19 | 8,45 |
| Kümeleme, işçi süre toplamı sn | 15,49 | 21,21 |
| Uzatma, işçi süre toplamı sn | 371,24 | 358,00 |
| Uzatmanın içindeki DP tablosu, işçi süre toplamı sn | 360,07 | 354,45 |
| Uzatmanın içindeki iz sürme, işçi süre toplamı sn | 7,74 | 2,66 |

Fazların mutlak zaman aralıkları örtüşebildiğinden duvar kapsaması sütunları toplanmamalı. Tam grafikte konum dizilerini en uzun sürede kuran kova işçisi tek başına 128,14 sn sürdü. Üretim ve dağıtımda örneklenen 10.557 yönlü düğümün zamanının %74,4’ü kabul edilen minimizer geri çağrısında geçti. Bu örnekleme, konum dönüştürme ve kova kuyruğu maliyetlerini de kapsar. [Aşama özeti](runs/cpu-profile-a0/phase-summary.csv) · [Kova başına ölçümler](runs/cpu-profile-a0/full-339-all-t20-r01/phase-workers.csv) · [Düğüm örnekleri](runs/cpu-profile-a0/full-339-all-t20-r01/minimizer-node-sample.csv) · [Okuma özeti](runs/cpu-profile-a0/read-summary.csv)

En uzun uzatma süresine sahip %10’luk okuma grubu toplam uzatma işçi süresinin chr22’de %47,9’unu, tam grafikte %40,3’ünü kullandı. Uzatma süresinin DP hücresi sayısıyla Pearson korelasyonu sırasıyla 0,988 ve 0,993. Tam grafik profilinde 39,35 milyon yönlü kenar tarandı. Kuyruğa giren kenarların %1,51’i düğüm kimliği uzaklık ölçütünü aştı. En ağır hücre sayısı çeyreğinde yüksek dallanma yoğunluğu grubunun hücre başına DP süresi 69,24 ns, düşük grubunki 81,15 ns. Diğer çeyreklerde ve grafiklerde fark değişiyor. Bu gözlemler, okuma paketlerini uzunluk ve tahmini iş miktarına göre ayırmayı destekler. Donanım önbelleği ve GPU warp davranışı için ayrı GPU ölçümü gerekir. [Okuma korelasyonları](runs/cpu-profile-a0/read-correlations.csv) · [Tam grafik topoloji grupları](runs/cpu-profile-a0/full-339-all-t20-r01/topology-cohorts.csv) · [Chr22 topoloji grupları](runs/cpu-profile-a0/chr22-1536-all-t20-r01/topology-cohorts.csv) · [İşçi dağılımı](runs/cpu-profile-a0/worker-summary.csv) · [Görev dağılımı](runs/cpu-profile-a0/task-summary.csv)

### İlk CUDA adayı

İlk aday **minimizer indeksindeki konum dizilerinin kova bazında kurulması**. `MinimizerSeeder::initMinimizers`, her minimizer görülme kaydı için iki ayrı geçişte BBHash araması yapıyor. Tam grafik profili 2.195.162.877 görülme kaydı ve 288.372.346 kova düzeyinde tekil anahtar saydı. Mevcut iki geçiş yaklaşık 4,39 milyar arama çağrısı yapıyor. Geniş kapsamlı üretim ve dağıtım, CPU kuyruğunu da değiştirecek ikinci bir indeks adayı. Yalnız tekil anahtar sıralama aşamasının tam grafikte ölçülen 28,51 sn kapsaması daha dar bir ilk deney verir. [Konum dizileri kaynak kodu](https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/MinimizerSeeder.cpp#L425-L474) · [A0 kova kayıtları](runs/cpu-profile-a0/full-339-all-t20-r01/phase-workers.csv)

İlk prototip tasarımı, aynı kovadaki 32 bit k-mer anahtarlarını ve 64 bit paketli konumları birlikte kararlı sıralama ile gruplar. Grupların sayıları ve konumları döndüğünde CPU tekil anahtar başına BBHash konumunu çözer. Her grupta çıktı sırasını mevcut azalan ofset yazımıyla eşleştirir. Bu tasarım için arşiv uygulamasına ek olarak aynı gruplama algoritmasının CPU sürümü kontrol olarak gerekir. Ön kabul, kova düzeyinde anahtar, frekans, başlangıç ofseti ve konumların sıra dahil eşitliğidir. Ardından W05 ve gerçek GAF ölçütleri uygulanır. [Sıra ve ofset kaynak kodu](https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/MinimizerSeeder.cpp#L444-L474)

Tam grafikte bütün kayıtları bu yerleşimle taşımak yalnız anahtar ve konumlar için 24,53 GiB eder. En büyük ölçülmüş kova 133.402.564 kayıt. Bir kovanın girdi/çıktı anahtar ve konum tamponları yaklaşık 2,98 GiB tutar. Geçici sıralama alanı, sayaçlar ve aygıt bağlamı bu hesaba dahil değildir. 12 GiB RTX 3060’ta kullanılacak çalışma alanı cihazda ayrıca sorgulanmalı ve parti boyutu ayrılabilen belleğe göre belirlenmeli. [Kova başına sayaçlar](runs/cpu-profile-a0/full-339-all-t20-r01/phase-workers.csv)

Tam grafik A0 koşusunda konum dizilerinin 139,99 sn kapsaması, 336,47 sn toplamın en fazla %41,6’sını temsil eden iyimser bir senaryo verir. Amdahl formülü `1 / (1 − f + f/s)` ile bu pay iki kat hızlanırsa teorik uçtan uca oran 1,26×, payın tamamı ortadan kalkarsa 1,71×. Aşamalar arası örtüşme, ev sahibi hazırlığı ve aktarım maliyeti bu senaryonun kazanımını düşürebilir. Alternatif bit-paralel DP yolunda 1.536 okumalık alt grafiğin bütün hizalama aşaması %75,8, 339 okumalık tam grafiğinki %6,0. Bu, bütün hizalama maliyeti ortadan kalksa dahi alt grafik için 4,13× ve tam grafik için 1,06× teorik tavan verir. DP seçeneği, çok okuma ve tekrar kullanılan indeks senaryosunda ikinci adaydır. [A0 aşama özeti](runs/cpu-profile-a0/phase-summary.csv) · [Normal chr22 serisi](runs/cpu-postreboot/trials.csv) · [Normal tam grafik serisi](runs/cpu-full-postreboot/trials.csv)

### Bağımsız süre ve doğruluk kontrolleri

384 okumalık 20 çalışanlı GNU `time -v` çapraz kontrolünde 11,95 sn duvar, 162,23 sn CPU ve 1,49 GiB tepe RSS ölçüldü. Aynı iş yükü ve ayarın beş kontrollü koşusunda duvar medyanı 12,06 sn. W05 CPU doğrulamasında ileri, alternatif, ters ve eşit skorlu sentetik yollar doğru yön ve tam okuma kapsamıyla geçti. İlk fikstürde üç okuma hedef yolunda iki baz erken sonlandı. Bu gözlem arşivlendi. 64 bazlık DP dilimine hizalı ikinci fikstür tam kapsam ölçütüyle sınandı. GPU ölçüm şablonunda W05 GPU doğrulaması bekler. [GNU time kaydı](runs/cpu-audit-checks/gnu-time.txt) · [İlk sentetik çıktı](runs/cpu-audit-checks/w05-cpu/alignment.gaf) · [W05 CPU doğrulaması](runs/cpu-audit-checks/w05-cpu-r02/result.json)

### CPU karşılaştırma dosyaları

- [Koşu bazında ölçümler](runs/cpu-baseline/trials.csv) ve [yapılandırma özeti](runs/cpu-baseline/summary.csv)
- 20 çalışanlı CPU GAF referansları [chr22 ve 384 okuma](runs/cpu-baseline/chr22-384-all-t20-r01/alignment.gaf), [chr22 ve 1.536 okuma](runs/cpu-baseline/chr22-1536-all-t20-r02/alignment.gaf) ve [tam grafik ve 339 okuma](runs/cpu-baseline/full-339-all-t20-r01/alignment.gaf)
- [Tam grafik ve 8 çalışan ham kaydı](runs/cpu-baseline/full-339-p-physical-t08-r01/metrics.json) · [Tam grafik ve 20 çalışan ham kaydı](runs/cpu-baseline/full-339-all-t20-r01/metrics.json)

## GPU sonuçları (RTX 3060 12 GiB, CUDA 12.9.1, sürücü 595.112.07, sm_86)

Ayrıntılı tasarım, doğrulama adımları ve kabul ölçütleri [GPU planında](gpu/PLAN.md) (bölüm 6–8). Her koşuda hizalama çıktısı `compare_gaf.py --require-exact` ile arşivdeki CPU referansıyla karşılaştırıldı. Aşağıdaki bütün koşularda etkilenen okuma sayısı 0.

### Kova kurulumunun GPU'ya taşınması (S7, 16 Aralık 2026)

Konum dizilerinin kova bazında kurulması GPU'da yapılıyor. Upstream minimizer üretimi değişmedi. 3 tekrar, duvar süresi medyanı:

| Yük | original | gpu | Hızlanma |
|---|---|---|---|
| full-339 t20 | 348,15 sn | 191,55 sn | 1,82× |
| full-339 t8 | 454,75 sn | 214,07 sn | 2,12× |

Ek bulgular:
- Tam grafik t20'de indeks 223,24 sn'den 66,39 sn'ye indi.
- Tepe RSS gpu kipinde 29,04 GiB, original'de 30,20 GiB.
- 24/24 GAF tam eşit.

[S7 özeti](runs/gpu-timing/timing_summary.csv)

### Minimizer üretiminin GPU'ya taşınması (G3, M6 serisi)

Grafik düğümleri sıkı, SoA düzenli tek bir akışa çevrilir (2 bit/baz). GPU her konum için hash ve pencere minimumunu hesaplar, kayıtları kovalara ayırır (CUB radix sort) ve sdsl bit düzeninde paketler.

Doğrulama:
- Tam grafikte 2.195.162.877 kaydın 20 kovanın hepsinde upstream ile aynı küme olduğu ölçüldü.
- GPU ve CPU sürümlerinin çıktısı sıra dahil eşit.
- Birim testi upstream kodunun kendisiyle karşılaştırıyor: 15/15.

Seri 36 koşudan oluşuyor; kipler her tekrarda iç içe koştu. Duvar süresi medyanı (sn) ve original'e göre hızlanma:

| Yük | original | min-original | min-cpu | min-gpu |
|---|---|---|---|---|
| full-339 t20 | 346,27 | 191,13 (1,81×) | 169,63 (2,04×) | 149,23 (2,32×) |
| full-339 t8 | 453,40 | 212,66 (2,13×) | 184,39 (2,46×) | 159,04 (2,85×) |
| chr22-1536 t20 | 27,43 | 26,44 (1,04×) | 25,86 (1,06×) | 25,23 (1,09×) |

Kiplerin anlamı:
- min-original: S7 gpu kipi;
- min-cpu: yeni üretim yöntemi CPU'da;
- min-gpu: yeni yöntem GPU'da.

Tam grafik t20 sonuçları:
- İndeks 221,99 sn'den 25,05 sn'ye indi (8,86×); t8'de 319,17 sn'den 25,37 sn'ye (12,58×).
- min-gpu'da tepe RSS 27,30 GiB.
- Kontrol amaçlı original koşuları arşivden en fazla %1,2 sapıyor.
- 36/36 GAF tam eşit.

[M6 özeti](runs/gpu-timing-g3/timing_summary.csv)

Daha önce verilen 1,26× ve 1,71× tavanları yalnız konum dizisi aşaması (`index_positions`, A0'da 139,99 sn / 336,47 sn) içindi. G2 bundan daha geniş bir işi GPU'ya taşıdı: `index_sort_unique` (28,51 sn), BBHash kurulumu (13,52 sn) ve konum dizileri. Bu üç aşama farklı kovalarda aynı anda çalıştığı için süreleri toplanamaz; zaman aralıklarının birleşimi 159,85 sn, yani A0 toplamının %47,51'i. Tamamı sıfırlansa tavan 1,905× olurdu (G8 düzeltmesi, F1: eski metindeki 182,02 sn / %54,1 / 2,18×, aşama birleşimlerinin toplamıydı ve örtüşmeyi iki kez sayıyordu; hesap: `analysis_amdahl_union.py`, çıktı `runs/analysis-f1-amdahl/amdahl_union.txt`). Bu yüzden yalnız G2 ile 1,81× ölçüldü. G3 minimizer üretimini de hızlandırdı ve toplam 2,32× oldu. A0 aşama süreleri için [A0 aşama özeti](runs/cpu-profile-a0/phase-summary.csv).

### Grafik kurmanın hızlandırılması (G4, CPU, 18 Aralık 2026)

Assess ölçümü: min-gpu'da grafik kurmanın 77,6 sn'si düğüm ekleme döngüsüydü ve tek iş parçacığında çalışıyordu. Her baz önce karaktere, sonra tekrar 2 bite çevriliyordu.

Yeni yol iki geçişli:
1. Düğüm başına parça sayıları paralel sayılır.
2. Önek toplamıyla upstream numaraları aynen verilir.
3. Diziler paralel doldurulur.
4. Belirsiz baz içermeyen düğümlerde dönüşüm sözcük düzeyinde bit kaydırmayla yapılır. Ters tümleyen de aynı düzeyde yapılır.

Doğrulamayı kodu yazmayandan ayrı bir agent yaptı:
- doğrulama kipi upstream yapısıyla üye üye karşılaştırıyor; tam grafik ve chr22'de OK;
- 12 sentetik grafikte 72/72 OK;
- bilerek eklenen 8 hatanın 8'i yakalandı.

3 tekrar, kipler iç içe, duvar süresi medyanı:

| Yük | original | min-gpu (G3) | g4-cpu | original'e göre |
|---|---|---|---|---|
| full-339 t20 | 345,38 sn | 145,97 sn | 71,01 sn | 4,86× |
| full-339 t8 | 450,63 sn | 155,64 sn | 80,47 sn | 5,60× |
| chr22-1536 t20 | 28,04 sn | 26,17 sn | 23,64 sn | 1,19× |

Tam grafik t20 sonuçları:
- Grafik kurma 81,46 sn'den 6,49 sn'ye indi.
- Duvar süresindeki 74,95 sn'lik düşüşün tamamı buradan geliyor.
- Tepe RSS değişmedi (27,26 GiB).
- 27/27 GAF tam eşit.

[G4 özeti](runs/gpu-timing-g4/timing_summary.csv)

### Grafik yükleme, indeksin seri adımları ve GPU bellek yönetimi (G5–G7, 18 Aralık 2026)

Ayrıntı [GPU planında](gpu/PLAN.md), bölüm 10–12. Üç adımda da sonuç upstream ile aynı. Bütün doğrulama satırları OK, hizalama çıktısı `--require-exact` ile birebir eşit. Her adımı ayrı bir agent bağımsız olarak denetledi.

**G5, grafik yükleme:**
- Upstream'de 18,6 sn sürüyordu, tek iş parçacığında. Bunun ~7,6 sn'si zlib ile açma, ~10,8 sn'si satır ayrıştırma ve DNA kodlaması.
- Yeni yolda açma ISA-L ile ayrı bir iş parçacığında yapılıyor, DNA kodlaması paralel. Ölçülen süre ~4,2 sn.

**G6, indeksin iki seri adımı:**
- node_offsets: 3,48 sn → 0,21 sn (paralel).
- frequencies: 8,18 sn → 0,11 sn. Burada tüm sayıları sıralamak yerine aynı yüzdelik değer histogramla bulunuyor.

**G7, GPU tarafı (Nsight Systems ölçümüne göre):**
- Minimizer üretiminde parça indirme ve CPU birleştirmesi sonraki parçanın hesabıyla örtüşüyor.
- Kova kurulumunda cihaz belleği kovalar arasında yeniden kullanılıyor.
- Küçük sonuçlar pinned belleğe iniyor ve kilit dışında kopyalanıyor.

**Zamanlama:** son zamanlama serisi henüz koşmadı. Önceki seri dış yük nedeniyle gürültülü. Temiz tekrarda tam grafik t20 47,43 sn ölçüldü (G4 71,62 sn), ama bunu kesin sonuç olarak kullanmıyorum.

### G8: doğruluk sağlamlaştırma, yeni minimizer çekirdeği, bellek ve aktarım (18–20 Aralık 2026)

Ayrıntı [GPU planında](gpu/PLAN.md), bölüm 13; sonuçlar [OPTIMIZATION_RESULTS](gpu/OPTIMIZATION_RESULTS.md), doğrulama [VALIDATION](gpu/VALIDATION.md), çekirdek denetimi [CUDA_AUDIT](gpu/CUDA_AUDIT.md), yeniden üretim [REPRODUCE](gpu/REPRODUCE.md). Bu alt başlıktaki ilk paragrafların süreleri CUDA olaylarıyla ölçülen cihaz süreleri; uçtan uca sonuçlar aşağıda "Son matris"te.

**Doğruluk:** boş kova, bellek yetmezliği, MPHF bozulması ve eşzamanlı kullanım için korumalar eklendi. GPU yetmezse daha küçük partilerle yeniden deneniyor, olmazsa CPU'ya geçiliyor ve bu loglanıyor; böyle bir koşu ölçüm betiğinde reddediliyor. Birim testleri, compute-sanitizer'ın dört aracı (0 hata, 0 sızıntı), chr22'de 9 senaryo ve tam grafikte bütün doğrulamalar açık koşu (MINORDER/MINVERIFY/IDXVERIFY 20/20, GAF 2647/2647 tam eşit) geçti. Bağımsız agent incelemesi ölçülen yolda hata bulmadı; verdiği 1 orta, 5 düşük önemli bulgu düzeltildi. [İnceleme](runs/gpu-verify/g8-review/REVIEW.md)

**Minimizer çekirdeği:** yeni "bitmap" çekirdeğinde konumlar bank çakışmasız düzende işleniyor, sıra warp ballot ile korunuyor, yerel bellek kullanımı 48 bayttan 0'a indi ve ikinci geçiş yalnız aday konumları okuyor. Tam grafikte (2 tekrar) üretim çekirdeği 1.243–1.249 ms → 267–271 ms, sayım 1.106–1.111 ms → 603–604 ms, GPU meşgul süresi 3,52–3,57 sn → 2,98–2,99 sn. Bedeli ~915 MiB daha fazla VRAM (6.883 → 7.797 MiB). Çıktı CPU üreticiyle sıra dahil aynı. [Ham koşular](runs/gpu-assess-g8d/)

**Bellek ve aktarım:** minimizer sonuçlarının yazıldığı host dizileri artık önceden sıfırlanmıyor (ilk sözcük koşullu atanıyor); kova kurulumunda yükleme ile açma ayrı stream'de örtüşüyor. İkisi de doğrulandı, zamanlaması yapılmadı. PCIe ölçümü: pinned 24–26 GB/s, pageable ~10 GB/s. [PCIe](runs/gpu-profile/pcie-bw/pcie_bw_700_32_3.txt) · [host belleği seçenekleri](runs/gpu-profile/hostreg/hostreg_4g_t20.txt)

**Bellek ve aktarım (zamanlama sonrası):** hedefin sıfırlanmaması MINGEN'i ~0,8 sn kısalttı; yükleme/açma örtüşmesi kazanç vermedi, varsayılanı kapatıldı (sync). [Seri](runs/gpu-assess-g8g/assess_summary.csv)

**CPU'da kalan seri adımlar:** profilde tek iş parçacığında görünen üç adım paralelleştirildi, hepsi upstream'le alan alan karşılaştırılarak: Finalize sonu kontrolleri 2,1 → 0,21 sn, minimizer akış dizilerinin sıfırlanması (akış kurulumu 1,9 → 1,05 sn), `findChains` 1,9 → 0,73 sn. Ayrıca aynı anda hazırlanan kova sayısı 2 ile sınırlandı (ilk kova 473 → 155 ms, tepe RSS 28,0 → 25,2 GiB). [Seriler](runs/gpu-assess-g8l/assess_summary.csv) · [g8n](runs/gpu-assess-g8n2/assess_summary.csv)

**Son matris (20 Aralık, `runs/gpu-final-main`, 3 tekrar, kipler iç içe, doğrulama kapalı):** tam grafik 339 okuma t20'de upstream 340,22 sn → son hibrit 38,67 sn (**8,80×**), t8'de 444,66 → 48,22 sn (**9,22×**). `-march=native` derlemesiyle 37,73 / 47,17 sn. Yalnız CPU optimizasyonları (GPU'suz) 108,93 sn (3,12×). Bütün geçerli koşularda GAF upstream CPU çıktısıyla tam eşit. Kalan sürenin yarısından fazlası hizalama (21,29 sn). Tablolar [OPTIMIZATION_RESULTS §1](gpu/OPTIMIZATION_RESULTS.md) ve `GraphAligner_CPU_GPU_Ozet.xlsx`. [Özet CSV](runs/gpu-final-summary.csv)

**PCIe arızası:** 19 ve 20 Aralık'ta GPU bağlantısı iki kez uzun yük altında Gen1'e düştü (H2D ~24 → ~1,5 GB/s; çekirdek günlüğünde iz yok, yeniden başlatma düzeltiyor). Etkilenen koşular log içindeki H2D hızıyla bulunup dışlandı; `run_gpu.py` artık böyle bir koşuyu reddediyor, ölçüm betiği her kipten önce PCIe hızını kontrol ediyor.

**Ölçekleme (yeniden başlatmadan sonra, `runs/gpu-final-scaling2`):** son hibrit tam grafikte 4 / 8 / 12 / 16 / 20 iş parçacığında 122,81 / 48,22 / 42,02 / 42,66 / 38,67 sn (t4 → t20 3,18×; upstream 2,05×). 1.536 okumada (t20) 79,94 sn, %78'i hizalama. t4'te indeks kovaları ekran kartına tek partide sığmadığı için MPHF ve konumlar CPU'da kalıyor (tasarım gereği). t8'de iki kipin bir tekrarı VRAM yetmediği için reddedildi; ekranı da süren 12 GB'lık kartta t8 sınırda. [Tablo](gpu/OPTIMIZATION_RESULTS.md)

**Düzeltilen iki rapor sayısı:** G2 tavanı aralık birleşimiyle 1,905× (eski 2,18× hatalıydı, yukarıda düzeltildi); CPU koşu sayısı 121 + 6 A0 = 127.

### Profil ve kalan süre

Nsight Systems ile min-gpu, tam grafik t20 profili alındı. Üretim 5,79 sn sürüyor; GPU bunun 3,68 sn'sinde meşgul. Kalan zaman ana bellekte yer ayırma ve parça birleştirme; parçalar şu an örtüşmeden sırayla işleniyor. Parça örtüştürme, sayım geçişinin kaldırılması ve pinned yükleme birlikte en fazla ~2–3 sn kazandırır. Üretimin tamamı sıfırlansa bile uçtan uca kazanç ≈1,05× olur.

min-gpu'da 149,23 sn'nin dağılımı:
- grafik kurma 85,20 sn;
- indeks 25,05 sn;
- hizalama 20,49 sn;
- grafik yükleme 18,16 sn.

Nsight Compute ölçümü (temel saat, ilk iki parça):
- Radix sort ve konum paketleme bellek bant genişliği sınırına yakın: DRAM %86–88, yaklaşık 306 GB/s; kartın teorik bant genişliği 360 GB/s.
- Üretim çekirdeği tamsayı hesabıyla sınırlı: ALU %66, DRAM %6,8. Donanım sınırında değil. Nedenleri:
  - ıraksama: 32 iş parçacığının ortalama 16,2'si aktif;
  - shared bellek bank çakışmaları: wavefront'ların %46'sı;
  - %56 doluluk.
- İyileştirme yolları biliniyor, ama iki üretim çekirdeğinin gerçek koşudaki toplamı 2,28 sn. Tamamen sıfırlansalar bile uçtan uca kazanç en fazla %1,5. Ayrıntı [GPU planında](gpu/PLAN.md) bölüm 8.9. [ncu raporu](runs/gpu-profile/ncu-full339-t20-mingpu/profile.ncu-rep)

[nsys aşama dökümü](runs/gpu-profile/full339-t20-mingpu/analyze_nsys.txt)
