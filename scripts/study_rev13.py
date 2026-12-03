#!/usr/bin/env python3
"""Revision 13: calibration of the resized fold and the peak trim, and the closed-loop RTL-SPICE test
of the automatic peak / mu calibration (docs/PROPOSAL_FOLD_OFFSET.md, docs/AUDIT_2026-11.md §23).

Runs on the generated macro netlist (netlists/digital_gf180mcu) inside ic-design:latest; scratch
variants for the timer tuning go to results/rev13/netlists (never committed).

Stages:
  tune     reset maps with the peak trim off (word 29 = 0) against C_TMR0: the value for mu = MU_TARGET
  lsb      reset maps against the peak-trim code (both branches): mV per unit, the reset codes for a
           PEAK_TARGET_MV peak, mu against the code
  mvcode   the coarse comparison's threshold against the trim-DAC code, with a zero input (CAL_Z) and
           with +-X_MV on the bank: mV per DAC code; the default word-30 peak target
  t2       the second fold from a bank at the peak target with q = 1 (mu = MU_TARGET): the default
           word-30 second-fold target
  cal      closed-loop calibration (--which all | corners | mc | pex): the real RTL (tests/rtl/tb_timeline.sv +caldec) makes every
           successive-approximation decision from ngspice decks of its own folds and comparisons
           (one decision per step), after the word-28 zero code is found by bisection; on the nominal
           netlist at typical and the extreme corners, and on Monte Carlo dies (results/mismatch dies
           rebuilt from this netlist); pex: the extracted macro (layout/pex) at tt / ss / ff
  verify   reset maps of every calibrated case with its codes applied manually: mu, peak, apex jump
  report   results/rev13/README.md
  python3 scripts/study_rev13.py --stage tune|lsb|mvcode|t2|cal|verify|report [--jobs N]
"""
from __future__ import annotations
import argparse
import concurrent.futures as futures
import json
import os
from pathlib import Path
import re
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import study_mu_control as s  # noqa: E402

OUT = ROOT / "results/rev13"
NETS = OUT / "netlists"
NET = s.NET / "chaotic_rng_analog.spice"
PEX = ROOT / "layout/pex/chaotic_rng_analog_pex.spice"   # post-layout (layout/pex/run_pex.sh)
MU_TARGET = 1.60
PEAK_TARGET_MV = 50.0
X_MV = 30.0
TUNE_C = ("120f", "140f", "161f", "185f", "210f")
LSB_CODES = (-40, -20, 0, 20, 40)
N_DIES = 30

_ngspice = s.ngspice


def _ngspice_threaded(deck_text, *a, **k):
    """Every deck of this study: RNG_SPICE_THREADS OpenMP threads (default 1)."""
    n = os.environ.get("RNG_SPICE_THREADS", "1")
    return _ngspice(deck_text.replace("set num_threads=1", f"set num_threads={n}"), *a, **k)


s.ngspice = _ngspice_threaded


def word29(c0=0, c1=0, en=1, pcal=0, mcal=0):
    return f"{(mcal << 18) | (pcal << 17) | (en << 16) | ((c1 & 0xff) << 8) | (c0 & 0xff):x}"


def word31(c2=0, c3=0):
    """Word 31: the codes for folds reading bank 1 ({q=1, q=0})."""
    return f"{((c3 & 0xff) << 8) | (c2 & 0xff):x}"


def J(name):
    p = OUT / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def jdump(name, obj):
    (OUT / f"{name}.json").write_text(json.dumps(obj, indent=1))


# ------------------------------------------------------------------ return maps with words 29/30
def setup():
    import study_slope_control as ssc
    ssc.cg.CLOCK_NS = ssc.CLOCK
    ssc.cg.TIMING.clear(); ssc.cg.TIMING.update(ssc.TIMING)
    s.WORK = OUT / "work"; s.WORK.mkdir(parents=True, exist_ok=True)
    s.EXE = ssc.cg.compile_timeline(s.WORK)


def base_sp(**k):
    sp = dict(label="r13", corner="typical", rc="typical", vdd=3.3, temp=25, coarse=4, fine=16, steer=None, bs=0,
              rs=0, vext=1.2, timer="9", mu="10", iter1=False, net=str(NET), peak=None)
    sp.update(k)
    return sp


