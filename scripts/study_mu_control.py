#!/usr/bin/env python3
"""Revision 12 mu control: calibration and verification in SPICE (docs/AUDIT_2026-11.md §19).

Runs on the generated macro netlist (netlists/digital_gf180mcu) and, for calibration, on scratch
variants built by scripts/build_digital_system.py with parameter overrides (never committed).
The revision-11 reference is the netlist at git tag rev11-20mhz-gds.

Stages:
  cal    calibrate R_LEG_BN / R_LEG_BT (legacy bias = revision 11), R_VR (reference-mode BN =
         revision-11 BN), R_TMF (fine code 16 = revision-11 pulse), R_TH0..4 (equal fine steps)
         and L_STU (31 steering units = 0.6 of a W_TAIL leg). Prints the values to put in
         spice/common/{bias_refs_v12,fold_timer,strongarm_fs}.spice.
  bias   standalone BIAS_REFS_V12: legacy vs revision 11; reference mode across temperature,
         supply and corners; the external reference; start-up with supply ramps of 1 us and 1 ms.
  pulse  FOLD_TIMER pulse for every fine code, the coarse codes, corners, supply and temperature,
         reference mode against legacy.
  maps   closed-loop return maps (RTL timelines, 20 MHz reset timing, RNG_TRAN_MAXSTEP 0.1 ns):
         mu and peak against the coarse, fine and steering codes; supply, temperature and corners
         in both bias modes; revision-11 equality at reset.
  postlayout  ten of those maps on layout/pex/chaotic_rng_analog_pex.spice
  report results/mu_control/README.md
  python3 scripts/study_mu_control.py --stage cal|bias|pulse|maps|postlayout|report|all [--jobs N]
"""
from __future__ import annotations
import argparse
import concurrent.futures as futures
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
OUT = ROOT / "results/mu_control"
VAR = OUT / "netlists"
sys.path.insert(0, str(ROOT / "scripts"))
import build_digital_system as bds  # noqa: E402

REV11_TAG = "rev11-20mhz-gds"
TRAN_MAX = ".1n"
CORNERS = [("ss", "typical"), ("ff", "typical"), ("fs", "typical"), ("sf", "typical"),
           ("typical", "ss"), ("typical", "ff"), ("ss", "ss"), ("ff", "ff")]


# ------------------------------------------------------------------ netlists and models
def rev11_netlist() -> Path:
    p = VAR / "rev11" / "chaotic_rng_analog.spice"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        text = subprocess.run(["git", "show", f"{REV11_TAG}:./netlists/digital_gf180mcu/chaotic_rng_analog.spice"],
                              cwd=ROOT, capture_output=True, text=True, check=True).stdout
        p.write_text(text)
    return p


def variant(tag: str, params: dict) -> Path:
    """Scratch export with parameter overrides (main process only)."""
    out = VAR / tag
    bds.build(out, parameters={k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in params.items()})
    return out / "chaotic_rng_analog.spice"


def models(corner="typical", rc="typical", temp=25):
    bjt = {"ss": "bjt_ss", "ff": "bjt_ff"}.get(corner, "bjt_typical")
    return ((NET / "gf180_models.inc").read_text()
            .replace('sm141064.ngspice" typical', f'sm141064.ngspice" {corner}')
            .replace("res_typical", f"res_{rc}").replace("mimcap_typical", f"mimcap_{rc}")
            .replace("bjt_typical", bjt).replace(".temp 25", f".temp {temp}"))


def ngspice(deck_text, net, corner="typical", rc="typical", temp=25, timeout=1800):
    with tempfile.TemporaryDirectory(prefix="mu_") as d:
        d = Path(d)
        os.symlink(net, d / "chaotic_rng_analog.spice")
        (d / "gf180_models.inc").write_text(models(corner, rc, temp))
        (d / "deck.spice").write_text(deck_text)
        p = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=d, capture_output=True, text=True, timeout=timeout)
        out = p.stdout + p.stderr
    if p.returncode or re.search(r"(?i)\berror\b|singular|timestep too small", out):
        raise RuntimeError(out[-2500:])
    return {m[1]: float(m[2]) for m in re.finditer(r"MEAS (\w+) (\S+)", out) if m[2] != "failed"}


# ------------------------------------------------------------------ bias decks
def bias_deck(rev11=False, vdd=3.3, bs=0, rs=0, vext=1.2, ramp=1e-6, tstop=None, extra=""):
    """Standalone bias block, supply ramped from 0 over `ramp`; probes: a 4 um tail-current copy
    and a 1 um DAC-unit copy at 1.65 V drain, and one steering unit (W_STU/L_STU) at 0.5 V."""
    tstop = tstop or ramp + 30e-6
    inst = ("XB VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4" if rev11 else
            "XB VDD 0 BN BP BT VRP VCM VRN BS BSB RS RSB VREF_EXT VBG BIAS_REFS_V12")
    t = tstop
    unit = "W=0.5u L=4u" if rev11 else "W={W_STU} L={L_STU}"
    bg_meas = "" if rev11 else (f"meas tran vbg find v(vbg) at={t * 0.98:.4g}\n"
                                f"meas tran vsel find v(xb.vsel) at={t * 0.98:.4g}\n")
    bg_echo = "" if rev11 else "echo MEAS vbg $&vbg\necho MEAS vsel $&vsel\n"
    return f"""bias
.include gf180_models.inc
.include chaotic_rng_analog.spice
VDD VDD 0 PWL(0 0 {ramp} {vdd})
VBS BS 0 PWL(0 0 {ramp} {vdd * bs})
VBSB BSB 0 PWL(0 0 {ramp} {vdd * (1 - bs)})
VRS RS 0 PWL(0 0 {ramp} {vdd * rs})
VRSB RSB 0 PWL(0 0 {ramp} {vdd * (1 - rs)})
VREXT VREF_EXT 0 {vext}
{inst}
XPRB PRB BN 0 0 GF180_NMOS W=4u L=0.28u MULT=1
VPRB PRB 0 1.65
XPRT PRT BT 0 0 GF180_NMOS W=1u L=0.28u MULT=1
VPRT PRT 0 1.65
XPRS PRS BN 0 0 GF180_NMOS {unit} MULT=1
VPRS PRS 0 0.5
XPRL PRL BN 0 0 GF180_NMOS W={{W_TAIL}} L={{LMIN}} MULT=1
VPRL PRL 0 0.5
{extra}
.tran {min(ramp, 1e-6) / 50:.3g} {t:.4g} 0 {min(ramp / 20, 50e-9):.3g}
.control
set num_threads=1
run
{bg_meas}meas tran vbn find v(bn) at={t * 0.98:.4g}
meas tran vbt find v(bt) at={t * 0.98:.4g}
meas tran vbp find v(bp) at={t * 0.98:.4g}
meas tran vcm find v(vcm) at={t * 0.98:.4g}
meas tran itail find i(vprb) at={t * 0.98:.4g}
meas tran idac find i(vprt) at={t * 0.98:.4g}
meas tran isteer find i(vprs) at={t * 0.98:.4g}
meas tran ileg find i(vprl) at={t * 0.98:.4g}
meas tran isup avg i(vdd) from={t * 0.9:.4g} to={t * 0.98:.4g}
meas tran vbn90 find v(bn) at={t * 0.9:.4g}
{bg_echo}echo MEAS vbn $&vbn
echo MEAS vbt $&vbt
echo MEAS vbp $&vbp
echo MEAS vcm $&vcm
echo MEAS itail $&itail
echo MEAS idac $&idac
echo MEAS isteer $&isteer
echo MEAS ileg $&ileg
echo MEAS isup $&isup
echo MEAS vbn90 $&vbn90
quit
.endc
.end
"""


