#!/usr/bin/env python3
"""Block-level ngspice regression of the *current* GF180 macro subcircuits.

`run_ngspice_regression.py` exercises the generic 1.8 V Level-1 scaffold in
`spice/`. This runner instead instantiates the subcircuits of
`netlists/digital_gf180mcu/chaotic_rng_analog.spice` (152-MOS revision-7
macro) with the installed GF180MCU-D models at 3.3 V, across the five MOS
corners. Biases and references always come from the macro's own
BIAS_REFS_V4; only the block inputs are ideal sources.

Fixtures
  bias_refs     BIAS_REFS_V4 operating point and settling
  latch         STRONGARM_AP decisions in coarse (AH/BL), entropy (AM/BM) and
                negative-fold (AL/BH) tail modes, +/-10 mV and +/-1 mV
  pair_transfer clamped-drain D_P-D_N current vs input (HL, LH, MM tails)
  fold          STRONGARM_AP + INTEGRATION_CMFB: one 6 ns UPDATE into a
                preset 200 fF bank, +/-x symmetry and |x| monotonicity
  dac_sweep     SEGMENTED_TRIM_DAC all 401 codes enabled and disabled
Model-state/entropy, return-map gain and the closed loop are covered by
characterize_gf180.py and validate_digital_system.py, not here.
"""
from __future__ import annotations

import argparse, json, os, shutil, subprocess, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

from spice_results import Checks, Trace, dac_checks, pair_checks

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
VDD = 3.3
HEADER = ".include gf180_models.inc\n.include chaotic_rng_analog.spice\nVDD VDD 0 {VDD_NOM}\n" \
         "XBIAS VDD 0 BN BP BT VRP VCM VRN BIAS_REFS_V4\n"
WR = "set wr_singlescale\nset wr_vecnames\nset numdgt=12\n"


def deck(title, body, analysis, vectors, out):
    return (f"* {title}\n.title {title}\n{HEADER}{body}\n{analysis}\n.control\n{WR}run\n"
            f"wrdata {out} {' '.join(vectors)}\nquit\n.endc\n.end\n")


# ------------------------------------------------------------------ decks --
def bias_deck():
    return deck("gf180_bias_refs", "", ".tran 5n 5u",
                ["v(BN)", "v(BP)", "v(BT)", "v(VRP)", "v(VCM)", "v(VRN)"], "bias.csv")


# (mode, input x, DAC code). Coarse and negative-fold decisions follow x; in
# the entropy mode the anti-parallel pairs have equal tails (AM/BM), x is
# cancelled by design and the decision must follow the DAC threshold instead.
# The +/-2 mV limit is the whole-macro calibration evidence (correct coarse
# decisions at |x_hold| = 1.82 mV); the fine scan only measures the threshold.
CHECKED = (.01, -.01, .002, -.002)
SCAN = (-.0015, -.001, -.0005, 0., .0005, .001, .0015)
LATCH_CASES = ([("coarse", d, None) for d in CHECKED + SCAN]
               + [("foldneg", d, None) for d in CHECKED + SCAN]
               + [("entropy", d, k) for d in (.01, 0., -.01) for k in (5, -5)])
TAILS = {"coarse": ("E_AH", "E_BL"), "entropy": ("E_AM", "E_BM"), "foldneg": ("E_AL", "E_BH")}
ORDER = ["E_AL", "E_AM", "E_AH", "E_BL", "E_BM", "E_BH"]
T_PRE, T_CAP, T_RESET = 15e-9, 540e-9, 640e-9


def latch_expected(mode, d, code):
    """True if LATCH_P (raw/coarse bit) should be high. OUTBUF inverts, so a
    positive H_P-H_N gives LATCH_P high; the negative-fold tails reverse it.
    A positive trim code raises the threshold (model: raw = drive - trim > 0)."""
    if mode == "entropy":
        return code < 0
    return (d > 0) if mode == "coarse" else (d < 0)


