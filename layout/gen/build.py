"""Build CHAOTIC_RNG_ANALOG (or one block) as routed GDS + LVS reference.

Run inside ic-design (KLayout with the gf180mcu PDK PCells):
  QT_QPA_PLATFORM=offscreen klayout -e -z -nc -r build.py -rd target=TOP
  ... -rd target=XBANK        (one block with its external nets on pads)
Outputs in out/: <target>.gds, <target>.spice (LVS reference), <target>.json.
"""
from __future__ import annotations
import json
import math
import sys
import time

sys.path.insert(0, "/work/chaotic_rng/layout/gen")
import pya  # noqa: E402

import blocks  # noqa: E402
import netlist  # noqa: E402
import prim  # noqa: E402
import router  # noqa: E402
from place import Block  # noqa: E402
from prim import PITCH  # noqa: E402

NETLIST = "/work/chaotic_rng/netlists/digital_gf180mcu/chaotic_rng_analog.spice"
MANIFEST = "/work/chaotic_rng/netlists/digital_gf180mcu/analog_manifest.json"
# Pins with an edge pad: the 72 controls, the latch outputs and the observation
# nodes the hard macro brings out (scripts/build_system_macro.py OBSERVE). The
# other subcircuit ports are internal nodes (banks, latch and integrator
# nodes): they are labelled on their own wiring (Metal2 label) for extraction
# and LVS but not routed to the edge. Routing them to pads added 10-90 um
# stubs beside control lines (PEX: up to 3.9 fF into a 0.6 pF bank, a
# 26 fF LP/LN imbalance) for pins the hard macro leaves open.
OBSERVE = ("VRP", "VCM", "VRN", "BN", "BP", "BT", "VREF_EXT", "VBG")   # revision 12: + VREF_EXT, VBG
OUT = "/work/chaotic_rng/layout/gen/out"
TOP = "CHAOTIC_RNG_ANALOG"
target = globals().get("target", "TOP")
MARGIN = 16.0     # um from the outermost device to the signal pins (rings in between)
RING = dict(VSS=(4.0, 3.0), VDD=(9.0, 3.0))   # supply ring: (inner offset from core, width), um, Metal5
TAP_STEP = 20     # grid pitches between ring taps (Via4 + Metal4 pad = router terminal)
PAD_SIDE = 1.2    # pin pad (M3)
PAD_STEP = 3      # grid pitches between pads

# Top floorplan in grid units (block bbox bottom-left), filled by plan().
FLOORPLAN = None
# Substrate guard ring: a p+ tap ring under the VSS ring (diffusion and Metal1
# only, so it costs no routing tracks), tied up to the VSS ring by via stacks
# at every ring tap and along the Metal4 sides. It collects substrate current
# injected by the neighbouring digital logic before it reaches the core.
GUARD_NET = "VSS"
GUARD_W = 1.0       # diffusion / Metal1 strip width, um
GUARD_PP = 0.3      # p+ implant beyond the diffusion
CONT_STEP = 0.8     # contact pitch along the strip (half a pitch off the via stacks)


