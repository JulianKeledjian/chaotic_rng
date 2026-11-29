#!/usr/bin/env python3
"""Bias and timing references for a stable tent-map slope (mu): SPICE comparison.

Follows scripts/study_slope_control.py (same engine: patched testbench copies of
the GF180 schematic netlist, closed-loop maps at the 20 MHz reset timing with a
0.1 ns maximum step). The design is unchanged.

Variants:
  base  present design: BN from a 30 kOhm poly resistor off VDD into a diode NMOS;
        RC one-shot (R_TMR x C_RAMP, threshold VCM = VDD/2 from the ladder)
  B3    current-ramp one-shot referenced to an ideal bandgap-derived 1.65 V: the
        threshold and the ramp current I = 8 * 1.65 V / R_poly (ideal op-amp and
        mirror), so t = R*C/8 with no VDD in it
  F1    constant-gm BN bias: beta multiplier (M1 = the existing diode, M2 4x with a
        poly source resistor, PMOS mirror L = 1 um) and a start-up circuit
  F1c   F1 with cascodes (NMOS cascode on M2, cascoded PMOS mirror; cascode gates from
        ideal sources): the best case for the constant-gm topology
  F2    BN bias from an ideal bandgap: I = 1.2 V / R_poly into the diode
  F2z   BN bias from an ideal constant current (zero TC, no process or supply
        variation): the bound for a trimmed, zero-TC reference current
  F1B3, F2B3  the combinations
Each bias variant is calibrated to today's BN voltage at typical / 3.3 V / 25 C,
and B3 to today's 19.84 ns trim-4 pulse, so only the sensitivities differ.

Measurements: DC bias (BN, a 4 um tail-current probe, the DAC unit current) and
the one-shot pulse across supply, temperature and 8 corners; closed-loop maps
(effective slope = mu, peak) at nominal and at 3.0 / 3.6 V, -40 / 125 C and 8
corners. Writes results/bias_reference/{bias.json, pulse.json, maps.json, README.md}.
  python3 scripts/study_bias_reference.py [--stage calib|bias|pulse|maps|report|all]
"""
from __future__ import annotations
import argparse
import concurrent.futures as futures
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import study_slope_control as S  # noqa: E402
import characterize_gf180 as cg  # noqa: E402
from study_post_layout import fit  # noqa: E402

OUT = ROOT / "results/bias_reference"
S.VAR = OUT / "netlists"
KINDS = ["base", "B3", "F1", "F1c", "F2", "F1B3", "F2B3"]
CONDITIONS = ([("typical", "typical", 3.3, 25, "nominal")]
              + [("typical", "typical", v, 25, "supply") for v in (3.0, 3.6)]
              + [("typical", "typical", 3.3, t, "temp") for t in (-40, 125)]
              + [(c, r, 3.3, 25, "corner") for c, r in S.CORNERS])


# ------------------------------------------------------------------ netlists
def patch_block(text, name, remove, add, after=None):
    a, b = S.block(text, name)
    body = text[a:b]
    for pat in remove:
        body = re.sub(rf"^{pat}.*\n", "", body, flags=re.M)
    anchor = re.search(rf"^{after}.*\n", body, flags=re.M) if after else None
    pos = anchor.end() if anchor else body.index("\n") + 1
    body = body[:pos] + "".join(l + "\n" for l in add) + body[pos:]
    return text[:a] + body + text[b:]


def bias_f1(t, cal):
    """Beta multiplier around the existing diode XMBN (BN): M2 = 4x with R_S."""
    add = ["XMB2 PGB BN NS2 VSS GF180_NMOS W={16*WN_UNIT} L={LMIN} MULT={1}",
           S.poly("XRS", "NS2", "VSS", cal["F1_rs"]),
           "XMB3 PGB PGB VDD VDD GF180_PMOS W=16u L=1u MULT={1}",
           "XMB4 BN PGB VDD VDD GF180_PMOS W=16u L=1u MULT={1}",
           # start-up: SU is pulled up weakly; once BN is up, XMS2 pulls SU low and XMS3 turns off
           "XMS1 SU VSS VDD VDD GF180_PMOS W=1u L=40u MULT={1}",
           "XMS2 SU BN VSS VSS GF180_NMOS W=2u L={LMIN} MULT={1}",
           "XMS3 PGB SU BN VSS GF180_NMOS W=1u L={LMIN} MULT={1}"]
    return patch_block(t, "BIAS_REFS_V4", ["XRBN_0"], add, after="XMBN")


