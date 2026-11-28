#!/usr/bin/env python3
"""Figures for verification results that previously existed only as CSV/JSON.

  results/gf180_blocks/fig_gf180_blocks.png          GF180 block regression, 5 MOS corners
  results/digital_system/fig_rtl_spice_replay.png    RTL-driven SPICE replay of the macro
  results/calibration/fig_calibration.png            corner return maps, DAC, comparator
  results/model/bank_exploration/fig_*.png           delay-line bank / decorrelation study
Palette: reference categorical slots 1-5 (validated light mode); text in ink tokens.
"""
import json, math, os, pathlib, sys
os.environ.setdefault("MPLCONFIGDIR", "/tmp/chaotic-rng-matplotlib")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from spice_results import Trace  # noqa: E402

SURFACE, INK, INK2, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#8a8984", "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
BLUES = ["#86b6ef", "#5f9ae6", "#3d80dc", "#2a78d6", "#1f5fae", "#184f95"]  # sequential, light->dark
CORNERS = ["typical", "ff", "ss", "fs", "sf"]
CCOL = dict(zip(CORNERS, SERIES))
plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": MUTED, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": .6,
    "axes.spines.top": False, "axes.spines.right": False, "font.size": 9, "axes.titlesize": 10,
    "axes.titleweight": "semibold", "axes.titlelocation": "left", "lines.linewidth": 1.6,
    "legend.frameon": False, "legend.fontsize": 8})


def end_label(ax, x, y, text, color):
    ax.annotate(text, (x, y), xytext=(4, 0), textcoords="offset points", va="center",
                fontsize=7.5, color=INK2)
    ax.plot([x], [y], "o", ms=3.5, color=color, mec=SURFACE, mew=1)


def end_labels(ax, items, gap_px=10):
    """items: (x, y, text, color). Markers at the true ends; labels pushed apart vertically."""
    ax.figure.canvas.draw()
    tr = ax.transData
    pts = sorted(((tr.transform((x, y))[1], x, y, t, c) for x, y, t, c in items))
    placed = []
    for py, *_ in pts:
        placed.append(max(py, placed[-1] + gap_px) if placed else py)
    shift = np.mean([p[0] for p in pts]) - np.mean(placed)  # keep the stack centred on its lines
    placed = [p + shift for p in placed]
    dx = (ax.get_xlim()[1] - ax.get_xlim()[0]) * .012
    for (py0, x, y, t, c), py in zip(pts, placed):
        ax.plot([x], [y], "o", ms=3.5, color=c, mec=SURFACE, mew=1, zorder=5)
        ly = tr.inverted().transform((0, py))[1]
        ax.annotate(t, (x, y), xytext=(x + dx, ly), textcoords="data", va="center", fontsize=7.5,
                    color=INK2, annotation_clip=False)


def save(fig, path, note=None):
    if note:
        fig.text(.01, .005, note, fontsize=7, color=MUTED, ha="left", va="bottom")
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("wrote", path.relative_to(ROOT))


