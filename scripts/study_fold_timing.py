#!/usr/bin/env python3
"""Fold-timing architecture study with the SystemC prototype rng_fold_sc.

Compares (model/include/fold_timing.h):
  clocked   fold pulse = UPDATE clocks into C_STATE (10 MHz, 3.333 pF today);
  timer     clocked sequencer + local fold one-shot (200 fF banks);
  lockstep  self-timed analogue loop, digital correction via 2-FF handshake;
  free      self-timed loop decoupled from the digital (offset-only trim).

Parts: A map vs pulse length; B corner/timer-error robustness; C throughput;
D entropy by disturbance scenario. Writes results/fold_timing/summary.json and
README.md. Map metrics are of the deterministic map (the twin has no map noise
except timer jitter); entropy metrics are the twin's model-state p, h, min-h of
the raw (noise-comparator) decision.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import csv
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "model/build/rng_fold_sc"
BASE = (ROOT / "model/configs/implementation/gf180_10mhz_update1.yaml").read_text()
OUT = ROOT / "results/fold_timing"
SCEN = {"nominal": {}, "fast_memory": {"theta1": .006, "theta2": -.004, "beta": "[0, 0, 0, 0]"},
        "slow_memory": {"theta1": .0004, "theta2": -.0002, "beta": "[0.006, -0.005, 0.004, -0.003]"},
        "long_drift": {"noise": "drift", "drift": .003}}
N = 8192

# Clocked sequencer counts per clock period for 200 fF banks: settle >= 50 ns,
# preset >= 10 tau (24 ns), self-timed EVAL (latch <= 1 clock + 4), UPDATE window >= pulse.
TIMER_COUNTS = {100: dict(settle=1, preset=1, update=1), 50: dict(settle=1, preset=1, update=1),
                20: dict(settle=3, preset=2, update=1)}
CLOCKED_10MHZ = dict(arch="clocked", clock_ns=100, c_pf=3.333)                 # reset bank
TIMER = dict(arch="timer", c_pf=0.2, t_fold_ns=7.49, clock_ns=50, self_timed_eval=1, **TIMER_COUNTS[50])
SELF = dict(c_pf=0.2, t_fold_ns=7.49, clock_ns=20)


def profile(scen, samples):
    text = BASE
    for k, v in {**SCEN[scen], "scenario": scen, "samples": samples, "training": samples // 2,
                 "train_samples": samples // 2}.items():
        text = re.sub(rf"(?m)^{k}:.*$", f"{k}: {v}", text) if re.search(rf"(?m)^{k}:", text) else text + f"{k}: {v}\n"
    return text


def run(case, tmp):
    label, opts = case
    opts = dict(opts)
    scen, seed, mode, samples = opts.pop("scenario", "nominal"), opts.pop("seed", 1), opts.pop("mode", 2), opts.pop("samples", N)
    d = Path(tempfile.mkdtemp(dir=tmp))
    (d / "p.yaml").write_text(profile(scen, samples))
    args = [str(BIN), "--config", str(d / "p.yaml"), "--mode", str(mode), "--seed", str(seed), "--out", str(d / "r")]
    for k, v in opts.items():
        args += ["--" + k.replace("_", "-"), str(v)]
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"{label}: {p.stderr}")
    j = json.loads((d / "r.json").read_text())
    rows = list(csv.DictReader(open(d / "r.csv")))
    return label, dict(options=dict(opts, scenario=scen, seed=seed, mode=mode), **j, **metrics(rows, j))


def metrics(rows, j):
    f = lambda k: np.array([float(r[k]) for r in rows])
    x, q, raw, valid = f("x"), f("q"), f("raw"), f("valid").astype(bool)
    slope, curv, share, first = f("slope"), f("curvature"), f("share"), f("first").astype(bool)
    t = f("t_ns")
    half = len(rows) // 2
    sel = valid if valid.sum() > 100 else np.arange(len(rows)) >= half
    out = dict(valid_fraction=float(valid.mean()))
    dt = np.diff(t)
    out["iteration_ns"] = dict(mean=float(dt.mean()), sd=float(dt.std()), min=float(dt.min()), max=float(dt.max()))
    out["h"] = float(f("h")[sel].mean()); out["minh"] = float(f("minh")[sel].mean())
    b = raw[sel]
    out["raw_ones"] = float(b.mean())
    out["raw_lag1"] = float(np.corrcoef(b[:-1], b[1:])[0, 1]) if b.std() > 0 else 1.0
    # deterministic map: Lyapunov exponent (bits/iteration) along the orbit
    ok = ~first & (slope > 0)
    if j["map"] == "table" and ok.any():
        deriv = share * (-slope * np.sign(x) - 2 * curv * x) + (1 - share)
        out["lyapunov_bits"] = float(np.mean(np.log2(np.abs(deriv[ok]) + 1e-300)))
        out["slope_mean"] = float(slope[ok].mean())
        out["t_eq_mean"] = float(f("t_eq")[ok].mean()); out["t_fold_sd"] = float(f("t_fold")[ok].std())
    out["x_range_mV"] = [float(1e3 * x.min()), float(1e3 * x.max())]
    out["q_ones"] = float(q.mean())
    out["q_lag1"] = float(np.corrcoef(q[:-1], q[1:])[0, 1]) if q.std() > 0 else 1.0
    runs, best, last = 0, 0, None
    for v in q:
        runs = runs + 1 if v == last else 1; last = v; best = max(best, runs)
    out["q_longest_run"] = best
    # q conditional entropy H(q_n | q_{n-1..n-3}) (bits), a plug-in estimate
    k = 3
    if len(q) > 1000:
        ctx = {}
        for n in range(k, len(q)):
            key = tuple(q[n - k:n]); ctx.setdefault(key, [0, 0])[int(q[n])] += 1
        tot = sum(a + b for a, b in ctx.values())
        out["q_cond_entropy_bits"] = float(sum((a + b) / tot * (-(a / (a + b)) * math.log2(a / (a + b) or 1) -
                                                                (b / (a + b)) * math.log2(b / (a + b) or 1))
                                               for a, b in ctx.values() if a + b))
    out["preset_residual_max_uV"] = float(1e6 * np.abs(f("preset_residual")).max())
    out["t_wait_digital_mean_ns"] = float(f("t_wait_digital").mean())
    return out


def cases():
    c = []
    # A: map vs fold pulse, 200 fF, typical
    for t in (3, 4, 5, 6, 7, 7.49, 8, 9, 10, 11, 12, 13, 14):
        c.append((f"A/t{t:g}", dict(TIMER, t_fold_ns=t)))
    # A2: bank size at constant 200 fF-equivalent pulse (charge sharing with the buffer input)
    for c_pf in (0.2, 0.4, 0.6, 1.0):
        t = 1.49 + (7.49 - 1.49) * c_pf / 0.2
        c.append((f"A2/c{c_pf:g}pF_t{t:.1f}ns", dict(TIMER, c_pf=c_pf, t_fold_ns=round(t, 2), clock_ns=100, **TIMER_COUNTS[100])))
    # A3: escape boundary by corner
    for corner in ("typical", "ff", "ss"):
        for t in (9.5, 10, 10.5, 11, 11.5):
            c.append((f"A3/{corner}/t{t:g}", dict(TIMER, corner=corner, t_fold_ns=t)))
    # B: corners
    for corner in ("typical", "ff", "ss", "fs", "sf"):
        c.append((f"B/clocked_10MHz_3.333pF/{corner}", dict(CLOCKED_10MHZ, corner=corner)))
        for err in (-.2, -.1, 0, .1, .2):
            c.append((f"B/timer_err{err:+.0%}/{corner}", dict(TIMER, corner=corner, timer_error=err)))
        c.append((f"B/timer_tracked/{corner}", dict(TIMER, corner=corner, timer_track=1)))
    for jit in (.01, .05):
        c.append((f"B/timer_jitter{jit:.0%}/typical", dict(TIMER, timer_jitter=jit)))
    # C: throughput (typical, nominal, mode 2 unless stated)
    c.append(("C/clocked_10MHz_reset_bank", dict(CLOCKED_10MHZ)))
    c.append(("C/clocked_10MHz_min_counts", dict(CLOCKED_10MHZ, settle=1, self_timed_eval=1)))
    for clk in (100, 50, 20):
        c.append((f"C/timer_{1000 / clk:g}MHz", dict(TIMER, clock_ns=clk, **TIMER_COUNTS[clk])))
    for clk in (100, 20):
        for mode in (1, 2, 3):
            c.append((f"C/lockstep_{1000 / clk:g}MHz_mode{mode}", dict(SELF, arch="lockstep", clock_ns=clk, mode=mode)))
    c.append(("C/free_50MHz", dict(SELF, arch="free")))
    c.append(("C/lockstep_50MHz_settle20", dict(SELF, arch="lockstep", settle_ns=20)))
    c.append(("C/free_50MHz_settle20", dict(SELF, arch="free", settle_ns=20)))
    # D: entropy by scenario (200 fF map, same seeds)
    for scen in SCEN:
        for seed in (1, 2, 3, 4):
            c.append((f"D/{scen}/timer_mode2/{seed}", dict(TIMER, scenario=scen, seed=seed)))
            c.append((f"D/{scen}/lockstep_mode2/{seed}", dict(SELF, arch="lockstep", scenario=scen, seed=seed)))
            c.append((f"D/{scen}/free_offset_only/{seed}", dict(SELF, arch="free", scenario=scen, seed=seed)))
            c.append((f"D/{scen}/free_no_trim/{seed}", dict(SELF, arch="free", scenario=scen, seed=seed, mode=0)))
    return c


def report(r):
    """results/fold_timing/README.md from summary.json."""
    L = ["# Fold-timing prototypes (SystemC, `rng_fold_sc`)", "",
         "Generated by `scripts/study_fold_timing.py`; architectures and assumptions in",
         "`model/include/fold_timing.h` and docs/AUDIT_2026-11.md §9. 8192 iterations, the second",
         "half valid (training 4096); mode 2 unless stated. λ is the Lyapunov exponent of the",
         "deterministic map (bits/iteration); h and min-h are the twin's model-state entropies of",
         "the raw noise-comparator decision.", ""]
    g = lambda k: r[k]
    L += ["## A. Map against fold pulse (timer, 200 fF banks, typical)", "",
          "| pulse (ns) | slope | λ (bits) | H(q\\|3 past) | x range (mV) | escapes |", "|---:|---:|---:|---:|---|---:|"]
    for k in [k for k in r if k.startswith("A/")]:
        v = g(k); lo, hi = v["x_range_mV"]
        L.append(f"| {k[3:]} | {v['slope_mean']:.3f} | {v['lyapunov_bits']:.3f} | {v.get('q_cond_entropy_bits', 0):.3f} | "
                 f"{lo:.0f} .. {hi:.0f} | {v['escapes']} |")
    L += ["", "Bank size at constant 200 fF-equivalent pulse (charge sharing with the buffer input, 19.4 fF):", "",
          "| C_STATE, pulse | share | λ | preset residual (µV) |", "|---|---:|---:|---:|"]
    for k in [k for k in r if k.startswith("A2/")]:
        v = g(k); c = float(k.split("/c")[1].split("pF")[0])
        L.append(f"| {k[4:]} | {c / (c + .019404):.3f} | {v['lyapunov_bits']:.3f} | {v['preset_residual_max_uV']:.1f} |")
    L += ["", "Escape boundary (escapes in 8192 iterations, re-INIT after each):", "",
          "| corner | " + " | ".join(f"{t} ns" for t in (9.5, 10, 10.5, 11, 11.5)) + " |", "|---|" + "---:|" * 5]
    for corner in ("typical", "ff", "ss"):
        L.append(f"| {corner} | " + " | ".join(f"{g(f'A3/{corner}/t{t:g}')['escapes']} (s {g(f'A3/{corner}/t{t:g}')['slope_mean']:.2f})"
                                               for t in (9.5, 10, 10.5, 11, 11.5)) + " |")
    corners = ("typical", "ff", "ss", "fs", "sf")
    archs = ["clocked_10MHz_3.333pF"] + [f"timer_err{e:+.0%}" for e in (-.2, -.1, 0, .1, .2)] + ["timer_tracked"]
    L += ["", "## B. Corners: slope / λ", "",
          "| architecture | " + " | ".join(corners) + " | slope spread |", "|---|" + "---|" * 6]
    for a in archs:
        vs = [g(f"B/{a}/{c}") for c in corners]
        sl = [v["slope_mean"] for v in vs]
        L.append(f"| {a} | " + " | ".join(f"{v['slope_mean']:.3f} / {v['lyapunov_bits']:.2f}" for v in vs) +
                 f" | {100 * (max(sl) - min(sl)) / sl[0]:.1f} % |")
    for j in ("1%", "5%"):
        v = g(f"B/timer_jitter{j}/typical")
        L.append(f"| timer, jitter {j} rms | {v['slope_mean']:.3f} / {v['lyapunov_bits']:.2f} | | | | | |")
    L += ["", "## C. Throughput (typical, nominal scenario)", "",
          "| case | Mb/s | iteration (ns) mean ± sd [min, max] | waiting for digital (ns) | h | min-h |",
          "|---|---:|---|---:|---:|---:|"]
    for k in [k for k in r if k.startswith("C/")]:
        v = g(k); it = v["iteration_ns"]
        L.append(f"| {k[2:]} | {v['rate_mbps']:.3f} | {it['mean']:.0f} ± {it['sd']:.1f} [{it['min']:.0f}, {it['max']:.0f}] | "
                 f"{v['t_wait_digital_mean_ns']:.0f} | {v['h']:.3f} | {v['minh']:.3f} |")
    L += ["", "## D. Entropy by disturbance scenario (mean of seeds 1-4)", "",
          "| scenario | architecture | h | min-h | ones | lag-1 | valid | health alarms |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    import collections
    agg = collections.defaultdict(list)
    for k, v in r.items():
        if k.startswith("D/"):
            _, scen, arch, _ = k.split("/"); agg[(scen, arch)].append(v)
    for (scen, arch), vs in agg.items():
        m = lambda key: float(np.mean([v[key] for v in vs]))
        L.append(f"| {scen} | {arch} | {m('h'):.3f} | {m('minh'):.3f} | {m('raw_ones'):.3f} | {m('raw_lag1'):+.3f} | "
                 f"{m('valid_fraction'):.3f} | {sum(v['health_fault'] for v in vs)}/{len(vs)} |")
    (OUT / "README.md").write_text("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--only", default="", help="label prefix filter")
    ap.add_argument("--report", action="store_true", help="rewrite README.md from summary.json only")
    a = ap.parse_args()
    if a.report:
        return report(json.loads((OUT / "summary.json").read_text()))
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [k for k in cases() if k[0].startswith(a.only)]
    with tempfile.TemporaryDirectory() as tmp, concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = dict(pool.map(lambda k: run(k, tmp), todo))
    name = "summary.json" if not a.only else f"summary_{a.only.replace('/', '_')}.json"  # partial runs
    (OUT / name).write_text(json.dumps(results, indent=1) + "\n")
    print(f"{len(results)} runs -> {OUT / name}")
    if not a.only:
        report(results)


if __name__ == "__main__":
    main()