def bias_f1c(t, cal):
    """Cascoded beta multiplier: M2 + NMOS cascode, PMOS mirror + cascodes (gates ideal)."""
    add = ["XMB2 PGC BN NS2 VSS GF180_NMOS W={16*WN_UNIT} L={LMIN} MULT={1}",
           "XMB2C PG2 VCN PGC VSS GF180_NMOS W={16*WN_UNIT} L={LMIN} MULT={1}",
           S.poly("XRS", "NS2", "VSS", cal["F1c_rs"]),
           "XMB3 P3 PG2 VDD VDD GF180_PMOS W=32u L=1u MULT={1}",
           "XMB3C PG2 VCP P3 VDD GF180_PMOS W=32u L=1u MULT={1}",
           "XMB4 P4 PG2 VDD VDD GF180_PMOS W=32u L=1u MULT={1}",
           "XMB4C BN VCP P4 VDD GF180_PMOS W=32u L=1u MULT={1}",
           "VCNB VCN VSS 1.6", "VCPB VDD VCP 1.9",
           "XMS1 SU VSS VDD VDD GF180_PMOS W=1u L=40u MULT={1}",
           "XMS2 SU BN VSS VSS GF180_NMOS W=2u L={LMIN} MULT={1}",
           "XMS3 PG2 SU BN VSS GF180_NMOS W=1u L={LMIN} MULT={1}"]
    return patch_block(t, "BIAS_REFS_V4", ["XRBN_0"], add, after="XMBN")


def bias_f2z(t, cal):
    return patch_block(t, "BIAS_REFS_V4", ["XRBN_0"], [f"IBNZ VDD BN {cal['F2z_i']:.6e}"], after="XMBN")


def bias_f2(t, cal):
    add = ["VBGB XBG VSS 1.2", "EOPB XA VSS XBG VSS 1", "VSNSB XA XAR 0",
           S.poly("XRF2", "XAR", "VSS", cal["F2_r"]), "FBN VDD BN VSNSB 1"]
    return patch_block(t, "BIAS_REFS_V4", ["XRBN_0"], add, after="XMBN")


def timer_b3(t, cal):
    t = t.replace("XMNR NM VCM CT VSS", "XMNR NM VBGN CT VSS")
    add = ["VBG3 VBGN VSS 1.65",                                   # ideal bandgap-derived 1.65 V
           "XMSW1 RAMP ACT_U_B NSB VDD GF180_PMOS W={4*WP_UNIT} L={LMIN} MULT={1}",
           "XMSW2 VSS ACT_U NSB VDD GF180_PMOS W={4*WP_UNIT} L={LMIN} MULT={1}",
           "EOP3 XB3 VSS VBGN VSS 1", "VSNS3 XB3 XB3R 0",
           S.poly("XRB3", "XB3R", "VSS", cal["B3_r"]), "FOUT3 VDD NSB VSNS3 8"]
    return patch_block(t, "FOLD_TIMER", ["XMSW ", "XRTMR_0"], add, after="XMRST")


def variant_text(kind, s, cal):
    t = S.BASE
    if kind.startswith("F1c"):
        t = bias_f1c(t, cal)
    elif "F1" in kind:
        t = bias_f1(t, cal)
    if kind.startswith("F2z"):
        t = bias_f2z(t, cal)
    elif "F2" in kind:
        t = bias_f2(t, cal)
    if "B3" in kind:
        t = timer_b3(t, cal)
    return t


S.variant_text = variant_text            # S.netlist() uses it for these kinds


