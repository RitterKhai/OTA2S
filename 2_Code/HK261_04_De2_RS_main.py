# -*- coding: utf-8 -*-
"""Random Search control for HK261_04_De2_Claude-Sizing (TV3).

Uses the SAME E.evaluate(), variables, bounds, FoM, OCN, PDK conditions and
baseline as the team's Claude sizing code.  No additional OCEAN file.

  python HK261_04_De2_RS_main.py --plan --seed 11 --n-new 10
  python HK261_04_De2_RS_main.py --run --seed 11 --n-new 10 --noise-nv 80

Budget: 1 baseline + N_NEW random candidates, matching Claude's round0+round1..10.
Only --run can launch Spectre.  Python 3.7+; run serially inside 2_Code.
"""
from __future__ import print_function
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
import random
import shutil
import sys
import time

import HK261_04_De2_Claude_Sizing_eval as E

CODE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(CODE_DIR)
FILE_NAMES = ("HK261_04_De2_RS_main.py",
              "HK261_04_De2_Claude_Sizing_eval.py", E.OCEAN_FILE)

METRIC_COLS = ["cond", "Regions M1-M8", "Itotal (uA)", "Power (uW)",
               "Gain (dB)", "F3dB (MHz)", "UGB (MHz)", "PM (deg)",
               "SR rise (V/us)", "SR fall (V/us)", "SR (V/us)",
               "Noise 1MHz (nV/sqrt(Hz))", "Vout (V)", "Area (um2)"]
DEV_COLS = ["%s (%s)" % (n, u) for n, u in zip(E.VAR_NAMES, E.VAR_UNITS)]
ROW_COLS = (["Iteration", "Individual", "Status", "Start time", "End time",
             "Total Time (s)", "Objective Function"] + DEV_COLS +
            METRIC_COLS + ["Error"])


def sample_candidates(seed, n_new):
    """One fixed baseline plus uniform random vectors, deterministic by seed."""
    if n_new < 0:
        raise ValueError("n_new must be >= 0")
    rng = random.Random(seed)
    start = E.validate_candidate(list(E.X_START))
    result = [start]
    for _ in range(n_new):
        result.append(E.validate_candidate([rng.uniform(lo, hi) for lo, hi in E.BOUNDS]))
    return result


def metrics_for_report(m):
    if m is None:
        return [None] * len(METRIC_COLS)
    return [m["cond"], m["Regions"], m["Itotal"] * 1e6, m["Power"] * 1e6,
            m["Gain"], m["F3dB"] * 1e-6, m["UGB"] * 1e-6, m["PM"],
            m["SRrise"] * 1e-6, m["SRfall"] * 1e-6, m["SR"] * 1e-6,
            m["Noise"] * 1e9, m["Vout"], m["Area"]]


def row_dict(k, x, fom, m, start_time, end_time, elapsed, error=""):
    status = "FEASIBLE" if fom > 0 else ("INFEASIBLE" if fom == 0 else "FAILED")
    vals = [k, 0, status, start_time, end_time, round(elapsed, 4), fom]
    vals.extend(x)
    vals.extend(metrics_for_report(m))
    vals.append(error)
    return dict(zip(ROW_COLS, vals))


def _write_json(path, value):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(value, f, indent=2, ensure_ascii=False, allow_nan=False)
    os.replace(tmp, path)


def _write_csv(path, rows):
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=ROW_COLS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    os.replace(tmp, path)


def _hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def preflight():
    """Check paths as used by the GitHub OCN (HOME/simulation/cell/...)."""
    missing = []
    if not shutil.which("ocean"):
        missing.append("Cadence `ocean` executable not on PATH (load tool environment)")
    for name in FILE_NAMES:
        if not os.path.isfile(os.path.join(CODE_DIR, name)):
            missing.append("Missing 2_Code/%s" % name)
    for cell in ("OTA2S_TB", "OTA2S_SR_TB"):
        netlist = os.path.expanduser("~/simulation/%s/spectre/schematic/netlist/netlist" % cell)
        if not os.path.isfile(netlist):
            missing.append("Missing ADE netlist: %s" % netlist)
    return missing


def snapshot_code(target):
    dst = os.path.join(target, "source_snapshot")
    os.makedirs(dst)
    hashes = {}
    for name in FILE_NAMES:
        src = os.path.join(CODE_DIR, name)
        shutil.copy2(src, os.path.join(dst, name))
        hashes[name] = _hash(src)
    return hashes


