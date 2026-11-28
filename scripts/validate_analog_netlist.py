#!/usr/bin/env python3
"""Validate the exported analogue library in an isolated, portable directory."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from analog_testbench import CASES, COMPLEMENTS
from build_analog_netlist import LIBRARY_NAME, ROOT, build
from run_ngspice_regression import simulate
from spice_results import Checks, Trace, dac_checks


def validate_trace(t: Trace, top: str, sc_enabled: bool, supply: float = 1.8) -> dict:
    c = Checks()
    threshold = supply/2

    def value(pin: str, ns: float) -> float:
        return t.at(f"v({pin})", ns*1e-9)

    def difference(positive: str, negative: str, ns: float) -> float:
        return value(positive, ns)-value(negative, ns)

    for bank in (0, 1):
        c.limit(f"bank{bank}_initial_preset", difference(f"B{bank}P", f"B{bank}N", 50),
                .099, .101, "V")
    for pin in ("LATCH_P", "LATCH_N"):
        c.limit(f"{pin}_precharge", value(pin, 190), -.02, .1*supply, "V")
        c.limit(f"{pin}_final_reset", value(pin, 1990), -.02, .1*supply, "V")
    c.limit("coarse_positive_rail", value("LATCH_P", 650), .9*supply, supply+.02, "V")
    c.limit("coarse_negative_rail", value("LATCH_N", 650), -.02, .1*supply, "V")
    p, n = value("LATCH_P", 1600), value("LATCH_N", 1600)
    c.require("raw_capture_valid_dual_rail", (p > .9*supply and n < .1*supply)
              or (n > .9*supply and p < .1*supply))
    c.metrics["raw_fixture_bit"] = int(p > n)
    c.require("latch_integration_routes_disjoint", all(
        a <= threshold or b <= threshold for a, b in zip(t["v(phi_l)"], t["v(phi_u)"])))
    c.require("held_banks_disjoint", all(
        a <= threshold or b <= threshold for a, b in zip(t["v(h0)"], t["v(h1)"])))
    c.require("write_banks_disjoint", all(
        a <= threshold or b <= threshold for a, b in zip(t["v(w0)"], t["v(w1)"])))
    for bank in (0, 1):
        c.require(f"bank{bank}_read_write_disjoint", all(
            a <= threshold or b <= threshold for a, b in zip(t[f"v(h{bank})"], t[f"v(w{bank})"])))
    c.require("trim_disabled_during_coarse_and_fold", all(
        trim <= threshold for time, trim in zip(t["time"], t["v(et)"])
        if time < 900e-9 or time > 1700e-9))
    for complement, base in COMPLEMENTS.items():
        if f"v({complement.lower()})" in t.columns:
            c.limit(f"{base}_complement_error", max(
                abs(a+b-supply) for a, b in zip(t[f"v({base})"], t[f"v({complement})"])),
                0, 1e-8, "V")
    for pair in "AB":
        enables = [t[f"v(e_{pair}{level})"] for level in "LMH"]
        c.require(f"pair_{pair}_onehot_tail", all(sum(x > threshold for x in row) <= 1
                                               for row in zip(*enables)))
    source = [p-n for time, p, n in zip(t["time"], t["v(b0p)"], t["v(b0n)"])
              if 190e-9 <= time <= 1845e-9]
    c.limit("held_source_differential_error", max(abs(x-source[0]) for x in source),
            0, .001, "V")
    c.require("fold_branch_preserves_captured_sign", all(
        p-n > 0 for time, p, n in zip(t["time"], t["v(h_p)"], t["v(h_n)"])
        if 1840e-9 <= time <= 1842.02e-9))
    updated = difference("B1P", "B1N", 1845)
    c.limit("destination_updated", updated, -.12, .099, "V")
    c.metrics["destination_after_update_V"] = updated
    for side in "PN":
        c.limit(f"new_bank_buffer_{side}_settled", abs(
            value(f"H_{side}", 1990)-value(f"B1{side}", 1990)), 0, .001, "V")
    c.limit("old_bank_represet", difference("B0P", "B0N", 1990), .099, .101, "V")
    for pin in ("B0P", "B0N", "B1P", "B1N"):
        c.limit(f"{pin}_minimum", min(t[f"v({pin})"]), .2, supply-.2, "V")
        c.limit(f"{pin}_maximum", max(t[f"v({pin})"]), .2, supply-.2, "V")
    c.metrics["reference_vcm_final_error_V"] = abs(value("VCM", 1990)-supply/2)
    c.metrics["reference_vcm_peak_to_peak_V"] = max(t["v(vcm)"])-min(t["v(vcm)"])
    if "V5" in top:
        c.require("SC_reset_accumulate_hold_disjoint", all(
            sum(v > threshold for v in row) <= 1
            for row in zip(t["v(r_a)"], t["v(e_a)"], t["v(e_h)"])))
        for bit in range(4):
            held = t.window(f"v(z{bit})", 850e-9, 1660e-9)
            c.limit(f"product{bit}_static_during_hold", max(held)-min(held), 0, 1e-8, "V")
        if sc_enabled:
            c.limit("positive_SC_accumulation", difference("A_P", "A_N", 800), .005, .3, "V")
            held = [p-n for time, p, n in zip(t["time"], t["v(a_p)"], t["v(a_n)"])
                    if 1200e-9 <= time <= 1600e-9]
            c.metrics["late_held_accumulator_peak_to_peak_V"] = max(held)-min(held)
        else:
            c.limit("disabled_SC_reset", abs(difference("A_P", "A_N", 1600)), 0, .001, "V")
    c.notes.append("DC initialization and conservative external sequencing. Raw fixture "
                   "bit is not an entropy or trim-polarity assertion. Nominal-speed, "
                   "reference settling, map gain and PVT remain separate design gates.")
    return c.result()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netlists", type=Path, default=ROOT / "netlists")
    parser.add_argument("--output", type=Path, default=ROOT / "results/analog_netlist")
    parser.add_argument("--ngspice", default="ngspice")
    parser.add_argument("--corners", nargs="+", default=["typical"],
                        choices=["typical", "ff", "ss", "fs", "sf"])
    args = parser.parse_args()
    # Validate the exact deliverables; never silently regenerate before testing.
    existing = json.loads((args.netlists / "analog_manifest.json").read_text())
    technology = existing["technology"]
    if technology == "generic" and args.corners != ["typical"]:
        parser.error("process-corner selection requires GF180MCU models")
    manifest = build(args.netlists, check=True, technology=technology,
                     pdk=Path(existing["pdk_path"]) if "pdk_path" in existing else None)
    executable = shutil.which(args.ngspice)
    if not executable:
        parser.error("ngspice not found")
    args.output.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run_", dir=args.output)).resolve()
    (work / "logs").mkdir()
    for name in [LIBRARY_NAME, "analog_manifest.json", "analog_pins.csv",
                 *(["gf180_models.inc", "device_sizing.csv", "tb_dac_sweep.spice"]
                   if technology == "gf180mcu" else []),
                 *(name+".spice" for name in CASES)]:
        shutil.copy2(args.netlists / name, work / name)
    report = dict(schema_version=1, library_sha256=manifest["sha256"],
                  simulator=subprocess.run([executable, "--version"], capture_output=True,
                                           text=True, timeout=10).stdout.strip(),
                  run_directory=str(work), scope="portable analogue connectivity and phase sequence",
                  tests=[])
    report["mos_corners"] = args.corners
    report["temperature_C"] = manifest.get("profile", {}).get("temperature_C", None)
    report["passive_corners"] = "res_typical / mimcap_typical" if technology == "gf180mcu" else None
    for corner in args.corners:
        case_dir = work / corner
        case_dir.mkdir()
        (case_dir / "logs").mkdir()
        for source in work.glob("*.spice"):
            shutil.copy2(source, case_dir / source.name)
        if technology == "gf180mcu":
            include = (work / "gf180_models.inc").read_text()
            nominal = manifest["profile"]["mos_corner"]
            (case_dir / "gf180_models.inc").write_text(include.replace(
                f'sm141064.ngspice" {nominal}\n', f'sm141064.ngspice" {corner}\n'))
        for name, (top, enabled) in CASES.items():
            try:
                trace = simulate(executable, case_dir, case_dir / (name+".spice"),
                                 case_dir / (name+".csv"), 30)
                result = dict(name=name, corner=corner, entry_point=top,
                              **validate_trace(trace, top, enabled, manifest["nominal_supply_V"]))
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
                result = dict(name=name, corner=corner, passed=False, error=str(exc))
            report["tests"].append(result)
            print(f"[{'PASS' if result['passed'] else 'FAIL'}] {name} / {corner}", flush=True)
        if technology == "gf180mcu":
            try:
                trace = simulate(executable, case_dir, case_dir / "tb_dac_sweep.spice",
                                 case_dir / "tb_dac_sweep.csv", 30)
                rows = list(zip(trace["v(code)"], trace["v(enable)"], trace["i(vlp)"], trace["i(vln)"]))
                enabled = [(int(round(code)), p, n) for code, en, p, n in rows if en > .5]
                disabled = [(int(round(code)), p, n) for code, en, p, n in rows if en < .5]
                result = dict(name="tb_dac_sweep", corner=corner, **dac_checks(
                    enabled, [r for r in disabled if r[0] in (-200, 0, 200)]))
                full = Checks()
                full.require("802_operating_points", len(rows) == 802 and len(disabled) == 401)
                full.limit("all_disabled_codes_leakage", max(abs(v) for _, p, n in disabled for v in (p, n)),
                           0, 1e-9, "A")
                result["checks"].extend(full.items)
                result["passed"] = result["passed"] and full.result()["passed"]
                result["notes"] = ["GF180 current scale inferred from total current/512; "
                                   "all 401 active and 401 disabled codes at the profile biases."]
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
                result = dict(name="tb_dac_sweep", corner=corner, passed=False, error=str(exc))
            report["tests"].append(result)
            print(f"[{'PASS' if result['passed'] else 'FAIL'}] tb_dac_sweep / {corner}", flush=True)
    report["passed"] = all(t["passed"] for t in report["tests"])
    report["remaining_design_gates"] = [
        "Device sizing optimization and full PVT/mismatch",
        "Target throughput and reset-memory/trim dominance",
        "Return-map gain and CMFB/reference stability across loading",
        "SC held correction settling and kickback",
        "Noise/mismatch/PVT, extraction and entropy validation",
    ]
    content = json.dumps(report, indent=2, allow_nan=False)+"\n"
    (work / "summary.json").write_text(content)
    (args.output / "latest.json").write_text(content)
    print(f"Report: {work / 'summary.json'}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
