#!/usr/bin/env python3
"""Fold offset (the return map's peak) under mismatch: resizing and a peak trim (docs/AUDIT_2026-11.md §22).

results/mismatch (block breakdown) puts the peak spread in two places: the latch input pairs and the
integrator's PMOS update sources (XMPCSP/XMPCSN, a differential current integrated straight onto the
destination bank). This script tries, on scratch copies of the revision-12 schematic netlist (never
committed):

  sizes  nominal return maps (no mismatch) of resized integrator sources and input pairs: what the
         resizing does to mu, peak and the fit residual
  group  mismatch in the resized devices only (the breakdown's seeds): what it buys
  tune   per variant, the fold-timer capacitor scale k that restores the base's nominal mu
  trim   a signed peak trim: PT_P / PT_N NMOS units (copies of the DAC unit, gate BT) sinking from W_P or
         W_N during UPDATE; nominal maps against the code: mV per unit, linearity
  mc     full-die mismatch maps on a variant, then the calibration as on chip (the fold from a zero input,
         each branch forced) and each die re-simulated with a common code and with per-branch codes
  drift  dies trimmed at 25 C, simulated at -40 / 125 C with the same codes
  pvt    nominal maps of the variant and the base across corners, supply and temperature
  coarse the coarse comparator's raw threshold (bank input, DAC off) on the dies of `mc`, against the
         fold apex: does the word-28 calibration also centre the branch decision on the apex?
  report results/fold_offset/README.md

  python3 scripts/study_fold_offset.py --stage tune|sizes|group|trim|mc|drift|pvt|coarse|report
          [--variant NAME] [--target MV] [--jobs N]
Run inside ic-design:latest (ngspice 42, gf180mcu 40cee970).
"""
from __future__ import annotations
import argparse
import concurrent.futures as futures
import json
import math
from pathlib import Path
import re
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import study_mu_control as s  # noqa: E402
import study_mismatch as mm  # noqa: E402

OUT = ROOT / "results/fold_offset"
NETS = OUT / "netlists"
PEAK_NOM = None                     # filled from the base nominal map

# Variants: integrator update sources (W_ICS, L_ICS) and latch input pairs (W_INP, L_INP).
BASE_SIZES = dict(W_ICS="12u", L_ICS="0.28u", W_INP="4u", L_INP="0.28u")
VARIANTS = {
    "base": {},
    "ics_24x1": dict(W_ICS="24u", L_ICS="1u"),
    "ics_48x2": dict(W_ICS="48u", L_ICS="2u"),
    "inp_8x056": dict(W_INP="8u", L_INP="0.56u"),
    "inp_16x112": dict(W_INP="16u", L_INP="1.12u"),
    "both_24x1_8x056": dict(W_ICS="24u", L_ICS="1u", W_INP="8u", L_INP="0.56u"),
}
W_PTU = "0.5u"                       # peak-trim unit: an NMOS copy of the DAC unit (BT), W_PTU / 0.28 um


