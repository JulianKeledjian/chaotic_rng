#!/usr/bin/env python3
"""Open-loop GF180 characterization that calibrates the behavioural model.

Every deck replays registered gate timelines produced by the RTL digital top
(tests/rtl/tb_timeline.sv) into CHAOTIC_RNG_ANALOG. Initial bank states are set
with .ic on the isolated storage nodes; a testbench-only differential current
between the exposed LP/LN pins provides a continuous comparator actuator.

Measurements:
  return_map   x[n] -> x[n+1] for a set of UPDATE durations
  dac          differential DAC current per code (the actuator unit)
  comparator   entropy-phase threshold versus held state and previous decisions
  referral     one M-pair input voltage that balances one DAC code

Results are written to results/calibration/<run>/calibration.json and
results/calibration/latest.json. Nothing here changes the design.
"""
from __future__ import annotations
import argparse
import concurrent.futures as futures
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
NETLIST = ROOT / "netlists/digital_gf180mcu"
TOP = "CHAOTIC_RNG_ANALOG"
# Clock period and phase durations of the replayed timelines. Defaults are the
# 2 ns fixture clock and the rev-7 reset durations; main() can override them
# (--clock-ns, --eval, --settle, --preset) before the worker pool forks.
CLOCK_NS = float(os.environ.get("RNG_CLOCK_NS", "2.0"))
TIMING = {}
VCM = 1.65
# Return maps fold once from INIT. The reset tail word makes that first fold
# balanced (M/M: no differential drive, the map would read flat), so return-map
# timelines use the revision-7 word (first fold = fold code) unless --tails is given.
RM_TAILS = "8614a1"
PHASES = dict(IDLE=0, INIT=1, GUARD=2, C_ROUTE=3, C_EVAL=4, C_CAPTURE=5, C_RELEASE=6,
              CALC_START=7, CALC_WAIT=8, E_ROUTE=9, E_SETTLE=10, E_EVAL=11, E_CAPTURE=12,
              E_RELEASE=13, PRESET=14, U_ROUTE=15, U_GUARD=16, UPDATE=17, U_RELEASE=18,
              COMMIT=19, HALT=20)


def manifest():
    return json.loads((NETLIST / "analog_manifest.json").read_text())


def compile_timeline(work: Path) -> Path:
    # private file, then an atomic rename: a running study keeps starting vvp on this path
    exe = work / "timeline.vvp"
    tmp = work / f"timeline.{os.getpid()}.vvp"
    subprocess.run(["iverilog", "-g2012", "-s", "tb_timeline", "-o", str(tmp), "-c",
                    "rtl/digital/files.f", "tests/rtl/tb_timeline.sv"], cwd=ROOT, check=True,
                   capture_output=True, text=True)
    os.replace(tmp, exe)
    return exe


def timeline(exe: Path, work: Path, decisions, **args):
    """Return [(cycle, gates, phase, trim, iteration)] from the real RTL."""
    tag = hashlib.sha1(json.dumps([decisions, sorted({**TIMING, **args}.items()), CLOCK_NS]).encode()).hexdigest()[:12]
    trace = work / f"timeline_{tag}.txt"
    if not trace.exists():
        # parallel callers may ask for the same timeline: private files, then an atomic rename
        dec = work / f"decisions_{tag}.{os.getpid()}.hex"
        dec.write_text("".join(f"{d:x}\n" for d in decisions))
        args = {**TIMING, **args}
        plus = [f"+{k}={v}" for k, v in args.items()] + [f"+half={CLOCK_NS / 2}"]
        tmp = work / f"timeline_{tag}.{os.getpid()}.tmp"
        proc = subprocess.run(["vvp", str(exe), f"+decisions={dec}", f"+trace={tmp}",
                               f"+iterations={len(decisions)}", *plus],
                              capture_output=True, text=True, timeout=120)
        if "PASS timeline" not in proc.stdout:
            raise RuntimeError(proc.stdout + proc.stderr)
        os.replace(tmp, trace)
        dec.unlink(missing_ok=True)
    rows = []
    for line in trace.read_text().split("\n"):
        if line:
            c, g, p, t, i = line.split()
            rows.append((int(c), int(g, 16), int(p), int(t), int(i)))
    return rows


