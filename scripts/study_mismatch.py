#!/usr/bin/env python3
"""Coarse Monte Carlo of the revision-12 macro: device mismatch only (typical corner, 25 C, 3.3 V,
schematic netlist), to find blatant matching problems. Not a yield analysis.

Mismatch model:
- MOS: the PDK's own per-instance draw (sm141064.ngspice: delvto and mulu0 from par_vth/par_k over
  sqrt(area)), switched on with sw_stat_mismatch=1. The GF180 wrappers pass par = MULT, so a
  multi-unit device gets the area of all its units (one draw for the whole device; the PDK sizes it
  for a single unit otherwise, which overstates e.g. the 1024-unit DAC reference diode 32 times).
- Vertical PNP: the PDK's mismatch on the saturation current.
- Poly resistors: the PDK sets mis_r = 0, so this study injects sigma(R)/R = A_R / sqrt(W L) per
  segment with an assumed A_R = 1.5 %.um (typical of high-resistance poly; replace with foundry
  data when available).
- MIM capacitors: no mismatch (none in the PDK; large plates, small effect).

Tests, each over independent dies (seeds):
  bias      reference and legacy bias: VBG, tail and DAC-unit currents          (N_BIAS)
  units     steering-DAC unit groups (DC): binary weights, worst step, monotonicity (N_UNITS)
  fine      fold one-shot fine trim: bit weights, worst step (DNL), monotonicity (N_FINE)
  coarse    coarse comparator: raw offset (DAC off, bisection on the bank input) and the
            word-28 calibration code (CAL_Z zero input, bisection on the code)  (N_COARSE)
  maps      return map at reset: mu, peak, per-branch slopes (skew) and the jump at the apex
            (the fold's own offset, which the coarse trim does not remove)       (N_MAPS)
  python3 scripts/study_mismatch.py --stage bias|units|fine|coarse|maps|report|all [--jobs N]
Writes results/mismatch/{<stage>.json, README.md}.
"""
from __future__ import annotations
import argparse
import concurrent.futures as futures
import json
import math
import os
from pathlib import Path
import re
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import study_mu_control as s  # noqa: E402

OUT = ROOT / "results/mismatch"
NETS = OUT / "netlists"
A_R = 0.015          # poly resistor matching, sigma(R)/R = A_R / sqrt(W L [um2]) (assumption)
N_BIAS, N_UNITS, N_FINE, N_COARSE, N_MAPS = 200, 200, 60, 40, 30
MV_PER_CODE = 0.63   # coarse comparison, schematic (results/mu_control: 8 codes for 5 mV)


def mc_base() -> str:
    t = (s.NET / "chaotic_rng_analog.spice").read_text()
    t, n = re.subn(r"(XM D G S B [np]fet_03v3 w=\{W\} l=\{L\} nf=1 m=\{MULT\})", r"\1 par={MULT}", t)
    assert n == 2, n

    def res(m):
        w, l = float(m[1]), float(m[2])
        sig = A_R / math.sqrt(w * 1e6 * l * 1e6)
        return f"r_width={m[1]} r_length={{{m[2]}*(1+agauss(0,{sig:.5g},1))}}"
    t, n = re.subn(r"r_width=(\S+) r_length=(\S+)", res, t)
    assert n >= 40, n
    # measurement probes without mismatch: copies of the wrappers with an enormous matching area
    for k in ("N", "P"):
        body = re.search(rf"\.subckt GF180_{k}MOS .*?\.ends GF180_{k}MOS", t, re.S)[0]
        t += "\n" + body.replace(f"GF180_{k}MOS", f"GF180_{k}MOS_IDEAL").replace("par={MULT}", "par=1e9") + "\n"
    return t


def die(seed: int) -> Path:
    """Netlist of one die: mismatch on, its own seed (main process only)."""
    p = NETS / f"die{seed}.spice"
    if not p.exists():
        NETS.mkdir(parents=True, exist_ok=True)
        p.write_text(f"* Monte Carlo die {seed}\n.options seed={seed}\n.param sw_stat_mismatch=1\n" + BASE)
    return p


BASE = None