def _extra(sp):
    e = {} if sp.get("peak") is None else dict(peak=sp["peak"])
    if sp.get("peak1") is not None:
        e["peak1"] = sp["peak1"]
    if sp.get("pcal") is not None:            # word 30 (its [23:20] branch skew acts in operation)
        e["pcal"] = sp["pcal"]
    return e


def map_point(job):
    """s.map_job with word 29 (sp['peak'], hex; None = reset value) passed to the timeline."""
    import study_slope_control as ssc
    sp, x = job
    cg = ssc.cg
    os.environ["RNG_VREF_EXT"] = str(sp["vext"])
    q = int(x > 0)
    it = sp.get("dir", 0)
    rows = cg.timeline(s.EXE, s.WORK, [q << 1 | 1] * (it + 1), mode=1, update=1, tails=ssc.TIMING["tails"],
                       timer=sp["timer"], mu=sp["mu"], ctrim=sp.get("ctrim", "0"), **_extra(sp))
    src, dst = ("B1", "B0") if it else ("B0", "B1")
    start, stop = cg.first(rows, "GUARD", it), cg.first(rows, "COMMIT", it)
    vcm = sp["vdd"] / 2
    ic = {f"{src}P": vcm + x / 2, f"{src}N": vcm - x / 2}
    tt = lambda c: ssc.CLOCK * (c - start)
    cap = cg.first(rows, "C_CAPTURE", it)
    m = [("xsrc", f"v({src}P,{src}N)", tt(cg.first(rows, "C_EVAL", it))),
         ("lp", "v(LATCH_P)", tt(cap) - .1), ("ln", "v(LATCH_N)", tt(cap) - .1),
         ("xnext", f"v({dst}P,{dst}N)", tt(stop) - .1)]
    text = cg.deck(rows, start, stop + 1, ic, None, measures=m)
    text = re.sub(r"\.tran \.5n (\S+) 0 \S+", rf".tran .5n \1 0 {s.TRAN_MAX}", text)
    text = ssc.adapt(text, sp["vdd"])
    v = s.ngspice(text, Path(sp["net"]), sp["corner"], sp["rc"], sp["temp"])
    return dict(x=x, xsrc=v["xsrc"], xnext=v["xnext"], q_rtl=q, q_circuit=int(v["lp"] > v["ln"]),
                coarse_valid=abs(v["lp"] - v["ln"]) > 0.75 * sp["vdd"], inject_a=0)


def pregen(sps, xs):
    import study_slope_control as ssc
    for sp in sps:                         # timelines are cached files: generate serially
        for q in sorted({int(x > 0) for x in xs}):
            ssc.cg.timeline(s.EXE, s.WORK, [q << 1 | 1] * (sp.get("dir", 0) + 1), mode=1, update=1,
                            tails=ssc.TIMING["tails"], timer=sp["timer"], mu=sp["mu"], ctrim=sp.get("ctrim", "0"),
                            **_extra(sp))


def maps(pool, sps, xs=None):
    import study_mismatch as mm
    from study_post_layout import fit
    xs = xs or s.XS
    pregen(sps, xs)
    res = list(pool.map(map_point, [(sp, x) for sp in sps for x in xs], chunksize=1))
    out = []
    for i, sp in enumerate(sps):
        rows = res[i * len(xs):(i + 1) * len(xs)]
        out.append(dict(sp, fit=fit(rows), branch=mm.branch_fit(rows),
                        points=[(r["x"], r["xsrc"], r["xnext"], r["q_circuit"]) for r in rows]))
    return out


# ------------------------------------------------------------------ stages
def stage_tune(pool):
    sps = []
    for c in TUNE_C:
        net = s.variant(f"r13_ctmr0_{c}", {"C_TMR0": c}) if c != "161f" else NET
        sps.append(base_sp(net=str(net), peak=word29(en=0), c_tmr0=c))
    res = maps(pool, sps)
    c = np.array([float(r["c_tmr0"][:-1]) for r in res]); mu = np.array([r["fit"]["effective_slope"] for r in res])
    best = float(np.interp(MU_TARGET, mu, c))
    jdump("tune", dict(maps=[{k: v for k, v in r.items() if k != "points"} for r in res], c_tmr0_for_target=best))
    print(f"tune: C_TMR0 for mu {MU_TARGET}: {best:.1f} fF; mu {dict(zip(c.tolist(), mu.tolist()))}")