def first(rows, phase, iteration=0, last=False):
    hits = [r[0] for r in rows if r[2] == PHASES[phase] and r[4] == iteration]
    return hits[-1] if last else hits[0]


def deck(rows, start, stop, ic, inject=None, measures=(), probes=(), override=None):
    """PWL gate replay from cycle `start` to `stop` (time zero at `start`).

    inject: list of (t0_ns, t1_ns, amps) differential LP->LN currents.
    override: optional function(cycle, gates) -> gates for characterization-only
    control patterns (never used to represent the implemented sequence).
    """
    pins = manifest()["entry_points"][TOP]
    controls = list(manifest()["control_bus"].values())
    sel = [r for r in rows if start <= r[0] <= stop]
    gates_at = [(CLOCK_NS * (c - start), override(c, g) if override else g) for c, g, *_ in sel]
    end = gates_at[-1][0] + 2 * CLOCK_NS
    lines = ["characterization deck", ".include gf180_models.inc",
             ".include chaotic_rng_analog.spice", "VDD VDD 0 3.3"]
    for bit, pin in enumerate(controls):
        previous = (gates_at[0][1] >> bit) & 1
        points = [(0.0, previous * 3.3)]
        for t, g in gates_at[1:]:
            value = (g >> bit) & 1
            if value != previous:
                points += [(t - .02, previous * 3.3), (t, value * 3.3)]
                previous = value
        points.append((end, previous * 3.3))
        lines.append(f"V{pin} {pin} 0 PWL(" + " ".join(f"{t:.3f}n {v:g}" for t, v in points) + ")")
    lines.append("XDUT " + " ".join("0" if p == "VSS" else p for p in pins) + " " + TOP)
    if "VREF_EXT" in pins:   # revision 12: external reference input (used only with REF_SEL = 1)
        lines.append(f"VREFX VREF_EXT 0 {os.environ.get('RNG_VREF_EXT', '1.2')}")
    # optional extra elements (e.g. pad loads, scripts/study_pad_loading.py --maps),
    # ';'-separated SPICE lines; unset in every regular characterization
    lines += [x for x in os.environ.get("RNG_DECK_EXTRA", "").split(";") if x.strip()]
    pwl = [(0.0, 0.0)]
    for t0, t1, amps in inject or []:
        pwl += [(t0 - .02, 0.0), (t0, amps), (t1, amps), (t1 + .02, 0.0)]
    pwl.append((end, 0.0))
    lines.append("IINJ LP LN PWL(" + " ".join(f"{t:.3f}n {a:.6e}" for t, a in pwl) + ")")
    if ic:
        lines.append(".ic " + " ".join(f"v({k})={v:.6f}" for k, v in ic.items()))
    # RNG_TRAN_MAXSTEP: maximum transient step (default 0.5n). With the fold one-shot, 0.5 ns
    # quantises the end of the ~20 ns fold: about +/-0.04 in effective slope and 0.3-1 mV steps
    # in return maps at a 50 ns clock. 0.1n agrees with 0.05n within 0.004
    # (results/slope_control/timestep_check.json); it is about 4x slower.
    maxstep = os.environ.get("RNG_TRAN_MAXSTEP", ".5n")
    lines += [f".tran .5n {end:.3f}n 0 {maxstep}", ".control", "set num_threads=1", "run"]
    for name, expr, t in measures:
        expr = re.sub(r"v\((\w+),(\w+)\)", r"(v(\1)-v(\2))", expr)
        lines.append(f"let m_{name} = {expr}")
        lines.append(f"meas tran {name} find m_{name} at={t:.3f}n")
        lines.append(f"echo MEAS {name} $&{name}")
    lines += ["quit", ".endc", ".end"]
    return "\n".join(lines) + "\n"