def bias_job(job):
    label, net, rev11, corner, rc, temp, vdd, bs, rs, vext, ramp = job
    v = ngspice(bias_deck(rev11, vdd, bs, rs, vext, ramp), net, corner, rc, temp)
    return dict(label=label, corner=corner, rc=rc, temp=temp, vdd=vdd, bias_sel=bs, ref_sel=rs, vext=vext,
                ramp_s=ramp, vbg=v.get("vbg"), vsel=v.get("vsel"), vbn=v["vbn"], vbt=v["vbt"], vbp=v["vbp"],
                vcm=v["vcm"], tail_uA=-v["itail"] * 1e6, dac_nA=-v["idac"] * 1e9, steer_unit_uA=-v["isteer"] * 1e6,
                leg_uA=-v["ileg"] * 1e6, supply_uA=-v["isup"] * 1e6,
                settled=abs(v["vbn90"] - v["vbn"]) < 1e-3)


# ------------------------------------------------------------------ pulse decks
def pulse_deck(vdd=3.3, coarse=4, fine=16, bs=0, rs=0, rev11=False, vext=1.2):
    """Bias block + FOLD_TIMER: ACT_U high from 300 to 400 ns (DC operating point first; the bias
    has settled by then in both modes, checked in the bias stage)."""
    tb = [(coarse >> k) & 1 for k in range(3)]
    fb = [(fine >> k) & 1 for k in range(5)]
    pwl = lambda on, off: f"PWL(0 0 {on - .05}n 0 {on}n {vdd} {off - .05}n {vdd} {off}n 0)"
    inv = lambda on, off: f"PWL(0 {vdd} {on - .05}n {vdd} {on}n 0 {off - .05}n 0 {off}n {vdd})"
    if rev11:
        bias = "XB VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4"
        tmr = "XT PHI_U PHI_U_B ACT_U ACT_U_B EN T0 T1 T2 TPG PHI_UG PHI_UG_B ACT_UG ACT_UG_B VCM BN VDD 0 FOLD_TIMER"
    else:
        bias = "XB VDD 0 BN BP BT VRP VCM VRN BS BSB RS RSB VREF_EXT VBG BIAS_REFS_V12"
        tmr = ("XT PHI_U PHI_U_B ACT_U ACT_U_B EN T0 T1 T2 TPG F0 F1 F2 F3 F4 PHI_UG PHI_UG_B ACT_UG ACT_UG_B "
               "VCM BN VDD 0 FOLD_TIMER")
    src = "\n".join([f"VT{k} T{k} 0 {tb[k] * vdd}" for k in range(3)] +
                    [f"VF{k} F{k} 0 {fb[k] * vdd}" for k in range(5)])
    return f"""pulse
.include gf180_models.inc
.include chaotic_rng_analog.spice
VDD VDD 0 {vdd}
VBS BS 0 {vdd * bs}
VBSB BSB 0 {vdd * (1 - bs)}
VRS RS 0 {vdd * rs}
VRSB RSB 0 {vdd * (1 - rs)}
VREXT VREF_EXT 0 {vext}
{bias}
VPU PHI_U 0 {pwl(100, 400)}
VPUB PHI_U_B 0 {inv(100, 400)}
VAU ACT_U 0 {pwl(300, 400)}
VAUB ACT_U_B 0 {inv(300, 400)}
VEN EN 0 {vdd}
{src}
VTPG TPG 0 0
{tmr}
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
meas tran ibias avg i(VDD) from=10n to=90n
echo MEAS ton $&ton
echo MEAS toff $&toff
echo MEAS ibias $&ibias
quit
.endc
.end
"""


def pulse_job(job):
    label, net, rev11, corner, rc, temp, vdd, coarse, fine, bs, rs = job
    v = ngspice(pulse_deck(vdd, coarse, fine, bs, rs, rev11), net, corner, rc, temp)
    return dict(label=label, rev11=rev11, corner=corner, rc=rc, temp=temp, vdd=vdd, coarse=coarse, fine=fine,
                bias_sel=bs, ref_sel=rs, width_ns=(v["toff"] - v["ton"]) * 1e9, supply_uA=-v["ibias"] * 1e6)


# ------------------------------------------------------------------ calibration
def secant(f, x0, x1, target, tol, n=6):
    y0, y1 = f(x0) - target, f(x1) - target
    for _ in range(n):
        if abs(y1) < tol or y1 == y0:
            break
        x0, x1, y0 = x1, x1 - y1 * (x1 - x0) / (y1 - y0), y1
        y1 = f(x1) - target
    return x1, y1 + target


def current_cal():
    """Current calibrated values from the sources (the build's .param lines)."""
    text = (NET / "chaotic_rng_analog.spice").read_text()
    names = ["R_LEG_BN", "R_LEG_BT", "R_VR", "R_TMF", "L_STU"] + [f"R_TH{i}" for i in range(5)] + \
            [f"R_TS{i}" for i in range(5)]
    out = {}
    for n in names:
        m = re.search(rf"^\.param {n}=(\S+)", text, re.M)
        out[n] = m[1]
    return out


