#!/usr/bin/env python3
"""Device-level layout-vs-schematic comparison (connectivity ignored).

Flattens the KLayout-LVS extracted netlist (passN/*_lvs/*.cir) and the
schematic (components/CHAOTIC_RNG_ANALOG.spice) and compares, per device
model: device count, total MOS width per gate length, total resistor
length/width, total MIM area. Useful before routing, when full LVS cannot
match yet.  usage: compare_devices.py passN
"""
import collections, json, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "klayout/gf180_netlist_layout/python"))
from gf180nl import spice, devices as D  # noqa: E402

# KLayout LVS device class -> schematic (ngspice) model name
ALIAS = {"cap_mim_2f0fF": "cap_mim_2f0_m4m5_noshield"}
UNIT = {"U": 1e-6, "N": 1e-9, "P": 1e-12, "F": 1e-15, "M": 1e-3, "K": 1e3, "": 1.0}


def val(s):
    m = re.fullmatch(r"([-+0-9.eE]+)([A-Za-z]?)", s)
    return float(m.group(1)) * UNIT[m.group(2).upper()] if m else None


def extracted(cir):
    subs, cur = {}, None
    text = re.sub(r"\n\+", " ", open(cir).read())
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        if t[0].upper() == ".SUBCKT":
            cur = t[1]; subs[cur] = []
        elif t[0].upper() == ".ENDS":
            cur = None
        elif cur:
            subs[cur].append(t)
    tally = collections.defaultdict(lambda: collections.Counter())

    def walk(name, mult):
        for t in subs[name]:
            k = t[0][0].upper()
            if k == "X":
                walk(t[-1], mult)
                continue
            params = {p.split("=")[0].upper(): val(p.split("=")[1]) for p in t if "=" in p}
            model = next(x for x in t[1:] if "=" not in x and re.match(r"[a-z]", x))
            model = ALIAS.get(model, model)
            c = tally[model]
            c["count"] += mult
            if k == "M":
                c[f"W@L={params['L']*1e6:.2f}"] += mult * params["W"] * 1e6
            elif k == "R":
                c["L_um"] += mult * params.get("L", 0) * 1e6; c["W_um"] += mult * params.get("W", 0) * 1e6
            elif k == "C":
                a = params.get("A") or (params.get("L", 0) * params.get("W", 0))
                c["area_um2"] += mult * a * 1e12
    walk(next(n for n in subs if n.upper() == "CHAOTIC_RNG_ANALOG"), 1)
    return tally


def schematic(netlist):
    flat, _, _ = spice.flatten(spice.read_netlist(netlist), "CHAOTIC_RNG_ANALOG", D.is_device_model)
    tally = collections.defaultdict(lambda: collections.Counter())
    for d in flat:
        m = d.mult * d.params.get("m", 1)
        c = tally[d.model]
        p = d.params
        if d.model.startswith(("nfet", "pfet")):
            c["count"] += m
            c[f"W@L={p['l']*1e6:.2f}"] += m * p["w"] * 1e6
        elif d.model.startswith("ppolyf"):
            c["count"] += m; c["L_um"] += m * p["r_length"] * 1e6; c["W_um"] += m * p["r_width"] * 1e6
        elif d.model.startswith("cap_mim"):
            c["count"] += m; c["area_um2"] += m * p["c_length"] * p["c_width"] * 1e12
    return tally


def main():
    pdir = HERE / sys.argv[1]
    cir = next(pdir.glob("*_labelled_lvs/*.cir"), None) or next(pdir.glob("*_lvs/*.cir"))
    print("extracted:", cir.relative_to(HERE))
    lay = extracted(cir)
    sch = schematic(str(HERE.parent / "netlists/digital_gf180mcu/components/CHAOTIC_RNG_ANALOG.spice"))
    rows, ok = [], True
    for model in sorted(set(lay) | set(sch)):
        for key in sorted(set(lay[model]) | set(sch[model])):
            a, b = sch[model][key], lay[model][key]
            rel = abs(a - b) / max(abs(a), 1e-12)
            good = rel < 1e-3 if key != "count" else True
            ok &= good
            rows.append(dict(model=model, quantity=key, schematic=round(a, 3), layout=round(b, 3),
                             match=good))
            print(f"{model:28s} {key:12s} schematic {a:12.3f}  layout {b:12.3f}  {'ok' if good else 'MISMATCH'}")
    (pdir / "device_comparison.json").write_text(json.dumps(dict(rows=rows, all_sizes_match=ok), indent=1))
    print("all device sizes match" if ok else "SIZE MISMATCHES PRESENT",
          "(counts differ legitimately where fingers/multiplicity are drawn differently)")


if __name__ == "__main__":
    main()
