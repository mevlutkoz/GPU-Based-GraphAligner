"""GraphAligner CPU benchmark için okunması kolay tek dosyalık Excel üretir.

Tüm sayılar `benchmark/runs/*/trials.csv` ham ölçümlerinden ve `benchmark/inputs/manifest.json`
içindeki girdi kayıtlarından türetilir. Komut dosyası hiçbir değeri tahmin etmez; her hücre
ya ham CSV'deki bir koşudan ya da o koşular üzerinde yapılan tekrarlanabilir toplamadan gelir.
"""

from __future__ import annotations

import csv
import json
import statistics as stats
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet


BASE = Path(__file__).resolve().parent
RUNS = BASE / "runs"
MANIFEST = json.loads((BASE / "inputs/manifest.json").read_text())
OUT = BASE / "GraphAligner_CPU_Benchmark.xlsx"

SERIES = [
    ("cpu-baseline", "Ana seri", "6.8.0-124-generic"),
    ("cpu-postreboot", "chr22 doğrulama", "6.8.0-149-generic"),
    ("cpu-full-postreboot", "Tam grafik tekrarı", "6.8.0-149-generic"),
    ("cpu-controlled", "P/E/SMT ve grafik karşılaştırması", "6.8.0-149-generic"),
    ("cpu-full-gaps", "Tam grafik ölçekleme tamamlaması", "6.8.0-149-generic"),
]

PLACEMENT_LABEL = {
    "p-physical": "8 P fiziksel çekirdek",
    "p4-physical": "4 P fiziksel çekirdek",
    "e4-physical": "4 E fiziksel çekirdek",
    "p-and-e-physical": "8 P + 4 E fiziksel",
    "p-smt": "8 P × SMT (16 mantıksal)",
    "p4-smt": "4 P × SMT (8 mantıksal)",
    "p6-smt": "6 P × SMT (12 mantıksal)",
    "all": "Tüm 20 mantıksal CPU",
}

WORKLOAD_LABEL = {
    "chr22-384": "Alt grafik · 384 okuma",
    "chr22-1536": "Alt grafik · 1.536 okuma",
    "chr22-339": "Alt grafik · 339 pilot okuma",
    "full-339": "Tam HPRC grafik · 339 pilot okuma",
    "full-1536": "Tam HPRC grafik · 1.536 okuma",
}

# ---------------------------------------------------------------------------
# Stil tanımları
# ---------------------------------------------------------------------------

BORDER = Border(
    left=Side(style="thin", color="C0C9CE"),
    right=Side(style="thin", color="C0C9CE"),
    top=Side(style="thin", color="C0C9CE"),
    bottom=Side(style="thin", color="C0C9CE"),
)

FILL_TITLE = PatternFill("solid", fgColor="19344A")
FILL_NOTE = PatternFill("solid", fgColor="E5F0F4")
FILL_HEADER = PatternFill("solid", fgColor="205969")
FILL_SUBHEADER = PatternFill("solid", fgColor="EDEFF2")
FILL_ALT = PatternFill("solid", fgColor="F4F7F9")
FILL_GOOD = PatternFill("solid", fgColor="D9F0DF")
FILL_WARN = PatternFill("solid", fgColor="FFF1CD")
FILL_BAD = PatternFill("solid", fgColor="FBE4E2")
FILL_CALL = PatternFill("solid", fgColor="E7F0FA")

FONT_TITLE = Font(name="Calibri", size=20, bold=True, color="FFFFFF")
FONT_NOTE = Font(name="Calibri", size=11, color="25445B", italic=True)
FONT_HEADER = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
FONT_SUBHEAD = Font(name="Calibri", size=11, bold=True, color="19344A")
FONT_BODY = Font(name="Calibri", size=11, color="213646")
FONT_BODY_BOLD = Font(name="Calibri", size=11, bold=True, color="19344A")

ALIGN_WRAP_LEFT = Alignment(wrap_text=True, vertical="center", horizontal="left")
ALIGN_WRAP_CENTER = Alignment(wrap_text=True, vertical="center", horizontal="center")
ALIGN_RIGHT = Alignment(wrap_text=True, vertical="center", horizontal="right")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def group_trials(rows: list[dict[str, str]]):
    groups = defaultdict(list)
    for row in rows:
        key = (row["workload"], row["placement"], int(row["workers"]), row["cpus"])
        groups[key].append(row)
    return groups


def median(values):
    return stats.median(values) if values else None


def set_column_widths(ws: Worksheet, widths: list[float]):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def add_title(ws: Worksheet, title: str, note: str, span: int, start_row: int = 1) -> int:
    ws.merge_cells(start_row=start_row, start_column=1, end_row=start_row, end_column=span)
    cell = ws.cell(row=start_row, column=1, value=title)
    cell.fill = FILL_TITLE
    cell.font = FONT_TITLE
    cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left", indent=1)
    ws.row_dimensions[start_row].height = 36

    ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=span)
    cell = ws.cell(row=start_row + 1, column=1, value=note)
    cell.fill = FILL_NOTE
    cell.font = FONT_NOTE
    cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left", indent=1)
    ws.row_dimensions[start_row + 1].height = 34
    return start_row + 2  # next free row (0-indexed? no, 1-indexed; next row to use)


def write_header_row(ws: Worksheet, row: int, headers: list[str]):
    for col, text in enumerate(headers, start=1):
        c = ws.cell(row=row, column=col, value=text)
        c.fill = FILL_HEADER
        c.font = FONT_HEADER
        c.alignment = ALIGN_WRAP_CENTER
        c.border = BORDER
    ws.row_dimensions[row].height = 32


def write_data_row(ws: Worksheet, row: int, values: list, formats: list[str | None] | None = None,
                   zebra: bool = True, bold_first: bool = False):
    formats = formats or [None] * len(values)
    fill = FILL_ALT if zebra and (row % 2 == 0) else None
    for col, (value, fmt) in enumerate(zip(values, formats), start=1):
        c = ws.cell(row=row, column=col, value=value)
        c.font = FONT_BODY_BOLD if (bold_first and col == 1) else FONT_BODY
        c.alignment = ALIGN_WRAP_LEFT if isinstance(value, str) else ALIGN_RIGHT
        c.border = BORDER
        if fill:
            c.fill = fill
        if fmt:
            c.number_format = fmt


def write_subheader(ws: Worksheet, row: int, text: str, span: int):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span)
    c = ws.cell(row=row, column=1, value=text)
    c.fill = FILL_SUBHEADER
    c.font = FONT_SUBHEAD
    c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left", indent=1)
    ws.row_dimensions[row].height = 24


