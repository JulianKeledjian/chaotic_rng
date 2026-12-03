#!/usr/bin/env python3
"""Build and audit a portable transistor-only V4/V5 analogue SPICE library."""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import shlex

ROOT = Path(__file__).resolve().parents[1]
TOPS = ("SINGLE_LATCH_DFE_V4", "SINGLE_LATCH_DFE_V4_CORE",
        "SINGLE_LATCH_DFE_V5", "SINGLE_LATCH_DFE_V5_CORE")
LIBRARY_NAME = "chaotic_rng_analog.spice"
CONTROLS = (
    "PC_B PHI_L PHI_L_B E_AL E_AM E_AH E_BL E_BM E_BH "
    "P0 P0B H0 H0B W0 W0B P1 P1B H1 H1B W1 W1B "
    "PHI_U PHI_U_B ACT_U ACT_U_B "
    "SP0 SP1 SP2 SP3 SP4 SP5 SP6 SP7 SP8 "
    "SN0 SN1 SN2 SN3 SN4 SN5 SN6 SN7 SN8 ET ET_B "
    # Fold one-shot enable and trim of the digital-system macro (FOLD_TIMER).
    "TMR_EN TMR_T0 TMR_T1 TMR_T2 TMR_PG "
    # Revision 12 (digital-system macro): fine fold-timer trim, fold-current steering,
    # bias and reference selection (docs/AUDIT_2026-11.md §19).
    "TMR_F0 TMR_F1 TMR_F2 TMR_F3 TMR_F4 "
    "STR_A0 STR_A1 STR_A2 STR_A3 STR_A4 STR_B0 STR_B1 STR_B2 STR_B3 STR_B4 "
    "BIAS_SEL BIAS_SEL_B REF_SEL REF_SEL_B CAL_Z CAL_Z_B "
    # Revision 13 (digital-system macro): per-branch peak trim (spice/common/peak_trim.spice).
    + " ".join(f"PTP{j}" for j in range(7)) + " " + " ".join(f"PTN{j}" for j in range(7)) + " "
    # Thermometer segments of the digital-system macro's SEGMENTED_TRIM_DAC.
    + " ".join(f"SPT{j}" for j in range(15)) + " " + " ".join(f"SNT{j}" for j in range(15)) + " "
    "Z0 Z0_B Z1 Z1_B Z2 Z2_B Z3 Z3_B E_A E_A_B R_A R_A_B E_H E_H_B"
).split()
BIASES = "BN BP BT BSCN BSCP VRP VCM VRN".split()


def logical_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("*"):
            continue
        if line.startswith("+"):
            if not lines:
                raise ValueError("orphan continuation")
            lines[-1] += " " + line[1:].strip()
        else:
            lines.append(line)
    return lines


def expand_includes(entries: list[Path], root: Path) -> tuple[str, list[dict]]:
    """Resolve relative to the including file; include each dependency once."""
    visited: set[Path] = set()
    active: list[Path] = []
    sources: list[dict] = []

    def visit(path: Path) -> str:
        path = path.resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError(f"dependency escapes source root: {path}")
        if path in active:
            raise ValueError(f"include cycle: {' -> '.join(str(p) for p in active + [path])}")
        if path in visited:
            return ""
        text = path.read_text()
        active.append(path)
        relative = path.relative_to(root).as_posix()
        sources.append(dict(path=relative, sha256=hashlib.sha256(text.encode()).hexdigest()))
        parts = [f"* BEGIN SOURCE {relative}\n"]
        for raw in text.splitlines():
            tokens = shlex.split(raw) if raw.lstrip().lower().startswith((".include ", ".inc ")) else []
            if tokens:
                if len(tokens) != 2:
                    raise ValueError(f"{relative}: unsupported include: {raw}")
                parts.append(visit(path.parent / tokens[1]))
            else:
                parts.append(raw + "\n")
        parts.append(f"* END SOURCE {relative}\n\n")
        active.pop()
        visited.add(path)
        return "".join(parts)

    return "".join(visit(entry) for entry in entries), sources


@dataclass
class Subcircuit:
    pins: list[str]
    devices: list[list[str]]


