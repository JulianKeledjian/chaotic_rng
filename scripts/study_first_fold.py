#!/usr/bin/env python3
"""Transistor-level check of the balanced first fold (docs/AUDIT_2026-11.md, A2).

The INIT preset (VRP-VRN ~ 0.1 V) lies above the map peak. For UPDATE >= 4 the
first iterate from it falls beyond the repelling fixed point of the left
branch and the state runs away to the rail. Folding the first iteration with
balanced (M/M) tails (word 13 bits 23:18 = 0x12) starts the map at its peak,
inside the attractor.

For each case this replays the real RTL gate timeline into the GF180 macro
(ngspice, zero noise) for N iterations and iterates the sampled-decision
coupling until the RTL and circuit decisions agree, as
scripts/validate_digital_system.py does. It reports the held state of every
iteration, measured on the bank being read during C_EVAL.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from build_analog_netlist import ROOT
from build_digital_system import build, OUT
from run_ngspice_regression import simulate
from validate_digital_system import replay_deck

DEFAULT_TAILS = 0x8614a1
BALANCED_TAILS = 0x4a14a1     # first fold M/M


def run_case(work: Path, vvp: Path, manifest, corner: str, update: int, tails: int,
             iterations: int, timeout: float, extra=(), mode: int = 1):
    base = work / f"{corner}_u{update}_{tails:06x}"
    base.mkdir()
    for source in OUT.iterdir():
        if source.is_file(): shutil.copy2(source, base / source.name)
    include = (base / "gf180_models.inc").read_text().replace('sm141064.ngspice" typical',
                                                             f'sm141064.ngspice" {corner}')
    (base / "gf180_models.inc").write_text(include)
    decisions = [3] * iterations
    states = []
    converged = False
    for attempt in range(iterations + 3):
        target = base / f"attempt{attempt}"
        target.mkdir(); (target / "logs").mkdir()
        for name in ("gf180_models.inc", "chaotic_rng_analog.spice"):
            shutil.copy2(base / name, target / name)
        (target / "decisions.hex").write_text("\n".join(f"{x:x}" for x in decisions) + "\n")
        proc = subprocess.run(["vvp", str(vvp), f"+decisions={target/'decisions.hex'}",
                               f"+trace={target/'controls.txt'}", f"+mode={mode}",
                               f"+iterations={iterations}", f"+update={update}", f"+tails={tails:x}", *extra],
                              capture_output=True, text=True, timeout=60)
        (target / "rtl.log").write_text(proc.stdout + proc.stderr)
        proc.check_returncode()
        rows = []
        for line in (target / "controls.txt").read_text().splitlines():
            time, gates, phase, code, index = line.split()
            rows.append((float(time), int(gates, 16), int(phase), int(code), int(index)))
        (target / "replay.spice").write_text(replay_deck(rows, manifest))
        trace = simulate("ngspice", target, target / "replay.spice", target / "replay.csv", timeout)
        measured, states = [], []
        for iteration in range(iterations):
            result = 0
            for phase in (5, 12):
                capture = next(row[0] for row in rows if row[2] == phase and row[4] == iteration)
                p = trace.at("v(LATCH_P)", capture * 1e-9); n = trace.at("v(LATCH_N)", capture * 1e-9)
                result = (result << 1) | int(p > n)
            measured.append(result)
            held = [row for row in rows if row[2] == 4 and row[4] == iteration]
            bank = iteration % 2
            t = 0.5 * (held[0][0] + held[-1][0]) * 1e-9
            states.append(trace.at(f"v(B{bank}P)", t) - trace.at(f"v(B{bank}N)", t))
        if measured == decisions:
            converged = True
            break
        decisions = measured
    # Reference kick: VRP/VRN excursion while a bank is preset, and the preset
    # error left on the written bank at the end of PRESET (ideal: settled VRP-VRN).
    kicks, preset_err = [], []
    for iteration in range(iterations):
        window = [row[0] for row in rows if row[2] == 14 and row[4] == iteration]
        if not window: continue
        a, b = window[0] * 1e-9, (window[-1] + (rows[1][0] - rows[0][0])) * 1e-9
        bank = 1 - iteration % 2
        ref = trace.at("v(VRP)", a - 1e-9) - trace.at("v(VRN)", a - 1e-9)
        dev = [max(abs(p - trace.at("v(VRP)", a - 1e-9)), abs(n - trace.at("v(VRN)", a - 1e-9)))
               for tt, p, n in zip(trace["time"], trace["v(VRP)"], trace["v(VRN)"]) if a <= tt <= b]
        kicks.append(max(dev) if dev else 0.0)
        preset_err.append(trace.at(f"v(B{bank}P)", b - 1e-10) - trace.at(f"v(B{bank}N)", b - 1e-10) - ref)
    rails = [min(trace[f"v({pin})"]) for pin in ("B0P", "B0N", "B1P", "B1N")] + \
            [max(trace[f"v({pin})"]) for pin in ("B0P", "B0N", "B1P", "B1N")]
    escaped = any(abs(x) > 0.15 for x in states) or min(rails) < 0.2 or max(rails) > 3.1
    return dict(corner=corner, update=update, first_fold="balanced" if tails == BALANCED_TAILS else "default",
                converged=converged, attempts=attempt + 1, coarse=[d >> 1 for d in decisions],
                states_mV=[round(1e3 * x, 2) for x in states], escaped=escaped,
                bank_min_V=round(min(rails), 3), bank_max_V=round(max(rails), 3),
                reference_kick_mV=[round(1e3 * k, 2) for k in kicks],
                preset_error_uV=[round(1e6 * e, 1) for e in preset_err])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corners", nargs="+", default=["typical"], choices=["typical", "ff", "ss", "fs", "sf"])
    parser.add_argument("--updates", nargs="+", type=int, default=[3, 4, 5])
    parser.add_argument("--iterations", type=int, default=8)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=2400, help="seconds per ngspice run")
    parser.add_argument("--clock-ns", type=float, default=2.0)
    parser.add_argument("--timing", nargs="*", default=[], help="e.g. eval=8 settle=2 preset=4")
    parser.add_argument("--cases", nargs="*", default=None,
                        help="update:fold pairs, e.g. 4:default 4:balanced 3:balanced (default: all)")
    args = parser.parse_args()
    manifest = build(check=True)
    output = ROOT / "results/first_fold"
    output.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run_", dir=output))
    compiled = subprocess.run(["iverilog", "-g2012", "-s", "tb_rtl_spice", "-o", str(work / "replay.vvp"),
                               "-c", "rtl/digital/files.f", "tests/rtl/tb_rtl_spice.sv"],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
    compiled.check_returncode()
    folds = {"default": DEFAULT_TAILS, "balanced": BALANCED_TAILS}
    pairs = [(int(u), folds[f]) for u, f in (s.split(":") for s in args.cases)] if args.cases else \
        [(u, t) for u in args.updates for t in folds.values()]
    cases = [(c, u, t) for c in args.corners for u, t in pairs]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda case: run_case(work, work / "replay.vvp", manifest, *case,
                                                      args.iterations, args.timeout,
                                                      [f"+{x}" for x in args.timing] + [f"+half={args.clock_ns / 2}"]), cases))
    for r in results:
        print(f"{r['corner']:8s} UPDATE={r['update']} first fold {r['first_fold']:8s} "
              f"{'ESCAPE' if r['escaped'] else 'bounded'}  converged={r['converged']} "
              f"x[n] mV = {r['states_mV']} kick mV = {r['reference_kick_mV']} preset err uV = {r['preset_error_uV']}", flush=True)
    report = dict(scope="zero-noise RTL gate replay into the GF180 macro, sampled-decision coupling",
                  iterations=args.iterations, run_directory=str(work), cases=results)
    (work / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (output / "latest.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