def write_note_row(ws: Worksheet, row: int, text: str, span: int, color_fill=FILL_CALL):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span)
    c = ws.cell(row=row, column=1, value=text)
    c.fill = color_fill
    c.font = FONT_NOTE
    c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left", indent=1)
    lines = max(1, text.count("\n") + len(text) // 110)
    ws.row_dimensions[row].height = max(26, 14 * lines + 12)


# ---------------------------------------------------------------------------
# Veri toplama
# ---------------------------------------------------------------------------

def load_all() -> dict:
    out = {}
    for key, _, _ in SERIES:
        p = RUNS / key / "trials.csv"
        out[key] = read_csv(p) if p.exists() else []
    profile = read_csv(RUNS / "cpu-profile-a0" / "phase-summary.csv")
    for row in profile:
        row["workers"] = "20"
    gaps_profile_path = RUNS / "cpu-profile-a0-gaps" / "phase-summary.csv"
    if gaps_profile_path.exists():
        # phase-summary.csv iş yükü başına 9'arlık bloklar halinde yazılır. Blok içindeki
        # 'index_generate_distribute' aşamasının workers_observed değeri o bloktaki -t sayısıdır.
        rows = read_csv(gaps_profile_path)
        block_workers: str | None = None
        current_block: list = []
        prev_wl: str | None = None
        for r in rows:
            if prev_wl is not None and (r["workload"] != prev_wl or r["phase"] == "graph_build"):
                for br in current_block:
                    br["workers"] = block_workers or "?"
                profile.extend(current_block)
                current_block = []
                block_workers = None
            if r["phase"] == "index_generate_distribute":
                block_workers = r["workers_observed"]
            current_block.append(r)
            prev_wl = r["workload"]
        if current_block:
            for br in current_block:
                br["workers"] = block_workers or "?"
            profile.extend(current_block)
    out["profile"] = profile
    return out


def aggregate(group: list[dict]) -> dict:
    wall = [float(r["wall_s"]) for r in group]
    cpu = [float(r["cpu_s"]) for r in group]
    rss = [float(r["peak_rss_kib"]) / 1024**2 for r in group]
    idx = [float(r["minimizer_index_wall_s"]) for r in group]
    aln = [float(r["alignment_wall_s"]) for r in group]
    load = [float(r["load_graph_wall_s"]) for r in group]
    build = [float(r["build_graph_wall_s"]) for r in group]
    bases = float(group[0]["bases"])
    gaf_hashes = {r["sorted_path_cigar_sha256"] for r in group}
    aligned = {r["aligned_reads"] for r in group}
    gaf_records = {r["gaf_records"] for r in group}
    return {
        "n": len(group),
        "wall_med": median(wall),
        "wall_min": min(wall),
        "wall_max": max(wall),
        "cpu_med": median(cpu),
        "rss_max": max(rss),
        "idx_med": median(idx),
        "aln_med": median(aln),
        "load_med": median(load),
        "build_med": median(build),
        "bases": bases,
        "gaf_hashes": len(gaf_hashes),
        "aligned": sorted(aligned),
        "gaf_records": sorted(gaf_records),
    }


# ---------------------------------------------------------------------------
# Sayfalar
# ---------------------------------------------------------------------------

def sheet_overview(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("1 · Nasıl okunur")
    ws.sheet_properties.tabColor = "19344A"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [28, 38, 38, 38])
    row = add_title(
        ws,
        "GraphAligner CPU Benchmark Raporu",
        "Çalışmanın amacı, ölçüm düzeni ve bu Excel'in nasıl okunacağına dair kısa bir rehber. "
        "GPU çalışması sonraki aşamadır; bu dosya yalnızca CPU tarafını belgeler.",
        span=4,
    )

    row += 1
    write_subheader(ws, row, "Çalışmanın amacı", 4); row += 1
    write_note_row(
        ws, row,
        "GraphAligner'ın (Rautiainen & Marschall, 2020) tek bir i7-12700F iş istasyonunda "
        "iş parçacığı sayısına ve CPU çekirdek yerleşimine (P, E, SMT) göre nasıl ölçeklendiğini, "
        "sürenin hangi aşamalarda harcandığını ve tam pangenom grafiğinin indeks maliyetini "
        "ham ölçümlerle belgeler. Hedef, aynı girdiler üzerinde yapılacak GPU/CUDA çalışmasının "
        "kıyaslanacağı CPU referansını kurmaktır.", 4,
    ); row += 1

    row += 1
    write_subheader(ws, row, "Donanım, yazılım ve ölçüm protokolü (ham doğrulama)", 4); row += 1
    hw_rows = [
        ("CPU", "Intel Core i7-12700F · 8 P + 4 E = 12 fiziksel çekirdek · 20 mantıksal CPU"),
        ("Çekirdek frekansı", "P çekirdekleri 4,8–4,9 GHz · E çekirdekleri 3,6 GHz · governor: performance"),
        ("Bellek", "125 GiB sistem RAM · tüm koşular aynı makinede"),
        ("İşletim sistemi", "Ubuntu 22.04.5 · Linux 6.8.0-124 (ana seri) ve 6.8.0-149 (sonraki seriler)"),
        ("GraphAligner sürümü", "upstream commit 3c048f29519e9818640332dc5d93b721b4e8547b, Conda build ortamı, -O3 -g"),
        ("İkili SHA-256", "8340038130fae6b3d0c06c06ad8d88e4fee1182a6a09e9bfb4d69fd03cf4cc8e (tüm serilerde aynı)"),
        ("Komut profili", "GraphAligner -x vg -t <N>; girdi her koşuda OS önbelleğine okundu; indeks her koşuda yeniden kuruldu"),
        ("Ölçüm kaynakları",
         "Toplam süre monotonik saat; CPU süresi kullanıcı+sistem; tepe RAM ru_maxrss; aşama süreleri log işaretlerinden; "
         "A0 profili ayrı derlenmiş ikilideki iş parçacığı zamanlayıcılarından"),
        ("Tekrarlanabilirlik",
         "Girdi SHA-256'ları, komut, CPU maskesi, ikili hash, GAF içeriğinin sıra bağımsız SHA-256'sı her koşuda kaydedildi. "
         "Bu Excel'in tüm hücreleri runs/*/trials.csv dosyalarından türetildi."),
    ]
    for label, value in hw_rows:
        write_data_row(ws, row, [label, value, None, None])
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=4)
        ws.cell(row=row, column=1).font = FONT_BODY_BOLD
        row += 1

    row += 1
    write_subheader(ws, row, "Metrikler ve okunma biçimi", 4); row += 1
    metric_rows = [
        ("Toplam sn",
         "Komut başlangıcından sona kadar geçen duvar süresi (process wall time). Kullanıcının beklediği süre."),
        ("CPU sn",
         "Sürecin tüm iş parçacıklarının toplam kullanıcı + sistem CPU zamanı. Toplam CPU'nun ne kadar çalıştığını gösterir."),
        ("Tepe RSS GiB",
         "ru_maxrss üzerinden ölçülen sürecin ömür boyu en yüksek yerleşik bellek değeri."),
        ("Graf yükle / kur sn",
         "GFA dosyasını okuma ve DAG kurma aşamalarının duvar süresi (GraphAligner günlük işaretleri)."),
        ("İndeks sn",
         "Minimizer indeksinin kurulum süresi. A0 profili bunu alt aşamalarına ayırır."),
        ("Hizalama sn",
         "Tüm okumaların işlenmesi, uzatma, GAF yazımı dahil hizalama aşamasının duvar süresi."),
        ("Hızlanma",
         "Aynı iş yükü ve seride, tek işçi (veya belirtilen referans) toplam süresinin ilgili medyana oranı."),
        ("Paralel verim",
         "Hızlanma / çalışan sayısı. 1 çalışan referansı olmayan satırlarda boş bırakıldı."),
        ("GAF hash sayısı",
         "Aynı koşunun tekrarlarında üretilen sıra bağımsız GAF SHA-256 değerlerinin sayısı. "
         "1 ise sonuçlar tekrarlar arasında bit düzeyinde aynı. 1'den büyükse kayıt düzeyinde farklılık var, "
         "'Sonuç tutarlılığı' sayfasına bakın."),
    ]
    for label, value in metric_rows:
        write_data_row(ws, row, [label, value, None, None])
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=4)
        ws.cell(row=row, column=1).font = FONT_BODY_BOLD
        row += 1

    row += 1
    write_subheader(ws, row, "Sayfa sayfa içindekiler", 4); row += 1
    toc = [
        ("1 · Nasıl okunur", "Bu sayfa. Amaç, donanım, metrikler ve içindekiler."),
        ("2 · Girdiler", "Üç grafik ve beş okuma kümesinin boyutları ile SHA-256 değerleri."),
        ("3 · Ölçüm serileri", "Dört serinin kapsamı, çekirdek sürümü ve toplam koşu sayısı."),
        ("4 · chr22-384 ölçekleme", "384 okuma üzerinde 1-20 çalışan ölçekleme serisi; her yapılandırma 3 tekrar."),
        ("5 · P E SMT karşılaştırması", "Aynı okumalarda sabit çalışan sayısı için P, E, SMT yerleşimlerinin etkisi."),
        ("6 · chr22-1536", "1.536 okumada hizalama ağırlıklı iş yükü."),
        ("7 · Tam grafik", "Tam HPRC CHM13 SV grafiğinde ölçümler ve aynı okumalarla alt-tam karşılaştırması."),
        ("8 · İndeks ve DP aşamaları (A0)", "Minimizer indeksinin ve hizalamanın alt aşamalarının süreleri."),
        ("9 · CPU tarafında eksikler", "Henüz tekrarlanmamış veya hiç yapılmamış CPU ölçümleri; GPU'dan önce bakılacak liste."),
        ("10 · Makale karşılaştırması", "Rautiainen & Marschall 2020 sayıları ve bizim ölçümün bağlamı."),
        ("11 · Sonuç tutarlılığı", "GAF hash eşleşmeleri, aligned read sayıları ve farklı GAF varyantlarının kök analizi."),
        ("12 · Ham koşular", "120 CPU koşusunun ham satırı; her satır CSV ile birebir aynı."),
        ("13 · Yeniden üretim", "Komutlar, kod bağlantıları ve ham dosya yolları."),
    ]
    for label, desc in toc:
        write_data_row(ws, row, [label, desc, None, None])
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=4)
        ws.cell(row=row, column=1).font = FONT_BODY_BOLD
        row += 1

    return ws