# ------------------------------------------------------------------ bias
def bias_job(seed):
    net = die_path(seed)
    out = dict(seed=seed)
    for bs, tag in ((1, "ref"), (0, "legacy")):
        deck = s.bias_deck(False, 3.3, bs, 0, 1.2, 1e-6)
        for pr in ("XPRB", "XPRT", "XPRS", "XPRL"):      # probes: no mismatch of their own
            deck = re.sub(rf"^({pr} \S+ \S+ 0 0 GF180_NMOS)\b", r"\1_IDEAL", deck, flags=re.M)
        v = s.ngspice(deck, net)
        out.update({f"{tag}_vbg": v.get("vbg"), f"{tag}_tail_uA": -v["itail"] * 1e6, f"{tag}_dac_nA": -v["idac"] * 1e9,
                    f"{tag}_settled": abs(v["vbn90"] - v["vbn"]) < 1e-3})
    return out


def die_path(seed):
    return NETS / f"{DIE_PREFIX}die{seed}.spice"


DIE_PREFIX = ""


def ota4_dies(n):
    """Dies with the bandgap amplifier's (OTA_P) devices at four times the area (MULT = 4): stage bias_ota4."""
    global DIE_PREFIX
    DIE_PREFIX = "ota4_"
    for seed in range(1, n + 1):
        src, dst = NETS / f"die{seed}.spice", die_path(seed)
        if not dst.exists():
            t = src.read_text()
            m = re.search(r"\.subckt OTA_P .*?\.ends OTA_P", t, re.S)
            b, k = re.subn(r"MULT=\{1\}", "MULT={4}", m[0])
            assert k == 5, k
            dst.write_text(t[:m.start()] + b + t[m.end():])


# ------------------------------------------------------------------ steering units (DC)
def units_job(seed):
    """The five steering groups (W_STU/L_STU, M = 1..16) at BN from the legacy bias, drains at 0.5 V."""
    net = die_path(seed)
    legs = "\n".join(f"XU{k} D{k} BN 0 0 GF180_NMOS W={{W_STU}} L={{L_STU}} MULT={1 << k}\nVD{k} D{k} 0 0.5"
                     for k in range(5))
    meas = "\n".join(f"meas tran i{k} find i(VD{k}) at=29u\necho MEAS i{k} $&i{k}" for k in range(5))
    deck = f"""units
.include gf180_models.inc
.include chaotic_rng_analog.spice
VDD VDD 0 PWL(0 0 1u 3.3)
VBS BS 0 0
VBSB BSB 0 PWL(0 0 1u 3.3)
VRS RS 0 0
VRSB RSB 0 PWL(0 0 1u 3.3)
VREXT VREF_EXT 0 1.2
XB VDD 0 BN BP BT VRP VCM VRN BS BSB RS RSB VREF_EXT VBG BIAS_REFS_V12
{legs}
.tran 50n 30u 0 100n
.control
set num_threads=1
run
{meas}
quit
.endc
.end
"""
    v = s.ngspice(deck, net)
    return dict(seed=seed, i_uA=[-v[f"i{k}"] * 1e6 for k in range(5)])


# ------------------------------------------------------------------ fine trim
FINE_CODES = (0, 1, 2, 4, 8, 15, 16, 31)


def fine_job(seed):
    net = die_path(seed)
    w = {c: s.pulse_job(("mc", net, False, "typical", "typical", 25, 3.3, 4, c, 0, 0))["width_ns"] for c in FINE_CODES}
    return dict(seed=seed, width_ns={str(k): v for k, v in w.items()})


# ------------------------------------------------------------------ coarse comparator
def coarse_job(seed):
    import study_slope_control as ssc
    cg = ssc.cg
    net = die_path(seed)

    def decide(code, x):
        ctrim = "0" if code is None else f"{(1 << 10) | (code & 0x3ff):x}"
        rows = cg.timeline(s.EXE, s.WORK, [3], mode=1, update=1, tails=ssc.TIMING["tails"], timer="9", mu="10",
                           ctrim=ctrim)
        start, cap, croute = cg.first(rows, "GUARD"), cg.first(rows, "C_CAPTURE"), cg.first(rows, "C_ROUTE")

        def override(c, g):            # CAL_Z: zero input, no bank routed (calibration pattern)
            if x is None and croute <= c <= cap:
                g |= (1 << 91) | (1 << 12) | (1 << 18)
                g &= ~((1 << 92) | (1 << 11) | (1 << 17))
            return g
        tt = lambda c: ssc.CLOCK * (c - start)
        ic = {} if x is None else {"B0P": 1.65 + x / 2, "B0N": 1.65 - x / 2}
        text = cg.deck(rows, start, cap + 1, ic, None, override=override,
                       measures=[("lp", "v(LATCH_P)", tt(cap) - .1), ("ln", "v(LATCH_N)", tt(cap) - .1)])
        text = re.sub(r"\.tran \.5n (\S+) 0 \S+", rf".tran .5n \1 0 {s.TRAN_MAX}", text)
        v = s.ngspice(text, net)
        return int(v["lp"] > v["ln"])
    # raw offset: bank input where the DAC-off decision flips (decision 1 above it)
    lo, hi = -0.05, 0.05
    if decide(None, lo) != 0 or decide(None, hi) != 1:
        raw = None
    else:
        while hi - lo > 0.0003:
            mid = (lo + hi) / 2
            if decide(None, mid):
                hi = mid
            else:
                lo = mid
        raw = (lo + hi) / 2
    # calibration code: largest code whose zero-input decision is 1 (the RTL search's result)
    lo, hi = -160, 160
    if decide(lo, None) != 1 or decide(hi, None) != 0:
        code = None
    else:
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if decide(mid, None):
                lo = mid
            else:
                hi = mid
        code = lo
    return dict(seed=seed, raw_offset_mV=None if raw is None else raw * 1e3, cal_code=code)


