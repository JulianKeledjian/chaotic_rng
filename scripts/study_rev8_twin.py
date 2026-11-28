#!/usr/bin/env python3
"""Twin studies behind docs/AUDIT_2026-11.md (revision-8 options).

  first_fold  UPDATE 3/4/5 calibrations, first fold default vs balanced (M/M):
              escapes, entropy of the raw bit, and statistics of the coarse
              (chaotic) bit q: P(q=1), empirical H(q | 8 previous q) and the
              orbit's Lyapunov exponent (bits/iteration, the KS-entropy bound).
  offset      entropy-comparator offset 0/+-30/+-60/+120 codes: health alarm
              and production fraction with and without CONTROL 14 (health
              armed after training). +120 codes exceeds the old w0 bound.
  drift       long_drift with background adaptation 2^k (k = 0 frozen, 2..8).

Uses model/scripts/run_twin_matrix.py (20 seeds, 8192 samples, half training)
and writes results/rev8_twin/<study>/summary.json plus results/rev8_twin/summary.json.
"""
from __future__ import annotations
import argparse
import csv
import importlib.util
import json
import math
from pathlib import Path
import statistics as st
import subprocess
import sys
from build_analog_netlist import ROOT

MODEL = ROOT / "model"
MATRIX = MODEL / "scripts/run_twin_matrix.py"
PROFILES = MODEL / "configs/implementation"
spec = importlib.util.spec_from_file_location("summ", MODEL / "scripts/summarize_results.py")
summ = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summ)


def matrix(out: Path, profile: str, sets: list[str], modes, scenarios, seeds: int):
    command = [sys.executable, str(MATRIX), "--profile", str(PROFILES / profile), "--label", out.name,
               "--out", str(out), "--seeds", str(seeds), "--modes", *map(str, modes),
               "--scenarios", *scenarios]
    if sets: command += ["--set", *sets]
    subprocess.run(command, check=True, capture_output=True, text=True)
    return json.loads((out / "summary.json").read_text())


def calibration(profile: str):
    values = {}
    for line in (PROFILES / profile).read_text().splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, v = line.split(":", 1)
            values[k.strip()] = v.split("#")[0].strip()
    return float(values["map_slope"]), float(values.get("map_curvature", 0)), float(values.get("map_share", 1))


def coarse_statistics(out: Path, profile: str):
    slope, curvature, share = calibration(profile)
    stats = []
    for path in sorted((out / "runs").rglob("*.csv")):
        rows = list(csv.DictReader(open(path)))
        q = [int(r["q"]) for r in rows]
        x = [float(r["x"]) for r in rows]
        derivative = [share * (-slope * (1 if v > 0 else -1) - 2 * curvature * v) + (1 - share) for v in x]
        lyapunov = st.mean(math.log2(max(abs(d), 1e-12)) for d in derivative)
        runs, run = [], 1
        for a, b in zip(q, q[1:]):
            if a == b: run += 1
            else: runs.append(run); run = 1
        runs.append(run)
        stats.append(dict(p1=sum(q) / len(q), conditional8=summ.conditional(q, 8)["estimate"],
                          lyapunov=lyapunov, max_run=max(runs)))
    mean = lambda k: st.mean(s[k] for s in stats)
    return dict(coarse_p1=mean("p1"), coarse_conditional8=mean("conditional8"),
                lyapunov_bits=mean("lyapunov"), coarse_max_run=max(s["max_run"] for s in stats))


def aggregate(report, mode, scenario):
    rs = [r for r in report["runs"] if r["mode"] == mode and r["scenario"] == scenario]
    with_h = [r for r in rs if "model_state_shannon" in r]
    return dict(runs=len(rs), escaped=sum(r["escape"] for r in rs), halted=sum(r["halted"] for r in rs),
                health_fault=sum(r["health_fault"] for r in rs),
                entropy=st.mean(r["model_state_shannon"] for r in with_h) if with_h else None,
                production_valid=st.mean(r["production_valid_fraction"] for r in with_h) if with_h else None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--studies", nargs="+", default=["first_fold", "offset", "drift"])
    ap.add_argument("--seeds", type=int, default=20)
    a = ap.parse_args()
    out = ROOT / "results/rev8_twin"
    out.mkdir(parents=True, exist_ok=True)
    summary = {}
    if "first_fold" in a.studies:
        rows = []
        for update in (3, 4, 5):
            profile = f"gf180_update{update}.yaml"
            for fold in ("default", "balanced"):
                d = out / "first_fold" / f"u{update}_{fold}"
                report = matrix(d, profile, [f"first_fold={fold}"], [1, 2], ["nominal", "slow_memory"], a.seeds)
                for scenario in ("nominal", "slow_memory"):
                    for mode in (1, 2):
                        rows.append(dict(update=update, first_fold=fold, scenario=scenario, mode=mode,
                                         **aggregate(report, mode, scenario)))
                rows[-1].update(coarse_statistics(d, profile))
                print(f"UPDATE={update} {fold:8s}: " + ", ".join(
                    f"{r['scenario']} I{r['mode']} H={r['entropy'] if r['entropy'] is None else round(r['entropy'], 4)} "
                    f"esc={r['escaped']}/{r['runs']}" for r in rows[-4:]) +
                      f"; q: P1={rows[-1]['coarse_p1']:.3f} H8={rows[-1]['coarse_conditional8']:.3f} "
                      f"lambda={rows[-1]['lyapunov_bits']:.3f} maxrun={rows[-1]['coarse_max_run']}", flush=True)
        summary["first_fold"] = rows
    if "offset" in a.studies:
        rows = []
        for offset in (-2.33772, 30, -30, 60, -60, 120):
            for armed in (False, True):
                d = out / "offset" / f"off{offset:+g}_{'armed' if armed else 'all'}"
                report = matrix(d, "gf180_update3.yaml",
                                [f"comparator_offset_codes={offset}", f"health_after_training={'true' if armed else 'false'}"],
                                [1, 2], ["nominal"], a.seeds)
                for mode in (1, 2):
                    rows.append(dict(offset_codes=offset, health_after_training=armed, mode=mode,
                                     **aggregate(report, mode, "nominal")))
                print(f"offset {offset:+7.2f} armed={armed!s:5s}: " + ", ".join(
                    f"I{r['mode']} health {r['health_fault']}/{r['runs']} halted {r['halted']} "
                    f"valid {r['production_valid'] if r['production_valid'] is None else round(r['production_valid'], 3)} "
                    f"H {r['entropy'] if r['entropy'] is None else round(r['entropy'], 4)}" for r in rows[-2:]), flush=True)
        summary["offset"] = rows
    if "drift" in a.studies:
        rows = []
        for k in (0, 2, 4, 6, 8):
            d = out / "drift" / f"bg{k}"
            report = matrix(d, "gf180_update3.yaml", [f"background_log2={k}", "hold_on_saturation=true"],
                            [1, 2], ["long_drift", "nominal"], a.seeds)
            for scenario in ("long_drift", "nominal"):
                for mode in (1, 2):
                    rows.append(dict(background_log2=k, scenario=scenario, mode=mode, **aggregate(report, mode, scenario)))
            print(f"background 2^{k}: " + ", ".join(
                f"{r['scenario']} I{r['mode']} H={r['entropy']:.4f} health {r['health_fault']}/{r['runs']} "
                f"valid {r['production_valid']:.3f}" for r in rows[-4:]), flush=True)
        summary["drift"] = rows
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")


if __name__ == "__main__":
    main()