def run_deck(text: str, scratch: Path):
    work = Path(tempfile.mkdtemp(prefix="d_", dir=scratch))
    # RNG_ANALOG_NETLIST: alternative analogue netlist (post-layout: layout/pex/chaotic_rng_analog_pex.spice)
    os.symlink(os.environ.get("RNG_ANALOG_NETLIST", NETLIST / "chaotic_rng_analog.spice"),
               work / "chaotic_rng_analog.spice")
    corner = os.environ.get("GF180_CORNER", "typical")
    rc = os.environ.get("GF180_RC_CORNER", "typical")
    models = (NETLIST / "gf180_models.inc").read_text()
    (work / "gf180_models.inc").write_text(
        models.replace('sm141064.ngspice" typical', f'sm141064.ngspice" {corner}')
        .replace("res_typical", f"res_{rc}").replace("mimcap_typical", f"mimcap_{rc}"))
    (work / "deck.spice").write_text(text)
    proc = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=work, capture_output=True,
                          text=True, timeout=600)
    out = proc.stdout + proc.stderr
    if proc.returncode or re.search(r"(?i)\berror\b|singular|timestep too small", out):
        raise RuntimeError(f"ngspice failed in {work}:\n{out[-3000:]}")
    values = {m.group(1): float(m.group(2)) for m in re.finditer(r"MEAS (\w+) (\S+)", out)}
    shutil.rmtree(work)
    return values


# ---------------------------------------------------------------- experiments

def return_map_job(args):
    exe, work, scratch, x, update, *rest = args
    inject_a = rest[0] if rest else 0.0
    q = int(x > 0)
    rows = timeline(exe, work, [q << 1 | 1], mode=1, update=update, tails=TIMING.get("tails", RM_TAILS))
    start = first(rows, "GUARD")
    stop = first(rows, "COMMIT")
    ic = {"B0P": VCM + x / 2, "B0N": VCM - x / 2}
    t = lambda c: CLOCK_NS * (c - start)
    cap = first(rows, "C_CAPTURE")
    m = [("xsrc", "v(B0P,B0N)", t(first(rows, "C_EVAL"))),
         ("xhold", "v(B0P,B0N)", t(first(rows, "E_RELEASE"))),
         ("lp", "v(LATCH_P)", t(cap) - .1), ("ln", "v(LATCH_N)", t(cap) - .1),
         ("preset", "v(B1P,B1N)", t(first(rows, "U_ROUTE")) - .1),
         ("cmdst", "v(B1P)+v(B1N)", t(first(rows, "COMMIT")) - .1),
         ("xnext", "v(B1P,B1N)", t(first(rows, "COMMIT")) - .1),
         ("rp", "v(LATCH_P)", t(first(rows, "E_CAPTURE")) - .1)]
    inject = [(t(first(rows, "E_ROUTE")), t(first(rows, "E_RELEASE")), inject_a)] if inject_a else None
    v = run_deck(deck(rows, start, stop + 1, ic, inject, measures=m), scratch)
    return dict(x=x, update=update, inject_a=inject_a, raw=int(v["rp"] > 1.65),
                q_rtl=q, q_circuit=int(v["lp"] > v["ln"]),
                coarse_valid=abs(v["lp"] - v["ln"]) > 2.5, **{k: v[k] for k in
                ("xsrc", "xhold", "preset", "xnext")}, dest_cm=v["cmdst"] / 2)


