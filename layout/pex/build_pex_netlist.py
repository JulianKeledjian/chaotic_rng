#!/usr/bin/env python3
"""Post-layout netlist of CHAOTIC_RNG_ANALOG from the Magic extraction.

Input:  layout/pex/CHAOTIC_RNG_ANALOG_pex_raw.spice (layout/pex/run_pex.sh)
Output: layout/pex/chaotic_rng_analog_pex.spice, a drop-in for
        netlists/digital_gf180mcu/chaotic_rng_analog.spice: every subcircuit
        of the schematic netlist except CHAOTIC_RNG_ANALOG, which becomes a
        wrapper (schematic pin order) around the extracted CHAOTIC_RNG_ANALOG_PEX.
Extraction scope: devices as drawn (every finger), node-to-substrate and
coupling capacitance; no wire resistance. Substrate (VSUBS) is VSS: the macro's
taps and guard ring tie it there. Magic writes the antenna diodes' perimeter
with a pico suffix (pj=8p for 8 um); it is rewritten in microns.
Run on the host: python3 layout/pex/build_pex_netlist.py
"""
from __future__ import annotations
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PEX = ROOT / "layout/pex"
SCHEMATIC = ROOT / "netlists/digital_gf180mcu/chaotic_rng_analog.spice"
MANIFEST = ROOT / "netlists/digital_gf180mcu/analog_manifest.json"


def logical(text):
    out = []
    for line in text.splitlines():
        if line.startswith("+") and out:
            out[-1] += " " + line[1:].strip()
        else:
            out.append(line)
    return out


def main():
    raw = logical((PEX / "CHAOTIC_RNG_ANALOG_pex_raw.spice").read_text())
    body, ports, stats = [], None, dict(mos=0, res=0, mim=0, pnp=0, diode=0, cap=0, cap_fF=0.0)
    for line in raw:
        f = line.split()
        if not f or f[0].startswith("*") or f[0].lower() in (".end",):
            continue
        if f[0].lower() == ".subckt":
            ports = f[2:]
            continue
        if f[0].lower() == ".ends":
            continue
        line = line.split(";")[0].rstrip()                  # drop "; **FLOATING" comments
        line = re.sub(r"\bVSUBS\b", "VSS", line)
        if f[0][0] in "Dd":
            line = re.sub(r"\bpj=([\d.]+)p\b", r"pj=\1u", line)
            stats["diode"] += 1
        elif f[0][0] in "Cc":
            a, b = line.split()[1:3]
            if a == b:
                continue                                    # both plates on one net (VSUBS -> VSS)
            v = line.split()[3]
            m = re.match(r"([\d.eE+-]+)([afpnu]?)", v)
            stats["cap"] += 1
            stats["cap_fF"] += float(m[1]) * {"a": 1e-3, "f": 1, "p": 1e3, "n": 1e6, "u": 1e9, "": 1e15}[m[2]]
        elif "fet_03v3" in line:
            stats["mos"] += 1
        elif "ppolyf_u_1k" in line:
            stats["res"] += 1
        elif "cap_mim" in line:
            stats["mim"] += 1
        elif "pnp_10p00x00p42" in line or "pnp_10p00x10p00" in line:
            # revision 12 bandgap PNPs: Magic names every vertical PNP pnp_10p00x00p42; all of
            # this macro's are 10 x 10 um (KLayout LVS checks the emitter area)
            line = line.replace("pnp_10p00x00p42", "pnp_10p00x10p00")
            stats["pnp"] += 1
        body.append(line)
    if ports is None:
        raise SystemExit("no .subckt in the extraction")
    want_pnp = sum(1 for l in SCHEMATIC.read_text().splitlines() if l.split()[-1:] == ["pnp_10p00x10p00"])
    if stats["pnp"] != want_pnp:
        raise SystemExit(f"extracted {stats['pnp']} PNPs, schematic has {want_pnp}")
    want = json.loads(MANIFEST.read_text())["entry_points"]["CHAOTIC_RNG_ANALOG"]
    if sorted(want) != sorted(ports):
        raise SystemExit(f"port mismatch: missing {sorted(set(want) - set(ports))} extra {sorted(set(ports) - set(want))}")
    # the layout's antenna diodes need the PDK diode section (gf180_models.inc loads MOS/res/MIM only)
    models = (SCHEMATIC.parent / "gf180_models.inc").read_text()
    lib = re.search(r'\.lib "([^"]*sm141064\.ngspice)"', models, re.I)[1]
    pex = ["* CHAOTIC_RNG_ANALOG post-layout (Magic extraction of layout/pass4/CHAOTIC_RNG_ANALOG.gds):",
           "* devices as drawn, C to substrate (= VSS) and coupling C, no wire resistance.",
           f'.lib "{lib}" diode_typical',
           ".subckt CHAOTIC_RNG_ANALOG_PEX " + " ".join(ports)] + body + [".ends CHAOTIC_RNG_ANALOG_PEX", "",
           ".subckt CHAOTIC_RNG_ANALOG " + " ".join(want),
           "XPEX " + " ".join(ports) + " CHAOTIC_RNG_ANALOG_PEX",       # same names: map by name
           ".ends CHAOTIC_RNG_ANALOG", ""]
    # schematic netlist without its CHAOTIC_RNG_ANALOG definition
    sch = SCHEMATIC.read_text()
    sch, n = re.subn(r"^\.subckt CHAOTIC_RNG_ANALOG\b.*?^\.ends(?: CHAOTIC_RNG_ANALOG)?\s*$", "", sch, count=1,
                     flags=re.M | re.S | re.I)
    if n != 1:
        raise SystemExit("schematic CHAOTIC_RNG_ANALOG not found")
    out = PEX / "chaotic_rng_analog_pex.spice"
    out.write_text(sch.rstrip() + "\n\n" + "\n".join(pex))
    stats["cap_fF"] = round(stats["cap_fF"], 1)
    (PEX / "pex_summary.json").write_text(json.dumps(stats, indent=1) + "\n")
    print(json.dumps(dict(out=str(out), **stats)))


if __name__ == "__main__":
    main()