def stage_lsb(pool):
    sps = [base_sp(peak=word29(c, c), code=c) for c in LSB_CODES]
    res = maps(pool, sps)
    codes = np.array([r["code"] for r in res]); pk = np.array([r["fit"]["offset_mV"] for r in res])
    lsb, p0 = np.polyfit(codes, pk, 1)
    reset = int(round((PEAK_TARGET_MV - p0) / lsb))
    jdump("lsb", dict(maps=[{k: v for k, v in r.items() if k != "points"} for r in res], lsb_mV=float(lsb),
                      peak_at_0=float(p0), reset_code=reset))
    print(f"lsb: {lsb:.3f} mV/unit, peak at 0 {p0:.2f} mV, reset code {reset}")


def coarse_x(job):
    """Coarse decision with the bank at x (V) and the trim DAC at `code` (word 28 manual)."""
    x, code = job
    sp = base_sp(ctrim=f"{(1 << 10) | (code & 0x3ff):x}")
    return map_point((sp, x))["q_circuit"]


def bisect(pool_unused, f, lo=-250, hi=250):
    """Largest code with decision 1 (decision 1 at lo, 0 at hi)."""
    if not (f(lo) == 1 and f(hi) == 0):
        return None
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if f(mid):
            lo = mid
        else:
            hi = mid
    return lo


def thr_job(x):
    import study_slope_control as ssc
    if x == 0:   # true zero through CAL_Z, as the word-28 calibration
        return x, bisect(None, lambda c: s.coarse_decision(str(NET), "typical", "typical", c))
    # pregenerate is not needed: timelines are cached per code
    return x, bisect(None, lambda c: coarse_x((x, c)))


def stage_mvcode(pool):
    xs = (0.0, X_MV * 1e-3, -X_MV * 1e-3, 2 * X_MV * 1e-3)
    res = dict(pool.map(thr_job, xs))
    d0 = res[0.0]
    pts = [(x * 1e3, res[x]) for x in xs if res[x] is not None]
    slope = float(np.polyfit([p[1] for p in pts], [p[0] for p in pts], 1)[0])    # mV per code
    target = int(round(PEAK_TARGET_MV / slope))
    jdump("mvcode", dict(thresholds={str(k): v for k, v in res.items()}, mV_per_code=slope, zero_code=d0,
                         peak_target_code=target))
    print(f"mvcode: thresholds {res}; {slope:.4f} mV/code; peak target {target} codes")


def stage_t2(pool):
    lsb = J("lsb")
    code = lsb["reset_code"]
    sps = [base_sp(peak=word29(code, code))]
    res = maps(pool, sps)[0]
    # the second fold from a bank at the actual peak (q = 1)
    p = res["fit"]["offset_mV"] * 1e-3
    pt = map_point((base_sp(peak=word29(code, code)), p))
    mv = J("mvcode")["mV_per_code"]
    jdump("t2", dict(reset_map={k: v for k, v in res.items() if k != "points"}, x1_mV=p * 1e3,
                     x2_mV=pt["xnext"] * 1e3, t2_code=int(round(pt["xnext"] * 1e3 / mv))))
    print(f"t2: mu {res['fit']['effective_slope']:.4f}, peak {p*1e3:.2f} mV -> x2 {pt['xnext']*1e3:.2f} mV "
          f"= {pt['xnext']*1e3/mv:.1f} codes")


# ------------------------------------------------------------------ closed-loop calibration
LOG2 = 0          # one decision per step (noiseless SPICE)


def cal_words():
    w30 = J("defaults")
    return w30