def raw_decision(exe, work, scratch, x, inject_a, code_q8=0, update=1, prior=None):
    """Entropy-phase decision for held state x and LP->LN injection (A)."""
    prior = prior or []
    decisions = [d for d, _ in prior] + [int(x > 0) << 1 | 1]
    rows = timeline(exe, work, decisions, mode=1, w0=code_q8, update=update)
    n = len(prior)
    start = first(rows, "GUARD", 0)
    stop = first(rows, "E_RELEASE", n)
    t = lambda c: CLOCK_NS * (c - start)
    inject = []
    for i, (_, amps) in enumerate(prior + [(None, inject_a)]):
        inject.append((t(first(rows, "E_ROUTE", i)), t(first(rows, "E_RELEASE", i)), amps))
    # Prior iterations fold into the other bank; only the final x is controlled.
    bank = "B1" if n % 2 else "B0"
    ic = {f"{bank}P": VCM + x / 2, f"{bank}N": VCM - x / 2} if n == 0 else {}
    cap = first(rows, "E_CAPTURE", n)
    m = [("lp", "v(LATCH_P)", t(cap) - .1), ("ln", "v(LATCH_N)", t(cap) - .1)]
    v = run_deck(deck(rows, start, stop, ic, inject, m), scratch)
    if abs(v["lp"] - v["ln"]) < 2.5:
        raise RuntimeError(f"unresolved entropy decision x={x} I={inject_a}")
    return int(v["lp"] > v["ln"])


def threshold_job(args):
    """Bisection on the injected current that flips the entropy decision."""
    exe, work, scratch, x, code_q8, lo, hi, steps = args
    d_lo = raw_decision(exe, work, scratch, x, lo, code_q8)
    d_hi = raw_decision(exe, work, scratch, x, hi, code_q8)
    if d_lo == d_hi:
        return dict(x=x, code_q8=code_q8, threshold_a=None, bracket=[lo, hi], decision=d_lo)
    for _ in range(steps):
        mid = .5 * (lo + hi)
        d = raw_decision(exe, work, scratch, x, mid, code_q8)
        if d == d_lo: lo = mid
        else: hi = mid
    return dict(x=x, code_q8=code_q8, threshold_a=.5 * (lo + hi), resolution_a=hi - lo,
                low_decision=d_lo)


def memory_job(args):
    """Threshold after two forced previous decisions (raw history dependence)."""
    exe, work, scratch, prev, lo, hi, steps, big = args
    prior = [(1 << 1 | p, big if p else -big) for p in prev]
    # The final held state is whatever the circuit folded to; it is measured.
    def decide(amps):
        decisions = [d for d, _ in prior] + [3]
        rows = timeline(exe, work, decisions, mode=1)
        n = len(prior)
        start = first(rows, "GUARD", 0); stop = first(rows, "E_RELEASE", n)
        t = lambda c: CLOCK_NS * (c - start)
        inject = [(t(first(rows, "E_ROUTE", i)), t(first(rows, "E_RELEASE", i)), a)
                  for i, (_, a) in enumerate(prior + [(None, amps)])]
        cap = first(rows, "E_CAPTURE", n)
        bank = "B1" if n % 2 else "B0"
        m = [("lp", "v(LATCH_P)", t(cap) - .1), ("ln", "v(LATCH_N)", t(cap) - .1),
             ("lp0", "v(LATCH_P)", t(first(rows, "E_CAPTURE", 0)) - .1),
             ("lp1", "v(LATCH_P)", t(first(rows, "E_CAPTURE", 1)) - .1),
             ("x", f"v({bank}P,{bank}N)", t(cap))]
        v = run_deck(deck(rows, start, stop, {}, inject, m), scratch)
        forced = [int(v["lp0"] > 1.65), int(v["lp1"] > 1.65)]
        return int(v["lp"] > v["ln"]), forced, v["x"]
    d_lo, forced, x = decide(lo)
    d_hi, _, _ = decide(hi)
    if d_lo == d_hi:
        return dict(previous=prev, forced=forced, x=x, threshold_a=None)
    for _ in range(steps):
        mid = .5 * (lo + hi)
        d, _, _ = decide(mid)
        if d == d_lo: lo = mid
        else: hi = mid
    return dict(previous=prev, forced=forced, x=x, threshold_a=.5 * (lo + hi), resolution_a=hi - lo)


