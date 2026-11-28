#!/usr/bin/env python3
"""Effect of pad loading on the analogue observation pins.

The hard macro brings six internal nodes to pins: the reference-buffer outputs
VRP, VCM, VRN (two-stage Miller buffers, 94 fF / 4.7 kohm compensation, about
1 pF decoupling) and the diode-connected bias nodes BN, BP, BT. A pad adds
capacitance and ESD leakage. This runs BIAS_REFS_V4 with a load on every
observation node and kicks each reference output with a 20 ns current pulse
(+/-10 uA) to excite its loop:
  - DC shift of every node against the unloaded case;
  - peak excursion and settling time (to 0.2 mV) after each kick;
  - ringing: ratio of the largest opposite-sign excursion to the first
    excursion, and the number of sign changes in the 1 us after the kick.
Loads: C_pad 0/2/5/10 pF, leakage 0 or 100 nA to VSS; MOS/RC corners tt 25 C,
ss 125 C, ff -40 C. Writes results/pad_loading/{summary.json,README.md}.
--maps: closed-loop return maps with and without 5 pF + 100 nA on every pin
(results/pad_loading/maps.json).
"""
from __future__ import annotations
import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
OUT = ROOT / "results/pad_loading"
NODES = ("VRP", "VCM", "VRN", "BN", "BP", "BT")
REFS = ("VRP", "VCM", "VRN")
CORNERS = (("typical", "typical", 25, 3.3), ("ss", "ss", 125, 3.0), ("ff", "ff", -40, 3.6))
CPAD = (0.0, 2e-12, 5e-12, 10e-12)
ILEAK = (0.0, 100e-9)
KICK = {"VRP": (1.0e-6, 1e-5), "VCM": (2.5e-6, -1e-5), "VRN": (4.0e-6, -1e-5)}   # (start s, amplitude A)
STOP = 5.5e-6


def deck(cpad, ileak, vdd, temp):
    lines = [f"pad loading C={cpad} I={ileak}", ".include gf180_models.inc", ".include chaotic_rng_analog.spice",
             f".temp {temp}", f"VDD VDD 0 {vdd}", "XB VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4"]
    for n in NODES:
        if cpad:
            lines.append(f"CPAD_{n} {n} 0 {cpad}")
        if ileak:
            lines.append(f"ILK_{n} {n} 0 {ileak}")
    for n, (t0, amp) in KICK.items():
        lines.append(f"IK_{n} 0 {n} PWL(0 0 {t0} 0 {t0 + 1e-9} {amp} {t0 + 20e-9} {amp} {t0 + 21e-9} 0)")
    lines += [".options method=gear reltol=1e-4 vntol=1e-7",
              f".tran 0.2n {STOP} 0 0.5n", ".control", "set num_threads=1", "run",
              "wrdata out.txt " + " ".join(f"v({n})" for n in NODES), "quit", ".endc", ".end"]
    return "\n".join(lines) + "\n"


def analyse(t, v):
    res = {"dc": {n: v[n][next(i for i, x in enumerate(t) if x >= 0.9e-6)] for n in NODES}}
    for n, (t0, amp) in KICK.items():
        i0 = next(i for i, x in enumerate(t) if x >= t0 - 5e-9)
        base = v[n][i0]
        i1 = next(i for i, x in enumerate(t) if x >= t0 + 21e-9)
        iw = next(i for i, x in enumerate(t) if x >= min(t0 + 1.0e-6, STOP)) if t0 + 1e-6 < STOP else len(t) - 1
        d = [v[n][i] - base for i in range(i0, iw)]
        peak = max(d, key=abs)
        # ringing: after the kick ends, the largest excursion, then the largest
        # opposite-sign excursion that follows it (0 for a well-damped loop)
        tail = [v[n][i] - base for i in range(i1, iw)]
        k1 = max(range(len(tail)), key=lambda i: abs(tail[i]))
        first = tail[k1]
        opposite = max((x for x in tail[k1:] if x * first < 0), key=abs, default=0.0)
        sign_changes = sum(1 for a, b in zip(tail, tail[1:]) if abs(a) > 5e-5 and abs(b) > 5e-5 and a * b < 0)
        settle = None
        for i in range(iw - 1, i1, -1):
            if abs(v[n][i] - base) > 2e-4:
                settle = t[i] - (t0 + 21e-9)
                break
        res[n] = dict(peak_mV=round(peak * 1e3, 3), overshoot_ratio=round(abs(opposite / first), 3) if first else 0,
                      sign_changes=sign_changes, settle_ns=round(settle * 1e9, 1) if settle is not None else 0.0,
                      settled=abs(v[n][iw - 1] - base) < 2e-4)
    return res


def run(args):
    corner, rc, temp, vdd, cpad, ileak = args
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        os.symlink(NET / "chaotic_rng_analog.spice", d / "chaotic_rng_analog.spice")
        (d / "gf180_models.inc").write_text((NET / "gf180_models.inc").read_text().replace(
            'sm141064.ngspice" typical', f'sm141064.ngspice" {corner}').replace(
            'res_typical', f'res_{rc}').replace('mimcap_typical', f'mimcap_{rc}'))
        (d / "deck.spice").write_text(deck(cpad, ileak, vdd, temp))
        p = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=d, capture_output=True, text=True, timeout=1800)
        if not (d / "out.txt").exists():
            raise RuntimeError(p.stdout[-2000:] + p.stderr[-2000:])
        rows = [list(map(float, l.split())) for l in (d / "out.txt").read_text().splitlines() if l.strip()]
    t = [r[0] for r in rows]
    v = {n: [r[2 * k + 1] for r in rows] for k, n in enumerate(NODES)}
    return dict(corner=corner, temp=temp, vdd=vdd, cpad_pF=cpad * 1e12, ileak_nA=ileak * 1e9, **analyse(t, v))


