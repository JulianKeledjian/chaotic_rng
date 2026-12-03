#!/usr/bin/env python3
"""Revision 13 output quality on the SystemC implementation model (rng_impl_sc).

The cases of scripts/plot_rev13_dynamics.py (revision-13 SPICE map fits in the post-layout
profile, results/rev13/dynamics/*.yaml) plus the revision-12 post-layout profile as the
baseline, each in the reset configuration (weights frozen after training) and the
recommended one (background adaptation 2^4, hold on saturation), mode 2, 200k acquisitions.
Streams: raw (production bits: raw where valid) and q (the coarse symbol, every acquisition).
Estimates: scripts/entropy_estimators.py (SP 800-90B-style, not the NIST tool).

Run in the container (after plot_rev13_dynamics.py):
    ./build/dk 'python3 scripts/entropy_rev13.py'
Writes results/rev13/dynamics/entropy.{json,md} (RNG_ENT_N=1000000: entropy_1000k.*).
"""
from __future__ import annotations

import concurrent.futures as fu
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from entropy_estimators import assess  # noqa: E402
from plot_rev13_dynamics import set_keys, OUT, EXE  # noqa: E402

import os
N, TRAIN = int(os.environ.get("RNG_ENT_N", 200_000)), 4096
SFX = "" if N == 200_000 else f"_{N // 1000}k"
REV12 = ROOT / "model/configs/implementation/gf180_10mhz_timer_postlayout_update1.yaml"
CONFIGS = {"reset": {}, "recommended": dict(background_log2=4, hold_on_saturation="true")}


def cases():
    summ = json.loads((OUT / "summary.json").read_text())
    out = [("rev12_postlayout", "Revision 12 post-layout profile (baseline)", REV12)]
    for r in summ:
        out.append((re.sub(r"[^A-Za-z0-9_]+", "_", r["tag"]), r["label"],
                    OUT / (re.sub(r"[^A-Za-z0-9_]+", "_", r["tag"]) + ".yaml")))
    return out


SHANNON_ONLY = bool(os.environ.get("RNG_ENT_SHANNON_ONLY"))


def h2(p):
    return float(0.0 if p in (0, 1) else -(p * np.log2(p) + (1 - p) * np.log2(1 - p)))


def cond_entropy(bits, k=8):
    """Plug-in H(b[n] | b[n-k..n-1]) in bits."""
    b = np.asarray(bits, np.int64)
    ctx = np.zeros(len(b) - k, np.int64)
    for j in range(k):
        ctx = ctx * 2 + b[j:len(b) - k + j]
    joint = np.bincount(ctx * 2 + b[k:], minlength=2 << k).reshape(-1, 2).astype(float)
    tot = joint.sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        hh = -np.nansum(joint * np.log2(joint / tot[:, None]), axis=1)
    return float(hh.sum() / joint.sum())


def lag1(b):
    b = b - b.mean()
    return float((b[1:] * b[:-1]).mean() / b.var()) if b.var() else 0.0


