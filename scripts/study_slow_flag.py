#!/usr/bin/env python3
"""Can the entropy latch's resolution time flag near-threshold decisions?

Transistor-level (GF180, macro netlist): STRONGARM_AP in entropy mode
(AM/BM tails) with the macro's own BIAS_REFS_V4. Inputs held at VCM. An
ideal differential current LP->LN, on through a 140 ns settle (as the DAC is
during E_SETTLE), sets the effective input; precharge release and tail enable
then happen together at T_EVAL, as in the sequencer. Many independent latches
per deck, one per injection value.

Stage 1 finds the balance current (decision flip) per corner by bisection.
Stage 2 sweeps the offset from balance over 1e-3..30 DAC codes (1 code =
CODE_A of injection, ~0.33 mV) on both sides and measures the resolution time
(first LATCH_P/LATCH_N crossing of VDD/2 after T_EVAL). Fits
t_res = t0 + tau * ln(1 / |delta|) and reports, per corner, t0, tau and the
time separation between |delta| = 0.3, 1, 3 and 10 codes.
Writes results/slow_flag/summary.json.
"""
from __future__ import annotations
import argparse, json, math, shutil, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
OUT = ROOT / "results/slow_flag"
CODE_A = 26.6e-9       # one DAC code of differential tail current (unit ~26.6 nA; diff = 2 units/code)
T_EVAL = 150e-9
VDD = 3.3


def deck(injections_A, csv="lat.csv"):
    b = [".include gf180_models.inc", ".include chaotic_rng_analog.spice", "VDD VDD 0 3.3",
         "XBIAS VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4",
         f"VPCB PCB 0 PWL(0 0 {T_EVAL*1e9}n 0 {T_EVAL*1e9+0.02}n 3.3)",
         "VPHI PHI 0 PWL(0 0 10n 0 10.02n 3.3)", "VPHIB PHIB 0 PWL(0 3.3 10n 3.3 10.02n 0)",
         f"VTAIL TAIL 0 PWL(0 0 {T_EVAL*1e9}n 0 {T_EVAL*1e9+0.02}n 3.3)", "VZ Z 0 0",
         "EH HIN 0 VCM 0 1", "VINJ INJ 0 PWL(0 0 10n 0 10.1n 1)"]
    vec = []
    for i, a in enumerate(injections_A):
        b.append(f"XL{i} HIN HIN D{i}P D{i}N LP{i} LN{i} QP{i} QN{i} PCB PHI PHIB Z TAIL Z Z TAIL Z BN VDD 0 STRONGARM_AP")
        b.append(f"BI{i} LP{i} LN{i} I={a:.6e}*v(INJ)")
        vec += [f"v(QP{i})", f"v(QN{i})"]
    end = (T_EVAL + 40e-9) * 1e9
    return ("* slow-decision study\n" + "\n".join(b) +
            f"\n.options method=gear reltol=1e-4\n.tran 2p {end}n {(T_EVAL-2e-9)*1e9}n 2p\n.control\nset wr_singlescale\n"
            f"set wr_vecnames\nset numdgt=10\nrun\nwrdata {csv} {' '.join(vec)}\nquit\n.endc\n.end\n")


def simulate(corner, injections, tag):
    work = Path(tempfile.mkdtemp(prefix=f"sf_{corner}_{tag}_", dir=OUT))
    inc = (NET / "gf180_models.inc").read_text().replace('sm141064.ngspice" typical', f'sm141064.ngspice" {corner}')
    (work / "gf180_models.inc").write_text(inc)
    shutil.copy(NET / "chaotic_rng_analog.spice", work)
    (work / "lat.spice").write_text(deck(injections))
    p = subprocess.run(["ngspice", "-b", "lat.spice"], cwd=work, capture_output=True, text=True, timeout=3000)
    rows = [l.split() for l in (work / "lat.csv").read_text().splitlines()[1:]]
    t = [float(r[0]) for r in rows]
    out = []
    for i in range(len(injections)):
        qp = [float(r[1 + 2 * i]) for r in rows]; qn = [float(r[2 + 2 * i]) for r in rows]
        tr, dec = None, None
        for k in range(1, len(t)):
            if t[k] > T_EVAL and max(qp[k], qn[k]) > VDD / 2:
                a, b_ = (qp, qn) if qp[k] > qn[k] else (qn, qp)
                f = (VDD / 2 - a[k - 1]) / (a[k] - a[k - 1]) if a[k] != a[k - 1] else 0
                tr = t[k - 1] + f * (t[k] - t[k - 1]) - T_EVAL
                dec = int(qp[k] > qn[k])
                break
        out.append((tr, dec))
    shutil.rmtree(work, ignore_errors=True)
    return out


