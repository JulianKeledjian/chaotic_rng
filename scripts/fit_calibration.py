#!/usr/bin/env python3
"""Fit the implementation-twin analogue parameters from GF180 characterization.

Reads every results/calibration/run_*/calibration.json (newest measurement of
each kind wins) and writes:
  results/calibration/gf180_fit.json        fitted parameters + provenance
  model/configs/implementation/gf180_update<N>.yaml   twin profiles

Conventions (all at the typical corner, 3.3 V, 25 C, no noise/mismatch):
  * one DAC code is the actuator unit; amps_per_code is the LP->LN injection
    that balances one code;
  * code_volts refers one code to the differential input of a single M-pair
    (the study's "comparator input volts");
  * comparator_offset_codes: raw = (inject/amps_per_code + offset - code) > 0;
  * map: w = offset - slope*|x| - curvature*x^2; x[n+1] = share*w + (1-share)*x,
    where share is the charge-sharing ratio when a bank is routed to the
    state buffers (which hold the previous source state in closed loop).
"""
from __future__ import annotations
import argparse
import collections
import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT / "results/calibration"
PROFILE_DIR = ROOT / "model/configs/implementation"


RUN = None  # --run: fit one calibration.json instead of the newest of each kind
WINDOW = None  # --fit-window: fit the map over |x| <= WINDOW V only (the attractor)


def newest(kind):
    if RUN is not None:
        d = json.loads(RUN.read_text())
        if kind in d and d[kind]:
            return d, RUN
        raise SystemExit(f"{RUN} has no {kind}")
    runs = sorted(CAL.glob("run_*/calibration.json"), key=lambda p: p.stat().st_mtime)
    for p in reversed(runs):
        d = json.loads(p.read_text())
        if d.get("corner", "typical") != "typical" or d.get("rc_corner", "typical") != "typical":
            continue  # corner sweeps are robustness checks, not the typical fit
        if kind in d and d[kind]:
            return d, p
    raise SystemExit(f"no calibration run contains {kind}; run characterize_gf180.py")


