"""Device primitives for the GF180MCU-D macro layout (KLayout pya).

Every primitive is a cell built around a PDK PCell (gf180mcu_klayoutapi) plus
wiring that brings each terminal net to its own horizontal Metal2 *bar* on a
routing-grid row (pitch PITCH, relative to the cell origin). Cells must be
placed at grid multiples (x and y) so the bars stay on the grid.

MOS chain: one diffusion with nf fingers; every source/drain strip and every
gate finger may carry its own net. Gates are contacted above the diffusion
and reach gate bars above; strips are extended down to bars below. This one
generator gives single devices, multi-finger devices, interdigitated
(ABBA) pairs and shared-diffusion stacks.

Each primitive returns a Prim: cell, net shapes [(layer, DBox, net)] in cell
coordinates (used by the router as pins/obstacles) and the bounding box.
"""
from __future__ import annotations
import math

import pya

LIB = "gf180mcu_klayoutapi"
GRID = 0.005
PITCH = 0.8

L = dict(COMP=(22, 0), POLY=(30, 0), NPLUS=(32, 0), PPLUS=(31, 0), CONT=(33, 0), NWELL=(21, 0),
         M1=(34, 0), V1=(35, 0), M2=(36, 0), V2=(38, 0), M3=(42, 0), V3=(40, 0), M4=(46, 0),
         V4=(41, 0), M5=(81, 0), FUSETOP=(75, 0), CAP_MK=(117, 5), LVPWELL=(204, 0),
         M1_LBL=(34, 10), M2_LBL=(36, 10), M3_LBL=(42, 10), M4_LBL=(46, 10), M5_LBL=(81, 10), BND=(0, 0))

CUT = 0.26          # via1..via4 cut
PAD = 0.46          # Mx landing pad around a via cut (router, bars)
M1_VIA = 0.38       # Metal1 around a via1 cut
CONT = 0.22
POLY_PAD = 0.36     # poly around a contact (0.07 enclosure)
M1_CONT = 0.34      # Metal1 around a contact (0.06 end-of-line overlap)
BAR_W = 0.46        # Metal2 bar height = via pad: no notches between pads


def snap(v: float) -> float:
    return round(v / GRID) * GRID


def box(x0, y0, x1, y1) -> pya.DBox:
    return pya.DBox(snap(min(x0, x1)), snap(min(y0, y1)), snap(max(x0, x1)), snap(max(y0, y1)))


def cbox(x, y, w, h=None) -> pya.DBox:
    h = w if h is None else h
    return box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)


class Prim:
    def __init__(self, cell, shapes, kind, info=None, obstacles=None):
        # shapes: pins (layer, DBox, net); obstacles: clearance only, net or None (all)
        self.cell, self.shapes, self.kind, self.info = cell, shapes, kind, info or {}
        self.obstacles = obstacles or []

    @property
    def bbox(self) -> pya.DBox:
        return self.cell.dbbox()

    def nets(self):
        return sorted({n for _, _, n in self.shapes if n})