def case_tag(mode, d, code):
    return f"{mode}_{d*1e3:+.0f}mV" + ("" if code is None else f"_code{code:+d}")


def latch_deck():
    b = ["VPCB PCB 0 PWL(0 0 20n 0 20.02n 3.3 560n 3.3 560.02n 0)",
         "VPHI PHI 0 PWL(0 0 10n 0 10.02n 3.3 570n 3.3 570.02n 0)",
         "VPHIB PHIB 0 PWL(0 3.3 10n 3.3 10.02n 0 570n 0 570.02n 3.3)",
         "EVCMD VCMD 0 VCM 0 1",
         "VTAIL TAIL 0 PWL(0 0 30n 0 30.02n 3.3 550n 3.3 550.02n 0)", "VZ Z 0 0",
         "VZB ZB 0 3.3"]
    vec = ["v(PCB)", "v(PHI)", "v(TAIL)"]
    for i, (mode, d, code) in enumerate(LATCH_CASES):
        b += [f"EHP{i} HP{i} 0 VCM 0 1", f"VDP{i} HPX{i} HP{i} {d/2}",
              f"EHN{i} HN{i} 0 VCM 0 1", f"VDN{i} HNX{i} HN{i} {-d/2}"]
        tails = " ".join("TAIL" if t in TAILS[mode] else "Z" for t in ORDER)
        b.append(f"XL{i} HPX{i} HNX{i} D{i}P D{i}N LP{i} LN{i} QP{i} QN{i} PCB PHI PHIB {tails} BN VDD 0 STRONGARM_AP")
        # D_P/D_N reach only the (open) integrator gates in the macro: left floating.
        # Every latch carries the real SEGMENTED_TRIM_DAC, as in the macro; it is
        # enabled (with the sequencer's coding: bits 4:0 binary SP=~offset,
        # SN=offset; offset[8:5] thermometer) only for entropy cases.
        if code is None:
            sp = sn = ["Z"] * 20; et, etb = "Z", "ZB"
        else:
            off = 256 + code
            sn_bits = [(off >> k) & 1 for k in range(5)] + [int((off >> 5) > j) for j in range(15)]
            sp = ["Z" if s else "PHI" for s in sn_bits]
            sn = ["PHI" if s else "Z" for s in sn_bits]
            et, etb = "PHI", "PHIB"
        # Dump into a buffered copy of VCM: the fixture's 30 DACs would otherwise
        # sink ~400 uA into the one reference (the macro has one DAC, ~13 uA).
        b.append(f"XD{i} LP{i} LN{i} VCMD {' '.join(sp)} {' '.join(sn)} {et} {etb} BT VDD 0 SEGMENTED_TRIM_DAC")
        vec += [f"v(QP{i})", f"v(QN{i})"]
    return deck("gf180_latch", "\n".join(b), ".tran 0.2n 650n", vec, "latch.csv")


def pair_deck():
    b = [".options reltol=1e-7 abstol=1e-15 vntol=1e-8", "VDIFF DIFF 0 0",
         "EHP HP VCM DIFF 0 0.5", "EHN HN VCM DIFF 0 -0.5"]
    for j, tails in [(1, "0 0 VDD VDD 0 0"), (2, "VDD 0 0 0 0 VDD"), (3, "0 VDD 0 0 VDD 0")]:
        b += [f"VDP{j} VCM DP{j} 0", f"VDN{j} VCM DN{j} 0",
              f"XP{j} HP HN DP{j} DN{j} LP{j} LN{j} QP{j} QN{j} 0 0 VDD {tails} BN VDD 0 STRONGARM_AP"]
    vec = ["v(DIFF)"] + [f"i(VD{s}{j})" for j in (1, 2, 3) for s in "PN"]
    return deck("gf180_pair_transfer", "\n".join(b), ".dc VDIFF -0.12 0.12 0.005", vec, "pair.csv")


FOLD_X = [.05, -.05, .025, -.025, 0.0]


