#!/usr/bin/env python3
"""Does a longer trim-DAC unit transistor cost speed?  (design study)

Variants scale the DAC unit current source (MI in DAC_SLICE/DAC_FIXED_PLUS)
and the bias mirror unit (XMBT) together: W = k*WN_UNIT, L = k*LMIN (W/L
unchanged). At L = 0.28 um the unit current relies on DIBL (diode at ~0.44 V,
units at ~1.65 V), so longer units carry less current; each variant's XMBT
multiplicity is therefore retuned so the unit current stays at the k=1 value.

For every variant this measures
  dc       BINARY_TRIM_DAC all-code sweep (unit current, INL/DNL, nominal)
  gm       unit gm/Id at its operating point (for the mismatch estimate)
  timing   in-circuit DAC strength: the LP->LN injection that balances codes
           -100, 0, +100 in the real entropy decision, replayed from RTL gate
           timelines (characterize_gf180.py machinery) at several
           (settle, eval) cycle settings, from the default down to very short.
  mismatch analytic Monte Carlo of the DAC transfer with independent unit
           mismatch from the PDK model (fets_mm: sigma_Vth, sigma_k scale with
           1/sqrt(Leff*Weff)). SPICE Monte Carlo is not used: one MULT=m
           instance draws a single mismatch sample for all m units.

Criterion: a variant is "no slower" if, at every timing where k=1 still
resolves, its balancing currents equal k=1's within 0.5 code.
Writes results/dac_unit_length/<run>/summary.json and latest.json.
"""
from __future__ import annotations

import argparse, concurrent.futures as futures, json, math, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import characterize_gf180 as cg  # noqa: E402
from spice_results import Trace, dac_checks  # noqa: E402

NET = ROOT / "netlists/digital_gf180mcu"
CODES = (-100, 0, 100)
TIMINGS = ((64, 256), (16, 64), (4, 16), (1, 8))  # (settle, eval) cycles; RTL minimum eval = 8
UNIT_A = 26.58e-9  # calibrated amps per code at k=1 (results/calibration/gf180_fit.json)


def make_variant(k: int, out: Path, mbt: int = 1024) -> Path:
    d = out / f"k{k}"
    d.mkdir(parents=True, exist_ok=True)
    for f in ("gf180_models.inc", "analog_manifest.json", "tb_dac_sweep.spice"):
        shutil.copy(NET / f, d)
    text = (NET / "chaotic_rng_analog.spice").read_text()
    new, n = re.subn(r"^(X(?:MI|MBT) \S+ BT VSS VSS GF180_NMOS) W=\{WN_UNIT\} L=\{LMIN\}",
                     rf"\1 W={{{k}*WN_UNIT}} L={{{k}*LMIN}}", text, flags=re.M)
    if n != 3:
        raise SystemExit(f"expected 3 unit lines (2x MI, XMBT), replaced {n}")
    new, n = re.subn(r"^(XMBT .*) MULT=\{1024\}$", rf"\1 MULT={{{mbt}}}", new, flags=re.M)
    if n != 1:
        raise SystemExit("XMBT multiplicity line not found")
    (d / "chaotic_rng_analog.spice").write_text(new)
    return d


def ngspice(cwd: Path, deck: str, name: str, timeout=600) -> str:
    (cwd / name).write_text(deck)
    p = subprocess.run(["ngspice", "-b", name], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stdout[-2000:] + p.stderr[-2000:])
    return p.stdout


def dc_job(d: Path):
    ngspice(d, (d / "tb_dac_sweep.spice").read_text(), "tb_dac_sweep.spice")
    t = Trace.read(d / "tb_dac_sweep.csv")
    rows = list(zip(t["v(code)"], t["v(enable)"], t["i(vlp)"], t["i(vln)"]))
    en = [(int(round(c)), p, n) for c, e, p, n in rows if e > .5]
    dis = [(int(round(c)), p, n) for c, e, p, n in rows if e < .5 and int(round(c)) in (-200, 0, 200)]
    r = dac_checks(en, dis)
    return dict(passed=r["passed"], metrics=r["metrics"],
                worst=dict((c["name"], c.get("value")) for c in r["checks"] if "value" in c))


def gm_job(d: Path, k: int):
    """gm/Id of one unit at the real BT, drain at VCM, by +/-1 mV gate steps."""
    deck = f"""gm
.include gf180_models.inc
.include chaotic_rng_analog.spice
VDD VDD 0 3.3
XBIAS VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4
EP GP 0 BT 0 1
VP GPP GP 1m
VN GN GP -1m
VD0 D0 0 1.65
VD1 D1 0 1.65
VD2 D2 0 1.65
X0 D0 GP 0 0 GF180_NMOS W={{{k}*WN_UNIT}} L={{{k}*LMIN}} MULT=1
X1 D1 GPP 0 0 GF180_NMOS W={{{k}*WN_UNIT}} L={{{k}*LMIN}} MULT=1
X2 D2 GN 0 0 GF180_NMOS W={{{k}*WN_UNIT}} L={{{k}*LMIN}} MULT=1
.op
.control
run
print v(BT) i(VD0) i(VD1) i(VD2)
quit
.endc
.end
"""
    out = ngspice(d, deck, "gm.spice")
    val = {m.group(1).lower(): float(m.group(2)) for m in re.finditer(r"^(\S+)\s*=\s*(\S+)", out, re.M)}
    i0, ip, im = -val["i(vd0)"], -val["i(vd1)"], -val["i(vd2)"]
    return dict(bt_V=val["v(bt)"], unit_A=i0, gm_over_id=(ip - im) / 2e-3 / i0)


