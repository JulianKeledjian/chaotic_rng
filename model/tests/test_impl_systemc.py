#!/usr/bin/env python3
"""SystemC/SystemC-AMS implementation model versus the implementation twin.

rng_impl_sc simulates the digital top clock by clock (sequencer FSM,
correction datapath, health) against a TDF model of the calibrated GF180
macro. rng_impl is the bit-exact RTL-arithmetic twin (itself checked against
the RTL by rtl_golden/impl_vectors). Every acquisition must agree exactly in
state, decisions, DAC code, eligibility/validity, model-state probability,
all eight weights and four LFSR states; cycles per acquisition must equal the
twin's iteration_cycles() timing formula.
"""
import concurrent.futures, csv, os, pathlib, re, subprocess, sys, tempfile

binary, root = map(pathlib.Path, sys.argv[1:3])
BASE = (root / "configs/implementation/gf180_update3.yaml").read_text()
SCEN = {"nominal": {}, "fast_memory": {"theta1": .006, "theta2": -.004, "beta": "[0, 0, 0, 0]"},
        "slow_memory": {"theta1": .0004, "theta2": -.0002, "beta": "[0.006, -0.005, 0.004, -0.003]"},
        "long_drift": {"noise": "drift", "drift": .003}}
EXTRA = {"window5": ("nominal", {"window_log2": 5}), "window12": ("slow_memory", {"window_log2": 12}),
         "frozen": ("slow_memory", {"adapt_fast": "false", "adapt_slow": "false",
                                    "fast_weights": "[300, -200, 100, 50]", "slow_weights": "[1500, -1200, 900, -600]"}),
         "short_train": ("long_drift", {"train_samples": 256}),
         "mux_chain": ("slow_memory", {"sc_generator": 1}),
         "mux_chain_w12": ("nominal", {"sc_generator": 1, "window_log2": 12}),
         "mux_pipelined": ("fast_memory", {"sc_generator": 2}),
         "mux_pipelined_w5": ("long_drift", {"sc_generator": 2, "window_log2": 5}),
         "self_timed": ("nominal", {"self_timed": "true"}),
         "self_timed_slow": ("slow_memory", {"self_timed": "true", "window_log2": 5}),
         # Revision 8 (docs/AUDIT_2026-11.md); other rev-8 options are rejected by rng_impl_sc.
         "first_fold_u4": ("nominal", {"update_cycles": 4, "map_offset": 0.0485387, "map_slope": 1.62395,
                                       "map_curvature": 1.1795, "first_fold": "balanced"}),
         "background": ("long_drift", {"background_log2": 3, "hold_on_saturation": "true"}),
         "health_armed": ("nominal", {"health_after_training": "true", "rct_cutoff": 12, "apt_max_ones": 600}),
         "calc_pad": ("slow_memory", {"calc_cycles": 300}),
         # EVAL shorter than the latch needs (6 + 3 clocks): both must halt with no acquisition
         "eval_too_short": ("nominal", {"eval_cycles": 8}),
         "hold": ("fast_memory", {"hold_on_saturation": "true", "fast_weights": "[25600, 25600, 25600, 0]"})}
COLS = ["x", "xnext", "q", "raw", "code", "eligible", "valid", "p", "h", "minh", "noise_v", "drift_v"] + \
       [f"w{k}" for k in range(8)] + [f"lfsr{k}" for k in range(4)]
N = 4096


# BASE is the 2 ns-clock calibration (latch rails 3 / 6 clocks into EVAL): run it
# with its own revision-7 timing, not the 10 MHz reset bank (EVAL 8 would halt).
REV7_TIMING = {"eval_cycles": 256, "settle_cycles": 64, "preset_cycles": 100}


