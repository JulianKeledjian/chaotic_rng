#!/usr/bin/env python3
"""Dynamics and entropy of the tent-map oscillator across configurations.

For each configuration (fold timing, fold trim, corner, correction mode,
output select, disturbance scenario, loop timing) the calibrated twin
(model/build/rng_impl) or the fold-timing SystemC prototype (rng_fold_sc)
runs 4096 training + 131072 measured iterations. Reported per configuration:

  Poincaré (first-return) map   x[n+1] against x[n], with the SPICE return-map
                                points it was fitted to, and the invariant density
  autocorrelation               x, coarse bit q, raw bit, lags 1..64
  power spectral density        Welch, cycles per iteration
  entropy                       SP 800-90B-style min-entropy estimators
                                (scripts/entropy_estimators.py; not the NIST tool)
                                of the raw and q streams, the twin's model-state
                                Shannon/min entropy of the raw decision, the
                                Lyapunov exponent of the map, and 8-bit-context
                                conditional entropy of q and raw.

Map profiles: gf180_10mhz_update1.yaml (step 1: clock-counted 100 ns fold
into 3.333 pF) and the FOLD_TIMER profiles written from
results/fold_timer/maps.json (0.6 pF banks; SPICE return maps per trim and
corner). The twin has no map noise: map statistics are those of the
deterministic map driven only by the comparator decisions' raw_shift (0).

Writes results/oscillator_dynamics/{summary.json, README.md, *.png}.
"""
from __future__ import annotations
import argparse
import concurrent.futures
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd
from scipy import signal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from entropy_estimators import assess  # noqa: E402

MODEL = ROOT / "model"
PROFILES = MODEL / "configs/implementation"
OUT = ROOT / "results/oscillator_dynamics"
MAPS = ROOT / "results/fold_timer/maps.json"
TRAIN, N = 4096, 1 << 17
SCEN = {"nominal": {}, "fast_memory": {"theta1": .006, "theta2": -.004, "beta": "[0, 0, 0, 0]"},
        "slow_memory": {"theta1": .0004, "theta2": -.0002, "beta": "[0.006, -0.005, 0.004, -0.003]"},
        "long_drift": {"noise": "drift", "drift": .003}}
MAP_KEYS = ("map_offset", "map_slope", "map_curvature", "map_share")


def set_keys(text, keys):
    for k, v in keys.items():
        text = re.sub(rf"(?m)^{k}:.*$", f"{k}: {v}", text) if re.search(rf"(?m)^{k}:", text) else text + f"{k}: {v}\n"
    return text


def write_timer_profiles():
    """FOLD_TIMER twin profiles: the full trim-4 calibration (comparator, DAC,
    timing) with each SPICE return-map fit substituted."""
    base = (PROFILES / "gf180_10mhz_timer_update1.yaml")
    if not base.exists():
        raise SystemExit("run the trim-4 calibration first (docs/AUDIT_2026-11.md §10)")
    maps = json.loads(MAPS.read_text())
    names = {}
    for name, m in maps.items():
        text = set_keys(base.read_text(), dict(map_offset=f"{m['offset']:.6g}", map_slope=f"{m['slope']:.6g}",
                                               map_curvature=f"{m['curvature']:.6g}", map_share=f"{m['share']:.6g}"))
        text = text.replace("calibration: ", f"calibration: FOLD_TIMER {name}; ", 1)
        path = PROFILES / f"gf180_fold_{name}.yaml"
        path.write_text(text)
        names[name] = path
    return names


