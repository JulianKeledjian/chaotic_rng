#!/usr/bin/env python3
"""Per-component SPICE netlists of the current GF180 macro.

Extracts every subcircuit of netlists/digital_gf180mcu/chaotic_rng_analog.spice
into netlists/digital_gf180mcu/components/<NAME>.spice. Each file is
self-contained apart from the PDK models (gf180_models.inc): it carries the
library header, all global .param lines, its dependent subcircuits in
dependency order and finally the component itself. Text is copied verbatim,
so the files cannot drift from the library; rerun after build_digital_system.py.

  python3 scripts/split_analog_netlist.py            # write + verify
  python3 scripts/split_analog_netlist.py --check    # verify only (CI)

Verification: (1) every extracted subcircuit is byte-identical to the library;
(2) each component file, included alone with the PDK models, is instantiated
with its pins on separate nodes (VDD at 3.3 V, VSS at 0, everything else
weakly tied to VCM-level sources) and must parse and solve a DC operating point
in ngspice with no errors or unknown subcircuits.
"""
import argparse, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NET = ROOT / "netlists/digital_gf180mcu"
LIB = NET / "chaotic_rng_analog.spice"
OUT = NET / "components"
WRAPPERS = {"GF180_NMOS", "GF180_PMOS"}
PURPOSE = {
    "INV": "Static CMOS inverter (unit sizing)",
    "TG": "Transmission gate, complementary enable",
    "OUTBUF": "Latch output buffer (one inverter) driving LATCH_P/N",
    "UNITY_BUFFER": "Unity-gain buffer: stored bank voltage onto the latch input",
    "REFERENCE_BUFFER": "Unity buffer for the VRP/VCM/VRN references",
    "BIAS_REFS_V4": "Bias currents BN/BP/BT and the 32:1:1:32 reference ladder (1.70/1.65/1.60 V)",
    "STRONGARM_AP": "StrongARM latch with two anti-parallel input pairs and L/M/H tail selects",
    "STORAGE_BANKS": "Two differential 200 fF/side state banks with preset/hold/write switches",
    "INTEGRATION_CMFB": "Fold integrator: routes latch drive D into the write bank, with CM feedback",
    "DAC_SLICE": "One weighted current-steering DAC cell (binary slice or thermometer segment)",
    "DAC_FIXED_PLUS": "Fixed +1 unit cell (makes the code range symmetric)",
    "BINARY_TRIM_DAC": "9-bit binary + fixed-unit trim DAC into the latch tail nodes",
    "SEGMENTED_TRIM_DAC": "9-bit trim DAC, top 4 bits thermometer (15 x 32-unit segments) + 5 binary bits + fixed unit",
    "CHAOTIC_RNG_ANALOG": "Complete analogue macro (entry point)",
    "GF180_NMOS": "nfet_03v3 wrapper with explicit geometry and junction estimate",
    "GF180_PMOS": "pfet_03v3 wrapper with explicit geometry and junction estimate",
}


def logical_lines(text):
    out = []
    for line in text.splitlines():
        if line.startswith("+") and out:
            out[-1] += "\n" + line
        else:
            out.append(line)
    return out


def parse(text):
    header, params, subckts, order, current = [], [], {}, [], None
    for line in logical_lines(text):
        low = line.lower()
        if low.startswith(".subckt"):
            current = line.split()[1].upper(); order.append(current); subckts[current] = [line]
        elif current is not None:
            subckts[current].append(line)
            if low.startswith(".ends"):
                current = None
        elif low.startswith(".param"):
            params.append(line)
        elif line.startswith("*") and not subckts:
            header.append(line)
    return header, params, subckts, order


def instances(body):
    """Subcircuit names referenced by X lines (last token before params)."""
    refs = []
    for line in body[1:]:
        if line[:1].upper() == "X":
            toks = line.replace("\n+", " ").split()
            end = next((i for i, t in enumerate(toks) if "=" in t), len(toks))
            refs.append(toks[end - 1].upper())
    return refs


def deps(name, subckts, seen=None):
    seen = [] if seen is None else seen
    for ref in instances(subckts[name]):
        if ref in subckts and ref not in seen:
            deps(ref, subckts, seen)
            seen.append(ref)
    return seen


def flat_count(name, subckts, memo={}):
    """(MOS, resistor segments, MIM segments) after flattening, multiplicity counted once per instance."""
    if name in memo:
        return memo[name]
    if name in WRAPPERS:
        return (1, 0, 0)
    mos = res = cap = 0
    for ref in instances(subckts[name]):
        if ref in subckts:
            m, r, c = (1, 0, 0) if ref in WRAPPERS else flat_count(ref, subckts)
            mos += m; res += r; cap += c
        elif ref.startswith("PPOLY"):
            res += 1
        elif ref.startswith("CAP_MIM"):
            cap += 1
    memo[name] = (mos, res, cap)
    return memo[name]


def pins(name, subckts):
    toks = subckts[name][0].replace("\n+", " ").split()[2:]
    return [t for t in toks if "=" not in t and t.lower() != "params:"]


