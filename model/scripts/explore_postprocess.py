#!/usr/bin/env python3
"""Output-side whitening versus source-side (DFE) correction, study model.

For A0 (no trim), A1 (fast DFE) and A2 (binary multiscale DFE) traces from
rng_bank, applies post-processors to the held-out raw bits and compares the
empirical statistics with the model-state (physical) entropy each output bit
carries. Deterministic invertible maps (predictive XOR, LFSR scrambling)
cannot change the physical entropy rate; compressing maps (XOR-2, von
Neumann) can raise entropy per output bit only by discarding bits.
"""
import json, math, pathlib, subprocess, statistics as st, sys
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from summarize_results import conditional, block, H  # study estimators
from explore_banks import SCENARIOS

OUT = ROOT.parent / "results/model/bank_exploration"
CONFIGS = {"A0": ("none", "none"), "A1": ("none", "lms"), "A2": ("disjoint", "lms")}
SEEDS = range(1, 21)


def traces(scen, arch, tmp):
    bank, adapt = CONFIGS[arch]
    plant, cont, sets = SCENARIOS[scen]
    cmd = [str(ROOT / "build/rng_bank"), "--config", str(OUT / "base_slow_memory.yaml"), "--bank", bank,
           "--adapt", adapt, "--plant", plant, "--seeds", "1:20", "--trace", str(tmp / f"{scen}_{arch}")]
    for s in sets:
        cmd += ["--set", s]
    subprocess.run(cmd, check=True, capture_output=True)
    for seed in SEEDS:
        d = np.genfromtxt(tmp / f"{scen}_{arch}_s{seed}.csv", delimiter=",", names=True)
        t = d[(d["train"] == 0) & (d["acquired"] == 1)]
        yield t["raw"].astype(int), t["p"], len(d[d["train"] == 0])


def predictive_xor(b):
    """o_n = b_n XOR sign(LMS prediction from past raw bits). Invertible."""
    w = np.zeros(7); out = np.empty_like(b); hist = np.ones(62)
    for n, bit in enumerate(b):
        f = np.array([1, hist[0], hist[1], hist[2:6].mean(), hist[6:14].mean(), hist[14:30].mean(), hist[30:62].mean()])
        y = f @ w
        out[n] = bit ^ int(y > 0)
        w += 0.01 * ((2 * bit - 1) - y) * f
        hist = np.roll(hist, 1); hist[0] = 2 * bit - 1
    return out


def scramble(b):
    s, out = 0xACE1, np.empty_like(b)
    for n, bit in enumerate(b):
        fb = ((s >> 0) ^ (s >> 2) ^ (s >> 3) ^ (s >> 5)) & 1
        s = (s >> 1) | (fb << 15)
        out[n] = bit ^ (s & 1)
    return out


def process(name, b, p):
    """Returns (output bits, physical entropy per output bit)."""
    hb = np.array([H(x) for x in p])
    if name in ("raw", "predictive_xor", "lfsr_scramble"):
        o = b if name == "raw" else predictive_xor(b) if name == "predictive_xor" else scramble(b)
        return o, hb.mean()  # bijective causal maps keep the entropy rate
    m = len(b) // 2
    b1, b2, p1, p2 = b[0:2 * m:2], b[1:2 * m:2], p[0:2 * m:2], p[1:2 * m:2]
    if name == "xor2":  # piling-up estimate, pair treated as independent
        e = 2 * (p1 - .5) * (p2 - .5)
        return b1 ^ b2, np.mean([H(.5 - x) for x in e])
    if name == "von_neumann":
        keep = b1 != b2
        a = p1 * (1 - p2); c = (1 - p1) * p2
        hv = np.array([H(x / (x + y)) if x + y > 0 else 0 for x, y in zip(a, c)])
        return b1[keep], float(np.sum(hv * (a + c)) / max(np.sum(a + c), 1e-12))
    raise ValueError(name)


def metrics(o, raw_len, attempts):
    x = o.astype(float); c = x - x.mean(); var = (c * c).mean()
    acf = max(abs((c[:-k] * c[k:]).mean() / var) for k in range(1, 17)) if var > 0 else 1.0
    return dict(rate=len(o) / attempts, bias=abs(x.mean() - .5), acf_max=acf,
                cond8=conditional(o.tolist(), 8)["estimate"], block8=block(o.tolist(), 8)["estimate_per_bit"])


def main():
    tmp = OUT / "traces"; tmp.mkdir(parents=True, exist_ok=True)
    procs = ["raw", "predictive_xor", "lfsr_scramble", "xor2", "von_neumann"]
    rows = []
    for scen in ["nominal", "slow_memory", "long_drift", "exp_memory"]:
        for arch in CONFIGS:
            acc = {pname: [] for pname in procs}
            for b, p, attempts in traces(scen, arch, tmp):
                for pname in procs:
                    if len(b) < 256:  # seed faulted out (health/clip): no output
                        acc[pname].append(dict(rate=0., bias=None, acf_max=None, cond8=None, block8=None,
                                               phys_per_bit=None, phys_per_attempt=0., dead=1))
                        continue
                    o, hphys = process(pname, b, p)
                    m = metrics(o, len(b), attempts)
                    m["phys_per_bit"] = hphys
                    m["phys_per_attempt"] = hphys * m["rate"]
                    m["dead"] = 0
                    acc[pname].append(m)
            for pname, ms in acc.items():
                rows.append(dict(scenario=scen, arch=arch, post=pname,
                                 **{k: (st.mean(v) if (v := [m[k] for m in ms if m[k] is not None]) else None) for k in ms[0]}))
                r = rows[-1]
                f = lambda k: "  n/a" if r[k] is None else f"{r[k]:.3f}"
                print(f"{scen:12s} {arch} {pname:15s} rate {f('rate')} bias {f('bias')} acf {f('acf_max')} "
                      f"Hcond8 {f('cond8')} Hblock8 {f('block8')} | phys/bit {f('phys_per_bit')} "
                      f"phys/attempt {f('phys_per_attempt')} dead {r['dead']*20:.0f}", flush=True)
    (OUT / "postprocess.json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
