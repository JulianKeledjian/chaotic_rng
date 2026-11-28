import glob, collections, pya
db = glob.glob("/work/chaotic_rng/pnr/signoff/lvs/*.lvsdb")[0]
lvs = pya.LayoutVsSchematic(); lvs.read(db)
xref = lvs.xref()
stat = collections.Counter()
bad = []
for cp in xref.each_circuit_pair():
    a, b = cp.first(), cp.second()
    st = cp.status()
    stat[str(st)] += 1
    if st != pya.NetlistCrossReference.Match:
        bad.append(((a.name if a else None), (b.name if b else None), str(st)))
print(stat)
for x in bad[:25]: print("  ", x)
# detail for the top-level circuit
for cp in xref.each_circuit_pair():
    a, b = cp.first(), cp.second()
    nm = (a or b).name
    if cp.status() == pya.NetlistCrossReference.Match: continue
    print("DETAIL", nm)
    for kind, it in (("net", xref.each_net_pair(cp)), ("pin", xref.each_pin_pair(cp)), ("subckt", xref.each_subcircuit_pair(cp)), ("device", xref.each_device_pair(cp))):
        n = 0
        for p in it:
            if p.status() != pya.NetlistCrossReference.Match:
                n += 1
                if n <= 12:
                    f, s = p.first(), p.second()
                    fn = (f.expanded_name() if f else None); sn = (s.expanded_name() if s else None)
                    print(f"  {kind}", fn, "<->", sn, p.status())
        print(f"  {kind} mismatches: {n}")