def audit_library(text: str) -> dict[str, Subcircuit]:
    """Fail closed on unsupported library constructs or incomplete connectivity."""
    subcircuits: dict[str, Subcircuit] = {}
    models: set[str] = set()
    current: str | None = None
    names: set[str] = set()
    for line in logical_lines(text):
        tokens = line.split()
        kind = tokens[0].lower()
        if kind == ".subckt":
            if current is not None:
                raise ValueError("nested subcircuit")
            current = tokens[1].upper()
            if current in subcircuits:
                raise ValueError(f"duplicate subcircuit {current}")
            pins = []
            for token in tokens[2:]:
                if token.lower() == "params:" or "=" in token:
                    break
                pins.append(token.upper())
            if not pins or len(pins) != len(set(pins)):
                raise ValueError(f"{current}: empty or duplicate pins")
            subcircuits[current] = Subcircuit(pins, [])
            names = set()
        elif kind == ".ends":
            if current is None or (len(tokens) > 1 and tokens[1].upper() != current):
                raise ValueError(f"mismatched {line}")
            current = None
        elif kind == ".model":
            if current is not None or len(tokens) < 3:
                raise ValueError(f"invalid model: {line}")
            name = tokens[1].upper()
            if name in models:
                raise ValueError(f"duplicate model {name}")
            models.add(name)
        elif kind == ".param":
            if current is not None:
                raise ValueError("local .param not supported by this exporter")
        elif kind.startswith("."):
            raise ValueError(f"not a portable analogue library statement: {line}")
        else:
            if current is None or kind[0] not in "xmrcq":
                raise ValueError(f"unexpected element outside analogue hierarchy: {line}")
            if kind in names:
                raise ValueError(f"{current}: duplicate element {tokens[0]}")
            names.add(kind)
            subcircuits[current].devices.append(tokens)
    if current is not None:
        raise ValueError(f"unterminated subcircuit {current}")
    for name, subcircuit in subcircuits.items():
        for tokens in subcircuit.devices:
            kind = tokens[0][0].upper()
            if kind == "X":
                end = next((i for i, token in enumerate(tokens)
                            if "=" in token or token.lower() == "params:"), len(tokens))
                target = tokens[end-1].upper()
                if target not in subcircuits:
                    raise ValueError(f"{name}: undefined subcircuit {target}")
                if end-2 != len(subcircuits[target].pins):
                    raise ValueError(f"{name}/{tokens[0]}: wrong pin count for {target}")
            elif kind == "M":
                if len(tokens) < 8 or tokens[5].upper() not in models:
                    raise ValueError(f"{name}: malformed MOS or undefined model: {tokens}")
                if tokens[4].upper() not in ("VDD", "VSS"):
                    raise ValueError(f"{name}: MOS bulk must explicitly use VDD/VSS: {tokens}")
                if not any(t.upper().startswith("W=") for t in tokens[6:]) or not any(
                        t.upper().startswith("L=") for t in tokens[6:]):
                    raise ValueError(f"{name}: missing MOS dimensions")
            elif kind == "Q":
                # Bipolar (revision-12 bandgap): Q collector base emitter model
                if len(tokens) != 5 or tokens[4].upper() not in models:
                    raise ValueError(f"{name}: malformed BJT or undefined model: {tokens}")
            elif len(tokens) != 4:
                raise ValueError(f"{name}: malformed passive: {tokens}")
    # Detect recursive subcircuits, which cannot be expanded into a circuit.
    def walk(name: str, stack: tuple[str, ...]) -> None:
        if name in stack:
            raise ValueError(f"recursive hierarchy: {stack + (name,)}")
        for tokens in subcircuits[name].devices:
            if tokens[0][0].upper() == "X":
                end = next((i for i, token in enumerate(tokens)
                            if "=" in token or token.lower() == "params:"), len(tokens))
                walk(tokens[end-1].upper(), stack+(name,))
    for name in subcircuits:
        walk(name, ())
    return subcircuits


def pin_role(top: str, pin: str) -> tuple[str, str]:
    if pin in ("VDD", "VSS"):
        return "supply", "Supply terminal; all MOS bulk connections are explicit."
    if pin in CONTROLS:
        return "digital_input", "External sequencer drives 0/VDD; follow analogue timing contract."
    if pin == "VREF_EXT":
        return "analog_input", ("External reference voltage, used with BIAS_SEL = 1 and REF_SEL = 1 "
                                "(I_REF = VREF_EXT / R_VR); high impedance, may be left open otherwise.")
    if pin == "VBG":
        return "analog_monitor", ("Bandgap output (BIAS_SEL = 1); source impedance about 140 kohm, "
                                  "observe at >= 1 Gohm or the reading and I_REF shift.")
    if pin in ("LATCH_P", "LATCH_N"):
        return "digital_output", "Dynamic decision rail; capture externally before reset."
    if pin in BIASES:
        if top.endswith("_CORE"):
            return "analog_input", "Drive from an external bias/reference source."
        return "analog_output", "Generated on chip; observe at high impedance, do not voltage-clamp."
    return "analog_monitor", "Internal state/current node exposed for high-impedance observation."