def decision_deck(rows, corner, rc, temp, net):
    """The last calibration decision in `rows`: from the PRESET of its fold from zero (CAL_Z high)
    to its C_CAPTURE. Returns (decision, bank values)."""
    import study_slope_control as ssc
    cg = ssc.cg
    P = cg.PHASES
    cap = max(r[0] for r in rows if r[2] == P["C_CAPTURE"])
    zero_presets = [r[0] for r in rows if r[0] < cap and r[2] == P["PRESET"] and (r[1] >> 91) & 1]
    start = zero_presets[-1]
    while any(r[0] == start - 1 and r[2] == P["PRESET"] and (r[1] >> 91) & 1 for r in rows):
        start -= 1
    tt = lambda c: ssc.CLOCK * (c - start)
    m = [("lp", "v(LATCH_P)", tt(cap) - .1), ("ln", "v(LATCH_N)", tt(cap) - .1),
         ("x0", "v(B0P,B0N)", tt(cap) - .1), ("x1", "v(B1P,B1N)", tt(cap) - .1)]
    text = cg.deck(rows, start, cap + 1, {}, None, measures=m)
    text = re.sub(r"\.tran \.5n (\S+) 0 \S+", rf".tran .5n \1 0 {s.TRAN_MAX}", text)
    text = ssc.adapt(text, 3.3)
    # RNG_SPICE_THREADS: ngspice OpenMP threads per deck (the post-layout decks are sequential
    # within a calibration, so threads, not jobs, use the machine)
    text = text.replace("set num_threads=1", f"set num_threads={os.environ.get('RNG_SPICE_THREADS', '1')}")
    v = s.ngspice(text, Path(net), corner, rc, temp)
    return int(v["lp"] > v["ln"]), v["x0"], v["x1"]


def cal_job(job):
    """One full closed-loop calibration: word-28 zero code by bisection, then the RTL's own search."""
    import study_slope_control as ssc
    cg = ssc.cg
    tag, net, corner, rc, temp = job
    d = defaults()
    work = OUT / "work" / f"cal_{tag}"
    work.mkdir(parents=True, exist_ok=True)
    zfile = work / "zero.txt"                 # the word-28 zero code, kept for a resumed run
    if zfile.exists() and os.environ.get("RNG_CAL_RESUME"):
        zero = int(zfile.read_text())
    else:
        zero = bisect(None, lambda c: s.coarse_decision(net, corner, rc, c, temp=temp))
        if zero is None:
            return dict(tag=tag, error="no coarse zero within +-250 codes")
        zfile.write_text(f"{zero}\n")
    decisions, banks = [], []
    # resume: caldec_<n>.hex holds the n decisions made before step n (plus a placeholder)
    done = sorted(int(f.stem.split("_")[1]) for f in work.glob("caldec_*.hex"))
    if done and os.environ.get("RNG_CAL_RESUME"):
        decisions = [int(x) for x in (work / f"caldec_{done[-1]}.hex").read_text().split()][:done[-1]]
    w28 = f"{(1 << 10) | (zero & 0x3ff):x}"
    w29 = word29(d["reset_code"], d["reset_code"], en=1, pcal=1, mcal=int(os.environ.get("RNG_CAL_MU", "1")))
    w30 = f"{(LOG2 << 16) | ((d['t2_code'] & 0xff) << 8) | (d['peak_target_code'] & 0xff):x}"
    if os.environ.get("RNG_W30_PEAK"):        # explicit targets (post-layout scale), codes; [23:20] branch skew
        skew = int(os.environ.get("RNG_W30_SKEW", "0"))
        w30 = ((skew & 0xf) << 20) | (LOG2 << 16) | ((int(os.environ["RNG_W30_T2"]) & 0xff) << 8)
        w30 = f"{w30 | (int(os.environ['RNG_W30_PEAK']) & 0xff):x}"
    for n in range(len(decisions), 400):
        dec = work / f"caldec_{n}.hex"
        dec.write_text("".join(f"{b}\n" for b in decisions + [0]))
        args = dict(mode=1, update=1, tails=ssc.TIMING["tails"], timer="9", mu="10", ctrim=w28, peak=w29, pcal=w30,
                    from_start="1", caldec=str(dec), calstop=str(len(decisions) + 1))
        plus = [f"+{k}={v}" for k, v in {**ssc.TIMING, **args}.items()] + [f"+half={ssc.CLOCK / 2}"]
        trace = work / f"trace_{n}.txt"
        import subprocess
        proc = subprocess.run(["vvp", str(s.EXE), f"+decisions={work / 'dummy.hex'}", f"+trace={trace}",
                               "+iterations=1", *plus], capture_output=True, text=True, timeout=600)
        if "CALDONE" in proc.stdout:
            m = re.search(r"CALDONE ptrim (\w+) mucal (\w+) comparisons (\d+) ptrim1 (\w+)", proc.stdout)
            pt, mc, p1 = int(m[1], 16), int(m[2], 16), int(m[4], 16)
            sx = lambda v: v - 256 * (v > 127)
            c0, c1, c2, c3 = sx(pt & 0xff), sx((pt >> 8) & 0xff), sx(p1 & 0xff), sx((p1 >> 8) & 0xff)
            return dict(tag=tag, net=net, corner=corner, rc=rc, temp=temp, zero=zero, c0=c0, c1=c1, c2=c2, c3=c3, w30=w30,
                        coarse=(mc >> 5) & 7, fine=mc & 31, comparisons=int(m[3]), decisions=decisions, banks=banks)
        if "PASS timeline calibration comparison" not in proc.stdout:
            return dict(tag=tag, error=proc.stdout[-1500:] + proc.stderr[-1500:])
        rows = []
        for line in trace.read_text().split("\n"):
            if line:
                c, g, p, t, i = line.split()
                rows.append((int(c), int(g, 16), int(p), int(t), int(i)))
        b, x0, x1 = decision_deck(rows, corner, rc, temp, net)
        decisions.append(b); banks.append((x0, x1))
    return dict(tag=tag, error="no CALDONE after 400 comparisons")


