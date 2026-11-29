#!/usr/bin/env python3
"""Tent-map slope control: SPICE comparison of the candidate techniques.

Testbench-only: every variant is a patched COPY of the GF180 schematic netlist
(netlists/digital_gf180mcu/chaotic_rng_analog.spice) written under
results/slope_control/netlists; the design netlists are not touched.

Variants (setting = value of the knob; 1.0 / 0.5 / 0 is the present design):
  base  existing 3-bit ramp-capacitor trim (word 25), codes 0..7
  A     comparator threshold V_TH = k*VDD from a 160 kOhm poly string across VDD
        (tap decoupled with 1 pF MIM); k = 0.40..0.60. A_bare: no decoupling.
  R     R_TMR scaled (a tapped section in a real design) with a series
        transmission gate; f = R/R_nominal = 0.70..1.30
  B1    current ramp: steered PMOS mirror from a poly-referenced diode
        (I = (VDD-|Vgs|)/R_B); f = I_nominal/I = 0.70..1.30
  B2    current ramp, idealised: I = (VDD-VCM)/R_B through an ideal op-amp and
        an ideal mirror (best case for B); f as B1
  C1    fold tail currents (the H and L legs used by the fold) scaled by m
  C2    fold current steered between pair A and pair B: H leg 5.5-s, L leg
        1+s units (total constant), net fold drive 4.5-2s units
C1/C2 change the shared legs, so they also change the coarse comparison
(sign-only); a real design would add fold-only legs.

Measurements:
  pulse  standalone BIAS_REFS_V4 + FOLD_TIMER: width vs setting, 32 fine steps,
         MOS / poly-MIM corners, 3.0/3.6 V, -40/125 C, a 30 mV supply step
         during the ramp, ramp slew at the threshold (kT/C jitter), static current
  maps   closed-loop return maps of the macro (RTL timelines, 50 ns clock,
         EVAL 8 / SETTLE 2 / PRESET 4 / UPDATE 1, fold one-shot trim 4):
         effective slope and peak vs setting; corners, supply, temperature at
         the nominal setting; corner recovery at the range ends; x_next shift
         for a 30 mV analogue-supply step during the fold; an R x C2 grid.
Writes results/slope_control/{pulse.json, maps.json, README.md}.
  python3 scripts/study_slope_control.py [--stage pulse|maps|report|all] [--jobs N]
"""
from __future__ import annotations
import argparse
import concurrent.futures as futures
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
OUT = ROOT / "results/slope_control"
VAR = OUT / "netlists"
sys.path.insert(0, str(ROOT / "scripts"))
import characterize_gf180 as cg  # noqa: E402
import study_fold_timer as sft  # noqa: E402
from study_post_layout import fit  # noqa: E402

BASE = (NET / "chaotic_rng_analog.spice").read_text()
CLOCK = 50.0
TIMING = dict(eval=8, settle=2, preset=4, timer="9", tails=sft.tails(0o41))
L_RTMR = 3.865e-05               # R_TMR poly length (40 kOhm, 1 um wide)
RSQ = 40e3 / L_RTMR              # ohm per metre of 1 um ppolyf_u_1k (incl. ends, approx.)
C_RAMP_T4 = 600e-15
KT = 1.380649e-23 * 298.15
SETTINGS = {
    "A": [0.40, 0.45, 0.50, 0.55, 0.60],
    "R": [0.70, 0.85, 1.00, 1.15, 1.30],
    "B1": [0.70, 0.85, 1.00, 1.15, 1.30],
    "B2": [0.70, 0.85, 1.00, 1.15, 1.30],
    "C1": [0.60, 0.80, 1.00, 1.20, 1.40],
    "C2": [-0.60, -0.30, 0.00, 0.30, 0.60],
}
NOMINAL = {"A": 0.50, "A_bare": 0.50, "R": 1.00, "B1": 1.00, "B2": 1.00, "C1": 1.00, "C2": 0.00, "base": 4}
CORNERS = [("ss", "typical"), ("ff", "typical"), ("fs", "typical"), ("sf", "typical"),
           ("typical", "ss"), ("typical", "ff"), ("ss", "ss"), ("ff", "ff")]
MAP_CORNERS = [c for c in CORNERS if c[0] not in ("fs", "sf")]
# Maximum transient step of the map decks. characterize_gf180.deck uses 0.5 ns, which
# quantises the one-shot's end of fold (a ~20 ns pulse): +/-0.04 in effective slope and
# 0.3-1 mV steps in the map at a 50 ns clock. 0.1 ns agrees with 0.05 ns within 0.004
# (results/slope_control/timestep_check.json).
TRAN_MAX = ".1n"


# ------------------------------------------------------------------ netlists
def block(text, name):
    a = text.index(f".subckt {name} ")
    b = text.index(f".ends {name}", a)
    return a, b


