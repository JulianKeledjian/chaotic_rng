import glob, collections, pya
db = glob.glob("/work/chaotic_rng/pnr/signoff/lvs/*.lvsdb")[0]
lvs = pya.LayoutVsSchematic(); lvs.read(db)
for label, nl in (("layout", lvs.netlist()), ("reference", lvs.reference)):
    nl = nl.dup(); nl.flatten()
    cnt = collections.Counter()
    top = None
    for c in nl.each_circuit():
        top = c
        for d in c.each_device():
            cnt[d.device_class().name] += 1
    print(label, "circuits", len(list(nl.each_circuit())), "top", top.name if top else None,
          "pins", len(list(top.each_pin())) if top else None, "nets", len(list(top.each_net())) if top else None)
    for k, v in sorted(cnt.items()):
        print("   ", k, v)
