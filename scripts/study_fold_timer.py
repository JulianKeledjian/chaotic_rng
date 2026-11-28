#!/usr/bin/env python3
"""FOLD_TIMER one-shot in SPICE (docs/AUDIT_2026-11.md §10).

Standalone pulse check: BIAS_REFS_V4 + FOLD_TIMER from the exported macro
netlist; PHI_U high for 300 ns, ACT_U for the last 100 ns (UPDATE 1 at
10 MHz). The gated ACT_UG pulse width is measured against the 3-bit trim at
MOS corners, poly-resistor/MIM corners, supply 3.0/3.3/3.6 V and -40/25/125 C. Also checks TMR_EN low
passes ACT_U unchanged and that the stop holds until PHI_U falls.
Writes results/fold_timer/pulse.json.

--maps: closed-loop return maps of the macro (scripts/characterize_gf180.py,
10 MHz, UPDATE 1 window) for every trim, MOS and poly/MIM corners, and the
clock-counted fallback with weaker fold tail codes; results/fold_timer/maps.json.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
OUT = ROOT / "results/fold_timer"


def deck(code, enable, vdd, temp, pg=0):
    bits = [(code >> k) & 1 for k in range(3)]
    pwl = lambda on, off: f"PWL(0 0 {on - .05}n 0 {on}n {vdd} {off - .05}n {vdd} {off}n 0)"
    inv = lambda on, off: f"PWL(0 {vdd} {on - .05}n {vdd} {on}n 0 {off - .05}n 0 {off}n {vdd})"
    return f"""fold timer pulse