def si(x: str) -> float:
    m = re.fullmatch(r"([\d.eE+-]+)(meg|[kmunpf]?)", x.strip("{}"), re.I)
    return float(m[1]) * {"meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "": 1}[m[2].lower()]


def calibrate(pool):
    ref = rev11_netlist()
    r11 = bias_job(("rev11", ref, True, "typical", "typical", 25, 3.3, 0, 0, 1.2, 1e-6))
    p11 = pulse_job(("rev11", ref, True, "typical", "typical", 25, 3.3, 4, 16, 0, 0))
    print("rev11:", json.dumps(r11), p11["width_ns"], flush=True)
    cal = {k: si(v) for k, v in current_cal().items()}
    log = dict(rev11_bias=r11, rev11_pulse_ns=p11["width_ns"])
    n = [0]

    def bias_with(params, bs):
        n[0] += 1
        net = variant(f"cal{n[0]}", {**cal, **params})
        return bias_job(("cal", net, False, "typical", "typical", 25, 3.3, bs, 0, 1.2, 1e-6))

    # legacy BN: BN voltage; legacy BT: DAC unit current (both = revision 11)
    cal["R_LEG_BN"], got = secant(lambda r: bias_with({"R_LEG_BN": r}, 0)["vbn"], cal["R_LEG_BN"],
                                  cal["R_LEG_BN"] * 1.01, r11["vbn"], 2e-5)
    log["legacy_vbn"] = got
    cal["R_LEG_BT"], got = secant(lambda r: bias_with({"R_LEG_BT": r}, 0)["dac_nA"], cal["R_LEG_BT"],
                                  cal["R_LEG_BT"] * 1.01, r11["dac_nA"], 0.01)
    log["legacy_dac_nA"] = got
    # reference mode: tail current = revision 11
    cal["R_VR"], got = secant(lambda r: bias_with({"R_VR": r}, 1)["tail_uA"], cal["R_VR"],
                              cal["R_VR"] * 1.01, r11["tail_uA"], 0.005)
    log["reference_tail_uA"] = got
    b = bias_with({}, 1)
    log["reference_dac_nA"] = b["dac_nA"]
    # steering unit: 31 units = 0.6 x one W_TAIL leg (both at 0.5 V drain), legacy bias
    b0 = bias_with({}, 0)
    target = 0.6 * b0["leg_uA"] / 31
    cal["L_STU"], got = secant(lambda l: bias_with({"L_STU": l}, 0)["steer_unit_uA"], cal["L_STU"],
                               cal["L_STU"] * 1.1, target, target * 2e-3)
    log["steer_unit_uA"], log["leg_uA"] = got, b0["leg_uA"]

    # fold timer: fine code 16 = revision-11 pulse; then equal steps
    def pulses(codes, params):
        n[0] += 1
        net = variant(f"cal{n[0]}", {**cal, **params})
        jobs = [("cal", net, False, "typical", "typical", 25, 3.3, 4, c, 0, 0) for c in codes]
        return [r["width_ns"] for r in pool.map(pulse_job, jobs)]

    for it in range(3):
        w = pulses([0, 1, 2, 4, 8, 16, 31], {})
        w0, w31 = w[0], w[-1]
        lsb = (w31 - w0) / 31
        steps = {i: w[[1, 2, 4, 8, 16].index(1 << i) + 1] - w0 for i in range(5)}
        print(f"it{it}: w16 {w[5]:.4f} target {p11['width_ns']:.4f} lsb {lsb * 1e3:.2f} ps steps "
              f"{ {i: round(s / lsb, 3) for i, s in steps.items()} }", flush=True)
        # ohm per ns at the operating point; target step_i = 2^i * 250 ohm
        ohm_per_ns = 250 * 31 / (w31 - w0)
        for i in range(5):
            rs, rh = cal[f"R_TS{i}"], cal[f"R_TH{i}"]
            want = 250.0 * (1 << i)
            got_ohm = steps[i] * ohm_per_ns
            # step = rs^2/(rs + rh + ron): infer ron, then solve for rh
            ron = rs * rs / got_ohm - rs - rh
            cal[f"R_TH{i}"] = rs * rs / want - rs - ron
        # R_TMF so that code 16 meets the revision-11 pulse
        cal["R_TMF"] += (p11["width_ns"] - w[5]) * ohm_per_ns
    w = pulses(list(range(32)), {})
    log["fine_widths_ns"] = w
    log["cal"] = cal
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "calibration.json").write_text(json.dumps(log, indent=1))
    print(json.dumps({k: (round(v, 1) if v > 1e-3 else v) for k, v in cal.items()}, indent=1))
    return log


# ------------------------------------------------------------------ verification stages
def bias_stage(pool):
    ref, net = rev11_netlist(), NET / "chaotic_rng_analog.spice"
    J = []
    add = lambda label, rev11, corner="typical", rc="typical", temp=25, vdd=3.3, bs=0, rs=0, vext=1.2, ramp=1e-6: \
        J.append((label, ref if rev11 else net, rev11, corner, rc, temp, vdd, bs, rs, vext, ramp))
    for rev11, bs, tag in ((True, 0, "rev11"), (False, 0, "legacy"), (False, 1, "reference")):
        for temp in (-40, 0, 25, 60, 100, 125):
            add(f"{tag}_temp", rev11, temp=temp, bs=bs)
        for vdd in (3.0, 3.6):
            add(f"{tag}_supply", rev11, vdd=vdd, bs=bs)
        for c, r in CORNERS:
            add(f"{tag}_corner", rev11, c, r, bs=bs)
    for vext in (0.6, 0.8, 1.0, 1.1, 1.2, 1.3, 1.4, 1.6):
        add("external_vext", False, bs=1, rs=1, vext=vext)
    for vdd in (3.0, 3.6):
        add("external_supply", False, vdd=vdd, bs=1, rs=1)
    # start-up: 1 us supply ramp at every corner, -40/25/125 C, 3.0/3.6 V; 1 ms ramps
    for c, r in CORNERS:
        for temp in (-40, 25, 125):
            for vdd in (3.0, 3.6):
                add("startup_fast", False, c, r, temp, vdd, bs=1)
    for c, r in (("typical", "typical"), ("ss", "ss"), ("ff", "ff"), ("fs", "typical"), ("sf", "typical")):
        add("startup_slow", False, c, r, -40 if c == "ff" else 25, 3.6 if c == "ff" else 3.0, bs=1, ramp=1e-3)
    t0 = time.time()
    res = list(pool.map(bias_job, J))
    print(f"bias: {len(J)} decks, {time.time() - t0:.0f}s", flush=True)
    return res