def patch_timer(text, lines_out, lines_in, after=None):
    a, b = block(text, "FOLD_TIMER")
    body = text[a:b]
    for pat in lines_out:
        body = re.sub(rf"^{pat}.*\n", "", body, flags=re.M)
    anchor = re.search(rf"^{after}.*\n", body, flags=re.M) if after else None
    pos = anchor.end() if anchor else body.index("\n") + 1
    body = body[:pos] + "".join(l + "\n" for l in lines_in) + body[pos:]
    return text[:a] + body + text[b:]


def poly(name, a, b, ohms):
    return f"{name} {a} {b} VSS ppolyf_u_1k r_width=1e-06 r_length={ohms / RSQ:.4e}"


def mim(name, a, b, farads):
    side = math.sqrt(farads / 2e-3)          # cap_mim_2f0: 2 fF/um^2
    return f"{name} {a} {b} cap_mim_2f0_m4m5_noshield c_width={side:.4e} c_length={side:.4e}"


def variant_text(kind, s, cal):
    t = BASE
    if kind in ("base",):
        return t
    if kind in ("A", "A_bare"):
        rs = 160e3
        t = t.replace("XMNR NM VCM CT VSS", "XMNR NM VTH CT VSS")
        lines = [poly("XRTHT", "VDD", "VTH", (1 - s) * rs), poly("XRTHB", "VTH", "VSS", s * rs)]
        if kind == "A":
            lines.append(mim("XCTH", "VTH", "VSS", 1e-12))
        return patch_timer(t, [], lines, after="XMNR")
    if kind == "R":
        r = s * cal["R_ohms"]
        return patch_timer(t, ["XRTMR_0"], [poly("XRTMR_0", "NS", "TAP", r),
                                            "XTGR TAP RAMP VDD VSS VDD VSS TG WN=4u WP=8u"], after="XMSW")
    if kind in ("B1", "B2"):
        steer = ["XMSW1 RAMP ACT_U_B NSB VDD GF180_PMOS W={4*WP_UNIT} L={LMIN} MULT={1}",
                 "XMSW2 VSS ACT_U NSB VDD GF180_PMOS W={4*WP_UNIT} L={LMIN} MULT={1}"]
        if kind == "B1":
            k = cal["B1_scale"] / s
            src = [poly("XRB", "BREF", "VSS", 313e3),
                   "XMBD BREF BREF VDD VDD GF180_PMOS W=4u L=1u MULT={1}",
                   f"XMCS NSB BREF VDD VDD GF180_PMOS W={32 * k:.4f}u L=1u MULT={{1}}"]
        else:
            src = [poly("XRB2", "VDD", "XB", cal["B2_ohms"] * s), "VSNS XB XB2 0",
                   "EOP XB2 VSS VCM VSS 1", "FOUT VDD NSB VSNS 8"]
        return patch_timer(t, ["XMSW ", "XRTMR_0"], steer + src, after="XMRST")
    if kind in ("C1", "C2"):
        h, l = (5.5 * s, 1.0 * s) if kind == "C1" else (5.5 - s, 1.0 + s)
        for leg, w in (("XMIAH", h), ("XMIBH", h), ("XMIAL", l), ("XMIBL", l)):
            t = re.sub(rf"^({leg} \S+ BN VSS VSS GF180_NMOS W=){{[^}}]*}}", rf"\g<1>{{{w:.4f}*W_TAIL}}", t, flags=re.M)
        return t
    if kind == "RC2":                         # combination: R scale f and steering s
        f, st = s
        t = variant_text("R", f, cal)
        h, l = 5.5 - st, 1.0 + st
        for leg, w in (("XMIAH", h), ("XMIBH", h), ("XMIAL", l), ("XMIBL", l)):
            t = re.sub(rf"^({leg} \S+ BN VSS VSS GF180_NMOS W=){{[^}}]*}}", rf"\g<1>{{{w:.4f}*W_TAIL}}", t, flags=re.M)
        return t
    raise ValueError(kind)


def netlist(kind, s, cal=None):
    """Path of a variant netlist; written only when cal is given (main process only)."""
    if kind == "base":
        return NET / "chaotic_rng_analog.spice"
    tag = f"{kind}_{s if not isinstance(s, (tuple, list)) else '_'.join(map(str, s))}".replace("-", "m").replace(".", "p")
    p = VAR / f"{tag}.spice"
    if cal is not None:
        VAR.mkdir(parents=True, exist_ok=True)
        p.write_text(variant_text(kind, tuple(s) if isinstance(s, list) else s, cal))
    return p


def models(corner, rc, temp):
    return ((NET / "gf180_models.inc").read_text()
            .replace('sm141064.ngspice" typical', f'sm141064.ngspice" {corner}')
            .replace("res_typical", f"res_{rc}").replace("mimcap_typical", f"mimcap_{rc}")
            .replace(".temp 25", f".temp {temp}"))


