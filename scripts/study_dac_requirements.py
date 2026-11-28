#!/usr/bin/env python3
"""What does the trim (calibration) DAC actually need: resolution, range, linearity?

Twin runs (gf180_update3.yaml, bit-exact RTL arithmetic, 0.3277 mV/code) of
study-only DAC options, paired seed-for-seed with the ideal 1-code DAC:

  lsb      dac_lsb_codes = k: the DAC resolves only multiples of k codes (same
           +/-200-code range, so log2(400/k) bits); learning keeps 1-code resolution.
  mismatch dac_mismatch_sigma = s: a sampled 9-bit binary DAC per run (one chip
           per seed), PDK fets_mm unit sigma 34.5 % at the current sizing.
  struct   mismatch with a coarser LSB (8-bit, 2-code units) and/or the top M
           bits thermometer-coded (dac_segment_bits), at the matching unit sigma.
  placed   today's binary DAC with the operating point moved off the major carry
           (comparator offset +30 codes), paired against the ideal DAC at +30.
  offset   comparator_offset_codes swept: how much static offset the +/-200-code
           range and the +/-100-code w0 bound absorb before faults.

Range statistics come from the logged codes (max |code|, 99.9th percentile).
Writes results/dac_requirements/summary.json; run directories are deleted.
"""
from __future__ import annotations
import argparse, csv, json, math, shutil, statistics as st, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "model/configs/implementation/gf180_update3.yaml"
RUNNER = ROOT / "model/scripts/run_twin_matrix.py"
BIN = ROOT / "model/build/rng_impl"
OUT = ROOT / "results/dac_requirements"
SCEN = ["nominal", "fast_memory", "slow_memory", "long_drift"]
MODES = [1, 2, 3]
CV = 0.327729e-3


def run(label, sets, a):
    out = OUT / label
    subprocess.run([sys.executable, str(RUNNER), "--profile", str(PROFILE), "--label", label, "--binary", str(BIN),
                    "--out", str(out), "--seeds", str(a.seeds), "--samples", str(a.samples),
                    "--modes", *map(str, MODES), "--scenarios", *SCEN, *(["--set", *sets] if sets else [])],
                   check=True, capture_output=True, text=True)
    s = json.loads((out / "summary.json").read_text())
    h = {(r["scenario"], r["mode"], r["seed"]): r.get("model_state_shannon") for r in s["runs"]}
    halted = {(g["scenario"], g["mode"]): g.get("halted_runs", 0) for g in s["aggregates"]}
    codes = {}
    for sc in SCEN:
        for m in MODES:
            c = []
            for f in (out / "runs" / sc).glob(f"I{m}_s*.csv"):
                c += [abs(int(r["code"])) for r in csv.DictReader(open(f)) if r["raw"] != "-1"]
            c.sort()
            codes[(sc, m)] = dict(max=c[-1] if c else None, p999=c[int(.999 * (len(c) - 1))] if c else None)
    shutil.rmtree(out, ignore_errors=True)
    return h, halted, codes


def paired(var, ref, sc, m):
    d = [var[k] - ref[k] for k in var if k[:2] == (sc, m) and var[k] is not None and ref.get(k) is not None]
    return (st.mean(d), st.stdev(d) / math.sqrt(len(d)), len(d)) if len(d) > 1 else (None, None, len(d))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--samples", type=int, default=8192)
    ap.add_argument("--only", choices=["all", "linearity"], default="all")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.only == "linearity":
        return linearity(a)
    ref, ref_halt, ref_codes = run("ideal", [], a)
    rows = []

    def record(study, value, sets):
        h, halt, codes = run(f"{study}_{value}", sets, a)
        for sc in SCEN:
            for m in MODES:
                dh, se, n = paired(h, ref, sc, m)
                hb = [ref[k] for k in ref if k[:2] == (sc, m) and ref[k] is not None]
                rows.append(dict(study=study, value=value, scenario=sc, mode=m, H_ideal=st.mean(hb), dH=dh,
                                 dH_se=se, n=n, halted=halt[(sc, m)], **{f"code_{k}": v for k, v in codes[(sc, m)].items()}))
                r = rows[-1]
                f = lambda v: "   -   " if v is None else f"{v:+.4f}"
                print(f"{study:8s} {value:>7} {sc:12s} I{m}  dH {f(dh)} ± {f(se)}  halted {halt[(sc, m)]:2d}"
                      f"  |code| max {r['code_max']} p99.9 {r['code_p999']}", flush=True)

    for sc in SCEN:
        for m in MODES:
            print(f"ideal    {sc:12s} I{m}  |code| max {ref_codes[(sc, m)]['max']} p99.9 {ref_codes[(sc, m)]['p999']}"
                  f"  halted {ref_halt[(sc, m)]}", flush=True)
    for k in (2, 4, 8, 16, 32):
        record("lsb", k, [f"dac_lsb_codes={k}"])
    for s in (0.345, 0.17, 0.064, 0.02):
        record("mismatch", s, [f"dac_mismatch_sigma={s}"])
    for off in (30, 60, 90, 120):
        record("offset", off, [f"comparator_offset_codes={off - 2.33772:.5f}"])
    (OUT / "summary.json").write_text(json.dumps(dict(profile=str(PROFILE), code_volts=CV, seeds=a.seeds,
                                                      samples=a.samples, ideal_codes={f"{k[0]}/I{k[1]}": v for k, v in ref_codes.items()},
                                                      rows=rows), indent=1))


def linearity(a):
    """DAC structures at their unit sigma; writes linearity.json."""
    ref = run("ideal", [], a)[0]
    off30 = f"comparator_offset_codes={30 - 2.33772:.5f}"
    ref30 = run("ideal_off30", [off30], a)[0]
    cases = {"9b_binary": (ref, ["dac_mismatch_sigma=0.345"]),
             "9b_seg4": (ref, ["dac_mismatch_sigma=0.345", "dac_segment_bits=4"]),
             "9b_seg6": (ref, ["dac_mismatch_sigma=0.345", "dac_segment_bits=6"]),
             "8b_binary_2xW": (ref, ["dac_mismatch_sigma=0.25", "dac_lsb_codes=2"]),
             "8b_seg4_2xW": (ref, ["dac_mismatch_sigma=0.25", "dac_lsb_codes=2", "dac_segment_bits=4"]),
             "8b_ideal": (ref, ["dac_lsb_codes=2"]),
             "9b_binary_off30": (ref30, ["dac_mismatch_sigma=0.345", off30])}
    rows = []
    for name, (base, sets) in cases.items():
        h = run(name, sets, a)[0]
        for sc in SCEN:
            for m in MODES:
                dh, se, n = paired(h, base, sc, m)
                rows.append(dict(case=name, scenario=sc, mode=m, dH=dh, dH_se=se, n=n))
                f = lambda v: "   -   " if v is None else f"{v:+.4f}"
                print(f"{name:16s} {sc:12s} I{m}  dH {f(dh)} ± {f(se)}", flush=True)
    (OUT / "linearity.json").write_text(json.dumps(dict(profile=str(PROFILE), seeds=a.seeds, samples=a.samples,
                                                        rows=rows), indent=1))


if __name__ == "__main__":
    main()