def pulse_stage(pool):
    ref, net = rev11_netlist(), NET / "chaotic_rng_analog.spice"
    J = []
    add = lambda label, rev11=False, corner="typical", rc="typical", temp=25, vdd=3.3, coarse=4, fine=16, bs=0: \
        J.append((label, ref if rev11 else net, rev11, corner, rc, temp, vdd, coarse, fine, bs, 0))
    for bs in (0, 1):
        for f in range(32):
            add("fine", fine=f, bs=bs)
    for c in range(8):
        add("coarse", coarse=c)
        add("coarse_rev11", True, coarse=c)
    for rev11, bs, tag in ((True, 0, "rev11"), (False, 0, "legacy"), (False, 1, "reference")):
        for corner, rc in CORNERS:
            add(f"{tag}_corner", rev11, corner, rc, bs=bs)
        for vdd in (3.0, 3.6):
            add(f"{tag}_supply", rev11, vdd=vdd, bs=bs)
        for temp in (-40, 125):
            add(f"{tag}_temp", rev11, temp=temp, bs=bs)
    for corner in ("ss", "ff"):
        for f in (0, 31):
            add("fine_corner_end", False, corner, corner, fine=f)
    t0 = time.time()
    res = list(pool.map(pulse_job, J))
    print(f"pulse: {len(J)} decks, {time.time() - t0:.0f}s", flush=True)
    return res


# Return maps: the revision-11 engine (scripts/study_slope_control.py) on the revision-12 macro.
EXE = WORK = None
XS = [-.08, -.065, -.05, -.035, -.02, -.01, -.004, .004, .01, .02, .035, .05, .065, .08]


def mu_word(fine=16, steer=None, bs=0, rs=0):
    return fine | ((steer or 0) << 5) | (int(steer is not None) << 10) | (bs << 11) | (rs << 12)


def map_specs():
    S = []
    add = lambda label, **k: S.append(dict(label=label, **k))
    add("reset")
    for f in (0, 4, 8, 12, 20, 24, 28, 31):
        add("fine", fine=f)
    for c in range(8):
        if c != 4:
            add("coarse", coarse=c)
    for s in (0, 4, 8, 12, 15, 16, 19, 23, 27, 31):
        add("steer", steer=s)
    for bs in (0, 1):
        tag = "legacy" if bs == 0 else "reference"
        if bs:
            add(tag, bs=1)
        for vdd in (3.0, 3.6):
            add(f"{tag}_supply", bs=bs, vdd=vdd)
        for temp in (-40, 125):
            add(f"{tag}_temp", bs=bs, temp=temp)
        for corner, rc in (("ss", "typical"), ("ff", "typical"), ("typical", "ss"), ("typical", "ff"),
                           ("ss", "ss"), ("ff", "ff")):
            add(f"{tag}_corner", bs=bs, corner=corner, rc=rc)
    for vext in (1.1, 1.3):
        add("external", bs=1, rs=1, vext=vext)
    for corner in ("ss", "ff"):                   # recovery range at the extreme corners (reference bias)
        for f in (0, 31):
            add("corner_fine", bs=1, corner=corner, rc=corner, fine=f)
        for s in (0, 31):
            add("corner_steer", bs=1, corner=corner, rc=corner, steer=s)
    add("extreme_low", coarse=0, fine=0, steer=0)
    add("extreme_high", coarse=7, fine=31, steer=31)
    add("steer_off")                              # second-fold baseline for the steering maps
    for sp in S:
        for k, v in dict(corner="typical", rc="typical", vdd=3.3, temp=25, coarse=4, fine=16, steer=None, bs=0, rs=0,
                         vext=1.2).items():
            sp.setdefault(k, v)
        # the first fold after INIT is never steered (RTL): steering maps use the second fold
        sp["iter1"] = sp["label"] in ("steer", "steer_off", "corner_steer", "extreme_low", "extreme_high")
        sp["timer"] = f"{1 | sp['coarse'] << 1:x}"
        sp["mu"] = f"{mu_word(sp['fine'], sp['steer'], sp['bs'], sp['rs']):x}"
    return S


def map_job(job):
    import study_slope_control as ssc
    sp, x = job
    os.environ["RNG_VREF_EXT"] = str(sp["vext"])
    q = int(x > 0)
    cg = ssc.cg
    it = 1 if sp.get("iter1") else 0
    # iteration 0 reads bank 0 and writes bank 1; iteration 1 reads bank 1 and writes bank 0
    src, dst = ("B1", "B0") if it else ("B0", "B1")
    rows = cg.timeline(EXE, WORK, [q << 1 | 1] * (it + 1), mode=1, update=1, tails=ssc.TIMING["tails"],
                       timer=sp["timer"], mu=sp["mu"], ctrim=sp.get("ctrim", "0"))
    start, stop = cg.first(rows, "GUARD", it), cg.first(rows, "COMMIT", it)
    vcm = sp["vdd"] / 2
    ic = {f"{src}P": vcm + x / 2, f"{src}N": vcm - x / 2}
    tt = lambda c: ssc.CLOCK * (c - start)
    cap = cg.first(rows, "C_CAPTURE", it)
    m = [("xsrc", f"v({src}P,{src}N)", tt(cg.first(rows, "C_EVAL", it))),
         ("lp", "v(LATCH_P)", tt(cap) - .1), ("ln", "v(LATCH_N)", tt(cap) - .1),
         ("cmdst", f"v({dst}P)+v({dst}N)", tt(stop) - .1), ("xnext", f"v({dst}P,{dst}N)", tt(stop) - .1),
         ("vbn", "v(BN)", tt(stop) - .1), ("vbg", "v(VBG)", tt(stop) - .1)]
    text = cg.deck(rows, start, stop + 1, ic, None, measures=m)
    text = re.sub(r"\.tran \.5n (\S+) 0 \S+", rf".tran .5n \1 0 {TRAN_MAX}", text)
    text = ssc.adapt(text, sp["vdd"])
    v = ngspice(text, Path(sp.get("net", NET / "chaotic_rng_analog.spice")), sp["corner"], sp["rc"], sp["temp"])
    return dict(x=x, xsrc=v["xsrc"], xnext=v["xnext"], q_rtl=q, q_circuit=int(v["lp"] > v["ln"]),
                coarse_valid=abs(v["lp"] - v["ln"]) > 0.75 * sp["vdd"], dest_cm=v["cmdst"] / 2, inject_a=0,
                vbn=v["vbn"], vbg=v["vbg"])