def sized(text: str, sizes: dict, trim: bool) -> str:
    """Parameterise the integrator sources and the input pairs, and optionally add the trim legs."""
    def block(name, fn):
        nonlocal text
        m = re.search(rf"\.subckt {name} .*?\.ends {name}", text, re.S)
        text = text[:m.start()] + fn(m[0]) + text[m.end():]

    def integ(b):
        b, n = re.subn(r"^(XMPCS[PN] \S+ B_CM VDD VDD GF180_PMOS) W=\{6\*WP_UNIT\} L=\{LMIN\}",
                       r"\1 W={W_ICS} L={L_ICS}", b, flags=re.M)
        assert n == 2, n
        return b

    def top(b):      # peak trim: PT_P / PT_N BT unit sinks (1 um copies, as a DAC unit) on W_P / W_N during UPDATE
        if not trim:
            return b
        legs = "".join(f"XMTS{k} W_{k} ACT_UG NT{k} VSS GF180_NMOS_IDEAL W=1u L=0.28u MULT=1\n"
                       f"XMTI{k} NT{k} BT VSS VSS GF180_NMOS_IDEAL W={{W_PTU}} L=0.28u MULT={{max(PT_{k},1e-6)}}\n"
                       for k in "PN")
        return b.replace(".ends CHAOTIC_RNG_ANALOG", legs + ".ends CHAOTIC_RNG_ANALOG")

    def latch(b):
        b, n = re.subn(r"^(XM[AB][PN] \S+ \S+ \S+ VSS GF180_NMOS) W=\{W_INPUT\} L=\{LMIN\}",
                       r"\1 W={W_INP} L={L_INP}", b, flags=re.M)
        assert n == 4, n
        return b
    def timer(b):        # scale every ramp capacitor (main + coarse) by k: the pulse's R.C part scales by k
        f = math.sqrt(k)
        b, n = re.subn(r"^(XCT\d?_0 .* cap_mim_2f0_m4m5_noshield) c_width=(\S+) c_length=(\S+)",
                       lambda m: f"{m[1]} c_width={float(m[2]) * f:.5g} c_length={float(m[3]) * f:.5g}", b, flags=re.M)
        assert n == 4, n
        return b
    sizes = dict(sizes)
    k = sizes.pop("TS", None) or tuned(sizes)
    block("INTEGRATION_CMFB", integ)
    block("STRONGARM_FS", latch)
    block("CHAOTIC_RNG_ANALOG", top)
    if k != 1:
        block("FOLD_TIMER", timer)
    p = dict(BASE_SIZES, **sizes)
    head = "".join(f".param {k_}={v}\n" for k_, v in p.items()) + f".param W_PTU={W_PTU}\n"
    return f"* timer scale {k:.4f}\n" + head + text


def tuned(sizes: dict) -> float:
    """Timer scale that brings the variant's nominal mu to the base's (stage tune), else 1."""
    t = J("tune")
    key = json.dumps(sizes, sort_keys=True)
    return t["k"].get(key, 1.0) if t else 1.0


def ideal_wrappers(text: str) -> str:
    """The _IDEAL wrappers (mismatch-free probes) for a nominal netlist, as in study_mismatch."""
    for k in ("N", "P"):
        body = re.search(rf"\.subckt GF180_{k}MOS .*?\.ends GF180_{k}MOS", text, re.S)[0]
        text += "\n" + body.replace(f"GF180_{k}MOS", f"GF180_{k}MOS_IDEAL") + "\n"
    return text


def nominal_net(var: str, pt: int = 0) -> Path:
    p = NETS / f"nom_{var}_pt{pt}_k{tuned(VARIANTS[var]):.4f}.spice"
    if not p.exists():
        t = sized(ideal_wrappers((s.NET / "chaotic_rng_analog.spice").read_text()), VARIANTS[var], True)
        p.write_text(f"* nominal {var}, peak trim {pt}\n.param PT_P={max(pt, 0)} PT_N={max(-pt, 0)}\n" + t)
    return p


def die_net(var: str, seed: int, pt: int = 0, group: str | None = None) -> Path:
    """Die `seed` of variant `var` (mismatch everywhere, or only in `group`), peak trim `pt`."""
    tag = f"{var}_{group or 'all'}_die{seed}_pt{pt}_k{tuned(VARIANTS[var]):.4f}"
    p = NETS / f"{tag}.spice"
    if p.exists():
        return p
    base = sized(mm.BASE, VARIANTS[var], True)
    if group:
        mm.BASE, saved = base, mm.BASE
        try:
            mm.NETS, nets = NETS, mm.NETS
            q = mm.group_netlist(group, seed)          # writes NETS/<group>_die<seed>.spice
            text = q.read_text(); q.unlink()
        finally:
            mm.BASE, mm.NETS = saved, nets
        body = text
    else:
        body = f"* die {seed}\n.options seed={seed}\n.param sw_stat_mismatch=1\n" + base
    p.write_text(f".param PT_P={max(pt, 0)} PT_N={max(-pt, 0)}\n" + body)
    return p