def fold_scale():
    """Time scale of the fold fixture: the map depends only on gm*t/C and
    gout*t/C, so the fixture's 6 ns / 200 fF timing scales with C_STATE
    (revision 9, 0.6 pF -> 3x: an 18 ns fold, close to the trim-4 one-shot)."""
    import re
    text = (NET / "chaotic_rng_analog.spice").read_text()
    value = re.search(r"(?m)^\.param C_STATE=([0-9.]+)([fp])", text)
    return float(value.group(1)) * (1e-15 if value.group(2) == "f" else 1e-12) / 200e-15


def fold_deck():
    s = fold_scale()
    n = lambda ns: f"{ns * s:.4g}n"
    b = ["VPCB PCB 0 0", "VPHIL PHIL 0 0", "VPHILB PHILB 0 3.3",
         f"VPRE PRE 0 PWL(0 3.3 {n(10)} 3.3 {n(10.02)} 0)", f"VPREB PREB 0 PWL(0 0 {n(10)} 0 {n(10.02)} 3.3)",
         # 6 ns integration = UPDATE 3 clocks at the 2 ns fixture clock (scaled by C_STATE/200 fF)
         f"VUP UP 0 PWL(0 0 {n(12)} 0 {n(12.02)} 3.3 {n(18)} 3.3 {n(18.02)} 0)",
         f"VUPB UPB 0 PWL(0 3.3 {n(12)} 3.3 {n(12.02)} 0 {n(18)} 0 {n(18.02)} 3.3)"]
    vec = []
    for i, x in enumerate(FOLD_X):
        tails = "0 0 UP UP 0 0" if x >= 0 else "UP 0 0 0 0 UP"  # q=1: AH/BL, q=0: AL/BH
        b += [f"EHP{i} HP{i} 0 VCM 0 1", f"VXP{i} HPX{i} HP{i} {x/2}",
              f"EHN{i} HN{i} 0 VCM 0 1", f"VXN{i} HNX{i} HN{i} {-x/2}",
              f"XPP{i} VRP WP{i} PRE PREB VDD 0 TG", f"XPN{i} VRN WN{i} PRE PREB VDD 0 TG",
              f"CWP{i} WP{i} 0 {{C_STATE}}", f"CWN{i} WN{i} 0 {{C_STATE}}",
              f"XL{i} HPX{i} HNX{i} DP{i} DN{i} LP{i} LN{i} QP{i} QN{i} PCB PHIL PHILB {tails} BN VDD 0 STRONGARM_AP",
              f"XI{i} DP{i} DN{i} WP{i} WN{i} UP UPB UP UPB BN BP VCM BCM{i} VDD 0 INTEGRATION_CMFB"]
        vec += [f"v(WP{i})", f"v(WN{i})"]
    return deck("gf180_fold", "\n".join(b), f".tran 0.05n {n(30)}", vec + ["v(VRP)", "v(VRN)"], "fold.csv")


# ----------------------------------------------------------------- checks --
def bias_check(t):
    c = Checks()
    end = 5e-6
    vrp, vcm, vrn = (t.at(f"v({n})", end) for n in ("vrp", "vcm", "vrn"))
    c.limit("vcm_vs_design_1V65", vcm, 1.63, 1.67, "V")
    c.limit("vrp_minus_vcm", vrp - vcm, .0475, .0525, "V")
    c.limit("vcm_minus_vrn", vcm - vrn, .0475, .0525, "V")
    for n in ("vrp", "vcm", "vrn", "bn", "bp", "bt"):
        late = t.window(f"v({n})", 4e-6, end)
        c.limit(f"{n}_late_drift", max(late) - min(late), 0, 50e-6, "V")
        c.metrics[f"{n}_V"] = t.at(f"v({n})", end)
    # Bias-node voltages are reported, not gated: their functional effect is
    # checked by the latch, pair, fold and DAC fixtures that consume them.
    c.notes.append("Reference spacing is the 32:1:1:32 ladder: VDD/66 = 50 mV. BN/BP/BT are "
                   "measurements; the fixtures that use them are the functional checks.")
    return c.result()


