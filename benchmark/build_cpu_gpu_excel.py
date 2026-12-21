"""CPU–GPU karşılaştırma Excel'leri (G8 sonu).

Çıktılar:
- GraphAligner_CPU_GPU_Benchmark.xlsx: ayrıntı (kipler, son matris, koşular, ölçekleme, G8 adımları, ncu, doğrulama, PCIe olayı)
- GraphAligner_CPU_GPU_Ozet.xlsx: hocaya tek sayfa

Bütün sayılar şu dosyalardan okunur, el ile yazılmış sayı yoktur:
runs/gpu-final-summary.csv, runs/gpu-final-runs.csv (gpu/summarize_final.py), runs/gpu-assess-*/assess_summary.csv,
runs/gpu-profile/ncu-g8n-*/summary.v2.txt (geçersiz çağrılar ayrı), runs/gpu-verify/*-allverify-full/, runs/cpu-*/trials.csv.
Eski CPU Excel'leri (GraphAligner_CPU_Ozet.xlsx, GraphAligner_CPU_Benchmark.xlsx) değiştirilmez.
"""

from __future__ import annotations

import csv
import json
import re
import statistics as st
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

BASE = Path(__file__).resolve().parent
RUNS = BASE / "runs"

MODES = [
    ("M1", "Upstream (CPU)", "Her aşama upstream GraphAligner kodu"),
    ("M2", "Optimize CPU", "İndeks gruplama + minimizer üretimi + grafik kurma + GFA yükleme + indeks ekleri, hepsi optimize CPU; GPU yok"),
    ("M3", "GPU indeks + upstream üretici", "Kova kurulumu GPU'da (G2); minimizer üretimi, grafik, yükleme upstream"),
    ("M4", "GPU indeks + optimize CPU üretici", "G2 + minimizer üretimi optimize CPU"),
    ("M5", "GPU indeks + GPU üretici", "G2 + G3 (minimizer üretimi GPU'da)"),
    ("M6", "M5 + hızlı grafik kurma", "G2 + G3 + G4/G8 grafik kurma (CPU, paralel)"),
    ("M7", "Son hibrit", "M6 + hızlı GFA yükleme (G5) + indeks ekleri (G6); G7/G8 varsayılanları"),
    ("M7n", "Son hibrit, -march=native", "M7, aynı kaynak -march=native -ffp-contract=off derlemesi"),
]
MODE_NAME = {m: n for m, n, _ in MODES}

HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="305496")
NOTE = Font(italic=True, color="555555")
THIN = Side(style="thin", color="BBBBBB")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def read_csv(path: Path):
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return x


def table(ws, row, header, rows, widths=None):
    for c, h in enumerate(header, 1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font, cell.fill, cell.border = HEAD, FILL, BOX
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows:
        row += 1
        for c, v in enumerate(r, 1):
            cell = ws.cell(row=row, column=c, value=num(v) if v != "" else None)
            cell.border = BOX
            if isinstance(cell.value, float):
                cell.number_format = "0.00"
    if widths:
        for c, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(c)].width = w
    return row + 2


def note(ws, row, text):
    ws.cell(row=row, column=1, value=text).font = NOTE
    return row + 1


def archive_original():
    """Upstream CPU archive (GraphAligner.cpu): medians per (workload, threads)."""
    groups = {}
    for name in ("cpu-full-postreboot", "cpu-full-gaps"):
        for r in read_csv(RUNS / name / "trials.csv"):
            groups.setdefault((r["workload"], int(r["workers"])), []).append(r)
    out = {}
    for k, g in groups.items():
        out[k] = {"n": len(g), "wall": st.median(float(r["wall_s"]) for r in g),
                  "index": st.median(float(r["minimizer_index_wall_s"]) for r in g),
                  "align": st.median(float(r["alignment_wall_s"]) for r in g),
                  "rss": st.median(float(r["peak_rss_kib"]) / 1048576 for r in g)}
    return out


def final_rows():
    return read_csv(RUNS / "gpu-final-summary.csv")


