#!/usr/bin/env python3
"""Stage-C style matrix for the implementation twin (modes I0..I3).

Runs the behavioural study's adaptation scenarios (nominal, fast_memory,
slow_memory, long_drift) with the study's seeds, sample counts and
disturbance laws, but with the implemented RTL arithmetic (bit-exact twin)
and a chosen analogue profile. Metrics use the study's definitions
(scripts/summarize_results.py), so rows are directly comparable with
baseline/validated_summary.

Example:
  run_twin_matrix.py --profile configs/implementation/gf180_aligned.yaml \
      --label aligned --out ../results/model/twin_aligned
"""
from __future__ import annotations
import argparse
import concurrent.futures as cf
import csv
import gzip
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import statistics as st
import subprocess

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("summ", ROOT / "scripts/summarize_results.py")
summ = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summ)

SCENARIOS = {
    "nominal": {},
    "fast_memory": {"theta1": .006, "theta2": -.004, "beta": "[0, 0, 0, 0]"},
    "slow_memory": {"theta1": .0004, "theta2": -.0002, "beta": "[0.006, -0.005, 0.004, -0.003]"},
    "long_drift": {"noise": "drift", "drift": .003},
}
CLOCK_S = 2e-9


def profile_text(base: str, scenario: str, samples: int) -> str:
    text = base
    for key, value in dict(SCENARIOS[scenario], scenario=scenario, samples=samples,
                           training=samples // 2, train_samples=samples // 2).items():
        if re.search(rf"(?m)^{key}:", text):
            text = re.sub(rf"(?m)^{key}:.*$", f"{key}: {value}", text)
        else:
            text += f"{key}: {value}\n"
    return text


def metrics(prefix: Path, mode: int):
    rows = list(csv.DictReader(open(str(prefix) + ".csv")))
    meta = json.loads(Path(str(prefix) + ".json").read_text())
    held = [r for r in rows if r["train"] == "0" and r["raw"] != "-1"]
    bits = [int(r["raw"]) for r in held]
    out = dict(attempts=len(rows), heldout=len(held), halted=meta["halted"], escape=meta["escape"],
               health_fault=meta["health_fault"])
    if not bits:
        return out
    p1 = sum(bits) / len(bits)
    cycles = int(rows[-1]["cycle"])
    out.update(
        model_state_shannon=st.mean(float(r["h"]) for r in held),
        model_state_min_entropy=st.mean(float(r["minh"]) for r in held),
        bias=p1 - .5, marginal_shannon=summ.H(p1),
        history_conditional={str(k): summ.conditional(bits, k)["estimate"] for k in (1, 2, 4, 8)},
        fault_fraction=st.mean(int(r["fault"]) for r in held),
        production_valid_fraction=st.mean(int(r["valid"]) for r in held),
        rms_trim_codes=math.sqrt(st.mean((int(r["code"])) ** 2 for r in held)),
        bits_per_second=len(rows) / (cycles * CLOCK_S),
        state_span_V=[min(float(r["x"]) for r in rows), max(float(r["x"]) for r in rows)])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", type=Path, required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--binary", type=Path, default=ROOT / "build/rng_impl")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--samples", type=int, default=8192)
    ap.add_argument("--modes", type=int, nargs="+", default=[0, 1, 2, 3])
    ap.add_argument("--scenarios", nargs="+", default=list(SCENARIOS))
    ap.add_argument("--set", nargs="*", default=[], help="key=value profile overrides")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--clock-ns", type=float, default=2.0, help="digital clock period for bits/s")
    a = ap.parse_args()
    global CLOCK_S
    CLOCK_S = a.clock_ns * 1e-9
    base = a.profile.read_text()
    for item in a.set:
        k, v = item.split("=", 1)
        base = re.sub(rf"(?m)^{k}:.*$", f"{k}: {v}", base) if re.search(rf"(?m)^{k}:", base) else base + f"{k}: {v}\n"
    a.out.mkdir(parents=True, exist_ok=True)
    jobs = [(sc, m, s) for sc in a.scenarios for m in a.modes for s in range(1, a.seeds + 1)]

    def run(job):
        sc, mode, seed = job
        cfg = a.out / "configs" / f"{sc}.yaml"
        prefix = a.out / "runs" / sc / f"I{mode}_s{seed}"
        prefix.parent.mkdir(parents=True, exist_ok=True)
        p = subprocess.run([str(a.binary), "--config", str(cfg), "--mode", str(mode), "--seed", str(seed),
                            "--out", str(prefix)], capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(f"{prefix}: {p.stderr}")
        return sc, mode, seed, metrics(prefix, mode)

    (a.out / "configs").mkdir(exist_ok=True)
    for sc in a.scenarios:
        (a.out / "configs" / f"{sc}.yaml").write_text(profile_text(base, sc, a.samples))
    with cf.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(run, jobs))
    per_run = [dict(scenario=sc, mode=m, seed=s, **r) for sc, m, s, r in results]
    agg = []
    for sc in a.scenarios:
        for m in a.modes:
            rs = [r for r in per_run if r["scenario"] == sc and r["mode"] == m and "model_state_shannon" in r]
            if not rs:
                agg.append(dict(scenario=sc, mode=m, seeds=0)); continue
            mean = lambda k: st.mean(r[k] for r in rs)
            agg.append(dict(scenario=sc, mode=m, seeds=len(rs),
                            model_state_shannon=mean("model_state_shannon"),
                            model_state_shannon_sd=st.stdev([r["model_state_shannon"] for r in rs]) if len(rs) > 1 else 0,
                            abs_bias=st.mean(abs(r["bias"]) for r in rs),
                            fault_fraction=mean("fault_fraction"),
                            production_valid_fraction=mean("production_valid_fraction"),
                            bits_per_second=mean("bits_per_second"),
                            halted_runs=sum(r["halted"] for r in rs), escaped_runs=sum(r["escape"] for r in rs)))
    report = dict(label=a.label, profile=str(a.profile), binary=str(a.binary), profile_text=base,
                  seeds=a.seeds, samples=a.samples, aggregates=agg, runs=per_run)
    (a.out / "summary.json").write_text(json.dumps(report, indent=1) + "\n")
    for r in agg:
        if r.get("seeds"):
            print(f"{a.label:10s} {r['scenario']:12s} I{r['mode']}  H {r['model_state_shannon']:.4f} "
                  f"(sd {r['model_state_shannon_sd']:.4f})  |bias| {r['abs_bias']:.4f}  "
                  f"fault {r['fault_fraction']:.3f}  bits/s {r['bits_per_second']:.3g}")


if __name__ == "__main__":
    main()
