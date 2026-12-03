#!/usr/bin/env python3
"""Revision 13 tent-map dynamics from the SystemC implementation model (rng_impl_sc).

Each case takes a revision-13 SPICE return-map fit from results/rev13/verify.json (symmetric
fit: offset = peak, slope, share; no curvature term) and substitutes it into the post-layout
implementation profile (comparator, DAC, timing, 3 mV iid noise). The SystemC model then runs
N acquisitions and the plots show:

  fig_return_maps.png   Poincaré (first-return) section x[n+1] against x[n]: model orbit
                        density, the symmetric model map, and the SPICE per-branch lines
                        (the apex jump; the model's map is symmetric and does not include it)
  fig_cobweb.png        cobweb of the first iterations and the x[n] time series
  fig_density.png       invariant density of x, with the map's Lyapunov exponent

The circuit is a sampled (switched-capacitor) map, so the return map is its Poincaré section;
a within-fold phase plane needs a SPICE transient and is not produced here.

Run in the container:  ./build/dk 'python3 scripts/plot_rev13_dynamics.py'
Writes results/rev13/dynamics/{*.png, summary.json}.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "model/configs/implementation/gf180_10mhz_timer_postlayout_update1.yaml"
EXE = ROOT / "model/build/rng_impl_sc"
OUT = ROOT / "results/rev13/dynamics"
N = 1 << 16

# reference palette (dataviz skill, references/palette.md)
SURFACE, INK, INK2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE = "#257de0", "#f47230"
BLUES = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]


def cases(ver):
    mc = [t for t in ver if t.startswith("mc") and "|" not in t and t + "|reset" in ver]
    worst = max(mc, key=lambda t: abs(ver[t + "|reset"]["branch"]["jump_mV"]))
    return [("typical_typical_25|reset", "Schematic tt, reset codes"),
            ("typical_typical_25", "Schematic tt, calibrated"),
            ("ss_ss_25", "Schematic ss, calibrated"),
            ("ff_ff_25", "Schematic ff, calibrated"),
            ("pex_typical|reset", "Post-layout tt, reset codes"),
            ("pex_ss|reset", "Post-layout ss, reset codes"),
            (worst + "|reset", f"MC die {worst[2:]} (worst jump), reset"),
            (worst, f"MC die {worst[2:]}, calibrated")]


def set_keys(text, keys):
    for k, v in keys.items():
        pat = rf"(?m)^{k}:.*$"
        text = re.sub(pat, f"{k}: {v}", text) if re.search(pat, text) else text + f"{k}: {v}\n"
    return text


def run(tag, fit):
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", tag)
    prof = OUT / f"{safe}.yaml"
    prof.write_text(set_keys(BASE.read_text(), dict(
        map_offset=f"{fit['offset_mV'] / 1e3:.6g}", map_slope=f"{fit['slope']:.6g}",
        map_share=f"{fit['share']:.6g}", map_curvature="0", samples=N, training=4096)).replace(
        "calibration: ", f"calibration: revision 13 SPICE fit {tag}; ", 1))
    subprocess.run([str(EXE), "--config", str(prof), "--seed", "1", "--samples", str(N), "--out", str(OUT / safe)],
                   check=True, capture_output=True, text=True)
    d = np.genfromtxt(OUT / f"{safe}.csv", delimiter=",", names=True, usecols=("x", "xnext", "q"))
    (OUT / f"{safe}.csv").unlink()              # 6 MB each; the profile is kept to re-run
    return d["x"] * 1e3, d["xnext"] * 1e3, d["q"].astype(int)


def style(ax):
    ax.set_facecolor(SURFACE)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=7, length=0)
    ax.grid(color=GRID, lw=.6)
    ax.set_axisbelow(True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ver = {r["tag"]: r for r in json.loads((ROOT / "results/rev13/verify.json").read_text())}
    plt.rcParams.update({"font.size": 8, "text.color": INK, "axes.labelcolor": INK2, "figure.facecolor": SURFACE,
                         "savefig.facecolor": SURFACE, "axes.titlesize": 8.5, "axes.titleweight": "bold"})
    res = []
    for tag, label in cases(ver):
        f, b = ver[tag]["fit"], ver[tag]["branch"]
        x, xn, q = run(tag, f)
        x, xn = x[4096:], xn[4096:]
        mu = f["effective_slope"]
        deriv = f["share"] * (-f["slope"] * np.sign(x)) + (1 - f["share"])
        res.append(dict(tag=tag, label=label, fit=f, branch=b, x=x, xn=xn,
                        lyap=float(np.mean(np.log2(np.abs(deriv)))), mu=mu,
                        x_range=[float(x.min()), float(x.max())], q_ones=float(q[4096:].mean())))
        print(f"{tag:28s} mu {mu:.3f} peak {f['offset_mV']:6.1f} mV jump {b['jump_mV']:+6.1f} mV  "
              f"x {x.min():6.1f}..{x.max():5.1f} mV  lyapunov {res[-1]['lyap']:.3f} bit")

    lim = max(max(abs(r["x"]).max() for r in res), max(r["fit"]["offset_mV"] for r in res)) * 1.12

    # ---- Poincaré sections
    fig, axs = plt.subplots(2, 4, figsize=(13, 6.8), sharex=True, sharey=True)
    for ax, r in zip(axs.flat, res):
        style(ax)
        ax.plot([-lim, lim], [-lim, lim], color=INK2, lw=.6, ls=(0, (2, 2)))
        f, b = r["fit"], r["branch"]
        g = np.linspace(-lim, lim, 401)
        ax.plot(g, f["share"] * (f["offset_mV"] - f["slope"] * np.abs(g)) + (1 - f["share"]) * g, color=INK2, lw=.7)
        ax.hexbin(r["x"], r["xn"], gridsize=140, extent=(-lim, lim, -lim, lim), bins="log", mincnt=1,
                  cmap=matplotlib.colors.LinearSegmentedColormap.from_list("b", BLUES[2:]), linewidths=.6,
                  edgecolors=BLUE, zorder=3)
        gp, gn = g[g >= 0], g[g <= 0]
        ax.plot(gp, b["peak_pos_mV"] - b["slope_pos"] * gp, color=ORANGE, lw=1.4, ls=(0, (4, 2)))
        ax.plot(gn, b["peak_neg_mV"] + b["slope_neg"] * gn, color=ORANGE, lw=1.4, ls=(0, (4, 2)))
        ax.set_title(r["label"], loc="left", pad=16)
        ax.text(0, 1.015, f"μ {r['mu']:.3f} · peak {f['offset_mV']:.1f} mV · jump {b['jump_mV']:+.1f} mV · "
                f"λ {r['lyap']:.2f}", transform=ax.transAxes, fontsize=6.5, color=INK2, va="bottom", ha="left")
        ax.set_xlim(-lim, lim); ax.set_ylim(-lim, lim); ax.set_aspect("equal")
    for ax in axs[1]:
        ax.set_xlabel("x[n] (mV)")
    for ax in axs[:, 0]:
        ax.set_ylabel("x[n+1] (mV)")
    h = [plt.Line2D([], [], color=BLUES[4], marker="h", ls="", ms=7, label="SystemC model orbit (density, log)"),
         plt.Line2D([], [], color=INK2, lw=.7, label="symmetric map in the model"),
         plt.Line2D([], [], color=ORANGE, lw=1.4, ls=(0, (4, 2)), label="SPICE per-branch fit (not in the model)"),
         plt.Line2D([], [], color=INK2, lw=.6, ls=(0, (2, 2)), label="x[n+1] = x[n]")]
    fig.legend(handles=h, loc="upper center", ncol=4, frameon=False, bbox_to_anchor=(.5, 1.0))
    fig.suptitle("Revision 13 Poincaré sections (first-return maps): SystemC model with the SPICE map fits (λ: Lyapunov exponent, bit/iteration)",
                 y=1.04, fontsize=10, fontweight="bold")
    fig.savefig(OUT / "fig_return_maps.png", dpi=150, bbox_inches="tight")
    plt.close(fig)

    # ---- cobweb + time series (schematic tt reset vs calibrated, worst MC die reset vs calibrated)
    pick = [res[0], res[1], res[6], res[7]]
    fig, axs = plt.subplots(2, 4, figsize=(13, 5.6), gridspec_kw=dict(height_ratios=[3, 1.3]))
    for k, r in enumerate(pick):
        ax = axs[0, k]; style(ax)
        f = r["fit"]
        g = np.linspace(-lim, lim, 401)
        ax.plot([-lim, lim], [-lim, lim], color=INK2, lw=.6, ls=(0, (2, 2)))
        ax.plot(g, f["share"] * (f["offset_mV"] - f["slope"] * np.abs(g)) + (1 - f["share"]) * g, color=INK, lw=1.2)
        x, xn = r["x"][:40], r["xn"][:40]
        cx = np.repeat(x, 2); cy = np.c_[x, xn].ravel()
        cy[0::2] = np.r_[x[0], xn[:-1]]
        ax.plot(cx, cy, color=BLUE, lw=.8, alpha=.85)
        ax.plot(x, xn, "o", color=BLUE, ms=3, mec=SURFACE, mew=.6)
        ax.set_xlim(-lim, lim); ax.set_ylim(-lim, lim); ax.set_aspect("equal")
        ax.set_title(r["label"], loc="left"); ax.set_xlabel("x[n] (mV)")
        if k == 0:
            ax.set_ylabel("x[n+1] (mV)")
        ax2 = axs[1, k]; style(ax2)
        ax2.plot(np.arange(200), r["x"][:200], color=BLUE, lw=.9)
        ax2.axhline(0, color=INK2, lw=.6)
        ax2.set_xlabel("iteration n"); ax2.set_ylim(-lim, lim)
        if k == 0:
            ax2.set_ylabel("x[n] (mV)")
    fig.suptitle("Cobweb (first 40 iterations) and time series: SystemC model", fontsize=10, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT / "fig_cobweb.png", dpi=150, bbox_inches="tight")
    plt.close(fig)

    # ---- invariant densities
    fig, axs = plt.subplots(2, 4, figsize=(13, 5.2), sharex=True)
    bins = np.linspace(-lim, lim, 121)
    for ax, r in zip(axs.flat, res):
        style(ax)
        hgt, e = np.histogram(r["x"], bins=bins, density=True)
        ax.bar(e[:-1], hgt, width=np.diff(e) * .85, align="edge", color=BLUE, lw=0)
        ax.axvline(r["fit"]["offset_mV"] * r["fit"]["share"], color=INK, lw=.8, ls=(0, (3, 2)))
        ax.set_title(r["label"], loc="left")
        ax.text(.03, .93, f"λ {r['lyap']:.2f} bit/iter\nx {r['x_range'][0]:.0f} … {r['x_range'][1]:.0f} mV",
                transform=ax.transAxes, fontsize=7, color=INK2, va="top")
        ax.set_yticks([])
        ax.set_xlim(-lim, lim)
    for ax in axs[1]:
        ax.set_xlabel("x (mV)")
    fig.suptitle("Invariant density of x (SystemC model, 61,440 iterations each; dashed: the map's peak)",
                 fontsize=10, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT / "fig_density.png", dpi=150, bbox_inches="tight")
    plt.close(fig)

    (OUT / "summary.json").write_text(json.dumps(
        [{k: v for k, v in r.items() if k not in ("x", "xn")} for r in res], indent=1))
    print(f"wrote {OUT}/fig_return_maps.png, fig_cobweb.png, fig_density.png, summary.json")


if __name__ == "__main__":
    main()
