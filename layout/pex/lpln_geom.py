import pya
ly=pya.Layout(); ly.read("/work/chaotic_rng/layout/pass4/CHAOTIC_RNG_ANALOG.gds")
top=ly.top_cell()
l2n=pya.LayoutToNetlist(pya.RecursiveShapeIterator(ly, top, []))
L={}
for name,(a,b) in dict(M1=(34,0),V1=(35,0),M2=(36,0),V2=(38,0),M3=(42,0),V3=(40,0),M4=(46,0),V4=(41,0),M5=(81,0)).items():
    L[name]=l2n.make_layer(ly.layer(a,b), name)
T={k: l2n.make_text_layer(ly.layer(*v), k+"T") for k,v in dict(M2=(36,10),M3=(42,10),M5=(81,10)).items()}
# MIM: Via4 over the top plate (FUSETOP 75/0) lands on the plate, not on Metal4
FT=l2n.make_layer(ly.layer(75,0), "FT")
v4n=L["V4"]-FT; v4m=L["V4"]&FT
l2n.register(v4n,"V4N"); l2n.register(v4m,"V4M")
for a,v,b in (("M1","V1","M2"),("M2","V2","M3"),("M3","V3","M4")):
    for x in (a,v,b): l2n.connect(L[x])
    l2n.connect(L[a],L[v]); l2n.connect(L[v],L[b])
for x in (v4n,v4m,FT,L["M5"]): l2n.connect(x)
l2n.connect(L["M4"],v4n); l2n.connect(v4n,L["M5"]); l2n.connect(FT,v4m); l2n.connect(v4m,L["M5"])
for k,t in T.items(): l2n.connect(L[k], t)
l2n.extract_netlist()
c=l2n.netlist().top_circuit()
nets={}
for n in c.each_net():
    for nm in (n.name or "").split(","):
        if nm: nets[nm]=n
um2=lambda r: round(r.area()*ly.dbu**2,1)
for net in ("LP","LN"):
    row=[]
    for lay in ("M1","M2","M3","M4"):
        r=l2n.shapes_of_net(nets[net], L[lay], True)
        row.append(f"{lay}: {um2(r)} um2 bbox {r.bbox().to_dtype(ly.dbu)}")
    print(net); [print("   ",x) for x in row]
# overlap with supplies on adjacent layers
for net in ("LP","LN"):
    tot=[]
    for lay,adj in (("M2","M1"),("M2","M3"),("M3","M2"),("M3","M4"),("M1","M2")):
        r=l2n.shapes_of_net(nets[net], L[lay], True)
        for s in ("VSS","VDD"):
            ov=r & l2n.shapes_of_net(nets[s], L[adj], True)
            if not ov.is_empty(): tot.append(f"{net}@{lay} over {s}@{adj}: {um2(ov)} um2")
    print("\n".join(tot))