# ------------------------------------------------------------------ maps
SP = dict(label="fo", corner="typical", rc="typical", vdd=3.3, temp=25, coarse=4, fine=16, steer=None, bs=0, rs=0,
          vext=1.2, timer="9", mu="10", iter1=False)


def point(job):
    """net: one netlist, or (q = 0 netlist, q = 1 netlist): per-branch trim codes."""
    key, net, x = job
    if isinstance(net, tuple):
        net = net[int(x > 0)]
    return key, s.map_job((dict(SP, net=str(net)), x))


def run_maps(pool, nets: dict) -> dict:
    """nets: key -> netlist; returns key -> dict(fit, branch, rows)."""
    from study_post_layout import fit
    res = list(pool.map(point, [(k, n, x) for k, n in nets.items() for x in s.XS]))
    out = {}
    for k in nets:
        rows = [r for kk, r in res if kk == k]
        out[k] = dict(fit=fit(rows), branch=mm.branch_fit(rows), rows=rows)
    return out


def jdump(name, obj):
    (OUT / f"{name}.json").write_text(json.dumps(obj, indent=1, default=str))


def J(name):
    p = OUT / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def strip(d):
    return {k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in d.items()}


# ------------------------------------------------------------------ stages
N_GROUP = 10
TRIM_CODES = (-64, -32, -16, -8, 0, 8, 16, 32, 64)
N_MC = 30
TRIM_BITS = 8                    # signed range +-(2^(bits-1) - 1) units, per branch
X0 = 1e-5                        # "zero" input with the branch forced: q = 1 at +X0, q = 0 at -X0


TUNE_K = (0.55, 0.7, 0.85, 1.0)


def stage_tune(pool):
    """Per variant, mu against the timer scale k; k for the base's nominal mu by interpolation."""
    target = run_maps(pool, {"base": nominal_net("base")})["base"]["fit"]["effective_slope"]
    nets = {}
    for v, sz in VARIANTS.items():
        if v == "base":
            continue
        for k in TUNE_K:
            p = NETS / f"tune_{v}_k{k}.spice"
            p.write_text(".param PT_P=0 PT_N=0\n" + sized(ideal_wrappers((s.NET / "chaotic_rng_analog.spice").read_text()),
                                                         dict(sz, TS=k), True))
            nets[f"{v}|{k}"] = p
    res = run_maps(pool, nets)
    out = dict(target=target, k={}, sweep={})
    for v, sz in VARIANTS.items():
        if v == "base":
            continue
        mus = [res[f"{v}|{k}"]["fit"]["effective_slope"] for k in TUNE_K]
        out["sweep"][v] = dict(zip(map(str, TUNE_K), mus))
        out["k"][json.dumps(sz, sort_keys=True)] = float(np.interp(target, mus, TUNE_K))   # mu rises with k
    jdump("tune", out)


def stage_sizes(pool):
    jdump("sizes", strip(run_maps(pool, {v: nominal_net(v) for v in VARIANTS})))


def stage_group(pool):
    nets = {}
    for v in VARIANTS:
        for g in ("integrator", "latch_input", "buffers"):
            for sd in range(1, N_GROUP + 1):
                nets[f"{v}|{g}|{sd}"] = die_net(v, sd, group=g)
    jdump("group", strip(run_maps(pool, nets)))


def stage_trim(pool, var):
    jdump(f"trim_{var}", dict(variant=var, maps=strip(run_maps(pool, {str(c): nominal_net(var, c) for c in TRIM_CODES}))))


def mc_name(var, target=None):
    return f"mc_{var}" + (f"_t{target:g}" if target else "")


