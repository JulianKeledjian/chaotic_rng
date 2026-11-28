import pya, glob
db=pya.LayoutVsSchematic(); db.read(glob.glob("/work/chaotic_rng/pnr/signoff/lvs/*.lvsdb")[0])
top=[c for c in db.netlist().each_circuit() if c.name.upper()=="CHAOTIC_RNG_MACRO"][0]
for d in top.each_device():
    terms={t.name: (d.net_for_terminal(t.id()).expanded_name() if d.net_for_terminal(t.id()) else None) for t in d.device_class().terminal_definitions()}
    params={p.name: round(d.parameter(p.id()),4) for p in d.device_class().parameter_definitions()}
    print(d.expanded_name(), d.device_class().name, terms, params)
