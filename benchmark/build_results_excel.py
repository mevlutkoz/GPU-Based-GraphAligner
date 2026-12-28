#!/usr/bin/env python3
"""Okunması kolay sonuç çalışma kitabı: benchmark/GraphAligner_Sonuclar.xlsx.

Süreler ham kayıtlardan okunur:
- runs/gpu-dp-upstream, runs/gpu-dp-d5final (son iki seri; metrics.json)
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
    "M1": "Orijinal kod yolu (CPU)",
    "M2": "Yalnız CPU iyileştirmeleri (GPU yok)",
    "M3": "+ İndeks kova kurulumu GPU'da (G2)",
    "M4": "+ Optimize CPU minimizer üretimi",
    "M5": "+ Minimizer üretimi GPU'da (G3)",
    "M6": "+ Hızlı grafik kurma (G4)",
    "M7": "1. bölümün sonu: + hızlı GFA yükleme, paralel indeks adımları (G5+G6)",
    "M7n": "1. bölümün sonu, -march=native derleme",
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


PH = (("load_graph", "Grafik yükleme"), ("build_graph", "Grafik kurma"), ("minimizer_index", "İndeks kurma"), ("alignment", "Hizalama"))
INP = (("genome-4000", "Tam grafik, bütün kromozomlardan rastgele 4.000 okuma"), ("full-339", "Tam grafik, chr22 bölgesinden 339 okuma"), ("chr22-1536", "Yalnız chr22 grafiği, 1.536 okuma"))


def series():
    """Son iki seri: (iş yükü, sürüm) -> aşama medyanları, doğrudan metrics.json'dan. upstream/final aynı seri; part1/cpu/gpu diğer seri."""
    v, hashes = {}, {}
    for w, _ in INP:
        for d, k, name in (("gpu-dp-upstream", "upstream", "upstream"), ("gpu-dp-upstream", "gpu", "final"),
                           ("gpu-dp-d5final", "M7", "part1"), ("gpu-dp-d5final", "cpu", "cpu"), ("gpu-dp-d5final", "gpu", "gpu")):
            m = [json.loads(next((R / d / f"{w}-{k}-r{i}").glob("*/metrics.json")).read_text()) for i in (1, 2, 3)]
            v[w, name] = {p: st.median(x["phases"][p]["wall_s"] for x in m) for p, _ in PH} | {"wall": st.median(x["wall_s"] for x in m), "rss": st.median(x["peak_rss_kib"] for x in m) / 2**20}
            hashes.setdefault(w, []).extend(x["sorted_gaf_sha256"] for x in m)
    n = sum(len(h) for h in hashes.values())
    eq = sum(sum(x == h[0] for x in h) for h in hashes.values())  # h[0]: orijinal programın ilk koşusu
    return v, eq, n


def plain(ws, r, text, cols, height=32):
    note(ws, r, "• " + text, cols)
    ws.cell(row=r, column=1).font = Font(color="000000")
    ws.row_dimensions[r].height = height
    return r + 1


def before_after(ws, r, v, w):
    """Aşama aşama önce / sonra tablosu; bir sonraki boş satırı döndürür."""
    a, b = v[w, "upstream"], v[w, "final"]
    header(ws, r, ["Aşama", "Önce: orijinal (sn)", "Sonra: son sürüm (sn)", "Hızlanma (kat)"])
    end = rows(ws, r + 1, [[f"{i}. {n}", f(a[p]), f(b[p]), f(a[p] / b[p], 1)] for i, (p, n) in enumerate(PH, 1)] + [["TOPLAM", f(a["wall"]), f(b["wall"]), f(a["wall"] / b["wall"], 1)]], fmt={4: "0.0"}, bold_first=True)
    for c in range(1, 5):
        ws.cell(row=end - 1, column=c).font, ws.cell(row=end - 1, column=c).fill = BOLD, KEYFILL
    return end


