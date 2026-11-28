#!/usr/bin/env python3
"""Implementation counterpart of the study's architecture_comparison.png.

The study figure (baseline/validated_summary/architecture_comparison.png) is
drawn by summarize_results.plots() from the stage-C, slow_memory, seed-1 runs
of A0..A9. This script feeds the implementation twin's I0..I3 runs for the
same scenario, seed, sample count, training length and noise realization
through that *unchanged* plots() function, so every panel has the study's
definition:

  Return map            x -> xnext (calibrated GF180 fold, twin)
  DAC command-eq. V     applied DAC code * volts/code (study: 'actual')
  Slow coefficient v1   w4 (Q8 codes) * volts/code / 256 (study: w4 in volts)
  Correction error      actual - ideal, ideal = exact real sum(w*f)
                        (twin column ideal_q8; study: ScResult::ideal)
  Raw ACF, history-conditional and model-state Shannon: held-out
                        acquisitions, the study's estimators
  Resources             mapped GF180 flip-flops (one design for all modes)
                        vs accepted bits/s at the 2 ns fixture clock

It also regenerates the study figure from the archived study traces (as a
pipeline check) and draws a paired overlay: study A0/A1/A2/A5 dashed,
implementation I0/I1/I2/I3 solid, same colour per pair (I3 is the RTL's
digital stochastic replay, closest to A5).

  python3 model/scripts/summarize_implementation.py
"""
from __future__ import annotations
import argparse, gzip, importlib.util, json, math, shutil, subprocess, tempfile
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from cycler import cycler

MODEL = Path(__file__).resolve().parents[1]
ROOT = MODEL.parent
spec = importlib.util.spec_from_file_location("summ", MODEL / "scripts/summarize_results.py")
summ = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summ)

SCENARIO, SEED = "slow_memory", 1
CLOCK_S = 2e-9                       # fixture clock used by the twin's cycle count
PAIR = {0: 0, 1: 1, 2: 2, 3: 5}      # implementation mode -> closest study architecture
TAB = plt.rcParams["axes.prop_cycle"].by_key()["color"]


def twin_trace(prefix: Path, out_csv: Path):
    """Convert a twin trace to the study's column conventions (volts)."""
    meta = json.loads(prefix.with_suffix(".json").read_text())
    text = prefix.with_suffix(".yaml").read_text()
    cv = float(next(l.split(":", 1)[1] for l in text.splitlines() if l.startswith("code_volts:")))
    mode = int(meta["architecture"][1:])
    d = summ.read_trace(prefix.with_suffix(".csv"))
    if "ideal_q8" not in d.dtype.names:
        raise SystemExit(f"{prefix}: rebuild rng_impl (trace lacks ideal_q8)")
    actual = (d["code"] if mode else 0 * d["code"]) * cv
    ideal = d["ideal_q8"] / 256.0 * cv
    cols = dict(n=d["n"], x=d["x"], xnext=d["xnext"], raw=d["raw"], train=d["train"],
                valid=d["valid"], actual=actual, ideal=ideal, error=actual - ideal,
                w4=d["w4"] / 256.0 * cv, h=d["h"])
    np.savetxt(out_csv, np.column_stack(list(cols.values())), delimiter=",",
               header=",".join(cols), comments="", fmt="%.17g")
    return meta, cv, d


def twin_metric(prefix: Path, conv: Path, state_bits: int):
    meta, cv, d = twin_trace(prefix, conv)
    test = d[d["train"] == 0]
    bits = test["raw"][test["raw"] >= 0].astype(int).tolist()
    b = np.array(bits, float); c = b - b.mean(); var = np.mean(c ** 2)
    acf = [float(np.mean(c[:-k] * c[k:]) / var) if var and k < len(b) else None for k in range(1, 33)]
    duration = float(d["cycle"][-1]) * CLOCK_S
    t = summ.read_trace(conv)
    tt = t[t["train"] == 0]
    return dict(stage="C", scenario=meta["scenario"], seed=meta["seed"], architecture=meta["architecture"],
                trace=str(conv), code_volts=cv, halted=meta["halted"], escape=meta["escape"],
                acf=acf, history_conditional={str(k): summ.conditional(bits, k) for k in (1, 2, 4, 8, 16)},
                block_entropy={str(k): summ.block(bits, k) for k in (1, 2, 4, 8)},
                marginal_shannon=summ.H(float(np.mean(bits))), tier=1,
                model_state_shannon_all_attempts=float(test["h"].mean()),
                bias=float(np.mean(bits)) - .5, correction_rms=float(np.sqrt(np.mean(tt["error"] ** 2))),
                trim_rms=float(np.sqrt(np.mean(tt["actual"] ** 2))),
                production_bits_per_second=float(d["valid"].sum()) / duration,
                # Study convention: every resolved, fault-free acquisition (training included) counts as
                # accepted. The RTL additionally withholds output while learning: production_bits_per_second.
                ppa=dict(state_bits=state_bits,
                         accepted_bits_per_second=float(np.sum((d["raw"] >= 0) & (d["fault"] == 0))) / duration,
                         assumed_switching_energy_j_per_acquisition=float("nan"),
                         source="mapped GF180 flip-flops, whole digital top"))