def build(output: Path, check: bool = False, technology: str = "generic",
          pdk: Path | None = None) -> dict:
    body, sources = expand_includes(
        [ROOT / "spice/v4/v4_design.spice", ROOT / "spice/v5/v5_design.spice"], ROOT)
    text = ("* Chaotic RNG V4/V5 complete analogue library\n"
            "* Generated by scripts/build_analog_netlist.py; edit spice/ sources instead.\n"
            "* Generic 1.8 V Level-1 models; NOT a foundry-qualified implementation.\n"
            "* Digital sequencing, sources, analyses and .end belong to the caller.\n"
            "* Top-level port order is recorded in analog_pins.csv and analog_manifest.json.\n\n" + body)
    circuits = audit_library(text)
    for top in TOPS:
        if top not in circuits:
            raise ValueError(f"missing top-level entry point {top}")
    extras = {}
    example_options = {}
    model = "generic Level-1 CMOS"
    supply = 1.8
    technology_info = {}
    if technology == "gf180mcu":
        from gf180_port import audit_dimensions, model_include, port_library
        profile_path = ROOT / "configs/gf180mcu.json"
        profile = json.loads(profile_path.read_text())
        if pdk is None:
            pdk = Path(os.environ.get("PDK_ROOT", str(Path.home()/".ciel"))) / profile["process"]
        pdk = pdk.expanduser().resolve()
        extras["gf180_models.inc"] = model_include(pdk, profile)
        text, extras["device_sizing.csv"] = port_library(body, profile)
        extras["geometry_audit.json"] = json.dumps(audit_dimensions(text, TOPS), indent=2)+"\n"
        from analog_testbench import gf180_dac_deck
        extras["tb_dac_sweep.spice"] = gf180_dac_deck(profile)
        model, supply = "GF180MCU-D foundry compact models", 3.3
        technology_info = dict(
            profile=profile, pdk_path=str(pdk),
            profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
            pdk_files={name: hashlib.sha256((pdk/"libs.tech/ngspice"/name).read_bytes()).hexdigest()
                       for name in ("design.ngspice", "sm141064.ngspice", "sm141064_mim.ngspice")})
        example_options = dict(supply=supply, external_biases=profile["external_biases_V"],
                               model_include="gf180_models.inc")
    elif technology != "generic":
        raise ValueError(f"unsupported technology {technology}")
    manifest = dict(schema_version=1, library=LIBRARY_NAME, technology=technology,
                    sha256=hashlib.sha256(text.encode()).hexdigest(),
                    model=model, nominal_supply_V=supply, **technology_info,
                    source_files=sources,
                    subcircuit_count=sum(line.lower().startswith(".subckt ")
                                         for line in logical_lines(text)),
                    entry_points={top: circuits[top].pins for top in TOPS})
    table = io.StringIO(newline="")
    writer = csv.writer(table, lineterminator="\n")
    writer.writerow(["subcircuit", "position", "pin", "role", "usage"])
    for top in TOPS:
        for index, pin in enumerate(circuits[top].pins, 1):
            writer.writerow([top, index, pin, *pin_role(top, pin)])
    artifacts = {LIBRARY_NAME: text, "analog_manifest.json": json.dumps(manifest, indent=2)+"\n",
                 "analog_pins.csv": table.getvalue(), **extras}
    from analog_testbench import example_artifacts
    artifacts.update(example_artifacts(manifest["entry_points"], **example_options))
    if check:
        for name, expected in artifacts.items():
            path = output / name
            if not path.is_file() or path.read_text() != expected:
                raise ValueError(f"stale or missing export: {path}; rebuild the analogue library")
    else:
        output.mkdir(parents=True, exist_ok=True)
        for name, content in artifacts.items():
            (output / name).write_text(content)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--technology", choices=("generic", "gf180mcu"), default="generic")
    parser.add_argument("--pdk", type=Path, help="installed gf180mcuD directory")
    parser.add_argument("--check", action="store_true", help="fail if committed artifacts are stale")
    args = parser.parse_args()
    output = args.out or ROOT / "netlists" / ("gf180mcu" if args.technology == "gf180mcu" else "")
    manifest = build(output, args.check, args.technology, args.pdk)
    print(f"{'Verified' if args.check else 'Wrote'} {output / LIBRARY_NAME}: "
          f"{manifest['subcircuit_count']} subcircuits, four analogue entry points")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