def balance(corner):
    lo, hi = -40 * CODE_A, 40 * CODE_A
    for _ in range(4):  # 4 rounds x 24 points: interval shrinks 23x per round
        pts = [lo + (hi - lo) * k / 23 for k in range(24)]
        res = simulate(corner, pts, "bal")
        flips = [(pts[k], pts[k + 1]) for k in range(23) if res[k][1] is not None and res[k + 1][1] is not None
                 and res[k][1] != res[k + 1][1]]
        if not flips:
            raise RuntimeError(f"{corner}: no decision flip in [{lo}, {hi}] A: {res}")
        lo, hi = flips[0]
    return (lo + hi) / 2, (hi - lo)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corners", nargs="+", default=["typical", "ff", "ss", "fs", "sf"])
    ap.add_argument("--symmetric", action="store_true",
                    help="skip the bisection: the fixture is symmetric, balance at 0 (typical: +0.000 codes)")
    ap.add_argument("--out", default="summary.json")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    deltas = [10 ** (e / 4) for e in range(-12, 7)]  # 1e-3 .. 31.6 codes
    report = {}

    def corner_job(c):
        i0, res = (0.0, 0.0) if a.symmetric else balance(c)
        inj = [i0 + s * d * CODE_A for d in deltas for s in (1, -1)]
        r = simulate(c, inj, "sweep")
        pts = [(d, s, r[2 * k + (0 if s > 0 else 1)]) for k, d in enumerate(deltas) for s in (1, -1)]
        # fit t = t0 + tau ln(1/d) on 0.01..10 codes (both sides)
        fit = [(math.log(1 / d), tr) for d, s, (tr, dec) in pts if tr is not None and 0.01 <= d <= 10]
        n = len(fit); mx = sum(x for x, _ in fit) / n; my = sum(y for _, y in fit) / n
        tau = sum((x - mx) * (y - my) for x, y in fit) / sum((x - mx) ** 2 for x, _ in fit)
        t0 = my - tau * mx
        sep = {f"{d}": [tr for dd, s, (tr, dec) in pts if abs(dd - d) / d < 0.05] for d in (0.316, 1.0, 3.16, 10.0)}
        return c, dict(balance_A=i0, balance_codes=i0 / CODE_A, bisection_A=res, tau_s=tau, t0_s=t0,
                       points=[dict(delta_codes=d, side=s, t_res_s=tr, decision=dec) for d, s, (tr, dec) in pts],
                       t_at=sep)
    with ThreadPoolExecutor(len(a.corners)) as pool:
        for c, rep in pool.map(corner_job, a.corners):
            report[c] = rep
            print(f"{c:8s} balance {rep['balance_codes']:+7.3f} codes  t0(1 code) {rep['t0_s']*1e9:6.3f} ns  "
                  f"tau {rep['tau_s']*1e12:6.1f} ps  t_res @0.32/1/3.2/10 codes: " +
                  " ".join(f"{sum(v)/len(v)*1e9:.3f}" if v and None not in v else "-" for v in rep["t_at"].values()),
                  flush=True)
    (OUT / a.out).write_text(json.dumps(dict(code_A=CODE_A, t_eval_s=T_EVAL, corners=report), indent=1))


if __name__ == "__main__":
    main()
