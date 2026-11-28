#!/usr/bin/env python3
"""Which analogue parameters would a slow background trim need to hold?

Twin sweeps on the GF180 UPDATE=3 calibration (model/configs/implementation/
gf180_update3.yaml) through model/scripts/run_twin_matrix.py:

  coarse   coarse-comparator offset (V), with the physical fold polarity
           (fold_uses_q: the update tails follow q, so a wrong coarse decision
           folds the wrong way). The DAC is off in the coarse phase, so
           nothing corrects this offset today.
  slope    map slope scaled from its calibrated value: the fold gain a
           bias/timing trim would hold across PVT and mismatch.

Metric: held-out model-state Shannon entropy per raw bit (the comparison
reports' metric), escapes/halts and the state span.
Writes results/background_trim/need/summary.json.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "model/configs/implementation/gf180_update3.yaml"
RUNNER = ROOT / "model/scripts/run_twin_matrix.py"
BIN = ROOT / "model/build/rng_impl"
OUT = ROOT / "results/background_trim/need"


def sweep(label, sets, a):
    out = OUT / label
    cmd = [sys.executable, str(RUNNER), "--profile", str(PROFILE), "--label", label, "--binary", str(BIN),
           "--out", str(out), "--seeds", str(a.seeds), "--samples", str(a.samples),
           "--modes", *map(str, a.modes), "--scenarios", *a.scenarios, "--set", *sets]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads((out / "summary.json").read_text())["aggregates"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--samples", type=int, default=8192)
    ap.add_argument("--modes", type=int, nargs="+", default=[1, 2])
    ap.add_argument("--scenarios", nargs="+", default=["nominal", "slow_memory"])
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    slope0 = float(re.search(r"(?m)^map_slope:\s*(\S+)", PROFILE.read_text()).group(1))
    rows = []
    for mv in (0, 2, -2, 5, -5, 10, -10, 20, -20, 30, -30):
        label = f"coarse_{mv:+d}mV"
        for g in sweep(label, ["fold_uses_q=true", f"coarse_offset_v={mv/1e3}"], a):
            rows.append(dict(sweep="coarse", value_mV=mv, **g))
        print(label, flush=True)
    for f in (.7, .8, .9, 1.0, 1.1, 1.2):
        label = f"slope_x{f:.1f}"
        for g in sweep(label, [f"map_slope={slope0*f:.6g}"], a):
            rows.append(dict(sweep="slope", factor=f, map_slope=slope0 * f, **g))
        print(label, flush=True)
    (OUT / "summary.json").write_text(json.dumps(dict(profile=str(PROFILE), slope0=slope0, rows=rows), indent=1))
    keys = ("model_state_shannon", "model_state_shannon_sd", "abs_bias")
    for r in rows:
        tag = f"{r['value_mV']:+d} mV" if r["sweep"] == "coarse" else f"x{r['factor']:.1f}"
        print(f"{r['sweep']:6s} {tag:8s} {r['scenario']:12s} I{r['mode']} " +
              " ".join(f"{k}={r.get(k, float('nan')):.4f}" for k in keys) +
              f" seeds={r.get('seeds')} escaped={r.get('escaped_runs')} halted={r.get('halted_runs')}")


if __name__ == "__main__":
    main()