def defaults():
    lsb, mv, t2 = J("lsb"), J("mvcode"), J("t2")
    return dict(reset_code=lsb["reset_code"], peak_target_code=mv["peak_target_code"], t2_code=t2["t2_code"],
                mV_per_code=mv["mV_per_code"])


def mc_nets():
    """Monte Carlo dies of this netlist: the study_mismatch construction on the revision-13 export."""
    import study_mismatch as mm
    mm.NETS = NETS
    base = mm.mc_base()                     # reads s.NET/chaotic_rng_analog.spice (revision 13)
    out = {}
    for seed in range(1, N_DIES + 1):
        p = NETS / f"die{seed}.spice"
        p.write_text(f"* Monte Carlo die {seed} (revision 13)\n.options seed={seed}\n.param sw_stat_mismatch=1\n" + base)
        out[f"mc{seed}"] = p
    return out


def stage_cal(pool, which):
    import subprocess
    (OUT / "work" / "dummy.hex").write_text("3\n")
    jobs = []
    if which in ("all", "corners"):
        for c, r, t in (("typical", "typical", 25), ("ss", "ss", 25), ("ff", "ff", 25),
                        ("typical", "typical", -40), ("typical", "typical", 125)):
            jobs.append((f"{c}_{r}_{t}", str(NET), c, r, t))
    if which == "pex":                    # post-layout: the extracted macro at tt / ss / ff
        for c in ("typical", "ss", "ff"):
            jobs.append((f"pex_{c}", str(PEX), c, c, 25))
    if which == "pexfull":                # post-layout, peak and mu with the branch skew (RNG_W30_SKEW)
        for c in ("typical", "ss", "ff"):
            jobs.append((f"pexfull_{c}", str(PEX), c, c, 25))
    if which == "pexpeak":                # post-layout, peak calibration only (RNG_CAL_MU=0)
        for c in ("typical", "ss", "ff"):
            jobs.append((f"pexpeak_{c}", str(PEX), c, c, 25))
    if which in ("all", "mc"):
        for tag, p in mc_nets().items():
            jobs.append((tag, str(p), "typical", "typical", 25))
    t0 = time.time()
    res = list(pool.map(cal_job, jobs))
    old = {r["tag"]: r for r in (J("cal") or [])}
    old.update({r["tag"]: r for r in res})
    jdump("cal", list(old.values()))
    print(f"cal: {len(jobs)} calibrations, {time.time() - t0:.0f}s; errors: {[r['tag'] for r in res if 'error' in r]}")


