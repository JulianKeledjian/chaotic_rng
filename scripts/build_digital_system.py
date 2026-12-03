#!/usr/bin/env python3
"""Export the reduced GF180 analogue macro and its explicit RTL pin binding."""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path

from build_analog_netlist import ROOT, CONTROLS, audit_library, expand_includes, logical_lines, pin_role
from gf180_port import audit_dimensions, model_include, port_library
from analog_testbench import make_deck, gf180_dac_deck

TOP = "CHAOTIC_RNG_ANALOG"
OUT = ROOT / "netlists/digital_gf180mcu"
N_CONTROLS = 107
SEGMENTS = 15  # top 4 DAC bits thermometer-coded
TIMER_PINS = ["TMR_EN", "TMR_T0", "TMR_T1", "TMR_T2", "TMR_PG",   # fold one-shot (controls 67..71)
              "TMR_F0", "TMR_F1", "TMR_F2", "TMR_F3", "TMR_F4"]   # rev 12 fine trim (72..76)
# Revision 12 (docs/AUDIT_2026-11.md §19): fold-current steering (77..86), bias and reference
# select (87..90). Appended after the timer pins so controls 0..71 keep their revision-11 index.
STEER_PINS = [f"STR_A{i}" for i in range(5)] + [f"STR_B{i}" for i in range(5)]
BIAS_PINS = ["BIAS_SEL", "BIAS_SEL_B", "REF_SEL", "REF_SEL_B"]
CAL_PINS = ["CAL_Z", "CAL_Z_B"]     # coarse-offset calibration zero input (91..92)
# Revision 13 (docs/PROPOSAL_FOLD_OFFSET.md F4): per-branch peak trim, PTP0..6 (93..99), PTN0..6 (100..106)
TRIM_PINS = [f"PTP{j}" for j in range(7)] + [f"PTN{j}" for j in range(7)]
ANALOG_PINS = ["VREF_EXT", "VBG"]   # external reference input, bandgap monitor (before VDD)


def segment_dac(body: str) -> str:
    """Swap the macro's BINARY_TRIM_DAC for SEGMENTED_TRIM_DAC (macro only).

    SP5..SP8 / SN5..SN8 become the thermometer controls SPT0..SPT14 /
    SNT0..SNT14 in the SINGLE_LATCH_DFE_V4 pin list and its DAC instance.
    """
    def retoken(tokens):
        out = []
        for t in tokens:
            if t in ("SP5", "SN5"):
                out += [f"{t[:2]}T{j}" for j in range(SEGMENTS)]
            elif t not in ("SP6", "SP7", "SP8", "SN6", "SN7", "SN8"):
                out.append(t)
        return out
    lines, current, swapped = [], None, 0
    for line in logical_lines(body):
        tokens = line.split()
        if line.lower().startswith(".subckt "):
            current = tokens[1].upper()
            if current == "SINGLE_LATCH_DFE_V4":
                line = " ".join(retoken(tokens))
        elif line.lower().startswith(".ends"):
            current = None
        elif current == "SINGLE_LATCH_DFE_V4" and tokens[-1].upper() == "BINARY_TRIM_DAC":
            line = " ".join(retoken(tokens[:-1]) + ["SEGMENTED_TRIM_DAC"])
            swapped += 1
        lines.append(line)
    if swapped != 1:
        raise ValueError(f"expected one BINARY_TRIM_DAC in SINGLE_LATCH_DFE_V4, found {swapped}")
    return "\n".join(lines) + "\n"


def fold_timer(body: str) -> str:
    """Insert FOLD_TIMER (spice/common/fold_timer.spice) in front of the macro's
    INTEGRATION_CMFB: the integration switch and current sources take the gated
    PHI_UG/ACT_UG, and TMR_EN/TMR_T0..2 become pins after ET_B."""
    gated = {"PHI_U": "PHI_UG", "PHI_U_B": "PHI_UG_B", "ACT_U": "ACT_UG", "ACT_U_B": "ACT_UG_B"}
    lines, current, done = [], None, 0
    for line in logical_lines(body):
        tokens = line.split()
        if line.lower().startswith(".subckt "):
            current = tokens[1].upper()
            if current == "SINGLE_LATCH_DFE_V4":
                at = tokens.index("ET_B") + 1
                line = " ".join(tokens[:at] + TIMER_PINS + tokens[at:])
        elif line.lower().startswith(".ends"):
            current = None
        elif current == "SINGLE_LATCH_DFE_V4" and tokens[-1].upper() == "INTEGRATION_CMFB":
            lines.append("XTMR PHI_U PHI_U_B ACT_U ACT_U_B " + " ".join(TIMER_PINS) +
                         " PHI_UG PHI_UG_B ACT_UG ACT_UG_B VCM BN VDD VSS FOLD_TIMER")
            line = " ".join([tokens[0]] + [gated.get(t, t) for t in tokens[1:]])
            done += 1
        lines.append(line)
    if done != 1:
        raise ValueError(f"expected one INTEGRATION_CMFB in SINGLE_LATCH_DFE_V4, found {done}")
    return "\n".join(lines) + "\n"