# ------------------------------------------------------------------ GF180 --
def gf180_blocks():
    latest = json.loads((ROOT / "results/gf180_blocks/latest.json").read_text())
    run = pathlib.Path(latest["run_directory"])
    tests = {(t["name"], t["corner"]): t for t in latest["tests"]}
    fig, axs = plt.subplots(2, 3, figsize=(13, 7.2))
    # (a) reference spacing
    ax = axs[0, 0]
    for k, (name, key) in enumerate([("VRP−VCM", ("vrp_V", "vcm_V")), ("VCM−VRN", ("vcm_V", "vrn_V"))]):
        vals = [1e3 * (tests[("bias_refs", c)]["metrics"][key[0]] - tests[("bias_refs", c)]["metrics"][key[1]]) for c in CORNERS]
        ax.plot(np.arange(5) + (k - .5) * .18, vals, "o", ms=6, color=SERIES[k], label=name)
    ax.axhline(50, color=MUTED, lw=1, ls="--"); ax.text(4.35, 50.25, "VDD/66", fontsize=7.5, color=INK2)
    ax.axhspan(47.5, 52.5, color=GRID, alpha=.5, lw=0)
    ax.set_xticks(range(5), CORNERS); ax.set_ylabel("reference step (mV)"); ax.set_ylim(46, 54)
    ax.set_title("a  Reference ladder steps (pass band ±5%)"); ax.legend(loc="lower left", ncol=2)
    # (b) latch decision near threshold (typical)
    ax = axs[0, 1]
    t = Trace.read(run / "typical/latch.csv")
    from run_gf180_block_regression import LATCH_CASES  # noqa
    idx = {(m, round(d * 1e3, 1)): i for i, (m, d, code) in enumerate(LATCH_CASES) if code is None}
    time = np.array(t["time"]) * 1e9
    items = []
    for k, (label, key) in enumerate([("x = +2 mV", ("coarse", 2.0)), ("x = +1.5 mV (resolves low)", ("coarse", 1.5)),
                                      ("x = −2 mV", ("coarse", -2.0))]):
        i = idx[key]
        y = np.array(t[f"v(qp{i})"]) - np.array(t[f"v(qn{i})"])
        ax.plot(time, y, color=SERIES[k], lw=1.4 if k != 1 else 2.2, ls="-" if k != 1 else (0, (4, 2)))
        items.append((80, y[np.searchsorted(time, 80)], label, SERIES[k]))
    ax.axvspan(30, 550, color=GRID, alpha=.35, lw=0)
    ax.text(31, 3.6, "tails enabled", fontsize=7.5, color=INK2)
    ax.set_xlim(0, 80); ax.set_ylim(-3.8, 3.9); ax.set_xlabel("time (ns)"); ax.set_ylabel("LATCH_P − LATCH_N (V)")
    ax.set_title("b  Coarse decision near threshold (typical)")
    end_labels(ax, items, 12)
    # (c) pair transfer
    ax = axs[0, 2]
    pair_items = []
    for c in CORNERS:
        tp = Trace.read(run / c / "pair.csv")
        x = np.array(tp["v(diff)"]) * 1e3
        di = (np.array(tp["i(vdp1)"]) - np.array(tp["i(vdn1)"])) * 1e6
        ax.plot(x, di, color=CCOL[c], lw=1.3)
        pair_items.append((x[-1], di[-1], c, CCOL[c]))
    ax.set_xlabel("H_P − H_N (mV)"); ax.set_ylabel("D_P − D_N current (µA)")
    ax.set_title("c  Input-pair transfer, coarse tails (HL)"); ax.set_xlim(-125, 160)
    end_labels(ax, pair_items)
    # (d) fold
    ax = axs[1, 0]
    from run_gf180_block_regression import FOLD_X  # noqa
    order = np.argsort(FOLD_X)
    fold_items = []
    for c in CORNERS:
        tf = Trace.read(run / c / "fold.csv")
        at = 28e-9
        y = [1e3 * (tf.at(f"v(wp{i})", at) - tf.at(f"v(wn{i})", at)) for i in range(len(FOLD_X))]
        xs = [1e3 * FOLD_X[i] for i in order]; ys = [y[i] for i in order]
        ax.plot(xs, ys, "-o", ms=4, color=CCOL[c], lw=1.3)
        fold_items.append((xs[-1], ys[-1], c, CCOL[c]))
    ax.axhline(100, color=MUTED, lw=1, ls="--"); ax.text(-50, 92, "preset VRP−VRN", fontsize=7.5, color=INK2)
    ax.set_xlabel("state x (mV)"); ax.set_ylabel("destination after 6 ns UPDATE (mV)")
    ax.set_title("d  One fold update: |x| tent, ± symmetric"); ax.set_xlim(-55, 68)
    end_labels(ax, fold_items)
    # (e) DAC INL
    ax = axs[1, 1]
    dac_items = []
    for c in CORNERS:
        td = Trace.read(run / c / "tb_dac_sweep.csv")
        code = np.array(td["v(code)"]); en = np.array(td["v(enable)"]) > .5
        p, n = np.array(td["i(vlp)"])[en], np.array(td["i(vln)"])[en]; code = code[en]
        unit = np.mean(p + n) / 512
        inl = (p - n + 2 * code * unit) / (2 * unit)
        ax.plot(code, inl, color=CCOL[c], lw=1.1)
        dac_items.append((code[-1], inl[-1], f"{c} ({unit*1e9:.0f} nA unit)", CCOL[c]))
    ax.axhline(0, color=MUTED, lw=.8)
    ax.set_xlabel("trim code"); ax.set_ylabel("INL (LSB)"); ax.set_xlim(-205, 290)
    ax.set_title("e  Binary trim DAC INL, 401 codes (limit 0.05 LSB)")
    end_labels(ax, dac_items)
    # (f) resolution times
    ax = axs[1, 2]
    for k, (label, key) in enumerate([("coarse ±10 mV", "coarse_+10mV_resolve_ns"),
                                      ("entropy, x = 0, code +5", "entropy_+0mV_code+5_resolve_ns")]):
        ax.plot(np.arange(5) + (k - .5) * .18, [tests[("latch", c)]["metrics"][key] for c in CORNERS], "o", ms=6,
                color=SERIES[k], label=label)
    ax.set_xticks(range(5), CORNERS); ax.set_ylabel("ns from tail enable to rail > VDD/2")
    ax.set_ylim(0, 12); ax.legend(loc="lower left")
    ax.set_title("f  Latch resolution time (eval window 512 ns)")
    n_pass = sum(t["passed"] for t in latest["tests"])
    fig.suptitle(f"GF180 CHAOTIC_RNG_ANALOG block regression — {n_pass}/{len(latest['tests'])} check groups pass "
                 f"over 5 MOS corners (3.3 V, 25 °C)", x=.01, ha="left", fontsize=11, fontweight="semibold")
    fig.tight_layout(rect=(0, .02, 1, .96))
    save(fig, ROOT / "results/gf180_blocks/fig_gf180_blocks.png",
         "Current 152-MOS macro subcircuits with installed GF180MCU-D models; biases from the macro's own BIAS_REFS_V4. "
         "Coarse threshold measured at +1.5..+2.0 mV in every corner. No noise, mismatch or extraction.")