def profile(scen, extra):
    text = BASE
    for k, v in {**REV7_TIMING, **SCEN[scen], "scenario": scen, "samples": N, "training": N // 2, "train_samples": N // 2, **extra}.items():
        text = re.sub(rf"(?m)^{k}:.*$", f"{k}: {v}", text) if re.search(rf"(?m)^{k}:", text) else text + f"{k}: {v}\n"
    return text


def job(args):
    label, scen, extra, mode, seed, tmp = args
    d = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    (d / "p.yaml").write_text(profile(scen, extra))
    common = ["--config", str(d / "p.yaml"), "--mode", str(mode), "--seed", str(seed)]
    subprocess.run([str(binary / "rng_impl"), *common, "--out", str(d / "tw")], check=True, capture_output=True)
    subprocess.run([str(binary / "rng_impl_sc"), *common, "--out", str(d / "sc")], check=True, capture_output=True)
    a = list(csv.DictReader(open(d / "tw.csv"))); b = list(csv.DictReader(open(d / "sc.csv")))
    errors = []
    if len(a) != len(b):
        errors.append(f"rows {len(a)} vs {len(b)}")
    if label == "eval_too_short" and (a or b):
        errors.append(f"EVAL shorter than the latch did not halt ({len(a)} / {len(b)} rows)")
    # Known RTL/twin difference: raw_valid_o uses the *registered* raw_health
    # alarm, so the acquisition that trips the alarm is still flagged valid by
    # the RTL (and this model); the twin withholds it. Allowed only on the
    # first twin fault row when the twin's digital correction has not faulted.
    trip = next((i for i, r in enumerate(a) if r["fault"] == "1"), None)
    health_trip = []
    for c in COLS:
        bad = [i for i, (x, y) in enumerate(zip(a, b)) if float(x[c]) != float(y[c])]
        if c == "valid" and bad == [trip] and a[trip]["valid"] == "0" and b[trip]["valid"] == "1" \
                and b[trip]["fault"] == "0":
            health_trip, bad = [trip], []
        if bad:
            errors.append(f"{c}: {len(bad)} rows, first {bad[0]} ({a[bad[0]][c]} vs {b[bad[0]][c]})")
    ca = {int(a[i]["cycle"]) - int(a[i - 1]["cycle"]) for i in range(1, len(a))}
    cb = {int(b[i]["cycle"]) - int(b[i - 1]["cycle"]) for i in range(1, len(b))}
    if ca != cb:
        errors.append(f"cycles/acquisition twin {sorted(ca)} vs SystemC {sorted(cb)}")
    return label, mode, seed, len(a), sorted(cb), errors, health_trip


jobs = []
with tempfile.TemporaryDirectory(prefix="rng-impl-sc-") as tmp:
    for scen in SCEN:
        jobs += [(scen, scen, {}, m, s, tmp) for m in range(4) for s in (1, 2, 3)]
    for label, (scen, extra) in EXTRA.items():
        jobs += [(label, scen, extra, m, 1, tmp) for m in range(4)]
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        results = list(pool.map(job, jobs))
failed = [r for r in results if r[5]]
cycles = sorted({(r[0], r[1], tuple(r[4])) for r in results if r[0] in ("nominal", "window5", "window12", "self_timed")})
for label, mode, cyc in cycles:
    print(f"  {label:9s} I{mode}: {list(cyc)} cycles/acquisition")
trips = [r for r in results if r[6]]
print(f"{len(trips)} runs hit a raw-health alarm; in each, only the tripping acquisition differs "
      "(RTL flags it valid, twin withholds it)")
print(f"{len(results) - len(failed)}/{len(results)} runs pass ({len(results) - len(failed) - len(trips)} bit-exact, "
      f"{len(trips)} exact except the health-trip bit) "
      f"({len(SCEN)} scenarios x 4 modes x 3 seeds + {len(EXTRA)} configuration cases x 4 modes, {N} acquisitions)")
for r in failed:
    print("MISMATCH", r[0], f"I{r[1]}", f"seed {r[2]}", "; ".join(r[5][:4]))
sys.exit(1 if failed else 0)
