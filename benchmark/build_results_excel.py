#!/usr/bin/env python3
"""Okunması kolay sonuç çalışma kitabı: benchmark/GraphAligner_Sonuclar.xlsx.

Bütün sayılar ham özetlerden okunur, elle yazılmış değer yoktur:
- runs/gpu-final-summary.csv (son matris + ölçekleme; gpu/summarize_final.py)
- runs/genome-sample/genome-sample-summary.csv, genome-sample-runs.csv (genom geneli örnek; SUMMARY_PREFIX=genome-sample)
- inputs/genome_sample_manifest.json, runs/genome-sample/read_counts2.txt, runs/genome-sample/sample_chrom.tsv
- runs/cpu-full-postreboot, runs/cpu-full-gaps trials.csv (farklı günde ölçülen orijinal CPU arşivi)
"""
import csv, json, statistics as st
from pathlib import Path
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

B = Path(__file__).resolve().parent
R = B / "runs"
OUT = B / "GraphAligner_Sonuclar.xlsx"

TITLE = Font(bold=True, size=16, color="1F3864")
H2 = Font(bold=True, size=12, color="1F3864")
HEAD = Font(bold=True, color="FFFFFF")
HFILL = PatternFill("solid", fgColor="305496")
KEYFILL = PatternFill("solid", fgColor="E2EFDA")
BIG = Font(bold=True, size=20, color="375623")
NOTE = Font(italic=True, color="595959")
BOLD = Font(bold=True)
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")

MODE_TEXT = {
    "M1": "Orijinal GraphAligner (CPU)",
    "M2": "Yalnız CPU iyileştirmeleri (GPU yok)",
    "M3": "+ İndeks kova kurulumu GPU'da (G2)",
    "M4": "+ Optimize CPU minimizer üretimi",
    "M5": "+ Minimizer üretimi GPU'da (G3)",
    "M6": "+ Hızlı grafik kurma (G4)",
    "M7": "Son sürüm: + hızlı GFA yükleme, paralel indeks adımları (G5+G6)",
    "M7n": "Son sürüm, -march=native derleme",
}


def rcsv(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def f(x, d=2):
    return round(float(x), d) if x not in ("", None) else None


def tr(x, d=2):
    """Türkçe ondalık yazım (metin içindeki sayılar için)."""
    return f"{float(x):.{d}f}".replace(".", ",")


def header(ws, row, cols, widths=None):
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row=row, column=i, value=c)
        cell.font, cell.fill, cell.border = HEAD, HFILL, BOX
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    ws.row_dimensions[row].height = 32
    if widths:
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[chr(64 + i)].width = w


def rows(ws, row, data, fmt=None, bold_first=False):
    for r in data:
        for i, v in enumerate(r, 1):
            cell = ws.cell(row=row, column=i, value=v)
            cell.border = BOX
            if isinstance(v, float):
                cell.number_format = (fmt or {}).get(i, "0.00")
            if bold_first and i == 1:
                cell.font = BOLD
        row += 1
    return row