def guard_ring(top, B, R, net, xs, ylo, yhi, xlo, xhi):
    """p+ tap ring on the grid lines ylo/yhi (horizontal sides) and xlo/xhi
    (vertical sides). Stacks Via1-Via3 under each Metal4 ring tap (x in xs on
    the horizontal sides; the Metal4 pad and Via4 to the Metal5 side exist) and
    under the Metal4 vertical sides every TAP_STEP pitches. The stacks' Metal2
    and Metal3 pads are terminals of the ring's group, so routes avoid them."""
    h = GUARD_W / 2
    strips = [(xlo - h, ylo - h, xhi + h, ylo + h), (xlo - h, yhi - h, xhi + h, yhi + h),
              (xlo - h, ylo - h, xlo + h, yhi + h), (xhi - h, ylo - h, xhi + h, yhi + h)]
    for q in strips:
        top.shapes(B.idx["COMP"]).insert(prim.box(*q))
        top.shapes(B.idx["M1"]).insert(prim.box(*q))
        top.shapes(B.idx["PPLUS"]).insert(prim.box(q[0] - GUARD_PP, q[1] - GUARD_PP, q[2] + GUARD_PP, q[3] + GUARD_PP))
    # one row of contacts per side, half a pitch off the grid (none at the
    # corners: the first contact of each side is already 0.4 um from them)
    pts = set()
    n = int(round((xhi - xlo) / CONT_STEP))
    for k in range(n):
        x = xlo + (k + 0.5) * CONT_STEP
        pts |= {(x, ylo), (x, yhi)}
    n = int(round((yhi - ylo) / CONT_STEP))
    for k in range(n):
        y = ylo + (k + 0.5) * CONT_STEP
        pts |= {(xlo, y), (xhi, y)}
    for x, y in sorted(pts):
        top.shapes(B.idx["CONT"]).insert(prim.cbox(x, y, prim.CONT))
    # via stacks
    stacks = [(x, ylo) for x in xs] + [(x, yhi) for x in xs]
    ys = [round(v / PITCH) * PITCH for v in
          [ylo + k * TAP_STEP * PITCH for k in range(1, int((yhi - ylo) / (TAP_STEP * PITCH)))]]
    stacks += [(xlo, y) for y in ys] + [(xhi, y) for y in ys]
    for x, y in stacks:
        for cut in ("V1", "V2", "V3"):
            top.shapes(B.idx[cut]).insert(prim.cbox(x, y, prim.CUT))
        for layer in ("M2", "M3"):
            top.shapes(B.idx[layer]).insert(prim.cbox(x, y, prim.PAD))
            R.add_shape(layer, (x - prim.PAD / 2, y - prim.PAD / 2, x + prim.PAD / 2, y + prim.PAD / 2), net, pin=True)
    return len(stacks)


def build_blocks(B, devs, names):
    C = blocks.Ctx(B, devs)
    out = {}
    for name in names:
        out[name] = blocks.RECIPES[name](C)
    return out, C


def plan(bl):
    """Top row: DAC | latch over the two buffers | bank over the integrator.
    Bias block along the bottom. Returns bbox bottom-left per block (um)."""
    pos = {}
    def size(n):
        b = bl[n].bbox(); return b.width(), b.height()
    gap = 10.0
    w_dac, h_dac = size("XDAC")
    x = w_dac + gap
    # revision 12: the calibration switches (XCALZ) sit between the two buffers, symmetric
    w_bufs = size("XBUFP")[0] + gap + size("XCALZ")[0] + gap + size("XBUFN")[0]
    h_bufs = max(size("XBUFP")[1], size("XBUFN")[1])
    pos["XBUFP"] = (x, 0.0)
    pos["XCALZ"] = (x + size("XBUFP")[0] + gap, 0.0)
    pos["XBUFN"] = (x + size("XBUFP")[0] + gap + size("XCALZ")[0] + gap, 0.0)
    pos["XLATCH"] = (x + (w_bufs - size("XLATCH")[0]) / 2, h_bufs + gap)
    x += max(w_bufs, size("XLATCH")[0]) + gap
    pos["XINT"] = (x, 0.0)
    pos["XBANK"] = (x, size("XINT")[1] + gap)
    pos["XTMR"] = (x + max(size("XINT")[0], size("XBANK")[0]) + gap, 0.0)
    # revision 13: the peak trim above the timer and the bandgap column (its outputs go to W_P/W_N
    # at the integrator, left of the timer), within the top row's height
    pos["XPTRIM"] = (pos["XTMR"][0], size("XTMR")[1] + gap)
    pos["XDAC"] = (0.0, 0.0)
    pos["XBIAS"] = (0.0, -size("XBIAS")[1] - gap)
    # revision 12: the bandgap / V/R column of XBIAS, right of the timer, from the bias row up
    pos["XBIAS_BG"] = (pos["XTMR"][0] + size("XTMR")[0] + gap, pos["XBIAS"][1])
    return pos