def configurations():
    p10 = PROFILES / "gf180_10mhz_update1.yaml"
    t = lambda name: PROFILES / f"gf180_fold_{name}.yaml"
    c = []
    add = lambda name, group, profile, **o: c.append(dict(name=name, group=group, profile=str(profile), **o))
    # fold timing and trim (mode 2, nominal)
    add("clocked_3.333pF", "fold", p10, spice="step1", label="clock-counted 100 ns, 3.333 pF (step 1)")
    for k in (0, 2, 4, 6, 7):
        add(f"timer_trim{k}", "fold", t(f"timer_trim{k}"), spice=f"timer_trim{k}", label=f"one-shot trim {k}, 0.6 pF")
    for corner in ("ff", "ss", "fs", "sf"):
        add(f"timer_trim4_{corner}", "corner", t(f"timer_trim4_{corner}"), spice=f"timer_trim4_{corner}",
            label=f"one-shot trim 4, MOS {corner}")
    for rc in ("ss", "ff"):
        add(f"timer_trim4_rc{rc}", "corner", t(f"timer_trim4_rc{rc}"), spice=f"timer_trim4_rc{rc}",
            label=f"one-shot trim 4, poly/MIM {rc}")
    for cc in ("ss", "ff"):
        add(f"timer_trim4_{cc}_rc{cc}", "corner", t(f"timer_trim4_{cc}_rc{cc}"), spice=f"timer_trim4_{cc}_rc{cc}",
            label=f"one-shot trim 4, MOS {cc} + poly/MIM {cc}")
    # correction modes and outputs (one-shot trim 4)
    for m in (0, 1, 3):
        add(f"mode{m}", "mode", t("timer_trim4"), spice="timer_trim4", keys=dict(mode=m), label=f"correction mode {m}")
    add("output_q", "output", t("timer_trim4"), spice="timer_trim4", keys=dict(output_select=1), label="output = coarse q")
    add("output_raw_xor_q", "output", t("timer_trim4"), spice="timer_trim4", keys=dict(output_select=2),
        label="output = raw XOR q")
    add("no_map", "output", t("timer_trim4"), keys=dict(no_map="true"), label="no-map baseline (x = preset)")
    for scen in ("fast_memory", "slow_memory", "long_drift"):
        add(f"{scen}_mode2", "scenario", t("timer_trim4"), spice="timer_trim4", scenario=scen, label=f"{scen}, mode 2")
        add(f"{scen}_mode0", "scenario", t("timer_trim4"), spice="timer_trim4", scenario=scen, keys=dict(mode=0),
            label=f"{scen}, mode 0")
    # background adaptation (CONTROL 22:19 = 4, hold on saturation): weights keep
    # tracking after training instead of freezing (audit finding A5)
    bgk = dict(background_log2=4, hold_on_saturation="true")
    for m in (1, 2, 3):
        add(f"mode{m}_background", "background", t("timer_trim4"), spice="timer_trim4", keys=dict(mode=m, **bgk),
            label=f"correction mode {m}, background adaptation 2^4")
    for scen in ("fast_memory", "slow_memory", "long_drift"):
        add(f"{scen}_mode2_background", "background", t("timer_trim4"), spice="timer_trim4", scenario=scen,
            keys=bgk, label=f"{scen}, mode 2, background adaptation 2^4")
    add("output_q_background", "background", t("timer_trim4"), spice="timer_trim4",
        keys=dict(output_select=1, **bgk), label="output = coarse q, background adaptation")
    # loop timing (SystemC prototype, profile map)
    add("free_running", "timing", t("timer_trim4"), spice="timer_trim4", tool="fold",
        args=["--arch", "free", "--map", "profile", "--clock-ns", "20", "--c-pf", "0.6", "--t-fold-ns", "19.5"],
        label="self-timed, decoupled (offset-only trim)")
    add("lockstep", "timing", t("timer_trim4"), spice="timer_trim4", tool="fold",
        args=["--arch", "lockstep", "--map", "profile", "--clock-ns", "100", "--c-pf", "0.6", "--t-fold-ns", "19.5"],
        label="self-timed, lockstep (digital in loop)")
    return c


def run(cfg, tmp):
    d = Path(tempfile.mkdtemp(dir=tmp))
    keys = {**SCEN[cfg.get("scenario", "nominal")], "scenario": cfg.get("scenario", "nominal"),
            "samples": TRAIN + N, "training": TRAIN, "train_samples": TRAIN, **cfg.get("keys", {})}
    (d / "p.yaml").write_text(set_keys(Path(cfg["profile"]).read_text(), keys))
    exe = MODEL / "build" / ("rng_fold_sc" if cfg.get("tool") == "fold" else "rng_impl")
    p = subprocess.run([str(exe), "--config", str(d / "p.yaml"), "--seed", "1", "--out", str(d / "r"),
                        *cfg.get("args", [])], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"{cfg['name']}: {p.stderr}")
    return pd.read_csv(d / "r.csv")


