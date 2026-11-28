#!/usr/bin/env python3
"""Run isolated generic-CMOS fixtures, numerical gates and the full DAC sweep."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from generate_trim_dac_sweep import deck as trim_deck
from spice_results import (Checks, Trace, bias_checks, dac_checks, fold_checks,
                           lane_checks, latch_checks, pair_checks, slow_trim_checks)

ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTIC = re.compile(
    r"^\s*(?:error|fatal|warning)\b|timestep too small|simulation(?:s)? aborted"
    r"|(?:doanalyses|run simulation)\s*:.*failed|no such vector",
    re.IGNORECASE | re.MULTILINE,
)


def source_hash() -> str:
    digest = hashlib.sha256()
    paths = sorted((ROOT / "spice").rglob("*"))
    paths += sorted((ROOT / "scripts").glob("*.py"))
    paths += [ROOT / "scripts/run_ngspice_tests.sh"]
    for path in paths:
        if path.is_file():
            digest.update(str(path.relative_to(ROOT)).encode() + b"\0")
            digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


def simulate(executable: str, work: Path, deck: Path, output: Path,
             timeout: float) -> Trace:
    # Every run owns its directory; deleting this one expected output prevents
    # stale data from turning a successful process exit into a false pass.
    output.unlink(missing_ok=True)
    log = work / "logs" / f"{deck.stem}.log"
    proc = subprocess.run([executable, "-b", "-o", str(log), str(deck)],
                          cwd=work, text=True, capture_output=True, timeout=timeout)
    messages = proc.stdout + proc.stderr
    if log.exists():
        messages += log.read_text(errors="replace")
    if proc.returncode or DIAGNOSTIC.search(messages):
        raise RuntimeError(f"ngspice failure (exit {proc.returncode}); see {log}")
    if not output.is_file():
        raise ValueError(f"missing simulation output: {output}; see {log}")
    return Trace.read(output)


def point_checks(t: Trace, code: int) -> dict:
    c = Checks()
    p, n = t["i(vslp)"], t["i(vsln)"]
    c.require("single_operating_point", len(p) == len(n) == 1)
    unit = (p[0]+n[0])/512
    c.limit("positive_unit_current", unit, 1e-12, 1e-3, "A")
    if unit > 0:
        c.limit("code_error", abs(p[0]-n[0]+2*code*unit)/(2*unit), 0, .05, "LSB")
    return c.result()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results/ngspice")
    parser.add_argument("--ngspice", default="ngspice")
    parser.add_argument("--timeout", type=float, default=30., help="seconds per deck")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    executable = shutil.which(args.ngspice)
    if not executable:
        parser.error(f"ngspice executable not found: {args.ngspice}")
    output = args.output.resolve()
    if output.is_relative_to(ROOT / "spice"):
        parser.error("--output must be outside the source spice directory")
    output.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run_", dir=output))
    for name in ("logs", "results/dac_sweep", "decks"):
        (work / name).mkdir(parents=True)
    shutil.copytree(ROOT / "spice", work / "spice")
    # Preserve the validator and generator as well as the exact simulated decks.
    shutil.copytree(ROOT / "scripts", work / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    version = subprocess.run([executable, "--version"], capture_output=True,
                             text=True, timeout=10)
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True)
    start = time.monotonic()
    report = dict(schema_version=1, created_utc=datetime.now(timezone.utc).isoformat(),
                  source_sha256=source_hash(), git_revision=revision.stdout.strip() or None,
                  source_note="Source hash and snapshot identify uncommitted/untracked changes.",
                  simulator=version.stdout.strip(), executable=executable,
                  model="generic Level-1 CMOS; uncalibrated transistor scaffold",
                  scope="functional regression and characterization; no PDK/entropy signoff",
                  run_directory=str(work), tests=[], simulations=0)
    fixtures = {
        "tb_bias_refs_v4": (bias_checks, "tb_bias_refs_v4.csv"),
        "tb_strongarm_ap": (latch_checks, "tb_strongarm_ap.csv"),
        "tb_fold_symmetry": (fold_checks, "tb_fold_symmetry.csv"),
        "tb_pair_transfer": (pair_checks, "tb_pair_transfer.csv"),
        "tb_sc_lane": (lane_checks, "tb_sc_lane.csv"),
        "tb_sc_slow_trim_v5": (slow_trim_checks, "tb_sc_slow_trim_v5.csv"),
    }
    for code, suffix in [(-200, "m200"), (0, "000"), (200, "p200")]:
        fixtures[f"tb_binary_trim_dac_{suffix}"] = (
            lambda trace, value=code: point_checks(trace, value), f"trim_code_{code:+04d}.csv")
    available = {p.stem for p in (work / "spice/testbenches").glob("*.spice")}
    if available != fixtures.keys():
        report["tests"].append(dict(name="fixture_coverage", passed=False,
                                    error=f"Unregistered or missing decks: {sorted(available ^ fixtures.keys())}"))
    for name, (validate, filename) in fixtures.items():
        try:
            report["simulations"] += 1
            trace = simulate(executable, work, work / "spice/testbenches" / f"{name}.spice",
                             work / "results" / filename, args.timeout)
            result = dict(name=name, trace=f"results/{filename}", **validate(trace))
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
            result = dict(name=name, passed=False, error=str(exc))
        report["tests"].append(result)
        print(f"[{'PASS' if result['passed'] else 'FAIL'}] {name}", flush=True)
    rows, disabled, failures = [], [], []
    print("[ngspice] full DAC sweep: 401 active codes and 3 disabled codes", flush=True)
    for enabled, codes in [(True, range(-200, 201)), (False, (-200, 0, 200))]:
        for code in codes:
            suffix = "" if enabled else "_disabled"
            name = f"trim_code_{code:+04d}{suffix}"
            path = work / "decks" / f"{name}.spice"
            path.write_text(trim_deck(code, enabled=enabled).replace(
                "results/trim_code_", "results/dac_sweep/trim_code_"))
            try:
                report["simulations"] += 1
                trace = simulate(executable, work, path, work / "results/dac_sweep" / f"{name}.csv",
                                 args.timeout)
                if len(trace["i(vslp)"]) != 1:
                    raise ValueError("expected one DC operating point")
                (rows if enabled else disabled).append((code, trace["i(vslp)"][0], trace["i(vsln)"][0]))
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
                failures.append(dict(code=code, enabled=enabled, error=str(exc)))
                # A simulator failure is unlikely to improve over hundreds of
                # identical launches. Preserve partial evidence and fail closed.
                break
        if failures:
            break
    with (work / "dac_sweep.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["code", "enabled", "i_lp_A", "i_ln_A", "differential_A", "common_mode_A"])
        for enabled, points in [(True, rows), (False, disabled)]:
            for code, p, n in points:
                writer.writerow([code, int(enabled), p, n, p-n, p+n])
    sweep = dict(name="binary_dac_full_sweep", **dac_checks(rows, disabled), failures=failures)
    sweep["passed"] = sweep["passed"] and not failures
    report["tests"].append(sweep)
    print(f"[{'PASS' if sweep['passed'] else 'FAIL'}] binary_dac_full_sweep", flush=True)
    report["passed"] = all(test["passed"] for test in report["tests"])
    report["elapsed_seconds"] = time.monotonic() - start
    report["remaining_gates"] = [
        "PDK port, sizing, PVT and mismatch",
        "Return-map gain >1, invariant interval and CMFB stability",
        "Storage isolation and kickback budget",
        "V5 held-gm settling, compliance and acquisition-aperture ripple",
        "Transient-noise calibration and entropy evidence",
    ]
    serialized = json.dumps(report, indent=2, allow_nan=False) + "\n"
    (work / "summary.json").write_text(serialized)
    temporary = output / f".latest_{work.name}.json"
    temporary.write_text(serialized)
    os.replace(temporary, output / "latest.json")
    print(f"Report: {work / 'summary.json'}")
    print(f"{report['simulations']} simulations; functional regression "
          f"{'passed' if report['passed'] else 'FAILED'}. Physical signoff gates remain open.")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
