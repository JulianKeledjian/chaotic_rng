#!/usr/bin/env python3
"""StrongARM decision time against differential input (TDC feasibility).

STRONGARM_AP from the exported macro netlist with ideal VCM-referred inputs,
coarse (AH/BL) and entropy (AM/BM, trim DAC routed and settled at code 0 before evaluation, as from E_ROUTE) tail modes.
PC_B, the tails and (entropy) the DAC switch on together at 30 ns, as in
C_EVAL/E_EVAL. Decision time = first LATCH_P or LATCH_N crossing of VDD/2
after evaluation starts. Fits t = t0 + tau * ln(1 V / |dv|) over the
regenerative range. Deterministic (no transient noise). Five MOS corners.
Writes results/latch_timing/latch_timing.json.
"""
from __future__ import annotations
import concurrent.futures
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
OUT = ROOT / "results/latch_timing"
LEVELS = [float(10 ** e) for e in np.arange(-6.5, -0.99, .5)]   # 0.3 uV .. 100 mV
TAILS = {"coarse": ("E_AH", "E_BL"), "entropy": ("E_AM", "E_BM"), "entropy_inj": ("E_AM", "E_BM")}
# entropy_inj: the entropy comparator cancels x (balanced M/M tails); its input is the
# LP->LN current (trim DAC + noise). Swept as an ideal injection, DAC off; 1 code = 26.3 nA.
CURRENTS = [float(10 ** e) for e in np.arange(-12.5, -5.49, .5)]   # 0.3 pA .. 3 uA
ORDER = ["E_AL", "E_AM", "E_AH", "E_BL", "E_BM", "E_BH"]
T0 = 30.0  # ns, evaluation start


def deck(mode):
    b = ["latch decision time", ".include gf180_models.inc", ".include chaotic_rng_analog.spice",
         "VDD VDD 0 3.3", "XBIAS VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4",
         f"VPCB PCB 0 PWL(0 0 {T0 - .02}n 0 {T0}n 3.3)",
         "VPHI PHI 0 PWL(0 0 10n 0 10.02n 3.3)", "VPHIB PHIB 0 PWL(0 3.3 10n 3.3 10.02n 0)",
         f"VTAIL TAIL 0 PWL(0 0 {T0 - .02}n 0 {T0}n 3.3)", "VZ Z 0 0", "VZB ZB 0 3.3",
         "EVCMD VCMD 0 VCM 0 1"]
    meas = []
    levels = CURRENTS if mode == "entropy_inj" else LEVELS
    for i, d in enumerate([s * v for v in levels for s in (1, -1)]):
        if mode == "entropy_inj":
            b += [f"EHP{i} HPX{i} 0 VCM 0 1", f"EHN{i} HNX{i} 0 VCM 0 1",
                  f"IINJ{i} LP{i} LN{i} PWL(0 0 {T0 - .02}n 0 {T0}n {d:.9g})"]
        else:
            b += [f"EHP{i} HP{i} 0 VCM 0 1", f"VDP{i} HPX{i} HP{i} {d / 2:.9g}",
                  f"EHN{i} HN{i} 0 VCM 0 1", f"VDN{i} HNX{i} HN{i} {-d / 2:.9g}"]
        tails = " ".join("TAIL" if t in TAILS[mode] else "Z" for t in ORDER)
        b.append(f"XL{i} HPX{i} HNX{i} D{i}P D{i}N LP{i} LN{i} QP{i} QN{i} PCB PHI PHIB {tails} BN VDD 0 STRONGARM_AP")
        if mode == "entropy":   # trim DAC at code 0 (offset 256): SN8 segment pattern, ET on
            off = 256
            sn_bits = [(off >> k) & 1 for k in range(5)] + [int((off >> 5) > j) for j in range(15)]
            sp = ["Z" if s else "PHI" for s in sn_bits]
            sn = ["PHI" if s else "Z" for s in sn_bits]
            b.append(f"XD{i} LP{i} LN{i} VCMD {' '.join(sp)} {' '.join(sn)} PHI PHIB BT VDD 0 SEGMENTED_TRIM_DAC")
        meas += [f"meas tran p{i} when v(QP{i})=1.65 rise=1 from={T0}n",
                 f"meas tran n{i} when v(QN{i})=1.65 rise=1 from={T0}n",
                 f"echo MEAS p{i} $&p{i}", f"echo MEAS n{i} $&n{i}"]
    n = len(meas) // 4
    b += [".save " + " ".join(f"v(QP{i}) v(QN{i})" for i in range(n)),   # memory: only the outputs
          f".tran 2p {T0 + 120}n {T0 - 5}n 2p", ".control", "set num_threads=1", "run", *meas, "quit", ".endc", ".end"]
    return "\n".join(b) + "\n"