# ----------------------------------------------------------------- replay --
def replay():
    summary = json.loads((ROOT / "results/digital_system/latest.json").read_text())
    run = pathlib.Path(summary["run_directory"])
    d = run / "typical/mode2_attempt2"
    if not (d / "replay.csv").exists():
        d = sorted((run / "typical").glob("mode2_attempt*"))[-1]
    t = Trace.read(d / "replay.csv")
    time = np.array(t["time"]) * 1e6
    fig, axs = plt.subplots(4, 1, figsize=(11, 7.4), sharex=True, gridspec_kw=dict(height_ratios=[1.4, 1, 1, .9]))
    ax = axs[0]
    for k, (name, a, b) in enumerate([("bank 0", "b0p", "b0n"), ("bank 1", "b1p", "b1n")]):
        y = (np.array(t[f"v({a})"]) - np.array(t[f"v({b})"])) * 1e3
        ax.plot(time, y, color=SERIES[k], label=name, lw=1.2)
    ax.set_ylabel("bank differential (mV)"); ax.legend(loc="upper right", ncol=2)
    ax.set_title("Stored chaotic state: one bank read while the other is preset and written")
    ax = axs[1]
    ax.plot(time, t["v(latch_p)"], color=SERIES[0], lw=1.1, label="LATCH_P")
    ax.plot(time, t["v(latch_n)"], color=SERIES[1], lw=1.1, label="LATCH_N")
    ax.set_ylabel("V"); ax.legend(loc="upper right", ncol=2); ax.set_title("Latch rails (captured by the RTL)")
    ax = axs[2]
    for k, (name, sig) in enumerate([("route latch PHI_L", "phi_l"), ("DAC enable ET", "et"),
                                     ("integrate ACT_U", "act_u"), ("precharge release PC_B", "pc_b")]):
        y = np.array(t[f"v({sig})"]) / 3.3 * .7 + k
        ax.plot(time, y, color=SERIES[k], lw=1)
    ax.set_yticks([k + .35 for k in range(4)], ["PHI_L route", "ET DAC enable", "ACT_U integrate", "PC_B release"])
    ax.grid(axis="y", visible=False); ax.set_title("RTL-registered gate controls (subset of 45)")
    ax = axs[3]
    sn = sum((np.array(t[f"v(sn{k})"]) > 1.65).astype(int) << k for k in range(9))
    et = np.array(t["v(et)"]) > 1.65
    code = np.where(et, sn - 256, np.nan)
    ax.plot(time, code, color=SERIES[0], lw=1.6, drawstyle="steps-post")
    ax.set_ylabel("trim code"); ax.set_xlabel("time (µs)")
    ax.set_title("DAC code computed by the RTL (shown while enabled)")
    passed = sum(x["passed"] for x in summary["tests"])
    fig.suptitle(f"RTL ↔ SPICE replay, mode 2, typical — {passed}/{len(summary['tests'])} replay tests pass "
                 "(modes 1–3 × 5 corners)", x=.01, ha="left", fontsize=11, fontweight="semibold")
    fig.tight_layout(rect=(0, .02, 1, .96))
    save(fig, ROOT / "results/digital_system/fig_rtl_spice_replay.png",
         "Iverilog runs the digital top; its registered gate timeline drives the transistor macro in ngspice and the "
         "circuit's latch decisions are fed back until the decision sequence converges. Sampled-decision replay only.")


