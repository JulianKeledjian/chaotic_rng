# Where do two nets couple? Metal connectivity from the M3 pad labels, then
# same-layer proximity (< 0.6 um) and adjacent-layer overlap between the nets.
import pya
ly=pya.Layout(); ly.read("/work/chaotic_rng/layout/pass4/CHAOTIC_RNG_ANALOG.gds")
top=ly.top_cell()
l2n=pya.LayoutToNetlist(pya.RecursiveShapeIterator(ly, top, []))
L={}
for name,(a,b) in dict(M1=(34,0),V1=(35,0),M2=(36,0),V2=(38,0),M3=(42,0),V3=(40,0),M4=(46,0),V4=(41,0),M5=(81,0)).items():
    L[name]=l2n.make_layer(ly.layer(a,b), name)
FT=l2n.make_layer(ly.layer(75,0), "FT")
v4n=L["V4"]-FT; v4m=L["V4"]&FT
l2n.register(v4n,"V4N"); l2n.register(v4m,"V4M")
for a,v,b in (("M1","V1","M2"),("M2","V2","M3"),("M3","V3","M4")):
    for x in (a,v,b): l2n.connect(L[x])
    l2n.connect(L[a],L[v]); l2n.connect(L[v],L[b])
for x in (v4n,v4m,FT,L["M5"]): l2n.connect(x)
l2n.connect(L["M4"],v4n); l2n.connect(v4n,L["M5"]); l2n.connect(FT,v4m); l2n.connect(v4m,L["M5"])
for lay,(la,da) in (("M2",(36,10)),("M3",(42,10)),("M5",(81,10))):
    l2n.connect(L[lay], l2n.make_text_layer(ly.layer(la,da), lay+"T"))
l2n.extract_netlist()
c=l2n.netlist().top_circuit()
nets={}
for n in c.each_net():
    for nm in (n.name or "").split(","):
        if nm: nets[nm]=n
print(len(nets), sorted(nets)[:12])
def geom(net, layer):
    return l2n.shapes_of_net(nets[net], L[layer], True)
pairs=[("B0N","W1B"),("B0N","P1B"),("B0N","W0B"),("B0N","H1"),("B0N","P1"),("B0N","H1B"),("B0N","W1"),("B0N","P0B")]
order=["M1","M2","M3","M4","M5"]
for a,b in pairs:
    print(f"== {a} vs {b}")
    for i,lay in enumerate(order):
        ra, rb = geom(a,lay), geom(b,lay)
        near = ra.sized(300) & rb.sized(300)   # 0.3 um each -> within 0.6 um
        if not near.is_empty():
            bb=near.bbox(); print(f"   same {lay}: {near.count()} spots, area {near.area()*1e-6:.2f} um2, bbox ({bb.left/1000:.1f},{bb.bottom/1000:.1f})-({bb.right/1000:.1f},{bb.top/1000:.1f})")
        if i+1 < len(order):
            up=order[i+1]
            for x,y,lx,lyy in ((a,b,lay,up),(b,a,lay,up)):
                ov = geom(x,lx) & geom(y,lyy)
                if not ov.is_empty():
                    bb=ov.bbox(); print(f"   {x}@{lx} under {y}@{lyy}: area {ov.area()*1e-6:.2f} um2 bbox ({bb.left/1000:.1f},{bb.bottom/1000:.1f})-({bb.right/1000:.1f},{bb.top/1000:.1f})")