def stage_verify(pool, which="all"):
    cal = [r for r in J("cal") if "error" not in r and (which == "all" or r["tag"].startswith(which))]
    sps = []
    d = defaults()
    for r in cal:
        # word 30 as calibrated (its branch skew acts on the calibration targets only; recorded); skew 0 on
        # the schematic, whose calibration leaves no systematic jump (the skew is a layout term)
        skew = int(r.get("w30", "0"), 16) >> 20 & 0xf     # as calibrated (it acts on the targets only)
        w30 = f"{((skew & 0xf) << 20) | 0x04e61f:x}"
        for it, sfx in ((0, ""), (1, "|b1")):    # the fold reading bank 0, then the fold reading bank 1
            sps.append(base_sp(net=r["net"], corner=r["corner"], rc=r["rc"], temp=r["temp"], tag=r["tag"] + sfx,
                               peak=word29(r["c0"], r["c1"]), peak1=word31(r.get("c2", r["c0"]), r.get("c3", r["c1"])),
                               timer=f"{1 | r['coarse'] << 1:x}", mu=f"{r['fine']:x}", coarse=r["coarse"],
                               fine=r["fine"], dir=it, pcal=w30, skew=skew))
            # the same case at the reset codes and timer, no calibration
            sps.append(base_sp(net=r["net"], corner=r["corner"], rc=r["rc"], temp=r["temp"],
                               tag=r["tag"] + "|reset" + sfx, peak=word29(d["reset_code"], d["reset_code"]),
                               peak1=word31(d["reset_code"], d["reset_code"]), dir=it, pcal=w30, skew=skew))
    res = maps(pool, sps)
    old = {r["tag"]: r for r in (J("verify") or [])}
    old.update({r["tag"]: r for r in res})            # with the map points (return-map plots)
    jdump("verify", list(old.values()))


# ------------------------------------------------------------------ report
def st(v):
    v = np.array(v, dtype=float)
    return f"{v.mean():.3f} ± {v.std(ddof=1):.3f} (range {v.min():.3f} … {v.max():.3f}, N = {len(v)})"