def stage_mc(pool, var, target_arg=None):
    t = J(f"trim_{var}")
    assert t, "run --stage trim on the same variant first"
    codes = sorted(int(c) for c in t["maps"])
    pk = [t["maps"][str(c)]["fit"]["offset_mV"] for c in codes]
    small = [(c, p) for c, p in zip(codes, pk) if abs(c) <= 16]
    lsb = float(np.polyfit(*zip(*small), 1)[0])               # mV per unit (signed), near zero
    target = target_arg or t["maps"]["0"]["fit"]["offset_mV"]
    lim = (1 << (TRIM_BITS - 1)) - 1
    clamp = lambda c: int(max(-lim, min(lim, round(c))))
    dies = range(1, N_MC + 1)
    raw = strip(run_maps(pool, {str(sd): die_net(var, sd) for sd in dies}))
    # calibration measurement: the fold from a zero input on each branch (balanced preset, q forced)
    z = dict(pool.map(point, [(f"{sd}|{q}", die_net(var, sd), X0 if q else -X0) for sd in dies for q in (0, 1)]))
    cal = {}
    for sd in dies:
        p0, p1 = z[f"{sd}|0"]["xnext"] * 1e3, z[f"{sd}|1"]["xnext"] * 1e3
        cal[str(sd)] = dict(p0=p0, p1=p1, c0=clamp((target - p0) / lsb), c1=clamp((target - p1) / lsb),
                            cc=clamp((target - (p0 + p1) / 2) / lsb))
    common = strip(run_maps(pool, {str(sd): die_net(var, sd, cal[str(sd)]["cc"]) for sd in dies}))
    branch = strip(run_maps(pool, {str(sd): (die_net(var, sd, cal[str(sd)]["c0"]), die_net(var, sd, cal[str(sd)]["c1"]))
                                   for sd in dies}))
    jdump(mc_name(var, target_arg), dict(variant=var, lsb_mV=lsb, target_mV=target, cal=cal, raw=raw, common=common, branch=branch))


N_DRIFT = 10
DRIFT_T = (-40, 125)


def point_t(job):
    key, net, x, temp = job
    if isinstance(net, tuple):
        net = net[int(x > 0)]
    return key, s.map_job((dict(SP, net=str(net), temp=temp), x))


def stage_drift(pool, var):
    """Dies trimmed per branch at 25 C (codes from stage mc), simulated at -40 and 125 C with the same codes,
    against the mismatch-free nominal at that temperature."""
    from study_post_layout import fit
    m = J(mc_name(var))
    assert m
    jobs = []
    for temp in DRIFT_T:
        jobs += [(f"nom|{temp}", nominal_net(var), x, temp) for x in s.XS]
        for sd in range(1, N_DRIFT + 1):
            c = m["cal"][str(sd)]
            jobs += [(f"{sd}|{temp}", (die_net(var, sd, c["c0"]), die_net(var, sd, c["c1"])), x, temp) for x in s.XS]
    res = list(pool.map(point_t, jobs))
    out = {}
    for k in dict.fromkeys(k for k, *_ in jobs):
        rows = [r for kk, r in res if kk == k]
        out[k] = dict(fit=fit(rows), branch=mm.branch_fit(rows))
    jdump(f"drift_{var}", dict(variant=var, maps=out))


PVT = [dict(corner=c, rc=r) for c, r in s.CORNERS] + [dict(vdd=3.0), dict(vdd=3.6), dict(temp=-40), dict(temp=125)]


def point_sp(job):
    key, net, x, over = job
    return key, s.map_job((dict(SP, net=str(net), **over), x))


def stage_pvt(pool, var):
    """Nominal (no mismatch, trim 0) maps of `var` and of the base across corners, supply and temperature."""
    from study_post_layout import fit
    jobs = []
    for v in dict.fromkeys(("base", var)):
        for i, over in enumerate([{}] + PVT):
            jobs += [(f"{v}|{i}", nominal_net(v), x, over) for x in s.XS]
    res = list(pool.map(point_sp, jobs))
    out = {}
    for k in dict.fromkeys(k for k, *_ in jobs):
        rows = [r for kk, r in res if kk == k]
        v, i = k.split("|")
        out.setdefault(v, []).append(dict(cond=([{}] + PVT)[int(i)], fit=fit(rows)))
    jdump(f"pvt_{var}", out)