def job(a):
    name, label, prof, cfg = a
    tag = f"ent_{name}_{cfg}"
    p = OUT / f"{tag}.yaml"
    p.write_text(set_keys(Path(prof).read_text(), dict(samples=N, training=TRAIN, **CONFIGS[cfg])))
    r = subprocess.run([str(EXE), "--config", str(p), "--seed", "1", "--samples", str(N), "--out", str(OUT / tag)],
                       capture_output=True, text=True)
    if r.returncode:
        return dict(name=name, cfg=cfg, error=r.stderr[-500:])
    d = np.genfromtxt(OUT / f"{tag}.csv", delimiter=",", names=True, usecols=("q", "raw", "valid", "fault", "h", "minh"))
    for ext in (".csv", ".json", ".yaml"):
        (OUT / f"{tag}{ext}").unlink(missing_ok=True)
    raw = d["raw"][d["valid"] > 0].astype(int)
    q = d["q"][TRAIN:].astype(int)
    res = dict(name=name, label=label, cfg=cfg, acquisitions=int(len(d)), valid=int(len(raw)),
               faults=int((d["fault"] > 0).sum()),
               first_fault=int(np.argmax(d["fault"] > 0)) if (d["fault"] > 0).any() else None)
    v = d["valid"] > 0
    # Shannon: the model's per-decision entropy given its full analogue state (noise only), and the
    # empirical entropy of the stream (1-bit, and 8-bit-context conditional = entropy rate estimate)
    res["shannon"] = dict(model_h=float(d["h"][v].mean()) if v.any() else None,
                          model_minh=float(d["minh"][v].mean()) if v.any() else None,
                          raw_1bit=h2(raw.mean()) if len(raw) else None,
                          raw_cond8=cond_entropy(raw) if len(raw) > 10000 else None,
                          q_1bit=h2(q.mean()), q_cond8=cond_entropy(q))
    for k, b in (("raw", raw), ("q", q)):
        if len(b) < 10000 or SHANNON_ONLY:
            res[k] = None
            continue
        e = assess(b)
        res[k] = dict(ones=float(b.mean()), lag1=lag1(b.astype(float)), min_entropy=e["min"],
                      limiting=min((v, n) for n, v in e.items() if n not in ("min", "n_bits"))[1], n=len(b))
    return res


def main():
    jobs = [(n, l, p, c) for n, l, p in cases() for c in CONFIGS]
    with fu.ProcessPoolExecutor(min(len(jobs), 9)) as pool:
        res = list(pool.map(job, jobs))
    if SHANNON_ONLY:
        (OUT / f"shannon{SFX}.json").write_text(json.dumps(res, indent=1))
        L = [f"# Revision 13 Shannon entropy (SystemC model, mode 2, {N:,} acquisitions)", "",
             "model H: the model's Shannon entropy of each production decision given its full analogue state",
             "(noise only; min-entropy beside it). Stream: empirical 1-bit entropy and the 8-bit-context",
             "conditional entropy (an entropy-rate estimate) of the raw production bits and of q.", "",
             "| case | config | model H (min) | raw 1-bit | raw H(b given 8 previous) | q 1-bit | q H(q given 8 previous) |",
             "|---|---|---|---|---|---|---|"]
        g = lambda v: "—" if v is None else f"{v:.4f}"
        for r in res:
            s_ = r.get("shannon", {})
            L.append(f"| {r.get('label', r['name'])} | {r['cfg']} | {g(s_.get('model_h'))} ({g(s_.get('model_minh'))}) | "
                     f"{g(s_.get('raw_1bit'))} | {g(s_.get('raw_cond8'))} | {g(s_.get('q_1bit'))} | {g(s_.get('q_cond8'))} |")
        (OUT / f"shannon{SFX}.md").write_text("\n".join(L) + "\n")
        print("\n".join(L))
        return
    (OUT / f"entropy{SFX}.json").write_text(json.dumps(res, indent=1))
    f = lambda s, k: "—" if not s else (f"{s[k]:.3f}" if k != "lag1" else f"{s[k]:+.3f}")
    L = [f"# Revision 13 output quality (SystemC model, mode 2, {N:,} acquisitions)", "",
         "SP 800-90B-style estimators (`scripts/entropy_estimators.py`, not the NIST tool). raw = production",
         "bits (raw where valid); q = coarse symbol. *reset*: weights frozen after training; *recommended*:",
         "background adaptation 2^4 with hold. The model's map is symmetric (no apex jump).", "",
         "| case | config | valid bits | faults (first) | raw ones | raw lag-1 | raw min-entropy | limiting | q ones | q min-entropy |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        if "error" in r:
            L.append(f"| {r['name']} | {r['cfg']} | error: {r['error'][:80]} |"); continue
        L.append(f"| {r['label']} | {r['cfg']} | {r['valid']} | {r['faults']} ({r['first_fault']}) | "
                 f"{f(r['raw'], 'ones')} | {f(r['raw'], 'lag1')} | {f(r['raw'], 'min_entropy')} | "
                 f"{r['raw']['limiting'] if r['raw'] else '—'} | {f(r['q'], 'ones')} | {f(r['q'], 'min_entropy')} |")
    (OUT / f"entropy{SFX}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
