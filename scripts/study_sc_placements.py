#!/usr/bin/env python3
"""Where else could a binary-to-stochastic converter (MUX-chain "SC-DAC") help?

Twin runs (gf180_update3.yaml, bit-exact RTL arithmetic) of study-only options,
each paired seed-for-seed with the implementation on the same scenario/mode:

  dac_dither      dac_fraction=1: a stream-driven one-code dither unit averaged
                  by the latch inside the entropy aperture, modelled at its limit
                  (the full Q8 correction reaches the comparator; no rounding).
  dac_sr          dac_fraction=2: per-acquisition stochastic rounding of the DAC
                  code (digital only; the code is floor + Bernoulli(fraction)).
  slow_sr         stochastic rounding of the slow-learning increments.
  slow_sr_step4   the same at slow_step = 4 Q8, where round-to-nearest loses most
                  small updates (paired against slow_step = 4 without SR).

Metric: held-out model-state Shannon entropy (the comparison reports' metric).
Writes results/sc_placements/summary.json; run directories are deleted.
"""
from __future__ import annotations
import argparse, json, math, shutil, statistics as st, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "model/configs/implementation/gf180_update3.yaml"
RUNNER = ROOT / "model/scripts/run_twin_matrix.py"
BIN = ROOT / "model/build/rng_impl"
OUT = ROOT / "results/sc_placements"
SCEN = ["nominal", "fast_memory", "slow_memory", "long_drift"]
VARIANTS = {  # name: (settings, baseline settings, modes)
    "dac_dither": (["dac_fraction=1"], [], [1, 2, 3]),
    "dac_sr": (["dac_fraction=2"], [], [1, 2, 3]),
    "slow_sr": (["slow_stochastic_round=true"], [], [2, 3]),
    "slow_sr_step4": (["slow_stochastic_round=true", "slow_step=4"], ["slow_step=4"], [2, 3]),
}


def run(label, modes, sets, a):
    out = OUT / label
    subprocess.run([sys.executable, str(RUNNER), "--profile", str(PROFILE), "--label", label, "--binary", str(BIN),
                    "--out", str(out), "--seeds", str(a.seeds), "--samples", str(a.samples),
                    "--modes", *map(str, modes), "--scenarios", *SCEN, *(["--set", *sets] if sets else [])],
                   check=True, capture_output=True, text=True)
    s = json.loads((out / "summary.json").read_text())
    shutil.rmtree(out, ignore_errors=True)
    return {(r["scenario"], r["mode"], r["seed"]): r.get("model_state_shannon") for r in s["runs"]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--samples", type=int, default=8192)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cache, rows = {}, []
    for name, (sets, base, modes) in VARIANTS.items():
        key = tuple(base)
        if key not in cache:
            cache[key] = run("base_" + ("_".join(base).replace("=", "") or "impl"), [1, 2, 3], base, a)
        ref, var = cache[key], run(name, modes, sets, a)
        for sc in SCEN:
            for m in modes:
                d = [var[k] - ref[k] for k in var if k[0] == sc and k[1] == m
                     and var[k] is not None and ref.get(k) is not None]
                h = [ref[k] for k in ref if k[0] == sc and k[1] == m and ref[k] is not None]
                rows.append(dict(variant=name, scenario=sc, mode=m, H_base=st.mean(h), dH=st.mean(d),
                                 dH_se=st.stdev(d) / math.sqrt(len(d)), n=len(d)))
                r = rows[-1]
                print(f"{name:14s} {sc:12s} I{m}  H {r['H_base']:.4f}  dH {r['dH']:+.4f} ± {r['dH_se']:.4f}",
                      flush=True)
    (OUT / "summary.json").write_text(json.dumps(dict(profile=str(PROFILE), seeds=a.seeds, samples=a.samples,
                                                      rows=rows), indent=1))


if __name__ == "__main__":
    main()
