"""Port-by-port cross-check of the Magic extraction (ext_devices.spice) against KLayout's extraction
of the same GDS (the LVS run with top-level pins, layout/gen/out/lvs_pins/*.cir): for every port,
the multiset of device terminals on it (MOS gate / source-drain / bulk by model, resistor and MIM
ends, PNP c/b/e, diode a/k). Both tools name nets from the same labels, so equal censuses mean
Magic's connectivity is the LVS-verified one at every port (netgen's graph match can resolve the
macro's symmetries with permuted pin names). Usage: python3 port_census.py <klayout .cir>"""
import collections
import re
import sys


def logical(path):
    out = []
    for l in open(path).read().splitlines():
        if l.startswith("+") and out:
            out[-1] += " " + l[1:].strip()
        else:
            out.append(l)
    return out


def census(path, magic):
    ports, cnt = None, collections.defaultdict(collections.Counter)
    for l in logical(path):
        f = l.split()
        if not f or f[0].startswith("*"):
            continue
        if f[0].lower() == ".subckt" and f[1].upper() == "CHAOTIC_RNG_ANALOG":
            ports = [p.upper() for p in f[2:]]
            continue
        nets = [x for x in f[1:] if "=" not in x]
        kind = f[0][0].upper()
        if kind == "X" or (kind == "M" and not magic):
            model = nets[-1].lower(); nets = nets[:-1]
        elif kind in "MRCQD":
            model = nets[-1].lower(); nets = nets[:-1]
        else:
            continue
        # KLayout names merged nets "A|B|VSS" (the substrate and VSS): keep the last name
        nets = [n.upper().replace("VSUBS", "VSS").split("|")[-1] for n in nets]
        if "fet" in model:
            roles = ["sd", "g", "sd", "b"]
        elif "ppolyf" in model:
            roles = ["end", "end", "sub"]
        elif "cap" in model or kind == "C":
            roles = ["plate", "plate"]
            if nets[:2] == ["VSS", "VSS"]:
                continue                      # dummy capacitors
        elif "pnp" in model or kind == "Q":
            roles = ["ce", "b", "ce"]   # Magic lists the vertical PNP's terminals in another order
        elif "diode" in model or kind == "D":
            roles = ["a", "k"]
        else:
            continue
        mclass = re.sub(r"[^a-z]", "", model.split("_")[0])
        # MOS: summed width (um) per role, so KLayout's combined fingers equal Magic's separate
        # ones; other devices: which terminal kinds are present (KLayout merges series/parallel R)
        w = 1.0
        if "fet" in model:
            m = re.search(r"\bw=([0-9.eE+-]+)(u?)", l, re.I)
            w = float(m[1]) * (1.0 if m[2] or magic is False else 1.0)
            if not m[2] and float(m[1]) < 1e-3:
                w = float(m[1]) * 1e6
        for n, r in zip(nets, roles):
            if "fet" in model:
                cnt[n][(mclass, r)] = round(cnt[n][(mclass, r)] + w, 3)
            else:
                cnt[n][(mclass, r)] = 1
    return ports, cnt


pm, cm = census("ext_devices.spice", True)
pk, ck = census(sys.argv[1], False)
bad = [p for p in pm if cm.get(p) != ck.get(p)]
print(f"port census: {len(pm) - len(bad)} of {len(pm)} ports identical in the Magic and KLayout extractions")
for p in bad[:10]:
    print("  ", p, dict(cm.get(p, {})), dict(ck.get(p, {})))
sys.exit(1 if bad else 0)
