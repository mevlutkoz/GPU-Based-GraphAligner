#!/usr/bin/env python3
"""Negative tests of the acceptance rules in gpu/summarize_final.py (G8 post-review).

Builds small fake series from real full-339 t20 r01 runs of runs/gpu-final-main (M1, M2, M7, M7n), corrupts copies in
one way each, runs summarize_final.py on the fake series and checks that every corrupted run is excluded with the
expected reason and that the medians contain only the clean copies. The real series are only read.

Usage: python3 gpu/test/test_summarize_final.py <new output directory>
"""
import csv, json, re, shutil, subprocess, sys
from pathlib import Path

B = Path(__file__).resolve().parents[2]
SRC = B / "runs/gpu-final-main"
RUN = "full-339-all-t20-r{:02d}"


def copy_run(mode, dst_series, rep, src_mode=None):
    src = SRC / (src_mode or mode) / RUN.format(1)
    dst = dst_series / mode / RUN.format(rep)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not (dst.parent / "environment.json").exists():
        shutil.copy(SRC / (src_mode or mode) / "environment.json", dst.parent / "environment.json")
    shutil.copytree(src, dst)
    return dst


def edit_log(run, fn):
    log = run / "graphaligner.log"
    log.write_text(fn(log.read_text(errors="replace")))


def edit_metrics(run, fn):
    m = json.loads((run / "metrics.json").read_text())
    fn(m)
    (run / "metrics.json").write_text(json.dumps(m))