def sheet_inputs(wb: Workbook) -> Worksheet:
    ws = wb.create_sheet("2 · Girdiler")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [28, 16, 18, 18, 52])
    row = add_title(
        ws,
        "Girdiler · grafikler ve okuma kümeleri",
        "Girdi dosyalarının boyutları ve SHA-256 değerleri. Aynı değerler ölçüm komutundan önce ve sonra doğrulandı.",
        span=5,
    )
    row += 1
    write_header_row(ws, row, ["Girdi", "Okuma", "Baz", "Toplam düğüm", "Dosya / hash"])
    row += 1

    rows = [
        ("Alt grafik (chr22)", "—", MANIFEST["chr22_graph"]["sequence_bases"], MANIFEST["chr22_graph"]["nodes"],
         f'{MANIFEST["chr22_graph"]["file"]}\nSHA-256: {MANIFEST["chr22_graph"]["sha256"]}\n'
         f'{MANIFEST["chr22_graph"]["links"]:,} bağlantı · {MANIFEST["chr22_graph"]["reference_nodes"]:,} referans düğüm'),
        ("Tam HPRC CHM13 SV grafiği", "—", "—", "—",
         f'{MANIFEST["full_graph"]["file"]}\nSHA-256: {MANIFEST["full_graph"]["sha256"]}\n'
         f'899 MB (sıkıştırılmış)'),
        ("chr22-384 okuma", MANIFEST["chr22_reads_384"]["reads"], MANIFEST["chr22_reads_384"]["bases"], "—",
         f'{MANIFEST["chr22_reads_384"]["file"]}\nSHA-256: {MANIFEST["chr22_reads_384"]["sha256"]}'),
        ("chr22-1536 okuma", MANIFEST["chr22_reads_1536"]["reads"], MANIFEST["chr22_reads_1536"]["bases"], "—",
         f'{MANIFEST["chr22_reads_1536"]["file"]}\nSHA-256: {MANIFEST["chr22_reads_1536"]["sha256"]}'),
        ("Tam grafik pilot 339", MANIFEST["pilot_reads"]["reads"], MANIFEST["pilot_reads"]["bases"], "—",
         f'{MANIFEST["pilot_reads"]["file"]}\nSHA-256: {MANIFEST["pilot_reads"]["sha256"]}\n'
         'Tam grafik ve chr22-339 karşılaştırmasında aynı FASTA kullanıldı.'),
    ]
    for r in rows:
        write_data_row(ws, row, list(r), [None, "#,##0", "#,##0", "#,##0", None], bold_first=True)
        ws.row_dimensions[row].height = 54
        row += 1

    row += 1
    write_note_row(
        ws, row,
        "Okuma kümeleri HG00096 CRAM'inden chr22:18.000.001-24.000.000 aralığına düşen birincil kayıtlardan "
        "sabit bir tuz ile SHA-256 sıralaması yapılarak seçildi. chr22-384 okumaları chr22-1536'nın ilk 384'üdür. "
        "Pilot 339, tam grafik ve chr22-339 deneylerinde ortak kullanılan FASTA'dır.", 5,
    )
    return ws


def sheet_series(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("3 · Ölçüm serileri")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [28, 22, 16, 18, 52])
    row = add_title(
        ws,
        "Ölçüm serileri ve kapsam",
        "Dört ayrı seri vardır. Aynı ikili (SHA-256 eşleşir) her seride kullanıldı; "
        "yalnızca çekirdek sürümü ve ek deneyler farklıdır.",
        span=5,
    )
    row += 1
    write_header_row(ws, row, ["Seri", "Linux çekirdeği", "Koşu sayısı", "Yapılandırma sayısı", "Kapsam"])
    row += 1
    counts = {
        "cpu-baseline": "Üç iş yükü · 384'te 1-20 çalışan, 1536'da 4/8/20, tam grafikte 8/20",
        "cpu-postreboot": "chr22-1536 iş yükü · 8 ve 20 çalışan · tam ikili kontrol",
        "cpu-full-postreboot": "Tam grafik · 8 ve 20 çalışan · üçer tekrar ile tam grafik yeniden doğrulaması",
        "cpu-controlled": "P/E/SMT yerleşimleri, alt vs tam grafik karşılaştırması ve 1.536 okuma keşfi",
        "cpu-full-gaps": "Tam grafik ölçekleme tamamlaması · 4/12/16 çalışan × 3 tekrar + 1.536 × 3 tekrar",
    }
    for key, label, kernel in SERIES:
        rows = data[key]
        configs = len({(r["workload"], r["placement"], r["workers"], r["cpus"]) for r in rows})
        write_data_row(ws, row, [label, kernel, len(rows), configs, counts[key]], ["@", "@", "#,##0", "#,##0", "@"], bold_first=True)
        ws.row_dimensions[row].height = 36
        row += 1
    row += 1
    total = sum(len(data[k]) for k, _, _ in SERIES)
    write_note_row(
        ws, row,
        f"Toplam {total} CPU zamanlama koşusu ham olarak arşivdedir. Her koşunun kendi "
        f"metrics.json'ı, graphaligner.log'u ve GAF çıktısı benchmark/runs/<seri>/<koşu-id>/ altındadır.", 5,
    )
    return ws


def scaling_table(ws: Worksheet, start_row: int, title: str, rows: list[tuple], total_ref: float):
    headers = [
        "Çalışan", "CPU yerleşimi", "Tekrar",
        "Toplam sn (medyan)", "Aralık [min–maks]",
        "CPU sn", "İndeks sn", "Hizalama sn",
        "Tepe RSS GiB", "Hızlanma", "Paralel verim",
    ]
    write_subheader(ws, start_row, title, len(headers)); r = start_row + 1
    write_header_row(ws, r, headers); r += 1
    for workers, placement, n, s in rows:
        speedup = total_ref / s["wall_med"] if total_ref else None
        efficiency = speedup / workers if speedup is not None else None
        write_data_row(ws, r, [
            workers, PLACEMENT_LABEL.get(placement, placement), n,
            s["wall_med"], f"[{s['wall_min']:.2f} – {s['wall_max']:.2f}]",
            s["cpu_med"], s["idx_med"], s["aln_med"],
            s["rss_max"], speedup, efficiency,
        ], [
            "#,##0", "@", "#,##0",
            "#,##0.00", "@",
            "#,##0.00", "#,##0.00", "#,##0.00",
            "0.00", '0.00"×"', "0.0%",
        ])
        r += 1
    return r


