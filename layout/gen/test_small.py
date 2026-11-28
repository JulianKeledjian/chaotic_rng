# Small end-to-end test: primitives + router -> GDS for DRC/LVS.
import sys
sys.path.insert(0, "/work/chaotic_rng/layout/gen")
import pya
import prim, router
from prim import PITCH

ly = pya.Layout(); ly.dbu = 0.001; ly.technology_name = "gf180mcu"
B = prim.Builder(ly)
top = ly.create_cell("TEST_SMALL")
placed = []
def put(p, ix, iy):
    t = pya.DTrans(ix * PITCH, iy * PITCH)
    top.insert(pya.DCellInstArray(p.cell.cell_index(), t))
    placed.append((p, t))
n1 = B.mos_chain("nmos", 1.0, 0.28, ["A", "B", "A", "C", "A"], ["G1", "G2", "G2", "G1"], tie="VSS")
p1 = B.mos_chain("pmos", 2.0, 0.28, ["D", "VDD", "D"], ["G1", "G1"], tie="VDD")
r1 = B.resistor(4.68, 1.0, "A", "D", "VSS")
c1 = B.mim(10.0, "C", "VSS")
put(n1, 0, 0); put(p1, 12, 0); put(r1, 0, -14); put(c1, 14, -26)
bb = top.dbbox()
R = router.Router(bb.left - 4, bb.bottom - 4, bb.right + 4, bb.top + 4)
for p, t in placed:
    for layer, b, net in p.shapes:
        bt = b.transformed(t)
        R.add_shape(layer, (bt.left, bt.bottom, bt.right, bt.top), net, pin=True)
    for layer, b, net in p.obstacles:
        bt = b.transformed(t)
        R.add_shape(layer, (bt.left, bt.bottom, bt.right, bt.top), net, pin=False)
for net in ["G1", "G2", "A", "B", "C", "D", "VDD", "VSS"]:
    R.route_net(net)
for net in R.paths:
    for layer, (x0, y0, x1, y1) in R.geometry(net):
        top.shapes(B.idx[layer]).insert(prim.box(x0, y0, x1, y1))
# label every net once on its first M2/M4 pin shape
for net in ["A", "B", "C", "D", "G1", "G2", "VDD", "VSS"]:
    for p, t in placed:
        hit = [(l, b.transformed(t)) for l, b, n in p.shapes if n == net and l in ("M2", "M4")]
        if hit:
            l, b = hit[0]
            top.shapes(B.idx[l + "_LBL"]).insert(pya.DText(net, b.center().x, b.center().y))
            break
ly.write("/work/chaotic_rng/layout/gen/out/test_small.gds")
print("ok", {n: len(p) for n, p in R.paths.items()})