def archive_ocean_logs(run_dir, idx):
    logs_dir = os.path.join(run_dir, "ocean_logs")
    os.makedirs(logs_dir, exist_ok=True)
    for name in ("ocean_run.log", E.OCEAN_CONSOLE_LOG, E.PARAM_FILE, E.RESULT_FILE):
        if os.path.isfile(name):
            shutil.copy2(name, os.path.join(logs_dir, "candidate%03d_%s" % (idx, name)))


def export_optional(rows, best_rows, tag, out_dir):
    """CSV/JSON are mandatory. Excel/PNG require optional course VM libraries."""
    try:
        import pandas as pd
        pd.DataFrame(rows, columns=ROW_COLS).to_excel(
            os.path.join(out_dir, tag + "_full.xlsx"), index=False)
        pd.DataFrame(best_rows, columns=ROW_COLS).to_excel(
            os.path.join(out_dir, tag + "_best.xlsx"), index=False)
        print("Excel exported.")
    except Exception as exc:
        print("WARNING: Excel unavailable (%s). CSV files remain available." % exc)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.figure(figsize=(6, 4))
        plt.plot([r["Iteration"] for r in rows],
                 [r["Objective Function"] for r in rows], "o", label="Candidate FoM")
        plt.plot([r["Iteration"] for r in best_rows],
                 [r["Objective Function"] for r in best_rows], "-", label="Best so far")
        plt.xlabel("Evaluations after baseline (baseline=0)")
        plt.ylabel("FoM = 1/Area (1/um2)")
        plt.grid(True, alpha=.3)
        plt.legend()
        plt.tight_layout()
        plt.savefig(os.path.join(out_dir, tag + "_convergence.png"), dpi=180)
        plt.close()
        print("Convergence PNG exported.")
    except Exception as exc:
        print("WARNING: chart unavailable (%s). CSV files remain available." % exc)