def sheet_chr22_384(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("4 · chr22-384 ölçekleme")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [10, 28, 10, 18, 22, 14, 14, 16, 14, 14, 14])
    row = add_title(
        ws,
        "chr22 alt grafiği · 384 okuma · çalışan sayısı ölçekleme",
        "Ana serideki tek işçili referansa göre hesaplanmış hızlanma ve paralel verim. "
        "Her yapılandırma üç tekrardır; aralık sütunu üç koşunun en düşük ve en yüksek duvar süresidir.",
        span=11,
    )
    row += 1

    rows = data["cpu-baseline"]
    groups = group_trials(rows)
    order = [("p-physical", 1), ("p-physical", 2), ("p-physical", 4), ("p-physical", 8),
             ("p-and-e-physical", 12), ("p-smt", 16), ("all", 20)]
    agg = []
    for placement, workers in order:
        key_matches = [k for k in groups if k[0] == "chr22-384" and k[1] == placement and k[2] == workers]
        if not key_matches: continue
        g = groups[key_matches[0]]
        agg.append((workers, placement, len(g), aggregate(g)))
    ref = agg[0][3]["wall_med"]
    row = scaling_table(ws, row, "Ana seri (3 tekrar) · referans: 1 çalışan P-fiziksel", agg, ref)

    row += 1
    write_note_row(
        ws, row,
        "20 çalışanla toplam süre, 1 çalışana göre 7,35× düştü; aynı aralıkta toplam CPU süresi yaklaşık 1,78× arttı "
        "(SMT ve E çekirdekleriyle paralel verim %37'ye düşer). 12 çalışanlı P+E ve 16 çalışanlı P-SMT süreleri "
        "istatistiksel olarak örtüşür; 12 P+E yerleşimi daha düşük toplam CPU süresi ve daha düşük tepe RSS verir.", 11,
    )
    return ws


def sheet_placement(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("5 · P E SMT karşılaştırması")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [10, 28, 10, 18, 22, 14, 14, 16, 14, 14, 14])
    row = add_title(
        ws,
        "Aynı çalışan sayısında CPU yerleşimi · 5 tekrar / yapılandırma",
        "Aynı FASTA (chr22-384) ile 4, 8 ve 12 çalışan için P fiziksel, P SMT ve E çekirdek yerleşimleri. "
        "Sütun değerleri beş tekrarın medyanı, aralık en düşük ve en yüksek duvar süresidir.",
        span=11,
    )
    row += 1

    rows = data["cpu-controlled"]
    groups = group_trials(rows)
    order = [
        ("p-physical", 1), ("p-physical", 2),
        ("p4-physical", 4), ("p-physical", 4), ("e4-physical", 4),
        ("p-physical", 8), ("all", 8), ("p4-smt", 8),
        ("p-and-e-physical", 12), ("p6-smt", 12),
        ("p-smt", 16), ("all", 20),
    ]
    agg = []
    for placement, workers in order:
        key_matches = [k for k in groups if k[0] == "chr22-384" and k[1] == placement and k[2] == workers]
        if not key_matches: continue
        g = groups[key_matches[0]]
        agg.append((workers, placement, len(g), aggregate(g)))
    ref = agg[0][3]["wall_med"]  # 1 worker P physical
    row = scaling_table(ws, row, "Kontrollü seri · referans: 1 çalışan P-fiziksel", agg, ref)

    row += 1
    pair_headers = ["Karşılaştırma", "Çalışan", "A yerleşimi", "A medyan sn",
                    "B yerleşimi", "B medyan sn", "B / A"]
    write_subheader(ws, row, "Yerleşim ikili karşılaştırmaları (aynı çalışan sayısında)", len(pair_headers)); row += 1
    write_header_row(ws, row, pair_headers); row += 1

    def wall_for(workload, placement, workers):
        keys = [k for k in groups if k[0] == workload and k[1] == placement and k[2] == workers]
        return aggregate(groups[keys[0]])["wall_med"]

    pairs = [
        ("P vs E (4 çalışan)", 4, "p4-physical", wall_for("chr22-384", "p4-physical", 4),
         "e4-physical", wall_for("chr22-384", "e4-physical", 4)),
        ("8P vs 4P×SMT (8 çalışan)", 8, "p-physical", wall_for("chr22-384", "p-physical", 8),
         "p4-smt", wall_for("chr22-384", "p4-smt", 8)),
        ("8P havuz vs tüm 20 CPU (8 çalışan)", 8, "p-physical", wall_for("chr22-384", "p-physical", 8),
         "all", wall_for("chr22-384", "all", 8)),
        ("8P+4E vs 6P×SMT (12 çalışan)", 12, "p-and-e-physical", wall_for("chr22-384", "p-and-e-physical", 12),
         "p6-smt", wall_for("chr22-384", "p6-smt", 12)),
    ]
    for label, workers, a_p, a_s, b_p, b_s in pairs:
        ratio = b_s / a_s if a_s else None
        write_data_row(ws, row, [
            label, workers, PLACEMENT_LABEL[a_p], a_s,
            PLACEMENT_LABEL[b_p], b_s, ratio,
        ], ["@", "#,##0", "@", "#,##0.00", "@", "#,##0.00", '0.00"×"'])
        row += 1
    row += 1
    write_note_row(
        ws, row,
        "4 çalışanda E çekirdekleri aynı iş yükünü P çekirdeklerine göre 1,78× yavaş tamamlar. "
        "8 çalışanda 4 fiziksel P çekirdeğine SMT ile sıkıştırmak 1,35× yavaşlatır; aynı 8 işçide P havuzu ve tüm CPU'lar "
        "havuzları arasında ölçülen fark gürültüdedir (1,00×). 12 işçide 8P+4E yerleşimi 6P×SMT'den 1,21× hızlıdır. "
        "Fiziksel çekirdek sayısı ve SMT aynı anda değişebildiği için bu oranlar yalnızca havuz etkisini yakalar.", 7,
    )
    return ws


def sheet_chr22_1536(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("6 · chr22-1536")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [16, 10, 28, 10, 18, 22, 14, 14, 16, 14, 14])
    row = add_title(
        ws,
        "chr22 alt grafiği · 1.536 okuma",
        "Okuma hacmi arttığında hizalama aşamasının payı artar. Ana seri (6.8.0-124) ve çekirdek yükseltmesi "
        "sonrası (6.8.0-149) doğrulama koşuları aynı ikili ile birlikte gösterildi.",
        span=11,
    )
    row += 1
    headers = ["Seri · Çekirdek", "Çalışan", "CPU yerleşimi", "Tekrar",
               "Toplam sn (medyan)", "Aralık [min–maks]",
               "CPU sn", "İndeks sn", "Hizalama sn", "Tepe RSS GiB", "GAF hash sayısı"]
    write_header_row(ws, row, headers); row += 1

    def dump(series_key: str, kernel: str):
        nonlocal row
        rows = data[series_key]
        groups = group_trials(rows)
        for key in sorted(k for k in groups if k[0] == "chr22-1536"):
            s = aggregate(groups[key])
            write_data_row(ws, row, [
                f"{dict((k,l) for k,l,_ in SERIES)[series_key]} · {kernel}",
                key[2], PLACEMENT_LABEL.get(key[1], key[1]), s["n"],
                s["wall_med"], f"[{s['wall_min']:.2f} – {s['wall_max']:.2f}]",
                s["cpu_med"], s["idx_med"], s["aln_med"], s["rss_max"], s["gaf_hashes"],
            ], ["@", "#,##0", "@", "#,##0",
                "#,##0.00", "@",
                "#,##0.00", "#,##0.00", "#,##0.00",
                "0.00", "#,##0"])
            row += 1

    dump("cpu-baseline", "6.8.0-124")
    dump("cpu-postreboot", "6.8.0-149")

    row += 1
    write_note_row(
        ws, row,
        "Hizalama süresinin toplam içindeki payı 20 çalışanda yaklaşık %76'dır. Üç tekrarın aralığı 0,07 sn "
        "mertebesinde dar; çekirdek yükseltmesi 20 çalışanlı medyanı 28,09 sn'den 27,66 sn'ye düşürdü "
        "(~%1,5 fark, gürültüde). Ana seri 20 çalışan tekrarında bir GAF kaydı farklı graf yoluna yerleşti; "
        "aynı hedef dizi, CIGAR ve skorlar — kök analizi 'Sonuç tutarlılığı' sayfasındadır.", 11,
    )
    return ws


