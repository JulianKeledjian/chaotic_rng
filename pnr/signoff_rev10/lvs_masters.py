import pya, glob, collections
f=glob.glob("/work/chaotic_rng/pnr/signoff/lvs/*.lvsdb")[0]
db=pya.LayoutVsSchematic(); db.read(f)
cnt={}
for side,nl in (("L",db.netlist()),("R",db.reference)):
    top=[c for c in nl.each_circuit() if c.name.upper()=="CHAOTIC_RNG_MACRO"][0]
    cnt[side]=collections.Counter(s.circuit_ref().name.upper() for s in top.each_subcircuit())
    print(side,"devices at top",sum(1 for _ in top.each_device()))
keys=set(cnt["L"])|set(cnt["R"])
diff=[(k,cnt["L"][k],cnt["R"][k]) for k in keys if cnt["L"][k]!=cnt["R"][k]]
for k,l,r in sorted(diff,key=lambda t:-abs(t[1]-t[2]))[:25]: print(f"{k:55s} L {l:6d} R {r:6d}")
print("distinct masters L",len(cnt["L"]),"R",len(cnt["R"]))