def coarse_timelines():
    import study_slope_control as ssc
    codes = set()

    def visit(lo, hi):
        codes.update((lo, hi))
        if hi - lo > 1:
            mid = (lo + hi) // 2
            visit(lo, mid); visit(mid, hi)
    visit(-160, 160)
    for code in [None] + sorted(codes):
        ssc.cg.timeline(s.EXE, s.WORK, [3], mode=1, update=1, tails=ssc.TIMING["tails"], timer="9", mu="10",
                        ctrim="0" if code is None else f"{(1 << 10) | (code & 0x3ff):x}")


# ------------------------------------------------------------------ return maps
def map_points(job):
    seed, x = job
    sp = dict(label="mc", corner="typical", rc="typical", vdd=3.3, temp=25, coarse=4, fine=16, steer=None, bs=0,
              rs=0, vext=1.2, timer="9", mu="10", iter1=False, net=str(die_path(seed)))
    return seed, s.map_job((sp, x))


def branch_fit(rows):
    """Per-branch lines over |x| >= 4 mV: x_next = b+ - s+ x (x > 0), b- + s- x (x < 0)."""
    pos = [(r["xsrc"], r["xnext"]) for r in rows if r["x"] >= 0.004]
    neg = [(r["xsrc"], r["xnext"]) for r in rows if r["x"] <= -0.004]
    sp, bp = np.polyfit([p[0] for p in pos], [p[1] for p in pos], 1)
    sn, bn = np.polyfit([p[0] for p in neg], [p[1] for p in neg], 1)
    return dict(slope_pos=-sp, slope_neg=sn, peak_pos_mV=bp * 1e3, peak_neg_mV=bn * 1e3,
                jump_mV=(bp - bn) * 1e3, skew=(-sp - sn) / ((-sp + sn) / 2),
                apex_x_mV=(bp - bn) / (sn - sp) * 1e3)


# ------------------------------------------------------------------ block breakdown
# A group lists subcircuits ("SUB": every device in it) or instances ("SUB:XA,XB": only those
# devices of SUB). The latch is split by role to point at the devices worth resizing.
GROUPS = {"integrator": ("INTEGRATION_CMFB",), "buffers": ("UNITY_BUFFER",),
          "latch_input": ("STRONGARM_FS:XMAP,XMAN,XMBP,XMBN,XRAM_0,XRAN_0,XRBP_0,XRBN_0",),
          "latch_tail": ("STRONGARM_FS:XMSAL,XMIAL,XMSAM,XMIAM,XMSAH,XMIAH,XMSBL,XMIBL,XMSBM,XMIBM,XMSBH,XMIBH",),
          "latch_regen": ("STRONGARM_FS:XMPP,XMPN,XMNP,XMNN,XMPR0,XMPR1,XMPR2,XMPR3",),
          "latch_steer": ("STRONGARM_FS:" + ",".join(f"XMS{k}{i}" for k in "UAB" for i in range(5)),),
          "switches": ("TG", "INV", "OUTBUF", "NAND2"),
          "bias": ("BIAS_REFS_V12", "OTA_P", "OTA_N", "REFERENCE_BUFFER")}
N_BREAK = 10


def _keep_spec(group):
    whole, inst = set(), {}
    for spec in GROUPS[group]:
        sub, _, names = spec.partition(":")
        if names:
            inst.setdefault(sub.upper(), set()).update(n.upper() for n in names.split(","))
        else:
            whole.add(sub.upper())
    return whole, inst