def latch_check(t):
    c = Checks()
    lo, hi = .1 * VDD, .9 * VDD
    scan = {}
    for i, (mode, d, code) in enumerate(LATCH_CASES):
        exp = latch_expected(mode, d, code)
        tag = case_tag(mode, d, code)
        if mode != "entropy":
            scan.setdefault(mode, []).append((d, t.at(f"v(qp{i})", T_CAP) > VDD / 2))
            if d in SCAN:
                continue
        for rail, high in (("p", exp), ("n", not exp)):
            v = f"v(q{rail}{i})"
            c.limit(f"{tag}_precharge_q{rail}", t.at(v, T_PRE), -.05, lo, "V")
            c.limit(f"{tag}_capture_q{rail}", t.at(v, T_CAP), hi if high else -.05, VDD + .05 if high else lo, "V")
            c.limit(f"{tag}_reset_q{rail}", t.at(v, T_RESET), -.05, lo, "V")
        # resolution time: first time either rail crosses VDD/2 after tails enable
        ts = [x for x, p, n in zip(t["time"], t[f"v(qp{i})"], t[f"v(qn{i})"]) if x > 30e-9 and max(p, n) > VDD / 2]
        c.metrics[f"{tag}_resolve_ns"] = round((ts[0] - 30e-9) * 1e9, 2) if ts else None
    for mode, pts in scan.items():
        # decision flips between the largest x giving LATCH_P low and the smallest giving high
        hi_p = [d for d, q in pts if q]; lo_p = [d for d, q in pts if not q]
        flip = (max(lo_p), min(hi_p)) if mode == "coarse" and lo_p and hi_p else \
               (max(hi_p), min(lo_p)) if lo_p and hi_p else (None, None)
        c.metrics[f"{mode}_threshold_between_mV"] = [None if v is None else v * 1e3 for v in flip]
        c.metrics[f"{mode}_scan_monotonic"] = sorted(pts) == sorted(pts, key=lambda p: (p[1] if mode == "coarse" else not p[1], p[0]))
    c.require("tails_only_while_routed_and_released", all(
        tail < 1 or (pc > 1 and phi > 1) for tail, pc, phi in zip(t["v(tail)"], t["v(pcb)"], t["v(phi)"])))
    return c.result()


def fold_check(t):
    c = Checks()
    s = fold_scale()
    at = 28e-9 * s
    diff = [t.at(f"v(wp{i})", at) - t.at(f"v(wn{i})", at) for i in range(len(FOLD_X))]
    preset = t.at("v(vrp)", at) - t.at("v(vrn)", at)
    c.limit("plus_minus_50mV_symmetry", abs(diff[0] - diff[1]), 0, 10e-6, "V")
    c.limit("plus_minus_25mV_symmetry", abs(diff[2] - diff[3]), 0, 10e-6, "V")
    c.require("decreasing_in_abs_x", diff[4] > diff[2] > diff[0])
    c.limit("update_moves_below_preset_at_50mV", diff[0], -.12, preset - .005, "V")
    for i in range(len(FOLD_X)):
        for n in ("wp", "wn"):
            w = t.window(f"v({n}{i})", 11e-9 * s, at)
            c.limit(f"{n}{i}_within_rails", min(w), .3, VDD - .3, "V")
    c.metrics.update(preset_V=preset, x0_V=diff[4], x25_V=diff[2], x50_V=diff[0],
                     slope_0_to_50mV=(diff[4] - diff[0]) / .05,
                     destination_cm_V=(t.at("v(wp0)", at) + t.at("v(wn0)", at)) / 2)
    c.metrics["time_scale"] = s
    c.notes.append(f"Single {6 * s:.4g} ns update (6 ns x C_STATE/200 fF) with ideal VCM-referred inputs; the closed-loop return map "
                   "through buffers and bank isolation is fitted in characterize_gf180.py.")
    return c.result()