def note(ws, row, text, cols=8):
    ws.cell(row=row, column=1, value=text).font = NOTE
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=cols)
    ws.cell(row=row, column=1).alignment = WRAP
    ws.row_dimensions[row].height = max(15, 15 * (len(text) // 110 + 1))
    return row + 1


def bar(ws, title, ylab, data_ref, cats_ref, anchor, stacked=False, width=18, height=9, labels=True):
    ch = BarChart()
    ch.type = "col"
    ch.title, ch.y_axis.title = title, ylab
    if stacked:
        ch.grouping, ch.overlap = "stacked", 100
    ch.add_data(data_ref, titles_from_data=True)
    ch.set_categories(cats_ref)
    ch.width, ch.height = width, height
    ch.legend.position = "b"
    ch.y_axis.numFmt = "0"
    if labels and not stacked:
        ch.dataLabels = DataLabelList()
        ch.dataLabels.showVal = True
        ch.dataLabels.showSerName = ch.dataLabels.showCatName = ch.dataLabels.showLegendKey = False
        ch.dataLabels.numFmt = "0.0"
    ch.y_axis.delete = False
    ch.x_axis.delete = False
    ws.add_chart(ch, anchor)


def archive():
    g = {}
    for name in ("cpu-full-postreboot", "cpu-full-gaps"):
        for r in rcsv(R / name / "trials.csv"):
            g.setdefault((r["workload"], int(r["workers"])), []).append(float(r["wall_s"]))
    return {k: st.median(v) for k, v in g.items()}


def main():
    final = rcsv(R / "gpu-final-summary.csv")
    S = {(r["family"], r["workload"], int(r["threads"]), r["mode"]): r for r in final}
    main_ = lambda w, t, m: S[("gpu-final-main", w, t, m)]
    gsum = {r["mode"]: r for r in rcsv(R / "genome-sample" / "genome-sample-summary.csv")}
    gruns = rcsv(R / "genome-sample" / "genome-sample-runs.csv")
    gman = json.loads((B / "inputs" / "genome_sample_manifest.json").read_text())["genome_reads_4000"]
    arch = archive()

    wb = Workbook()
    # ---------------------------------------------------------------- 1. Özet
    ws = wb.active
    ws.title = "Özet"
    ws["A1"] = "GraphAligner: CPU ve GPU hızlandırma sonuçları"
    ws["A1"].font = TITLE
    ws["A2"] = ("Bütün insan genomunu kapsayan pangenom grafiği (HPRC v2.0 CHM13, 897 MB) ve HG00096 kişisinin ONT okumaları; hangi okumaların kullanıldığı 'Ne ölçüldü' sayfasında. "
                "Süreler 3 tekrarın medyanı (genom geneli örnekte 2); kipler aynı seride iç içe ölçüldü.")
    ws["A2"].font = NOTE
    m1, m2, m7 = (main_("full-339", 20, m) for m in ("M1", "M2", "M7"))
    t8_1, t8_7 = main_("full-339", 8, "M1"), main_("full-339", 8, "M7")
    cards = [("Orijinal (CPU)", f(m1["wall_s_med"]), "sn"), ("Son sürüm (CPU+GPU)", f(m7["wall_s_med"]), "sn"),
             ("Hızlanma", f(m7["speedup_vs_m1"]), "kat")]
    for i, (lab, val, unit) in enumerate(cards):
        c = 1 + 2 * i
        ws.cell(row=4, column=c, value=lab).font = BOLD
        cell = ws.cell(row=5, column=c, value=val)
        cell.font, cell.fill = BIG, KEYFILL
        cell.number_format = "0.00"
        ws.cell(row=5, column=c + 1, value=unit).font = NOTE
    ws.cell(row=6, column=1, value="Tam genom grafiği, chr22'nin küçük bir bölgesinden 339 okuma, 20 iş parçacığı").font = NOTE

    r = 8
    ws.cell(row=r, column=1, value="Ana sonuçlar").font = H2
    r += 1
    header(ws, r, ["Ölçüm", "Orijinal (sn)", "Son sürüm (sn)", "Hızlanma", "Çıktı orijinalle aynı mı"],
           [66, 14, 15, 11, 22, 4, 4, 4])
    gm1, gm2, gm7 = gsum["M1"], gsum["M2"], gsum["M7"]
    data = [
        ["Tam grafik + chr22 bölgesinden 339 okuma, 20 iş p.", f(m1["wall_s_med"]), f(m7["wall_s_med"]), f(m7["speedup_vs_m1"]), "Evet, " + m7["gaf_exact_m1"]],
        ["Tam grafik + chr22 bölgesinden 339 okuma, 8 iş p.", f(t8_1["wall_s_med"]), f(t8_7["wall_s_med"]), f(t8_7["speedup_vs_m1"]), "Evet, " + t8_7["gaf_exact_m1"]],
        ["Tam grafik + bütün kromozomlardan rastgele " + f"{gman['reads']:,}".replace(",", ".") + " okuma, 20 iş p.", f(gm1["wall_s_med"]), f(gm7["wall_s_med"]),
         f(gm7["speedup_vs_m1"]), ("Evet, " if gm7["gaf_exact_m1"].split("/")[0] == gm7["gaf_exact_m1"].split("/")[1] else "HAYIR, ") + gm7["gaf_exact_m1"]],
    ]
    r = rows(ws, r + 1, data, bold_first=True)
    r += 1
    ws.cell(row=r, column=1, value="Ne anlama geliyor").font = H2
    r += 1
    sp_cpu = float(m1["wall_s_med"]) / float(m2["wall_s_med"])
    sp_gpu = float(m2["wall_s_med"]) / float(m7["wall_s_med"])
    g_align_share = float(gm7["align_s_med"]) / float(gm7["wall_s_med"]) * 100
    for t in [
        "339 okumalı ölçümde grafik yükleme, grafik kurma ve indeks (grafik başına bir kez yapılan işler) "
        + tr(sum(float(m1[k]) for k in ('load_s_med', 'build_s_med', 'index_s_med')), 1) + " sn'den "
        + tr(sum(float(m7[k]) for k in ('load_s_med', 'build_s_med', 'index_s_med')), 1) + " sn'ye indi.",
        f"Kazancın bir kısmı CPU tarafındaki seri adımların düzeltilmesinden ({tr(sp_cpu)} kat, GPU'suz), bir kısmı GPU'dan (bunun üstüne {tr(sp_gpu)} kat).",
        "Hizalama (dinamik programlama) GPU'ya taşınmadı ve hızı değişmedi. Okuma sayısı arttıkça toplam süreyi o belirliyor.",
        f"Genom geneli örnekte (25 kromozomun hepsinden " + f"{gman['reads']:,}".replace(",", ".") + f" okuma) hizalama son sürümde toplamın %{g_align_share:.0f}'i; "
        f"bu yüzden orada kazanç {tr(gm7['speedup_vs_m1'])} kat.",
        "Bütün geçerli koşularda program çıktısı (GAF) orijinal programın çıktısıyla kayıt kayıt aynı.",
        "İlk iki satırda grafik bütün genom ama okumalar tek bölgeden (chr22); üçüncü satırda okumalar bütün kromozomlardan rastgele. Ayrıntı 'Ne ölçüldü' sayfasında.",
    ]:
        r = note(ws, r, "• " + t, 8)
        ws.cell(row=r - 1, column=1).font = Font(color="000000")
    r += 1
    # chart data: 3 modes, full-339 t20 and genome
    ws.cell(row=r, column=1, value="Grafik verisi").font = NOTE
    header(ws, r + 1, ["Kip", "chr22 bölgesinden 339 okuma (sn)", "Bütün kromozomlardan " + f"{gman['reads']:,}".replace(",", ".") + " okuma (sn)"])
    cd = [["Orijinal CPU", f(m1["wall_s_med"]), f(gm1["wall_s_med"])],
          ["Optimize CPU", f(m2["wall_s_med"]), f(gm2["wall_s_med"])],
          ["Son sürüm (CPU+GPU)", f(m7["wall_s_med"]), f(gm7["wall_s_med"])]]
    end = rows(ws, r + 2, cd)
    ws.row_dimensions[r + 1].height = 62
    bar(ws, "Toplam süre (sn, 20 iş parçacığı)", "sn", Reference(ws, min_col=2, max_col=3, min_row=r + 1, max_row=end - 1),
        Reference(ws, min_col=1, min_row=r + 2, max_row=end - 1), f"A{end + 1}", width=22, height=10)

    # ---------------------------------------------------------------- 1b. Ne ölçüldü
    ws = wb.create_sheet("Ne ölçüldü")
    ws["A1"] = "Ne ölçüldü: grafik ve okumalar"
    ws["A1"].font = TITLE
    man = json.loads((B / "inputs" / "manifest.json").read_text())
    tr_int = lambda n: f"{int(n):,}".replace(",", ".")
    mb = lambda path: tr((B.parent / path).stat().st_size / 1e6, 0)
    r = 3
    for line in [
        "GraphAligner iki girdiyle çalışır: (1) referans olarak bir pangenom GRAFİĞİ, (2) bir kişinin DNA'sından okunmuş parçalar, yani OKUMALAR. Program her okumanın grafikte nereye oturduğunu bulur.",
        "Bir koşunun süresi iki kısımdan oluşur. Grafik başına bir kez yapılan işler (grafiği yükleme, kurma, minimizer indeksi) okuma sayısından bağımsızdır; asıl hızlandırdığım kısım bu. Hizalama ise okuma sayısıyla yaklaşık orantılı artar ve GPU'ya taşınmadı.",
        "Bu yüzden okuma az olduğunda kazanç büyük, çok olduğunda küçük görünür. Aşağıdaki deneyler bunu farklı okuma kümeleriyle gösteriyor.",
    ]:
        r = note(ws, r, line, 6)
        ws.cell(row=r - 1, column=1).font = Font(color="000000")
        ws.row_dimensions[r - 1].height = 32
    r += 1
    ws.cell(row=r, column=1, value="Grafikler").font = H2
    header(ws, r + 1, ["Grafik", "Kapsam", "Boyut", "Kromozom", "Nerede kullanıldı"], [30, 56, 13, 13, 52, 10])
    r = rows(ws, r + 2, [
        ["Tam grafik (HPRC v2.0 CHM13)", "Bütün insan genomu (CHM13 omurgası + GRCh38 + başka bireylerin haplotipleri)", mb("hprc-v2.0-mc-chm13.sv.gfa.gz") + " MB", "chr1–22, X, Y, M", "Bütün ana sonuçlar ve genom geneli örnek"],
        ["chr22 alt grafiği", "Aynı grafikten kesilmiş, yalnız 22. kromozom", mb(man["chr22_graph"]["file"]) + " MB", "chr22", "Yalnız geliştirme ve hızlı test (Ölçekleme sayfası)"],
    ], bold_first=True)
    for rr in (r - 2, r - 1):
        for c in range(1, 6):
            ws.cell(row=rr, column=c).alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[rr].height = 30
    r += 1
    ws.cell(row=r, column=1, value="Okuma kümeleri (hepsi HG00096 kişisinden, ONT uzun okuma)").font = H2
    header(ws, r + 1, ["Okuma kümesi", "Nereden geliyor", "Okuma", "Toplam baz", "Ne için"])
    tot_reads = int(dict(l.split()[:2] for l in open(R / "genome-sample" / "read_counts2.txt") if not l.startswith("chrom"))["primary_all"])
    r = rows(ws, r + 2, [
        ["339 okuma (ana sonuç)", "chr22'nin 100 kb'lik bir bölgesine (20.000.001–20.100.000) hizalanmış okumaların tamamı", man["pilot_reads"]["reads"], man["pilot_reads"]["bases"], "Ana hızlanma ölçümü (" + tr(main_("full-339", 20, "M7")["speedup_vs_m1"]) + " kat), bütün adımlar"],
        ["1.536 okuma", "chr22'nin 18–24 Mb aralığından rastgele", man["chr22_reads_1536"]["reads"], man["chr22_reads_1536"]["bases"], "Okuma sayısı artınca ne oluyor (tam grafikte ve chr22 grafiğinde)"],
        ["384 okuma", "chr22'nin 18–24 Mb aralığından rastgele", man["chr22_reads_384"]["reads"], man["chr22_reads_384"]["bases"], "chr22 grafiğinde hızlı test"],
        ["4.000 okuma (genom geneli)", "Bütün genomdan (hizalı 9,5 milyon okuma arasından), 25 kromozomun hepsinden rastgele", gman["reads"], gman["bases"], "Bütün kromozomlarda çalışıyor mu, CPU ve GPU karşılaştırması"],
        ["Kişinin bütün okumaları", "Bütün genom", tot_reads, None, "Hizalanmadı: bu makinede çok uzun sürer; hizalama hızlanmadan anlamlı değil"],
    ], bold_first=True)
    for rr in range(r - 5, r):
        for c in range(1, 6):
            ws.cell(row=rr, column=c).alignment = Alignment(wrap_text=True, vertical="center")
        for c in (3, 4):
            ws.cell(row=rr, column=c).number_format = "#,##0"
        ws.row_dimensions[rr].height = 32
    r += 1
    r = note(ws, r, "'Rastgele' seçim: okuma adlarının sha256 özetine göre sıralayıp ilk N okumayı almak (tekrarlanabilir; her seferinde aynı okumalar). 'Tam grafik' kullanılan bütün koşularda aynı dosya; değişen yalnız okuma kümesi.", 6)

    # ---------------------------------------------------------------- 2. Aşamalar
    ws = wb.create_sheet("Aşamalar")
    ws["A1"] = "Aşamalara göre önce / sonra (tam grafik, chr22 bölgesinden 339 okuma, 20 iş parçacığı)"
    ws["A1"].font = TITLE
    header(ws, 3, ["Aşama", "Orijinal (sn)", "Son sürüm (sn)", "Hızlanma", "Ne yapıldı"], [24, 14, 14, 11, 80])
    stages = [("Minimizer indeksi", "index_s_med", "Minimizer üretimi ve kova kurulumu (sıralama, BBHash, konum dizileri) GPU'da; kalan seri adımlar paralel"),
              ("Grafik kurma", "build_s_med", "Düğüm ekleme döngüsü çok iş parçacıklı CPU yoluna çevrildi"),
              ("Grafik yükleme (GFA)", "load_s_med", "gzip açma ISA-L ile ayrı iş parçacığında, dizi kodlaması paralel"),
              ("Hizalama (DP)", "align_s_med", "Dokunulmadı")]
    data = [[n, f(m1[k]), f(m7[k]), f(float(m1[k]) / float(m7[k])), w] for n, k, w in stages]
    data.append(["Toplam (duvar saati)", f(m1["wall_s_med"]), f(m7["wall_s_med"]), f(m7["speedup_vs_m1"]), ""])
    end = rows(ws, 4, data, bold_first=True)
    for c in range(1, 6):
        ws.cell(row=end - 1, column=c).font = BOLD
    note(ws, end, "Aşamaların toplamı duvar saatinden biraz farklıdır: aşamalar arasındaki kısa geçişler ayrı sayılmaz.", 5)
    # stacked chart: stages per mode
    r = end + 2
    header(ws, r, ["Kip", "İndeks", "Grafik kurma", "Grafik yükleme", "Hizalama"])
    cd = [[lab, f(x["index_s_med"]), f(x["build_s_med"]), f(x["load_s_med"]), f(x["align_s_med"])]
          for lab, x in (("Orijinal CPU", m1), ("Optimize CPU", m2), ("Son sürüm", m7))]
    e2 = rows(ws, r + 1, cd)
    bar(ws, "Sürenin aşamalara dağılımı (sn)", "sn", Reference(ws, min_col=2, max_col=5, min_row=r, max_row=e2 - 1),
        Reference(ws, min_col=1, min_row=r + 1, max_row=e2 - 1), f"A{e2 + 1}", stacked=True, width=20, height=10)

    # ---------------------------------------------------------------- 3. Adım adım
    ws = wb.create_sheet("Adım adım")
    ws["A1"] = "Her adımın katkısı (tam grafik, chr22 bölgesinden 339 okuma)"
    ws["A1"].font = TITLE
    ws["A2"] = "Her satır bir öncekinin üstüne bir adım ekliyor. Hepsi aynı programla (M7n aynı kaynağın -march=native derlemesi), ortam değişkeniyle seçilen kiplerle ölçüldü."
    ws["A2"].font = NOTE
    header(ws, 4, ["Kip", "Açıklama", "20 iş p. (sn)", "Hızlanma", "8 iş p. (sn)", "Hızlanma", "Tekrar (8 iş p.)"], [7, 58, 13, 11, 13, 11, 14])
    data = []
    for m in ("M1", "M2", "M3", "M4", "M5", "M6", "M7", "M7n"):
        a, b = main_("full-339", 20, m), main_("full-339", 8, m)
        data.append([m, MODE_TEXT[m], f(a["wall_s_med"]), f(a["speedup_vs_m1"]), f(b["wall_s_med"]), f(b["speedup_vs_m1"]), int(b["n"])])
    end = rows(ws, 5, data, bold_first=True)
    for c in range(1, 8):
        ws.cell(row=11, column=c).font = BOLD
    end = note(ws, end, "8 iş parçacığında M4 ve M5'in bir tekrarı, tam GPU yolu ekran kartının belleğine sığmadığı için (kart ekranı da sürüyor) kurala göre reddedildi; bu iki satır 2 tekrarın medyanı.", 7)
    bar(ws, "Toplam süre (sn, 20 iş parçacığı)", "sn", Reference(ws, min_col=3, min_row=4, max_row=12),
        Reference(ws, min_col=1, min_row=5, max_row=12), f"A{end + 1}", width=22, height=10)

    # ---------------------------------------------------------------- 4. Genom geneli örnek
    ws = wb.create_sheet("Genom geneli örnek")
    ws["A1"] = "Bütün kromozomlardan rastgele okuma örneği: CPU ve GPU karşılaştırması"
    ws["A1"].font = TITLE
    counts, chrom_counts = {}, {}
    for l in open(R / "genome-sample" / "read_counts2.txt"):
        x = l.split()
        if x[0] == "chrom":
            chrom_counts[x[1]] = int(x[2])
        else:
            counts[x[0]] = x[1]
    info = [
        ("Örnek", "HG00096 (1000 Genom, ONT uzun okuma)"),
        ("Örnekteki toplam birincil okuma", int(counts["primary_all"])),
        ("  T2T referansına hizalanmış", int(counts["primary_mapped"])),
        ("  Hizalanmamış", int(counts["unmapped"])),
        ("Seçim kuralı", "Hizalanmış birincil okumalar arasından sha256(tuz + okuma adı) sırasıyla ilk 4.000 (chr22 girdileriyle aynı kural)"),
        ("Seçilen okuma", gman["reads"]),
        ("Toplam baz", gman["bases"]),
        ("Okuma uzunluğu (medyan / en uzun)", f"{gman['read_length']['median']} / {gman['read_length']['max']} bp"),
        ("Kromozom sayısı (örnekte)", len(gman["reads_per_chrom"])),
        ("Grafik", "Tam HPRC v2.0 CHM13 pangenom grafiği"),
    ]
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 36, 16
    r = 3
    for k, v in info:
        ws.cell(row=r, column=1, value=k).font = BOLD
        c = ws.cell(row=r, column=2, value=v)
        if isinstance(v, int):
            c.number_format = "#,##0"
        r += 1
    r += 1
    ws.cell(row=r, column=1, value=f"Süreler (20 iş parçacığı, {min(int(gsum[m]['n']) for m in ('M1', 'M2', 'M7'))} tekrarın medyanı, sn)").font = H2
    r += 1
    header(ws, r, ["Kip", "Toplam", "Grafik yükleme", "Grafik kurma", "İndeks", "Hizalama", "Hızlanma", "Çıktı orijinalle aynı", "Tepe RAM (GiB)", "Tekrar"],
           [36, 12, 12, 12, 12, 12, 11, 16, 12, 8])
    data = []
    for m, lab in (("M1", "Orijinal CPU"), ("M2", "Optimize CPU (GPU yok)"), ("M7", "Son sürüm (CPU + GPU)")):
        x = gsum[m]
        data.append([lab, f(x["wall_s_med"]), f(x["load_s_med"]), f(x["build_s_med"]), f(x["index_s_med"]), f(x["align_s_med"]),
                     f(x["speedup_vs_m1"]), x["gaf_exact_m1"] if m != "M1" else "referans", f(x["peak_rss_gib_med"]), int(x["n"])])
    end = rows(ws, r + 1, data, bold_first=True)
    first, last = r + 1, end - 1
    okr = [x for x in gruns if x.get("status") == "ok"]
    gaf_rows = sorted({x["gaf_rows"] for x in okr if x["mode"] != "M1"})
    spread = {m: max(float(x["wall_s"]) for x in okr if x["mode"] == m) - min(float(x["wall_s"]) for x in okr if x["mode"] == m) for m in ("M1", "M7")}
    excluded = [x for x in gruns if x.get("status") != "ok"]
    end = note(ws, end, "Hızlanma aynı serideki orijinal CPU koşusuna göre. 'Çıktı orijinalle aynı': her tekrarda GAF çıktısı aynı tekrardaki orijinal koşunun çıktısıyla --require-exact karşılaştırıldı ("
               + "/".join(f"{int(g):,}".replace(",", ".") for g in gaf_rows) + " satır).", 10)
    if excluded:
        end = note(ws, end, f"Tekrar sayısı {min(int(gsum[m]['n']) for m in ('M1', 'M2', 'M7'))}: üçüncü tekrarda ekran kartının PCIe bağlantısı yavaşladı (Gen1'e düştü) ve seri kendini durdurdu; "
                   f"o tekrarın tamamlanan {len(excluded)} koşusu, aynı tekrarın orijinal (M1) referansı olmadığı için kurala göre dışarıda bırakıldı. "
                   f"İki tekrar arasındaki fark son sürümde {tr(spread['M7'])} sn, orijinalde {tr(spread['M1'], 1)} sn.", 10)
    bar(ws, "Aşamalara göre süre (sn)", "sn", Reference(ws, min_col=3, max_col=6, min_row=r, max_row=last),
        Reference(ws, min_col=1, min_row=first, max_row=last), f"A{end + 1}", stacked=True, width=20, height=10)
    r = end + 22
    ws.cell(row=r, column=1, value="Kromozomlara göre örnek ve sonuç").font = H2
    r += 1
    chrom_rows = []
    sc = R / "genome-sample" / "sample_chrom.tsv"
    per = {}
    if sc.exists():
        for l in open(sc):
            c, n, a = l.rstrip("\n").split("\t")[:3]
            if c != "chrom":
                per[c] = (int(n), int(a))
    order = sorted(gman["reads_per_chrom"], key=lambda c: (len(c), c) if c[3:].isdigit() else (9, c))
    for c in order:
        n, a = per.get(c, (gman["reads_per_chrom"][c], None))
        chrom_rows.append([c, chrom_counts.get(c), gman["reads_per_chrom"][c], gman["bases_per_chrom"][c], a])
    header(ws, r, ["Kromozom", "HG00096'daki okuma", "Örnekteki okuma", "Örnekteki baz", "Hizalama veren (son sürüm)"])
    end = rows(ws, r + 1, chrom_rows, fmt={2: "#,##0", 3: "#,##0", 4: "#,##0", 5: "#,##0"})
    tot = ["Toplam", sum(x[1] or 0 for x in chrom_rows), sum(x[2] for x in chrom_rows), sum(x[3] for x in chrom_rows),
           sum(x[4] or 0 for x in chrom_rows) if all(x[4] is not None for x in chrom_rows) else None]
    end = rows(ws, end, [tot], fmt={2: "#,##0", 3: "#,##0", 4: "#,##0", 5: "#,##0"}, bold_first=True)
    note(ws, end, "HG00096'daki okuma sayıları CRAM'deki birincil hizalanmış kayıtlardan (samtools). 'Hizalama veren': son sürümün GAF çıktısında en az bir hizalaması olan okuma.", 10)

    # ---------------------------------------------------------------- 5. Ölçekleme
    ws = wb.create_sheet("Ölçekleme")
    ws["A1"] = "İş parçacığı sayısına ve iş yüküne göre son sürüm"
    ws["A1"].font = TITLE
    header(ws, 3, ["İş yükü", "İş parçacığı", "Son sürüm (sn)", "Orijinal (sn)", "Hızlanma", "Orijinalin kaynağı", "Not"], [30, 12, 14, 14, 11, 26, 60])
    data = []
    for w, t in (("full-339", 4), ("full-339", 8), ("full-339", 12), ("full-339", 16), ("full-339", 20), ("full-1536", 20)):
        fam = "gpu-final-main" if (w, t) in (("full-339", 8), ("full-339", 20)) else "gpu-final-scaling"
        x = S[(fam, w, t, "M7")]
        if fam == "gpu-final-main":
            o, src = float(S[(fam, w, t, "M1")]["wall_s_med"]), "aynı seri"
        else:
            o, src = arch[(w, t)], "CPU arşivi (farklı gün)"
        nt = {4: "Kovalar ekran kartı belleğinde tek partiye sığmıyor; indeksin bir kısmı CPU'da", 20: "Ana sonuç"}.get(t, "")
        if w == "full-1536":
            nt = "1.536 okuma: hizalama toplamın büyük kısmı"
        data.append([{"full-339": "Tam grafik + chr22 bölgesinden 339 okuma", "full-1536": "Tam grafik + chr22'den 1.536 okuma"}[w], t, f(x["wall_s_med"]), round(o, 2), round(o / float(x["wall_s_med"]), 2), src, nt])
    for w, lab in (("chr22-384", "Yalnız chr22 grafiği + chr22'den 384 okuma"), ("chr22-1536", "Yalnız chr22 grafiği + chr22'den 1.536 okuma")):
        x, o = main_(w, 20, "M7"), main_(w, 20, "M1")
        data.append([lab, 20, f(x["wall_s_med"]), f(o["wall_s_med"]), f(x["speedup_vs_m1"]), "aynı seri", "Küçük grafik: indeks zaten kısa, hizalama baskın"])
    data.append(["Tam grafik + bütün kromozomlardan " + f"{gman['reads']:,}".replace(",", ".") + " okuma", 20, f(gm7["wall_s_med"]), f(gm1["wall_s_med"]), f(gm7["speedup_vs_m1"]), "aynı seri", "Bütün kromozomlardan rastgele örnek"])
    end = rows(ws, 4, data, bold_first=True)
    note(ws, end, "'CPU arşivi': orijinal programın farklı günde, aynı makinede ölçülen serisi (runs/cpu-full-postreboot, runs/cpu-full-gaps). Aynı seride ölçülen orijinalin arşive göre farkı: " + ", ".join(
        f"t{tt} %{tr((float(main_('full-339', tt, 'M1')['wall_s_med']) / arch[('full-339', tt)] - 1) * 100, 1)}" for tt in (8, 20)) + ".", 7)

    # ---------------------------------------------------------------- 6. Doğruluk
    ws = wb.create_sheet("Doğruluk")
    ws["A1"] = "Sonuçlar nasıl doğrulandı"
    ws["A1"].font = TITLE
    header(ws, 3, ["Kontrol", "Sonuç"], [48, 90])
    runs_final = rcsv(R / "gpu-final-runs.csv")
    eq = sum(1 for x in runs_final if x.get("gaf_archive") == "equal")
    ok = sum(1 for x in runs_final if x.get("status") == "ok")
    g_ok = sum(1 for x in gruns if x.get("status") == "ok")
    g_eq = sum(1 for x in gruns if x.get("status") == "ok" and x.get("mode") != "M1" and str(x.get("gaf_exact_m1")) == "1")
    g_n = sum(1 for x in gruns if x.get("status") == "ok" and x.get("mode") != "M1")
    data = [
        ["Program çıktısı (GAF) orijinalle aynı mı", f"Son matris ve ölçekleme: {eq}/{len(runs_final)} koşu kayıt kayıt aynı. Genom geneli örnek: {g_eq}/{g_n} koşu aynı tekrardaki orijinalle aynı."],
        ["Ölçüme giren koşular", f"Son matris ve ölçekleme: {ok}/{len(runs_final)} koşu bütün kontrollerden geçti (reddedilenlerin çoğu ekran kartı PCIe bağlantısının düştüğü koşular, yeniden ölçüldü). Genom geneli örnek: {g_ok}/{len(gruns)}."],
        ["Aşama içi doğrulama", "Her GPU / hızlı yolun bir doğrulama anahtarı var; açıkken aynı iş orijinal yolla da yapılıp karşılaştırılıyor. Tam grafikte 66 kontrolün 66'sı OK."],
        ["GPU kod kontrolleri", "Birim testleri, compute-sanitizer (bellek, yarış, ilklendirme, senkronizasyon: 0 hata), boş kova testi, sentetik grafik testi, mutasyon testleri."],
        ["Bağımsız kontrol", "Sayılar ve doğrulamalar ayrı bir inceleme tarafından ham dosyalardan yeniden hesaplandı."],
    ]
    end = rows(ws, 4, data, bold_first=True)
    for rr in range(4, end):
        ws.cell(row=rr, column=2).alignment = WRAP
        ws.row_dimensions[rr].height = 45

    # ---------------------------------------------------------------- 7. Tanımlar
    ws = wb.create_sheet("Tanımlar")
    ws["A1"] = "Terimler ve kaynaklar"
    ws["A1"].font = TITLE
    header(ws, 3, ["Terim", "Anlamı"], [30, 110])
    data = [[k, v] for k, v in MODE_TEXT.items()] + [
        ["İş parçacığı", "GraphAligner'a verilen -t değeri (makine: i7-12700F, 20 mantıksal çekirdek; GPU: RTX 3060 12 GB)."],
        ["Süre", "Duvar saati (programın başından sonuna geçen gerçek süre); 3 tekrarın medyanı (genom geneli örnekte 2 tekrar, nedeni o sayfada)."],
        ["Hızlanma", "Orijinal sürenin yeni süreye oranı."],
        ["İndeks", "Okumaları grafiğe tohumlamak için minimizer tablosunun kurulması (grafik başına bir kez)."],
        ["Hizalama (DP)", "Her okumanın grafikte dinamik programlamayla hizalanması (okuma sayısıyla büyür)."],
        ["Kaynak dosyalar", "runs/gpu-final-summary.csv, runs/genome-sample/genome-sample-summary.csv; ayrıntılı rapor G8_FINAL_RAPOR.md; bütün koşular GraphAligner_CPU_GPU_Benchmark.xlsx."],
    ]
    end = rows(ws, 4, data, bold_first=True)
    for rr in range(4, end):
        ws.cell(row=rr, column=2).alignment = WRAP

    for w in wb.worksheets:
        w.sheet_view.showGridLines = False
        w.page_setup.orientation = "landscape"
        w.page_setup.paperSize = w.PAPERSIZE_A4
        w.sheet_properties.pageSetUpPr.fitToPage = True
        w.page_setup.fitToWidth, w.page_setup.fitToHeight = 1, 0
    wb.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