def acf(v, lags=64):
    v = np.asarray(v, float) - np.mean(v)
    if v.std() == 0:
        return np.zeros(lags)
    f = np.fft.rfft(v, 2 * len(v))
    a = np.fft.irfft(f * np.conj(f))[:lags + 1]
    return (a / a[0])[1:]


def cond_entropy(bits, k=8):
    """Plug-in H(b[n] | b[n-k..n-1]) in bits."""
    b = np.asarray(bits, np.int64)
    ctx = np.zeros(len(b) - k, np.int64)
    for j in range(k):
        ctx = ctx * 2 + b[j:len(b) - k + j]
    y = b[k:]
    joint = np.bincount(ctx * 2 + y, minlength=2 << k).reshape(-1, 2).astype(float)
    tot = joint.sum(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        h = -np.nansum(joint * np.log2(joint / tot[:, None]), axis=1)
    return float(h.sum() / joint.sum())


def analyse(cfg, df, profile_text):
    m = df.iloc[TRAIN:] if len(df) > TRAIN + 1000 else df
    x, q, raw = m["x"].to_numpy(), m["q"].to_numpy().astype(int), m["raw"].to_numpy().astype(int)
    out = m["out"].to_numpy().astype(int) if "out" in m and (m["out"] >= 0).all() else raw
    get = lambda k: float(re.search(rf"(?m)^{k}:\s*(\S+)", profile_text)[1])
    off, sl, cu, sh = (get(k) for k in MAP_KEYS)
    deriv = sh * (-sl * np.sign(x) - 2 * cu * x) + (1 - sh)
    no_map = cfg.get("keys", {}).get("no_map") == "true"
    r = dict(name=cfg["name"], group=cfg["group"], label=cfg["label"], iterations=int(len(m)),
             map=dict(offset=off, slope=sl, curvature=cu, share=sh, effective_slope=sh * sl - (1 - sh)),
             lyapunov_bits=None if no_map else float(np.mean(np.log2(np.abs(deriv)))),
             x_mV=dict(mean=float(1e3 * x.mean()), sd=float(1e3 * x.std()), min=float(1e3 * x.min()),
                       max=float(1e3 * x.max())),
             q_ones=float(q.mean()), raw_ones=float(raw.mean()), out_ones=float(out.mean()),
             model_h=float(m["h"].mean()), model_minh=float(m["minh"].mean()),
             valid_fraction=float(m["valid"].mean()),
             cond_entropy8=dict(q=cond_entropy(q), raw=cond_entropy(raw), out=cond_entropy(out)),
             acf=dict(x=acf(x).tolist(), q=acf(q).tolist(), raw=acf(raw).tolist(), out=acf(out).tolist()))
    psd = {}
    for k, v in (("x", x), ("q", q), ("raw", raw), ("out", out)):
        f, p = signal.welch(np.asarray(v, float) - np.mean(v), fs=1.0, nperseg=4096)
        psd[k] = (f.tolist(), p.tolist())
    r["psd"] = psd
    return r, x, q, raw, out


def entropy_job(args):
    name, streams = args
    return name, {k: (None if v is None or np.std(v) == 0 else assess(v)) for k, v in streams.items()}


# -------------------------------------------------------------------- plots
SURFACE, INK, INK2, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#8a8984", "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]


def style():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": MUTED, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
        "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": .6,
        "axes.spines.top": False, "axes.spines.right": False, "font.size": 9, "axes.titlesize": 10,
        "axes.titleweight": "semibold", "axes.titlelocation": "left", "lines.linewidth": 1.6,
        "legend.frameon": False, "legend.fontsize": 8})
    return plt


def blues():
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list("blues", [SURFACE, "#86b6ef", "#2a78d6", "#184f95"])