PEX = ROOT / "layout/pex/chaotic_rng_analog_pex.spice"


def postlayout_specs():
    """Post-layout (layout/pex/run_pex.sh) counterparts of key schematic maps."""
    keep = lambda m: (m["label"] in ("reset", "reference", "steer_off") or (m["label"] == "fine" and m["fine"] in (0, 31)) or
                      (m["label"] == "steer" and m["steer"] in (0, 31)) or
                      (m["label"] in ("legacy_corner", "reference_corner") and m["corner"] == m["rc"]))
    return [dict(sp, net=str(PEX)) for sp in map_specs() if keep(sp)]


# ------------------------------------------------------------------ coarse-offset calibration
def coarse_decision(net, corner, rc, code, vdd=3.3, temp=25):
    """One coarse comparison with a true zero input (CAL_Z on, no bank routed) and the trim DAC
    at `code` (word 28 manual trim; the RTL applies it in C_ROUTE..C_CAPTURE). Returns 1/0."""
    import study_slope_control as ssc
    cg = ssc.cg
    ctrim = f"{(1 << 10) | (code & 0x3ff):x}"
    rows = cg.timeline(EXE, WORK, [3], mode=1, update=1, tails=ssc.TIMING["tails"], timer="9", mu="10", ctrim=ctrim)
    start, cap = cg.first(rows, "GUARD"), cg.first(rows, "C_CAPTURE")
    croute = cg.first(rows, "C_ROUTE")

    def override(c, g):            # characterization only: the calibration phases' gate pattern
        if croute <= c <= cap:
            g |= (1 << 91) | (1 << 12) | (1 << 18)
            g &= ~((1 << 92) | (1 << 11) | (1 << 17))
        return g
    tt = lambda c: ssc.CLOCK * (c - start)
    m = [("lp", "v(LATCH_P)", tt(cap) - .1), ("ln", "v(LATCH_N)", tt(cap) - .1)]
    text = cg.deck(rows, start, cap + 1, {}, None, measures=m, override=override)
    text = re.sub(r"\.tran \.5n (\S+) 0 \S+", rf".tran .5n \1 0 {TRAN_MAX}", text)
    text = ssc.adapt(text, vdd)
    v = ngspice(text, Path(net), corner, rc, temp)
    return int(v["lp"] > v["ln"])


def threshold_job(job):
    """Largest code whose zero-input coarse decision is 1 (the RTL search's result)."""
    net, corner, rc = job
    lo, hi = -160, 160
    d_lo, d_hi = coarse_decision(net, corner, rc, lo), coarse_decision(net, corner, rc, hi)
    out = dict(net=Path(net).name, corner=corner, rc=rc, d_lo=d_lo, d_hi=d_hi)
    if not (d_lo == 1 and d_hi == 0):
        return dict(out, error="decision not 1 at -160 and 0 at +160 (polarity or range)")
    while hi - lo > 1:                      # invariant: d(lo) = 1, d(hi) = 0
        mid = (lo + hi) // 2
        if coarse_decision(net, corner, rc, mid):
            lo = mid
        else:
            hi = mid
    return dict(out, code=lo)


def coarsecal_stage(pool, nets):
    import study_slope_control as ssc
    jobs = [(str(n), c, r) for n in nets for c, r in (("typical", "typical"), ("ss", "ss"), ("ff", "ff"))]
    # pre-generate the timelines the bisection can visit
    codes = set()
    def visit(lo, hi):
        codes.update((lo, hi))
        if hi - lo > 1:
            mid = (lo + hi) // 2
            codes.add(mid); visit(lo, mid); visit(mid, hi)
    visit(-160, 160)
    for code in sorted(codes):
        ssc.cg.timeline(EXE, WORK, [3], mode=1, update=1, tails=ssc.TIMING["tails"], timer="9", mu="10",
                        ctrim=f"{(1 << 10) | (code & 0x3ff):x}")
    t0 = time.time()
    res = list(pool.map(threshold_job, jobs))
    print(f"coarsecal: {len(jobs)} bisections, {time.time() - t0:.0f}s", flush=True)
    return res


def maps_stage(pool, specs=None):
    import study_slope_control as ssc
    from study_post_layout import fit
    specs = specs or map_specs()
    for sp in specs:                       # timelines are cached files: generate serially
        for q in (0, 1):
            ssc.cg.timeline(EXE, WORK, [q << 1 | 1] * (2 if sp.get("iter1") else 1), mode=1, update=1,
                            tails=ssc.TIMING["tails"], timer=sp["timer"], mu=sp["mu"], ctrim=sp.get("ctrim", "0"))
    jobs = [(sp, x) for sp in specs for x in sp.get("xs", XS)]
    t0 = time.time()
    res = list(pool.map(map_job, jobs, chunksize=2))
    print(f"maps: {len(jobs)} decks, {time.time() - t0:.0f}s", flush=True)
    out = []
    at = 0
    for i, sp in enumerate(specs):
        n = len(sp.get("xs", XS))
        rows = res[at:at + n]
        at += n
        out.append(dict(sp, fit=fit(rows), coarse_invalid=sum(not r["coarse_valid"] for r in rows),
                        vbn=rows[0]["vbn"], vbg=rows[0]["vbg"],
                        points=[(r["x"], r["xsrc"], r["xnext"]) for r in rows]))
    return out