def ngspice(deck_text, net, corner="typical", rc="typical", temp=25, timeout=900):
    with tempfile.TemporaryDirectory(prefix="slope_") as d:
        d = Path(d)
        os.symlink(net, d / "chaotic_rng_analog.spice")
        (d / "gf180_models.inc").write_text(models(corner, rc, temp))
        (d / "deck.spice").write_text(deck_text)
        p = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=d, capture_output=True, text=True, timeout=timeout)
        out = p.stdout + p.stderr
    if p.returncode or re.search(r"(?i)\berror\b|singular|timestep too small", out):
        raise RuntimeError(out[-2500:])
    return {m[1]: float(m[2]) for m in re.finditer(r"MEAS (\w+) (\S+)", out) if m[2] != "failed"}


# --------------------------------------------------------------- pulse decks
def pulse_deck(kind, vdd=3.3, step=None, code=4):
    bits = [(code >> k) & 1 for k in range(3)]
    pwl = lambda on, off: f"PWL(0 0 {on - .05}n 0 {on}n {vdd} {off - .05}n {vdd} {off}n 0)"
    inv = lambda on, off: f"PWL(0 {vdd} {on - .05}n {vdd} {on}n 0 {off - .05}n 0 {off}n {vdd})"
    supply = f"VDD VDD 0 {vdd}" if step is None else \
        f"VDD VDD 0 PWL(0 {vdd} {300 + step[0]}n {vdd} {300 + step[0] + .1}n {vdd + step[1]} 500n {vdd + step[1]})"
    # comparator reference: string tap (A), bandgap-derived (B3 variants) or VCM
    thr = "v(xt.vth)" if kind.startswith("A") else ("v(xt.vbgn)" if "B3" in kind else "v(vcm)")
    return f"""slope control pulse
.include gf180_models.inc
.include chaotic_rng_analog.spice
{supply}
XB VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4
VPU PHI_U 0 {pwl(100, 400)}
VPUB PHI_U_B 0 {inv(100, 400)}
VAU ACT_U 0 {pwl(300, 400)}
VAUB ACT_U_B 0 {inv(300, 400)}
VEN TMR_EN 0 {vdd}
VT0 T0 0 {bits[0] * vdd}
VT1 T1 0 {bits[1] * vdd}
VT2 T2 0 {bits[2] * vdd}
VTPG TPG 0 0
XT PHI_U PHI_U_B ACT_U ACT_U_B TMR_EN T0 T1 T2 TPG PHI_UG PHI_UG_B ACT_UG ACT_UG_B VCM BN VDD 0 FOLD_TIMER
CL1 ACT_UG 0 30f
CL2 PHI_UG 0 30f
CL3 ACT_UG_B 0 30f
CL4 PHI_UG_B 0 30f
.tran .01n 450n 0 .01n
.control
set num_threads=1
run
meas tran ton when v(ACT_UG)={vdd / 2} rise=1
meas tran toff when v(ACT_UG)={vdd / 2} fall=1
meas tran tcross when v(xt.ramp)={thr} rise=1
let ta = tcross - 2e-10
let tb = tcross + 2e-10
meas tran va find v(xt.ramp) at=$&ta
meas tran vb find v(xt.ramp) at=$&tb
let slew = (vb - va) / 4e-10
meas tran vthr find {thr} at=$&tcross
meas tran istat avg i(VDD) from=10n to=90n
echo MEAS ton $&ton
echo MEAS toff $&toff
echo MEAS tcross $&tcross
echo MEAS slew $&slew
echo MEAS vthr $&vthr
echo MEAS istat $&istat
quit
.endc
.end
"""


def pulse_job(job):
    kind, s, cal, corner, rc, vdd, temp, step, code, label = job
    v = ngspice(pulse_deck(kind, vdd, step, code), netlist(kind, s), corner, rc, temp)
    w = (v["toff"] - v["ton"]) * 1e9 if "toff" in v and "ton" in v else None
    slew = abs(v.get("slew", float("nan")))
    c = C_RAMP_T4 if code == 4 else 360e-15 + 60e-15 * code
    jitter_ps = math.sqrt(KT / c) / slew * 1e12 if slew and slew == slew else None
    return dict(kind=kind, setting=s, corner=corner, rc=rc, vdd=vdd, temp=temp, step=step, code=code, label=label,
                width_ns=w, slew_V_per_ns=slew * 1e-9 if slew == slew else None, vthr=v.get("vthr"),
                istat_uA=-v["istat"] * 1e6 if "istat" in v else None, ktc_jitter_ps=jitter_ps)


def calibrate(jobs):
    """Pick R, B1, B2 nominal values so their f=1 pulse equals the baseline trim-4 pulse."""
    cal = dict(R_ohms=40e3, B1_scale=1.0, B2_ohms=222e3)
    target = pulse_job(("base", 4, cal, "typical", "typical", 3.3, 25, None, 4, "cal"))["width_ns"]
    td = 3.0
    for _ in range(3):
        for k in ("R", "B1", "B2"):
            netlist(k, 1.0, cal)
        r = {k: pulse_job((k, 1.0, cal, "typical", "typical", 3.3, 25, None, 4, "cal"))["width_ns"] for k in ("R", "B1", "B2")}
        scale = {k: (target - td) / (r[k] - td) for k in r}
        cal["R_ohms"] *= scale["R"]
        cal["B1_scale"] /= scale["B1"]
        cal["B2_ohms"] *= scale["B2"]
    cal["target_ns"] = target
    for k in ("R", "B1", "B2"):
        netlist(k, 1.0, cal)
    cal["widths_after"] = {k: pulse_job((k, 1.0, cal, "typical", "typical", 3.3, 25, None, 4, "cal"))["width_ns"]
                           for k in ("R", "B1", "B2")}
    return cal