def run(args):
    corner, mode = args
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        os.symlink(NET / "chaotic_rng_analog.spice", d / "chaotic_rng_analog.spice")
        (d / "gf180_models.inc").write_text((NET / "gf180_models.inc").read_text().replace(
            'sm141064.ngspice" typical', f'sm141064.ngspice" {corner}'))
        (d / "deck.spice").write_text(deck(mode))
        p = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=d, capture_output=True, text=True, timeout=3600)
    # the losing arm never crosses: ngspice then prints a bare "MEAS n<i>" line
    v = {m[1]: float(m[2]) for m in re.finditer(r"(?m)^MEAS (\w+) ([-+0-9.]+[eE][-+]?\d+|[-+0-9.]+)\s*$", p.stdout)}
    if not v:
        raise RuntimeError(f"{corner}/{mode}: ngspice exit {p.returncode}: {(p.stdout + p.stderr)[-800:]}")
    rows = []
    levels = CURRENTS if mode == "entropy_inj" else LEVELS
    for i, dv in enumerate([s * x for x in levels for s in (1, -1)]):
        tp, tn = v.get(f"p{i}"), v.get(f"n{i}")
        first = min(t for t in (tp, tn) if t is not None) if (tp or tn) else None
        rows.append(dict(dv=dv, t_ns=None if first is None else first * 1e9 - T0,
                         correct=None if first is None else bool((tp == first) == (dv > 0))))
    return dict(corner=corner, mode=mode, rows=rows)


def fit(rows, mode):
    lo, hi = (1e-12, 1e-8) if mode == "entropy_inj" else (1e-6, 3e-3)
    pts = [(math.log(1 / abs(r["dv"])), r["t_ns"]) for r in rows if r["t_ns"] is not None and lo <= abs(r["dv"]) <= hi]
    if len(pts) < 3:
        return None
    a = np.array(pts)
    tau, t0 = np.polyfit(a[:, 0], a[:, 1], 1)
    return dict(tau_ns=float(tau), t0_ns=float(t0))


def main():
    import sys
    modes = sys.argv[1:] or list(TAILS)
    cases = [(c, m) for c in ("typical", "ff", "ss", "fs", "sf") for m in modes]
    with concurrent.futures.ThreadPoolExecutor(len(cases)) as pool:
        res = list(pool.map(run, cases))
    for r in res:
        r["fit"] = fit(r["rows"], r["mode"])
    OUT.mkdir(parents=True, exist_ok=True)
    old = json.loads((OUT / "latch_timing.json").read_text()) if (OUT / "latch_timing.json").exists() else []
    keep = [r for r in old if (r["corner"], r["mode"]) not in {(x["corner"], x["mode"]) for x in res}]
    (OUT / "latch_timing.json").write_text(json.dumps(keep + res, indent=1) + "\n")
    for r in res:
        ts = {f"{r_['dv']:+.0e}": (None if r_["t_ns"] is None else round(r_["t_ns"], 3)) for r_ in r["rows"] if r_["dv"] > 0}
        print(r["corner"], r["mode"], r["fit"], "wrong:", sum(1 for x in r["rows"] if x["correct"] is False))
        print("   ", ts)


if __name__ == "__main__":
    main()