def new_sheets(wb, v, eq, n):
    ws = wb.active
    ws.title = "Özet"
    ws["A1"], ws["A1"].font = "GraphAligner hızlandırma: önce ve sonra", TITLE
    ws["A2"], ws["A2"].font = "Aynı bilgisayar, 20 iş parçacığı, 3 tekrarın medyanı. Orijinal program ile son sürüm aynı seride dönüşümlü çalıştırıldı.", NOTE
    for c, wd in zip("ABCDEF", (54, 20, 20, 16, 16, 16)):
        ws.column_dimensions[c].width = wd
    g = "genome-4000"
    a, b = v[g, "upstream"]["wall"], v[g, "final"]["wall"]
    for c, (lab, val) in enumerate((("Önce: orijinal program (sn)", a), ("Sonra: son sürüm (sn)", b), ("Hızlanma (kat)", a / b)), 2):
        ws.cell(row=4, column=c, value=lab).font = BOLD
        ws.cell(row=4, column=c).alignment = WRAP
        x = ws.cell(row=5, column=c, value=f(val, 1 if c == 4 else 2))
        x.font, x.fill, x.number_format = BIG, KEYFILL, "0.0" if c == 4 else "0.00"
    ws.row_dimensions[4].height = ws.row_dimensions[5].height = 32
    ws.cell(row=5, column=1, value="Bütün kromozomlardan rastgele 4.000 okuma, toplam süre").font = BOLD
    r = 7
    ws.cell(row=r, column=1, value="Toplam süre, üç girdi").font = H2
    header(ws, r + 1, ["Girdi", "Önce (sn)", "Sonra (sn)", "Hızlanma (kat)"])
    r = rows(ws, r + 2, [[lab, f(v[w, "upstream"]["wall"]), f(v[w, "final"]["wall"]), f(v[w, "upstream"]["wall"] / v[w, "final"]["wall"], 1)] for w, lab in INP], fmt={4: "0.0"}, bold_first=True) + 1
    ws.cell(row=r, column=1, value="Hangi adım ne kadar sürüyordu, şimdi ne kadar (4.000 rastgele okuma)").font = H2
    first = r + 1
    end = before_after(ws, first, v, g)
    r = end + 1
    for t in ("İlk üç adım grafik başına bir kez yapılır; hizalama okuma sayısıyla büyür. Bu yüzden okuma azken toplam hızlanma daha büyük (339 okumada " + tr(v["full-339", "upstream"]["wall"] / v["full-339", "final"]["wall"], 1) + " kat).",
              f"Son iki serideki {n} koşunun {eq}'inde çıktı orijinal programla kayıt kayıt aynı.",
              "İndeksin büyük kısmı ve hizalamanın büyük işleri GPU'da; grafik yükleme ve kurma CPU'da hızlandırıldı."):
        r = plain(ws, r, t, 4)
    bar(ws, "Adımların süresi (sn), 4.000 okuma", "sn", Reference(ws, min_col=2, max_col=3, min_row=first, max_row=end - 1),
        Reference(ws, min_col=1, min_row=first + 1, max_row=end - 1), f"A{r + 1}", width=24, height=11)

    ws = wb.create_sheet("Önce ve sonra")
    ws["A1"], ws["A1"].font = "Aşama aşama önce ve sonra, bütün girdiler", TITLE
    for c, wd in zip("ABCD", (34, 20, 22, 16)):
        ws.column_dimensions[c].width = wd
    r = 3
    for w, lab in INP:
        ws.cell(row=r, column=1, value=lab).font = H2
        r = before_after(ws, r + 1, v, w) + 1
    r = note(ws, r, "Her satır kendi medyanıdır ve program açılış/kapanışı aşama sayılmaz; bu yüzden aşamalar toplamla tam tutmaz.", 4)
    ws.row_dimensions[r - 1].height = 32

    ws = wb.create_sheet("İki bölüm")
    ws["A1"], ws["A1"].font = "Hızlanma iki bölümden geliyor", TITLE
    for c, wd in zip("ABCDEFG", (54, 14, 18, 18, 14, 14, 14)):
        ws.column_dimensions[c].width = wd
    r = plain(ws, 2, "1. bölüm: grafik yükleme, grafik kurma ve indeks. 2. bölüm: hizalama. İki bölümün katları çarpılır.", 7, 18) + 1
    header(ws, r, ["Girdi (toplam süre, sn)", "Orijinal", "1. bölümden sonra", "2. bölümden sonra (son)", "1. bölüm (kat)", "2. bölüm (kat)", "Toplam (kat)"])
    first = r
    data = []
    for w, lab in INP:
        a, b, c = (v[w, k]["wall"] for k in ("upstream", "part1", "final"))
        data.append([lab, f(a), f(b), f(c), f(a / b, 1), f(b / c, 1), f(a / c, 1)])
    end = rows(ws, r + 1, data, fmt={5: "0.0", 6: "0.0", 7: "0.0"}, bold_first=True)
    chart = (first, end)
    r = end + 1
    ws.cell(row=r, column=1, value="4.000 rastgele okumada adım adım").font = H2
    header(ws, r + 1, ["Aşama (sn)", "Orijinal", "1. bölümden sonra", "2. bölümden sonra (son)"])
    r = rows(ws, r + 2, [[lab] + [f(v[g, k][p]) for k in ("upstream", "part1", "final")] for p, lab in PH + (("wall", "TOPLAM"),)], bold_first=True)
    for c in range(1, 5):
        ws.cell(row=r - 1, column=c).font, ws.cell(row=r - 1, column=c).fill = BOLD, KEYFILL
    r += 1
    ws.cell(row=r, column=1, value="Yalnız hizalama süresi: CPU kodu ve GPU'nun payı").font = H2
    header(ws, r + 1, ["Girdi (hizalama, sn)", "1. bölümden sonra", "Yeni CPU kodu", "GPU ile", "CPU kodu ve derleme (kat)", "GPU (kat)", "Toplam (kat)"])
    data = []
    for w, lab in INP:
        a, b, c = (v[w, k]["alignment"] for k in ("part1", "cpu", "gpu"))
        data.append([lab, f(a), f(b), f(c), f(a / b), f(b / c), f(a / c)])
    r = rows(ws, r + 2, data, bold_first=True) + 1
    r = plain(ws, r, "'1. bölümden sonra' ve yalnız hizalama tablosu aynı akşam yapılan diğer seriden (runs/gpu-dp-d5final); 'Orijinal' ve 'son' runs/gpu-dp-upstream serisinden. Son sürüm iki seride de ölçüldü, toplam sürelerin farkı en çok %"
              + tr(max(abs(v[w, "gpu"]["wall"] / v[w, "final"]["wall"] - 1) for w, _ in INP) * 100, 1) + ".", 7)
    r = plain(ws, r, "Yeni CPU kodu adımındaki kazancın kabaca %30-40'ı derleme ayarlarından (ayrı serilerden tahmin).", 7, 18)
    bar(ws, "Toplam süre (sn)", "sn", Reference(ws, min_col=2, max_col=4, min_row=chart[0], max_row=chart[1] - 1),
        Reference(ws, min_col=1, min_row=chart[0] + 1, max_row=chart[1] - 1), f"A{r + 1}", width=28, height=11)