# ------------------------------------------------------------------ DC bias decks
def bias_deck(vdd):
    return f"""bias probe
.include gf180_models.inc
.include chaotic_rng_analog.spice
VDD VDD 0 {vdd}
XB VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4
XPRB PRB BN 0 0 GF180_NMOS W=4u L=0.28u MULT=1
VPRB PRB 0 1.65
XPRT PRT BT 0 0 GF180_NMOS W=1u L=0.28u MULT=1
VPRT PRT 0 1.65
.control
set num_threads=1
op
let vbn = v(bn)
let itail = -i(vprb)
let idac = -i(vprt)
let vcm = v(vcm)
echo MEAS vbn $&vbn
echo MEAS itail $&itail
echo MEAS idac $&idac
echo MEAS vcm $&vcm
quit
.endc
.end
"""


def bias_job(job):
    kind, cal, corner, rc, vdd, temp, label = job
    v = S.ngspice(bias_deck(vdd), S.netlist(kind, 0), corner, rc, temp)
    return dict(kind=kind, corner=corner, rc=rc, vdd=vdd, temp=temp, label=label,
                vbn=v.get("vbn"), itail_uA=v.get("itail", 0) * 1e6, idac_nA=v.get("idac", 0) * 1e9, vcm=v.get("vcm"))


def calibrate():
    cal = dict(F1_rs=6e3, F1c_rs=2e3, F2_r=15e3, B3_r=225e3)
    S.netlist("base", 0)
    ref = bias_job(("base", cal, "typical", "typical", 3.3, 25, "cal"))
    cal["vbn_target"] = ref["vbn"]; cal["itail_target_uA"] = ref["itail_uA"]
    for key, kind, lo, hi, up in (("F1_rs", "F1", 200.0, 40e3, -1), ("F1c_rs", "F1c", 200.0, 40e3, -1),
                                  ("F2_r", "F2", 3e3, 60e3, -1)):
        for _ in range(28):                 # bisection on the resistor to match BN at typical
            cal[key] = (lo * hi) ** 0.5
            S.netlist(kind, 0, cal)
            v = bias_job((kind, cal, "typical", "typical", 3.3, 25, "cal"))["vbn"]
            if (v > cal["vbn_target"]) == (up < 0):
                lo = cal[key]
            else:
                hi = cal[key]
        cal[key] = (lo * hi) ** 0.5
        S.netlist(kind, 0, cal)
    target = S.pulse_job(("base", 4, cal, "typical", "typical", 3.3, 25, None, 4, "cal"))["width_ns"]
    for _ in range(4):
        S.netlist("B3", 0, cal)
        w = S.pulse_job(("B3", 0, cal, "typical", "typical", 3.3, 25, None, 4, "cal"))["width_ns"]
        cal["B3_r"] *= (target - 3.0) / (w - 3.0)
    S.netlist("B3", 0, cal)
    cal["pulse_target_ns"] = target
    cal["check"] = {k: bias_job((k, cal, "typical", "typical", 3.3, 25, "cal"))["vbn"] for k in ("F1", "F1c", "F2")}
    cal["check"]["B3_ns"] = S.pulse_job(("B3", 0, cal, "typical", "typical", 3.3, 25, None, 4, "cal"))["width_ns"]
    return cal


# ------------------------------------------------------------------ stages
def write_all(cal):
    for k in KINDS:
        S.netlist(k, 0, cal)


def bias_stage(pool, cal):
    jobs = [(k, cal, c, r, v, t, lab) for k in ("base", "F1", "F1c", "F2") for c, r, v, t, lab in CONDITIONS]
    return list(pool.map(bias_job, jobs))


def pulse_stage(pool, cal):
    jobs = [(k, 0, cal, c, r, v, t, None, 4, lab) for k in KINDS for c, r, v, t, lab in CONDITIONS]
    jobs += [(k, 0, cal, "typical", "typical", 3.3, 25, (at, dv), 4, "step")
             for k in ("base", "B3") for at in (4.0, 10.0, 16.0) for dv in (-0.03, 0.03)]
    return list(pool.map(S.pulse_job, jobs))