def pulse_stage(pool, cal):
    jobs = []
    add = lambda kind, s, corner="typical", rc="typical", vdd=3.3, temp=25, step=None, code=4, label="": \
        jobs.append((kind, s, cal, corner, rc, vdd, temp, step, code, label))
    for code in range(8):
        add("base", code, code=code, label="sweep")
    sweeps = {"A": np.linspace(.36, .64, 15), "R": np.linspace(.6, 1.4, 17), "B1": np.linspace(.6, 1.4, 17),
              "B2": np.linspace(.6, 1.4, 17)}
    for k, vals in sweeps.items():
        for s in vals:
            add(k, round(float(s), 4), label="sweep")
    # 32 fine steps spanning about +11 % of the pulse (one coarse capacitor step is ~9 %)
    for n in range(32):
        add("R", round(0.90 + n * 0.10 / 31, 5), label="fine")
        add("A", round(0.50 + n * 0.037 / 31, 5), label="fine")
        add("B1", round(1.0 + n * 0.11 / 31, 5), label="fine")
    for kind in ("base", "A", "A_bare", "R", "B1", "B2"):
        s = NOMINAL[kind]
        for corner, rc in CORNERS:
            add(kind, s, corner, rc, label="corner")
        for vdd in (3.0, 3.6):
            add(kind, s, vdd=vdd, label="supply")
        for temp in (-40, 125):
            add(kind, s, temp=temp, label="temp")
        for at in (4.0, 10.0, 16.0):
            for dv in (-0.03, 0.03):
                add(kind, s, step=(at, dv), label="step")
        add(kind, s, label="nominal")
    for kind in ("A", "R", "B1", "B2"):               # range ends at the extreme corners
        lo, hi = SETTINGS[kind][0], SETTINGS[kind][-1]
        for corner, rc in (("ss", "ss"), ("ff", "ff")):
            add(kind, lo, corner, rc, label="corner_end")
            add(kind, hi, corner, rc, label="corner_end")
    for corner, rc in (("ss", "ss"), ("ff", "ff")):
        add("base", 0, corner, rc, code=0, label="corner_end")
        add("base", 7, corner, rc, code=7, label="corner_end")
    for j in {(j[0], j[1]) for j in jobs}:           # write each netlist once, before the pool reads it
        netlist(j[0], j[1], cal)
    t0 = time.time()
    res = list(pool.map(pulse_job, jobs))
    print(f"pulse: {len(jobs)} decks, {time.time() - t0:.0f}s", flush=True)
    return res


# ------------------------------------------------------------------ maps
EXE = WORK = None


def adapt(text, vdd, step_at=None, step_dv=0.0):
    if vdd != 3.3:
        text = re.sub(r"(?<=n )3\.3(?=[ )])", f"{vdd:g}", text)
        text = text.replace("VDD VDD 0 3.3", f"VDD VDD 0 {vdd}")
    if step_at is not None:
        end = re.findall(r"\.tran \S+ (\S+)n", text)[0]
        text = text.replace(f"VDD VDD 0 {vdd if vdd != 3.3 else 3.3}",
                            f"VDD VDD 0 PWL(0 {vdd} {step_at:.3f}n {vdd} {step_at + .1:.3f}n {vdd + step_dv} {end}n {vdd + step_dv})")
    return text


def map_job(job):
    kind, s, cal, corner, rc, vdd, temp, x, timer, step = job
    net = netlist(kind, s)
    q = int(x > 0)
    rows = cg.timeline(EXE, WORK, [q << 1 | 1], mode=1, update=1, tails=TIMING["tails"], timer=timer)
    start, stop = cg.first(rows, "GUARD"), cg.first(rows, "COMMIT")
    vcm = vdd / 2
    ic = {"B0P": vcm + x / 2, "B0N": vcm - x / 2}
    t = lambda c: CLOCK * (c - start)
    cap = cg.first(rows, "C_CAPTURE")
    m = [("xsrc", "v(B0P,B0N)", t(cg.first(rows, "C_EVAL"))),
         ("lp", "v(LATCH_P)", t(cap) - .1), ("ln", "v(LATCH_N)", t(cap) - .1),
         ("cmdst", "v(B1P)+v(B1N)", t(stop) - .1), ("xnext", "v(B1P,B1N)", t(stop) - .1)]
    text = cg.deck(rows, start, stop + 1, ic, None, measures=m)
    text = re.sub(r"\.tran \.5n (\S+) 0 \.5n", rf".tran .5n \1 0 {TRAN_MAX}", text)
    step_at = t(cg.first(rows, "UPDATE")) + step[0] if step else None
    text = adapt(text, vdd, step_at, step[1] if step else 0.0)
    v = ngspice(text, net, corner, rc, temp)
    return dict(x=x, xsrc=v["xsrc"], xnext=v["xnext"], q_rtl=q, q_circuit=int(v["lp"] > v["ln"]),
                coarse_valid=abs(v["lp"] - v["ln"]) > 0.75 * vdd, dest_cm=v["cmdst"] / 2, inject_a=0)