def decision(exe, work, scratch, code, inject, settle, eval_c):
    rows = cg.timeline(exe, work, [3], mode=1, w0=code * 256, settle=settle, eval=eval_c)
    start, stop = cg.first(rows, "GUARD", 0), cg.first(rows, "E_RELEASE", 0)
    t = lambda c: 2.0 * (c - start)
    inj = [(t(cg.first(rows, "E_ROUTE", 0)), t(stop), inject)]
    ic = {"B0P": cg.VCM, "B0N": cg.VCM}
    cap = cg.first(rows, "E_CAPTURE", 0)
    m = [("lp", "v(LATCH_P)", t(cap) - .1), ("ln", "v(LATCH_N)", t(cap) - .1)]
    text = cg.deck(rows, start, stop, ic, inj, m)
    if os.environ.get("STUDY_GEAR") == "1":  # trapezoidal ringing check
        text = text.replace(".tran", ".options method=gear\n.tran", 1)
    v = cg.run_deck(text, scratch)
    if abs(v["lp"] - v["ln"]) < 2.5:
        return None
    return int(v["lp"] > v["ln"])


def balance_job(args):
    """Bisection on the LP->LN injection that flips the entropy decision."""
    netdir, exe, work, k, code, settle, eval_c, steps = args
    cg.NETLIST = netdir
    scratch = Path(tempfile.mkdtemp(prefix=f"k{k}_", dir=work.parent / "decks"))
    span = float(os.environ.get("STUDY_SPAN_A", "1.5e-6"))
    lo, hi = code * UNIT_A - span, code * UNIT_A + span
    base = dict(k=k, code=code, settle=settle, eval=eval_c)
    try:
        d_lo = decision(exe, work, scratch, code, lo, settle, eval_c)
        d_hi = decision(exe, work, scratch, code, hi, settle, eval_c)
        if d_lo is None or d_hi is None:
            return base | dict(status="unresolved")
        if d_lo == d_hi:
            return base | dict(status="outside_bracket", bracket=[lo, hi])
        for _ in range(steps):
            mid = .5 * (lo + hi)
            d = decision(exe, work, scratch, code, mid, settle, eval_c)
            if d is None:
                return base | dict(status="unresolved")
            lo, hi = (mid, hi) if d == d_lo else (lo, mid)
        return base | dict(status="ok", balance_A=.5 * (lo + hi), resolution_A=hi - lo)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def mismatch_mc(k, gm_over_id, trials=4000, seed=1):
    """DAC transfer with independent per-unit mismatch (PDK fets_mm law)."""
    w, l = k * 1e-6, k * .28e-6
    root_area = math.sqrt((l - 1.5e-7) * (w + 1e-7))
    s_vth = .7071 * .007148e-6 / root_area
    s_k = .7071 * .007008e-6 / root_area
    s_unit = math.hypot(gm_over_id * s_vth, s_k)  # relative unit-current sigma
    rng = np.random.default_rng(seed)
    codes = np.arange(-200, 201)
    off = codes + 256
    bits = (off[:, None] >> np.arange(9)) & 1          # 1 -> unit steered to LN (SN)
    dnl_mid, inl_max, mono = [], [], 0
    for _ in range(trials):
        u = 1 + s_unit * rng.standard_normal(512)       # 511 slice units + fixed
        bit_i = np.array([u[(1 << b) - 1:(1 << (b + 1)) - 1].sum() for b in range(9)])
        fixed = u[511]
        i_ln = bits @ bit_i
        i_lp = (1 - bits) @ bit_i + fixed
        diff = i_lp - i_ln                                 # ideal: -2*code units
        step = -np.diff(diff) / 2                          # ideal +1 per code
        dnl = step - 1
        g = np.polyfit(codes, -diff / 2, 1)                # endpoint-free best fit
        inl = -diff / 2 - np.polyval(g, codes)
        dnl_mid.append(dnl[199])                           # code -1 -> 0 (major carry)
        inl_max.append(np.abs(inl).max())
        mono += bool((step <= 0).any())
    return dict(unit_sigma_rel=s_unit, sigma_vth_V=s_vth, sigma_k_rel=s_k,
                dnl_major_carry_sigma_lsb=float(np.std(dnl_mid)),
                inl_max_after_gain_offset_median_lsb=float(np.median(inl_max)),
                inl_max_after_gain_offset_p95_lsb=float(np.percentile(inl_max, 95)),
                p_non_monotonic=mono / trials, trials=trials)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ks", type=int, nargs="+", default=[1, 2, 3, 4])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--steps", type=int, default=18)
    ap.add_argument("--gear", action="store_true", help="Gear integration (checks trapezoidal ringing)")
    ap.add_argument("--span", type=float, default=1.5e-6, help="bisection half-window around code*26.58 nA")
    a = ap.parse_args()
    os.environ["STUDY_GEAR"] = "1" if a.gear else "0"
    os.environ["STUDY_SPAN_A"] = str(a.span)
    out = ROOT / "results/dac_unit_length"
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    work = run / "timelines"; work.mkdir(); (run / "decks").mkdir()
    exe = cg.compile_timeline(run)
    for s, e in TIMINGS:  # pre-generate cached RTL timelines serially
        for c in CODES:
            cg.timeline(exe, work, [3], mode=1, w0=c * 256, settle=s, eval=e)
    dirs, mbt = {}, {}
    i_ref = gm_job(make_variant(1, run / "netlists"), 1)["unit_A"]
    for k in a.ks:  # retune the XMBT mirror ratio to the k=1 unit current (2 passes)
        mbt[k] = 1024
        for _ in range(2 if k != 1 else 0):
            i = gm_job(make_variant(k, run / "netlists", mbt[k]), k)["unit_A"]
            mbt[k] = round(mbt[k] * i / i_ref)
        dirs[k] = make_variant(k, run / "netlists", mbt[k])
    began = time.time()
    rep = dict(created=time.strftime("%Y-%m-%dT%H:%M:%S"), ks=a.ks, codes=CODES, timings=TIMINGS,
               clock_ns=cg.CLOCK_NS, integration="gear" if a.gear else "trapezoidal", span_A=a.span, scope="typical, 3.3 V, 25 C; noise-free transient; analytic mismatch",
               variants={})
    with futures.ProcessPoolExecutor(a.jobs) as pool:
        dc = {k: pool.submit(dc_job, d) for k, d in dirs.items()}
        gm = {k: pool.submit(gm_job, d, k) for k, d in dirs.items()}
        jobs = [(dirs[k], exe, work, k, c, s, e, a.steps) for k in a.ks for s, e in TIMINGS for c in CODES]
        bal = list(pool.map(balance_job, jobs))
        for k in a.ks:
            g = gm[k].result()
            rep["variants"][k] = dict(W_um=k * 1.0, L_um=k * .28, xmbt_mult=mbt[k], dc=dc[k].result(), op=g,
                                      mismatch=mismatch_mc(k, g["gm_over_id"]),
                                      balance=[b for b in bal if b["k"] == k])
    # speed criterion against k=1
    ref = {(b["settle"], b["eval"], b["code"]): b for b in rep["variants"].get(a.ks[0], {}).get("balance", [])}
    for k, v in rep["variants"].items():
        rows = []
        for (s, e) in TIMINGS:
            r = {c: next(b for b in v["balance"] if (b["settle"], b["eval"], b["code"]) == (s, e, c)) for c in CODES}
            base = {c: ref[(s, e, c)] for c in CODES}
            if any(b["status"] != "ok" for b in base.values()):
                rows.append(dict(settle=s, eval=e, reference="k=1 not resolved", ok=None)); continue
            if any(b["status"] != "ok" for b in r.values()):
                rows.append(dict(settle=s, eval=e, ok=False, why=[r[c]["status"] for c in CODES])); continue
            amps = (r[100]["balance_A"] - r[-100]["balance_A"]) / 200
            dev = max(abs(r[c]["balance_A"] - base[c]["balance_A"]) for c in CODES) / UNIT_A
            rows.append(dict(settle=s, eval=e, amps_per_code=amps, offset_codes=r[0]["balance_A"] / UNIT_A,
                             max_dev_vs_k1_codes=dev, ok=dev < .5))
        v["speed"] = rows
        v["no_slower"] = all(x["ok"] is not False for x in rows)
    rep["elapsed_s"] = round(time.time() - began)
    text = json.dumps(rep, indent=1, default=str)
    (run / "summary.json").write_text(text)
    (out / "latest.json").write_text(text)
    shutil.rmtree(run / "decks", ignore_errors=True)
    for k, v in rep["variants"].items():
        m = v["mismatch"]
        print(f"k={k} W={v['W_um']:.0f}u L={v['L_um']:.2f}u  unit {v['op']['unit_A']*1e9:.2f} nA gm/Id {v['op']['gm_over_id']:.1f}"
              f"  sigma_unit {m['unit_sigma_rel']*100:.1f}%  DNL(carry) {m['dnl_major_carry_sigma_lsb']:.2f} LSB"
              f"  P(nonmono) {m['p_non_monotonic']:.2f}  no_slower={v['no_slower']}")
        for x in v["speed"]:
            print("   ", x)
    print(run / "summary.json")


if __name__ == "__main__":
    main()