def main():
    final = rcsv(R / "gpu-final-summary.csv")
    S = {(r["family"], r["workload"], int(r["threads"]), r["mode"]): r for r in final}
    main_ = lambda w, t, m: S[("gpu-final-main", w, t, m)]
    gsum = {r["mode"]: r for r in rcsv(R / "genome-sample" / "genome-sample-summary.csv")}
    gruns = rcsv(R / "genome-sample" / "genome-sample-runs.csv")
    gman = json.loads((B / "inputs" / "genome_sample_manifest.json").read_text())["genome_reads_4000"]
    arch = archive()

    wb = Workbook()
    v, eq2, n2 = series()
    m1, m2, m7 = (main_("full-339", 20, m) for m in ("M1", "M2", "M7"))
    gm1, gm7 = gsum["M1"], gsum["M7"]
    new_sheets(wb, v, eq2, n2)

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
        "Bir koşunun süresi iki kısımdan oluşur. Grafik başına bir kez yapılan işler (grafiği yükleme, kurma, minimizer indeksi) okuma sayısından bağımsızdır; projenin 1. bölümü bunları hızlandırdı. Hizalama okuma sayısıyla büyür; 2. bölüm onu hızlandırdı.",
        "Bu yüzden okuma az olduğunda kazanç büyük, çok olduğunda küçük görünür. Aşağıdaki deneyler bunu farklı okuma kümeleriyle gösteriyor.",
    ]:
        r = note(ws, r, line, 6)
        ws.cell(row=r - 1, column=1).font = Font(color="000000")
        ws.row_dimensions[r - 1].height = 32
    r += 1
    ws.cell(row=r, column=1, value="Grafikler").font = H2
    header(ws, r + 1, ["Grafik", "Kapsam", "Boyut", "Kromozom", "Nerede kullanıldı"], [30, 56, 13, 13, 52, 10])
    r = rows(ws, r + 2, [
        ["Tam grafik (HPRC v2.0 CHM13)", "Bütün insan genomu (CHM13 omurgası + GRCh38 + başka bireylerin haplotipleri)", mb("hprc-v2.0-mc-chm13.sv.gfa.gz") + " MB", "chr1–22, X, Y, M", "4.000 ve 339 okumalı ölçümler"],
        ["chr22 alt grafiği", "Aynı grafikten kesilmiş, yalnız 22. kromozom", mb(man["chr22_graph"]["file"]) + " MB", "chr22", "Hızlı test"],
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
        ["339 okuma", "chr22'nin 100 kb'lik bir bölgesine (20.000.001–20.100.000) hizalanmış okumaların tamamı", man["pilot_reads"]["reads"], man["pilot_reads"]["bases"], "Okuma azken durum; 1. bölümün adımları"],
        ["1.536 okuma", "chr22'nin 18–24 Mb aralığından rastgele", man["chr22_reads_1536"]["reads"], man["chr22_reads_1536"]["bases"], "chr22 grafiğinde küçük test"],
        ["384 okuma", "chr22'nin 18–24 Mb aralığından rastgele", man["chr22_reads_384"]["reads"], man["chr22_reads_384"]["bases"], "chr22 grafiğinde hızlı test"],
        ["4.000 okuma (genom geneli)", "Bütün genomdan (hizalı 9,5 milyon okuma arasından), 25 kromozomun hepsinden rastgele", gman["reads"], gman["bases"], "Ana sonuç"],
        ["Kişinin bütün okumaları", "Bütün genom", tot_reads, None, "Koşulmadı"],
    ], bold_first=True)
    for rr in range(r - 5, r):
        for c in range(1, 6):
            ws.cell(row=rr, column=c).alignment = Alignment(wrap_text=True, vertical="center")
        for c in (3, 4):
            ws.cell(row=rr, column=c).number_format = "#,##0"
        ws.row_dimensions[rr].height = 32
    r += 1
    r = note(ws, r, "'Rastgele' seçim: okuma adlarının sha256 özetine göre sıralayıp ilk N okumayı almak (tekrarlanabilir; her seferinde aynı okumalar). 'Tam grafik' kullanılan bütün koşularda aynı dosya; değişen yalnız okuma kümesi.", 6)

    # ---------------------------------------------------------------- 3. Adım adım
    ws = wb.create_sheet("1. bölüm adım adım")
    ws["A1"] = "1. bölümde her adımın katkısı (tam grafik, 339 okuma; hizalama hızlandırılmadan önce)"
    ws["A1"].font = TITLE
    ws["A2"] = "M3–M7 sırayla birer adım ekler (M3, M1'in üstüne). M2 ayrı bir denemedir: GPU olmadan bütün CPU iyileştirmeleri. M7n, M7'nin -march=native derlemesidir. Bu sayfa 19–21 Aralık serilerinden; 'Özet' 28 Aralık serilerinden. Bu yüzden aynı ölçümün süreleri birkaç saniye farklı."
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
    ws = wb.create_sheet("4.000 okuma örneği")
    ws["A1"] = "4.000 okuma nasıl seçildi: bütün kromozomlardan rastgele örnek"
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
    ws.cell(row=r, column=1, value="Süreler: 'Özet' ve 'Önce ve sonra' sayfalarında.").font = NOTE
    r += 2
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
    header(ws, r, ["Kromozom", "HG00096'daki okuma", "Örnekteki okuma", "Örnekteki baz", "Hizalama veren"])
    end = rows(ws, r + 1, chrom_rows, fmt={2: "#,##0", 3: "#,##0", 4: "#,##0", 5: "#,##0"})
    tot = ["Toplam", sum(x[1] or 0 for x in chrom_rows), sum(x[2] for x in chrom_rows), sum(x[3] for x in chrom_rows),
           sum(x[4] or 0 for x in chrom_rows) if all(x[4] is not None for x in chrom_rows) else None]
    end = rows(ws, end, [tot], fmt={2: "#,##0", 3: "#,##0", 4: "#,##0", 5: "#,##0"}, bold_first=True)
    note(ws, end, "HG00096'daki okuma sayıları CRAM'deki birincil hizalanmış kayıtlardan (samtools). 'Hizalama veren': GAF çıktısında en az bir hizalaması olan okuma.", 10)

    # ---------------------------------------------------------------- 5. Ölçekleme
    ws = wb.create_sheet("1. bölüm ölçekleme")
    ws["A1"] = "1. bölümün sonundaki sürüm: iş parçacığı sayısına ve iş yüküne göre (hizalama hızlandırılmadan önce)"
    ws["A1"].font = TITLE
    ws["A2"], ws["A2"].font = "Bu sayfa 19–21 Aralık serilerinden; 'Özet' 28 Aralık serilerinden. Bu yüzden aynı ölçümün süreleri birkaç saniye farklı.", NOTE
    header(ws, 3, ["İş yükü", "İş parçacığı", "1. bölüm sonu (sn)", "Orijinal (sn)", "Hızlanma", "Orijinalin kaynağı", "Not"], [30, 12, 14, 14, 11, 26, 60])
    data = []
    for w, t in (("full-339", 4), ("full-339", 8), ("full-339", 12), ("full-339", 16), ("full-339", 20), ("full-1536", 20)):
        fam = "gpu-final-main" if (w, t) in (("full-339", 8), ("full-339", 20)) else "gpu-final-scaling"
        x = S[(fam, w, t, "M7")]
        if fam == "gpu-final-main":
            o, src = float(S[(fam, w, t, "M1")]["wall_s_med"]), "aynı seri"
        else:
            o, src = arch[(w, t)], "CPU arşivi (farklı gün)"
        nt = {4: "Kovalar ekran kartı belleğinde tek partiye sığmıyor; indeksin bir kısmı CPU'da", 20: ""}.get(t, "")
        if w == "full-1536":
            nt = "1.536 okuma: hizalama toplamın büyük kısmı"
        data.append([{"full-339": "Tam grafik + chr22 bölgesinden 339 okuma", "full-1536": "Tam grafik + chr22'den 1.536 okuma"}[w], t, f(x["wall_s_med"]), round(o, 2), round(o / float(x["wall_s_med"]), 2), src, nt])
    for w, lab in (("chr22-384", "Yalnız chr22 grafiği + chr22'den 384 okuma"), ("chr22-1536", "Yalnız chr22 grafiği + chr22'den 1.536 okuma")):
        x, o = main_(w, 20, "M7"), main_(w, 20, "M1")
        data.append([lab, 20, f(x["wall_s_med"]), f(o["wall_s_med"]), f(x["speedup_vs_m1"]), "aynı seri", "Küçük grafik: indeks zaten kısa, hizalama baskın"])
    data.append(["Tam grafik + bütün kromozomlardan " + f"{gman['reads']:,}".replace(",", ".") + " okuma", 20, f(gm7["wall_s_med"]), f(gm1["wall_s_med"]), f(gm7["speedup_vs_m1"]), "aynı seri", "Bütün kromozomlardan rastgele örnek (2 tekrar)"])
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
        ["Son iki seri: çıktı orijinalle aynı mı", f"{eq2}/{n2} koşu kayıt kayıt aynı (orijinal program, 1. bölüm, yeni CPU kodu ve GPU; üç girdi)."],
        ["GPU'daki hizalama tabloları", "Ayrı doğrulama koşularında CPU ile karşılaştırıldı: 494,7 / 38,0 / 35,4 milyon düğüm (4.000 okuma / chr22 / 339 okuma), 0 fark."],
        ["1. bölüm: çıktı orijinalle aynı mı", f"Son matris ve ölçekleme: {eq}/{len(runs_final)} koşu kayıt kayıt aynı. Genom geneli örnek: {g_eq}/{g_n} koşu aynı tekrardaki orijinalle aynı."],
        ["1. bölüm: ölçüme giren koşular", f"Son matris ve ölçekleme: {ok}/{len(runs_final)} koşu bütün kontrollerden geçti (reddedilenlerin çoğu ekran kartı PCIe bağlantısının düştüğü koşular, yeniden ölçüldü). Genom geneli örnek: {g_ok}/{len(gruns)}."],
        ["1. bölüm: aşama içi doğrulama", "Her GPU / hızlı yolun bir doğrulama anahtarı var; açıkken aynı iş orijinal yolla da yapılıp karşılaştırılıyor. Tam grafikte 66 kontrolün 66'sı OK."],
        ["GPU kod kontrolleri", "Birim testleri, compute-sanitizer (bellek, yarış, ilklendirme, senkronizasyon: 0 hata), boş kova testi, sentetik grafik testi, mutasyon testleri."],
        ["Yeniden hesap", "Sayılar ayrı betiklerle ham dosyalardan yeniden hesaplandı."],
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
        ["Süre", "Duvar saati (programın başından sonuna geçen gerçek süre); 3 tekrarın medyanı (1. bölüm sayfalarında 2 tekrar olan satırlar belirtildi)."],
        ["Hızlanma", "Orijinal sürenin yeni süreye oranı."],
        ["İndeks", "Okumaları grafiğe tohumlamak için minimizer tablosunun kurulması (grafik başına bir kez)."],
        ["Hizalama (DP)", "Her okumanın grafikte dinamik programlamayla hizalanması (okuma sayısıyla büyür)."],
        ["Kaynak dosyalar", "Ana sonuçlar: runs/gpu-dp-upstream ve runs/gpu-dp-d5final (metrics.json). 1. bölüm: runs/gpu-final-summary.csv. Rapor: G9_FINAL_RAPOR.md."],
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
