import glob, pya
db = glob.glob("/work/chaotic_rng/pnr/signoff/lvs/*.lvsdb")[0]
lvs = pya.LayoutVsSchematic(); lvs.read(db)
xref = lvs.xref()
for cp in xref.each_circuit_pair():
    a, b = cp.first(), cp.second()
    name = (a or b).name
    st = cp.status()
    if st == pya.NetlistCrossReference.Match:
        continue
    print("CIRCUIT", name, "status", st)
    n = 0
    for np_ in xref.each_net_pair(cp):
        if np_.status() != pya.NetlistCrossReference.Match:
            n += 1
            if n <= 15:
                print("  net", np_.first().expanded_name() if np_.first() else None, "<->",
                      np_.second().expanded_name() if np_.second() else None, np_.status())
    d = 0
    for dp in xref.each_device_pair(cp):
        if dp.status() != pya.NetlistCrossReference.Match:
            d += 1
            if d <= 10:
                print("  dev", dp.first().expanded_name() if dp.first() else None, "<->",
                      dp.second().expanded_name() if dp.second() else None, dp.status())
    p = 0
    for pp in xref.each_pin_pair(cp):
        if pp.status() != pya.NetlistCrossReference.Match:
            p += 1
            if p <= 10:
                print("  pin", pp.first().expanded_name() if pp.first() else None, "<->",
                      pp.second().expanded_name() if pp.second() else None, pp.status())
    print("  mismatched nets", n, "devices", d, "pins", p)