def referral_job(args):
    """Pair-A(M) alone: input x that balances an injected current (V per A)."""
    exe, work, scratch, x, lo, hi, steps = args
    def decide(amps):
        rows = timeline(exe, work, [int(x > 0) << 1 | 1], mode=1)
        start = first(rows, "GUARD"); stop = first(rows, "E_RELEASE")
        t = lambda c: CLOCK_NS * (c - start)
        def only_pair_a(cycle, gates):
            phase = next(r[2] for r in rows if r[0] == cycle)
            if phase in (PHASES["E_EVAL"], PHASES["E_CAPTURE"]):
                gates &= ~(0b111 << 6)  # pair B tails off; pair A stays on M
            return gates
        inject = [(t(first(rows, "E_ROUTE")), t(first(rows, "E_RELEASE")), amps)]
        cap = first(rows, "E_CAPTURE")
        m = [("lp", "v(LATCH_P)", t(cap) - .1), ("ln", "v(LATCH_N)", t(cap) - .1)]
        v = run_deck(deck(rows, start, stop, {"B0P": VCM + x / 2, "B0N": VCM - x / 2},
                          inject, m, override=only_pair_a), scratch)
        return int(v["lp"] > v["ln"])
    d_lo, d_hi = decide(lo), decide(hi)
    if d_lo == d_hi:
        return dict(x=x, threshold_a=None)
    for _ in range(steps):
        mid = .5 * (lo + hi)
        if decide(mid) == d_lo: lo = mid
        else: hi = mid
    return dict(x=x, threshold_a=.5 * (lo + hi), resolution_a=hi - lo)


def dac_unit_job(args):
    """Differential DAC current per code at the latch nodes, measured in-circuit
    by finding the injection that cancels a code (same comparator, same phase)."""
    exe, work, scratch, code, lo, hi, steps = args
    return threshold_job((exe, work, scratch, 0.0, code * 256, lo, hi, steps)) | dict(code=code)