def stage_coarse(pool, var):
    """Raw coarse threshold (DAC off) per die of `mc`: bisection on the bank input, as study_mismatch."""
    nets = {sd: die_net(var, sd) for sd in range(1, N_MC + 1)}
    res = list(pool.map(coarse_thr, [(sd, str(n)) for sd, n in nets.items()]))
    jdump(f"coarse_{var}", dict(variant=var, thr_mV={str(k): v for k, v in res}))


def coarse_thr(job):
    sd, net = job
    lo, hi = -0.06, 0.06
    dec = lambda x: s.map_job((dict(SP, net=net), x))["q_circuit"]
    if dec(lo) == dec(hi):
        return sd, None
    for _ in range(9):                       # ~0.25 mV
        mid = (lo + hi) / 2
        if dec(mid) == dec(hi):
            hi = mid
        else:
            lo = mid
    return sd, (lo + hi) / 2 * 1e3


# ------------------------------------------------------------------ report
def st(v):
    v = np.array([x for x in v if x is not None], dtype=float)
    return v.mean(), v.std(ddof=1), v.min(), v.max(), len(v)


def report():
    L = ["# Fold offset: resizing and a peak trim", "",
         "Generated by `scripts/study_fold_offset.py` (`docs/AUDIT_2026-11.md` §22): scratch copies of the",
         "revision-12 schematic netlist, typical, 25 °C, 3.3 V, reset map (20 MHz timing, coarse 4, fine 16,",
         "legacy bias), maximum step 0.1 ns. Mismatch model as `results/mismatch` (PDK MOS, assumed poly A_R).",
         "Integrator sources = XMPCSP/XMPCSN in INTEGRATION_CMFB (revision 12: 12 / 0.28 µm); input pairs =",
         "XMAP/XMAN/XMBP/XMBN in STRONGARM_FS (4 / 0.28 µm).", ""]
    sz = J("sizes")
    if sz:
        L += ["## Nominal maps (no mismatch)", "",
              "Timer scale k: every fold-timer ramp capacitor scaled by k, chosen (stage tune) so that the variant's",
              "nominal mu equals the base's at the reset codes.", "",
              "| variant | timer k | mu | peak (mV) | share | fit rms (mV) | coarse errors |",
              "|---|---|---|---|---|---|---|"]
        for v, r in sz.items():
            f = r["fit"]
            L.append(f"| {v} | {tuned(VARIANTS[v]):.3f} | {f['effective_slope']:.4f} | {f['offset_mV']:.2f} | "
                     f"{f['share']:.4f} | {f['rms_residual_mV']:.3f} | {f['coarse_errors']} |")
        L.append("")
    gr = J("group")
    if gr and sz:
        L += ["## Mismatch in one block, resized", "",
              f"RMS over {N_GROUP} seeds (the same seeds for every variant) of the peak's deviation from that",
              "variant's nominal peak, and of the apex jump.", "",
              "| variant | integrator peak / jump (mV) | input pairs peak / jump (mV) | buffers peak / jump (mV) |",
              "|---|---|---|---|"]
        for v in VARIANTS:
            nom = sz[v]["fit"]["offset_mV"]
            cells = []
            for g in ("integrator", "latch_input", "buffers"):
                rs = [gr[f"{v}|{g}|{sd}"] for sd in range(1, N_GROUP + 1) if f"{v}|{g}|{sd}" in gr]
                if not rs:
                    cells.append("—"); continue
                p = math.sqrt(np.mean([(r["fit"]["offset_mV"] - nom) ** 2 for r in rs]))
                j = math.sqrt(np.mean([r["branch"]["jump_mV"] ** 2 for r in rs]))
                cells.append(f"{p:.1f} / {j:.1f}")
            L.append(f"| {v} | " + " | ".join(cells) + " |")
        L.append("")
    for t in [json.loads(f.read_text()) for f in sorted(OUT.glob("trim_*.json"))]:
        L += [f"## Peak trim (nominal, variant {t['variant']})", "",
              f"PT units: NMOS {W_PTU} / 0.28 µm copies of the DAC unit (gate BT), sinking from W_P (code > 0) or",
              "W_N (code < 0) through a switch on ACT_UG (update only).", "",
              "| code | mu | peak (mV) | fit rms (mV) |", "|---|---|---|---|"]
        for c in sorted(t["maps"], key=int):
            f = t["maps"][c]["fit"]
            L.append(f"| {c} | {f['effective_slope']:.4f} | {f['offset_mV']:.2f} | {f['rms_residual_mV']:.3f} |")
        L.append("")
    for f in sorted(OUT.glob("mc_*.json")):
        m = json.loads(f.read_text())
        def line(name, d, key):
            a = st([key(r) for r in d.values()])
            return f"| {name} | {a[0]:.2f} ± {a[1]:.2f} | {a[2]:.2f} … {a[3]:.2f} |"
        L += [f"## Full-die Monte Carlo, variant {m['variant']}, peak trim to {m['target_mV']:.1f} mV", "",
              f"{N_MC} dies. Trim {m['lsb_mV']:.3f} mV per unit near zero, {TRIM_BITS}-bit signed. Calibration as on chip:",
              "the fold from a zero input (balanced preset) with the branch forced, once per branch; the code that moves",
              f"that value to the nominal {m['target_mV']:.1f} mV. *Common*: one code (the mean of the two branches);",
              "*per branch*: each branch its own code, selected by q during UPDATE. Each die is then simulated again.", ""]
        for name, key in (("peak (mV)", lambda r: r["fit"]["offset_mV"]), ("mu", lambda r: r["fit"]["effective_slope"]),
                          ("apex jump (mV)", lambda r: r["branch"]["jump_mV"]),
                          ("fit rms (mV)", lambda r: r["fit"]["rms_residual_mV"])):
            L += [f"**{name}**", "", "| trim | mean ± σ | range |", "|---|---|---|",
                  line("none", m["raw"], key), line("common", m["common"], key), line("per branch", m["branch"], key), ""]
        cs = [v[k] for v in m["cal"].values() for k in ("c0", "c1")]
        sat = sum(abs(c) >= (1 << (TRIM_BITS - 1)) - 1 for c in cs)
        L += [f"Per-branch codes: {np.mean(cs):.1f} ± {np.std(cs, ddof=1):.1f}, range {min(cs)} … {max(cs)}; "
              f"at the end of the range: {sat} of {len(cs)}.", ""]
        d = J(f"drift_{m['variant']}")
        if d and f.stem == mc_name(m["variant"]):
            L += ["## Temperature after a 25 °C calibration", "",
                  f"Dies 1–{N_DRIFT} with their 25 °C per-branch codes, simulated at another temperature; deviation from",
                  "the mismatch-free map at that temperature (RMS over the dies), and the apex jump (RMS).", "",
                  "| temperature | nominal mu / peak (mV) | peak deviation (mV) | jump (mV) | mu deviation |", "|---|---|---|---|---|"]
            for temp in DRIFT_T:
                nf = d["maps"][f"nom|{temp}"]["fit"]
                rs = [d["maps"][f"{sd}|{temp}"] for sd in range(1, N_DRIFT + 1)]
                rms = lambda v: math.sqrt(np.mean(np.square(v)))
                L.append(f"| {temp} °C | {nf['effective_slope']:.4f} / {nf['offset_mV']:.2f} | "
                         f"{rms([r['fit']['offset_mV'] - nf['offset_mV'] for r in rs]):.2f} | "
                         f"{rms([r['branch']['jump_mV'] for r in rs]):.2f} | "
                         f"{rms([r['fit']['effective_slope'] - nf['effective_slope'] for r in rs]):.4f} |")
            L.append("")
    for f in sorted(OUT.glob("pvt_*.json")):
        d = json.loads(f.read_text())
        vs = list(d)
        L += [f"## Nominal maps across corners, supply and temperature ({' / '.join(vs)})", "",
              "No mismatch, trim 0, legacy bias, reset codes. mu / peak (mV).", "",
              "| condition | " + " | ".join(vs) + " |", "|---|" + "---|" * len(vs)]
        for i in range(len(d[vs[0]])):
            cond = d[vs[0]][i]["cond"]
            name = ", ".join(f"{k} {v}" for k, v in cond.items()) or "typical, 3.3 V, 25 C"
            L.append(f"| {name} | " + " | ".join(f"{d[v][i]['fit']['effective_slope']:.4f} / {d[v][i]['fit']['offset_mV']:.2f}"
                                                 for v in vs) + " |")
        L.append("")
    c, mp = J("coarse_base"), ROOT / "results/mismatch/maps.json"
    if c and mp.exists():           # the same seeds as study_mismatch's maps (base sizes)
        apex = {str(r["seed"]): r["branch"]["apex_x_mV"] for r in json.loads(mp.read_text())}
        pairs = np.array([(apex[sd], v) for sd, v in c["thr_mV"].items() if v is not None and sd in apex])
        a, b = pairs.T
        miss = sum(v is None for v in c["thr_mV"].values())
        L += ["## Coarse threshold against the fold apex (revision-12 sizes)", "",
              "Raw coarse threshold: the bank input at which the circuit's own branch decision flips (trim DAC off),",
              "by bisection within ±60 mV. Apex: where the die's two fitted branches meet (`results/mismatch`).", "",
              f"- threshold {b.mean():.2f} ± {b.std(ddof=1):.2f} mV; apex {a.mean():.2f} ± {a.std(ddof=1):.2f} mV; "
              f"correlation {np.corrcoef(a, b)[0, 1]:.3f} (N = {len(a)}; {miss} dies with no threshold within ±60 mV)",
              "- the comparator does not follow the apex: neither the raw threshold nor the word-28 zero (bank input",
              "  = 0) puts the branch decision on the apex, so the apex offset stays as a jump unless trimmed.", ""]
    (OUT / "README.md").write_text("\n".join(L))
    print(f"wrote {OUT / 'README.md'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", required=True)
    ap.add_argument("--variant", default="both_24x1_8x056")
    ap.add_argument("--jobs", type=int, default=60)
    ap.add_argument("--target", type=float, default=None, help="mc: calibration target peak (mV); default nominal")
    a = ap.parse_args()
    NETS.mkdir(parents=True, exist_ok=True)
    mm.BASE = mm.mc_base()
    import study_slope_control as ssc
    ssc.cg.CLOCK_NS = ssc.CLOCK
    ssc.cg.TIMING.clear(); ssc.cg.TIMING.update(ssc.TIMING)
    s.WORK = OUT / "work"; s.WORK.mkdir(parents=True, exist_ok=True)
    s.EXE = ssc.cg.compile_timeline(s.WORK)
    for q in (0, 1):
        ssc.cg.timeline(s.EXE, s.WORK, [q << 1 | 1], mode=1, update=1, tails=ssc.TIMING["tails"], timer="9", mu="10",
                        ctrim="0")
    if a.stage == "report":
        return report()
    t0 = time.time()
    with futures.ProcessPoolExecutor(a.jobs) as pool:
        {"tune": lambda: stage_tune(pool), "sizes": lambda: stage_sizes(pool), "group": lambda: stage_group(pool),
         "trim": lambda: stage_trim(pool, a.variant), "mc": lambda: stage_mc(pool, a.variant, a.target),
         "coarse": lambda: stage_coarse(pool, a.variant), "drift": lambda: stage_drift(pool, a.variant),
         "pvt": lambda: stage_pvt(pool, a.variant)}[a.stage]()
    print(f"{a.stage}: {time.time() - t0:.0f}s", flush=True)
    report()


if __name__ == "__main__":
    main()