def main_table(summary, workload, threads):
    base = next((s for s in summary if s["workload"] == workload and int(s["threads"]) == threads and s["mode"] == "M1"), None)
    rows = []
    for mode, name, _ in MODES:
        s = next((x for x in summary if x["workload"] == workload and int(x["threads"]) == threads and x["mode"] == mode), None)
        if not s:
            continue
        rows.append([mode, name, s["n"], s["wall_s_med"], f"{float(s['wall_s_min']):.2f}–{float(s['wall_s_max']):.2f}",
                     s["load_s_med"], s["build_s_med"], s["index_s_med"], s["align_s_med"], s["peak_rss_gib_med"],
                     s["vram_process_peak_mib_med"], s["speedup_vs_m1"] if base else "", s["gaf_exact_archive"]])
    return rows


MAIN_HEADER = ["Kip", "Açıklama", "n", "Duvar medyan (sn)", "Duvar aralığı (sn)", "Grafik yükleme (sn)", "Grafik kurma (sn)",
               "İndeks (sn)", "Hizalama (sn)", "CPU tepe RSS (GiB)", "VRAM süreç tepesi (MiB)", "Hızlanma (M1'e göre)",
               "GAF tam eşit (arşive göre)"]
MAIN_WIDTHS = [6, 32, 4, 12, 14, 11, 11, 10, 10, 11, 12, 12, 12]


def scaling_rows(summary, archive, runs=()):
    rows = []
    for workload, threads in (("full-339", 4), ("full-339", 8), ("full-339", 12), ("full-339", 16), ("full-339", 20), ("full-1536", 20)):
        a = archive.get((workload, threads))
        for mode in ("M7", "M7n"):
            s = next((x for x in summary if x["workload"] == workload and int(x["threads"]) == threads and x["mode"] == mode), None)
            if s:
                sp = round(a["wall"] / float(s["wall_s_med"]), 3) if a else ""
                ok = [r for r in runs if r.get("status") == "ok" and r["workload"] == workload and int(r["threads"]) == threads and r["mode"] == mode]
                part = sorted({f'{r.get("idx_buckets_partial_gpu", "")}/{r.get("idx_buckets", "")}' for r in ok})
                rows.append([workload, threads, mode, s["n"], s["wall_s_med"], s["index_s_med"], s["align_s_med"],
                             round(a["wall"], 2) if a else "", a["n"] if a else "", sp, s["gaf_exact_archive"], ", ".join(part)])
            else:
                rows.append([workload, threads, mode, 0, "PCIe arızası: yeniden koşulacak", "", "", round(a["wall"], 2) if a else "",
                             a["n"] if a else "", "", ""])
    return rows


def assess_rows():
    rows = []
    for series in ("gpu-assess-g8g", "gpu-assess-g8i", "gpu-assess-g8j", "gpu-assess-g8l", "gpu-assess-g8l-native", "gpu-assess-g8n2"):
        data = read_csv(RUNS / series / "assess_summary.csv")
        for mode in dict.fromkeys(r["mode"] for r in data):
            g = [r for r in data if r["mode"] == mode]
            med = lambda k: round(st.median(float(r[k]) for r in g), 2)
            rows.append([series, mode, len(g), med("wall_s"), f"{min(float(r['wall_s']) for r in g):.2f}–{max(float(r['wall_s']) for r in g):.2f}",
                         med("load_s"), med("build_s"), med("index_s"), med("align_s"), med("peak_rss_gib"),
                         f"{sum(int(r['gaf_exact']) for r in g)}/{len(g)}"])
    return rows


def ncu_rows():
    rows = []
    for part in ("minimizer", "index", "index2", "count"):
        path = RUNS / "gpu-profile" / f"ncu-g8n-{part}" / "summary.v2.txt"
        if not path.exists():
            continue
        lines = path.read_text().splitlines()
        start = next(i for i, l in enumerate(lines) if l.startswith("per kernel")) + 2
        for l in lines[start:]:
            f = [x.strip() for x in l.split("|")]
            if len(f) >= 13:
                rows.append([part] + f[:13])
    return rows


NCU_HEADER = ["Profil", "Çekirdek", "Çağrı", "Geçersiz çağrı", "Toplam (ms)", "Bellek %", "DRAM %", "SM %", "Doluluk %", "Kuramsal doluluk %",
              "Yazmaç", "Etkin iş parçacığı/warp", "L2 isabet %", "Shared banka çakışması"]