# the fit window only (|xsrc| <= 80 mV): +/-10..80 mV and +/-2, 4 mV
XS = sorted([x for x in (round(-0.08 + 0.01 * i, 3) for i in range(17)) if x != 0] + [-.004, -.002, .002, .004])


def map_specs():
    specs = []
    for code in range(8):
        specs.append(dict(kind="base", s=code, timer=f"{1 | code << 1:x}", label="sweep"))
    for kind, vals in SETTINGS.items():
        for s in vals:
            specs.append(dict(kind=kind, s=s, label="sweep"))
    for kind in ("base", "A", "R", "B1", "B2"):
        for corner, rc in MAP_CORNERS:
            specs.append(dict(kind=kind, s=NOMINAL[kind], corner=corner, rc=rc, label="corner"))
        for vdd in (3.0, 3.6):
            specs.append(dict(kind=kind, s=NOMINAL[kind], vdd=vdd, label="supply"))
        for temp in (-40, 125):
            specs.append(dict(kind=kind, s=NOMINAL[kind], temp=temp, label="temp"))
    for kind in ("C1", "C2"):
        for vdd in (3.0, 3.6):
            specs.append(dict(kind=kind, s=SETTINGS[kind][1], vdd=vdd, label="supply_off_nominal"))
    for kind in ("A", "R", "B1", "B2", "C1", "C2"):    # can the range pull the extreme corners back?
        for corner in ("ss", "ff"):
            for s in (SETTINGS[kind][0], SETTINGS[kind][-1]):
                specs.append(dict(kind=kind, s=s, corner=corner, rc=corner, label="corner_end"))
    for corner in ("ss", "ff"):
        specs.append(dict(kind="base", s=0, timer="1", corner=corner, rc=corner, label="corner_end"))
        specs.append(dict(kind="base", s=7, timer="f", corner=corner, rc=corner, label="corner_end"))
    for f in (0.85, 1.0, 1.15):
        for st in (-0.4, 0.0, 0.4):
            specs.append(dict(kind="RC2", s=(f, st), label="grid"))
    for sp in specs:
        sp.setdefault("corner", "typical"); sp.setdefault("rc", "typical")
        sp.setdefault("vdd", 3.3); sp.setdefault("temp", 25); sp.setdefault("timer", "9")
    return specs


def maps_stage(pool, cal):
    global EXE, WORK
    specs = map_specs()
    timers = sorted({sp["timer"] for sp in specs})
    for timer in timers:                        # timelines are cached files: generate serially
        for q in (0, 1):
            cg.timeline(EXE, WORK, [q << 1 | 1], mode=1, update=1, tails=TIMING["tails"], timer=timer)
    for sp in specs:                            # write each netlist once, before the pool reads it
        netlist(sp["kind"], sp["s"], cal)
    for kind in ("A", "A_bare", "R", "B1", "B2"):
        netlist(kind, NOMINAL[kind], cal)
    jobs, index = [], []
    for i, sp in enumerate(specs):
        for x in XS:
            jobs.append((sp["kind"], sp["s"], cal, sp["corner"], sp["rc"], sp["vdd"], sp["temp"], x, sp["timer"], None))
            index.append(i)
    # supply step (+/-30 mV, 8 ns into UPDATE) during the fold, analogue supply only
    step_specs = []
    for kind in ("base", "A", "A_bare", "R", "B1", "B2"):
        for dv in (0.0, 0.03):
            for x in (-0.05, -0.02, 0.02, 0.05):
                step_specs.append((kind, dv, x))
                jobs.append((kind, NOMINAL[kind], cal, "typical", "typical", 3.3, 25, x, "9", (8.0, dv) if dv else None))
                index.append(-1)
    t0 = time.time()
    res = list(pool.map(map_job, jobs, chunksize=4))
    print(f"maps: {len(jobs)} decks, {time.time() - t0:.0f}s", flush=True)
    out = []
    for i, sp in enumerate(specs):
        rows = [r for r, j in zip(res, index) if j == i]
        f_ = fit(rows)
        out.append(dict(**{k: v for k, v in sp.items()}, fit=f_, coarse_invalid=sum(not r["coarse_valid"] for r in rows),
                        points=[(r["x"], r["xsrc"], r["xnext"]) for r in rows]))
    steps = [dict(kind=k, dv=dv, x=x, xnext=r["xnext"]) for (k, dv, x), r in
             zip(step_specs, [r for r, j in zip(res, index) if j == -1])]
    return dict(maps=out, steps=steps)


