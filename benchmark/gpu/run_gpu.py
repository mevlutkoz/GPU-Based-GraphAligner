"""Run GraphAligner.gpu trials in one index mode (original | cpu | gpu) with the CPU benchmark harness.

Each trial is measured exactly like the CPU series (run_cpu.run_trial: taskset, phase markers, RSS, GAF hashes).
In addition the IDXB / GPUIDX / IDXVERIFY lines of the log are parsed into index_stats.json. With --verify
every bucket must report IDXVERIFY result=OK, otherwise the run is rejected.
"""

import argparse
import csv
import json
import os
from pathlib import Path
import random
import re
import resource
import sys

BENCHMARK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BENCHMARK))
import run_cpu  # noqa: E402

FIELD = re.compile(r"(\w+)=(\"[^\"]*\"|\S+)")


def parse_fields(line):
    fields = {}
    for key, value in FIELD.findall(line):
        value = value.strip('"')
        try:
            fields[key] = float(value) if "." in value else int(value)
        except ValueError:
            fields[key] = value
    return fields


def parse_index_lines(log_path):
    stats = {"idxb": [], "gpuidx": [], "verify_ok": 0, "verify_fail": [], "mode_line": None, "gpu_init": None,
             "gpu_summary": None, "fallbacks": [],
             "minimizer": {"stream": None, "stream_check": None, "gen": None, "gpu": None, "verify_ok": 0, "order_ok": 0, "fail": []},
             "graphbuild": {"fast": None, "laps": {}, "verify_ok": 0, "fail": []},
             "gfaload": {"fast": None, "verify_ok": 0, "fail": [], "fallback": []},
             "indexextra": {"node_offsets": None, "frequencies": None, "verify_ok": 0, "fail": [], "fallback": []}}
    minimizer = stats["minimizer"]
    graphbuild = stats["graphbuild"]
    gfaload = stats["gfaload"]
    indexextra = stats["indexextra"]
    for line in log_path.read_text(errors="replace").splitlines():
        # G8 (A5): any CPU fallback of a GPU stage; such a run is not a GPU measurement.
        if line.startswith(("GPUIDX fallback", "GPUMIN fallback", "MINGEN fallback")) or (line.startswith("GAINDEX bucket=") and "fallback=" in line):
            stats["fallbacks"].append(line)
            continue
        if line.startswith("GPUIDX summary "):
            stats["gpu_summary"] = parse_fields(line)
            continue
        # G8 binaries print per-bucket process peaks and a GPUIDX summary at finish(); older binaries (g7b) print neither.
        if line.startswith("GPUIDX bucket=") and "process_live_peak_mib=" in line:
            stats["g8_binary"] = True
        # G8 review: GPU work that silently became slower (degraded pipeline / kernel) is no clean GPU measurement either.
        if line.startswith(("GPUIDX out of memory", "GPUMIN out of memory", "GPUIDX test fault", "GPUMIN test fault",
                            "GPUIDX degraded", "GPUMIN degraded")):
            stats["fallbacks"].append(line)
            continue
        if line.startswith("INDEXEXTRA "):
            if "fallback=" in line:
                indexextra["fallback"].append(line)
            else:
                indexextra[line.split()[1]] = parse_fields(line)
            continue
        if line.startswith("INDEXEXTRAVERIFY "):
            if "result=OK" in line:
                indexextra["verify_ok"] += 1
            else:
                indexextra["fail"].append(line)
            continue
        if line.startswith("GFALOADFAST fallback="):
            gfaload["fallback"].append(line)
        elif line.startswith("GFALOADFAST "):
            gfaload["fast"] = parse_fields(line)
        elif line.startswith("GFALOADVERIFY "):
            if "result=OK" in line:
                gfaload["verify_ok"] += 1
            else:
                gfaload["fail"].append(line)
        elif line.startswith("GBUILDFAST "):
            graphbuild["fast"] = parse_fields(line)
        elif line.startswith("GBUILDVERIFY "):
            if "result=OK" in line:
                graphbuild["verify_ok"] += 1
            elif "result=" in line or "FAIL" in line:
                graphbuild["fail"].append(line)
        elif line.startswith("GBUILD "):
            parts = line.split()
            if len(parts) == 3 and parts[2].startswith("ms=") and parts[1] not in graphbuild["laps"]:
                graphbuild["laps"][parts[1]] = float(parts[2][3:])
        if line.startswith("MINSTREAM "):
            minimizer["stream"] = parse_fields(line)
        elif line.startswith("MINSTREAMCHECK "):
            minimizer["stream_check"] = parse_fields(line)
        elif line.startswith("MINGEN "):
            minimizer["gen"] = parse_fields(line)
        elif line.startswith("GPUMIN "):
            minimizer["gpu"] = parse_fields(line)
        elif line.startswith(("MINVERIFY ", "MINORDER ")):
            fields = parse_fields(line)
            if fields.get("result") != "OK":
                minimizer["fail"].append(line)
            elif line.startswith("MINVERIFY "):
                minimizer["verify_ok"] += 1
            else:
                minimizer["order_ok"] += 1
        elif line.startswith("GAINDEX "):
            stats["mode_line"] = line
        elif line.startswith("GPUIDX init "):
            stats["gpu_init"] = line
        elif line.startswith(("IDXB ", "GPUIDX bucket=", "IDXVERIFY ")):
            fields = {}
            for key, value in FIELD.findall(line):
                value = value.strip('"')
                try:
                    fields[key] = float(value) if "." in value else int(value)
                except ValueError:
                    fields[key] = value
            if line.startswith("IDXB "):
                stats["idxb"].append(fields)
            elif line.startswith("GPUIDX "):
                stats["gpuidx"].append(fields)
            elif fields.get("result") == "OK":
                stats["verify_ok"] += 1
            else:
                stats["verify_fail"].append(line)
    totals = {}
    for group in ("idxb", "gpuidx"):
        for row in stats[group]:
            for key, value in row.items():
                if key.endswith(("_ms", "_bytes")) or key in ("n", "unique", "batches", "full", "final_hash_keys"):
                    totals[f"{group}_{key}_sum"] = totals.get(f"{group}_{key}_sum", 0) + value
                if key in ("device_used_peak_mib", "total_ms", "gpu_total_ms", "process_live_peak_mib", "process_reserved_peak_mib"):
                    totals[f"{group}_{key}_max"] = max(totals.get(f"{group}_{key}_max", 0), value)
    stats["totals"] = totals
    return stats


