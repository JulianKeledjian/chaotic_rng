import pya, json
ly=pya.Layout(); ly.read("/work/chaotic_rng/layout/pass4/CHAOTIC_RNG_ANALOG.gds")
top=ly.top_cell()
def reg(l,d): return pya.Region(top.begin_shapes_rec(ly.layer(l,d)))
comp=reg(22,0); pp=reg(31,0); cont=reg(33,0); v1=reg(35,0)
bb=top.dbbox(); band=pya.Region(pya.Box(bb.to_itype(ly.dbu))) - pya.Region(pya.Box(bb.enlarged(-14,-14).to_itype(ly.dbu)))
g=comp & band
print("guard comp polygons", g.count(), "area um2", round(g.area()*ly.dbu**2,1), "holes", sum(p.holes() for p in g.merged().each()))
print("contacts in band", (cont & band).count(), "via1 in band", (v1 & band).count())