def panel(plt, r, x, spice_points, path):
    fig, ax = plt.subplots(2, 2, figsize=(10, 7.2))
    fig.suptitle(f"{r['name']}: {r['label']}", x=.01, ha="left", fontsize=11, fontweight="semibold")
    a = ax[0, 0]
    xs, xn = 1e3 * x[:-1], 1e3 * x[1:]
    if np.ptp(xs) > 0:
        a.hist2d(xs, xn, bins=220, cmap=blues(), cmin=1, norm=__import__("matplotlib").colors.LogNorm())
        g = np.linspace(xs.min() - 5, xs.max() + 5, 400) / 1e3
        mp = r["map"]
        w = mp["offset"] - mp["slope"] * np.abs(g) - mp["curvature"] * g * g
        a.plot(1e3 * g, 1e3 * (mp["share"] * w + (1 - mp["share"]) * g), color=SERIES[1], lw=1.2,
               label="fitted map (first fold excluded)")
        a.plot(1e3 * g, 1e3 * g, color=MUTED, lw=.8, ls="--", label="identity")
    if spice_points:
        p = np.array(spice_points)
        p = p[np.abs(p[:, 0]) <= .09]   # the fitted window
        a.plot(1e3 * p[:, 0], 1e3 * p[:, 1], "o", ms=4, color=SERIES[2], mec=SURFACE, mew=1,
               label="SPICE return map")
    a.set(title="Poincaré (first-return) map", xlabel="x[n] (mV)", ylabel="x[n+1] (mV)")
    if a.get_legend_handles_labels()[0]:
        a.legend(loc="lower left")
    a = ax[0, 1]
    if np.ptp(x) > 0:
        a.hist(1e3 * x, bins=200, color=SERIES[0], density=True)
    lam = r["lyapunov_bits"]
    a.set(title="Invariant density of x" + (f"  (λ = {lam:.3f} bit/iteration)" if lam is not None else ""),
          xlabel="x (mV)", ylabel="density")
    a = ax[1, 0]
    lags = np.arange(1, 65)
    band = 2 / math.sqrt(r["iterations"])
    a.axhspan(-band, band, color=GRID, alpha=.6, lw=0)
    for k, (s, c) in enumerate((("x", SERIES[0]), ("q", SERIES[1]), ("raw", SERIES[2]))):
        a.plot(lags, r["acf"][s], color=c, lw=1.4, marker="o" if s == "raw" else None, ms=3, label=s)
    a.set(title="Autocorrelation (grey: ±2/√N)", xlabel="lag (iterations)", ylabel="ρ")
    a.legend(loc="upper right")
    a = ax[1, 1]
    for s, c in (("x", SERIES[0]), ("q", SERIES[1]), ("raw", SERIES[2])):
        f, p = r["psd"][s]
        p = np.array(p)
        if p.max() > 0:
            a.semilogy(f[1:], p[1:] / np.mean(p[1:]), color=c, lw=1, label=s)
    a.set(title="Power spectral density (normalised to mean)", xlabel="frequency (cycles/iteration)",
          ylabel="PSD / mean")
    a.legend(loc="lower right")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def bifurcation(plt, maps, pulse, path):
    """Deterministic map against one-shot pulse, interpolating the SPICE fits
    over the trim codes (typical) and extending to the clock-counted points."""
    trims = sorted(int(k[10:]) for k in maps if re.fullmatch(r"timer_trim\d", k))
    width = {r["code"]: r["width_ns"] for r in pulse if r["corner"] == "typical" and r.get("rc_corner", "typical")
             == "typical" and r["enable"] == 1 and r["vdd"] == 3.3 and r["temp"] == 25}
    t = np.array([width[k] for k in trims])
    coef = {key: np.array([maps[f"timer_trim{k}"][key] for k in trims]) for key in ("offset", "slope", "curvature", "share")}
    grid = np.linspace(t.min(), t.max(), 400)
    fig, ax = plt.subplots(2, 1, figsize=(9, 6.4), sharex=True)
    lyap = []
    for tg in grid:
        o, s, c, sh = (np.interp(tg, t, coef[k]) for k in ("offset", "slope", "curvature", "share"))
        # balanced first fold: the orbit starts at the map peak, as on the chip
        xv, pts, lam = sh * o + (1 - sh) * sh * .1, [], []
        for i in range(1500):
            w = o - s * abs(xv) - c * xv * xv
            d = sh * (-s * np.sign(xv) - 2 * c * xv) + (1 - sh)
            xv = sh * w + (1 - sh) * xv
            if abs(xv) > .6:          # escape (state range), as the twin counts it
                pts, lam = [], [np.nan]
                break
            if i >= 300:
                pts.append(xv); lam.append(math.log2(abs(d) + 1e-300))
        ax[0].plot(np.full(len(pts), tg), 1e3 * np.array(pts), ",", color=SERIES[0], alpha=.35)
        lyap.append(np.mean(lam))
    for k, tk in zip(trims, t):
        ax[0].axvline(tk, color=GRID, lw=.8, zorder=0)
        ax[1].annotate(f"trim {k}", (tk, 0), xytext=(2, 4), textcoords="offset points", fontsize=7,
                       color=INK2, rotation=90, va="bottom", ha="left")
    ax[0].set(title="Attractor against fold one-shot pulse (0.6 pF, typical; SPICE fits interpolated)",
              ylabel="x (mV)")
    ax[1].plot(grid, lyap, color=SERIES[1])
    ax[1].axhline(0, color=MUTED, lw=.8)
    ax[1].set(title="Lyapunov exponent", xlabel="one-shot pulse (ns)", ylabel="λ (bit/iteration)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def entropy_figure(plt, results, path):
    rows = [r for r in results]
    fig, ax = plt.subplots(figsize=(9, .32 * len(rows) + 1.4))
    y = np.arange(len(rows))[::-1]
    series = (("raw min-entropy (90B-style min)", lambda r: r["entropy"]["raw"]["min"] if r["entropy"]["raw"] else 0, SERIES[0], "o"),
              ("q min-entropy (90B-style min)", lambda r: r["entropy"]["q"]["min"] if r["entropy"]["q"] else 0, SERIES[1], "s"),
              ("map λ (bit/iteration)", lambda r: r["lyapunov_bits"] if r["lyapunov_bits"] is not None else np.nan, SERIES[2], "D"))
    for label, f, c, mk in series:
        ax.plot([f(r) for r in rows], y, mk, color=c, ms=6, mec=SURFACE, mew=1, label=label, ls="none")
    ax.set_yticks(y, [r["name"] for r in rows])
    ax.axvline(0, color=MUTED, lw=.8)
    ax.set(xlabel="bits per bit (λ: bits per iteration)", xlim=(-0.05, 1.05), ylim=(-.7, len(rows) - .3))
    ax.set_title("Entropy by configuration (131,072 iterations each)", pad=26)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, borderaxespad=.2)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def overview(plt, results, path):
    by = {r["name"]: r for r in results}
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
    lags = np.arange(1, 65)
    for (name, label), c in zip((("mode0", "mode 0"), ("mode1", "mode 1"), ("timer_trim4", "mode 2"), ("mode3", "mode 3")), SERIES):
        if name in by:
            ax[0].plot(lags[:16], by[name]["acf"]["raw"][:16], color=c, marker="o", ms=3, label=label)
    ax[0].set(title="Raw-bit autocorrelation by correction mode", xlabel="lag", ylabel="ρ")
    ax[0].legend()
    for (name, label), c in zip((("timer_trim0", "trim 0"), ("timer_trim4", "trim 4"), ("timer_trim7", "trim 7"),
                                 ("clocked_3.333pF", "clocked, 3.333 pF")), SERIES):
        if name in by:
            f, p = by[name]["psd"]["q"]
            p = np.array(p)
            if p.max() > 0:
                ax[1].semilogy(f[1:], p[1:] / p[1:].mean(), color=c, lw=1, label=label)
    ax[1].set(title="Coarse-bit q PSD by fold", xlabel="cycles/iteration", ylabel="PSD / mean")
    ax[1].legend()
    for (name, label), c in zip((("timer_trim4", "lockstep / clocked"), ("free_running", "free-running"),
                                 ("slow_memory_mode2", "slow memory, mode 2"), ("slow_memory_mode0", "slow memory, mode 0")), SERIES):
        if name in by:
            f, p = by[name]["psd"]["raw"]
            p = np.array(p)
            ax[2].semilogy(f[1:], p[1:] / p[1:].mean(), color=c, lw=1, label=label)
    ax[2].set(title="Raw-bit PSD: loop timing and disturbance", xlabel="cycles/iteration", ylabel="PSD / mean")
    ax[2].legend()
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def spice_points_for(cfg, maps):
    key = cfg.get("spice")
    if key == "step1":
        fit = json.loads((ROOT / "results/calibration/gf180_fit_10mhz.json").read_text())
        d = json.loads(Path(fit["sources"]["return_map"]).read_text())
        return [(r["xsrc"], r["xnext"]) for r in d["return_map"] if r["update"] == 1 and r.get("inject_a", 0) == 0]
    return maps[key]["points"] if key in maps else None