def study_metrics(src: Path, work: Path):
    work.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.glob(f"*_{SCENARIO}_A?_s{SEED}.*.gz")):
        with gzip.open(f) as a, open(work / f.name[:-3], "wb") as b:
            shutil.copyfileobj(a, b)
    out = []
    for j in sorted(work.glob("*.json")):
        m = summ.load_run(j); m["stage"] = "C"; out.append(m)
    return out


def flops(summary: Path) -> int:
    cells = json.loads(summary.read_text())["cells"]
    return sum(n for k, n in cells.items() if "__dff" in k or "__sdff" in k or "__latq" in k)


def paired(study, impl, out: Path):
    s_by = {int(m["architecture"][1:]): m for m in study}
    fig, axes = plt.subplots(3, 3, figsize=(15, 12)); axes = axes.ravel()
    rows = [(s_by[PAIR[int(m["architecture"][1:])]], m) for m in impl]
    errs = np.concatenate([summ.read_trace(x["trace"])["error"] for p in rows for x in p])
    ext = max(.001, float(np.max(np.abs(errs)))); bins = np.linspace(-ext, ext, 61)
    for i, (s, m) in enumerate(rows):
        col = TAB[PAIR[int(m["architecture"][1:])]]
        for run, ls, lab, al in ((s, "--", s["architecture"] + " study", .8), (m, "-", m["architecture"] + " impl", 1)):
            d = summ.read_trace(run["trace"]); t = d[d["train"] == 0]
            axes[0].plot(d["x"][:1000], d["xnext"][:1000], "x" if ls == "--" else ".", ms=1.5, color=col, alpha=al, label=lab)
            axes[1].plot(d["n"][:128], d["actual"][:128], ls, color=col, alpha=al, label=lab)
            axes[2].plot(d["n"], d["w4"], ls, color=col, alpha=al, label=lab)
            axes[3].hist(t["error"], bins=bins, histtype="step", density=True, linestyle=ls, color=col, label=lab)
            e = t["error"] - t["error"].mean()
            axes[4].semilogy(np.fft.rfftfreq(len(e)), np.abs(np.fft.rfft(e)) ** 2 / max(1, len(e)), ls, color=col, alpha=.6 * al, lw=.6, label=lab)
            axes[5].plot(np.arange(1, 33), [np.nan if x is None else x for x in run["acf"]], ls, color=col, alpha=al, label=lab)
            axes[6].plot([1, 2, 4, 8, 16], [run["history_conditional"][str(k)]["estimate"] if run["history_conditional"][str(k)]["supported"] else np.nan for k in (1, 2, 4, 8, 16)], "o" + ls, color=col, alpha=al, label=lab)
            axes[8].scatter(run["ppa"]["state_bits"], run["ppa"]["accepted_bits_per_second"], color=col, marker="x" if ls == "--" else "o", label=lab)
        axes[7].bar(i - .2, s["model_state_shannon_all_attempts"], .4, color=col, alpha=.45, hatch="//", edgecolor=col)
        axes[7].bar(i + .2, m["model_state_shannon_all_attempts"], .4, color=col)
    axes[7].set_xticks(range(len(rows)), [f"{s['architecture']}|{m['architecture']}" for s, m in rows])
    titles = ["Return map (V)", "DAC command-equivalent voltage", "Slow coefficient v1 convergence (V)",
              "Correction error histogram (V)", "Correction error spectrum (cycles/acquisition)", "Raw ACF",
              "Empirical history-conditional Shannon (coverage in JSON)",
              "Model-state Shannon (bits), study hatched", "Resource state bits vs accepted bits/s"]
    for ax, title in zip(axes, titles): ax.set_title(title); ax.grid(alpha=.2)
    axes[3].set_yscale("log"); axes[8].set_xscale("log"); axes[8].set_yscale("log")
    axes[0].legend(fontsize=7, ncol=2, markerscale=4)
    fig.suptitle(f"Study (dashed) vs implementation twin (solid): {SCENARIO}, seed {SEED}, held-out", y=1.0)
    fig.tight_layout(); fig.savefig(out, dpi=150); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", type=Path, default=ROOT / "results/model/twin_aligned/configs/slow_memory.yaml")
    ap.add_argument("--binary", type=Path, default=MODEL / "build/rng_impl")
    ap.add_argument("--study-runs", type=Path, default=MODEL / "baseline/validated_runs/C")
    ap.add_argument("--synthesis", type=Path, default=ROOT / "results/digital_synthesis_gf180/summary.json")
    ap.add_argument("--out", type=Path, default=ROOT / "results/model/implementation_summary")
    a = ap.parse_args()
    runs, conv = a.out / "runs", a.out / "converted"
    runs.mkdir(parents=True, exist_ok=True); conv.mkdir(exist_ok=True)
    for mode in range(4):
        subprocess.run([str(a.binary), "--config", str(a.profile), "--mode", str(mode), "--seed", str(SEED),
                        "--out", str(runs / f"I{mode}_s{SEED}")], check=True, capture_output=True)
    nflop = flops(a.synthesis)
    impl = [twin_metric(runs / f"I{m}_s{SEED}", conv / f"I{m}_s{SEED}.csv", nflop) for m in range(4)]

    # 1. implementation figure through the study's own plotting code (I3 coloured as A5).
    with matplotlib.rc_context({"axes.prop_cycle": cycler(color=[TAB[PAIR[m]] for m in range(4)])}):
        with tempfile.TemporaryDirectory() as tmp:
            summ.plots(impl, Path(tmp))
            shutil.copy(Path(tmp) / "architecture_comparison.png", a.out / "implementation_comparison.png")

    # 2. the study figure regenerated from archived traces (pipeline check), 3. paired overlay.
    study = study_metrics(a.study_runs, a.out / "study_runs")
    with tempfile.TemporaryDirectory() as tmp:
        summ.plots(study, Path(tmp))
        shutil.copy(Path(tmp) / "architecture_comparison.png", a.out / "study_comparison_regenerated.png")
    paired(study, impl, a.out / "paired_comparison.png")

    s_by = {int(m["architecture"][1:]): m for m in study}
    lines = ["# Implementation vs study: architecture_comparison panels", "",
             f"Scenario {SCENARIO}, seed {SEED}, 8192 samples (4096 training), held-out metrics. Study = SystemC/AMS "
             "behavioural model (archived validated runs). Implementation = bit-exact RTL twin with GF180 calibration "
             "(typical, 3.3 V, 25 C, UPDATE=3). Generated by `model/scripts/summarize_implementation.py`.", "",
             "| Pair | Model-state H study | impl | Correction RMS study (V) | impl (V) | Trim RMS study (V) | impl (V) | "
             "Accepted bit/s study | impl | impl production bit/s | State bits study (proxy) | impl (mapped FF) |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m in impl:
        s = s_by[PAIR[int(m["architecture"][1:])]]
        st = summ.read_trace(s["trace"]); st = st[st["train"] == 0]
        lines.append(f"| {s['architecture']} / {m['architecture']} | {s['model_state_shannon_all_attempts']:.4f} | "
                     f"{m['model_state_shannon_all_attempts']:.4f} | {s['correction_rms']:.2e} | {m['correction_rms']:.2e} | "
                     f"{float(np.sqrt(np.mean(st['actual']**2))):.2e} | {m['trim_rms']:.2e} | "
                     f"{s['ppa']['accepted_bits_per_second']:.3g} | {m['ppa']['accepted_bits_per_second']:.3g} | "
                     f"{m['production_bits_per_second']:.3g} | "
                     f"{s['ppa']['state_bits']} | {m['ppa']['state_bits']} |")
    lines += ["", "Panel differences that are physical, not plotting artefacts:", "",
              "- Return map: calibrated fold (peak 57 mV, slope 1.31, 9 % charge sharing) vs the study's ideal tent "
              "(0.1 V, 1.8).",
              "- DAC/correction error: integer DAC codes of %.3f mV versus the study's 1 uV LSB; the binary modes' "
              "error is rounding to the code grid, I3 adds stochastic-replay error." % (impl[0]["code_volts"] * 1e3),
              "- Resources: one synthesized design serves all modes, so every mode has the same mapped flip-flop "
              "count; the study's x-axis is a per-architecture state-bit proxy. Throughput uses the 2 ns fixture "
              "clock and the conservative timing registers. 'Accepted' follows the study (training acquisitions "
              "count); the RTL withholds output during training, so its production rate is lower for I1-I3.",
              "- I3 is the RTL's digital stochastic replay, paired with A5 (its closest study architecture).", "",
              "Figures: `implementation_comparison.png` (same code path as the study figure), "
              "`paired_comparison.png` (overlay), `study_comparison_regenerated.png` (the study figure "
              "rebuilt from the archived traces, to confirm the plotting pipeline)."]
    (a.out / "report.md").write_text("\n".join(lines) + "\n")
    (a.out / "metrics.json").write_text(json.dumps(dict(
        implementation=[{k: v for k, v in m.items() if k != "history_conditional"} | {"history_conditional": m["history_conditional"]} for m in impl],
        study=[{k: m[k] for k in ("architecture", "model_state_shannon_all_attempts", "correction_rms", "acf", "history_conditional")} | {"ppa": {k: m["ppa"][k] for k in ("state_bits", "accepted_bits_per_second")}} for m in study if int(m["architecture"][1:]) in PAIR.values()]),
        indent=1, default=float) + "\n")
    print("\n".join(lines[5:5 + 2 + len(impl)]))
    print(f"Wrote {a.out}")


if __name__ == "__main__":
    main()