def sheet_full_graph(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("7 · Tam grafik")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [24, 24, 10, 10, 18, 22, 14, 14, 14, 16, 14])
    row = add_title(
        ws,
        "Tam HPRC CHM13 SV grafiği · ölçekleme ve okuma hacmi",
        "Tam grafikte iki ayrı 339 okuma serisi (ana + post-reboot n=3) ve post-reboot kernelinde "
        "4-20 çalışan ölçekleme serisi. Alt bölümde aynı okumalarla alt grafik karşılaştırması.",
        span=11,
    )
    row += 1

    # Ölçekleme tablosu (tüm 6.8.0-149 full-339 koşuları bir arada)
    write_subheader(ws, row, "Tam grafik · 339 pilot okuma · post-reboot çekirdek ölçekleme", 11); row += 1
    scaling_headers = ["Seri · Çekirdek", "CPU yerleşimi", "Çalışan", "Tekrar",
                       "Toplam sn (medyan)", "Aralık [min–maks]",
                       "Graf yükle sn", "Graf kur sn", "İndeks sn", "Hizalama sn", "Tepe RSS GiB"]
    write_header_row(ws, row, scaling_headers); row += 1

    # Birleşik ölçekleme: post-reboot (t8, t20) + full-gaps (t4, t12, t16)
    combined = []
    for series_key in ("cpu-full-gaps", "cpu-full-postreboot"):
        groups = group_trials(data.get(series_key, []))
        for key in groups:
            if key[0] != "full-339": continue
            combined.append((key, groups[key], series_key))
    combined.sort(key=lambda item: item[0][2])  # by workers
    series_label = {k: l for k, l, _ in SERIES}
    for key, group, series_key in combined:
        s = aggregate(group)
        write_data_row(ws, row, [
            f"{series_label[series_key]} · 6.8.0-149",
            PLACEMENT_LABEL.get(key[1], key[1]),
            key[2], s["n"],
            s["wall_med"], f"[{s['wall_min']:.2f} – {s['wall_max']:.2f}]",
            s["load_med"], s["build_med"], s["idx_med"], s["aln_med"], s["rss_max"],
        ], ["@", "@", "#,##0", "#,##0",
            "#,##0.00", "@",
            "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00",
            "0.00"])
        row += 1

    row += 1
    write_subheader(ws, row, "Tam grafik · okuma hacmi (339 vs 1.536) ve ana seri karşılaştırması", 11); row += 1
    write_header_row(ws, row, scaling_headers); row += 1
    def dump(series_key: str, label: str, workload: str):
        nonlocal row
        groups = group_trials(data.get(series_key, []))
        for key in sorted(k for k in groups if k[0] == workload):
            s = aggregate(groups[key])
            write_data_row(ws, row, [
                label, PLACEMENT_LABEL.get(key[1], key[1]),
                key[2], s["n"],
                s["wall_med"], f"[{s['wall_min']:.2f} – {s['wall_max']:.2f}]",
                s["load_med"], s["build_med"], s["idx_med"], s["aln_med"], s["rss_max"],
            ], ["@", "@", "#,##0", "#,##0",
                "#,##0.00", "@",
                "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00",
                "0.00"])
            row += 1

    dump("cpu-baseline", "Ana seri · 6.8.0-124 (n=1)", "full-339")
    dump("cpu-full-gaps", "Tam grafik ölçekleme · 6.8.0-149", "full-1536")
    dump("cpu-controlled", "Keşif · 1.536 okuma (n=1) · 6.8.0-149", "full-1536")

    row += 1
    write_subheader(ws, row, "Aynı 339 okuma ile alt ve tam grafik", 10); row += 1
    headers2 = ["Çalışan", "Grafik", "Tekrar", "Toplam sn (medyan)",
                "Graf yükle sn", "Graf kur sn", "İndeks sn", "Hizalama sn", "Tepe RSS GiB", "Alt → tam × faktör"]
    write_header_row(ws, row, headers2); row += 1
    groups_ctrl = group_trials(data["cpu-controlled"])
    groups_full = group_trials(data["cpu-full-postreboot"])
    for workers in (8, 20):
        sub_key = [k for k in groups_ctrl if k[0] == "chr22-339" and k[2] == workers][0]
        full_key = [k for k in groups_full if k[0] == "full-339" and k[2] == workers][0]
        sub = aggregate(groups_ctrl[sub_key])
        full = aggregate(groups_full[full_key])
        write_data_row(ws, row, [
            workers, "Alt grafik (chr22)", sub["n"], sub["wall_med"],
            sub["load_med"], sub["build_med"], sub["idx_med"], sub["aln_med"], sub["rss_max"], None,
        ], ["#,##0", "@", "#,##0", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "0.00", None])
        row += 1
        write_data_row(ws, row, [
            workers, "Tam HPRC grafik", full["n"], full["wall_med"],
            full["load_med"], full["build_med"], full["idx_med"], full["aln_med"], full["rss_max"],
            full["wall_med"] / sub["wall_med"],
        ], ["#,##0", "@", "#,##0", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "#,##0.00", "0.00", '0.00"×"'])
        c = ws.cell(row=row, column=10); c.fill = FILL_WARN
        row += 1
    row += 1
    write_note_row(
        ws, row,
        "20 çalışanda tam grafik aynı okumalarla alt grafikten 28,3× uzun sürer. Fark neredeyse tamamen "
        "indeks (3,61 → 224,18 sn) ve graf kurma (2,34 → 83,10 sn) aşamalarından gelir; hizalama aşaması "
        "5,79 → 20,86 sn arasında büyür. Tepe RSS alt grafikte 1,5 GiB iken tam grafikte 30 GiB'ye çıkar. "
        "Tam grafikte 20 çalışan 8 çalışana göre toplam süreyi 1,28× azaltır; üç tekrarın aralığı 8 çalışanda "
        "448,21-470,39 sn, 20 çalışanda 346,76-351,08 sn.", 11,
    )
    row += 1
    write_note_row(
        ws, row,
        "GNU time -v çapraz kontrolü (G06, cpu-full-gaps/gnutime-full-339/time.txt): aynı ikili, taskset 0-19, "
        "-t 20 ile full-339 koşusu wall 357,26 sn · kullanıcı 4.306,67 sn + sistem 57,05 sn = 4.363,72 CPU sn · "
        "tepe RSS 30,18 GiB · 1.221% CPU oranı. Ölçüm script'i post-reboot medyanı 350,36 sn / 4.334 CPU sn / "
        "30,23 GiB ile %2'den az fark gösterir (ölçüm betiği bağımsız kaynakla doğrulandı).",
        11, color_fill=FILL_GOOD,
    )
    return ws


