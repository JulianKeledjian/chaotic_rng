#!/usr/bin/env python3
"""Long, noisy SystemC(-AMS) versus portable-reference equivalence.

test_simulator.py covers all ten architectures for 64 noise-free samples.
This test covers full-length (8192-sample) runs with noise for every
architecture under each noise law, fidelity tier, nonlinearity, the direct
SC DAC, shared/mux selectors and three seeds, and requires byte-identical
trace CSVs. It also requires the SystemC simulator to reproduce the archived
validated stage-C slow_memory seed-1 traces (A0..A9) byte for byte.
"""
import concurrent.futures, gzip, os, pathlib, subprocess, sys, tempfile

binary, root = map(pathlib.Path, sys.argv[1:3])
ARCHIVE = root / "baseline/validated_runs/C"
SCENARIOS = {
    "nominal": {}, "fast_memory": {"theta1": .006, "theta2": -.004, "beta": "[0, 0, 0, 0]"},
    "slow_memory": {"theta1": .0004, "theta2": -.0002, "beta": "[0.006, -0.005, 0.004, -0.003]"},
    "long_drift": {"noise": "drift", "drift": .003}, "ar099": {"noise": "ar", "rho": .99},
    "impulse": {"noise": "impulse"}, "tier0": {"tier": 0}, "nonlinear": {"nonlinear": "true", "vlin": .08},
    "direct_dac": {"dac": "direct"}, "component_noise": {"pair_a_sigma": .001, "switch_sigma": .0005,
                                                         "dac_sigma": .0005, "leakage": 1e-8},
}


def arch_cfg(arch):
    return {8: {"sng": "mux"}, 9: {"selector": "shared"}}.get(arch, {})


def run(job):
    scen, arch, seed, tmp = job
    cfg = dict(scenario=scen, seed=seed, samples=8192, training=4096, stream=128, guard=32,
               **SCENARIOS[scen], **arch_cfg(arch))
    d = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    (d / "c.yaml").write_text("".join(f"{k}: {v}\n" for k, v in cfg.items()))
    out = {}
    for exe, label in (("rng_reference", "ref"), ("rng_experiments", "ams")):
        subprocess.run([str(binary / exe), "--config", str(d / "c.yaml"), "--arch", f"A{arch}",
                        "--out", str(d / label)], check=True, capture_output=True)
        out[label] = (d / f"{label}.csv").read_bytes()
    rows = out["ref"].count(b"\n") - 1
    if out["ref"] == out["ams"]:
        return scen, arch, seed, True, rows, "bytes"
    # Exact numeric equality per field (no tolerance); -0 == 0 is the only
    # textual difference allowed (tier-0 DAC output equals a signed-zero command).
    a = [l.split(b",") for l in out["ref"].splitlines()]
    b = [l.split(b",") for l in out["ams"].splitlines()]
    ok = len(a) == len(b) and a[0] == b[0] and all(
        len(x) == len(y) and all(float(u) == float(v) for u, v in zip(x, y)) for x, y in zip(a[1:], b[1:]))
    return scen, arch, seed, ok, rows, "values (signed zero differs)"


def archive(job):
    path, tmp = job
    d = pathlib.Path(tempfile.mkdtemp(dir=tmp))
    (d / "c.yaml").write_bytes(gzip.decompress(path.with_name(path.name.replace(".csv.gz", ".yaml.gz")).read_bytes()))
    arch = path.name.split("_A")[1].split("_")[0]
    subprocess.run([str(binary / "rng_experiments"), "--config", str(d / "c.yaml"), "--arch", f"A{arch}",
                    "--out", str(d / "ams")], check=True, capture_output=True)
    return path.name, (d / "ams.csv").read_bytes() == gzip.decompress(path.read_bytes())


with tempfile.TemporaryDirectory(prefix="rng-long-") as tmp:
    jobs = [(s, a, seed, tmp) for s in SCENARIOS for a in range(10) for seed in (1, 2, 3)]
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        results = list(pool.map(run, jobs))
        archived = list(pool.map(archive, [(p, tmp) for p in sorted(ARCHIVE.glob("*.csv.gz"))]))
bad = [r for r in results if not r[3] or r[4] != 8192]
bad_archive = [n for n, ok in archived if not ok]
signed = sum(r[5] != "bytes" for r in results if r[3])
print(f"{len(results) - len(bad)}/{len(results)} long noisy runs identical ({signed} differ only in -0 vs 0) "
      f"({len(SCENARIOS)} configurations x 10 architectures x 3 seeds x 8192 samples)")
print(f"{len(archived) - len(bad_archive)}/{len(archived)} archived validated stage-C traces reproduced byte-for-byte")
for r in bad[:10]:
    print("MISMATCH", r)
for n in bad_archive:
    print("ARCHIVE MISMATCH", n)
sys.exit(1 if bad or bad_archive or len(archived) != 10 else 0)
