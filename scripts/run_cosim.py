#!/usr/bin/env python3
"""Closed-loop RTL + GF180 transistor co-simulation, compared with the C++ twin.

The implemented chaotic_rng_digital_top (Verilator, ngspice d_cosim) drives
CHAOTIC_RNG_ANALOG at the transistor level. The behavioural study's
disturbance law and a per-acquisition noise/drift sample are injected as a
differential LP->LN current during the entropy aperture (testbench only).
The same stimulus drives the implementation twin (model/build/rng_impl), so
the two simulations see an identical noise realization.

Per case this script reports:
  * digital exactness: the SPICE-observed decisions replayed through the
    twin's bit-exact RTL port must reproduce every logged code/weight/LFSR;
  * per-step analogue agreement: comparator and coarse-decision predictions
    and return-map error, each from the measured state;
  * closed-loop statistics of implementation and free-running twin.

Usage: run_cosim.py CONFIG.yaml --mode M [--seed S] [--samples N] [--name NAME]
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "model"
NETLIST = ROOT / "netlists/digital_gf180mcu"
TOP = "CHAOTIC_RNG_ANALOG"
COSIM = ROOT / "build/cosim"
CLOCK_NS = 2.0
FIRST_EDGE_NS = 11.0  # first rising clock edge with reset released


def sources():
    files = [ROOT / p for p in (ROOT / "rtl/digital/files.f").read_text().split()]
    return files + [ROOT / "cosim/rtl/cosim_top.sv", ROOT / "cosim/build_vlng.sh"]


def build_cosim() -> Path:
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sources())).hexdigest()
    lib = COSIM / f"cosim_top_{digest[:12]}.so"
    if not lib.exists():
        COSIM.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(ROOT / "cosim/build_vlng.sh"), str(lib), "cosim_top",
                        *map(str, sources()[:-1])], check=True, cwd=ROOT / "cosim",
                       capture_output=True, text=True)
    return lib


def port_order(lib: Path, header: str):
    text = Path(str(lib)[:-3] + f".{header}.h").read_text()
    ports = []
    for m in re.finditer(r"VL_DATA\(\d+,(\w+),(\d+),(\d+)\)", text):
        name, msb, lsb = m.group(1), int(m.group(2)), int(m.group(3))
        ports.append((name, msb, lsb))
    return ports


def twin_config(cfg: Path, mode: int, seed: int, samples: int, work: Path, train=None, overrides=()):
    text = cfg.read_text()
    for item in overrides:
        key, value = item.split("=", 1)
        if re.search(rf"(?m)^{key}:", text):
            text = re.sub(rf"(?m)^{key}:.*$", f"{key}: {value}", text)
        else:
            text += f"{key}: {value}\n"
    if train is not None:
        text = re.sub(r"(?m)^train_samples:.*$", f"train_samples: {train}", text)
    text = re.sub(r"(?m)^samples:.*$", f"samples: {samples}", text)
    text = re.sub(r"(?m)^training:.*$", f"training: {max(1, samples // 2)}", text)
    if not re.search(r"(?m)^samples:", text):
        text += f"samples: {samples}\ntraining: {max(1, samples // 2)}\n"
    path = work / "twin_input.yaml"  # the twin's canonical output is twin.yaml
    path.write_text(text)
    return path


def read_yaml_flat(path: Path):
    out = {}
    for line in path.read_text().splitlines():
        line = line.split("#")[0]
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def deck(lib: Path, cycles: int, inject_amps_per_code: float):
    m = json.loads((NETLIST / "analog_manifest.json").read_text())
    pins = m["entry_points"][TOP]
    controls = [m["control_bus"][str(i)] for i in range(len(m["control_bus"]))]
    outs = port_order(lib, "outputs")
    ins = port_order(lib, "inputs")
    in_nodes = {"clk": "dclk", "rst_n": "drst", "latch_p": "dlp", "latch_n": "dln"}
    out_nodes, analog = [], []
    for name, msb, lsb in outs:
        for i in range(msb, lsb - 1, -1):
            if name == "gates_lo": node, a = f"g{i}", controls[i]
            elif name == "gates_mid": node, a = f"g{i + 23}", controls[i + 23]
            elif name == "gates_hi": node, a = f"g{i + 46}", controls[i + 46]
            elif name == "dist_en": node, a = "den", "aen"
            elif name == "dist_code": node, a = f"dd{i}", f"ad{i}"
            else: raise ValueError(name)
            out_nodes.append(node); analog.append(a)
    stop = FIRST_EDGE_NS + CLOCK_NS * cycles + 20
    gate_pairs = [(n, a) for n, a in zip(out_nodes, analog) if n.startswith("g")]
    dist_pairs = [(n, a) for n, a in zip(out_nodes, analog) if not n.startswith("g")]
    lines = ["RTL + GF180 closed-loop co-simulation", ".include gf180_models.inc",
             ".include chaotic_rng_analog.spice", "VDD VDD 0 3.3",
             # Digital clock: rising edges at 1, 3, 5 ... ns without analogue edges.
             "VCNT cntl 0 0",
             f"aclk cntl dclk osc",
             f".model osc d_osc(cntl_array=[-1 1] freq_array=[{1e9/CLOCK_NS:.6g} {1e9/CLOCK_NS:.6g}] "
             f"duty_cycle=0.5 init_phase=180 rise_delay=1e-12 fall_delay=1e-12)",
             "VRST rstn 0 PWL(0 0 9n 0 9.02n 3.3)",
             "aadc [rstn LATCH_P LATCH_N] [drst dlp dln] adcb",
             ".model adcb adc_bridge(in_low=1.0 in_high=2.3)",
             "adut [" + " ".join(in_nodes[n] for n, *_ in ins) + "] [" + " ".join(out_nodes) + "] null dut",
             f'.model dut d_cosim simulation="{lib}"',
             "agates [" + " ".join(n for n, _ in gate_pairs) + "] [" + " ".join(a for _, a in gate_pairs) + "] dacg",
             ".model dacg dac_bridge(out_low=0 out_high=3.3 t_rise=20p t_fall=20p)",
             "adist [" + " ".join(n for n, _ in dist_pairs) + "] [" + " ".join(a for _, a in dist_pairs) + "] dacd",
             ".model dacd dac_bridge(out_low=0 out_high=1 t_rise=20p t_fall=20p)"]
    terms = " + ".join(f"{2**i}*v(ad{i})" for i in range(19)) + f" - {2**19}*v(ad19)"
    lines.append(f"BINJ LP LN I = {inject_amps_per_code/256:.6e}*v(aen)*({terms})")
    lines.append("XDUT " + " ".join("0" if p == "VSS" else p for p in pins) + " " + TOP)
    lines += [".save v(B0P) v(B0N) v(B1P) v(B1N)",
              f".tran {CLOCK_NS:.3f}n {stop:.3f}n 0 .5n", ".control", "set num_threads=1",
              "run", "linearize v(B0P) v(B0N) v(B1P) v(B1N)", "set filetype=binary",
              "write cosim.raw v(B0P) v(B0N) v(B1P) v(B1N)", "quit", ".endc", ".end"]
    return "\n".join(lines) + "\n"


def read_raw(path: Path):
    data = path.read_bytes()
    head, _, body = data.partition(b"Binary:\n")
    text = head.decode()
    nvars = int(re.search(r"No\. Variables:\s*(\d+)", text).group(1))
    npts = int(re.search(r"No\. Points:\s*(\d+)", text).group(1))
    names = re.findall(r"^\s*\d+\s+(\S+)\s+\S+", text.split("Variables:")[-1], re.M)[:nvars]
    vals = struct.unpack(f"<{nvars*npts}d", body[:8 * nvars * npts])
    return {n.lower(): vals[i::nvars] for i, n in enumerate(names)}


def parse_log(path: Path):
    acq, halt = [], None
    for line in path.read_text().splitlines():
        f = line.split()
        if f and f[0] == "ACQ":
            n, cycle, ceval, q, raw, code, dist, samples, valid, cf, hf, cfg = map(int, f[1:13])
            w = int(f[13], 16); s = int(f[14], 16)
            weights = [((w >> (16 * k)) & 0xffff) for k in range(8)]
            weights = [v - 65536 if v >= 32768 else v for v in weights]
            seeds = [(s >> (16 * k)) & 0xffff for k in range(4)]
            acq.append(dict(n=n, cycle=cycle, ceval=ceval, q=q, raw=raw, code=code, dist=dist,
                            samples=samples, valid=valid, cf=cf, hf=hf, cfg=cfg,
                            weights=weights, lfsr=seeds))
        elif f and f[0] == "HALT":
            halt = dict(n=int(f[1]), cycle=int(f[2]), cf=int(f[3]), hf=int(f[4]))
    return acq, halt


def phi(z):
    return .5 * math.erfc(-z / math.sqrt(2))


def H(p):
    return 0. if p <= 0 or p >= 1 else -p * math.log2(p) - (1 - p) * math.log2(1 - p)


def replay_digital(cfg_words, acq, snap: Path):
    """Replay SPICE decisions through the independent integer reference that
    the twin and RTL are both verified against; count mismatches."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("digital_reference_snapshot", snap / "digital_reference.py")
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    Reference = module.Reference
    ref = Reference(list(cfg_words))
    mismatches = []
    for a in acq:
        line, fault = ref.sample(a["q"], a["raw"])
        f = line.split()
        code = int(f[3])
        w = int(f[7], 16)
        weights = [((w >> (16 * k)) & 0xffff) for k in range(8)]
        weights = [v - 65536 if v >= 32768 else v for v in weights]
        seeds = [(int(f[8], 16) >> (16 * k)) & 0xffff for k in range(4)]
        if code != a["code"] or weights != a["weights"] or seeds != a["lfsr"]:
            mismatches.append(a["n"])
        if fault: break
    return mismatches


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", type=Path)
    ap.add_argument("--mode", type=int, required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--name")
    ap.add_argument("--train", type=int, help="TRAIN_SAMPLES register override")
    ap.add_argument("--set", nargs="*", default=[], help="key=value profile overrides")
    ap.add_argument("--out", type=Path, default=ROOT / "results/cosim")
    ap.add_argument("--analyze-only", action="store_true",
                    help="re-derive comparison.json from a finished run directory")
    a = ap.parse_args()
    name = a.name or f"{a.config.stem}_I{a.mode}_s{a.seed}_n{a.samples}"
    work = a.out / name
    if a.analyze_only:
        return analyze(a, work, name, None, None)
    lib = build_cosim()
    if work.exists(): shutil.rmtree(work)
    work.mkdir(parents=True)
    tcfg = twin_config(a.config, a.mode, a.seed, a.samples, work, a.train, a.set)
    # Snapshot every tool this run depends on, so later source edits cannot
    # change the comparison of a run that is still in progress.
    snap = work / "snapshot"; snap.mkdir()
    shutil.copy(MODEL / "build/rng_impl", snap / "rng_impl")
    shutil.copy(ROOT / "scripts/digital_reference.py", snap / "digital_reference.py")
    for src in sources(): shutil.copy(src, snap / src.name)
    shutil.copy(lib, snap / lib.name)
    lib = snap / lib.name
    shutil.copy(str(COSIM / lib.name)[:-3] + ".outputs.h", str(lib)[:-3] + ".outputs.h")
    shutil.copy(str(COSIM / lib.name)[:-3] + ".inputs.h", str(lib)[:-3] + ".inputs.h")
    rng_impl = snap / "rng_impl"
    subprocess.run([str(rng_impl), "--config", str(tcfg), "--mode", str(a.mode), "--seed", str(a.seed),
                    "--out", str(work / "twin"), "--export", str(work / "stim")], check=True)
    for kind in ("config", "params", "noise"):
        shutil.copy(work / f"stim.{kind}.hex", work / f"{kind}.hex")
    twin_canon = (Path(str(work / "twin") + ".yaml")).read_text()
    words = [int(x) for x in re.search(r"config_words: \[([^\]]*)\]", twin_canon).group(1).split(",")]
    eval_c, settle, update, preset, window = words[9], words[10], words[11], words[12], words[3]
    calc = 1 if a.mode < 2 else 5 if a.mode == 2 else (1 << window) + 1
    per = 11 + 2 * settle + 2 * eval_c + preset + update + calc
    spi = len((work / "config.hex").read_text().split()) * (64 * 15 + 60) + 100
    cycles = spi + preset + per * (a.samples + 1) + 100
    cv = float(re.search(r"code_volts: (\S+)", twin_canon).group(1))
    offset = float(re.search(r"comparator_offset_codes: (\S+)", twin_canon).group(1))
    calib = json.loads((ROOT / "results/calibration/gf180_fit.json").read_text())
    amps = calib["dac"]["amps_per_code"]
    for n in ("gf180_models.inc", "chaotic_rng_analog.spice"):
        shutil.copy(NETLIST / n, work / n)
    (work / "cosim.spice").write_text(deck(lib, cycles, amps))
    began = time.time()
    with open(work / "ngspice.log", "w") as log:  # streamed: `grep -c ^ACQ` shows progress
        proc = subprocess.run(["ngspice", "-b", "cosim.spice"], cwd=work, stdout=log, stderr=subprocess.STDOUT)
    elapsed = time.time() - began
    if proc.returncode or not (work / "cosim.raw").exists():
        raise SystemExit(f"ngspice failed: see {work/'ngspice.log'}")
    analyze(a, work, name, elapsed, calib)


def analyze(a, work: Path, name: str, elapsed, calib):
    snap = work / "snapshot"
    twin_canon = (Path(str(work / "twin") + ".yaml")).read_text()
    words = [int(x) for x in re.search(r"config_words: \[([^\]]*)\]", twin_canon).group(1).split(",")]
    update = words[11]
    cv = float(re.search(r"code_volts: (\S+)", twin_canon).group(1))
    offset = float(re.search(r"comparator_offset_codes: (\S+)", twin_canon).group(1))
    if calib is None:
        # Re-analysis: the calibration that produced this run's twin profile.
        path = (MODEL / "configs/implementation/pre_alignment/gf180_fit_pre_alignment.json" if cv > 1e-3
                else ROOT / "results/calibration/gf180_fit.json")
        calib = json.loads(path.read_text())
    if elapsed is None and (work / "comparison.json").exists():
        elapsed = json.loads((work / "comparison.json").read_text()).get("ngspice_seconds")
    acq, halt = parse_log(work / "ngspice.log")
    acq = [r for r in acq if r["n"] < a.samples]
    if (work / "cosim.raw").exists():
        raw = read_raw(work / "cosim.raw")
        t = raw["time"]
        dt = t[1] - t[0]
        def x_at(n, ceval):
            ts = FIRST_EDGE_NS * 1e-9 + (ceval * CLOCK_NS + 10) * 1e-9
            i = min(len(t) - 1, max(0, int(round((ts - t[0]) / dt))))
            b = n % 2
            return raw[f"v(b{b}p)"][i] - raw[f"v(b{b}n)"][i]
        for r in acq:
            r["x"] = x_at(r["n"], r["ceval"])
    else:
        saved = {int(r["n"]): float(r["x"]) for r in csv.DictReader(open(work / "acquisitions.csv"))}
        for r in acq:
            r["x"] = saved[r["n"]]
    twin = list(csv.DictReader(open(str(work / "twin") + ".csv")))
    only = work / "stim.noise_only.hex"
    if not only.exists():
        # Older runs exported drift+noise only; the noise stream depends only on
        # the physics configuration and seed, so regenerate the random part.
        source = work / "twin_input.yaml"
        if not source.exists():
            # Runs made before twin_input.yaml existed: rebuild an input from the
            # canonical record (physics keys and analogue keys are valid inputs).
            keep = [l for l in twin_canon.splitlines() if l and not l.startswith("#")
                    and l.split(":")[0] not in ("config_words", "mode", "calibration")]
            source.write_text("\n".join(keep) + "\n")
        subprocess.run([str(MODEL / "build/rng_impl"), "--config", str(source),
                        "--mode", str(a.mode), "--seed", str(a.seed), "--out", str(work / "reexport_twin"),
                        "--export", str(work / "reexport")], check=True, capture_output=True)
        regenerated = work / "reexport.noise_only.hex"
        assert (work / "reexport.noise.hex").read_text() == (work / "noise.hex").read_text(), \
            "regenerated drift+noise stream differs from the simulated one"
        regenerated.rename(only)
        for f in work.glob("reexport*"): f.unlink()
    noise_q8 = [int(v, 16) - (1 << 32 if int(v, 16) >= 1 << 31 else 0)
                for v in (only if only.exists() else work / "noise.hex").read_text().split()]
    sigma = float(re.search(r"(?m)^sigma: (\S+)", twin_canon).group(1))
    # ---- comparisons
    mism = replay_digital(words, acq, snap)
    comp_ok, comp_total, margins_bad = 0, 0, []
    for r in acq:
        pred = r["dist"] / 256 + offset - (r["code"] if a.mode else 0)
        comp_total += 1
        if (pred > 0) == bool(r["raw"]): comp_ok += 1
        else: margins_bad.append(pred)
    coarse_ok = sum((r["x"] > 0) == bool(r["q"]) for r in acq)
    fit = calib["map"][str(update)] if str(update) in calib["map"] else None
    map_err = []
    if fit:
        for r0, r1 in zip(acq, acq[1:]):
            x = r0["x"]
            w = fit["offset"] - fit["slope"] * abs(x) - fit["curvature"] * x * x
            map_err.append(fit["share"] * w + (1 - fit["share"]) * x - r1["x"])
    train_n = words[4]
    def stats(rows, key_raw, key_p):
        held = [r for r in rows if r["heldout"]]
        if not held: return {}
        bits = [r[key_raw] for r in held]
        p1 = sum(bits) / len(bits)
        hs = [H(r[key_p]) for r in held]
        return dict(heldout=len(held), bias=p1 - .5, marginal=H(p1), model_state_shannon=sum(hs) / len(hs))
    impl_rows = []
    for r in acq:
        det = (r["dist"] - noise_q8[r["n"]]) / 256 + offset - (r["code"] if a.mode else 0)
        impl_rows.append(dict(raw=r["raw"], p=phi(det * cv / sigma), heldout=r["n"] >= train_n and r["n"] >= 62))
    twin_rows = [dict(raw=int(r["raw"]), p=float(r["p"]), heldout=int(r["n"]) >= train_n and int(r["n"]) >= 62)
                 for r in twin if r["raw"] != "-1"]
    agree = sum(int(tw["raw"]) == r["raw"] for tw, r in zip(twin, acq))
    first_div = next((r["n"] for tw, r in zip(twin, acq) if int(tw["raw"]) != r["raw"] or int(tw["q"]) != r["q"]), None)
    rms = lambda v: math.sqrt(sum(e * e for e in v) / len(v)) if v else None
    report = dict(
        name=name, mode=a.mode, seed=a.seed, samples=a.samples, acquisitions=len(acq), halt=halt,
        calibration_dac_amps_per_code=calib["dac"]["amps_per_code"],
        ngspice_seconds=elapsed, update_cycles=update, code_volts=cv, sigma_codes=sigma / cv,
        digital_replay_mismatches=len(mism), first_digital_mismatch=mism[0] if mism else None,
        comparator_prediction_agreement=comp_ok / max(1, comp_total),
        comparator_disagreement_margins_codes=margins_bad[:20],
        coarse_prediction_agreement=coarse_ok / max(1, len(acq)),
        return_map_rms_error_V=rms(map_err), state_range_V=[min(r["x"] for r in acq), max(r["x"] for r in acq)] if acq else None,
        twin_raw_agreement=agree / max(1, len(acq)), first_trajectory_divergence=first_div,
        implementation=stats(impl_rows, "raw", "p"), twin=stats(twin_rows, "raw", "p"),
        final_weights_impl=acq[-1]["weights"] if acq else None,
        final_weights_twin=[int(twin[-1][f"w{k}"]) for k in range(8)] if twin else None,
        codes_impl=[min(r["code"] for r in acq), max(r["code"] for r in acq)] if acq else None)
    (work / "acquisitions.csv").write_text(
        "n,cycle,x,q,raw,code,dist_q8,valid,cf,hf," + ",".join(f"w{k}" for k in range(8)) + "\n" +
        "".join(f"{r['n']},{r['cycle']},{r['x']:.9g},{r['q']},{r['raw']},{r['code']},{r['dist']},{r['valid']},"
                f"{r['cf']},{r['hf']}," + ",".join(map(str, r["weights"])) + "\n" for r in acq))
    (work / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    (work / "cosim.raw").unlink(missing_ok=True)
    print(json.dumps({k: report[k] for k in ("name", "acquisitions", "ngspice_seconds",
          "digital_replay_mismatches", "comparator_prediction_agreement", "coarse_prediction_agreement",
          "return_map_rms_error_V", "twin_raw_agreement", "first_trajectory_divergence",
          "implementation", "twin")}, indent=1))


if __name__ == "__main__":
    main()