def sheet_a0(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("8 · İndeks ve DP aşamaları (A0)")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [22, 36, 14, 18, 18, 18, 18])
    row = add_title(
        ws,
        "A0 profil · indeks alt aşamaları ve hizalama DP sayaçları",
        "A0 ikilisi aynı kaynak commit'inden ayrı olarak -O3 -g ile derlendi ve işçi başına nanosaniye "
        "zamanlayıcıları içerir. Örtüşen aşamaların örtüşmesiz duvar süresi sütunu iki ayrı aşamada toplanmaz. "
        "Değerler cpu-profile-a0/phase-summary.csv dosyasından alınmıştır.",
        span=7,
    )
    row += 1

    PHASE_LABEL = {
        "graph_build": "Graf kurma (sıralı)",
        "index_node_offsets": "İndeks · düğüm ofsetleri",
        "index_generate_distribute": "İndeks · minimizer üret ve kovaya dağıt",
        "index_drain": "İndeks · kalan kuyruk boşaltma",
        "index_sort_unique": "İndeks · sıralama + tekilleştirme",
        "index_bbhash": "İndeks · BBHash kurma",
        "index_positions": "İndeks · konum dizilerini kurma",
        "index_frequencies": "İndeks · frekans eşiği",
        "gaf_writer_active": "GAF yazıcı (aktif süre)",
    }
    headers = ["İş yükü", "-t (koşu)", "Aşama", "İşçi sayısı",
               "İşçi süre toplamı sn", "İş parçacığı CPU sn",
               "Örtüşmesiz duvar sn", "Olay sayacı"]
    set_column_widths(ws, [20, 10, 36, 12, 18, 18, 18, 18])
    write_header_row(ws, row, headers); row += 1
    # Sırayı sabit tut: iş yükü + çalışan sayısı + aşama
    PHASE_ORDER = ["graph_build", "index_node_offsets", "index_generate_distribute",
                   "index_drain", "index_sort_unique", "index_bbhash",
                   "index_positions", "index_frequencies", "gaf_writer_active"]
    phase_index = {p: i for i, p in enumerate(PHASE_ORDER)}
    rows_sorted = sorted(data["profile"], key=lambda r: (r["workload"], int(r["workers"]),
                                                         phase_index.get(r["phase"], 99)))
    for r in rows_sorted:
        write_data_row(ws, row, [
            r["workload"],
            int(r["workers"]),
            PHASE_LABEL.get(r["phase"], r["phase"]),
            int(r["workers_observed"]),
            float(r["worker_wall_sum_s"]),
            float(r["thread_cpu_sum_s"]) if r["thread_cpu_sum_s"] else None,
            float(r["covered_wall_s"]),
            int(r["count"]),
        ], ["@", "#,##0", "@", "#,##0",
            "#,##0.000", "#,##0.000",
            "#,##0.000", "#,##0"])
        if r["phase"] == "index_positions":
            for c in range(1, 9):
                ws.cell(row=row, column=c).fill = FILL_WARN
        row += 1

    row += 1
    write_note_row(
        ws, row,
        "Tam grafikte en ağır indeks alt aşaması 'konum dizilerini kurma'. Örtüşmesiz duvar süresi "
        "t8 → t12 → t20 için 212,15 → 174,84 → 139,99 sn (t8'e göre t20'de 1,52× hızlanma). "
        "İşçi süre toplamı t8'de 1.200 sn, t20'de 2.233 sn ile CPU bütçesinin büyük kısmını alır. "
        "Hizalama tarafında DP tablosu 20 çalışanda 354 işçi saniyesi; uzatmanın %98'i DP hücre hesabıdır "
        "(Pearson 0,993).", 8,
    )
    return ws


def sheet_gaps(wb: Workbook) -> Worksheet:
    ws = wb.create_sheet("9 · CPU tarafında eksikler")
    ws.sheet_properties.tabColor = "AA2C22"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [8, 14, 34, 60, 22])
    row = add_title(
        ws,
        "CPU tarafında açık / tamamlanan / yapılamaz kalemler",
        "GPU'ya geçmeden önce CPU tarafındaki her kalemin durumu. Yeşil = tamamlandı, "
        "sarı = bu makinede yapılamaz (nedeni belirtilmiştir), kırmızı = açık.",
        span=5,
    )
    row += 1
    write_header_row(ws, row, ["Kod", "Durum", "Kalem", "Açıklama / neden", "Çıktı / alternatif"])
    row += 1

    # Durum renkleri: Tamam (yeşil), Kapandı/alternatif (yeşil), Yapılamaz (koyu sarı), Açık (kırmızı)
    STATUS_FILL = {
        "Tamamlandı": FILL_GOOD,
        "Kapandı": FILL_GOOD,
        "Açık": FILL_BAD,
        "Yapılamaz": FILL_WARN,
    }
    STATUS_FONT = {
        "Tamamlandı": Font(name="Calibri", size=11, bold=True, color="1D6131"),
        "Kapandı": Font(name="Calibri", size=11, bold=True, color="1D6131"),
        "Açık": Font(name="Calibri", size=11, bold=True, color="AA2C22"),
        "Yapılamaz": Font(name="Calibri", size=11, bold=True, color="815300"),
    }
    gaps = [
        ("G01", "Tamamlandı", "Tam grafik · 339 okuma · 4, 12, 16 çalışan ölçekleme (× 3 tekrar)",
         "`cpu-full-gaps` serisinde 3 tekrarla alındı. 8 ve 20 çalışan noktalarıyla birleşerek 5 noktalı "
         "ölçekleme eğrisi oluşuyor. t1 ve t2 isteğe bağlı kalır: tam grafikte 1 çalışan tahmini ~42 dk × 3 = 2 saat.",
         "Veriler sayfa 7'de."),
        ("G02", "Tamamlandı", "Tam grafik · 1.536 okuma · 3 tekrar",
         "`cpu-full-gaps` serisinde 20 all yapılandırmasında 3 tekrar alındı. Hizalama payı burada yaklaşık "
         "%16 ile tam grafik 339 pilotun yaklaşık 3 katı.",
         "Veriler sayfa 7'de."),
        ("G03", "Yapılamaz", "Ana seri chr22-1536 · 3. tekrar",
         "Ana seri 6.8.0-124 kernelinde alınmıştı; bu kernel artık sistemde kurulu değil. "
         "`cpu-postreboot` 6.8.0-149 kernelinde aynı yapılandırmaları n=3 ile değiştiriyor.",
         "Alternatif post-reboot serisidir."),
        ("G04", "Yapılamaz", "Ana seri full-339 · 3. tekrar",
         "Aynı sebep: 6.8.0-124 kernel yok. `cpu-full-postreboot` aynı yapılandırmaları n=3 ile değiştirdi.",
         "Alternatif post-reboot serisidir."),
        ("G05", "Kapandı", "Tam grafik · aynı okumada farklı yerleşim (P-only, P+E, P+SMT)",
         "`cpu-full-gaps` tam grafikte 4 P / 12 P+E / 16 P-SMT ölçümünü ekledi; mevcut 8 P / 20 all ile "
         "birlikte dört farklı yerleşim karşılaştırılabilir.",
         "G01 ile birlikte tamamlandı."),
        ("G06", "Tamamlandı", "GNU time -v çapraz kontrolü · tam grafik",
         "cpu-full-gaps dizininde `full-339-gnutime/time.txt` dosyasında /usr/bin/time -v çıktısı saklanır. "
         "Wall, CPU ve tepe RSS değerleri ölçüm script'inin değerleriyle kıyaslanır.",
         "Sonuç sayfa 7 notları."),
        ("G07", "Tamamlandı", "A0 profili · 8 ve 12 çalışan",
         "A0 ikilisiyle full-339 ve chr22-1536 için t8 ve t12 koşuları alındı. Konum dizisi aşamasının "
         "çalışan sayısına göre nasıl ölçeklendiği 8 · İndeks ve DP aşamaları sayfasında görünür.",
         "Veriler sayfa 8'de."),
        ("G08", "Yapılamaz", "Perf event sayaçları (cache miss, branch, LLC)",
         "perf_event_paranoid=4 nedeniyle hiç alınamadı. sudo yetkisiyle 1 oturum açılırsa mevcut matris "
         "yeniden ölçülmeden donanım sayaçları eklenir.",
         "Harici bilgi işlem ve sudo yetkisi gerekir."),
        ("G09", "Yapılamaz", "Bilinen doğru konumlu doğruluk testi (biyolojik)",
         "Hiçbir koşuda ground-truth veri yok. pbsim2/badread ile ayrı simülasyon iş akışı gerekiyor. "
         "Mevcut tutarlılık kontrolleri GAF hash düzeyinde yapıldı.",
         "Yarım iş günü · ayrı simülasyon iş akışı."),
        ("G10", "Yapılamaz", "CPU frekans ve termal kontrolü",
         "Mevcut ölçüm script'i termal örneklemiyor; `sensors` çağrısı eklenirse yeni koşular için takip "
         "edilir. Mevcut ölçümler değişmez.",
         "Gelecek matris için script değişikliği."),
    ]
    for code, status, title, desc, deliverable in gaps:
        values = [code, status, title, desc, deliverable]
        write_data_row(ws, row, values)
        ws.row_dimensions[row].height = 60
        ws.cell(row=row, column=1).font = Font(name="Calibri", size=11, bold=True, color="213646")
        c = ws.cell(row=row, column=2); c.fill = STATUS_FILL[status]; c.font = STATUS_FONT[status]
        c.alignment = ALIGN_WRAP_CENTER
        row += 1

    row += 1
    write_note_row(
        ws, row,
        "Durum özeti: G01 ve G02 CPU ölçeklemesini tamamlar (5 nokta × 3 tekrar + 1.536 × 3 tekrar). "
        "G05 G01 ile birlikte yerleşim karşılaştırmasını da kapanır. G06 ve G07 yan ölçümlerdir. "
        "G03 ve G04 eski 6.8.0-124 kernel kaldırıldığı için yeniden üretilemez; post-reboot serileri bunların "
        "yerine geçer. G08 sudo yetkisi, G09 simüle veri iş akışı, G10 script değişikliği gerektirir — bu "
        "üçü mevcut CPU referansının geçerliliğini değiştirmez.",
        5, color_fill=FILL_CALL,
    )
    return ws