# ------------------------------------------------------------ calibration --
def calibration():
    runs = {}
    for p in (ROOT / "results/calibration").glob("run_*/calibration.json"):
        d = json.loads(p.read_text())
        if d["corner"] not in runs or "dac" in d:
            runs[d["corner"]] = d
    typ = runs["typical"]
    prof = {}
    for line in (ROOT / "model/configs/implementation/gf180_update3.yaml").read_text().splitlines():
        if ":" in line and not line.startswith("#"):
            k, v = line.split(":", 1)
            try: prof[k.strip()] = float(v)
            except ValueError: pass
    fig, axs = plt.subplots(2, 2, figsize=(11.5, 8))
    ax = axs[0, 0]
    rm_items = []
    for c in CORNERS:
        rm = sorted((r for r in runs[c]["return_map"] if r["update"] == 3 and r["coarse_valid"]), key=lambda r: r["xhold"])
        x = np.array([r["xhold"] for r in rm]) * 1e3; y = np.array([r["xnext"] for r in rm]) * 1e3
        ax.plot(x, y, "-", color=CCOL[c], lw=1.2)
        rm_items.append((x[-1], y[-1], c, CCOL[c]))
    xs = np.linspace(-.15, .15, 301)
    w = prof["map_offset"] - prof["map_slope"] * abs(xs) - prof["map_curvature"] * xs ** 2
    fit = prof["map_share"] * w + (1 - prof["map_share"]) * xs
    ax.plot(xs * 1e3, fit * 1e3, color=INK, lw=1, ls="--", label="twin fit (typical)")
    ax.plot(xs * 1e3, xs * 1e3, color=MUTED, lw=.8, ls=":", label="x[n+1] = x[n]")
    ax.set_xlabel("held state x[n] (mV)"); ax.set_ylabel("x[n+1] (mV)"); ax.legend(loc="lower center")
    ax.axvspan(-8, 52, color=GRID, alpha=.45, lw=0)
    ax.text(-6, 140, "orbit range", fontsize=7.5, color=INK2)
    ax.set_title("a  Return map at UPDATE = 3, five MOS corners"); ax.set_xlim(-155, 185)
    end_labels(ax, rm_items)
    ax = axs[0, 1]
    for k, u in enumerate(range(1, 7)):
        rm = sorted((r for r in typ["return_map"] if r["update"] == u and r["coarse_valid"]), key=lambda r: r["xhold"])
        x = np.array([r["xhold"] for r in rm]) * 1e3; y = np.array([r["xnext"] for r in rm]) * 1e3
        ax.plot(x, y, color=BLUES[k], lw=1.3)
        end_label(ax, x[-1], y[-1], f"UPDATE {u}", BLUES[k])
    ax.plot(xs * 1e3, xs * 1e3, color=MUTED, lw=.8, ls=":")
    ax.set_xlabel("held state x[n] (mV)"); ax.set_ylabel("x[n+1] (mV)"); ax.set_xlim(-155, 200)
    ax.set_title("b  Integration length sets the fold gain (typical)")
    ax = axs[1, 0]
    dac = sorted(typ["dac"], key=lambda r: r["code"])
    code = np.array([r["code"] for r in dac]); thr = np.array([r["threshold_a"] for r in dac]) * 1e9
    f = typ["dac_fit"]
    ax.plot(code, thr, "o", ms=6, color=SERIES[0], label="balancing injection (SPICE)")
    cc = np.linspace(code.min(), code.max(), 50)
    ax.plot(cc, (f["offset_a"] + f["amps_per_code"] * cc) * 1e9, color=INK, lw=1, ls="--",
            label=f"fit: {f['amps_per_code']*1e9:.1f} nA/code, offset {f['offset_a']*1e9:.0f} nA")
    ax.set_xlabel("trim code"); ax.set_ylabel("LP→LN current at threshold (nA)"); ax.legend(loc="upper left")
    ax.set_title("c  Entropy comparator: DAC code vs threshold")
    ax = axs[1, 1]
    comp = sorted(typ["comparator"], key=lambda r: r["x"])
    x = np.array([r["x"] for r in comp]) * 1e3; thr = np.array([r["threshold_a"] for r in comp]) * 1e9
    ax.plot(x, thr, "-o", ms=5, color=SERIES[0], lw=1.3, label="threshold, code 0")
    ax.axhline(f["offset_a"] * 1e9, color=MUTED, lw=1, ls="--")
    ax.text(x[0], f["offset_a"] * 1e9 + .6, f"DAC-fit offset ({f['offset_a']/f['amps_per_code']:.1f} codes)", fontsize=7.5, color=INK2)
    ax.set_xlabel("stored state x (mV)"); ax.set_ylabel("threshold current (nA)")
    ax.set_title("d  State leakage into the entropy decision (ε)")
    ax.set_ylim(thr.min() - 4, thr.max() + 4)
    fig.suptitle("GF180 macro calibration (RTL-timed SPICE decks) — used by the implementation twin",
                 x=.01, ha="left", fontsize=11, fontweight="semibold")
    fig.tight_layout(rect=(0, .02, 1, .96))
    save(fig, ROOT / "results/calibration/fig_calibration.png",
         "Return maps through the full macro (buffers, bank isolation, CMFB). The twin fit is within 6.6 mV of SPICE "
         "inside the orbit range (−8..+52 mV) and departs outside it (25 mV at +137 mV). Corners: UPDATE 1/3/4; typical: 1–6.")


