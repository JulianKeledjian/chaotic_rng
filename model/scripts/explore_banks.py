#!/usr/bin/env python3
"""Delay-line / up-down-counter bank exploration (study model, A2 family).

Sweeps feature bank x adaptation rule x scenario with rng_bank, tunes the
step size per combination on seeds 101..110 and reports seeds 1..20 at the
tuned step (and at the study's default step). Writes results.json and
results.md under results/model/bank_exploration/.
"""
import argparse, concurrent.futures, json, pathlib, subprocess, statistics as st

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "results/model/bank_exploration"
NOMINAL = ["theta1=0.002", "theta2=-0.001", "beta=[0.0005, 0.0004, 0.0003, 0.0002]"]
SCENARIOS = {  # name: (plant, continuous, overrides on the slow_memory base)
    "nominal": ("study", False, ["scenario=nominal"] + NOMINAL),
    "fast_memory": ("study", False, ["scenario=fast_memory", "theta1=0.006", "theta2=-0.004", "beta=[0, 0, 0, 0]"]),
    "slow_memory": ("study", False, ["scenario=slow_memory"]),
    "long_drift": ("study", False, ["scenario=long_drift", "noise=drift", "drift=0.003"] + NOMINAL),
    "exp_memory": ("exp", False, ["scenario=exp_memory", "beta=[0, 0, 0, 0]"]),
    "slow_memory_track": ("study", True, ["scenario=slow_memory"]),
    "long_drift_track": ("study", True, ["scenario=long_drift", "noise=drift", "drift=0.003"] + NOMINAL),
    "exp_memory_track": ("exp", True, ["scenario=exp_memory", "beta=[0, 0, 0, 0]"]),
}
BANKS = ["none", "disjoint", "nested", "haar", "uniform", "dyadic8", "leaky4", "leaky_long"]
ADAPTS = ["lms", "gs", "gsn", "newton"]
RATES = [0.0625, 0.125, 0.25, 0.5, 1, 2, 4]
TUNE, EVAL = "101:110", "1:20"


def run(binary, base, scen, bank, adapt, seeds, rates, block=64):
    plant, cont, sets = SCENARIOS[scen]
    cmd = [str(binary), "--config", str(base), "--bank", bank, "--adapt", adapt, "--plant", plant,
           "--seeds", seeds, "--rates", ",".join(map(str, rates)), "--block", str(block)]
    for s in sets:
        cmd += ["--set", s]
    if cont:
        cmd.append("--continuous")
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return [json.loads(l) for l in out.splitlines()]


def summarise(rows):
    h = [r["test_h"] for r in rows]
    curve = [st.mean(c) for c in zip(*[r["curve"] for r in rows])]
    train = [st.mean(r["curve"][:16]) for r in rows]  # first 1024 samples
    return dict(mean=st.mean(h), sd=st.stdev(h) if len(h) > 1 else 0.0, per_seed=h,
                early_train=st.mean(train), early_per_seed=train,
                min=min(h), faults=sum(r["faults"] for r in rows), curve=curve)


def converge(curve, final, block, train_blocks):
    """Samples until the seed-mean curve first reaches 90% of its gain."""
    start = curve[0]
    if final - start < 0.02:
        return None
    target = start + 0.9 * (final - start)
    for i, v in enumerate(curve[:train_blocks]):
        if v >= target:
            return (i + 1) * block
    return None


def job(a, scen, bank, adapt):
    tune = run(a.binary, a.base, scen, bank, adapt, TUNE, RATES)
    by = {r: [x for x in tune if x["rate_scale"] == r] for r in RATES}
    best = max(RATES, key=lambda r: st.mean(x["test_h"] for x in by[r]) - 1e-3 * sum(x["faults"] for x in by[r]))
    ev = run(a.binary, a.base, scen, bank, adapt, EVAL, sorted({1, best}))
    res = {}
    for label, r in (("default", 1), ("tuned", best)):
        s = summarise([x for x in ev if x["rate_scale"] == r])
        cont = SCENARIOS[scen][1]
        s["converge_samples"] = None if cont else converge(s["curve"], s["mean"], 64, 4096 // 64)
        s["rate_scale"] = r
        res[label] = s
    return dict(scenario=scen, bank=bank, adapt=adapt, **res)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=pathlib.Path, default=ROOT / "build/rng_bank")
    ap.add_argument("--base", type=pathlib.Path, required=True, help="study slow_memory stage-C yaml")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [(s, "none", "none") for s in SCENARIOS]
    jobs += [(s, b, ad) for s in SCENARIOS for b in BANKS for ad in ADAPTS if not (b == "none" and ad != "lms")]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(lambda j: job(a, *j), jobs))
    (OUT / "results.json").write_text(json.dumps(results, indent=1))
    print(f"{len(results)} combinations -> {OUT/'results.json'}")


if __name__ == "__main__":
    main()