def mu_control(body: str) -> str:
    """Revision 13: also inserts PEAK_TRIM (XPTRIM) after the integrator and its TRIM_PINS after CAL_PINS.
    Revision 12: swap the macro's BIAS_REFS_V4 for BIAS_REFS_V12 (bandgap / external reference,
    legacy resistor start at reset) and its STRONGARM_AP for STRONGARM_FS (fold-current steering).
    STEER_PINS + BIAS_PINS follow the timer pins and ANALOG_PINS precede VDD in the pin list."""
    lines, current, swaps = [], None, {"BIAS_REFS_V4": 0, "STRONGARM_AP": 0}
    for line in logical_lines(body):
        tokens = line.split()
        if line.lower().startswith(".subckt "):
            current = tokens[1].upper()
            if current == "SINGLE_LATCH_DFE_V4":
                at = tokens.index(TIMER_PINS[-1]) + 1
                tokens = tokens[:at] + STEER_PINS + BIAS_PINS + CAL_PINS + TRIM_PINS + tokens[at:]
                at = tokens.index("VDD")
                line = " ".join(tokens[:at] + ANALOG_PINS + tokens[at:])
        elif line.lower().startswith(".ends"):
            current = None
        elif current == "SINGLE_LATCH_DFE_V4" and tokens[-1].upper() == "BIAS_REFS_V4":
            line = " ".join(tokens[:-1] + BIAS_PINS + ANALOG_PINS + ["BIAS_REFS_V12"])
            swaps["BIAS_REFS_V4"] += 1
        elif current == "SINGLE_LATCH_DFE_V4" and tokens[-1].upper() == "STRONGARM_AP":
            at = tokens.index("BN")
            line = " ".join(tokens[:at] + STEER_PINS + tokens[at:-1] + ["STRONGARM_FS"])
            swaps["STRONGARM_AP"] += 1
        elif current == "SINGLE_LATCH_DFE_V4" and tokens[0].upper() == "XBUFN":
            # coarse-offset calibration: HS_P/HS_N to VCM (spice/common/cal_zero.spice)
            lines.append("XCALZ HS_P HS_N VCM " + " ".join(CAL_PINS) + " VDD VSS CAL_ZERO")
        elif current == "SINGLE_LATCH_DFE_V4" and tokens[-1].upper() == "INTEGRATION_CMFB":
            # revision 13: peak trim on the integrator nodes, gated by the timer's ACT_UG, cascoded at BN
            # (spice/common/peak_trim.spice); fold_timer() has already gated this instance
            lines.append(line)
            line = ("XPTRIM W_P W_N ACT_UG ACT_UG_B " + " ".join(TRIM_PINS) + " BT BN VDD VSS PEAK_TRIM")
        lines.append(line)
    if any(n != 1 for n in swaps.values()):
        raise ValueError(f"expected one BIAS_REFS_V4 and one STRONGARM_AP instance: {swaps}")
    return "\n".join(lines) + "\n"


def check_steering_latch(body: str) -> None:
    """STRONGARM_FS must equal STRONGARM_AP apart from its pins and steering legs."""
    cells, current = {}, None
    for line in logical_lines(body):
        tokens = line.split()
        if line.lower().startswith(".subckt "):
            current = tokens[1].upper()
            cells[current] = []
        elif line.lower().startswith(".ends"):
            current = None
        elif current in ("STRONGARM_AP", "STRONGARM_FS"):
            cells[current].append(line)
    legs = {f"{k}{i}" for k in ("MSU", "MSA", "MSB") for i in range(5)}
    fs = [x for x in cells["STRONGARM_FS"] if x.split()[0].upper() not in legs]
    if fs != cells["STRONGARM_AP"] or len(cells["STRONGARM_FS"]) - len(fs) != len(legs):
        raise ValueError("STRONGARM_FS has drifted from STRONGARM_AP (spice/common/strongarm_fs.spice)")