.include gf180_models.inc
.include chaotic_rng_analog.spice
.temp {temp}
VDD VDD 0 {vdd}
XB VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4
VPU PHI_U 0 {pwl(100, 400)}
VPUB PHI_U_B 0 {inv(100, 400)}
VAU ACT_U 0 {pwl(300, 400)}
VAUB ACT_U_B 0 {inv(300, 400)}
VEN TMR_EN 0 {enable * vdd}
VT0 T0 0 {bits[0] * vdd}
VT1 T1 0 {bits[1] * vdd}
VT2 T2 0 {bits[2] * vdd}
VTPG TPG 0 {pg * vdd}
XT PHI_U PHI_U_B ACT_U ACT_U_B TMR_EN T0 T1 T2 TPG PHI_UG PHI_UG_B ACT_UG ACT_UG_B VCM BN VDD 0 FOLD_TIMER
CL1 ACT_UG 0 30f
CL2 PHI_UG 0 30f
CL3 ACT_UG_B 0 30f
CL4 PHI_UG_B 0 30f
.tran .02n 500n 0 .02n
.control
set num_threads=1
run
meas tran ton when v(ACT_UG)={vdd / 2} rise=1
meas tran toff when v(ACT_UG)={vdd / 2} fall=1
meas tran pon when v(PHI_UG)={vdd / 2} rise=1
meas tran poff when v(PHI_UG)={vdd / 2} fall=1
meas tran phold find v(PHI_UG) at=399n
meas tran ibp avg i(VDD) from=10n to=90n
echo MEAS ton $&ton
echo MEAS toff $&toff
echo MEAS pon $&pon
echo MEAS poff $&poff
echo MEAS phold $&phold
echo MEAS ibp $&ibp
quit
.endc
.end
"""


def run(args):
    corner, code, enable, vdd, temp, *rc = args
    rcorner = rc[0] if rc else "typical"
    pg = rc[1] if len(rc) > 1 else 0
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        os.symlink(NET / "chaotic_rng_analog.spice", d / "chaotic_rng_analog.spice")
        (d / "gf180_models.inc").write_text((NET / "gf180_models.inc").read_text().replace(
            'sm141064.ngspice" typical', f'sm141064.ngspice" {corner}').replace(
            'res_typical', f'res_{rcorner}').replace('mimcap_typical', f'mimcap_{rcorner}'))
        (d / "deck.spice").write_text(deck(code, enable, vdd, temp, pg))
        p = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=d, capture_output=True, text=True, timeout=600)
        v = {m[1]: float(m[2]) for m in re.finditer(r"MEAS (\w+) (\S+)", p.stdout) if m[2] != "failed"}
    width = (v["toff"] - v["ton"]) * 1e9 if "toff" in v and "ton" in v else None
    return dict(corner=corner, rc_corner=rcorner, power_gate=pg, code=code, enable=enable, vdd=vdd, temp=temp, width_ns=width,
                act_on_ns=v.get("ton", 0) * 1e9, act_off_ns=v.get("toff", 0) * 1e9,
                phi_off_ns=v.get("poff", 0) * 1e9, phi_held_low=v.get("phold", 9) < .1 * vdd if enable else None)


# Closed-loop return maps (characterize_gf180.py, 10 MHz reset timing, UPDATE 1 window).
# Return maps fold once from INIT, so they use an unbalanced first fold equal to
# the fold code: tails(f) = f<<18 | f<<12 | entropy M/M | coarse H/L.
def tails(fold):
    return f"{(fold << 18) | (fold << 12) | (0o22 << 6) | 0o41:x}"


MAP_CASES = (
    [(f"timer_trim{k}", dict(timer=f"{1 | k << 1:x}", tails=tails(0o41))) for k in range(8)] +
    [(f"timer_trim4_{c}", dict(timer="9", tails=tails(0o41), corner=c)) for c in ("ff", "ss", "fs", "sf")] +
    [(f"timer_trim4_rc{r}", dict(timer="9", tails=tails(0o41), rc_corner=r)) for r in ("ss", "ff")] +
    [(f"timer_trim4_{c}_rc{c}", dict(timer="9", tails=tails(0o41), corner=c, rc_corner=c)) for c in ("ss", "ff")] +
    [(f"clocked_fold{f:02o}", dict(timer="8", tails=tails(f))) for f in (0o41, 0o42, 0o21, 0o20, 0o10)])


def fit_map(path):
    import numpy as np
    d = json.loads(Path(path).read_text())
    rows = [r for r in d["return_map"] if r.get("inject_a", 0) == 0]
    share = float(np.mean([r["xsrc"] / r["x"] for r in rows]))
    points = [(r["xsrc"], r["xnext"]) for r in rows]
    rows = [r for r in rows if abs(r["xsrc"]) <= .09]   # attractor plus margin (|x| < 60 mV)
    xs = np.array([r["xsrc"] for r in rows]); xn = np.array([r["xnext"] for r in rows])
    A = np.c_[np.ones_like(xs), -abs(xs), -xs ** 2]
    c, *_ = np.linalg.lstsq(A, xn, rcond=None)
    return dict(offset=float(c[0]), slope=float(c[1]), curvature=float(c[2]), share=share,
                effective_slope=float(share * c[1] - (1 - share)),
                rms_residual_V=float(np.sqrt(np.mean((xn - A @ c) ** 2))),
                coarse_consistent=all(r["q_rtl"] == r["q_circuit"] for r in rows),
                points=points, fit_window_V=.09, run=str(path))


def maps(only=""):
    out = {}
    for name, o in MAP_CASES:
        if not name.startswith(only):
            continue
        args = ["python3", "scripts/characterize_gf180.py", "--clock-ns", "100", "--eval", "8", "--settle", "2",
                "--preset", "4", "--updates", "1", "--only", "return_map", "--tag", "_foldtimer"]
        for k, v in o.items():
            args += ["--" + k.replace("_", "-"), v]
        p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(p.stdout + p.stderr)
        out[name] = dict(options=o, **fit_map(p.stdout.strip().splitlines()[-1]))
        print(name, {k: round(v, 4) for k, v in out[name].items() if isinstance(v, float)}, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"maps{'_' + only if only else ''}.json").write_text(json.dumps(out, indent=1) + "\n")


CLOCKED_22NS = {"typical": 1.642, "MOS ff": 1.533, "MOS ss": 1.701, "poly/MIM ss": 1.462, "poly/MIM ff": 1.823}
FALLBACK_10MHZ = ("41 → 2.87, 21 → 2.44, 31 → 2.71, 51 → 2.95 (escape); 42 → 0.56, 52 → 0.69, 63 → 0.52, "
                  "53 → 0.36, 32 → 0.31, 43 → 0.23 (non-chaotic); 20, 10 (one pair off) collapse the common mode")


def report():
    """results/fold_timer/README.md from pulse.json and maps.json."""
    P = json.loads((OUT / "pulse.json").read_text()); M = json.loads((OUT / "maps.json").read_text())
    nominal = lambda r: r["vdd"] == 3.3 and r["temp"] == 25 and r.get("rc_corner", "typical") == "typical"
    w = lambda c, k: next(r["width_ns"] for r in P if r["corner"] == c and r["code"] == k and r["enable"] and nominal(r))
    cs = ("typical", "ff", "ss", "fs", "sf")
    L = ["# FOLD_TIMER: fold one-shot (revision 9)", "",
         "Generated by `scripts/study_fold_timer.py --report` from `pulse.json` and `maps.json`; design in",
         "`spice/common/fold_timer.spice`, discussion in docs/AUDIT_2026-11.md §10.", "",
         "## Pulse (standalone BIAS_REFS_V4 + FOLD_TIMER, ACT_UG width in ns, 30 fF loads)", "",
         "| trim | " + " | ".join(cs) + " |", "|---:|" + "---:|" * 5]
    L += [f"| {k} | " + " | ".join(f"{w(c, k):.2f}" for c in cs) + " |" for k in range(8)]
    L += ["", "Trim 4 against supply, temperature and poly-resistor/MIM corners (ns):", "", "| condition | width |", "|---|---:|"]
    L += [f"| MOS {r['corner']}, poly/MIM {r.get('rc_corner', 'typical')}, {r['vdd']} V, {r['temp']} °C | {r['width_ns']:.2f} |"
          for r in P if r["code"] == 4 and r["enable"] and not nominal(r)]
    off = [r["width_ns"] for r in P if not r["enable"]]
    L += ["", f"TMR_EN low passes ACT_U unchanged ({', '.join(f'{v:.2f}' for v in off)} ns for a 100 ns ACT_U); with",
          "TMR_EN high PHI_UG stays low from expiry until PHI_U falls in every case: "
          f"{all(r['phi_held_low'] for r in P if r['enable'])}.", "",
          "## Closed-loop return maps (macro, 10 MHz reset timing, UPDATE 1 window)", "",
          "Fit over |x| ≤ 90 mV (attractor plus margin); effective slope = share·slope − (1 − share).", "",
          "| case | offset (mV) | slope | curvature | share | effective slope | rms (mV) |", "|---|---:|---:|---:|---:|---:|---:|"]
    L += [f"| {k} | {1e3 * v['offset']:.1f} | {v['slope']:.3f} | {v['curvature']:.3f} | {v['share']:.4f} | "
          f"{v['effective_slope']:.3f} | {1e3 * v['rms_residual_V']:.2f} |" for k, v in M.items()]
    L += ["", "Clock-defined reference: same netlist, one-shot off, 22 ns clock so UPDATE 1 ≈ the trim-4 pulse:", "",
          "| corner | effective slope |", "|---|---:|"] + [f"| {k} | {v:.3f} |" for k, v in CLOCKED_22NS.items()]
    L += ["", "Clock-counted fallback at 10 MHz (one-shot off, UPDATE 1 = 100 ns into 0.6 pF), tail-code screen",
          f"(fold code {{ta, tb}} octal, 8-point fits): {FALLBACK_10MHZ}. No code lands in the usable 1.15–1.85",
          "window; the clock-counted fold needs a clock of about 50 MHz (UPDATE 1 ≈ 20 ns)."]
    (OUT / "README.md").write_text("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--maps", nargs="?", const="", help="closed-loop return maps (optional name prefix)")
    ap.add_argument("--report", action="store_true", help="rewrite README.md from pulse.json and maps.json")
    a = ap.parse_args()
    if a.report:
        return report()
    if a.maps is not None:
        return maps(a.maps)
    cases = [(c, code, 1, 3.3, 25) for c in ("typical", "ff", "ss", "fs", "sf") for code in range(8)]
    cases += [("typical", 4, 1, v, t) for v in (3.0, 3.6) for t in (25,)]
    cases += [(c, 4, 1, v, t) for c in ("ff", "ss") for v in (3.0, 3.6) for t in (-40, 125)]
    cases += [("typical", 4, 1, 3.3, t) for t in (-40, 125)]
    cases += [(c, 4, 0, 3.3, 25) for c in ("typical", "ss")]
    cases += [(c, 4, 1, 3.3, 25, rc) for c in ("typical", "ff", "ss") for rc in ("ss", "ff")]
    # revision 10: comparator power gate on (biased from PHI_U, 200 ns before ACT_U)
    cases += [(c, k, 1, 3.3, 25, "typical", 1) for c in ("typical", "ff", "ss", "fs", "sf") for k in (0, 4, 7)]
    cases += [(c, 4, 1, v, t, "typical", 1) for c in ("ff", "ss") for v in (3.0, 3.6) for t in (-40, 125)]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(run, cases))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "pulse.json").write_text(json.dumps(rows, indent=1) + "\n")
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