def dac_check(t):
    rows = list(zip(t["v(code)"], t["v(enable)"], t["i(vlp)"], t["i(vln)"]))
    en = [(int(round(c)), p, n) for c, e, p, n in rows if e > .5]
    dis = [(int(round(c)), p, n) for c, e, p, n in rows if e < .5]
    r = dac_checks(en, [x for x in dis if x[0] in (-200, 0, 200)])
    full = Checks()
    full.require("802_operating_points", len(rows) == 802 and len(dis) == 401)
    full.limit("all_disabled_codes_leakage", max(abs(v) for _, p, n in dis for v in (p, n)), 0, 1e-9, "A")
    r["checks"] += full.items
    r["passed"] = r["passed"] and full.result()["passed"]
    return r


FIXTURES = {"bias_refs": (bias_deck, "bias.csv", bias_check, 120),
            "latch": (latch_deck, "latch.csv", latch_check, 600),
            "pair_transfer": (pair_deck, "pair.csv", pair_checks, 120),
            "fold": (fold_deck, "fold.csv", fold_check, 1800),
            "dac_sweep": (None, "tb_dac_sweep.csv", dac_check, 120)}


def run_corner(corner, base):
    base.mkdir(parents=True)
    inc = (NET / "gf180_models.inc").read_text()
    (base / "gf180_models.inc").write_text(inc.replace('sm141064.ngspice" typical', f'sm141064.ngspice" {corner}'))
    shutil.copy(NET / "chaotic_rng_analog.spice", base)
    shutil.copy(NET / "tb_dac_sweep.spice", base)
    out = []
    for name, (make, csv, check, timeout) in FIXTURES.items():
        path = base / (f"{name}.spice" if make else "tb_dac_sweep.spice")
        if make:
            path.write_text(make())
        began = time.time()
        try:
            proc = subprocess.run(["ngspice", "-b", "-o", f"{name}.log", path.name], cwd=base,
                                  capture_output=True, text=True, timeout=timeout)
            log = (base / f"{name}.log").read_text(errors="replace")
            if proc.returncode or "simulation aborted" in log.lower() or "timestep too small" in log.lower():
                raise RuntimeError(f"ngspice exit {proc.returncode}; see {base/name}.log")
            res = dict(name=name, corner=corner, trace=str((base / csv).relative_to(base.parent)),
                       **check(Trace.read(base / csv)))
        except Exception as exc:  # fail closed, keep going
            res = dict(name=name, corner=corner, passed=False, error=str(exc))
        res["seconds"] = round(time.time() - began, 1)
        out.append(res)
        print(f"[{'PASS' if res['passed'] else 'FAIL'}] {name:14s} / {corner:7s} {res['seconds']:6.1f}s", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", type=Path, default=ROOT / "results/gf180_blocks")
    ap.add_argument("--corners", nargs="+", default=["typical", "ff", "ss", "fs", "sf"])
    a = ap.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run_", dir=a.output))
    import hashlib
    report = dict(created_utc=datetime.now(timezone.utc).isoformat(),
                  analog_sha256=hashlib.sha256((NET / "chaotic_rng_analog.spice").read_bytes()).hexdigest(),
                  simulator=subprocess.run(["ngspice", "--version"], capture_output=True, text=True).stdout.split("\n")[1].strip(),
                  model="GF180MCU-D (installed Ciel build), MOS corners; resistor/MIM typical; 25 C",
                  scope="block-level functional regression of the current macro; no noise/mismatch/extraction",
                  run_directory=str(work), tests=[])
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(len(a.corners)) as pool:
        for res in pool.map(run_corner, a.corners, [work / c for c in a.corners]):
            report["tests"] += res
    report["passed"] = all(t["passed"] for t in report["tests"])
    text = json.dumps(report, indent=1, allow_nan=False, default=lambda v: None)
    (work / "summary.json").write_text(text)
    (a.output / "latest.json").write_text(text)
    print(f"{sum(t['passed'] for t in report['tests'])}/{len(report['tests'])} passed -> {work/'summary.json'}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
