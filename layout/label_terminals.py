"""Verification helper: put a unique text label on every floating-device
terminal reachable without routing (pfet n-well tie metal1, MIM top/bottom
plates), so KLayout LVS keeps those devices in the extracted netlist of an
unrouted layout. Writes <in>_labelled.gds. Not for tape-out.
usage: python3 label_terminals.py in.gds TOPCELL"""
import sys
import klayout.db as db

src, topname = sys.argv[1], sys.argv[2]
ly = db.Layout(); ly.read(src)
top = ly.cell(topname)
L = lambda l, d=0: ly.layer(l, d)
comp, nplus, nwell, m1, m4, m5, fuse = L(22), L(32), L(21), L(34), L(46), L(81), L(75)
lab = {"m1": L(34, 10), "m4": L(46, 10), "m5": L(81, 10)}
n = 0
it = top.begin_instances_rec()
while not it.at_end():
    inst = it.current_inst_element().inst()
    cell = inst.cell
    base = cell.name.split("$")[0]
    if base in ("pfet", "cap_mim"):
        tr = it.trans() * inst.dcplx_trans.to_itrans(ly.dbu) if False else it.trans() * inst.cplx_trans
        if base == "pfet":
            tap = (db.Region(cell.begin_shapes_rec(comp)) & db.Region(cell.begin_shapes_rec(nplus))
                   & db.Region(cell.begin_shapes_rec(nwell)))
            metal = db.Region(cell.begin_shapes_rec(m1)).interacting(tap)
            targets = [("m1", metal)]
        else:
            targets = [("m5", db.Region(cell.begin_shapes_rec(m5)).interacting(db.Region(cell.begin_shapes_rec(fuse)))),
                       ("m4", db.Region(cell.begin_shapes_rec(m4)))]
        for key, region in targets:
            for poly in region.merged().each():
                c = poly.bbox().center()
                p = tr.trans(c)
                top.shapes(lab[key]).insert(db.Text(f"T{n}", db.Trans(p.x, p.y)))
                n += 1
                break
    it.next()
out = src.replace(".gds", "_labelled.gds")
ly.write(out)
print("labels", n, "->", out)