def verify_rows():
    rows = []
    for d in sorted((RUNS / "gpu-verify").glob("*-allverify-full")):
        log = d / "full-339-all-t20-r01" / "graphaligner.log"
        if not log.exists():
            continue
        text = log.read_text(errors="replace")
        cmp = d.parent / (d.name + ".gafcmp")
        exact = ""
        if cmp.exists():
            try:
                c = json.loads(cmp.read_text())
                same = c["reference_only_rows"] == 0 and c["candidate_only_rows"] == 0 and c["exact_common_rows"] == c["reference_rows"]
                exact = f"evet ({c['exact_common_rows']}/{c['reference_rows']})" if same else f"HAYIR {json.dumps(c)[:60]}"
            except json.JSONDecodeError:
                exact = cmp.read_text()[:60]
        rows.append([d.name, len(re.findall(r"result=OK", text)), len(re.findall(r"result=FAIL", text)), exact])
    return rows


def excluded_rows():
    return [[r["series"], r["mode"], r["run"], r.get("pcie_min_h2d_gbps", ""), r["status"]]
            for r in read_csv(RUNS / "gpu-final-runs.csv") if r["status"] != "ok"]


def build_detail(summary, archive):
    wb = Workbook()
    ws = wb.active
    ws.title = "Özet"
    row = note(ws, 1, "Son ölçüm matrisi (runs/gpu-final-main, ikili runs/gpu-build-g8n ve g8n-native), doğrulama kapalı, kipler her tekrarda farklı sırada iç içe, 3 tekrar, medyan.")
    row = note(ws, row, "PCIe Gen1 arızası sırasında alınan koşular dışlandı (sayfa 'PCIe olayı'); n bu yüzden bazı satırlarda 2.")
    for workload, threads in (("full-339", 20), ("full-339", 8), ("chr22-1536", 20), ("chr22-384", 20)):
        ws.cell(row=row + 1, column=1, value=f"{workload}, {threads} iş parçacığı").font = Font(bold=True)
        row = table(ws, row + 2, MAIN_HEADER, main_table(summary, workload, threads), MAIN_WIDTHS)

    ws = wb.create_sheet("Kipler")
    table(ws, 1, ["Kip", "Ad", "İçerik"], [list(m) for m in MODES], [6, 34, 110])

    ws = wb.create_sheet("Son matris")
    if summary:
        table(ws, 1, list(summary[0].keys()), [list(s.values()) for s in summary])

    ws = wb.create_sheet("Koşular")
    runs = read_csv(RUNS / "gpu-final-runs.csv")
    if runs:
        table(ws, 1, list(runs[0].keys()), [list(r.values()) for r in runs])

    ws = wb.create_sheet("Ölçekleme")
    row = note(ws, 1, "Son hibrit (M7, M7n) iş parçacığı ölçeklemesi (t8/t20: runs/gpu-final-main; t4/t12/t16 ve full-1536: runs/gpu-final-scaling2, 20 Aralık yeniden koşu). "
                      "Upstream değerleri CPU arşivinden (runs/cpu-full-postreboot, runs/cpu-full-gaps): farklı gün, aynı ikili ve girdi; hızlanma bu yüzden seri dışı karşılaştırma. "
                      "'Kısmi GPU kova': GPU'da yalnız gruplanan (MPHF ve konumlar CPU'da) kova sayısı / toplam; t4'te kovalar tek partiye sığmıyor (tasarım gereği çok partili yol).")
    table(ws, row + 1, ["İş yükü", "İş parçacığı", "Kip", "n", "Duvar medyan (sn)", "İndeks (sn)", "Hizalama (sn)",
                        "Upstream arşiv duvar (sn)", "Arşiv n", "Hızlanma", "GAF tam eşit", "Kısmi GPU kova"], scaling_rows(summary, archive, runs),
          [11, 8, 6, 4, 14, 10, 10, 14, 8, 10, 10, 12])

    ws = wb.create_sheet("G8 adımları")
    row = note(ws, 1, "Değerlendirme serileri (full-339 t20, iç içe, 3 tekrar; makinede TeamViewer/VS Code açık). Yalnız seri içi karşılaştırma için.")
    table(ws, row + 1, ["Seri", "Kip/ikili", "n", "Duvar medyan", "Aralık", "Yükleme", "Kurma", "İndeks", "Hizalama", "RSS (GiB)", "GAF"],
          assess_rows(), [22, 16, 4, 11, 13, 9, 9, 9, 9, 9, 7])

    ws = wb.create_sheet("ncu")
    row = note(ws, 1, "Nsight Compute --set full, profil ikilisi runs/gpu-build-prof-g8n, full-339 t20; süre ağırlıklı ortalamalar, yalnız geçerli çağrılar (runs/gpu-profile/ncu-g8n-*/summary.v2.txt). "
                      "Geçersiz çağrı: süre yok ya da 0 (sayım çekirdeğinin ncu satırı boş: süre 0, sayaçlar NaN; olası neden ekran watchdog'u, kanıtlanmadı). n/a = ölçülmedi, 0 değil.")
    table(ws, row + 1, NCU_HEADER, ncu_rows(), [10, 48, 7, 9, 10, 9, 9, 9, 10, 10, 8, 10, 9, 12])

    ws = wb.create_sheet("Doğrulama")
    row = note(ws, 1, "Tam grafik, bütün VERIFY anahtarları açık (66 OK beklenir), GAF compare_gaf.py --require-exact (runs/gpu-verify/).")
    table(ws, row + 1, ["Koşu", "OK satırı", "FAIL satırı", "GAF tam eşit"], verify_rows(), [36, 10, 10, 40])

    ws = wb.create_sheet("PCIe olayı")
    row = note(ws, 1, "20 Aralık ~01:23'ten sonra GPU'nun PCIe bağlantısı Gen1'e düştü (pinned H2D ~1,5 GB/s, normali ~24). Logdaki H2D hızı 5 GB/s altında kalan koşular dışlandı.")
    table(ws, row + 1, ["Seri", "Kip", "Koşu", "Logdaki en düşük H2D (GB/s)", "Durum"], excluded_rows(), [24, 6, 38, 14, 30])
    out = BASE / "GraphAligner_CPU_GPU_Benchmark.xlsx"
    wb.save(out)
    return out