# ---------------------------------------------------- bank exploration ----
def bank_exploration():
    out = ROOT / "results/model/bank_exploration"
    R = json.loads((out / "results.json").read_text())
    g = {(r["scenario"], r["bank"], r["adapt"]): r for r in R}
    # learning curves
    variants = [("disjoint", "lms", "disjoint bands, LMS (chip)"), ("disjoint", "gs", "disjoint + Gram–Schmidt"),
                ("disjoint", "newton", "disjoint + full R⁻¹ (Newton)"), ("nested", "lms", "nested counters, LMS"),
                ("leaky_long", "lms", "leaky integrators τ 4–256")]
    scen = [("slow_memory", "slow_memory (band-aligned law)"), ("exp_memory", "exp_memory (neutral law)"),
            ("long_drift", "long_drift")]
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True)
    for ax, (s, title) in zip(axs, scen):
        for k, (b, a, label) in enumerate(variants):
            curve = np.array(g[(s, b, a)]["tuned"]["curve"])
            k8 = np.convolve(curve, np.ones(4) / 4, mode="valid")  # no edge artefacts
            x = (np.arange(len(k8)) + 2) * 64
            ax.plot(x, k8, color=SERIES[k], lw=1.4, label=label)
        ax.axvline(4096, color=MUTED, lw=1, ls="--")
        ax.text(4150, .12, "training ends", fontsize=7.5, color=INK2)
        ax.set_title(title); ax.set_xlabel("acquisition")
    axs[0].set_ylabel("model-state entropy (bits, 20-seed mean)")
    axs[0].set_ylim(0, 1.02)
    h, l = axs[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, bbox_to_anchor=(.5, .0))
    fig.suptitle("Learning curves, step size tuned per variant (seeds 101–110), shown on seeds 1–20",
                 x=.01, ha="left", fontsize=11, fontweight="semibold")
    fig.tight_layout(rect=(0, .08, 1, .94))
    save(fig, out / "fig_learning_curves.png", "256-sample running mean of 64-sample blocks.")
    # paired deltas
    rows = [("disjoint", "gs"), ("disjoint", "gsn"), ("disjoint", "newton"), ("nested", "lms"), ("haar", "lms"),
            ("uniform", "lms"), ("dyadic8", "lms"), ("leaky4", "lms"), ("leaky_long", "lms"), ("leaky_long", "newton")]
    cols = [("nominal", "nominal"), ("slow_memory", "slow_memory"), ("long_drift", "long_drift"),
            ("exp_memory", "exp_memory"), ("long_drift_track", "long_drift, continuous")]
    fig, axs = plt.subplots(1, len(cols), figsize=(14, 4.6), sharey=True)
    for ax, (s, title) in zip(axs, cols):
        ref = np.array(g[(s, "disjoint", "lms")]["tuned"]["per_seed"])
        for i, (b, a) in enumerate(rows):
            d = np.array(g[(s, b, a)]["tuned"]["per_seed"]) - ref
            m, se = d.mean(), d.std(ddof=1) / math.sqrt(len(d))
            ax.errorbar(m, i, xerr=1.96 * se, fmt="o", ms=5, color=SERIES[0] if m >= 0 else SERIES[1],
                        ecolor=MUTED, elinewidth=1, capsize=0)
        ax.axvline(0, color=INK2, lw=.8)
        ax.set_title(title); ax.set_xlabel("Δ bits vs disjoint/LMS")
        lim = max(.02, max(abs(ax.get_xlim()[0]), abs(ax.get_xlim()[1])))
        ax.set_xlim(-lim, lim)
    axs[0].set_yticks(range(len(rows)), [f"{b} / {a}" for b, a in rows]); axs[0].invert_yaxis()
    fig.suptitle("Paired change in held-out entropy against the chip's bank (mean ± 95% CI, 20 seeds)",
                 x=.01, ha="left", fontsize=11, fontweight="semibold")
    fig.tight_layout(rect=(0, .02, 1, .94))
    save(fig, out / "fig_paired_deltas.png", "Blue: better than the chip's disjoint bands; orange: worse. "
         "slow_memory's disturbance is defined on the disjoint bands, so it favours them by construction.")
    # post-processing
    P = json.loads((out / "postprocess.json").read_text())
    procs = [("raw", "raw"), ("predictive_xor", "predictive XOR"), ("lfsr_scramble", "LFSR scramble"),
             ("xor2", "XOR of pairs"), ("von_neumann", "von Neumann")]
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True)
    for ax, arch in zip(axs, ["A0", "A1", "A2"]):
        sel = {r["post"]: r for r in P if r["scenario"] == "slow_memory" and r["arch"] == arch}
        y = np.arange(len(procs))
        emp = [sel[p]["cond8"] if sel[p]["cond8"] is not None else np.nan for p, _ in procs]
        phys = [sel[p]["phys_per_attempt"] for p, _ in procs]
        ax.barh(y - .19, emp, height=.36, color=SERIES[1], label="what the empirical test sees (H̃cond, k=8, per output bit)")
        ax.barh(y + .19, phys, height=.36, color=SERIES[0], label="physical entropy delivered per acquisition")
        for yi, (e, p) in enumerate(zip(emp, phys)):
            ax.text((0 if np.isnan(e) else e) + .01, yi - .19, "too few bits" if np.isnan(e) else f"{e:.2f}",
                    va="center", fontsize=7.5, color=INK2)
            ax.text(p + .01, yi + .19, f"{p:.2f}", va="center", fontsize=7.5, color=INK2)
        ax.set_title({"A0": "A0 — no correction", "A1": "A1 — fast DFE", "A2": "A2 — multiscale DFE (chip I2)"}[arch])
        ax.set_xlim(0, 1.12); ax.set_xlabel("bits"); ax.grid(axis="y", visible=False)
    axs[0].set_yticks(range(len(procs)), [n for _, n in procs]); axs[0].invert_yaxis()
    h, l = axs[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=2, bbox_to_anchor=(.5, .0))
    fig.suptitle("slow_memory: output whitening fools the tests; only source correction adds entropy",
                 x=.01, ha="left", fontsize=11, fontweight="semibold")
    fig.tight_layout(rect=(0, .09, 1, .94))
    save(fig, out / "fig_postprocess.png", "Empirical estimator saturates near 0.96 at ~4k bits per seed. "
         "XOR/von Neumann physical values use a pair-independence estimate.")


if __name__ == "__main__":
    for f in (gf180_blocks, replay, calibration, bank_exploration):
        f()