def report():
    L = ["# Revision 13: fold calibration, peak trim and closed-loop calibration", "",
         "Generated by `scripts/study_rev13.py` (`docs/AUDIT_2026-11.md` §23) on the generated macro netlist",
         "(`netlists/digital_gf180mcu`, schematic). Return maps: RTL timelines at the 20 MHz reset timing, maximum",
         "step 0.1 ns, legacy bias, coarse 4 / fine 16 unless calibrated. mu = effective slope; peak = fit offset.", ""]
    t = J("tune")
    if t:
        L += ["## Timer: C_TMR0 against mu (peak trim off)", "", "| C_TMR0 | mu | peak (mV) |", "|---|---|---|"]
        L += [f"| {m['c_tmr0']} | {m['fit']['effective_slope']:.4f} | {m['fit']['offset_mV']:.2f} |" for m in t["maps"]]
        L += ["", f"C_TMR0 for mu {MU_TARGET}: {t['c_tmr0_for_target']:.1f} fF.", ""]
    lsb = J("lsb")
    if lsb:
        L += ["## Peak trim (both branches, nominal)", "", "| code | mu | peak (mV) | apex jump (mV) | fit rms (mV) |",
              "|---|---|---|---|---|"]
        L += [f"| {m['code']} | {m['fit']['effective_slope']:.4f} | {m['fit']['offset_mV']:.2f} | "
              f"{m['branch']['jump_mV']:.2f} | {m['fit']['rms_residual_mV']:.3f} |" for m in lsb["maps"]]
        L += ["", f"{lsb['lsb_mV']:.3f} mV per unit; peak {lsb['peak_at_0']:.2f} mV untrimmed; reset code "
                  f"{lsb['reset_code']} on both branches (peak {PEAK_TARGET_MV:.0f} mV).", ""]
    mv = J("mvcode")
    if mv:
        L += ["## Trim-DAC scale at the coarse comparison", "",
              f"Thresholds (largest code with decision 1) against the bank input: {mv['thresholds']} (mV: codes; "
              f"0 = the CAL_Z zero). {mv['mV_per_code']:.4f} mV per code; peak target {mv['peak_target_code']} codes.", ""]
    t2 = J("t2")
    if t2:
        L += ["## Second-fold target", "", f"Reset map: mu {t2['reset_map']['fit']['effective_slope']:.4f}, peak "
              f"{t2['reset_map']['fit']['offset_mV']:.2f} mV. The second fold from {t2['x1_mV']:.2f} mV gives "
              f"{t2['x2_mV']:.2f} mV = {t2['t2_code']} codes (word 30 [15:8]).", ""]
    cal = J("cal")
    ver = {r["tag"]: r for r in (J("verify") or [])}
    if cal:
        L += ["## Closed-loop calibration (RTL decisions from SPICE)", "",
              "Each search decision is the transistor-level result of the RTL's own fold(s) and comparison",
              "(one decision per step); the word-28 zero code first, by bisection. Verified by reset maps with the",
              "calibrated codes applied (*after*) against the reset codes (*before*).", "",
              "Codes: bank 0 q0 / q1 (word 29) · bank 1 q0 / q1 (word 31). Each map is one fold direction",
              "(B0→B1 reads bank 0, B1→B0 reads bank 1).", "",
              "Post-layout cases (the extracted macro, `layout/pex`, word-30 targets 31 codes peak): `pex_*` peak and",
              "mu, second-fold target -26, no branch skew (mu came out 1.78-1.80: the target was revised);",
              "`pexpeak_*` peak only with branch skew 5; **`pexfull_*` the final configuration: peak and mu, second-fold",
              "target -20, branch skew 5 (word 30 = 0x54EC1F)**. Schematic cases: word-30 targets at the schematic",
              "DAC scale, two codes (revision 13 before word 31).", "",
              "| case | zero | codes | timer c / f | comparisons | direction | mu before → after | peak before → after (mV) | jump before → after (mV) |",
              "|---|---|---|---|---|---|---|---|---|"]
        for r in cal:
            if "error" in r:
                L.append(f"| {r['tag']} | error: {r['error'][:80]} |"); continue
            f = lambda m, k: (f"{m['fit'][k]:.3f}" if m else "—")
            jb = lambda m: (f"{m['branch']['jump_mV']:.1f}" if m else "—")
            codes = f"{r['c0']} / {r['c1']}" + (f" · {r['c2']} / {r['c3']}" if "c2" in r else "")
            for sfx, dname in (("", "B0→B1"), ("|b1", "B1→B0")):
                a, b = ver.get(r["tag"] + sfx), ver.get(r["tag"] + "|reset" + sfx)
                if sfx and not (a or b):
                    continue
                L.append(f"| {r['tag']} | {r['zero']} | {codes} | {r['coarse']} / {r['fine']} | {r['comparisons']} | {dname} | "
                         f"{f(b, 'effective_slope')} → {f(a, 'effective_slope')} | {f(b, 'offset_mV')} → {f(a, 'offset_mV')} | "
                         f"{jb(b)} → {jb(a)} |")
        mc = [r for r in cal if r["tag"].startswith("mc") and "error" not in r and r["tag"] in ver]
        if mc:
            g = lambda tag, f: [f(ver[r["tag"] + tag]) for r in mc if r["tag"] + tag in ver]
            L += ["", f"**Monte Carlo, {len(mc)} dies.**", "",
                  f"- mu before: {st(g('|reset', lambda m: m['fit']['effective_slope']))}",
                  f"- mu after: {st(g('', lambda m: m['fit']['effective_slope']))}",
                  f"- peak before (mV): {st(g('|reset', lambda m: m['fit']['offset_mV']))}",
                  f"- peak after (mV): {st(g('', lambda m: m['fit']['offset_mV']))}",
                  f"- apex jump before (mV): {st(g('|reset', lambda m: m['branch']['jump_mV']))}",
                  f"- apex jump after (mV): {st(g('', lambda m: m['branch']['jump_mV']))}",
                  f"- codes: {st([r[k] for r in mc for k in ('c0', 'c1')])}; at ±127: "
                  f"{sum(abs(r[k]) >= 127 for r in mc for k in ('c0', 'c1'))}",
                  f"- timer coarse / fine: {[(r['coarse'], r['fine']) for r in mc]}", ""]
    (OUT / "README.md").write_text("\n".join(L) + "\n")
    print(f"wrote {OUT / 'README.md'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", required=True)
    ap.add_argument("--which", default="all", help="cal: all | corners | mc")
    ap.add_argument("--jobs", type=int, default=60)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True); NETS.mkdir(parents=True, exist_ok=True)
    if a.stage == "report":
        return report()
    setup()
    s.VAR = NETS
    with futures.ProcessPoolExecutor(a.jobs) as pool:
        t0 = time.time()
        {"tune": lambda: stage_tune(pool), "lsb": lambda: stage_lsb(pool), "mvcode": lambda: stage_mvcode(pool),
         "t2": lambda: stage_t2(pool), "cal": lambda: stage_cal(pool, a.which),
         "verify": lambda: stage_verify(pool, a.which)}[a.stage]()
        print(f"{a.stage}: {time.time() - t0:.0f}s", flush=True)
    report()


if __name__ == "__main__":
    main()
