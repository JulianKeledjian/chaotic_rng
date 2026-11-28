import sys
sys.path.insert(0, "/work/chaotic_rng/layout/gen")
import pya, prim, router
from prim import PITCH
ly = pya.Layout(); ly.dbu = 0.001; ly.technology_name = "gf180mcu"
B = prim.Builder(ly)
top = ly.create_cell("TEST_DIODE")
n1 = B.mos_chain("nmos", 0.5, 0.28, ["A", "VSS"], ["G"], tie="VSS")
d1 = B.diode("G")
placed = []
for p, ix, iy in ((n1, 0, 0), (d1, 8, 0)):
    t = pya.DTrans(ix * PITCH, iy * PITCH); top.insert(pya.DCellInstArray(p.cell.cell_index(), t)); placed.append((p, t))
lvp = ly.layer(204, 0)
bb = d1.cell.dbbox().transformed(placed[1][1])
top.shapes(lvp).insert(pya.DBox(bb.left - 0.5, bb.top - 2.4 - 0.5, bb.right + 0.5, bb.top + 0.5))
bb = top.dbbox()
R = router.Router(bb.left - 4, bb.bottom - 4, bb.right + 4, bb.top + 4)
for p, t in placed:
    for layer, b, net in p.shapes:
        q = b.transformed(t); R.add_shape(layer, (q.left, q.bottom, q.right, q.top), net, pin=True)
for net in ("G", "VSS"):
    R.route_net(net)
for net in R.paths:
    for layer, c in R.geometry(net):
        top.shapes(B.idx[layer]).insert(prim.box(*c))
for net, (l, b) in (("G", ("M2", None)), ("A", ("M2", None)), ("VSS", ("M2", None))):
    for p, t in placed:
        hit = [q.transformed(t) for lay, q, n in p.shapes if n == net]
        if hit:
            top.shapes(B.idx["M2_LBL"]).insert(pya.DText(net, hit[0].center().x, hit[0].center().y)); break
ly.write("/work/chaotic_rng/layout/gen/out/TEST_DIODE.gds")
open("/work/chaotic_rng/layout/gen/out/TEST_DIODE.spice", "w").write(
 ".subckt TEST_DIODE A G VSS\nM0 A G VSS VSS nfet_03v3 w=0.5u l=0.28u\nD0 VSS G diode_nd2ps_03v3 AREA=4p PJ=8u\n.ends TEST_DIODE\n")
print("ok")