def maps():
    """Closed-loop return maps (characterize_gf180.py at 10 MHz reset timing,
    trim 4) with and without 5 pF + 100 nA on every observation pin."""
    import study_fold_timer as sft
    load = ";".join(f"CPAD_{n} {n} 0 5p;ILK_{n} {n} 0 100n" for n in NODES)
    out = {}
    for corner in ("typical", "ss", "ff"):
        for name, extra in (("unloaded", ""), ("pads_5pF_100nA", load)):
            args = ["python3", "scripts/characterize_gf180.py", "--clock-ns", "100", "--eval", "8", "--settle", "2",
                    "--preset", "4", "--updates", "1", "--only", "return_map", "--tag", "_padload",
                    "--timer", "9", "--tails", sft.tails(0o41), "--corner", corner]
            p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, env={**os.environ, "RNG_DECK_EXTRA": extra})
            if p.returncode:
                raise RuntimeError(p.stdout + p.stderr)
            fit = sft.fit_map(p.stdout.strip().splitlines()[-1])
            out[f"{corner}_{name}"] = {k: v for k, v in fit.items() if k != "points"} | dict(points=fit["points"])
            print(corner, name, {k: round(v, 4) for k, v in fit.items() if isinstance(v, float)}, flush=True)
    (OUT / "maps.json").write_text(json.dumps(out, indent=1) + "\n")
    return out


def main():
    import sys
    if "--maps" in sys.argv:
        maps()
        return
    OUT.mkdir(parents=True, exist_ok=True)
    cases = [(c, rc, tmp, vdd, cp, il) for c, rc, tmp, vdd in CORNERS for cp in CPAD for il in ILEAK]
    with ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as ex:
        R = list(ex.map(run, cases))
    (OUT / "summary.json").write_text(json.dumps(R, indent=1))
    L = ["# Pad loading on the observation pins (`scripts/study_pad_loading.py`)", "",
         "BIAS_REFS_V4 with C_pad and leakage on VRP/VCM/VRN/BN/BP/BT; 20 ns, 10 uA kicks on each reference output.", ""]
    for c, rc, tmp, vdd in CORNERS:
        base = next(r for r in R if r["corner"] == c and r["cpad_pF"] == 0 and r["ileak_nA"] == 0)
        L += [f"## MOS {c}, {tmp} °C, {vdd} V", "",
              "| C_pad pF | leak nA | worst ref settle ns | worst overshoot | max sign changes | all settled | "
              "max ref DC shift mV | BN / BP / BT DC shift mV |", "|---|---|---|---|---|---|---|---|"]
        for r in (r for r in R if r["corner"] == c):
            ref = [r[n] for n in REFS]
            L.append(f"| {r['cpad_pF']:g} | {r['ileak_nA']:g} | {max(x['settle_ns'] for x in ref):.0f} | "
                     f"{max(x['overshoot_ratio'] for x in ref):.2f} | {max(x['sign_changes'] for x in ref)} | "
                     f"{all(x['settled'] for x in ref)} | "
                     f"{max(abs(r['dc'][n] - base['dc'][n]) for n in REFS) * 1e3:.2f} | "
                     + " / ".join(f"{(r['dc'][n] - base['dc'][n]) * 1e3:.2f}" for n in ("BN", "BP", "BT")) + " |")
        L.append("")
    L += maps_section()
    (OUT / "README.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def maps_section():
    """Closed-loop map shifts from maps.json (--maps plus the single-run variants)."""
    path = OUT / "maps.json"
    if not path.exists():
        return []
    import numpy as np
    M = json.loads(path.read_text())
    L = ["## Closed-loop return map (10 MHz reset timing, trim 4)", "",
         "x_next(loaded) - x_next(unloaded) over |x| <= 80 mV, same RTL timeline and corner.", "",
         "| corner | load | max shift mV | rms shift mV |", "|---|---|---|---|"]
    for key, rec in M.items():
        corner, _, load = key.partition("_")
        if load == "unloaded" or f"{corner}_unloaded" not in M:
            continue
        base = {round(x, 4): y for x, y in M[f"{corner}_unloaded"]["points"]}
        pts = {round(x, 4): y for x, y in rec["points"]}
        d = [(pts[x] - base[x]) * 1e3 for x in pts if x in base and abs(x) <= 0.08]
        L.append(f"| {corner} | {load} | {max(map(abs, d)):.2f} | {float(np.sqrt(np.mean(np.square(d)))):.2f} |")
    L += ["", "The null loads (1 aF, 1 Tohm) change nothing, so the shift is physical. It is the same for any",
          "subset of pins and nearly the same at 2 and 5 pF: the pads absorb a small droop of the reference",
          "and bias nodes during the fold (about 1 pF each unloaded). About 2 % of effective slope at",
          "tt/ff, none at ss; calibrate with the pins loaded as they will be in use.", ""]
    return L


if __name__ == "__main__":
    main()