def report(results, path):
    L = ["# Oscillator dynamics and entropy by configuration", "",
         "Generated by `scripts/study_oscillator_dynamics.py` (docs/AUDIT_2026-11.md §10). Each",
         f"configuration: {TRAIN} training + {N:,} measured iterations of the calibrated twin (seed 1).",
         "Entropy columns are SP 800-90B-style estimators reimplemented in",
         "`scripts/entropy_estimators.py` (minimum over ten estimators; **not** the NIST tool),",
         "the twin's model-state entropies of the raw decision (ground truth for the model), and",
         "plug-in conditional entropy given 8 previous bits. λ: Lyapunov exponent of the",
         "deterministic map along the orbit.", "",
         "| configuration | eff. slope | λ (bit/it) | x range (mV) | q ones | H(q\\|8) | q min-H | raw ones | raw ρ1 | H(raw\\|8) | raw min-H | model h / min-h | output min-H | figure |",
         "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|"]
    for r in results:
        e = r["entropy"]
        fmt = lambda v: "—" if v is None else f"{v:.3f}"
        L.append(f"| {r['name']} | {r['map']['effective_slope']:.3f} | {fmt(r['lyapunov_bits'])} | "
                 f"{r['x_mV']['min']:.0f} .. {r['x_mV']['max']:.0f} | {r['q_ones']:.3f} | {r['cond_entropy8']['q']:.3f} | "
                 f"{fmt(e['q']['min'] if e['q'] else None)} | {r['raw_ones']:.3f} | {r['acf']['raw'][0]:+.3f} | "
                 f"{r['cond_entropy8']['raw']:.3f} | {fmt(e['raw']['min'] if e['raw'] else None)} | "
                 f"{r['model_h']:.3f} / {r['model_minh']:.3f} | {fmt(e['out']['min'] if e.get('out') else None)} | "
                 f"[png]({r['name']}.png) |")
    L += ["", "Per-estimator results are in `summary.json` (`entropy.raw`, `entropy.q`, `entropy.out`).",
          "Overview figures: `fig_entropy.png`, `fig_bifurcation.png`, `fig_overview.png`."]
    path.write_text("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    write_timer_profiles()
    maps = json.loads(MAPS.read_text())
    cfgs = [c for c in configurations() if c["name"].startswith(a.only)]
    OUT.mkdir(parents=True, exist_ok=True)
    plt = style()
    results, streams = [], []
    with tempfile.TemporaryDirectory() as tmp:
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            frames = list(pool.map(lambda c: run(c, tmp), cfgs))
    for cfg, df in zip(cfgs, frames):
        r, x, q, raw, out = analyse(cfg, df, Path(cfg["profile"]).read_text())
        panel(plt, r, x, spice_points_for(cfg, maps), OUT / f"{cfg['name']}.png")
        results.append(r)
        streams.append((cfg["name"], dict(raw=raw, q=q, out=out if cfg.get("keys", {}).get("output_select") else None)))
        print("ran", cfg["name"], flush=True)
    with concurrent.futures.ProcessPoolExecutor(a.jobs) as pool:
        ent = dict(pool.map(entropy_job, streams))
    for r in results:
        r["entropy"] = ent[r["name"]]
    entropy_figure(plt, results, OUT / "fig_entropy.png")
    overview(plt, results, OUT / "fig_overview.png")
    bifurcation(plt, maps, json.loads((ROOT / "results/fold_timer/pulse.json").read_text()), OUT / "fig_bifurcation.png")
    slim = [{k: v for k, v in r.items() if k != "psd"} for r in results]
    (OUT / "summary.json").write_text(json.dumps(slim, indent=1) + "\n")
    report(results, OUT / "README.md")
    print(OUT / "README.md")


if __name__ == "__main__":
    main()