def group_netlist(group, seed):
    """Die `seed` with MOS mismatch only in the devices of `group` (others use mismatch-free
    wrappers); resistor mismatch only in those devices too."""
    p = NETS / f"{group}_die{seed}.spice"
    if p.exists():
        return p
    (whole, inst), out, cur = _keep_spec(group), [], None
    for line in BASE.splitlines():
        tok = line.split()
        if tok and tok[0].lower() == ".subckt":
            cur = tok[1].upper()
        elif tok and tok[0].lower() == ".ends":
            cur = None
        kept = cur in whole or (cur in inst and tok and tok[0].upper() in inst[cur])
        if cur is not None and not kept and not cur.startswith("GF180_"):
            line = re.sub(r"\bGF180_([NP])MOS\b(?!_IDEAL)", r"GF180_\1MOS_IDEAL", line)
            line = re.sub(r"r_length=\{(\S+?)\*\(1\+agauss\([^)]*\)\)\}", r"r_length=\1", line)
        out.append(line)
    p.write_text(f"* Monte Carlo die {seed}, mismatch in {group} only\n.options seed={seed}\n"
                 f".param sw_stat_mismatch=1\n" + "\n".join(out) + "\n")
    return p


def group_points(job):
    group, seed, x = job
    sp = dict(label="mc", corner="typical", rc="typical", vdd=3.3, temp=25, coarse=4, fine=16, steer=None, bs=0,
              rs=0, vext=1.2, timer="9", mu="10", iter1=False, net=str(NETS / f"{group}_die{seed}.spice"))
    return group, seed, s.map_job((sp, x))


# ------------------------------------------------------------------ report
def stats(v):
    v = np.array([x for x in v if x is not None], dtype=float)
    return dict(n=len(v), mean=float(v.mean()), sigma=float(v.std(ddof=1)), min=float(v.min()), max=float(v.max()))


def fmt(st, unit="", nd=3):
    return (f"{st['mean']:.{nd}f} ± {st['sigma']:.{nd}f}{unit} (σ), range {st['min']:.{nd}f} … "
            f"{st['max']:.{nd}f}{unit}, N = {st['n']}")


