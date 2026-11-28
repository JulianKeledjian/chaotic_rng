# Dump the geometry of PDK PCells per layer, to learn terminal locations.
import pya
lib = "gf180mcu_klayoutapi"
ly = pya.Layout(); ly.dbu = 0.001; ly.technology_name = "gf180mcu"
cases = [("diode_nd2ps", dict(l=1.0, w=1.0, volt="3.3V")),
         ("nfet", dict(w=4.0, l=0.28, nf=2, volt="3.3V", bulk="Bulk Tie")),
         ("pfet", dict(w=2.0, l=0.28, nf=1, volt="3.3V", bulk="Bulk Tie")),
         ("nfet", dict(w=1.0, l=0.28, nf=1, volt="3.3V", bulk="None")),
         ("ppolyf_u_high_Rs_resistor", dict(l=4.68, w=1.0)),
         ("cap_mim", dict(l=10.0, w=10.0, mim_option="MIM-B", metal_level="M5"))]
for name, p in cases:
    c = ly.create_cell(name, lib, p)
    print("=====", name, p, "bbox", c.dbbox())
    for li in ly.layer_indexes():
        info = ly.get_info(li)
        shapes = [s.dbbox() for s in c.begin_shapes_rec(li).each()] if False else []
        it = c.begin_shapes_rec(li)
        n = 0
        out = []
        while not it.at_end():
            b = it.shape().dbbox().transformed(it.dtrans())
            out.append(f"({b.left:.3f},{b.bottom:.3f};{b.right:.3f},{b.top:.3f})")
            it.next(); n += 1
        if n:
            print(f"  {info.layer}/{info.datatype} {info.name or ''}: {n}: " + " ".join(out[:14]))