# ------------------------------------------------------------------ report
def report(cal, pulse, maps):
    L = ["# Tent-map slope control: SPICE comparison", "",
         "Generated by `scripts/study_slope_control.py`. Testbench copies of the GF180 schematic netlist; the",
         "design is unchanged. Closed-loop maps: RTL timelines at 50 ns (reset timing words), fit over",
         "|x| <= 80 mV; effective slope = share*slope - (1-share); peak = fitted offset.", "",
         f"Nominal settings reproduce the present trim-4 pulse ({cal['target_ns']:.2f} ns): "
         + ", ".join(f"{k} {v:.2f} ns" for k, v in cal["widths_after"].items()) + ".", ""]
    P = [p for p in pulse if p["width_ns"] is not None]
    M = maps["maps"]

    def mp(kind, label="sweep", **kw):
        return [m for m in M if m["kind"] == kind and m["label"] == label and all(m.get(k) == v for k, v in kw.items())]

    # 1. controllability from the typical sweeps
    L += ["## 1. Controllability (typical corner)", "",
          "| technique | setting range | effective slope range | peak range (mV) | d peak / d slope (mV) | slope vs setting | coarse errors | max fit rms (mV) |",
          "|---|---|---|---|---|---|---|---|"]
    summary = {}
    for kind in ("base", "A", "R", "B1", "B2", "C1", "C2"):
        rows = sorted(mp(kind), key=lambda m: m["s"])
        s = np.array([m["s"] for m in rows], float)
        es = np.array([m["fit"]["effective_slope"] for m in rows])
        pk = np.array([m["fit"]["offset_mV"] for m in rows])
        mono = bool(np.all(np.diff(es) > 0) or np.all(np.diff(es) < 0))
        coupling = float(np.polyfit(es, pk, 1)[0])
        # nonlinearity: ratio of largest to smallest local slope step over the range
        d = np.abs(np.diff(es))
        nl = float(d.max() / d.min()) if d.min() > 0 else float("inf")
        errs = sum(m["fit"]["coarse_errors"] for m in rows)
        summary[kind] = dict(range=(float(es.min()), float(es.max())), coupling=coupling, monotonic=mono,
                             step_ratio=nl, s=s.tolist(), es=es.tolist(), peak=pk.tolist())
        rmsmax = max(m["fit"]["rms_residual_mV"] for m in rows)
        L.append(f"| {kind} | {s.min():g} .. {s.max():g} | {es.min():.3f} .. {es.max():.3f} | {pk.min():.1f} .. {pk.max():.1f} | "
                 f"{coupling:+.0f} | {'monotonic' if mono else 'NOT monotonic'}, largest/smallest step {nl:.1f} | {errs} | {rmsmax:.2f} |")
    # fine steps from the pulse
    L += ["", "### Fine steps (32 steps spanning about +11 % of the pulse; one capacitor step is about 9 %)", "",
          "| technique | pulse step min / mean / max (ps) | monotonic | slope per step (from the map sensitivity) |",
          "|---|---|---|---|"]
    base_rows = sorted(mp("base"), key=lambda m: m["s"])
    bw = {p["code"]: p["width_ns"] for p in P if p["kind"] == "base" and p["label"] == "sweep"}
    dslope_dt = float(np.polyfit([bw[m["s"]] for m in base_rows], [m["fit"]["effective_slope"] for m in base_rows], 1)[0])
    for kind in ("R", "A", "B1"):
        w = [p["width_ns"] for p in sorted((p for p in P if p["kind"] == kind and p["label"] == "fine"), key=lambda p: p["setting"])]
        d = np.diff(w) * 1e3
        L.append(f"| {kind} | {d.min():.1f} / {d.mean():.1f} / {d.max():.1f} | {'yes' if np.all(d > 0) else 'NO'} | "
                 f"{abs(d.mean()) * 1e-3 * dslope_dt:.4f} |")
    L += ["", f"(Map sensitivity from the capacitor-trim sweep: {dslope_dt:.3f} effective slope per ns of pulse.)", ""]

    # 2. robustness at the nominal setting
    L += ["## 2. Robustness at the nominal setting", "",
          "Pulse width (ns) and effective slope across corners, supply and temperature. C1/C2 at their nominal",
          "settings are the present design (`base`).", "",
          "| technique | pulse: corners min..max | pulse 3.0 / 3.6 V | pulse -40 / 125 C | slope: corners min..max | slope 3.0 / 3.6 V | slope -40 / 125 C |",
          "|---|---|---|---|---|---|---|"]
    robust = {}
    for kind in ("base", "A", "A_bare", "R", "B1", "B2"):
        pc = [p["width_ns"] for p in P if p["kind"] == kind and p["label"] == "corner"]
        ps = {p["vdd"]: p["width_ns"] for p in P if p["kind"] == kind and p["label"] == "supply"}
        pt = {p["temp"]: p["width_ns"] for p in P if p["kind"] == kind and p["label"] == "temp"}
        mc = [m["fit"]["effective_slope"] for m in mp(kind, "corner")]
        ms = {m["vdd"]: m["fit"]["effective_slope"] for m in mp(kind, "supply")}
        mt = {m["temp"]: m["fit"]["effective_slope"] for m in mp(kind, "temp")}
        robust[kind] = dict(pulse_corner=(min(pc), max(pc)), slope_corner=(min(mc), max(mc)) if mc else None,
                            slope_supply=ms, slope_temp=mt, pulse_supply=ps)
        fmt = lambda d, a, b: f"{d[a]:.3f} / {d[b]:.3f}" if a in d and b in d else "—"
        L.append(f"| {kind} | {min(pc):.2f} .. {max(pc):.2f} | {fmt(ps, 3.0, 3.6)} | {fmt(pt, -40, 125)} | "
                 + (f"{min(mc):.3f} .. {max(mc):.3f}" if mc else "—") + f" | {fmt(ms, 3.0, 3.6)} | {fmt(mt, -40, 125)} |")
    # supply sensitivity in %/V
    L += ["", "| technique | pulse supply sensitivity (%/V) | slope supply sensitivity (%/V) |", "|---|---|---|"]
    nomw = {p["kind"]: p["width_ns"] for p in P if p["label"] == "nominal"}
    nomslope = {m["kind"]: m["fit"]["effective_slope"] for m in M if m["label"] == "sweep" and m["s"] == NOMINAL[m["kind"]]}
    for kind in ("base", "A", "A_bare", "R", "B1", "B2"):
        r = robust[kind]
        pss = (r["pulse_supply"][3.6] - r["pulse_supply"][3.0]) / 0.6 / nomw[kind] * 100
        ms = r["slope_supply"]
        sss = (ms[3.6] - ms[3.0]) / 0.6 / nomslope.get(kind, nomslope["base"]) * 100 if ms else float("nan")
        L.append(f"| {kind} | {pss:+.2f} | " + (f"{sss:+.2f}" if ms else "—") + " |")
    for kind in ("C1", "C2"):
        ms = {m["vdd"]: m["fit"]["effective_slope"] for m in mp(kind, "supply_off_nominal")}
        sw = {m["s"]: m["fit"]["effective_slope"] for m in mp(kind)}
        ref = sw[SETTINGS[kind][1]]
        L.append(f"| {kind} (setting {SETTINGS[kind][1]:g}) | — | {(ms[3.6] - ms[3.0]) / 0.6 / ref * 100:+.2f} |")

    # supply step
    L += ["", "### 30 mV analogue-supply step", "",
          "Pulse change for a +/-30 mV step 4 / 10 / 16 ns into the ramp, and the x_next shift (mV) when a",
          "+30 mV step lands 8 ns into the fold (mean |shift| over x = +/-20, +/-50 mV). The pulse test uses a 10 ps",
          "step; the map shift has a numerical floor of about 0.3 mV at |x| = 50 mV (0.1 ns step: 0.1 ns of fold",
          "time is 0.006 in slope), so only differences well above that are meaningful.", "",
          "| technique | pulse change, ps per 30 mV (4 / 10 / 16 ns) | x_next shift (mV) |", "|---|---|---|"]
    for kind in ("base", "A", "A_bare", "R", "B1", "B2"):
        ch = []
        for at in (4.0, 10.0, 16.0):
            up = [p["width_ns"] for p in P if p["kind"] == kind and p["label"] == "step" and p["step"] == [at, 0.03]]
            dn = [p["width_ns"] for p in P if p["kind"] == kind and p["label"] == "step" and p["step"] == [at, -0.03]]
            ch.append((up[0] - dn[0]) / 2 * 1e3 if up and dn else float("nan"))
        st = maps["steps"]
        sh = [abs(a["xnext"] - b["xnext"]) * 1e3 for a in st for b in st
              if a["kind"] == b["kind"] == kind and a["x"] == b["x"] and a["dv"] == 0.03 and b["dv"] == 0.0]
        L.append(f"| {kind} | {' / '.join(f'{c:+.0f}' for c in ch)} | {np.mean(sh):.3f} |")

    # corner recovery
    L += ["", "## 3. Corner recovery", "",
          "Effective slope at the ss MOS + ss poly/MIM corner (steepest map) and at ff + ff (flattest), at the",
          "nominal setting and at the range end that moves it towards the typical nominal slope. A technique can",
          "re-centre a part only if its range brackets the nominal slope at both corners.", "",
          "| technique | nominal (typical) | ss+ss: nominal / best end | ff+ff: nominal / best end | can re-centre |",
          "|---|---|---|---|---|"]
    for kind in ("base", "A", "R", "B1", "B2", "C1", "C2"):
        nk = "base" if kind in ("C1", "C2") else kind
        nom = nomslope.get(kind, nomslope["base"])
        c_ss = [m["fit"]["effective_slope"] for m in mp(nk, "corner", corner="ss", rc="ss")]
        c_ff = [m["fit"]["effective_slope"] for m in mp(nk, "corner", corner="ff", rc="ff")]
        e_ss = [m["fit"]["effective_slope"] for m in mp(kind, "corner_end", corner="ss", rc="ss")]
        e_ff = [m["fit"]["effective_slope"] for m in mp(kind, "corner_end", corner="ff", rc="ff")]
        lo_ss, hi_ff = min(e_ss), max(e_ff)       # the range end that moves each corner towards nominal
        ok = lo_ss <= nom <= c_ss[0] and c_ff[0] <= nom <= hi_ff
        L.append(f"| {kind} | {nom:.3f} | {c_ss[0]:.3f} / {lo_ss:.3f} | {c_ff[0]:.3f} / {hi_ff:.3f} | {'yes' if ok else 'no'} |")

    # jitter and cost
    L += ["", "## 4. Jitter and static current", "",
          "kT/C jitter of the ramp at the threshold crossing (sqrt(kT/C_RAMP) / slew, 600 fF); comparator noise",
          "adds to it. Static current: average supply current of the bias block plus the one-shot outside the",
          "fold, against `base`.", "",
          "| technique | ramp slew at threshold (V/ns) | kT/C jitter (ps) | static current change (uA) |", "|---|---|---|---|"]
    nomp = {p["kind"]: p for p in P if p["label"] == "nominal"}
    for kind in ("base", "A", "A_bare", "R", "B1", "B2"):
        p = nomp[kind]
        L.append(f"| {kind} | {p['slew_V_per_ns']:.3f} | {p['ktc_jitter_ps']:.2f} | {p['istat_uA'] - nomp['base']['istat_uA']:+.1f} |")

    # combination grid
    L += ["", "## 5. Combination: R (fold time) x C2 (fold-current steering)", "",
          "| R scale f | steering s | effective slope | peak (mV) |", "|---|---|---|---|"]
    grid = sorted(mp("RC2", "grid"), key=lambda m: (m["s"][0], m["s"][1]))
    for m in grid:
        L.append(f"| {m['s'][0]:g} | {m['s'][1]:+g} | {m['fit']['effective_slope']:.3f} | {m['fit']['offset_mV']:.1f} |")
    if len(grid) == 9:
        es = np.array([m["fit"]["effective_slope"] for m in grid]); pk = np.array([m["fit"]["offset_mV"] for m in grid])
        f_ = np.array([m["s"][0] for m in grid]); st = np.array([m["s"][1] for m in grid])
        A = np.c_[np.ones(9), f_ - 1, st]
        cs, *_ = np.linalg.lstsq(A, es, rcond=None); cp, *_ = np.linalg.lstsq(A, pk, rcond=None)
        # hold the slope: d_s = -(cs1/cs2) d_f, within |d_f| <= 0.15 and |d_s| <= 0.4 (the grid)
        k = -cs[1] / cs[2]
        dfmax = min(0.15, 0.4 / abs(k)) if k else 0.15
        dpk = cp[1] + cp[2] * k
        L += ["", f"Linear fit over the grid: slope = {cs[0]:.3f} {cs[1]:+.3f}(f-1) {cs[2]:+.3f}s; "
              f"peak = {cp[0]:.1f} {cp[1]:+.1f}(f-1) {cp[2]:+.1f}s mV.",
              f"Holding the slope (s moves {k:+.3f} per unit f), the peak moves {dpk:+.1f} mV per unit f: "
              f"about +/-{abs(dpk) * dfmax:.1f} mV within the grid (f = 1 +/- {dfmax:.2f}, s within +/-0.4). "
              "With one knob alone, slope and peak are tied (section 1, d peak / d slope)."]
    (OUT / "README.md").write_text("\n".join(L) + "\n")
    (OUT / "summary.json").write_text(json.dumps(dict(controllability=summary, robustness=robust), indent=1, default=str) + "\n")
    print("\n".join(L))