def maps_stage(pool, cal):
    run = Path(tempfile.mkdtemp(prefix="maps_", dir=OUT))
    S.WORK = run / "timelines"; S.WORK.mkdir()
    S.EXE = cg.compile_timeline(run)
    for q in (0, 1):
        cg.timeline(S.EXE, S.WORK, [q << 1 | 1], mode=1, update=1, tails=S.TIMING["tails"], timer="9")
    specs = [(k, c, r, v, t, lab) for k in KINDS for c, r, v, t, lab in CONDITIONS]
    jobs, index = [], []
    for i, (k, c, r, v, t, lab) in enumerate(specs):
        for x in S.XS:
            jobs.append((k, 0, cal, c, r, v, t, x, "9", None)); index.append(i)
    t0 = time.time()
    res = list(pool.map(S.map_job, jobs, chunksize=2))
    print(f"maps: {len(jobs)} decks, {time.time() - t0:.0f}s", flush=True)
    shutil.rmtree(run, ignore_errors=True)
    out = []
    for i, (k, c, r, v, t, lab) in enumerate(specs):
        rows = [x for x, j in zip(res, index) if j == i]
        out.append(dict(kind=k, corner=c, rc=r, vdd=v, temp=t, label=lab, fit=fit(rows)))
    return out


# ------------------------------------------------------------------ report
def report(cal, bias, pulse, maps):
    def pick(rows, kind, label, **kw):
        return [x for x in rows if x["kind"] == kind and x["label"] == label and all(x[k] == v for k, v in kw.items())]

    L = ["# Bias and timing references for a stable mu: SPICE comparison", "",
         "Generated by `scripts/study_bias_reference.py` (engine of `scripts/study_slope_control.py`). Testbench",
         "copies of the GF180 schematic netlist; ideal bandgap sources and op-amps (best case). Bias variants",
         f"are calibrated to today's BN ({cal['vbn_target']:.4f} V, tail probe {cal['itail_target_uA']:.1f} uA) and B3 to the",
         f"{cal['pulse_target_ns']:.2f} ns pulse at typical / 3.3 V / 25 C. mu = effective slope of the closed-loop map.", ""]
    # DC bias
    L += ["## DC bias: 4 um tail-current probe (uA) and DAC unit current (nA)", "",
          "| bias | 3.0 / 3.3 / 3.6 V tail | -40 / 25 / 125 C tail | corners min..max tail | DAC unit 3.0 / 3.6 V |",
          "|---|---|---|---|---|"]
    for k in ("base", "F1", "F1c", "F2"):
        nom = pick(bias, k, "nominal")[0]
        sv = {x["vdd"]: x for x in pick(bias, k, "supply")}
        tv = {x["temp"]: x for x in pick(bias, k, "temp")}
        cv = [x["itail_uA"] for x in pick(bias, k, "corner")]
        L.append(f"| {k} | {sv[3.0]['itail_uA']:.1f} / {nom['itail_uA']:.1f} / {sv[3.6]['itail_uA']:.1f} | "
                 f"{tv[-40]['itail_uA']:.1f} / {nom['itail_uA']:.1f} / {tv[125]['itail_uA']:.1f} | {min(cv):.1f} .. {max(cv):.1f} | "
                 f"{sv[3.0]['idac_nA']:.0f} / {sv[3.6]['idac_nA']:.0f} |")
    # mu table
    L += ["", "## mu (effective slope) and peak", "",
          "Temperature: mu at -40 / 125 C and the largest deviation from 25 C.", "",
          "| variant | mu nominal | mu 3.0 / 3.6 V | mu supply sensitivity | mu -40 / 125 C (worst deviation) | mu corners min..max (spread) | peak nominal (mV) | peak 3.0 / 3.6 V |",
          "|---|---|---|---|---|---|---|---|"]
    summ = {}
    mkinds = [k for k in KINDS + ["F2z"] if any(m["kind"] == k for m in maps)]
    for k in mkinds:
        nom = pick(maps, k, "nominal")[0]["fit"]
        sv = {x["vdd"]: x["fit"] for x in pick(maps, k, "supply")}
        tv = {x["temp"]: x["fit"] for x in pick(maps, k, "temp")}
        cv = [x["fit"]["effective_slope"] for x in pick(maps, k, "corner")]
        mu = nom["effective_slope"]
        sens = (sv[3.6]["effective_slope"] - sv[3.0]["effective_slope"]) / 0.6 / mu * 100
        tsens = max((tv[t]["effective_slope"] - mu) / mu * 100 for t in (-40, 125)), \
            min((tv[t]["effective_slope"] - mu) / mu * 100 for t in (-40, 125))
        tsens = tsens[0] if abs(tsens[0]) > abs(tsens[1]) else tsens[1]
        spread = (max(cv) - min(cv)) / mu * 100
        summ[k] = dict(mu=mu, supply_pct_per_V=sens, temp_pct=tsens, corner_spread_pct=spread,
                       corners=(min(cv), max(cv)), rms=max([nom["rms_residual_mV"]] + [x["fit"]["rms_residual_mV"] for x in pick(maps, k, "corner")]))
        L.append(f"| {k} | {mu:.3f} | {sv[3.0]['effective_slope']:.3f} / {sv[3.6]['effective_slope']:.3f} | {sens:+.1f} %/V | "
                 f"{tv[-40]['effective_slope']:.3f} / {tv[125]['effective_slope']:.3f} ({tsens:+.1f} %) | "
                 f"{min(cv):.3f} .. {max(cv):.3f} ({spread:.0f} %) | {nom['offset_mV']:.1f} | "
                 f"{sv[3.0]['offset_mV']:.1f} / {sv[3.6]['offset_mV']:.1f} |")
    L += ["", "Corners: MOS ss/ff/fs/sf, poly-MIM ss/ff, and ss+ss / ff+ff (MOS + poly/MIM). F2z (ideal constant",
          "current) is a bound: a real reference current needs a resistor, which varies with process unless trimmed.", "",
          "### mu at each corner", "", "| variant | " + " | ".join(f"{c}/{r}" for c, r in S.CORNERS) + " |",
          "|---|" + "---|" * len(S.CORNERS)]
    for k in mkinds:
        row = {(x["corner"], x["rc"]): x["fit"]["effective_slope"] for x in pick(maps, k, "corner")}
        L.append(f"| {k} | " + " | ".join(f"{row[c]:.3f}" for c in S.CORNERS) + " |")
    # pulse
    L += ["", "## One-shot pulse (ns)", "", "| variant | nominal | 3.0 / 3.6 V | -40 / 125 C | corners min..max |", "|---|---|---|---|---|"]
    for k in KINDS:
        nom = pick(pulse, k, "nominal")[0]["width_ns"]
        sv = {x["vdd"]: x["width_ns"] for x in pick(pulse, k, "supply")}
        tv = {x["temp"]: x["width_ns"] for x in pick(pulse, k, "temp")}
        cv = [x["width_ns"] for x in pick(pulse, k, "corner")]
        L.append(f"| {k} | {nom:.2f} | {sv[3.0]:.2f} / {sv[3.6]:.2f} | {tv[-40]:.2f} / {tv[125]:.2f} | {min(cv):.2f} .. {max(cv):.2f} |")
    st = [x for x in pulse if x["label"] == "step"]
    L += ["", "30 mV supply step during the ramp (pulse change in ps, steps 4 / 10 / 16 ns into the ramp):"]
    for k in ("base", "B3"):
        ch = []
        for at in (4.0, 10.0, 16.0):
            up = [x["width_ns"] for x in st if x["kind"] == k and x["step"] == [at, 0.03]][0]
            dn = [x["width_ns"] for x in st if x["kind"] == k and x["step"] == [at, -0.03]][0]
            ch.append((up - dn) / 2 * 1e3)
        L.append(f"- {k}: " + " / ".join(f"{c:+.0f}" for c in ch))
    L.append(f"\nLargest map fit rms: {max(v['rms'] for v in summ.values()):.2f} mV.")
    (OUT / "README.md").write_text("\n".join(L) + "\n")
    (OUT / "summary.json").write_text(json.dumps(summ, indent=1) + "\n")
    print("\n".join(L))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", default="all", choices=["calib", "bias", "pulse", "maps", "report", "all"])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cg.CLOCK_NS = S.CLOCK
    cg.TIMING.clear(); cg.TIMING.update(S.TIMING)
    calf = OUT / "calibration.json"
    if a.stage in ("calib", "all") or not calf.exists():
        cal = calibrate()
        calf.write_text(json.dumps(cal, indent=1) + "\n")
        print("calibration:", cal, flush=True)
    cal = json.loads(calf.read_text())
    write_all(cal)
    with futures.ProcessPoolExecutor(a.jobs) as pool:
        if a.stage in ("bias", "all"):
            (OUT / "bias.json").write_text(json.dumps(bias_stage(pool, cal), indent=1) + "\n")
            print("bias done", flush=True)
        if a.stage in ("pulse", "all"):
            (OUT / "pulse.json").write_text(json.dumps(pulse_stage(pool, cal), indent=1) + "\n")
            print("pulse done", flush=True)
        if a.stage in ("maps", "all"):
            (OUT / "maps.json").write_text(json.dumps(maps_stage(pool, cal), indent=1) + "\n")
    if a.stage in ("report", "all"):
        report(cal, *(json.loads((OUT / f).read_text()) for f in ("bias.json", "pulse.json", "maps.json")))