def pcie_health(log_path):
    """Host-to-device GB/s from the log: GPU index buckets (sum of h2d_bytes / h2d_ms) and the minimizer stream upload.
    Only transfers of at least 100 MB count. min_gbps is None when the run moved nothing large to the GPU."""
    import re
    text = log_path.read_text(errors="replace")
    result = {}
    buckets = re.findall(r"^GPUIDX bucket=\d+ .*?h2d_ms=([\d.]+).*?h2d_bytes=(\d+)", text, re.M)
    ms, size = sum(float(a) for a, _ in buckets), sum(int(b) for _, b in buckets)
    if size >= 100e6 and ms > 0:
        result["index_h2d_gbps"] = round(size / ms / 1e6, 2)
    m = re.search(r"^GPUMIN chunks=.*? h2d_ms=([\d.]+).*? h2d_bytes=(\d+)", text, re.M)
    if m and int(m.group(2)) >= 100e6 and float(m.group(1)) > 0:
        result["minimizer_h2d_gbps"] = round(int(m.group(2)) / float(m.group(1)) / 1e6, 2)
    result["min_gbps"] = min(result.values()) if result else None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=BENCHMARK / "runs/gpu-build/GraphAligner.gpu")
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--extra-inputs", type=Path, default=None,
                        help="extra input manifest merged into inputs/manifest.json (keys must be new), e.g. inputs/genome_sample_manifest.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=("original", "cpu", "gpu"), required=True)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--minimizer-mode", choices=("original", "cpu", "gpu"), default="original")
    parser.add_argument("--minimizer-verify", action="store_true")
    parser.add_argument("--graphbuild-mode", choices=("original", "cpu"), default="original")
    parser.add_argument("--graphbuild-verify", action="store_true")
    parser.add_argument("--gfaload-mode", choices=("original", "fast"), default="original")
    parser.add_argument("--gfaload-verify", action="store_true")
    parser.add_argument("--indexextra-mode", choices=("original", "fast"), default="original")
    parser.add_argument("--indexextra-verify", action="store_true")
    parser.add_argument("--gpumin-pipeline", choices=("overlap", "sync"), default="overlap", help="G7 overlapped chunk pipeline or G3 loop")
    parser.add_argument("--gpuidx-cache", choices=("1", "0"), default="1", help="G7 device block cache + pinned result slots")
    parser.add_argument("--max-chunk-records", type=int, help="force GPU minimizer chunks of at most N records")
    parser.add_argument("--max-records", type=int)
    parser.add_argument("--workloads", nargs="+")
    parser.add_argument("--repetitions", type=int, help="run repetitions 1..N only (matrix file unchanged)")
    parser.add_argument("--repetition-from", type=int, default=1, help="first repetition to run (rerun of single repetitions)")
    parser.add_argument("--min-pcie-gbps", type=float, default=5.0,
                        help="G8: reject a run whose logged host-to-device bandwidth (>=100 MB transfers) is below this; "
                             "the PCIe link fell back to Gen1 twice on 19-20 Dec (1.5 GB/s instead of ~24). 0 = off")
    parser.add_argument("--workers", type=int, nargs="+", help="run only these worker counts")
    parser.add_argument("--minstream-zero", choices=("default", "parallel", "serial"), default="default",
                        help="G8: zeroing of the minimizer stream arrays (default: binary default, parallel)")
    parser.add_argument("--gpuidx-prepare-slots", default="default",
                        help="G8: buckets preparing (touch + page-lock) at the same time; 0 = unlimited (G7); default: binary default (2)")
    parser.add_argument("--gpuidx-upload", choices=("default", "overlap", "sync"), default="default",
                        help="G8 single-batch upload of the GPU bucket build (default: the binary's default)")
    parser.add_argument("--gpumin-dest", choices=("default", "zero", "assign", "thp"), default="default",
                        help="G8 host destination of the GPU minimizer merge (default: the binary's default)")
    parser.add_argument("--gpumin-kernel", choices=("default", "g7", "striped", "bitmap"), default="default",
                        help="G8 minimizer kernel variant (default: the binary's default)")
    parser.add_argument("--gpu-pipeline", choices=("full", "group"), default="full",
                        help="GPU index: whole bucket on the GPU (full) or GPU grouping + CPU tail (group)")
    parser.add_argument("--allow-fallback", action="store_true",
                        help="keep runs where a GPU stage fell back to the CPU (marked gpu_fallback=1); default: reject them")
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    env = dict(os.environ, GA_INDEX_MODE=args.mode, GA_INDEX_VERIFY="1" if args.verify else "0",
               GA_MINIMIZER_MODE=args.minimizer_mode, GA_MINIMIZER_VERIFY="1" if args.minimizer_verify else "0",
               GA_GRAPHBUILD_MODE=args.graphbuild_mode, GA_GRAPHBUILD_VERIFY="1" if args.graphbuild_verify else "0")
    env.pop("GA_GRAPHBUILD_THREADS", None)
    env.update(GA_GFALOAD_MODE=args.gfaload_mode, GA_GFALOAD_VERIFY="1" if args.gfaload_verify else "0")
    env.pop("GA_GFALOAD_THREADS", None)
    env.update(GA_GPUMIN_PIPELINE=args.gpumin_pipeline, GA_GPUIDX_CACHE=args.gpuidx_cache)
    env.update(GA_INDEXEXTRA_MODE=args.indexextra_mode, GA_INDEXEXTRA_VERIFY="1" if args.indexextra_verify else "0")
    env.pop("GA_GPUMIN_MAX_CHUNK_RECORDS", None)
    if args.max_chunk_records:
        env["GA_GPUMIN_MAX_CHUNK_RECORDS"] = str(args.max_chunk_records)
    env.pop("GA_GPU_MAX_RECORDS", None)
    if args.max_records:
        env["GA_GPU_MAX_RECORDS"] = str(args.max_records)
    # Test-only hooks and stale settings from the calling shell never reach a measured run.
    for key in ("GA_GPUIDX_FAULT_OOM", "GA_GPUMIN_FAULT_OOM", "GA_GPU_PIPELINE"):
        env.pop(key, None)
    if args.gpu_pipeline == "group":
        env["GA_GPU_PIPELINE"] = "group"
    env.pop("GA_MINSTREAM_ZERO", None)
    if args.minstream_zero != "default":
        env["GA_MINSTREAM_ZERO"] = args.minstream_zero
    env.pop("GA_GPUIDX_PREPARE_SLOTS", None)
    if args.gpuidx_prepare_slots != "default":
        env["GA_GPUIDX_PREPARE_SLOTS"] = str(int(args.gpuidx_prepare_slots))
    env.pop("GA_GPUIDX_UPLOAD", None)
    if args.gpuidx_upload != "default":
        env["GA_GPUIDX_UPLOAD"] = args.gpuidx_upload
    env.pop("GA_GPUMIN_DEST", None)
    if args.gpumin_dest != "default":
        env["GA_GPUMIN_DEST"] = args.gpumin_dest
    env.pop("GA_GPUMIN_KERNEL", None)
    if args.gpumin_kernel != "default":
        env["GA_GPUMIN_KERNEL"] = args.gpumin_kernel
    inputs = json.loads((BENCHMARK / "inputs/manifest.json").read_text())
    if args.extra_inputs:
        extra = json.loads(args.extra_inputs.read_text())
        clash = set(extra) & set(inputs)
        if clash:
            raise ValueError(f"--extra-inputs redefines existing input keys: {sorted(clash)}")
        inputs.update(extra)
    matrix = json.loads(args.matrix.read_text())
    binary = args.binary.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    metadata = run_cpu.capture_metadata(binary, inputs, matrix, BENCHMARK.parent / ".graphaligner-build-env")
    # G8 (F5): every GA_* setting of the run and the build record of the binary (sources, flags, tool versions).
    metadata["ga_environment"] = {key: value for key, value in sorted(env.items()) if key.startswith("GA_")}
    for name in ("BUILDINFO.txt", "SHA256SUMS"):
        if (binary.parent / name).exists():
            metadata[f"build_{name.split('.')[0].lower()}"] = (binary.parent / name).read_text().splitlines()
    metadata["index_mode"] = {key: env[key] for key in ("GA_INDEX_MODE", "GA_INDEX_VERIFY", "GA_GPU_MAX_RECORDS", "GA_GPU_PIPELINE", "GA_MINIMIZER_MODE", "GA_MINIMIZER_VERIFY", "GA_GPUMIN_MAX_CHUNK_RECORDS", "GA_GRAPHBUILD_MODE", "GA_GRAPHBUILD_VERIFY", "GA_GFALOAD_MODE", "GA_GFALOAD_VERIFY", "GA_INDEXEXTRA_MODE", "GA_INDEXEXTRA_VERIFY", "GA_GPUMIN_PIPELINE", "GA_GPUIDX_CACHE", "GA_GPU_PIPELINE", "GA_GPUMIN_KERNEL", "GA_GPUMIN_DEST", "GA_GPUIDX_UPLOAD", "GA_GPUIDX_PREPARE_SLOTS", "GA_MINSTREAM_ZERO", "MALLOC_CONF") if key in env}
    manifest_file = output / "environment.json"
    if manifest_file.exists() and json.loads(manifest_file.read_text()) != metadata:
        raise ValueError("This output already contains runs from a different environment, mode or matrix")
    run_cpu.save_json(manifest_file, metadata)
    for label in args.workloads or matrix.keys():
        specification = matrix[label]
        for key in (specification["graph"], specification["reads"]):
            if run_cpu.digest(BENCHMARK.parent / inputs[key]["file"]) != inputs[key]["sha256"]:
                raise ValueError(f"Input checksum changed for {inputs[key]['file']}")
        last = min(specification["repetitions"], args.repetitions or specification["repetitions"])
        for repetition in range(args.repetition_from, last + 1):
            configs = [c for c in specification["configurations"] if not args.workers or c[1] in args.workers]
            random.Random(repetition).shuffle(configs)
            for configuration in configs:
                placement, workers, _ = configuration
                directory = output / f"{label}-{placement}-t{workers:02d}-r{repetition:02d}"
                if (directory / "metrics.json").exists():
                    # run_cpu.run_trial returns without running; say so instead of looking like a new measurement
                    print(f"SKIPPED {directory.name}: metrics.json exists (not re-measured)", flush=True)
                    with (output / "skipped.txt").open("a") as skipped:
                        skipped.write(f"{directory.name}\n")
                run_cpu.run_trial(output, binary, inputs, label, specification, repetition, configuration, env=env)
                stats_file = directory / "index_stats.json"
                if stats_file.exists():
                    continue
                stats = parse_index_lines(directory / "graphaligner.log")
                gpu_stage = args.mode == "gpu" or args.minimizer_mode == "gpu"
                stats["gpu_fallback"] = int(gpu_stage and bool(stats["fallbacks"]))
                if stats["gpu_fallback"] and not args.allow_fallback:
                    raise RuntimeError(f"A GPU stage fell back to the CPU in {directory}: {stats['fallbacks'][:3]}")
                if args.mode == "gpu" and stats.get("g8_binary") and stats["gpu_summary"] is None:
                    raise RuntimeError(f"GPUIDX summary line missing in {directory} (finish() not reached?)")
                if args.mode == "gpu" and stats["gpu_summary"] is not None and stats["gpu_summary"].get("live_bytes_after_finish") != 0:
                    raise RuntimeError(f"GPU index blocks leaked in {directory}: {stats['gpu_summary']}")
                if args.mode != "original" and len(stats["idxb"]) != workers:
                    raise RuntimeError(f"Expected {workers} IDXB lines in {directory}")
                if args.verify and (stats["verify_ok"] != workers or stats["verify_fail"]):
                    raise RuntimeError(f"Bucket verification failed in {directory}")
                minimizer = stats["minimizer"]
                accepted_modes = {args.minimizer_mode} | ({"gpu_fallback_cpu"} if args.minimizer_mode == "gpu" and args.allow_fallback else set())
                if args.minimizer_mode != "original" and (not minimizer["gen"] or minimizer["gen"].get("mode") not in accepted_modes):
                    raise RuntimeError(f"Minimizer generation did not run in {args.minimizer_mode} mode in {directory}")
                if args.minimizer_verify and (minimizer["verify_ok"] != workers or minimizer["fail"]
                                              or (minimizer["stream_check"] or {}).get("result") != "OK"
                                              or (args.minimizer_mode == "gpu" and minimizer["order_ok"] != workers)):
                    raise RuntimeError(f"Minimizer verification failed in {directory}")
                graphbuild = stats["graphbuild"]
                if (args.graphbuild_mode == "cpu") != (graphbuild["fast"] is not None):
                    raise RuntimeError(f"Graph build did not run in {args.graphbuild_mode} mode in {directory}")
                if args.graphbuild_verify and (graphbuild["verify_ok"] != 2 or graphbuild["fail"]):
                    raise RuntimeError(f"Graph build verification failed in {directory}")
                gfaload = stats["gfaload"]
                if (args.gfaload_mode == "fast") != (gfaload["fast"] is not None) or gfaload["fallback"]:
                    raise RuntimeError(f"GFA load did not run in {args.gfaload_mode} mode in {directory}")
                if args.gfaload_verify and (gfaload["verify_ok"] != 1 or gfaload["fail"]):
                    raise RuntimeError(f"GFA load verification failed in {directory}")
                indexextra = stats["indexextra"]
                ran = indexextra["node_offsets"] is not None and indexextra["frequencies"] is not None
                if (args.indexextra_mode == "fast") != ran or indexextra["fallback"]:
                    raise RuntimeError(f"Index extra steps did not run in {args.indexextra_mode} mode in {directory}")
                if args.indexextra_verify and (indexextra["verify_ok"] != 2 or indexextra["fail"]):
                    raise RuntimeError(f"Index extra verification failed in {directory}")
                pcie = pcie_health(directory / "graphaligner.log")
                stats["pcie"] = pcie
                if args.min_pcie_gbps > 0 and pcie["min_gbps"] is not None and pcie["min_gbps"] < args.min_pcie_gbps:
                    bad = directory.with_name(directory.name + ".pcie-degraded")
                    directory.rename(bad)
                    raise RuntimeError(f"PCIe host-to-device bandwidth {pcie} below {args.min_pcie_gbps} GB/s; run moved to {bad}")
                run_cpu.save_json(stats_file, stats)
                if ran:
                    print(f"  indexextra: verify_ok={indexextra['verify_ok']} {indexextra['node_offsets']} {indexextra['frequencies']}", flush=True)
                if gfaload["fast"]:
                    print(f"  gfaload: verify_ok={gfaload['verify_ok']} {gfaload['fast']}", flush=True)
                if graphbuild["fast"]:
                    print(f"  graphbuild: verify_ok={graphbuild['verify_ok']} {graphbuild['fast']}", flush=True)
                if minimizer["gen"]:
                    print(f"  minimizer: verify_ok={minimizer['verify_ok']} order_ok={minimizer['order_ok']} {minimizer['gen']}", flush=True)
                print(f"  index: verify_ok={stats['verify_ok']} " + " ".join(
                    f"{k}={v:.1f}" if isinstance(v, float) else f"{k}={v}" for k, v in sorted(stats["totals"].items())
                    if k.endswith(("group_ms_sum", "gpu_total_ms_sum", "device_used_peak_mib_max", "batches_sum", "full_sum", "final_hash_keys_sum"))), flush=True)
    rows = []
    for stats_file in sorted(output.glob("*/index_stats.json")):
        stats = json.loads(stats_file.read_text())
        metrics = json.loads((stats_file.parent / "metrics.json").read_text())
        gen = stats.get("minimizer", {}).get("gen") or {}
        gpu = stats.get("minimizer", {}).get("gpu") or {}
        graphbuild = stats.get("graphbuild") or {}
        gfaload = stats.get("gfaload") or {}
        indexextra = stats.get("indexextra") or {}
        extra = {"indexextra_mode": "fast" if indexextra.get("frequencies") else "original",
                 "indexextra_verify_ok": indexextra.get("verify_ok", 0),
                 **{f"indexextra_nodeoffsets_{k}": v for k, v in (indexextra.get("node_offsets") or {}).items()},
                 **{f"indexextra_frequencies_{k}": v for k, v in (indexextra.get("frequencies") or {}).items()},
                 "gfaload_mode": "fast" if gfaload.get("fast") else "original",
                 "gfaload_verify_ok": gfaload.get("verify_ok", 0),
                 **{f"gfaloadfast_{k}": v for k, v in (gfaload.get("fast") or {}).items() if k != "file"},
                 "graphbuild_mode": "cpu" if graphbuild.get("fast") else "original",
                 "graphbuild_verify_ok": graphbuild.get("verify_ok", 0),
                 **{f"gbuild_{k}_ms": v for k, v in (graphbuild.get("laps") or {}).items()},
                 **{f"gbuildfast_{k}": v for k, v in (graphbuild.get("fast") or {}).items()},
                 "minimizer_mode": gen.get("mode", "original"), "minimizer_generate_ms": gen.get("total_ms"),
                 "minimizer_verify_ok": stats.get("minimizer", {}).get("verify_ok", 0), **{f"gpumin_{k}": v for k, v in gpu.items()}}
        extra["gpu_fallback"] = stats.get("gpu_fallback", 0)
        extra.update({f"gpuidxsummary_{k}": v for k, v in (stats.get("gpu_summary") or {}).items()})
        rows.append({"trial": stats_file.parent.name, "mode": args.mode, "verify": int(args.verify), **extra,
                     "wall_s": metrics["wall_s"], "minimizer_index_s": metrics["phases"]["minimizer_index"]["wall_s"],
                     "peak_rss_kib": metrics["peak_rss_kib"], "sorted_path_cigar_sha256": metrics["sorted_path_cigar_sha256"],
                     "verify_ok": stats["verify_ok"], **stats["totals"]})
    if rows:
        keys = sorted({key for row in rows for key in row}, key=lambda key: (key not in rows[0], key))
        with (output / "index_summary.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=keys)
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