def main():
    out = Path(sys.argv[1]).resolve()
    if out.exists():
        sys.exit(f"{out} exists; use a new directory")
    main_s, rerun_s, scal_s, verify_s = out / "fx-main", out / "fx-main-rerun", out / "fx-scaling", out / "fx-verifyon"
    expect = {}  # (series, mode, run) -> expected reason ('' = accepted)

    def case(mode, rep, reason, series=None, src_mode=None, m1=True):
        series = series or main_s
        if m1 and series in (main_s,) and not (main_s / "M1" / RUN.format(rep)).exists():
            copy_run("M1", main_s, rep)
            expect[(main_s.name, "M1", RUN.format(rep))] = ""
        run = copy_run(mode, series, rep, src_mode)
        expect[(series.name, mode, RUN.format(rep))] = reason
        return run

    case("M7", 1, "")                                                    # clean
    case("M2", 1, "")                                                    # clean, CPU only: 0 partial GPU buckets
    case("M7n", 1, "")                                                   # clean native
    r = case("M7", 2, "gaf_differs_archive")                             # one GAF record changed
    lines = (r / "alignment.gaf").read_text().splitlines(True)
    f = lines[0].split("\t"); f[11] = str(int(f[11]) - 1 if f[11] != "0" else 1); lines[0] = "\t".join(f)
    (r / "alignment.gaf").write_text("".join(lines))
    r = case("M7", 3, "gaf_compare_error")                               # unreadable GAF (a directory)
    (r / "alignment.gaf").unlink(); (r / "alignment.gaf").mkdir()
    r = case("M7", 4, "gaf_compare_error")                               # missing GAF
    (r / "alignment.gaf").unlink()
    r = case("M7", 5, "missing_metrics")
    (r / "metrics.json").unlink()
    r = case("M7", 6, "pcie_degraded")                                   # index H2D 16x slower
    edit_log(r, lambda t: re.sub(r"(^GPUIDX bucket=\d+ .*? h2d_ms=)([\d.]+)", lambda m: m.group(1) + str(float(m.group(2)) * 16), t, flags=re.M))
    r = case("M7", 7, "gpu_degraded_or_fallback")                        # unplanned grouping-only bucket
    edit_log(r, lambda t: t + "GPUIDX degraded reason=full_pipeline_does_not_fit n=1 unique=1: grouping only (MPHF and positions on the CPU)\n")
    r = case("M7", 8, "gpu_leak")
    edit_log(r, lambda t: t.replace("live_bytes_after_finish=0", "live_bytes_after_finish=4096"))
    r = case("M7", 9, "missing_gpu_stats")
    edit_log(r, lambda t: "\n".join(l for l in t.splitlines() if not l.startswith("GPUIDX summary")) + "\n")
    r = case("M7", 10, "missing_phase")
    edit_metrics(r, lambda m: m["phases"].pop("alignment"))
    r = case("M7", 11, "gpu_capacity_retry")                             # batches after an OOM retry
    edit_log(r, lambda t: re.sub(r"^(GPUIDX bucket=0 .*?)full=1 batches=1(.*?)retries=0", r"\1full=0 batches=2\2retries=1", t, count=1, flags=re.M))
    edit_log(r, lambda t: re.sub(r"^(IDXB bucket=0 mode=gpu )full=1", r"\1full=0", t, count=1, flags=re.M))
    r = case("M7", 12, "")                                               # planned multi-batch (like t4): accepted, labelled
    edit_log(r, lambda t: re.sub(r"^(GPUIDX bucket=0 .*?)full=1 batches=1", r"\1full=0 batches=2", t, count=1, flags=re.M))
    edit_log(r, lambda t: re.sub(r"^(IDXB bucket=0 mode=gpu )full=1", r"\1full=0", t, count=1, flags=re.M))
    r = case("M7", 13, "input_mismatch")
    edit_metrics(r, lambda m: m.__setitem__("reads_sha256", "0" * 64))
    r = case("M7", 14, "gaf_m1_missing", m1=False)                       # no M1 copy of the same run
    r = case("M7", 15, "run_gpu_not_accepted")                           # run_gpu.py did not finish its checks
    (r / "index_stats.json").unlink()
    case("M6", 16, "mode_mismatch", src_mode="M7")                       # M7 environment under the M6 label
    case("M5", 17, "binary_mismatch", src_mode="M5")                     # environment sha changed below
    env = json.loads((main_s / "M5/environment.json").read_text()); env["binary_sha256"] = "f" * 64
    (main_s / "M5/environment.json").write_text(json.dumps(env))
    # a directory renamed by run_gpu.py after a PCIe-degraded run
    r = copy_run("M7", main_s, 18); r.rename(r.with_name(r.name + ".pcie-degraded"))
    expect[(main_s.name, "M7", RUN.format(18) + ".pcie-degraded")] = "pcie_degraded_renamed"
    # duplicate: the clean r01 again in a rerun series (main series comes first in the list: the rerun copy is rejected)
    case("M7", 1, "duplicate_run", series=rerun_s)
    # scaling-like series without M1: accepted, GAF vs M1 "not applicable"
    case("M7", 1, "", series=scal_s, m1=False)  # same run name as fx-main, other family: not a duplicate
    # VERIFY switch recorded as on
    case("M7", 1, "verify_on", series=verify_s, m1=False)
    env = json.loads((verify_s / "M7/environment.json").read_text())
    env["index_mode"]["GA_INDEX_VERIFY"] = "1"
    (verify_s / "M7/environment.json").write_text(json.dumps(env))

    p = subprocess.run([sys.executable, str(B / "gpu/summarize_final.py"), str(main_s), str(rerun_s), str(scal_s), str(verify_s)],
                       capture_output=True, text=True)
    (out / "summarize.stdout").write_text(p.stdout + p.stderr)
    failures = 0
    if p.returncode != 0:
        print(f"FAIL summarize_final.py rc={p.returncode}\n{p.stderr[-2000:]}"); sys.exit(1)
    rows = {(r["series"], r["mode"], r["run"]): r for r in csv.DictReader(open(out / "gpu-final-runs.csv"))}
    for key, reason in sorted(expect.items()):
        r = rows.get(key)
        got = "MISSING ROW" if r is None else r.get("exclusion_reasons", "")
        ok = (r is not None) and ((reason == "" and r["status"] == "ok") or (reason and reason in got.split(";")))
        failures += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {'/'.join(key):55s} expected={reason or 'accepted':26s} got={got or 'accepted'}")
    for key in rows:
        if key not in expect:
            failures += 1; print(f"FAIL unexpected row {key}")
    # medians: only the clean copies enter
    summary = {(s["family"], s["workload"], s["threads"], s["mode"]): s for s in csv.DictReader(open(out / "gpu-final-summary.csv"))}
    for fam, want_n, note in (("fx-main", 2, "main family: r01 + planned multi-batch r12"), ("fx-scaling", 1, "scaling family kept apart")):
        m7 = summary.get((fam, "full-339", "20", "M7"))
        ok = m7 is not None and int(m7["n"]) == want_n
        failures += not ok
        print(f"{'OK  ' if ok else 'FAIL'} M7 median group {fam} n={m7 and m7['n']} expected {want_n} ({note})")
    m2 = next((r for k, r in rows.items() if k[1] == "M2"), {})
    ok = m2.get("idx_buckets_partial_gpu") == "0" and m2.get("idx_buckets_cpu") == "20"
    failures += not ok
    print(f"{'OK  ' if ok else 'FAIL'} M2 bucket classes cpu={m2.get('idx_buckets_cpu')} partial_gpu={m2.get('idx_buckets_partial_gpu')} (expected 20 / 0)")
    r12 = rows[(main_s.name, "M7", RUN.format(12))]
    ok = r12.get("idx_buckets_gpu_multibatch") == "1" and r12.get("idx_buckets_partial_gpu") == "1"
    failures += not ok
    print(f"{'OK  ' if ok else 'FAIL'} planned multi-batch bucket labelled: multibatch={r12.get('idx_buckets_gpu_multibatch')} partial={r12.get('idx_buckets_partial_gpu')}")
    sc = rows[(scal_s.name, "M7", RUN.format(1))]
    ok = sc.get("gaf_m1") == "not applicable"
    failures += not ok
    print(f"{'OK  ' if ok else 'FAIL'} scaling series GAF vs M1: {sc.get('gaf_m1')}")
    print(f"{'PASSED' if not failures else 'FAILED'}: {failures} failure(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
