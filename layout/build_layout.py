"""Hierarchical layout of CHAOTIC_RNG_ANALOG (GF180MCU-D), placement level.

Run inside ic-design:
    QT_QPA_PLATFORM=offscreen klayout -e -z -nc -r build_layout.py -rd pass=1
Writes passN/CHAOTIC_RNG_ANALOG.gds, passN/metrics.json and passN/*.png.

Blocks with ordinary device counts are imported and auto-placed by the
gf180_netlist_layout plugin (PDK PCells, flight-line-crossing annealing).
The two high-multiplicity structures are generated as regular arrays:
  * BIAS_REFS_V4/XMBT (m=1024, W=1 um): 128 x nfet(nf=8, w=1 um/finger)
  * BINARY_TRIM_DAC: unit slice (4 devices, = DAC_SLICE MULT=1) arrayed in a
    32 x 16 grid: 511 slices (bits 0..8 take 1,2,..,256) + DAC_FIXED_PLUS.
Pass-dependent choices are in PASSES below. No routing is drawn.
"""
import json
import math
import os
import re
import sys
import time

import pya

SALT = os.path.expanduser("~/.klayout/salt/gf180_netlist_layout/python")
sys.path.insert(0, SALT)
from gf180nl import autoplace as AP  # noqa: E402
from gf180nl import placer  # noqa: E402

HERE = "/work/chaotic_rng/layout"
COMP = "/work/chaotic_rng/netlists/digital_gf180mcu/components"
PASS = int(globals().get("pass", "1"))
OUT = f"{HERE}/pass{PASS}"
os.makedirs(OUT, exist_ok=True)

PASSES = {
    1: dict(dac_assign="sequential", floorplan="netlist_order", spacing=2.0, effort=1.0),
    2: dict(dac_assign="centroid", floorplan="optimised", spacing=2.0, effort=2.0,
            decap_array=True, decap_gap=2.0),
}
P = PASSES[PASS]
GRID = 0.005


def snap(v):
    return round(v / GRID) * GRID


ly = pya.Layout()
ly.dbu = 0.001
ly.technology_name = "gf180mcu"
metrics = dict(pass_=PASS, settings=P, blocks={})


def place_block(name, netlist, top, cell_name=None):
    t0 = time.time()
    rep = placer.import_netlist(ly, placer.ImportOptions(netlist=netlist, top=top, cell_name=cell_name or name,
                                                         spacing=P["spacing"]))
    ap = placer.autoplace(ly, rep.cell, AP.Options(spacing=P["spacing"], effort=P["effort"]),
                          hide=re.compile(r"^(VDD|VSS)$", re.I))
    bb = rep.cell.dbbox()
    metrics["blocks"][name] = dict(devices=len(rep.placed), skipped=[list(s) for s in rep.skipped],
                                   crossings=[ap.before_crossings, ap.result.crossings],
                                   flight_um=[round(ap.before_length), round(ap.result.length)],
                                   w=round(bb.width(), 2), h=round(bb.height(), 2), seconds=round(time.time() - t0, 1))
    print(f"[{name}] {ap.summary()} -> {bb.width():.1f} x {bb.height():.1f} um", flush=True)
    return rep.cell


def pcell(name, params):
    c = ly.create_cell(name, "gf180mcu_klayoutapi", dict(params, volt="3.3V", bulk="Bulk Tie"))
    if c is None:
        raise RuntimeError(f"PCell {name} {params}")
    return c


def put(parent, child, x, y, rot=0, mirror=False, prop=None):
    inst = parent.insert(pya.DCellInstArray(child.cell_index(), pya.DTrans(rot, mirror, snap(x), snap(y))))
    if prop is not None:
        inst.set_property(2, prop)
    return inst


def normalise(cell):
    """Move a cell's contents so its bbox starts at (0, 0)."""
    bb = cell.dbbox()
    cell.transform(pya.DTrans(snap(-bb.left), snap(-bb.bottom)))


# ------------------------------------------------------------ small blocks --
blocks = {}
for name in ("STRONGARM_AP", "STORAGE_BANKS", "INTEGRATION_CMFB", "UNITY_BUFFER"):
    blocks[name] = place_block(name, f"{COMP}/{name}.spice", name)

