import pya, glob
f=glob.glob("/work/chaotic_rng/pnr/signoff/lvs/*.lvsdb")[0]
db=pya.LayoutVsSchematic(); db.read(f)
for side,nl in (("layout",db.netlist()),("ref",db.reference)):
    top=[c for c in nl.each_circuit() if c.name.upper()=="CHAOTIC_RNG_MACRO"][0]
    print(side,"pins",top.pin_count(),"nets",sum(1 for _ in top.each_net()),"subckts",sum(1 for _ in top.each_subcircuit()))
    for p in top.each_pin():
        n=top.net_for_pin(p.id())
        if n is None: print("  pin",p.name(),"-> no net"); continue
        if p.name().upper() in ("VDD","VSS","VDDA","VSSA") or n.subcircuit_pin_count()>1000:
            print("  pin",p.name(),"net",n.name or n.expanded_name(),"subckt pins",n.subcircuit_pin_count())
    big=sorted(top.each_net(),key=lambda n:-n.subcircuit_pin_count())[:5]
    print("  biggest nets",[(n.expanded_name(),n.subcircuit_pin_count(),n.pin_count()) for n in big])