def render(name, header, params, subckts):
    body = [f"* {name} — {PURPOSE.get(name, '')}",
            "* Extracted verbatim from ../chaotic_rng_analog.spice by scripts/split_analog_netlist.py.",
            "* Use with ../gf180_models.inc. Do not edit; regenerate from the library.",
            *[h for h in header if "Generated by" not in h], ""] + params + [""]
    for d in deps(name, subckts):
        body += subckts[d] + [""]
    body += subckts[name]
    return "\n".join(body) + "\n"


def smoke(name, path, subckts, work):
    p = pins(name, subckts)
    lines = [f"* load test {name}", ".include gf180_models.inc", f".include {path.name}",
             ".options rshunt=1e9", "VVDD n_VDD 0 3.3", "VVSS n_VSS 0 0", "VMID mid 0 1.65"]
    for q in p:
        if q.upper() not in ("VDD", "VSS"):
            lines.append(f"R_{q} n_{q} mid 1e6")
    lines += [f"XDUT {' '.join('n_' + q for q in p)} {name}", ".op", ".end"]
    deck = work / f"t_{name}.spice"
    deck.write_text("\n".join(lines) + "\n")
    proc = subprocess.run(["ngspice", "-b", deck.name], cwd=work, capture_output=True, text=True, timeout=120)
    msg = proc.stdout + proc.stderr
    bad = re.search(r"(?im)^\s*(error|fatal)\b|unknown subckt|could not find|no such|singular|aborted", msg)
    return proc.returncode == 0 and not bad, (bad.group(0) if bad else f"exit {proc.returncode}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="verify existing files only")
    a = ap.parse_args()
    lib = LIB.read_text()
    header, params, subckts, order = parse(lib)
    OUT.mkdir(exist_ok=True)
    rows, failures = [], []
    for name in order:
        text = render(name, header, params, subckts)
        path = OUT / f"{name}.spice"
        if a.check:
            if not path.exists() or path.read_text() != text:
                failures.append(f"{path.name}: stale or missing")
        else:
            path.write_text(text)
        # (1) verbatim: the component's own block must appear unchanged in the library text
        if "\n".join(subckts[name]) not in lib:
            failures.append(f"{name}: extracted text differs from library")
        mos, res, cap = flat_count(name, subckts)
        rows.append((name, pins(name, subckts), deps(name, subckts), mos, res, cap))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(NET / "gf180_models.inc", work)
        for name in order:
            shutil.copy(OUT / f"{name}.spice", work)
            ok, why = smoke(name, work / f"{name}.spice", subckts, work)
            print(f"[{'PASS' if ok else 'FAIL'}] {name:20s} loads and solves alone" + ("" if ok else f": {why}"))
            if not ok:
                failures.append(f"{name}: ngspice {why}")
    top_mos = flat_count("CHAOTIC_RNG_ANALOG", subckts)[0]
    if top_mos != 196:  # 152 before the segmented DAC (+11 slices x 4 MOS)
        failures.append(f"flattened top has {top_mos} MOS instances, expected 196")
    if not a.check:
        md = ["# CHAOTIC_RNG_ANALOG component netlists (GF180MCU-D, 3.3 V)", "",
              "Generated by `python3 scripts/split_analog_netlist.py` from",
              "[../chaotic_rng_analog.spice](../chaotic_rng_analog.spice) (verbatim extraction).",
              "Each file is self-contained apart from the PDK models: include",
              "`../gf180_models.inc` first. Device counts are after flattening (MOS",
              "instances; poly-resistor and MIM segments), without multiplicity.", "",
              "| Component | Purpose | Pins | MOS | R seg | MIM seg | Uses |", "|---|---|---|---:|---:|---:|---|"]
        for name, p, d, mos, res, cap in rows:
            uses = ", ".join(x for x in d if x not in WRAPPERS) or "—"
            md.append(f"| [`{name}`]({name}.spice) | {PURPOSE.get(name, '')} | {len(p)}: `{' '.join(p)}` | "
                      f"{mos} | {res} | {cap} | {uses} |")
        md += ["", "Example (from this directory):", "", "```spice",
               ".include ../gf180_models.inc", ".include SEGMENTED_TRIM_DAC.spice",
               "XDAC LP LN VCM SP0 SP1 SP2 SP3 SP4 " + " ".join(f"SPT{j}" for j in range(15)),
               "+ SN0 SN1 SN2 SN3 SN4 " + " ".join(f"SNT{j}" for j in range(15)) + " ET ET_B BT VDD 0 SEGMENTED_TRIM_DAC",
               "```", "", "Block-level characterisation of these components across corners is",
               "`scripts/run_gf180_block_regression.py` (see `docs/VERIFICATION.md`)."]
        (OUT / "README.md").write_text("\n".join(md) + "\n")
    for f in failures:
        print("FAIL", f)
    print(f"{len(order)} components, flattened top = {top_mos} MOS; "
          f"{'OK' if not failures else str(len(failures)) + ' failure(s)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