def report():
    J = lambda n: json.loads((OUT / f"{n}.json").read_text()) if (OUT / f"{n}.json").exists() else None
    L = ["# Coarse Monte Carlo (mismatch only)", "",
         "Generated by `scripts/study_mismatch.py`: schematic netlist, typical corner, 25 °C, 3.3 V. MOS and PNP",
         "mismatch from the PDK (per instance, multi-unit devices drawn with their total area); poly-resistor",
         f"mismatch injected with an assumed A_R = {A_R * 100:.1f} %·µm (the PDK has none); no MIM mismatch.",
         "Dies are independent seeds. Coarse: tens of dies, to find blatant problems, not to set yield.", ""]
    b = J("bias")
    if b:
        L += ["## Bias", "",
              f"- VBG (reference mode): {fmt(stats([r['ref_vbg'] for r in b]), ' V', 4)}",
              f"- Tail current, reference mode: {fmt(stats([r['ref_tail_uA'] for r in b]), ' µA', 2)}",
              f"- Tail current, legacy (resistor) mode: {fmt(stats([r['legacy_tail_uA'] for r in b]), ' µA', 2)}",
              f"- DAC unit current, reference mode: {fmt(stats([r['ref_dac_nA'] for r in b]), ' nA', 2)}",
              f"- Settled in both modes: {sum(r['ref_settled'] and r['legacy_settled'] for r in b)} of {len(b)}", ""]
    b4 = J("bias_ota4")
    if b4:
        L += ["### Bandgap amplifier at four times the area (stage bias_ota4)", "",
              "OTA_P's five devices at MULT = 4, so four times its area and its current (the same dies otherwise):", "",
              f"- VBG: {fmt(stats([r['ref_vbg'] for r in b4]), ' V', 4)}",
              f"- Tail current, reference mode: {fmt(stats([r['ref_tail_uA'] for r in b4]), ' µA', 2)}",
              f"- DAC unit current, reference mode: {fmt(stats([r['ref_dac_nA'] for r in b4]), ' nA', 2)}",
              f"- Settled in both modes: {sum(r['ref_settled'] and r['legacy_settled'] for r in b4)} of {len(b4)}", ""]
    u = J("units")
    if u:
        steps_min, nonmono = [], 0
        for r in u:
            I = r["i_uA"]
            unit = sum(I) / 31
            cur = lambda c: sum(I[k] for k in range(5) if c >> k & 1)
            steps = [(cur(c + 1) - cur(c)) / unit for c in range(31)]
            steps_min.append(min(steps)); nonmono += min(steps) <= 0
        w = [[r["i_uA"][k] / (sum(r["i_uA"]) / 31) / (1 << k) for r in u] for k in range(5)]
        L += ["## Steering DAC (unit groups, DC)", "",
              "Each group's current relative to its ideal share of the 31 units; worst code step in LSB",
              "(1 = ideal; ≤ 0 = non-monotonic). A step moves the fold drive by twice the group change.", ""]
        L += [f"- Group {k} (×{1 << k}): {fmt(stats(w[k]), '', 4)}" for k in range(5)]
        L += [f"- Worst step: {fmt(stats(steps_min), ' LSB', 3)}; non-monotonic dies: {nonmono} of {len(u)}", ""]
    f = J("fine")
    if f:
        lsb, worst, nonmono, rng = [], [], 0, []
        for r in f:
            w = {int(k): v for k, v in r["width_ns"].items()}
            l_ = (w[31] - w[0]) / 31
            bits = [w[1 << k] - w[0] for k in range(5)]
            st = (w[16] - w[15]) / l_                       # major transition
            worst.append(st); nonmono += st <= 0
            lsb.append(l_ * 1e3); rng.append(w[31] - w[0])
        L += ["## Fine fold trim", "",
              f"- LSB: {fmt(stats(lsb), ' ps', 1)}; range (code 0 … 31): {fmt(stats(rng), ' ns', 3)}",
              f"- Step 15 → 16 (major transition): {fmt(stats(worst), ' LSB', 3)}; non-monotonic dies: {nonmono} of {len(f)}",
              ""]
    c = J("coarse")
    if c:
        raw = [r["raw_offset_mV"] for r in c]
        code = [r["cal_code"] for r in c]
        L += ["## Coarse comparator", "",
              f"- Raw offset (DAC off): {fmt(stats(raw), ' mV', 2)}; outside ±50 mV: {sum(x is None for x in raw)}",
              f"- Calibration code (zero input): {fmt(stats(code), ' codes', 1)} (about {MV_PER_CODE} mV per code; "
              f"range ±160 searched, ±256 available); outside the search range: {sum(x is None for x in code)}", ""]
    m = J("maps")
    if m:
        L += ["## Return map at reset (fold apex and branch symmetry)", "",
              "Per-branch fits over |x| ≥ 4 mV. Jump = difference of the two branches' peaks at x = 0: the",
              "fold's own offset, which the coarse trim does not remove. The coarse decisions in these decks",
              "follow the RTL (sign of x), so the map is measured independently of the comparator offset.", "",
              f"- mu: {fmt(stats([r['fit']['effective_slope'] for r in m]), '', 4)}",
              f"- Peak: {fmt(stats([r['fit']['offset_mV'] for r in m]), ' mV', 2)}",
              f"- Slope x > 0 / x < 0: {fmt(stats([r['branch']['slope_pos'] for r in m]), '', 4)} / "
              f"{fmt(stats([r['branch']['slope_neg'] for r in m]), '', 4)}",
              f"- Skew (relative slope difference): {fmt(stats([r['branch']['skew'] for r in m]), '', 4)}",
              f"- Apex jump: {fmt(stats([r['branch']['jump_mV'] for r in m]), ' mV', 2)}", ""]
    bd = J("breakdown")
    if bd:
        groups = list(dict.fromkeys(r["group"] for r in bd))
        nom_peak = 49.70                               # schematic reset map, results/mu_control
        L += ["## Block breakdown (return map at reset)", "",
              f"Mismatch in one group of devices at a time, the same {N_BREAK} seeds per group. Peak deviation is",
              f"from the mismatch-free {nom_peak:.2f} mV. σ over the seeds; RSS = root-sum-square of the groups.", "",
              "| group | σ peak (mV) | σ jump (mV) | σ mu | σ skew |", "|---|---|---|---|---|"]
        tot = dict(p=0.0, j=0.0, m=0.0, s=0.0)
        for g in groups:
            rows = [r for r in bd if r["group"] == g]
            sp = float(np.sqrt(np.mean([(r["fit"]["offset_mV"] - nom_peak) ** 2 for r in rows])))
            sj = float(np.sqrt(np.mean([r["branch"]["jump_mV"] ** 2 for r in rows])))
            sm = stats([r["fit"]["effective_slope"] for r in rows])["sigma"]
            ss = stats([r["branch"]["skew"] for r in rows])["sigma"]
            for k, v in zip("pjms", (sp, sj, sm, ss)):
                tot[k] += v * v
            L.append(f"| {g} | {sp:.1f} | {sj:.1f} | {sm:.4f} | {ss:.4f} |")
        L.append(f"| **RSS** | {tot['p'] ** .5:.1f} | {tot['j'] ** .5:.1f} | {tot['m'] ** .5:.4f} | {tot['s'] ** .5:.4f} |")
        L.append("")
    (OUT / "README.md").write_text("\n".join(L))
    print(f"wrote {OUT / 'README.md'}")