def run_search(args):
    if args.n_new < 0:
        raise ValueError("--n-new must be nonnegative")
    if args.seed < 0 or args.run_id < 1:
        raise ValueError("--seed must be >= 0 and --run-id must be >= 1")
    if not math.isfinite(args.noise_nv) or args.noise_nv <= 0:
        raise ValueError("--noise-nv must be finite and > 0")
    if not math.isfinite(args.temp):
        raise ValueError("--temp must be finite")
    if args.corner not in E.CORNERS:
        raise ValueError("Invalid corner %s" % args.corner)

    candidates = sample_candidates(args.seed, args.n_new)
    if not args.run:
        print("PLAN ONLY (no Ocean/Spectre simulation)")
        print("Variables:", ", ".join("%s[%s]" % x for x in zip(E.VAR_NAMES, E.VAR_UNITS)))
        print("Seed=%d | baseline=1 + %d new = %d evaluations | noise <= %.3f nV/sqrtHz" %
              (args.seed, args.n_new, len(candidates), args.noise_nv))
        for k, x in enumerate(candidates):
            print("%2d %s" % (k, " ".join("%.7g" % v for v in x)))
        return None

    missing = preflight()
    if missing:
        raise RuntimeError("Cannot start real Spectre run:\n- " + "\n- ".join(missing))

    # The evaluator uses cwd-relative input/output files; force serial execution
    # from 2_Code so random search and Claude have the same OCN file paths.
    os.chdir(CODE_DIR)
    E.SPEC_NOISE = args.noise_nv * 1e-9  # explicit, recorded; default GitHub = 80 nV
    out_root = args.out_root or os.path.join(ROOT_DIR, "4_Results", "RS")
    out_root = os.path.abspath(out_root)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    tag = "HK261_04_De2_RS_run%02d_seed%d_noise%g_%s" % (
        args.run_id, args.seed, args.noise_nv, args.corner)
    out_dir = os.path.join(out_root, "%s_%s" % (tag, stamp))
    os.makedirs(out_dir)
    source_hashes = snapshot_code(out_dir)

    metadata = {
        "algorithm": "Uniform Random Search (continuous variables)",
        "project": "HK261_04_De2_Claude-Sizing",
        "run_id": args.run_id, "seed": args.seed,
        "corner": args.corner, "temp_C": args.temp,
        "new_candidates": args.n_new, "total_evaluations": len(candidates),
        "includes_round0_baseline": True,
        "baseline": list(E.X_START), "var_names": E.VAR_NAMES, "var_units": E.VAR_UNITS,
        "bounds": E.BOUNDS,
        "noise_limit_nV_sqrtHz": args.noise_nv,
        "specs": {"cond": 1, "gain_min_db": E.SPEC_GAIN_DB,
                  "ugb_min_hz": E.SPEC_UGB_HZ, "pm_min_deg": E.SPEC_PM_DEG,
                  "power_max_w": E.SPEC_POWER_W, "area_max_um2": E.SPEC_AREA_UM2,
                  "sr_min_v_s": E.SPEC_SR_VPS, "noise_max_v_sqrtHz": E.SPEC_NOISE},
        "fixed": {"L_um": E.L_UM, "Cc_F": E.CC, "VDD_V": E.VDD,
                  "VCM_V": E.VCM, "CL_F": E.CL},
        "objective": "1/Area(um2) if all specs met; 0 if infeasible; -1 if simulation fails",
        "source_sha256": source_hashes,
        "start_time": dt.datetime.now().isoformat()
    }
    _write_json(os.path.join(out_dir, "run_metadata.json"), metadata)
    rows, best_rows, history = [], [], []
    best_row = None
    t_all = time.time()
    for k, x in enumerate(candidates):
        start = dt.datetime.now()
        t0 = time.time()
        error = ""
        try:
            fom, m = E.evaluate(x, corner=args.corner, temp=args.temp)
            if fom < 0:
                error = E.LAST_ERROR or "simulation failed"
        except Exception as exc:
            fom, m, error = -1.0, None, "Unexpected evaluation error: %s" % exc
        end = dt.datetime.now()
        row = row_dict(k, x, fom, m, start.isoformat(), end.isoformat(),
                       time.time() - t0, error)
        rows.append(row)
        # First-encountered winner on ties, consistent with GitHub Claude's max(hist).
        if best_row is None or row["Objective Function"] > best_row["Objective Function"]:
            best_row = row.copy()
        progress_row = best_row.copy()
        progress_row["Iteration"] = k  # best-so-far curve has one point per evaluation
        best_rows.append(progress_row)
        history.append({"round": k, "x": list(x), "fom": fom, "metrics": m,
                        "error": error, "time": end.isoformat()})
        archive_ocean_logs(out_dir, k)
        _write_json(os.path.join(out_dir, "history.json"), history)
        _write_csv(os.path.join(out_dir, tag + "_full.csv"), rows)
        _write_csv(os.path.join(out_dir, tag + "_best.csv"), best_rows)
        print("[%d/%d] %s FoM=%.6g | best=%.6g%s" %
              (k, len(candidates) - 1, row["Status"], fom,
               best_row["Objective Function"], " | " + error if error else ""), flush=True)

    metadata["end_time"] = dt.datetime.now().isoformat()
    metadata["duration_s"] = round(time.time() - t_all, 3)
    metadata["best_fom"] = best_row["Objective Function"]
    metadata["best_candidate"] = [best_row[c] for c in DEV_COLS]
    metadata["best_is_feasible"] = best_row["Objective Function"] > 0
    _write_json(os.path.join(out_dir, "run_metadata.json"), metadata)
    export_optional(rows, best_rows, tag, out_dir)
    print("Saved in:", out_dir)
    if not metadata["best_is_feasible"]:
        print("NOTICE: no feasible design found under this noise/spec set.")
    return out_dir


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="Preview candidate vectors only (DEFAULT; no Spectre)")
    mode.add_argument("--run", action="store_true", help="Actually evaluate in Cadence Spectre")
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--n-new", type=int, default=10,
                        help="Number of RANDOM designs after common baseline (Claude has 10 rounds)")
    parser.add_argument("--run-id", type=int, default=1)
    parser.add_argument("--noise-nv", type=float, default=E.SPEC_NOISE * 1e9,
                        help="Noise ceiling in nV/sqrtHz: use 80 for sessions 11-15; 60 for 01-06")
    parser.add_argument("--corner", choices=sorted(E.CORNERS), default="tt")
    parser.add_argument("--temp", type=float, default=E.TEMP)
    parser.add_argument("--out-root", default=None,
                        help="Results parent directory, default sibling 4_Results/RS")
    args = parser.parse_args(argv)
    try:
        run_search(args)
    except (ValueError, RuntimeError, OSError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
