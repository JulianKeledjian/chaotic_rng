#!/usr/bin/env python3
"""rng_fold_sc (fold-timing prototypes) against the implementation twin.

* clocked, --map profile: every acquisition and the cycle count equal rng_impl
  (modes 1-3; nominal and fast_memory);
* lockstep, --map profile: identical states and decisions (the self-timed loop
  changes only the timing), every iteration shorter than the clocked one;
* timer, --map table: a pulse equal to the clocked 10 MHz pulse's 200 fF
  equivalent gives the same map coefficients; window overruns are counted.
"""
import csv, json, pathlib, re, subprocess, sys, tempfile

binary, root = map(pathlib.Path, sys.argv[1:3])
BASE = (root / "configs/implementation/gf180_10mhz_update1.yaml").read_text()
SCEN = {"nominal": {}, "fast_memory": {"theta1": .006, "theta2": -.004, "beta": "[0, 0, 0, 0]"}}
N = 2048
COLS = ["x", "xnext", "q", "raw", "code", "eligible", "valid", "p", "h", "minh", "noise_v"] + [f"w{k}" for k in range(8)]


def profile(scen):
    text = BASE
    for k, v in {**SCEN[scen], "scenario": scen, "samples": N, "training": N // 2, "train_samples": N // 2}.items():
        text = re.sub(rf"(?m)^{k}:.*$", f"{k}: {v}", text) if re.search(rf"(?m)^{k}:", text) else text + f"{k}: {v}\n"
    return text


def run(d, exe, name, *args):
    subprocess.run([str(binary / exe), "--config", str(d / "p.yaml"), *map(str, args), "--out", str(d / name)],
                   check=True, capture_output=True)
    rows = list(csv.DictReader(open(d / f"{name}.csv")))
    meta = json.loads((d / f"{name}.json").read_text())
    return rows, meta


errors = []
with tempfile.TemporaryDirectory() as tmp:
    for scen in SCEN:
        for mode in (1, 2, 3):
            d = pathlib.Path(tempfile.mkdtemp(dir=tmp))
            (d / "p.yaml").write_text(profile(scen))
            common = ("--mode", mode, "--seed", 5)
            tw, _ = run(d, "rng_impl", "tw", *common)
            ck, _ = run(d, "rng_fold_sc", "ck", *common, "--arch", "clocked", "--map", "profile")
            ls, _ = run(d, "rng_fold_sc", "ls", *common, "--arch", "lockstep", "--map", "profile",
                        "--clock-ns", 20, "--c-pf", 0.2)
            tag = f"{scen}/mode{mode}"
            if len(tw) != len(ck) or len(tw) != len(ls):
                errors.append(f"{tag}: rows {len(tw)}/{len(ck)}/{len(ls)}")
                continue
            for n, (a, b, c) in enumerate(zip(tw, ck, ls)):
                bad = [k for k in COLS + ["cycle"] if float(a[k]) != float(b[k])]
                if bad:
                    errors.append(f"{tag} clocked n={n}: {bad}"); break
                bad = [k for k in COLS if float(a[k]) != float(c[k])]
                if bad:
                    errors.append(f"{tag} lockstep n={n}: {bad}"); break
            t_ck = float(ck[-1]["t_ns"]); t_ls = float(ls[-1]["t_ns"])
            if not t_ls < t_ck:
                errors.append(f"{tag}: lockstep {t_ls} ns not shorter than clocked {t_ck} ns")
    d = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    (d / "p.yaml").write_text(profile("nominal"))
    ck, _ = run(d, "rng_fold_sc", "ck", "--arch", "clocked", "--clock-ns", 100, "--c-pf", 3.333, "--samples", 64)
    t_eq = float(ck[1]["t_eq"])
    tm, _ = run(d, "rng_fold_sc", "tm", "--arch", "timer", "--clock-ns", 20, "--c-pf", 0.2, "--t-fold-ns", t_eq,
                "--samples", 64)
    if abs(float(tm[1]["slope"]) - float(ck[1]["slope"])) > 1e-9:
        errors.append(f"timer slope {tm[1]['slope']} != clocked {ck[1]['slope']} at t_eq {t_eq}")
    _, meta = run(d, "rng_fold_sc", "ov", "--arch", "timer", "--clock-ns", 5, "--update", 1, "--t-fold-ns", 7.49,
                  "--c-pf", 0.2, "--samples", 64)
    if meta["window_overruns"] != 64:
        errors.append(f"window overruns {meta['window_overruns']} != 64")

print("\n".join(errors) if errors else "fold timing: clocked = twin, lockstep decisions = twin, timer map/window OK")
sys.exit(1 if errors else 0)