def system_wrapper(pins, controls):
    """Explicit physical integration binding, with an analogue black box."""
    lines=["// Generated by scripts/build_digital_system.py; analogue block is a black box.",
        "// Use the SPICE macro for electrical simulation; supply I/O pads in chip integration.",
        "`default_nettype none", "module chaotic_rng_system (",
        "    input wire clk, rst_n, spi_sclk_i, spi_cs_n_i, spi_mosi_i,",
        "    inout wire VDD, VSS,",
        "    inout wire VREF_EXT,   // revision 12: external reference (analogue pad)",
        "    output wire spi_miso_o, spi_miso_oe_o,",
        "    output wire raw_bit_o, raw_monitor_valid_o, raw_valid_o, coarse_bit_o,",
        "    output wire control_fault_o, health_fault_o, config_fault_o",
        ");", f"    wire [{N_CONTROLS-1}:0] analog_ctrl;", "    wire LATCH_P, LATCH_N;",
        "    chaotic_rng_digital_top digital (",
        "        .clk(clk), .rst_n(rst_n), .spi_sclk_i(spi_sclk_i), .spi_cs_n_i(spi_cs_n_i),",
        "        .spi_mosi_i(spi_mosi_i), .spi_miso_o(spi_miso_o), .spi_miso_oe_o(spi_miso_oe_o),",
        "        .latch_p_i(LATCH_P), .latch_n_i(LATCH_N), .analog_ctrl_o(analog_ctrl),",
        "        .raw_bit_o(raw_bit_o), .raw_monitor_valid_o(raw_monitor_valid_o), .raw_valid_o(raw_valid_o),",
        "        .coarse_bit_o(coarse_bit_o),",
        "        .control_fault_o(control_fault_o), .health_fault_o(health_fault_o), .config_fault_o(config_fault_o),",
        "        .phase_o(), .mode_o(), .trim_code_o(), .sample_count_o());",
        f"    {TOP} analog ("]
    for i,pin in enumerate(pins):
        connection=f"analog_ctrl[{controls.index(pin)}]" if pin in controls else (
            pin if pin in ("VDD","VSS","LATCH_P","LATCH_N","VREF_EXT") else "")
        lines.append(f"        .{pin}({connection})"+("," if i<len(pins)-1 else ");"))
    lines += ["endmodule", f"(* blackbox *) module {TOP} ("]
    for i,pin in enumerate(pins):
        direction="input" if pin in controls else "inout" if pin in ("VDD","VSS","VREF_EXT") else "output"
        lines.append(f"    {direction} wire {pin}"+("," if i<len(pins)-1 else ");"))
    lines += ["endmodule", "`default_nettype wire", ""]
    return "\n".join(lines)