# ----------------------------------------------------- bias + XMBT array ----
src = open(f"{COMP}/BIAS_REFS_V4.spice").read()
assert "XMBT BT BT VSS VSS GF180_NMOS W={WN_UNIT} L={LMIN} MULT={1024}" in src
variant = f"{OUT}/BIAS_REFS_V4_layout.spice"
src = src.replace("XMBT BT BT VSS VSS GF180_NMOS W={WN_UNIT} L={LMIN} MULT={1024}",
                  "* XMBT drawn as a generated 128 x nf=8 array (layout only)")
decap = []
if P.get("decap_array"):
    # Reference decoupling (11 MIM segments per VRP/VCM/VRN) drawn as one
    # packed array instead of letting the shelf placer spread it out.
    for m in re.finditer(r"(?m)^(XDEC_(VRP|VCM|VRN)_\d+) \S+ \S+ \S+ c_width=(\S+) c_length=(\S+)\n", src):
        decap.append((m.group(1), m.group(2), float(m.group(3)) * 1e6, float(m.group(4)) * 1e6))
    src = re.sub(r"(?m)^XDEC_(VRP|VCM|VRN)_\d+ .*\n", "", src)
open(variant, "w").write(src)
bias_core = place_block("BIAS_REFS_V4_core", variant, "BIAS_REFS_V4", "BIAS_REFS_V4_CORE")
unit8 = pcell("nfet", dict(w=1.0, l=0.28, nf=8))
ub = unit8.dbbox()
pitch_x, pitch_y = snap(ub.width() + 1.0), snap(ub.height() + 1.0)
xmbt = ly.create_cell("XMBT_ARRAY")
for i in range(128):  # 16 columns x 8 rows of 8-finger units = 1024 fingers
    put(xmbt, unit8, (i % 16) * pitch_x - ub.left, (i // 16) * pitch_y - ub.bottom)
bias = ly.create_cell("BIAS_REFS_V4")
put(bias, bias_core, 0, 0)
cb = bias_core.dbbox()
if decap:
    # 6 x 6 slots, two columns per reference net (11 of 12 slots used each).
    side = decap[0][2]
    cap = ly.create_cell("cap_mim", "gf180mcu_klayoutapi",
                         dict(l=side, w=side, mim_option="MIM-B", metal_level="M5"))
    kb = cap.dbbox()
    gap = P["decap_gap"]
    px, py = snap(kb.width() + gap), snap(kb.height() + gap)
    arr = ly.create_cell("DECAP_ARRAY")
    for k, pin in enumerate(("VRP", "VCM", "VRN")):
        segs = [d for d in decap if d[1] == pin]
        for j, d in enumerate(segs):
            put(arr, cap, (2 * k + j % 2) * px - kb.left, (j // 2) * py - kb.bottom, prop=d[0])
    put(bias, arr, cb.right + 10.0, cb.bottom)
    ab = arr.dbbox()
    metrics["blocks"]["DECAP_ARRAY"] = dict(segments=len(decap), w=round(ab.width(), 2), h=round(ab.height(), 2))
    put(bias, xmbt, cb.left, cb.bottom - xmbt.dbbox().height() - 10.0)
else:
    put(bias, xmbt, cb.right + 6.0, cb.bottom)
normalise(bias)
blocks["BIAS_REFS_V4"] = bias
xb = xmbt.dbbox()
metrics["blocks"]["XMBT_ARRAY"] = dict(units=1024, cells=128, w=round(xb.width(), 2), h=round(xb.height(), 2))

# --------------------------------------------------------------- DAC array --
dac_unit = place_block("DAC_UNIT", f"{COMP}/DAC_SLICE.spice", "DAC_SLICE", "DAC_UNIT")
dac_fix = place_block("DAC_FIXED", f"{COMP}/DAC_FIXED_PLUS.spice", "DAC_FIXED_PLUS", "DAC_FIXED")
normalise(dac_unit)
normalise(dac_fix)
cw = snap(max(dac_unit.dbbox().width(), dac_fix.dbbox().width()) + 1.0)
ch = snap(max(dac_unit.dbbox().height(), dac_fix.dbbox().height()) + 1.0)
COLS, ROWS = 32, 16
slots = [(c, r) for r in range(ROWS) for c in range(COLS)]
cx, cy = (COLS - 1) / 2, (ROWS - 1) / 2
units = {b: 1 << b for b in range(9)}  # 511 slices


def assign_sequential():
    out, k = {}, 0
    for b in range(9):
        for _ in range(units[b]):
            out[slots[k]] = b
            k += 1
    out[slots[k]] = "FIX"
    return out


def assign_centroid():
    """Point-symmetric pairs, dealt across bits in proportion to their size so
    every bit spans the whole array: each bit k>=1 has its centroid exactly
    at the array centre; bit 0 and the fixed cell share the innermost pair."""
    pairs, seen = [], set()
    for p in sorted(slots, key=lambda s: ((s[0] - cx) ** 2 + (s[1] - cy) ** 2, s)):
        q = (COLS - 1 - p[0], ROWS - 1 - p[1])
        if p in seen:
            continue
        seen.update((p, q))
        pairs.append((p, q))
    out = {}
    (a, b0) = pairs[0]
    out[a], out[b0] = 0, "FIX"
    need = {b: units[b] // 2 for b in range(1, 9)}  # pairs per bit
    got = {b: 0 for b in need}
    for i, (p, q) in enumerate(pairs[1:], 1):
        # largest remaining deficit relative to the ideal share at this point
        b = max(need, key=lambda k: (need[k] * i / 255 - got[k]) if got[k] < need[k] else -1e9)
        got[b] += 1
        out[p] = out[q] = b
    assert all(got[b] == need[b] for b in need)
    return out


assign = assign_sequential() if P["dac_assign"] == "sequential" else assign_centroid()
dac = ly.create_cell("BINARY_TRIM_DAC")
for (c, r), b in assign.items():
    put(dac, dac_fix if b == "FIX" else dac_unit, c * cw, r * ch, prop=str(b))
blocks["BINARY_TRIM_DAC"] = dac
cent = {}
for b in range(9):
    pts = [(c, r) for (c, r), v in assign.items() if v == b]
    mx = sum(p[0] for p in pts) / len(pts) - cx
    my = sum(p[1] for p in pts) / len(pts) - cy
    rms = math.sqrt(sum((p[0] - cx) ** 2 + (p[1] - cy) ** 2 for p in pts) / len(pts))
    cent[b] = dict(units=len(pts), centroid_offset_pitch=round(math.hypot(mx, my), 3), rms_radius_pitch=round(rms, 2))
db = dac.dbbox()
metrics["blocks"]["BINARY_TRIM_DAC"] = dict(grid=[COLS, ROWS], unit_cell=[cw, ch], w=round(db.width(), 2),
                                           h=round(db.height(), 2), bits=cent)

# --------------------------------------------------------------- top level --
top_src = open(f"{COMP}/CHAOTIC_RNG_ANALOG.spice").read()


def subckt_pins(text):
    pins = {}
    for m in re.finditer(r"(?im)^\.subckt\s+(\S+)\s+([^\n]*(?:\n\+[^\n]*)*)", text):
        toks = m.group(2).replace("\n+", " ").split()
        pins[m.group(1).upper()] = [t for t in toks if "=" not in t and t.lower() != "params:"]
    return pins


pins = subckt_pins(top_src)
body = top_src[top_src.upper().index(".SUBCKT CHAOTIC_RNG_ANALOG"):]
body = body[:body.upper().index(".ENDS")]
insts = {}
for line in re.sub(r"\n\+", " ", body).splitlines()[1:]:
    t = line.split()
    if t and t[0].upper().startswith("X"):
        insts[t[0]] = (t[-1].upper(), t[1:-1])
nets = {}
for iname, (sub, conn) in insts.items():
    for pin, net in zip(pins[sub], conn):
        if net.upper() not in ("VDD", "VSS"):
            nets.setdefault(net, set()).add(iname)
WEIGHT = {n: 3.0 for n in ("H_P", "H_N", "HS_P", "HS_N", "LP", "LN", "D_P", "D_N", "W_P", "W_N")}
size = {i: (blocks[s].dbbox().width(), blocks[s].dbbox().height()) for i, (s, _) in insts.items()}


def hpwl(pos):
    tot = 0.0
    for n, members in nets.items():
        if len(members) < 2:
            continue
        xs = [pos[i][0] + size[i][0] / 2 for i in members]
        ys = [pos[i][1] + size[i][1] / 2 for i in members]
        tot += WEIGHT.get(n, 1.0) * ((max(xs) - min(xs)) + (max(ys) - min(ys)))
    return tot


def shelf(order, width, gap=15.0):
    pos, x, y, row_h = {}, 0.0, 0.0, 0.0
    for i in order:
        w, h = size[i]
        if x > 0 and x + w > width:
            x, y, row_h = 0.0, y + row_h + gap, 0.0
        pos[i] = (x, y)
        x += w + gap
        row_h = max(row_h, h)
    W = max(pos[i][0] + size[i][0] for i in order)
    H = max(pos[i][1] + size[i][1] for i in order)
    return pos, W, H


order = list(insts)
if P["floorplan"] == "netlist_order":
    total = sum(w * h for w, h in size.values())
    pos, W, H = shelf(order, 1.6 * math.sqrt(total))
else:
    import itertools, random
    total = sum(w * h for w, h in size.values())
    best = None
    rnd = random.Random(1)
    cands = list(itertools.permutations(order))
    rnd.shuffle(cands)
    for perm in cands[:20000]:
        for wf in (1.2, 1.6, 2.2):
            p, W_, H_ = shelf(perm, wf * math.sqrt(total))
            cost = hpwl(p) + 0.5 * (W_ + H_) + 2.0 * max(W_ / H_, H_ / W_)
            if best is None or cost < best[0]:
                best = (cost, p, W_, H_)
    _, pos, W, H = best
top = ly.create_cell("CHAOTIC_RNG_ANALOG")
for i, (sub, _) in insts.items():
    inst = put(top, blocks[sub], pos[i][0] - blocks[sub].dbbox().left, pos[i][1] - blocks[sub].dbbox().bottom)
    inst.set_property(1, i)
tb = top.dbbox()


def count_units(cell, mult=1):
    n = 0
    for inst in cell.each_inst():
        c = inst.cell
        k = inst.size() * mult
        if c.is_pcell_variant() or c.is_library_cell():
            name = c.basic_name() if hasattr(c, "basic_name") else c.name
            nf = int(c.pcell_parameters_by_name().get("nf", 1)) if c.is_pcell_variant() else 1
            if name in ("nfet", "pfet"):
                n += k * nf
            else:
                n += k
        else:
            n += count_units(c, k)
    return n


metrics.update(top=dict(w=round(tb.width(), 1), h=round(tb.height(), 1), area_um2=round(tb.width() * tb.height()),
                        block_area_um2=round(sum(w * h for w, h in size.values())),
                        hpwl_weighted_um=round(hpwl(pos), 1), placement={i: [round(v, 1) for v in pos[i]] for i in pos},
                        units_placed=count_units(top), units_netlist=3259))
print("top:", metrics["top"]["w"], "x", metrics["top"]["h"], "um, HPWL", metrics["top"]["hpwl_weighted_um"],
      "units", metrics["top"]["units_placed"], flush=True)
ly.write(f"{OUT}/CHAOTIC_RNG_ANALOG.gds")
json.dump(metrics, open(f"{OUT}/metrics.json", "w"), indent=1)

# ---------------------------------------------------------------- images ----
try:
    lyp = os.path.join(os.environ["PDK_ROOT"], os.environ["PDK"], "libs.tech/klayout/tech/gf180mcu.lyp")
    view = pya.LayoutView()
    view.load_layout(f"{OUT}/CHAOTIC_RNG_ANALOG.gds")
    view.load_layer_props(lyp)
    view.max_hier()
    for cname, fname in (("CHAOTIC_RNG_ANALOG", "top"), ("BINARY_TRIM_DAC", "dac"), ("STRONGARM_AP", "latch")):
        cv = view.active_cellview()
        cv.cell = cv.layout().cell(cname)
        view.zoom_fit()
        view.save_image(f"{OUT}/{fname}.png", 1600, 1000)
except Exception as exc:  # images are a convenience
    print("image export skipped:", exc)
print("wrote", OUT)