def main():
    global EXE, WORK
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", default="all", choices=["pulse", "maps", "report", "all"])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cg.CLOCK_NS = CLOCK
    cg.TIMING.clear(); cg.TIMING.update(TIMING)
    calf = OUT / "calibration.json"
    if a.stage in ("pulse", "all") or not calf.exists():
        cal = calibrate(None)
        calf.write_text(json.dumps(cal, indent=1) + "\n")
        print("calibration:", cal, flush=True)
    cal = json.loads(calf.read_text())
    if a.stage in ("pulse", "all"):
        with futures.ProcessPoolExecutor(a.jobs) as pool:
            (OUT / "pulse.json").write_text(json.dumps(pulse_stage(pool, cal), indent=1) + "\n")
    if a.stage in ("maps", "all"):
        run = Path(tempfile.mkdtemp(prefix="maps_", dir=OUT))
        WORK = run / "timelines"; WORK.mkdir()
        EXE = cg.compile_timeline(run)
        with futures.ProcessPoolExecutor(a.jobs) as pool:
            (OUT / "maps.json").write_text(json.dumps(maps_stage(pool, cal), indent=1) + "\n")
        shutil.rmtree(run, ignore_errors=True)
    if a.stage in ("report", "all"):
        report(cal, json.loads((OUT / "pulse.json").read_text()), json.loads((OUT / "maps.json").read_text()))


if __name__ == "__main__":
    main()
