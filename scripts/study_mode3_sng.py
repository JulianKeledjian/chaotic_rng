#!/usr/bin/env python3
"""Mode 3 stochastic generator: LFSR comparator (RTL) vs buffered MUX chain.

Twin (bit-exact RTL arithmetic + GF180 calibration, gf180_update3.yaml) runs
of mode 2 (binary reference) and mode 3 with
  threshold  coefficient bit = lfsr < 32768 + 2w     (rng_impl RTL)
  mux        buffered 16-stage MUX chain, stage i selected by LFSR bit 15-i
             (CONTROL bits 8:7 = 2, twin key sc_generator; +16 fill clocks)
  muxcomb    unbuffered 16-MUX2 chain, c[i+1] = lfsr[i] ? code[i] : c[i], on the
             16 state bits of one clock (CONTROL bits 8:7 = 1; no extra clocks)
for window_log2 W in 5, 8, 10, 12.

Metrics per configuration (20 seeds, held-out): model-state Shannon entropy,
paired difference to mode 2, RMS correction error (combined - ideal, mV; the
study's first SC acceptance criterion is <= 1 mV) and throughput.
Writes results/mode3_sng/summary.json.
"""
from __future__ import annotations
import argparse, csv, json, math, shutil, statistics as st, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "model/configs/implementation/gf180_update3.yaml"
RUNNER = ROOT / "model/scripts/run_twin_matrix.py"
BIN = ROOT / "model/build/rng_impl"
OUT = ROOT / "results/mode3_sng"
SCEN = ["nominal", "fast_memory", "slow_memory", "long_drift"]


def run(label, modes, sets, a):
    out = OUT / label
    subprocess.run([sys.executable, str(RUNNER), "--profile", str(PROFILE), "--label", label, "--binary", str(BIN),
                    "--out", str(out), "--seeds", str(a.seeds), "--samples", str(a.samples),
                    "--modes", *map(str, modes), "--scenarios", *SCEN, "--set", *sets],
                   check=True, capture_output=True, text=True)
    s = json.loads((out / "summary.json").read_text())
    cv = float(next(l.split(":")[1] for l in PROFILE.read_text().splitlines() if l.startswith("code_volts")))
    per = {}
    for sc in SCEN:
        for m in modes:
            errs = []
            for f in sorted((out / "runs" / sc).glob(f"I{m}_s*.csv")):
                for r in csv.DictReader(open(f)):
                    if r["train"] == "0" and r["raw"] != "-1":
                        errs.append((int(r["combined"]) - float(r["ideal_q8"])) / 256 * cv * 1e3)
            per[(sc, m)] = math.sqrt(st.mean(e * e for e in errs)) if errs else None
    shutil.rmtree(out / "runs", ignore_errors=True)  # reproducible; keep summaries only
    return s, per


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--samples", type=int, default=8192)
    ap.add_argument("--windows", type=int, nargs="+", default=[5, 8, 10, 12])
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    ref, ref_err = run("mode2", [2], [], a)
    ref_h = {(r["scenario"], r["seed"]): r.get("model_state_shannon") for r in ref["runs"]}
    rows = [dict(config="mode2", W=None, scenario=g["scenario"], H=g["model_state_shannon"],
                 H_sd=g["model_state_shannon_sd"], dH_vs_mode2=0.0, dH_se=0.0,
                 rms_error_mV=ref_err[(g["scenario"], 2)], bits_per_second=g["bits_per_second"],
                 halted=g["halted_runs"]) for g in ref["aggregates"]]
    for W in a.windows:
        for sng, sets in (("threshold", []), ("mux", ["sc_generator=2"]), ("muxcomb", ["sc_generator=1"])):
            label = f"mode3_{sng}_W{W}"
            s, err = run(label, [3], [f"window_log2={W}", *sets], a)
            for g in s["aggregates"]:
                sc = g["scenario"]
                d = [r["model_state_shannon"] - ref_h[(sc, r["seed"])] for r in s["runs"]
                     if r["scenario"] == sc and r.get("model_state_shannon") is not None
                     and ref_h.get((sc, r["seed"])) is not None]
                rows.append(dict(config=f"mode3_{sng}", W=W, scenario=sc, H=g.get("model_state_shannon"),
                                 H_sd=g.get("model_state_shannon_sd"),
                                 dH_vs_mode2=st.mean(d) if d else None,
                                 dH_se=st.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else None,
                                 rms_error_mV=err[(sc, 3)], bits_per_second=g.get("bits_per_second"),
                                 halted=g.get("halted_runs")))
            print(label, flush=True)
    (OUT / "summary.json").write_text(json.dumps(dict(profile=str(PROFILE), seeds=a.seeds, samples=a.samples,
                                                      rows=rows), indent=1))
    for r in rows:
        f = lambda v, p=4: "  -   " if v is None else f"{v:.{p}f}"
        print(f"{r['config']:15s} W={str(r['W']):4s} {r['scenario']:12s} H {f(r['H'])}  dH {f(r['dH_vs_mode2'])}"
              f" ± {f(r['dH_se'])}  rms err {f(r['rms_error_mV'], 3)} mV  {r['bits_per_second']/1e3:7.1f} kb/s"
              f"  halted {r['halted']}")


if __name__ == "__main__":
    main()
