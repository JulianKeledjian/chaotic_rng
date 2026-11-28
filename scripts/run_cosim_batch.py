#!/usr/bin/env python3
"""Run a list of co-simulation cases in parallel and collect their comparisons."""
from __future__ import annotations
import argparse, concurrent.futures as cf, json, shlex, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def run(case):
    name, args = case
    began = time.time()
    p = subprocess.run([sys.executable, str(ROOT / "scripts/run_cosim.py"), *shlex.split(args), "--name", name],
                       cwd=ROOT, capture_output=True, text=True)
    (ROOT / "results/cosim" / f"{name}.stdout").write_text(p.stdout + p.stderr)
    return name, p.returncode, time.time() - began

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cases", type=Path, help="lines: NAME | run_cosim.py arguments")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    cases = [tuple(x.strip() for x in line.split("|", 1)) for line in a.cases.read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    (ROOT / "results/cosim").mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(a.jobs) as pool:
        for name, rc, dt in pool.map(run, cases):
            print(f"{name}: exit {rc}, {dt/60:.1f} min", flush=True)
