#!/usr/bin/env python3
"""Prepare the write_cdl netlist for KLayout LVS.

1. Well pins: the 9-track library's LEF has no VNW/VPW pins, so write_cdl
   leaves them as _UNCONNECTED_n nets, while the layout ties every n-well to
   VDD and the p-substrate to VSS through the tap cells. An unconnected VNW
   becomes VDD and VPW becomes VSS.
2. Antenna cells: the PDK deck extracts the antenna cell's two diodes in the
   parent circuit, not inside the cell. Each antenna instance is therefore
   replaced by its diodes at the top level, and the cell is left out of the
   LVS masters (KLayout's align then flattens the empty layout cell away).
Usage: cdl_wells.py masters.cdl [more masters ...] top.cdl top_out.cdl masters_out.cdl
  masters_out.cdl: the first masters file without the flattened cells
"""
import re
import sys

TIE = {"VNW": "VDD", "VPW": "VSS"}
FLATTEN = ("gf180mcu_fd_sc_mcu9t5v0__antenna",)


def logical_lines(text):
    out = []
    for line in text.splitlines():
        if line.startswith("+") and out:
            out[-1] += " " + line[1:].strip()
        else:
            out.append(line)
    return out


def main():
    *masters, top, dst, masters_out = sys.argv[1:]
    pins, bodies = {}, {}
    for m in masters:
        cur = None
        for line in logical_lines(open(m).read()):
            f = line.split()
            if f and f[0].upper() == ".SUBCKT":
                cur = f[1].lower()
                pins[cur] = [p for p in f[2:] if "=" not in p]
                bodies[cur] = []
            elif f and f[0].upper().startswith(".ENDS"):
                cur = None
            elif cur and f and not f[0].startswith("*"):
                bodies[cur].append(f)
    out, tied, flat = [], 0, 0
    for line in logical_lines(open(top).read()):
        f = line.split()
        if f and f[0][0] in "Xx" and f[-1].lower() in pins:
            master = f[-1].lower()
            names, nets = pins[master], f[1:-1]
            if len(nets) != len(names):
                raise SystemExit(f"pin count mismatch: {f[0]} {f[-1]}")
            for k, p in enumerate(names):
                if p.upper() in TIE and nets[k].lower().startswith("_unconnected"):
                    nets[k] = TIE[p.upper()]
                    tied += 1
            if master in FLATTEN:
                conn = dict(zip(names, nets))
                for dev in bodies[master]:
                    terms = [conn.get(t, t) for t in dev[1:3]]
                    out.append(" ".join([f"{dev[0][0]}{f[0][1:]}_{dev[0]}", *terms, *dev[3:]]))
                flat += 1
                continue
            line = " ".join([f[0], *nets, f[-1]])
        out.append(line)
    open(dst, "w").write("\n".join(out) + "\n")
    text = open(masters[0]).read()
    for cell in FLATTEN:
        text = re.sub(rf"(?ims)^\.SUBCKT {cell}\b.*?^\.ENDS[^\n]*\n", "", text)
    open(masters_out, "w").write(text)
    print(f"cdl_wells: tied {tied} well pins, flattened {flat} antenna cell(s)")


if __name__ == "__main__":
    main()