def build_summary(summary, archive):
    wb = Workbook()
    ws = wb.active
    ws.title = "CPU-GPU özet"
    ws.cell(row=1, column=1, value="GraphAligner CPU–GPU karşılaştırması (tam grafik, 339 okuma)").font = Font(bold=True, size=13)
    row = note(ws, 2, "RTX 3060 12 GiB, i7-12700F (20 mantıksal çekirdek). Her satır 3 tekrarın medyanı (PCIe arızası yüzünden dışlanan koşu varsa n=2). GAF: upstream CPU çıktısıyla kayıt kayıt aynı.")
    for threads in (20, 8):
        ws.cell(row=row + 1, column=1, value=f"{threads} iş parçacığı").font = Font(bold=True)
        row = table(ws, row + 2, MAIN_HEADER, main_table(summary, "full-339", threads), MAIN_WIDTHS)
    ws.cell(row=row, column=1, value="Alt grafik (chr22), 20 iş parçacığı").font = Font(bold=True)
    rows = [[w] + r[:1] + r[2:5] + r[11:13] for w in ("chr22-384", "chr22-1536") for r in main_table(summary, w, 20) if r[0] in ("M1", "M2", "M7", "M7n")]
    row = table(ws, row + 1, ["İş yükü", "Kip", "n", "Duvar medyan (sn)", "Aralık", "Hızlanma", "GAF tam eşit"], rows)
    row = note(ws, row, "Kaynak: runs/gpu-final-summary.csv (gpu/summarize_final.py); ayrıntı GraphAligner_CPU_GPU_Benchmark.xlsx.")
    out = BASE / "GraphAligner_CPU_GPU_Ozet.xlsx"
    wb.save(out)
    return out


if __name__ == "__main__":
    s, a = final_rows(), archive_original()
    print(build_detail(s, a))
    print(build_summary(s, a))