class Builder:
    def __init__(self, layout: pya.Layout):
        self.ly = layout
        self.idx = {k: layout.layer(*v) for k, v in L.items()}
        self.count = 0

    def add(self, cell, layer, b, shapes=None, net=None):
        cell.shapes(self.idx[layer]).insert(b)
        if shapes is not None and layer in ("M2", "M3", "M4", "M5"):
            shapes.append((layer, b, net))

    def pcell(self, name, params):
        c = self.ly.create_cell(name, LIB, params)
        if c is None:
            raise RuntimeError(f"PCell {name} {params} failed")
        return c

    def shapes_of(self, cell, layer):
        out = []
        it = cell.begin_shapes_rec(self.idx[layer])
        while not it.at_end():
            out.append(it.shape().dbbox().transformed(it.dtrans()))
            it.next()
        return out

    def new_cell(self, stem):
        self.count += 1
        return self.ly.create_cell(f"{stem}_{self.count}")

    # ------------------------------------------------------------- helpers
    @staticmethod
    def rows_below(y_limit: float, n: int):
        """n grid rows strictly below y_limit, nearest first."""
        top = math.floor((y_limit - 1e-9) / PITCH) * PITCH
        return [snap(top - k * PITCH) for k in range(n)]

    @staticmethod
    def rows_above(y_limit: float, n: int):
        bottom = math.ceil((y_limit + 1e-9) / PITCH) * PITCH
        return [snap(bottom + k * PITCH) for k in range(n)]

    def bar(self, cell, shapes, net, xs, y, x_min=None, x_max=None):
        """M2 bar on row y through all via positions xs, covering >= 1 grid x."""
        lo, hi = min(xs) - PAD / 2, max(xs) + PAD / 2
        g_lo, g_hi = math.ceil(lo / PITCH - 1e-9), math.floor(hi / PITCH + 1e-9)
        if g_lo > g_hi:  # no grid x inside: extend toward the nearer grid line
            left, right = math.floor(lo / PITCH) * PITCH, math.ceil(hi / PITCH) * PITCH
            if (x_min is None or left >= x_min) and (lo - left <= right - hi or (x_max is not None and right > x_max)):
                lo = left - BAR_W / 2
            else:
                hi = right + BAR_W / 2
        self.add(cell, "M2", box(lo, y - BAR_W / 2, hi, y + BAR_W / 2), shapes, net)

    def via1(self, cell, shapes, net, x, y):
        self.add(cell, "M1", cbox(x, y, M1_VIA))
        self.add(cell, "V1", cbox(x, y, CUT))
        self.add(cell, "M2", cbox(x, y, PAD), shapes, net)

    # --------------------------------------------------------------- MOS
    def mos_chain(self, kind, w, l, strips, gates, tie=None, stem="MOS"):
        """kind nmos/pmos; w finger width (um); l length; strips: nf+1 nets;
        gates: nf nets; tie: bulk net (PCell Bulk Tie) or None."""
        nf = len(gates)
        assert len(strips) == nf + 1, (strips, gates)
        cell = self.new_cell(stem)
        pc = self.pcell("nfet" if kind == "nmos" else "pfet",
                        dict(w=w, l=l, nf=nf, volt="3.3V", bulk="Bulk Tie" if tie else "None"))
        cell.insert(pya.DCellInstArray(pc.cell_index(), pya.DTrans()))
        comps = self.shapes_of(pc, "COMP")
        polys = sorted(self.shapes_of(pc, "POLY"), key=lambda b: b.left)
        m1 = sorted(self.shapes_of(pc, "M1"), key=lambda b: b.left)
        main = max(comps, key=lambda b: b.width())
        tie_m1 = [b for b in m1 if b.right <= main.left + 1e-6]
        sd = [b for b in m1 if b.left >= main.left - 0.05]
        assert len(sd) == nf + 1 and len(polys) == nf, (len(sd), len(polys), nf)
        shapes = []
        top = main.top
        # gates: contact pads above the diffusion, stubs up to one bar per net
        y_gc = top + 0.6
        gate_nets = list(dict.fromkeys(gates))
        g_rows = dict(zip(gate_nets, self.rows_above(y_gc + 0.6, len(gate_nets))))
        g_x = {}
        for p, net in zip(polys, gates):
            xc = (p.left + p.right) / 2
            pw = max(POLY_PAD, p.width())
            self.add(cell, "POLY", box(p.left, p.top - 0.01, p.right, y_gc))
            self.add(cell, "POLY", cbox(xc, y_gc, pw, POLY_PAD))
            self.add(cell, "CONT", cbox(xc, y_gc, CONT))
            self.add(cell, "M1", box(xc - M1_VIA / 2, y_gc - M1_CONT / 2, xc + M1_VIA / 2, g_rows[net]))
            self.via1(cell, shapes, net, xc, g_rows[net])
            g_x.setdefault(net, []).append(xc)
        for net, xs in g_x.items():
            self.bar(cell, shapes, net, xs, g_rows[net])
        # strips (and the tie) down to one bar per net
        items = [(b, n) for b, n in zip(sd, strips)] + [(b, tie) for b in tie_m1]
        sd_nets = list(dict.fromkeys(n for _, n in items))
        s_rows = dict(zip(sd_nets, self.rows_below(main.bottom - 0.6, len(sd_nets))))
        s_x = {}
        for b, net in items:
            xc = (b.left + b.right) / 2
            wid = max(b.width(), M1_VIA)
            self.add(cell, "M1", box(xc - wid / 2, s_rows[net], xc + wid / 2, b.top))
            self.via1(cell, shapes, net, xc, s_rows[net])
            s_x.setdefault(net, []).append(xc)
        for net, xs in s_x.items():
            self.bar(cell, shapes, net, xs, s_rows[net])
        return Prim(cell, shapes, kind, dict(w=w, l=l, nf=nf, strips=strips, gates=gates, tie=tie))

    # ---------------------------------------------------------- resistor
    def resistor(self, r_length, r_width, a, b, sub, stem="RES"):
        """ppolyf_u_1k: the PCell's w is the extracted length, l the width."""
        cell = self.new_cell(stem)
        pc = self.pcell("ppolyf_u_high_Rs_resistor", dict(w=r_length, l=r_width))
        cell.insert(pya.DCellInstArray(pc.cell_index(), pya.DTrans()))
        m1 = sorted(self.shapes_of(pc, "M1"), key=lambda q: q.left)
        assert len(m1) == 3, m1
        tie, ta, tb = m1  # substrate tie strip, then the two terminal strips
        shapes = []
        nets = [(ta, a), (tb, b), (tie, sub)]
        order = list(dict.fromkeys(n for _, n in nets))
        bottom = min(q.bottom for q in m1)
        rows = dict(zip(order, self.rows_below(bottom - 0.6, len(order))))
        xs = {}
        for q, net in nets:
            xc = (q.left + q.right) / 2
            wid = max(q.width(), M1_VIA)
            self.add(cell, "M1", box(xc - wid / 2, rows[net], xc + wid / 2, q.top))
            self.via1(cell, shapes, net, xc, rows[net])
            xs.setdefault(net, []).append(xc)
        for net, x in xs.items():
            self.bar(cell, shapes, net, x, rows[net])
        return Prim(cell, shapes, "res", dict(l=r_length, w=r_width))

    # ------------------------------------------------------------ diode
    def diode(self, net, sub="VSS", w=2.0, l=2.0, stem="ANTD"):
        """diode_nd2ps antenna diode: n+ cathode on net, p+ anode tap on sub."""
        cell = self.new_cell(stem)
        pc = self.pcell("diode_nd2ps", dict(l=l, w=w, volt="3.3V"))
        cell.insert(pya.DCellInstArray(pc.cell_index(), pya.DTrans()))
        anode, cathode = sorted(self.shapes_of(pc, "M1"), key=lambda q: q.left)
        # The LVS deck extracts diode_nd2ps_03v3 only inside LVPWELL (its P terminal)
        b = pc.dbbox()
        self.add(cell, "LVPWELL", box(b.left - 0.5, b.bottom - 0.5, b.right + 0.5, b.top + 0.5))
        shapes = []
        rows = dict(zip([net, sub], self.rows_below(min(anode.bottom, cathode.bottom) - 0.6, 2)))
        for q, n_ in ((cathode, net), (anode, sub)):
            xc = (q.left + q.right) / 2
            wid = max(q.width(), M1_VIA)
            self.add(cell, "M1", box(xc - wid / 2, rows[n_], xc + wid / 2, q.top))
            self.via1(cell, shapes, n_, xc, rows[n_])
            self.bar(cell, shapes, n_, [xc], rows[n_])
        return Prim(cell, shapes, "diode", dict(net=net, area=w * l, perim=2 * (w + l)))

    # --------------------------------------------------------------- PNP
    def pnp(self, c, b, e, stem="PNP"):
        """Vertical PNP pnp_10p00x10p00 (PDK PCell pnp_bjt; revision-12 bandgap).

        Metal1 of the PCell: collector (p+ substrate tap) ring 0.32..13.28 um and
        base (n+ in n-well) ring 1.06..12.54 um, both 0.42 um wide, and the 10 x 10 um
        emitter plate 1.8..11.8 um. The rings enclose the emitter, so each terminal
        leaves through a Via1 on its own Metal1 (bottom side of a ring, two in the
        emitter) and a Metal2 stub down to its bar row below the cell: collector
        nearest, then base, then emitter, at x = 2.4 / 4.8 / 7.2 um (grid lines)."""
        cell = self.new_cell(stem)
        pc = self.pcell("pnp_bjt", {"Type": "pnp_10p00x10p00"})
        cell.insert(pya.DCellInstArray(pc.cell_index(), pya.DTrans()))
        m1 = self.shapes_of(pc, "M1")
        coll = max(m1, key=lambda q: q.width())
        assert abs(coll.left - 0.32) < 1e-3 and abs(coll.right - 13.28) < 1e-3, coll
        shapes = []
        bottom = pc.dbbox().bottom
        order = list(dict.fromkeys((c, b, e)))          # C and B are often one net (VSS)
        rows = dict(zip(order, self.rows_below(bottom - 0.6, len(order))))
        xs = {}
        for net, x, ys in ((c, 2.4, [0.53]), (b, 4.8, [1.27]), (e, 7.2, [2.4, 3.2])):
            for y in ys:
                self.add(cell, "M1", cbox(x, y, M1_VIA))   # Via1 enclosure (inside the 0.42 um ring)
                self.add(cell, "V1", cbox(x, y, CUT))
                self.add(cell, "M2", cbox(x, y, PAD), shapes, net)
            self.add(cell, "M2", box(x - PAD / 2, rows[net], x + PAD / 2, max(ys)), shapes, net)
            xs.setdefault(net, []).append(x)
        for net, x in xs.items():
            self.bar(cell, shapes, net, x, rows[net])
        return Prim(cell, shapes, "pnp", dict(c=c, b=b, e=e))

    # --------------------------------------------------------------- MIM
    def mim(self, side, top_net, bot_net, stem="MIM"):
        """cap_mim MIM-B (FuseTop top plate, Metal4 bottom plate, Metal5 above).

        GF180 MIM-B rules drive the wiring:
          MIMTM.10  the bottom plate may only be contacted from above (Via4);
          MIMTM.1   no other Metal4 within 1.2 um of the virtual plate
                    (FuseTop grown by 1.06 um);
          MIMTM.2/5 bottom-plate via: plate overlap >= 0.4, >= 0.4 from FuseTop.
        The bottom plate is extended 1.5 um on the left and contacted by a
        Via4 column; Metal5 strips take both plates outside the Metal4
        keep-out, where Via4 drops onto Metal4 pads: the two pins.
        """
        cell = self.new_cell(stem)
        pc = self.pcell("cap_mim", dict(l=side, w=side, mim_option="MIM-B", metal_level="M5"))
        cell.insert(pya.DCellInstArray(pc.cell_index(), pya.DTrans()))
        shapes = []
        fuse = max(self.shapes_of(pc, "FUSETOP"), key=lambda q: q.area())
        plate = max(self.shapes_of(pc, "M4"), key=lambda q: q.area())
        top_m5 = max(self.shapes_of(pc, "M5"), key=lambda q: q.area())
        # bottom-plate extension and Via4 column (left side)
        self.add(cell, "M4", box(fuse.left - 1.5, plate.bottom, plate.left + 0.01, plate.top))
        xv = fuse.left - 0.85
        ys = []
        y = fuse.bottom + 0.4
        while y + CUT <= fuse.top - 0.4 + 1e-9:
            ys.append(y + CUT / 2)
            y += 0.6
        for yv in ys:
            self.add(cell, "V4", cbox(xv, yv, CUT))
        keep = 1.06 + 1.2 + PAD / 2 + 0.1        # FuseTop to the nearest router Metal4
        y_bot = self.rows_below(fuse.bottom - keep - 0.5, 1)[0]
        self.add(cell, "M5", box(xv - 0.3, y_bot - 0.5, xv + 0.3, fuse.top - 0.2), shapes, bot_net)
        self._drop(cell, shapes, bot_net, xv, y_bot)
        # top plate: Metal5 strip up to a drop beyond the keep-out
        xc = round(((fuse.left + fuse.right) / 2) / PITCH) * PITCH
        y_top = self.rows_above(fuse.top + keep + 0.5, 1)[0]
        self.add(cell, "M5", box(xc - 0.5, top_m5.top - 0.01, xc + 0.5, y_top + 0.5), shapes, top_net)
        self._drop(cell, shapes, top_net, xc, y_top)
        g = 1.06 + 1.2 + PAD / 2 + 0.05
        obstacles = [("M4", box(fuse.left - g, fuse.bottom - g, fuse.right + g, fuse.top + g), None),
                     ("M3", box(plate.left - 1.6, plate.bottom - 0.1, plate.right + 0.1, plate.top + 0.1), None),
                     ("M5", top_m5, top_net)]
        return Prim(cell, shapes, "mim", dict(side=side), obstacles)

    def _drop(self, cell, shapes, net, x, y):
        """Metal5 pad with two Via4 cuts onto a 1.0 um Metal4 pad (the pin)."""
        self.add(cell, "M5", cbox(x, y, 1.0), shapes, net)
        for dx in (-0.3, 0.3):  # V4.2a: cut spacing
            self.add(cell, "V4", cbox(x + dx, y, CUT))
        self.add(cell, "M4", cbox(x, y, 1.0), shapes, net)