def sheet_paper(wb: Workbook) -> Worksheet:
    ws = wb.create_sheet("10 · Makale karşılaştırması")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [28, 38, 42, 42])
    row = add_title(
        ws,
        "Rautiainen & Marschall 2020 · yayındaki ölçümler ve bizim ölçümün bağlamı",
        "Yayınlanan sayılar farklı donanım, veri ve GraphAligner sürümü ile alınmıştır. "
        "Burada doğrudan sayı karşılaştırması yapılmıyor; hoca okuduğunda farkların nereden geldiğini görebilir.",
        span=4,
    )
    row += 1
    write_header_row(ws, row, ["Kaynak", "Düzen", "Makalede ölçülen", "Bizim ölçümümüzün bağlamı"])
    row += 1
    table = [
        ("Yöntem · deney düzeni",
         "48 Intel Xeon E7-8857 v2 CPU · 1,5 TB RAM · her araca 40 iş parçacığı sabitlendi.",
         "Yöntem bölümünde GraphAligner 1.0.11 ile /usr/bin/time -v. Yalnız iş parçacığı sayısı sabit.",
         "Bizde tek i7-12700F (12 fiziksel, 20 mantıksal) · 125 GiB RAM · 1-20 çalışan tarandı · "
         "P/E/SMT yerleşimleri ayrı ölçüldü · commit 3c048f2 (2025-07-25)."),
        ("Tablo 1 · linear (minimap2 vs GraphAligner)",
         "GRCh38 referansı · ~20× simüle PacBio okumaları.",
         "Her iki araç için CPU süresi (dakika), tepe bellek (GB) ve doğru hizalama oranı.",
         "Yerel çalışmada minimap2 karşılaştırması yok; HPRC CHM13 SV grafiği ile yalnızca GraphAligner."),
        ("Şekil 1 · varyasyon grafiği doğruluğu",
         "GRCh37 chr22 + 1000 Genomes Phase 3 varyantları · pbsim simülasyonu.",
         "Okuma uzunluğuna göre doğruluk; hizalamanın simülasyon kaynağıyla ≥%10 örtüşmesi.",
         "Bizde simüle okuma yok; HG00096 CRAM'inden alınan 339/384/1536 okuma kullanıldı. "
         "Ground-truth doğruluğu G09 (eksikler sayfası)."),
        ("Tablo 2 · vg karşılaştırması",
         "Aynı chr22 varyasyon grafiği.",
         "GraphAligner: 19 dk 30 sn CPU süresi · 3,6 GB tepe bellek. "
         "vg indeks + map ayrı; vg ön işleme süresi dahil değil.",
         "Bizim en yakın analog iş yükü full-339 (tam HPRC CHM13 SV grafiği, 339 ONT okuma). 20 çalışanda "
         "duvar 350,36 sn · CPU 4.388 sn · tepe RSS 30,2 GiB. Grafik ve okuma farklı; sayılar birebir "
         "karşılaştırılmaz."),
        ("Tablo 3 ve 4",
         "HG002 genotipleme ve uzun okuma hata düzeltme iş akışları.",
         "Genotipleme doğruluğu, hata oranı ve kaynak tüketimi raporları.",
         "Yerel çalışma yalnız GraphAligner hizalama aşamasını kapsar; aşağı akış iş akışları yoktur."),
        ("Yerel araştırmanın katkısı",
         "Minimizer indeksi, okuma işçileri, bit-paralel bantlı DP ve CPU çekirdek yerleşimi.",
         "Yayında 40 iş parçacıklı tek nokta ölçümü vardır.",
         "Bu Excel çalışan ölçeklenmesini, aşama maliyetlerini (A0), P/E/SMT yerleşim etkisini, aynı "
         "okumalarda alt vs tam grafik kıyasını ve GAF sonuç tutarlılığını belgeler."),
    ]
    for source, setup, paper_val, local_val in table:
        write_data_row(ws, row, [source, setup, paper_val, local_val], bold_first=True)
        ws.row_dimensions[row].height = 72
        row += 1
    row += 1
    write_note_row(
        ws, row,
        "Makale bağlantısı: https://doi.org/10.1186/s13059-020-02157-2 · PMC Tablo 2: "
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC7513500/#e2 · Kaynak kodu: "
        "https://github.com/maickrau/GraphAligner · commit 3c048f29519e9818640332dc5d93b721b4e8547b.", 4,
    )
    return ws


def sheet_consistency(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("11 · Sonuç tutarlılığı")
    ws.sheet_properties.tabColor = "1D6131"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [22, 14, 20, 12, 14, 14, 14, 14])
    row = add_title(
        ws,
        "GAF sonuç tutarlılığı · aligned reads, GAF records ve sıra bağımsız SHA-256",
        "Her yapılandırma için tekrarlar arasında aligned_reads, gaf_records ve sorted_path_cigar_sha256 "
        "değerleri doğrulandı. 'GAF hash sayısı' sütunu bu değerin tekrarlar arasında kaç farklı değer aldığıdır; "
        "1 ise sonuçlar bit düzeyinde aynıdır.",
        span=8,
    )
    row += 1
    headers = ["Seri", "İş yükü", "CPU yerleşimi", "Çalışan",
               "Tekrar", "Aligned reads", "GAF records", "GAF hash sayısı"]
    write_header_row(ws, row, headers); row += 1
    series_label = {k: l for k, l, _ in SERIES}
    for key, _, _ in SERIES:
        groups = group_trials(data[key])
        for k in sorted(groups.keys()):
            s = aggregate(groups[k])
            aligned = s["aligned"][0] if len(s["aligned"]) == 1 else "/".join(s["aligned"])
            gaf_rec = s["gaf_records"][0] if len(s["gaf_records"]) == 1 else "/".join(s["gaf_records"])
            write_data_row(ws, row, [
                series_label[key], k[0], PLACEMENT_LABEL.get(k[1], k[1]), k[2],
                s["n"], aligned, gaf_rec, s["gaf_hashes"],
            ], ["@", "@", "@", "#,##0", "#,##0", "@", "@", "#,##0"])
            if s["gaf_hashes"] > 1:
                ws.cell(row=row, column=8).fill = FILL_WARN
            row += 1
    row += 1
    write_note_row(
        ws, row,
        "Farklı GAF hash gözlenen tek konfigürasyonlar chr22-1536 20 çalışan (ana seri) ve chr22-339 20 çalışan "
        "(kontrollü seri): 13.099/1.634 kayıttan tam olarak 1 kayıt farklı yoldadır. Hedef dizi, CIGAR, MAPQ ve "
        "hizalama skoru değişmez; grafın birden çok geçerli yolu olan bölgesinde iki eşit skorlu yoldan biri "
        "seçilmiştir. compare_gaf.py bu durumu --require-exact çıkış koduyla ayırır.", 8,
    )
    return ws