def main():
    global CLOCK_NS
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--quick", action="store_true", help="coarser sweeps")
    ap.add_argument("--updates", type=int, nargs="+", default=[1, 2, 3, 4, 5, 6])
    ap.add_argument("--only", nargs="+", default=["return_map", "comparator", "dac", "referral", "memory"])
    ap.add_argument("--corner", default="typical", choices=["typical", "ff", "ss", "fs", "sf"],
                    help="MOS corner (passives stay typical)")
    ap.add_argument("--clock-ns", type=float, default=CLOCK_NS, help="clock period (default 2 ns)")
    ap.add_argument("--eval", type=int, help="EVAL clocks (default 256)")
    ap.add_argument("--settle", type=int, help="SETTLE clocks (default 64)")
    ap.add_argument("--preset", type=int, help="PRESET clocks (default 100)")
    ap.add_argument("--tag", default="", help="suffix for results/calibration/latest<tag>.json")
    ap.add_argument("--timer", help="word 25 (hex): fold one-shot {trim, enable}; default the reset value 9")
    ap.add_argument("--tails", help="word 13 (hex) tail codes; default the reset value")
    ap.add_argument("--rc-corner", default="typical", choices=["typical", "ss", "ff"],
                    help="poly-resistor and MIM corner")
    a = ap.parse_args()
    CLOCK_NS = a.clock_ns
    for key in ("eval", "settle", "preset", "timer", "tails"):
        if getattr(a, key) is not None: TIMING[key] = getattr(a, key)
    os.environ["GF180_CORNER"] = a.corner
    os.environ["GF180_RC_CORNER"] = a.rc_corner
    out = ROOT / "results/calibration"
    out.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run_", dir=out))
    work = run / "timelines"; work.mkdir()
    scratch = run / "decks"; scratch.mkdir()
    exe = compile_timeline(run)
    report = dict(netlist_sha256=manifest()["sha256"], corner=a.corner, rc_corner=a.rc_corner, supply_V=3.3,
                  temperature_C=25, clock_ns=CLOCK_NS, timing=dict(TIMING), scope=(
                  "Deterministic, noise-free, mismatch-free transient characterization of "
                  "CHAOTIC_RNG_ANALOG driven by RTL gate timelines."))
    began = time.time()
    xs = [round(-0.15 + 0.01 * i, 3) for i in range(31)]
    xs = [x for x in xs if x != 0] + [-.004, -.002, .002, .004]
    if a.quick:
        xs = [-.12, -.08, -.04, -.01, .01, .04, .08, .12]
    with futures.ProcessPoolExecutor(a.jobs) as pool:
        if "return_map" in a.only:
            jobs = [(exe, work, scratch, x, u) for u in a.updates for x in sorted(xs)]
            # Pre-generate timelines serially (cached files) to avoid races.
            for u in a.updates:
                for q in (0, 1):
                    timeline(exe, work, [q << 1 | 1], mode=1, update=u, tails=TIMING.get("tails", RM_TAILS))
            report["return_map"] = sorted(pool.map(return_map_job, jobs),
                                          key=lambda r: (r["update"], r["x"]))
            print(f"return map: {len(jobs)} decks, {time.time()-began:.0f}s", flush=True)
        unit = 100e-9
        if "dac" in a.only:
            for code in (-8, -2, 0, 2, 8):
                timeline(exe, work, [1], mode=1, w0=code * 256)
                timeline(exe, work, [3], mode=1, w0=code * 256)
            jobs = [(exe, work, scratch, c, -2e-6 + c * 2.0e-7, 2e-6 + c * 2.0e-7, 22) for c in (-8, -2, 0, 2, 8)]
            dac = list(pool.map(dac_unit_job, jobs))
            report["dac"] = dac
            pts = [(d["code"], d["threshold_a"]) for d in dac if d["threshold_a"] is not None]
            n = len(pts); mx = sum(c for c, _ in pts) / n; my = sum(i for _, i in pts) / n
            slope = sum((c - mx) * (i - my) for c, i in pts) / sum((c - mx) ** 2 for c, _ in pts)
            unit = slope
            report["dac_fit"] = dict(amps_per_code=slope, offset_a=my - slope * mx,
                                     note="LP->LN injection that balances one DAC code")
            print(f"dac: {unit:.4e} A/code, {time.time()-began:.0f}s", flush=True)
        if "comparator" in a.only:
            cx = [-.12, -.08, -.04, -.02, -.01, -.004, .004, .01, .02, .04, .08, .1]
            if a.quick: cx = [-.08, -.01, .01, .08]
            for x in cx:
                timeline(exe, work, [int(x > 0) << 1 | 1], mode=1, w0=0)
            span = max(2e-6, 40 * abs(unit))
            jobs = [(exe, work, scratch, x, 0, -span, span, 22) for x in cx]
            report["comparator"] = list(pool.map(threshold_job, jobs))
            print(f"comparator: {time.time()-began:.0f}s", flush=True)
        if "referral" in a.only:
            for x in (-.004, .004):
                timeline(exe, work, [int(x > 0) << 1 | 1], mode=1)
            span = max(4e-6, 200 * abs(unit))
            jobs = [(exe, work, scratch, x, -span, span, 24) for x in (-.004, .004)]
            report["referral"] = list(pool.map(referral_job, jobs))
            print(f"referral: {time.time()-began:.0f}s", flush=True)
        if "memory" in a.only:
            span = max(2e-6, 40 * abs(unit))
            big = 60 * abs(unit)
            for prev in ((0, 0), (0, 1), (1, 0), (1, 1)):
                timeline(exe, work, [3, 3, 3], mode=1)
            jobs = [(exe, work, scratch, prev, -span, span, 22, big)
                    for prev in ((0, 0), (0, 1), (1, 0), (1, 1))]
            report["memory"] = list(pool.map(memory_job, jobs))
            print(f"memory: {time.time()-began:.0f}s", flush=True)
    report["elapsed_s"] = time.time() - began
    (run / "calibration.json").write_text(json.dumps(report, indent=2) + "\n")
    if a.corner == "typical" and a.rc_corner == "typical":
        (out / f"latest{a.tag}.json").write_text(json.dumps(dict(report, run=str(run)), indent=2) + "\n")
    shutil.rmtree(scratch, ignore_errors=True)
    print(run / "calibration.json")


if __name__ == "__main__":
    main()