def run_f2z(jobs):
    """Ideal zero-TC constant BN current: calibrate, then maps at every condition."""
    cg.CLOCK_NS = S.CLOCK
    cg.TIMING.clear(); cg.TIMING.update(S.TIMING)
    cal = json.loads((OUT / "calibration.json").read_text())
    lo, hi = 20e-6, 400e-6
    for _ in range(30):
        cal["F2z_i"] = (lo * hi) ** 0.5
        S.netlist("F2z", 0, cal)
        v = bias_job(("F2z", cal, "typical", "typical", 3.3, 25, "cal"))["vbn"]
        lo, hi = (cal["F2z_i"], hi) if v < cal["vbn_target"] else (lo, cal["F2z_i"])
    cal["F2z_i"] = (lo * hi) ** 0.5
    S.netlist("F2z", 0, cal)
    (OUT / "calibration.json").write_text(json.dumps(cal, indent=1) + "\n")
    run = Path(tempfile.mkdtemp(prefix="maps_", dir=OUT))
    S.WORK = run / "timelines"; S.WORK.mkdir()
    S.EXE = cg.compile_timeline(run)
    for q in (0, 1):
        cg.timeline(S.EXE, S.WORK, [q << 1 | 1], mode=1, update=1, tails=S.TIMING["tails"], timer="9")
    mjobs, index = [], []
    for i, (c, r, v, t, lab) in enumerate(CONDITIONS):
        for x in S.XS:
            mjobs.append(("F2z", 0, cal, c, r, v, t, x, "9", None)); index.append(i)
    with futures.ProcessPoolExecutor(jobs) as pool:
        res = list(pool.map(S.map_job, mjobs, chunksize=2))
    shutil.rmtree(run, ignore_errors=True)
    maps = json.loads((OUT / "maps.json").read_text())
    maps = [m for m in maps if m["kind"] != "F2z"]
    for i, (c, r, v, t, lab) in enumerate(CONDITIONS):
        maps.append(dict(kind="F2z", corner=c, rc=r, vdd=v, temp=t, label=lab,
                         fit=fit([x for x, j in zip(res, index) if j == i])))
    (OUT / "maps.json").write_text(json.dumps(maps, indent=1) + "\n")
    print("F2z current", cal["F2z_i"], flush=True)


if __name__ == "__main__":
    if "--f2z" in sys.argv:
        run_f2z(11)
    else:
        main()