def fit(write_profiles=True, dac_scale=1.0, fit_name="gf180_fit.json", prefix="gf180_update"):
    rm, rm_path = newest("return_map")
    dac, dac_path = newest("dac")
    comp, comp_path = newest("comparator")
    ref, ref_path = newest("referral")
    mem, mem_path = newest("memory")
    amps = dac["dac_fit"]["amps_per_code"]
    off_a = dac["dac_fit"]["offset_a"]
    # Referral: pair-A(M)-only threshold versus x gives volts per injected amp.
    pts = [(r["x"], r["threshold_a"]) for r in ref["referral"] if r["threshold_a"] is not None]
    (x0, i0), (x1, i1) = pts[0], pts[-1]
    amps_per_volt = abs((i1 - i0) / (x1 - x0))
    code_volts = amps / amps_per_volt
    cx = np.array([r["x"] for r in comp["comparator"] if r["threshold_a"] is not None])
    ci = np.array([r["threshold_a"] for r in comp["comparator"] if r["threshold_a"] is not None])
    eps_slope, eps_icpt = np.polyfit(cx, ci, 1)
    mem_th = [r["threshold_a"] for r in mem["memory"] if r["threshold_a"] is not None]
    by = collections.defaultdict(list)
    for r in rm["return_map"]:
        if r.get("inject_a", 0) == 0:
            by[r["update"]].append(r)
    maps = {}
    for u, rows in sorted(by.items()):
        xs = np.array([r["xsrc"] for r in rows]); xn = np.array([r["xnext"] for r in rows])
        x_ic = np.array([r["x"] for r in rows])
        share = float(np.mean(xs / x_ic))
        if WINDOW:
            keep = np.abs(xs) <= WINDOW
            xs, xn = xs[keep], xn[keep]
        A = np.c_[np.ones_like(xs), -np.abs(xs), -xs ** 2]
        c, *_ = np.linalg.lstsq(A, xn, rcond=None)
        resid = xn - A @ c
        maps[str(u)] = dict(offset=float(c[0]), slope=float(c[1]), curvature=float(c[2]),
                            share=share, rms_residual_V=float(np.sqrt(np.mean(resid ** 2))),
                            coarse_consistent=all(r["q_rtl"] == r["q_circuit"] for r in rows),
                            effective_slope_at_zero=[float(-share * c[1] + 1 - share), float(share * c[1] + 1 - share)],
                            preset_V=float(np.mean([r["preset"] for r in rows])))
    out = dict(
        scope="GF180MCU-D typical, 3.3 V, 25 C; deterministic transient characterization (no device noise, no mismatch)",
        sources=dict(return_map=str(rm_path), dac=str(dac_path), comparator=str(comp_path),
                     referral=str(ref_path), memory=str(mem_path)),
        netlist_sha256=rm["netlist_sha256"],
        dac=dict(amps_per_code=amps, code_volts=code_volts, single_M_pair_amps_per_volt=amps_per_volt),
        comparator=dict(offset_codes=-off_a / amps, epsilon_codes_per_volt=float(eps_slope / amps),
                        threshold_span_codes=float((ci.max() - ci.min()) / amps),
                        raw_memory_span_codes=float((max(mem_th) - min(mem_th)) / amps) if mem_th else None),
        map=maps)
    out["clock_ns"] = rm.get("clock_ns", 2.0)
    out["timing"] = rm.get("timing", {})
    (CAL / fit_name).write_text(json.dumps(out, indent=2) + "\n")
    timing = "".join(f"{k}_cycles: {v}\n" for k, v in out["timing"].items() if k in ("eval", "settle", "preset"))
    if "timer" in out["timing"]:  # word 25 (fold one-shot); characterization-only tail words are not carried
        w = int(str(out["timing"]["timer"]), 16)
        timing += f"fold_timer: {'true' if w & 1 else 'false'}\ntimer_trim: {(w >> 1) & 7}\n"
    if write_profiles:
        for u, m in maps.items():
            text = f"""# Implementation twin: GF180 CHAOTIC_RNG_ANALOG calibration (generated by
# scripts/fit_calibration.py from results/calibration; typical, 3.3 V, 25 C;
# clock {out['clock_ns']:g} ns).
calibration: GF180 typical update_cycles {u} clock {out['clock_ns']:g} ns
scenario: nominal
samples: 8192
training: 4096
noise: iid
sigma: 0.003
mode: 2
adapt_fast: true
adapt_slow: true
production: true
fast_step: {max(1, round(3e-5 / code_volts * 256))}
slow_step: {max(1, round(3e-5 / code_volts * 256))}
train_samples: 4096
window_log2: 8
update_cycles: {u}
code_volts: {code_volts:.6g}
comparator_offset_codes: {out['comparator']['offset_codes']:.6g}
epsilon_codes_per_volt: {out['comparator']['epsilon_codes_per_volt']:.6g}
map_offset: {m['offset']:.6g}
map_slope: {m['slope']:.6g}
map_curvature: {m['curvature']:.6g}
map_share: {m['share']:.6g}
preset_v: {m['preset_V']:.6g}
""" + timing
            (PROFILE_DIR / f"{prefix}{u}.yaml").write_text(text)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-profiles", action="store_true")
    ap.add_argument("--run", type=Path, help="fit this calibration.json only")
    ap.add_argument("--fit-name", default="gf180_fit.json")
    ap.add_argument("--profile-prefix", default="gf180_update")
    ap.add_argument("--fit-window", type=float, help="fit the map over |x| <= this (V)")
    a = ap.parse_args()
    RUN = a.run
    WINDOW = a.fit_window
    r = fit(not a.no_profiles, fit_name=a.fit_name, prefix=a.profile_prefix)
    print(json.dumps(dict(dac=r["dac"], comparator=r["comparator"],
                          map={u: {k: round(v, 4) if isinstance(v, float) else v for k, v in m.items()}
                               for u, m in r["map"].items()}), indent=1))