def main():
    global BASE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", default="all")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    BASE = mc_base()
    nmax = max(N_BIAS, N_UNITS, N_FINE, N_COARSE, N_MAPS)
    for seed in range(1, nmax + 1):
        die(seed)
    import study_slope_control as ssc
    ssc.cg.CLOCK_NS = ssc.CLOCK
    ssc.cg.TIMING.clear(); ssc.cg.TIMING.update(ssc.TIMING)
    s.WORK = s.OUT / "work"; s.WORK.mkdir(parents=True, exist_ok=True)
    s.EXE = ssc.cg.compile_timeline(s.WORK)
    if a.stage in ("coarse", "all"):
        coarse_timelines()
    if a.stage in ("maps", "breakdown", "all"):
        for q in (0, 1):
            ssc.cg.timeline(s.EXE, s.WORK, [q << 1 | 1], mode=1, update=1, tails=ssc.TIMING["tails"], timer="9",
                            mu="10", ctrim="0")
    if a.stage == "bias_ota4":
        ota4_dies(N_BIAS)
    with futures.ProcessPoolExecutor(a.jobs) as pool:
        if a.stage == "bias_ota4":
            res = list(pool.map(bias_job, range(1, N_BIAS + 1)))
            (OUT / "bias_ota4.json").write_text(json.dumps(res, indent=1))
            print(f"bias_ota4: {N_BIAS} dies", flush=True)
        for name, fn, n in (("bias", bias_job, N_BIAS), ("units", units_job, N_UNITS), ("fine", fine_job, N_FINE),
                            ("coarse", coarse_job, N_COARSE)):
            if a.stage in (name, "all"):
                t0 = time.time()
                res = list(pool.map(fn, range(1, n + 1)))
                (OUT / f"{name}.json").write_text(json.dumps(res, indent=1))
                print(f"{name}: {n} dies, {time.time() - t0:.0f}s", flush=True)
        if a.stage in ("maps", "all"):
            from study_post_layout import fit
            t0 = time.time()
            res = list(pool.map(map_points, [(seed, x) for seed in range(1, N_MAPS + 1) for x in s.XS]))
            out = []
            for seed in range(1, N_MAPS + 1):
                rows = [r for sd, r in res if sd == seed]
                out.append(dict(seed=seed, fit=fit(rows), branch=branch_fit(rows),
                                coarse_invalid=sum(not r["coarse_valid"] for r in rows)))
            (OUT / "maps.json").write_text(json.dumps(out, indent=1))
            print(f"maps: {N_MAPS} dies, {time.time() - t0:.0f}s", flush=True)
        if a.stage == "breakdown":
            from study_post_layout import fit
            for g in GROUPS:
                for seed in range(1, N_BREAK + 1):
                    group_netlist(g, seed)
            t0 = time.time()
            res = list(pool.map(group_points, [(g, sd, x) for g in GROUPS for sd in range(1, N_BREAK + 1)
                                               for x in s.XS]))
            out = []
            for g in GROUPS:
                for sd in range(1, N_BREAK + 1):
                    rows = [r for gg, ss, r in res if gg == g and ss == sd]
                    out.append(dict(group=g, seed=sd, fit=fit(rows), branch=branch_fit(rows)))
            (OUT / "breakdown.json").write_text(json.dumps(out, indent=1))
            print(f"breakdown: {len(GROUPS)} groups x {N_BREAK} dies, {time.time() - t0:.0f}s", flush=True)
    if a.stage in ("report", "all"):
        report()


if __name__ == "__main__":
    main()