# ------------------------------------------------------------------ report
def report():
    J = lambda name: json.loads((OUT / f"{name}.json").read_text()) if (OUT / f"{name}.json").exists() else None
    cal, bias, pulse, maps = J("calibration"), J("bias"), J("pulse"), J("maps")
    L = ["# Revision 12 mu control: calibration and SPICE verification", "",
         "Generated by `scripts/study_mu_control.py` on the generated macro netlist",
         "(`netlists/digital_gf180mcu`, schematic level). Revision-11 reference: the netlist at tag",
         f"`{REV11_TAG}`, and `results/slope_control` for its return maps. Return maps: RTL timelines at the",
         "20 MHz reset timing (EVAL 8 / SETTLE 2 / PRESET 4 / UPDATE 1), maximum step 0.1 ns, fit over",
         "|x| <= 80 mV (14 points). mu = effective slope = share x slope - (1 - share); peak = fit offset.", "",
         "Controls (word 27): fine fold trim F (0..31, reset 16), steering code S (0..31, off at reset),",
         "BIAS_SEL (0 = resistor start as revision 11, 1 = reference current), REF_SEL (0 = bandgap,",
         "1 = VREF_EXT). Coarse fold trim C = word 25 bits 3:1 (reset 4).", ""]
    if cal:
        c = cal["cal"]
        L += ["## Calibration (typical, 3.3 V, 25 C)", "",
              "| item | revision 11 | revision 12 | parameter |", "|---|---|---|---|",
              f"| BN, legacy mode | {cal['rev11_bias']['vbn']:.5f} V | {cal['legacy_vbn']:.5f} V | R_LEG_BN = {c['R_LEG_BN'] / 1e3:.2f} k |",
              f"| DAC unit, legacy mode | {cal['rev11_bias']['dac_nA']:.3f} nA | {cal['legacy_dac_nA']:.3f} nA | R_LEG_BT = {c['R_LEG_BT'] / 1e3:.1f} k |",
              f"| tail probe, reference mode | {cal['rev11_bias']['tail_uA']:.2f} uA | {cal['reference_tail_uA']:.2f} uA | R_VR = {c['R_VR'] / 1e3:.1f} k |",
              f"| steering unit (31 = 0.6 W_TAIL leg) | - | {cal['steer_unit_uA']:.3f} uA (leg {cal['leg_uA']:.1f} uA) | L_STU = {c['L_STU'] * 1e6:.2f} um |",
              f"| fold pulse, coarse 4 / fine 16 | {cal['rev11_pulse_ns']:.3f} ns | {cal['fine_widths_ns'][16]:.3f} ns | R_TMF, R_TH0..4 |", "",
              "After calibration R_TH0 was split into two equal halves (layout) and R_TMF re-trimmed",
              "from 6.14 k to 6.11 k for the halves' extra parasitics; the pulse stage below is the final netlist.", ""]
    if bias:
        sel = lambda lab: [r for r in bias if r["label"] == lab]
        L += ["## Bias block (standalone, supply ramped from 0 over 1 us)", "",
              "Tail = 4 um copy of BN at 1.65 V drain (uA); DAC = 1 um copy of BT (nA).", "",
              "| condition | rev 11 tail / DAC | legacy tail / DAC | reference tail / DAC | VBG (V) |", "|---|---|---|---|---|"]
        for lab, key in (("temp", "temp"), ("supply", "vdd"), ("corner", "corner")):
            for r11, rl, rr in zip(sel(f"rev11_{lab}"), sel(f"legacy_{lab}"), sel(f"reference_{lab}")):
                cond = f"{rr['temp']} C" if key == "temp" else f"{rr['vdd']} V" if key == "vdd" else f"{rr['corner']}/{rr['rc']}"
                L.append(f"| {cond} | {r11['tail_uA']:.2f} / {r11['dac_nA']:.2f} | {rl['tail_uA']:.2f} / {rl['dac_nA']:.2f} | "
                         f"{rr['tail_uA']:.2f} / {rr['dac_nA']:.2f} | {rr['vbg']:.4f} |")
        nom = [r for r in sel("rev11_temp") if r["temp"] == 25][0]
        L += ["", "Supply sensitivity of the tail current, 3.0 to 3.6 V: " + ", ".join(
            f"{tag} {100 * (s[1]['tail_uA'] - s[0]['tail_uA']) / nom['tail_uA'] / 0.6:+.2f} %/V"
            for tag, s in (("rev 11", sel("rev11_supply")), ("legacy", sel("legacy_supply")),
                           ("reference", sel("reference_supply")), ("external", sel("external_supply")))) + ".", "",
              "External reference (REF_SEL = 1): " + ", ".join(f"{r['vext']} V -> {r['tail_uA']:.1f} uA"
                                                             for r in sel("external_vext")) + ".", ""]
        st = [r for r in bias if r["label"].startswith("startup")]
        bad = [f"{r['corner']}/{r['rc']} {r['temp']} C {r['vdd']} V" for r in st
               if not (r["settled"] and r["vbg"] and 1.15 < r["vbg"] < 1.27)]
        L += [f"Start-up (reference mode): {len(st) - len(bad)} of {len(st)} cases settle to VBG 1.15..1.27 V "
              "(every MOS/poly corner, -40 / 25 / 125 C, 3.0 / 3.6 V with a 1 us ramp; five 1 ms ramps)"
              + (f"; failing: {', '.join(bad)}" if bad else "") + ".", ""]
    if pulse:
        fine = {r["bias_sel"]: [x["width_ns"] for x in sorted([q for q in pulse if q["label"] == "fine" and q["bias_sel"] == r["bias_sel"]],
                                                            key=lambda q: q["fine"])] for r in pulse if r["label"] == "fine"}
        L += ["## Fold one-shot pulse", ""]
        for bs, w in sorted(fine.items()):
            d = np.diff(w)
            L.append(f"- Fine trim, {'legacy' if bs == 0 else 'reference'} bias: {w[0]:.3f} .. {w[-1]:.3f} ns over codes 0..31, "
                     f"code 16 = {w[16]:.3f} ns; step {d.mean() * 1e3:.1f} ps mean, {d.min() * 1e3:.1f} .. {d.max() * 1e3:.1f} ps "
                     f"(DNL {d.min() / d.mean() - 1:+.2f} .. {d.max() / d.mean() - 1:+.2f} LSB), monotonic: {bool((d > 0).all())}.")
        cr = sorted([q for q in pulse if q["label"] == "coarse"], key=lambda q: q["coarse"])
        c11 = sorted([q for q in pulse if q["label"] == "coarse_rev11"], key=lambda q: q["coarse"])
        L += ["", "| coarse code | " + " | ".join(str(q["coarse"]) for q in cr) + " |", "|---" * (len(cr) + 1) + "|",
              "| revision 11 (ns) | " + " | ".join(f"{q['width_ns']:.3f}" for q in c11) + " |",
              "| revision 12, fine 16 (ns) | " + " | ".join(f"{q['width_ns']:.3f}" for q in cr) + " |", "",
              "| condition | revision 11 | legacy | reference |", "|---|---|---|---|"]
        for lab in ("corner", "supply", "temp"):
            for a, b_, c_ in zip(*[[q for q in pulse if q["label"] == f"{t_}_{lab}"] for t_ in ("rev11", "legacy", "reference")]):
                cond = (f"{a['corner']}/{a['rc']}" if lab == "corner" else f"{a['vdd']} V" if lab == "supply" else f"{a['temp']} C")
                L.append(f"| {cond} | {a['width_ns']:.3f} | {b_['width_ns']:.3f} | {c_['width_ns']:.3f} |")
        ends = [q for q in pulse if q["label"] == "fine_corner_end"]
        L += ["", "Fine-trim range at the extreme corners: " + ", ".join(
            f"{q['corner']}/{q['rc']} code {q['fine']}: {q['width_ns']:.2f} ns" for q in ends) + ".", ""]
    if maps:
        f = lambda m: m["fit"]
        get = lambda lab: [m for m in maps if m["label"] == lab]
        L += ["## Return maps", ""]
        rs = get("reset")[0]
        ref11 = None
        p11 = ROOT / "results/slope_control/maps.json"
        if p11.exists():
            for m in json.loads(p11.read_text())["maps"]:
                if m["kind"] == "base" and m["label"] == "sweep" and m["s"] == 4:
                    ref11 = m
        if ref11:
            pts11 = {round(x, 3): xn for x, _, xn in ref11["points"]}
            dif = [abs(xn - pts11[round(x, 3)]) * 1e3 for x, _, xn in rs["points"] if round(x, 3) in pts11]
            L += [f"Reset (word 27 = 0x10, legacy bias): mu {f(rs)['effective_slope']:.4f}, peak {f(rs)['offset_mV']:.2f} mV; "
                  f"revision 11 (results/slope_control, 21 points): mu {ref11['fit']['effective_slope']:.4f}, peak "
                  f"{ref11['fit']['offset_mV']:.2f} mV; the {len(dif)} common x points differ by at most {max(dif):.3f} mV.", ""]
        row = lambda m, key: (f"| {key} | {f(m)['effective_slope']:.4f} | {f(m)['offset_mV']:.2f} | {f(m)['share']:.4f} | "
                              f"{f(m)['rms_residual_mV']:.3f} | {f(m)['coarse_errors']} |")
        hdr = ["| setting | mu | peak (mV) | share | fit rms (mV) | coarse errors |", "|---|---|---|---|---|---|"]
        fines = sorted(get("fine") + [rs], key=lambda m: m["fine"])
        L += ["### Fine trim (coarse 4)", ""] + hdr + [row(m, f"F = {m['fine']}") for m in fines]
        mu = [f(m)["effective_slope"] for m in fines]
        codes = [m["fine"] for m in fines]
        sl = np.polyfit(codes, mu, 1)[0]
        L += ["", f"About {sl:+.4f} mu per fine code (linear fit), range {min(mu):.3f} .. {max(mu):.3f}.", ""]
        coarse = sorted(get("coarse") + [rs], key=lambda m: m["coarse"])
        L += ["### Coarse trim (fine 16)", ""] + hdr + [row(m, f"C = {m['coarse']}") for m in coarse] + [""]
        steer = sorted(get("steer"), key=lambda m: m["steer"])
        so = get("steer_off")
        L += ["### Fold-current steering (coarse 4, fine 16)", "",
              "Measured on the second fold after INIT (the first fold is never steered), against the",
              "unsteered second fold.", ""] + hdr + ([row(so[0], "off (2nd fold)")] if so else []) + \
             [row(m, f"S = {m['steer']}") for m in steer]
        if steer:
            mu_s = [f(m)["effective_slope"] for m in steer]
            pk = [f(m)["offset_mV"] for m in steer]
            L += ["", f"mu {min(mu_s):.3f} .. {max(mu_s):.3f} over S = 0..31 ({np.polyfit([m['steer'] for m in steer], mu_s, 1)[0]:+.4f} per code); "
                  f"peak {min(pk):.1f} .. {max(pk):.1f} mV.", ""]
        L += ["### Bias modes: supply, temperature, corners (coarse 4, fine 16)", "",
              "| condition | legacy mu / peak | reference mu / peak |", "|---|---|---|"]
        leg = {(m["vdd"], m["temp"], m["corner"], m["rc"]): m for m in [rs] + get("legacy_supply") + get("legacy_temp") + get("legacy_corner")}
        ref = {(m["vdd"], m["temp"], m["corner"], m["rc"]): m for m in get("reference") + get("reference_supply") + get("reference_temp") + get("reference_corner")}
        for k in leg:
            if k in ref:
                L.append(f"| {k[0]} V, {k[1]} C, {k[2]}/{k[3]} | {f(leg[k])['effective_slope']:.4f} / {f(leg[k])['offset_mV']:.2f} | "
                         f"{f(ref[k])['effective_slope']:.4f} / {f(ref[k])['offset_mV']:.2f} |")
        def sens(d):
            a, b_ = d[(3.0, 25, "typical", "typical")], d[(3.6, 25, "typical", "typical")]
            n0 = d[(3.3, 25, "typical", "typical")]
            mus = [f(m)["effective_slope"] for k, m in d.items() if k[2:] != ("typical", "typical")]
            t_ = [f(m)["effective_slope"] for k, m in d.items() if k[1] != 25]
            m0 = f(n0)["effective_slope"]
            return (100 * (f(b_)["effective_slope"] - f(a)["effective_slope"]) / m0 / 0.6,
                    100 * max(abs(x - m0) for x in t_) / m0, 100 * (max(mus) - min(mus)) / m0)
        if leg and ref:
            sl_, sr_ = sens(leg), sens(ref)
            L += ["", f"Legacy: supply {sl_[0]:+.1f} %/V, temperature worst {sl_[1]:.1f} %, corner spread {sl_[2]:.0f} %. "
                  f"Reference: supply {sr_[0]:+.1f} %/V, temperature worst {sr_[1]:.1f} %, corner spread {sr_[2]:.0f} %.", ""]
        ext = get("external")
        if ext:
            L += ["External reference: " + ", ".join(f"VREF_EXT {m['vext']} V: mu {f(m)['effective_slope']:.4f}, peak {f(m)['offset_mV']:.2f} mV"
                                                   for m in ext) + ".", ""]
        rec = get("corner_fine") + get("corner_steer")
        if rec:
            L += ["### Recovery range at the extreme corners (reference bias)", "", "| corner | setting | mu | peak (mV) |", "|---|---|---|---|"]
            for m in rec:
                st_ = f"F = {m['fine']}" if m["label"] == "corner_fine" else f"S = {m['steer']}"
                L.append(f"| {m['corner']}/{m['rc']} | {st_} | {f(m)['effective_slope']:.4f} | {f(m)['offset_mV']:.2f} |")
            L.append("")
        ex = get("extreme_low") + get("extreme_high")
        if ex:
            L += ["Reachable extremes (typical, second fold): " + ", ".join(
                f"C {m['coarse']} F {m['fine']} S {m['steer']}: mu {f(m)['effective_slope']:.3f} (coarse errors {f(m)['coarse_errors']})"
                for m in ex) + ".", ""]
    post = J("postlayout")
    if post and maps:
        L += ["## Post-layout (Magic extraction, `layout/pex/run_pex.sh`)", "",
              "Devices as drawn plus node and coupling capacitance, no wire resistance.", "",
              "| map | schematic mu / peak | post-layout mu / peak | mu change |", "|---|---|---|---|"]
        key = lambda m: (m["label"], m["corner"], m["rc"], m["fine"], m["steer"], m["bs"])
        sch = {key(m): m for m in maps}
        for m in post:
            s_ = sch.get(key(m))
            if s_:
                a_, b_ = s_["fit"], m["fit"]
                lab = m["label"] + ("" if m["corner"] == "typical" else f" {m['corner']}/{m['rc']}") + \
                    (f" F={m['fine']}" if m["label"] == "fine" else "") + (f" S={m['steer']}" if m["label"] == "steer" else "")
                L.append(f"| {lab} | {a_['effective_slope']:.4f} / {a_['offset_mV']:.2f} | {b_['effective_slope']:.4f} / "
                         f"{b_['offset_mV']:.2f} | {100 * (b_['effective_slope'] / a_['effective_slope'] - 1):+.1f} % |")
        L.append("")
    cc = J("coarsecal")
    if cc:
        L += ["## Coarse-offset calibration (word 28)", "",
              "Zero-input threshold of the coarse comparison (CAL_Z on: both bank read nodes on VCM), as the",
              "largest trim-DAC code whose decision is 1 (the RTL search's result); about 0.63 mV per code",
              "(schematic: the threshold moves 8 codes for a 5 mV bank input).", "",
              "| netlist | tt | ss/ss | ff/ff |", "|---|---|---|---|"]
        for net in dict.fromkeys(c["net"] for c in cc):
            row = {c["corner"]: c.get("code", c.get("error")) for c in cc if c["net"] == net}
            L.append(f"| {net} | {row.get('typical')} | {row.get('ss')} | {row.get('ff')} |")
        L.append("")
    tr = J("trimmed")
    if tr:
        L += ["### Post-layout maps with the calibrated code", "",
              "| corner | trim | mu | peak (mV) | fit rms (mV) | coarse errors (x, mV) |", "|---|---|---|---|---|---|"]
        for m in tr:
            f_ = m["fit"]
            L.append(f"| {m['corner']} | {('code ' + str(m['code'])) if m['label'] == 'pex_trimmed' else 'off'} | "
                     f"{f_['effective_slope']:.4f} | {f_['offset_mV']:.2f} | {f_['rms_residual_mV']:.3f} | "
                     f"{f_['coarse_errors']} {f_['coarse_error_x_mV'] or ''} |")
        L.append("")
    L += ["## Not covered", "", "- Mismatch: coarse Monte Carlo in `results/mismatch` (`scripts/study_mismatch.py`);",
          "- wire resistance in the extraction;", "- closed-loop entropy at mu other than the reset value.", ""]
    (OUT / "README.md").write_text("\n".join(L))
    print(f"wrote {OUT / 'README.md'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="all")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    global EXE, WORK
    OUT.mkdir(parents=True, exist_ok=True)
    if a.stage in ("maps", "postlayout", "secondfold", "coarsecal", "coarsecal_pex", "trimmed", "all"):   # workers inherit EXE/WORK
        import study_slope_control as ssc
        ssc.cg.CLOCK_NS = ssc.CLOCK          # 50 ns (20 MHz) reset timing, as the revision-11 studies
        ssc.cg.TIMING.clear(); ssc.cg.TIMING.update(ssc.TIMING)
        WORK = OUT / "work"
        WORK.mkdir(parents=True, exist_ok=True)
        EXE = ssc.cg.compile_timeline(WORK)
    with futures.ProcessPoolExecutor(a.jobs) as pool:
        if a.stage == "cal":
            calibrate(pool)
        for name, fn in (("bias", bias_stage), ("pulse", pulse_stage), ("maps", maps_stage),
                         ("postlayout", lambda pool: maps_stage(pool, postlayout_specs()))):
            if a.stage in (name, "all"):
                (OUT / f"{name}.json").write_text(json.dumps(fn(pool), indent=1))
        if a.stage in ("coarsecal", "coarsecal_pex"):
            nets = [NET / "chaotic_rng_analog.spice"] + ([PEX] if a.stage == "coarsecal_pex" else [])
            (OUT / "coarsecal.json").write_text(json.dumps(coarsecal_stage(pool, nets), indent=1))
        if a.stage == "trimmed":           # post-layout maps with the calibrated coarse code (word 28)
            cal = {(c["net"], c["corner"]): c["code"] for c in json.loads((OUT / "coarsecal.json").read_text())}
            xs = sorted(XS + [-.002, -.001, .001, .002])
            specs = []
            for corner in ("typical", "ss", "ff"):
                base = dict(label="pex_untrimmed", corner=corner, rc=corner, vdd=3.3, temp=25, coarse=4, fine=16,
                            steer=None, bs=0, rs=0, vext=1.2, timer="9", mu="10", iter1=False, net=str(PEX), xs=xs)
                code = cal[(PEX.name, corner)]
                specs += [base, dict(base, label="pex_trimmed", ctrim=f"{(1 << 10) | (code & 0x3ff):x}", code=code)]
            (OUT / "trimmed.json").write_text(json.dumps(maps_stage(pool, specs), indent=1))
        if a.stage == "secondfold":       # re-run only the second-fold (steering) maps and merge them
            # RNG_SECONDFOLD=postlayout: only the post-layout second-fold maps (the schematic ones
            # do not depend on a layout change)
            which = os.environ.get("RNG_SECONDFOLD", "maps,postlayout").split(",")
            for name, specs in [x for x in (("maps", map_specs()), ("postlayout", postlayout_specs())) if x[0] in which]:
                todo = [sp for sp in specs if sp["iter1"]]
                new = maps_stage(pool, todo)
                old = json.loads((OUT / f"{name}.json").read_text()) if (OUT / f"{name}.json").exists() else []
                keep = [m for m in old if m["label"] not in {sp["label"] for sp in todo}]
                (OUT / f"{name}.json").write_text(json.dumps(keep + new, indent=1))
    if a.stage in ("report", "all"):
        report()


if __name__ == "__main__":
    main()