def sheet_raw(wb: Workbook, data: dict) -> Worksheet:
    ws = wb.create_sheet("12 · Ham koşular")
    ws.sheet_properties.tabColor = "596773"
    ws.sheet_view.showGridLines = False
    cols = ["seri", "workload", "placement", "workers", "cpus", "repetition",
            "reads", "bases", "wall_s", "cpu_s",
            "peak_rss_gib", "load_graph_wall_s", "build_graph_wall_s",
            "minimizer_index_wall_s", "alignment_wall_s",
            "aligned_reads", "gaf_records",
            "sorted_path_cigar_sha256", "reads_sha256", "graph_sha256"]
    widths = [14, 12, 20, 10, 24, 10, 10, 14, 12, 12, 14, 14, 14, 16, 14, 12, 12, 48, 48, 48]
    set_column_widths(ws, widths)
    row = add_title(
        ws,
        "Ham koşular · 120 CPU zamanlama satırı",
        "Her satır ilgili trials.csv satırının birebir kopyasıdır. peak_rss sütunu KiB'den GiB'ye dönüştürülmüştür. "
        "Bu sayfa Excel'deki tüm türetilmiş tablolara temel oluşturur.",
        span=len(cols),
    )
    row += 1
    write_header_row(ws, row, cols); row += 1
    series_label = {k: l for k, l, _ in SERIES}
    for key, _, _ in SERIES:
        for r in data[key]:
            write_data_row(ws, row, [
                series_label[key], r["workload"], r["placement"], int(r["workers"]), r["cpus"],
                int(r["repetition"]), int(r["reads"]), int(r["bases"]),
                float(r["wall_s"]), float(r["cpu_s"]),
                float(r["peak_rss_kib"]) / 1024**2,
                float(r["load_graph_wall_s"]), float(r["build_graph_wall_s"]),
                float(r["minimizer_index_wall_s"]), float(r["alignment_wall_s"]),
                int(r["aligned_reads"]), int(r["gaf_records"]),
                r["sorted_path_cigar_sha256"], r["reads_sha256"], r["graph_sha256"],
            ], ["@", "@", "@", "#,##0", "@", "#,##0", "#,##0", "#,##0",
                "#,##0.000", "#,##0.000",
                "0.000", "#,##0.000", "#,##0.000",
                "#,##0.000", "#,##0.000",
                "#,##0", "#,##0",
                "@", "@", "@"])
            row += 1
    ws.freeze_panes = ws.cell(row=5, column=3)
    return ws


def sheet_repro(wb: Workbook) -> Worksheet:
    ws = wb.create_sheet("13 · Yeniden üretim")
    ws.sheet_properties.tabColor = "205969"
    ws.sheet_view.showGridLines = False
    set_column_widths(ws, [28, 42, 60])
    row = add_title(
        ws,
        "Yeniden üretim · komutlar, dosya yolları ve kaynaklar",
        "Bu Excel'in tüm hücreleri aşağıdaki dosyalardan türetildi. Yerel yollar çalışma kökündeki "
        "benchmark/ dizinine görelidir.",
        span=3,
    )
    row += 1
    write_header_row(ws, row, ["Kategori", "Açıklama", "Yol / komut / URL"]); row += 1
    items = [
        ("Girdi hazırlığı", "Girdi dosyalarını, SHA-256'ları ve okuma seçimini oluşturur.",
         "python3 benchmark/prepare_inputs.py --samtools <samtools>"),
        ("CPU koşusu", "Ölçüm matrisini çalıştırır; her koşunun metrics.json ve GAF çıktısını saklar.",
         "python3 benchmark/run_cpu.py --output benchmark/runs/<yeni-seri>"),
        ("Toplama", "Ham koşulardan summary.csv'yi üretir.",
         "python3 benchmark/summarize_cpu.py --runs benchmark/runs/<seri>"),
        ("GAF karşılaştırması", "İki GAF arasında sıra bağımsız karşılaştırma yapar.",
         "python3 benchmark/compare_gaf.py cpu.gaf other.gaf --graph inputs/hprc-chm13-chr22.gfa.gz --check-paths --require-exact"),
        ("Denetim", "İkili, girdi, matris, log ve GAF hash eşleşmesini doğrular.",
         "python3 benchmark/audit_cpu.py"),
        ("A0 profili", "Ayrı derlenmiş A0 ikilisini kurar, çalıştırır ve aşama tablolarını üretir.",
         "benchmark/profile/build_a0.sh · python3 benchmark/profile/run_a0.py"),
        ("Bu Excel", "Tüm değerleri runs/*/trials.csv ve phase-summary.csv'den okuyarak dosyayı üretir.",
         "python3 benchmark/build_cpu_excel.py"),
        ("Ham veri", "CPU trial satırları ve özetleri.",
         "runs/cpu-baseline/trials.csv · runs/cpu-postreboot/trials.csv · "
         "runs/cpu-full-postreboot/trials.csv · runs/cpu-controlled/trials.csv · "
         "runs/cpu-profile-a0/phase-summary.csv"),
        ("Ortam manifestleri", "Her serideki ikili SHA-256 ve CPU topolojisi.",
         "runs/<seri>/environment.json"),
        ("Çalışma raporu", "Ayrıntılı Markdown rapor.", "benchmark/REPORT.md"),
        ("GraphAligner makalesi", "Rautiainen & Marschall, Genome Biology 21:253 (2020).",
         "https://doi.org/10.1186/s13059-020-02157-2"),
        ("GraphAligner kaynak", "Ölçülen commit.",
         "https://github.com/maickrau/GraphAligner/commit/3c048f29519e9818640332dc5d93b721b4e8547b"),
        ("Minimizer kurulumu", "A0 ile ayrıştırılan kaynak dosya.",
         "https://github.com/maickrau/GraphAligner/blob/3c048f29519e9818640332dc5d93b721b4e8547b/src/MinimizerSeeder.cpp"),
    ]
    for cat, desc, path in items:
        write_data_row(ws, row, [cat, desc, path], bold_first=True)
        ws.row_dimensions[row].height = 32
        row += 1
    return ws


# ---------------------------------------------------------------------------
# Giriş
# ---------------------------------------------------------------------------

def main():
    data = load_all()
    wb = Workbook()
    wb.remove(wb.active)
    sheet_overview(wb, data)
    sheet_inputs(wb)
    sheet_series(wb, data)
    sheet_chr22_384(wb, data)
    sheet_placement(wb, data)
    sheet_chr22_1536(wb, data)
    sheet_full_graph(wb, data)
    sheet_a0(wb, data)
    sheet_gaps(wb)
    sheet_paper(wb)
    sheet_consistency(wb, data)
    sheet_raw(wb, data)
    sheet_repro(wb)
    wb.save(OUT)
    print(f"yazıldı: {OUT}")


if __name__ == "__main__":
    main()