def main():
    t0 = time.time()
    pins, devlist = netlist.flatten(NETLIST)
    devs = {d["name"]: d for d in devlist}
    ly = pya.Layout(); ly.dbu = 0.001; ly.technology_name = "gf180mcu"
    B = prim.Builder(ly)
    # a block's extra columns (recipes named <block>_<part>, e.g. XBIAS_BG) come with it
    names = list(blocks.RECIPES) if target == "TOP" else [target] + [r for r in blocks.RECIPES
                                                                    if r.startswith(target + "_")]
    bl, C = build_blocks(B, devs, names)
    mine = [d for d in devlist if d["block"] in names]   # XBIAS_BG devices belong to block XBIAS
    used = set(C.used)
    missing = [d["name"] for d in mine if d["name"] not in used]
    dup = sorted({u for u in C.used if C.used.count(u) > 1})
    if missing or dup:
        raise RuntimeError(f"recipe coverage: missing {missing[:10]} duplicate {dup[:10]}")
    # ---------------------------------------------------------- assemble
    cellname = TOP if target == "TOP" else target
    top = ly.create_cell(cellname)
    placed = []   # (Prim, DTrans)
    owner = []    # block name of each placed primitive
    wells = []
    if target == "TOP":
        pos = plan(bl)
    else:                                   # block-level: the block, its extra columns to the right
        pos, x = {}, 0.0
        for n in names:
            pos[n] = (x, 0.0)
            x += bl[n].bbox().width() + 10.0
    for n, blk in bl.items():
        bb = blk.bbox()
        ox = math.ceil((pos[n][0] - bb.left) / PITCH - 1e-9)
        oy = math.ceil((pos[n][1] - bb.bottom) / PITCH - 1e-9)
        for p, ix, iy, m in blk.items:
            t = Block.trans(ix + ox, iy + oy, m)
            top.insert(pya.DCellInstArray(p.cell.cell_index(), t))
            placed.append((p, t))
            owner.append(n)
        for w in blk.wells:
            wells.append(w.moved(ox * PITCH, oy * PITCH))
    for w in wells:
        top.shapes(B.idx["NWELL"]).insert(w)
    core = top.dbbox()
    # ------------------------------------------------------------ ports
    all_nets = {}
    for d in devlist:
        for t, net in d["nets"].items():
            all_nets.setdefault(net, set()).add(d["block"])
    supplies = ("VDD", "VSS") if target == "TOP" else ()
    if target == "TOP":
        ports = [q for q in pins if q not in supplies]   # supplies are the rings
        padded = set(json.load(open(MANIFEST))["control_bus"].values()) | {"LATCH_P", "LATCH_N"} | set(OBSERVE)
        probes = [q for q in ports if q not in padded]
    else:
        ports = sorted(n for n in {net for d in mine for net in d["nets"].values()}
                       if n in pins or len(all_nets[n] - {target}) > 0)
        probes = []
    # centroid of each port net's pins -> nearest side, then spread along it
    cent = {}
    for p, t in placed:
        for layer, b, net in p.shapes:
            if net in ports:
                c = b.transformed(t).center()
                cent.setdefault(net, []).append((c.x, c.y))
    x0, y0 = core.left - MARGIN, core.bottom - MARGIN
    x1, y1 = core.right + MARGIN, core.top + MARGIN
    sides = {"top": [], "bottom": [], "left": [], "right": []}
    for net in (q for q in ports if q not in probes):
        pts = cent.get(net) or [((x0 + x1) / 2, (y0 + y1) / 2)]
        cx = sum(a for a, _ in pts) / len(pts); cy = sum(b for _, b in pts) / len(pts)
        d = {"top": y1 - cy, "bottom": cy - y0, "left": cx - x0, "right": x1 - cx}
        side = min(d, key=d.get)
        sides[side].append((cx if side in ("top", "bottom") else cy, net))
    pad_at = {}
    for side, lst in sides.items():
        lst.sort()
        lo = (x0 if side in ("top", "bottom") else y0) + 2.0
        hi = (x1 if side in ("top", "bottom") else y1) - 2.0
        slots = math.floor((hi - lo) / (PAD_STEP * PITCH)) + 1
        if len(lst) > slots:
            raise RuntimeError(f"{len(lst)} pads on {side}, room for {slots}")
        used_slots = set()
        for want, net in lst:
            k = min(max(0, round((want - lo) / (PAD_STEP * PITCH))), slots - 1)
            while k in used_slots:
                k += 1
                if k >= slots:
                    k = 0
            used_slots.add(k)
            u = round((lo + k * PAD_STEP * PITCH) / PITCH) * PITCH
            if side == "top": pad_at[net] = (u, round(y1 / PITCH) * PITCH)
            elif side == "bottom": pad_at[net] = (u, round(y0 / PITCH) * PITCH)
            elif side == "left": pad_at[net] = (round(x0 / PITCH) * PITCH, u)
            else: pad_at[net] = (round(x1 / PITCH) * PITCH, u)
    # ------------------------------------------------------------ route
    R = router.Router(x0 - 4, y0 - 4, x1 + 4, y1 + 4)
    # Coupling control (post-layout extraction): routed wires of switching nets
    # keep one free track from the high-impedance analogue nodes.
    all_names = {n for d in devlist for n in d["nets"].values()}
    controls = set(json.load(open(MANIFEST))["control_bus"].values())
    aggressor = (controls | {"LATCH_P", "LATCH_N", "PHI_UG", "PHI_UG_B", "ACT_UG", "ACT_UG_B", "XTMR/STOP_B"}) & all_names
    sensitive = ({"B0P", "B0N", "B1P", "B1N", "HS_P", "HS_N", "W_P", "W_N", "D_P", "D_N", "H_P", "H_N",
                  "LP", "LN", "B_CM", "VCM", "VRP", "VRN", "BN", "BP", "BT", "XTMR/RAMP", "VBG", "VREF_EXT",
                  "XPTRIM/NPT", "XPTRIM/NR"} |   # revision 13: the peak-trim unit bias
                 {n for n in all_names if n.startswith("XLATCH/")} |
                 # revision 12: the bandgap and V/R nodes (the fine-trim nodes of the ramp path
                 # are not listed: like the rest of R_TMR they are low impedance next to RAMP)
                 {f"XBIAS/{x}" for x in ("VA", "VB", "VC", "VD", "PG", "OBG", "NBS", "VSEL", "X", "OVR",
                                         "XA1/NL", "XA1/NT", "XA2/NL", "XA2/NT")}) & all_names
    R.set_classes(sensitive, aggressor)
    # revision 12: the latch tail nodes swing at every comparison and fold; their wires keep a
    # free track from the latch inputs and vice versa (PEX: 1.6 fF TB-H_N where the steering
    # rows brought them together moved the coarse decision by about -6 mV)
    R.keep_apart([(t, h) for t in ("XLATCH/TA", "XLATCH/TB") for h in ("H_P", "H_N", "HS_P", "HS_N")
                  if t in all_names and h in all_names])
    # Keep-out: switching lines without a terminal in the latch's input,
    # regeneration, precharge and transmission-gate rows may not route over
    # them. Crossing there, the tail enables (A on the left, B on the right)
    # kicked OP/ON unequally at each decision (PEX: about 20 mV of coarse offset).
    core_nets = {"XLATCH/OP", "XLATCH/ON", "H_P", "H_N", "D_P", "D_N"}
    zone = [(p, t) for (p, t), o in zip(placed, owner)
            if o == "XLATCH" and p.kind in ("nmos", "pmos") and core_nets & {n_ for _, _, n_ in p.shapes}]
    if zone:
        boxes = [p.bbox.transformed(t) for p, t in zone]
        zb = (min(b.left for b in boxes), min(b.bottom for b in boxes), max(b.right for b in boxes), max(b.top for b in boxes))
        R.add_keepout(zb, {n_ for p, _ in zone for _, _, n_ in p.shapes if n_})
    # Supply rings: horizontal sides on Metal5, vertical sides on Metal4 (Via4
    # arrays at the corners), so each ring can leave the macro on a Metal5 stub
    # that crosses the other ring's Metal4 side. The Metal4 sides are router
    # terminals; the Metal5 sides get Via4 taps onto Metal4 pads at grid nodes.
    # All shapes of a ring form one terminal group.
    ring_shapes = []   # (net, layer, (x0, y0, x1, y1))
    edge_l, edge_r = x0 - PAD_SIDE / 2, x1 + PAD_SIDE / 2
    for net in supplies:
        off, w = RING[net]
        a0, b0 = core.left - off - w, core.bottom - off - w
        a1, b1 = core.right + off + w, core.top + off + w
        hbars = [(a0, b0, a1, b0 + w), (a0, b1 - w, a1, b1)]
        vbars = [(a0, b0, a0 + w, b1), (a1 - w, b0, a1, b1)]
        ring_shapes += [(net, "M5", q) for q in hbars] + [(net, "M4", q) for q in vbars]
        start = len(R.pins.get(net, []))
        for q in vbars:
            R.add_shape("M4", q, net, pin=True)
        for cx in (a0 + w / 2, a1 - w / 2):            # corner via arrays
            for cy in (b0 + w / 2, b1 - w / 2):
                for i in (-1, 0, 1):
                    for j in (-1, 0, 1):
                        top.shapes(B.idx["V4"]).insert(prim.cbox(cx + 0.62 * i, cy + 0.62 * j, prim.CUT))
        xs = [round(v / PITCH) * PITCH for v in
              [core.left + k * TAP_STEP * PITCH for k in range(int(core.width() / (TAP_STEP * PITCH)) + 1)]]
        mid = off + w / 2
        ylo, yhi = round((core.bottom - mid) / PITCH) * PITCH, round((core.top + mid) / PITCH) * PITCH
        for x, y in [(x, ylo) for x in xs] + [(x, yhi) for x in xs]:
            R.add_shape("M4", (x - 0.5, y - 0.5, x + 0.5, y + 0.5), net, pin=True)
            for dx in (-0.3, 0.3):
                top.shapes(B.idx["V4"]).insert(prim.cbox(x + dx, y, prim.CUT))
            top.shapes(B.idx["M4"]).insert(prim.cbox(x, y, 1.0))
        if net == GUARD_NET:
            guard_ring(top, B, R, net, xs, ylo, yhi,
                       round((a0 + w / 2) / PITCH) * PITCH, round((a1 - w / 2) / PITCH) * PITCH)
        groups = R.pins[net][start:]
        R.pins[net] = R.pins[net][:start] + [set().union(*groups)]
        # Metal5 stubs to the left and right macro edges (Via4 onto the Metal4 side)
        k = list(supplies).index(net)
        for frac in (0.3, 0.7):
            ys = round((core.bottom + core.height() * frac + (k * 2 - 1) * 4.0) / PITCH) * PITCH
            for x_in, x_out in ((a0, edge_l), (a1, edge_r)):
                lo, hi = sorted((x_in + (w if x_in == a0 else -w), x_out))
                ring_shapes.append((net, "M5", (lo, ys - w / 2, hi, ys + w / 2)))
                xv = x_in + w / 2 if x_in == a0 else x_in - w / 2
                for i in (-1, 0, 1):
                    for j in (-1, 0, 1):
                        top.shapes(B.idx["V4"]).insert(prim.cbox(xv + 0.62 * i, ys + 0.62 * j, prim.CUT))
                ring_shapes.append((net, "M5", (xv - w / 2, ys - w / 2, xv + w / 2, ys + w / 2)))
    for net, layer, (a, b_, c, d) in ring_shapes:
        top.shapes(B.idx[layer]).insert(prim.box(a, b_, c, d))
    for net in supplies:
        off, w = RING[net]
        top.shapes(B.idx["M5_LBL"]).insert(pya.DText(net, (core.left + core.right) / 2, core.bottom - off - w / 2))
    for p, t in placed:
        for layer, b, net in p.shapes:
            q = b.transformed(t)
            R.add_shape(layer, (q.left, q.bottom, q.right, q.top), net, pin=True)
        for layer, b, net in p.obstacles:
            q = b.transformed(t)
            R.add_shape(layer, (q.left, q.bottom, q.right, q.top), net, pin=False)
    for net, (x, y) in pad_at.items():
        h = PAD_SIDE / 2
        for layer in ("M3",):
            R.add_shape(layer, (x - h, y - h, x + h, y + h), net, pin=True)
    nets = sorted(R.pins, key=lambda n: (n in ("VDD", "VSS"), len(R.pins[n])))
    failed = []
    for net in nets:
        try:
            R.route_net(net)
        except router.RouteError as e:
            failed.append(str(e))
    for net in R.paths:
        for layer, (a, b_, c, d) in R.geometry(net):
            top.shapes(B.idx[layer]).insert(prim.box(a, b_, c, d))
    for net, (x, y) in pad_at.items():
        h = PAD_SIDE / 2
        top.shapes(B.idx["M3"]).insert(prim.box(x - h, y - h, x + h, y + h))
        top.shapes(B.idx["M3_LBL"]).insert(pya.DText(net, x, y))
    # internal nodes: a Metal2 label on one of the net's own terminal bars.
    # -rd diag_labels=1 also labels the internal sensitive nets ('/' -> '_')
    # for extraction diagnostics only; that GDS goes to out/<cell>_diag.gds.
    diag = bool(int(globals().get("diag_labels", 0)))
    for net in probes + (sorted(n for n in all_names if "/" in n) if diag else []):
        bars = [b.transformed(t) for p, t in placed for layer, b, n in p.shapes if n == net and layer == "M2"]
        if not bars:
            raise RuntimeError(f"no Metal2 terminal for internal node {net}")
        c = min(bars, key=lambda q: (q.center().y, q.center().x)).center()
        top.shapes(B.idx["M2_LBL"]).insert(pya.DText(net.replace("/", "_"), c.x, c.y))
    if diag:
        ly.write(f"{OUT}/{cellname}_diag.gds")
        print(json.dumps(dict(diag=f"{OUT}/{cellname}_diag.gds")))
        return
    ly.write(f"{OUT}/{cellname}.gds")
    # ----------------------------------------------------- LVS reference
    lines = [f"* LVS reference for {cellname}: flattened from {NETLIST}",
             "* plus layout-only dummy MIM capacitors tied to VSS (no electrical effect)",
             "* and antenna diodes (diode_nd2ps, cathode on the control net, anode VSS).",
             f".subckt {cellname} " + " ".join(list(ports) + list(supplies))]   # supplies last (ring pins)
    for k, d in enumerate(mine):
        nm = d["name"].replace("/", "_")
        if d["kind"] in ("nmos", "pmos"):
            model = "nfet_03v3" if d["kind"] == "nmos" else "pfet_03v3"
            n_ = d["nets"]
            lines.append(f"M{nm} {n_['d']} {n_['g']} {n_['s']} {n_['b']} {model} "
                         f"w={d['w'] * 1e6:.4f}u l={d['l'] * 1e6:.4f}u m={d['m']}")
        elif d["kind"] == "res":
            n_ = d["nets"]
            lines.append(f"R{nm} {n_['a']} {n_['b']} {n_['sub']} ppolyf_u_1k l={d['l'] * 1e6:.4f}u w={d['w'] * 1e6:.4f}u")
        elif d["kind"] == "pnp":
            n_ = d["nets"]
            lines.append(f"Q{nm} {n_['c']} {n_['b']} {n_['e']} pnp_10p00x10p00 m=1")
        else:
            n_ = d["nets"]
            lines.append(f"C{nm} {n_['top']} {n_['bot']} cap_mim_2f0fF w={d['w'] * 1e6:.4f}u l={d['l'] * 1e6:.4f}u")
    for dd in C.diodes:  # layout antenna diodes (reverse biased to VSS)
        lines.append(f"D{dd['name']} VSS {dd['net']} diode_nd2ps_03v3 AREA={dd['area']:.4f}p PJ={dd['perim']:.4f}u")
    for dm in C.dummies:
        lines.append(f"C{dm['name']} VSS VSS cap_mim_2f0fF w={dm['w']:.4f}u l={dm['w']:.4f}u")
    lines.append(f".ends {cellname}")
    with open(f"{OUT}/{cellname}.spice", "w") as f:
        f.write("\n".join(lines) + "\n")
    bb = top.dbbox()
    rep = dict(target=cellname, bbox_um=[round(bb.width(), 2), round(bb.height(), 2)],
               area_um2=round(bb.width() * bb.height()), devices=len(mine), prims=len(placed),
               dummies=len(C.dummies), nets_routed=len(R.paths), failed=failed,
               blocks={n: [round(b.bbox().width(), 1), round(b.bbox().height(), 1)] for n, b in bl.items()},
               supply_shapes=[[n_, layer, [round(v, 3) for v in q]] for n_, layer, q in ring_shapes]
               if target == "TOP" else [], origin_um=[round(top.dbbox().left, 3), round(top.dbbox().bottom, 3)],
               seconds=round(time.time() - t0, 1))
    with open(f"{OUT}/{cellname}.json", "w") as f:
        json.dump(rep, f, indent=1)
    print(json.dumps(rep))


main()