def build(out: Path = OUT, check: bool = False, pdk: Path | None = None,
          parameters: dict | None = None) -> dict:
    """parameters: extra .param overrides for studies (scripts/study_mu_control.py), written to a
    scratch `out`; the committed export never uses them."""
    body, sources = expand_includes([ROOT / "spice/v4/v4_design.spice",
                                     ROOT / "spice/common/segmented_trim_dac.spice",
                                     ROOT / "spice/common/fold_timer.spice",
                                     ROOT / "spice/common/bias_refs_v12.spice",
                                     ROOT / "spice/common/strongarm_fs.spice",
                                     ROOT / "spice/common/cal_zero.spice",
                                     ROOT / "spice/common/peak_trim.spice"], ROOT)
    check_steering_latch(body)
    body = mu_control(fold_timer(segment_dac(body)))
    circuits = audit_library(body)
    reachable = set()

    def visit(name):
        if name in reachable:
            return
        reachable.add(name)
        for device in circuits[name].devices:
            if device[0].startswith("X"):
                end = next((i for i, t in enumerate(device) if "=" in t), len(device))
                visit(device[end-1].upper())

    visit("SINGLE_LATCH_DFE_V4")
    kept, current = [], None
    for line in logical_lines(body):
        if line.lower().startswith(".subckt "):
            current = line.split()[1].upper()
        if current is None or current in reachable:
            kept.append(line)
        if line.lower().startswith(".ends"):
            current = None
    body = "\n".join(kept).replace("SINGLE_LATCH_DFE_V4", TOP)+"\n"
    profile_path = ROOT / "configs/gf180mcu.json"
    profile = json.loads(profile_path.read_text())
    # Macro-specific overrides (e.g. the trim DAC reference resistor) leave the
    # retained V4/V5 libraries generated from the shared profile untouched.
    override_path = ROOT / "configs/digital_system.json"
    overrides = json.loads(override_path.read_text()) if override_path.exists() else {}
    profile = dict(profile, **overrides.get("profile", {}),
                   parameters={**profile["parameters"], **overrides.get("parameters", {}),
                               **(parameters or {})})   # study overrides win over the macro's
    pdk = (pdk or Path(os.environ.get("PDK_ROOT", str(Path.home()/".ciel"))) /
           profile["process"]).expanduser().resolve()
    text, sizing = port_library(body, profile)
    text = text.replace("* All four top-level pin lists match the architecture source.",
                        "* Digital correction architecture: one V4 physical core, no analogue SC path.")
    text = text.replace("scripts/build_analog_netlist.py --technology gf180mcu", "scripts/build_digital_system.py")
    pins = circuits["SINGLE_LATCH_DFE_V4"].pins
    controls = [pin for pin in pins if pin in CONTROLS]
    assert len(controls) == N_CONTROLS, len(controls)
    dimensions = audit_dimensions(text, (TOP,))
    manifest = dict(schema_version=1, architecture="digital correction / shared analogue DAC "
        "(segmented: top 4 bits thermometer)",
        library="chaotic_rng_analog.spice", technology="gf180mcu", nominal_supply_V=3.3,
        sha256=hashlib.sha256(text.encode()).hexdigest(), pdk_path=str(pdk),
        profile=profile, source_files=sources,
        profile_sha256=hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        macro_overrides=overrides.get("parameters", {}),
        macro_overrides_sha256=hashlib.sha256(override_path.read_bytes()).hexdigest() if override_path.exists() else None,
        pdk_files={name: hashlib.sha256((pdk/"libs.tech/ngspice"/name).read_bytes()).hexdigest()
                   for name in ("design.ngspice", "sm141064.ngspice", "sm141064_mim.ngspice")},
        entry_points={TOP:pins}, digital_top="chaotic_rng_digital_top", system_top="chaotic_rng_system",
        control_bus={str(i): pin for i,pin in enumerate(controls)},
        digital_inputs={"latch_p_i":"LATCH_P", "latch_n_i":"LATCH_N"})
    table=io.StringIO(newline="")
    writer=csv.writer(table,lineterminator="\n")
    writer.writerow(["position","analog_pin","role","digital_port"])
    for i,pin in enumerate(pins,1):
        port=f"analog_ctrl_o[{controls.index(pin)}]" if pin in controls else (
            {"LATCH_P":"latch_p_i","LATCH_N":"latch_n_i"}.get(pin,""))
        writer.writerow([i,pin,pin_role(TOP,pin)[0],port])
    files={"chaotic_rng_analog.spice":text,"analog_manifest.json":json.dumps(manifest,indent=2)+"\n",
        "chaotic_rng_system.v":system_wrapper(pins,controls),
        "analog_pins.csv":table.getvalue(),"device_sizing.csv":sizing,
        "geometry_audit.json":json.dumps(dimensions,indent=2)+"\n",
        "gf180_models.inc":model_include(pdk,profile,bjt=True),
        "tb_analog.spice":make_deck("tb_analog",pins,TOP,False,supply=3.3,model_include="gf180_models.inc"),
        "tb_dac_sweep.spice":gf180_dac_deck(profile, segmented=True)}
    for name,content in files.items():
        path=out/name
        if check:
            if not path.exists() or path.read_text()!=content:
                raise ValueError(f"stale export: {path}")
        else:
            out.mkdir(parents=True,exist_ok=True)
            path.write_text(content)
    return manifest


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=OUT)
    parser.add_argument("--pdk",type=Path)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    build(args.out,args.check,args.pdk)
    print(f"{'Verified' if args.check else 'Wrote'} {args.out}: {TOP}, {N_CONTROLS} RTL controls")
