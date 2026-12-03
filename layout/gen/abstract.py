"""Hard-macro abstracts for CHAOTIC_RNG_ANALOG: normalised GDS, LEF, Liberty.

Run inside ic-design after build.py (target=TOP):
  klayout -b -r /work/chaotic_rng/layout/gen/abstract.py
Reads  gen/out/CHAOTIC_RNG_ANALOG.gds and the netlist manifest.
Writes layout/pass4/CHAOTIC_RNG_ANALOG.{gds,lef,lib}:
  gds  translated so the bounding box starts at (0, 0), plus PR_bndry (0/0)
       and an ISOSUB (23/5) LVS marker over the whole macro;
  lef  CLASS BLOCK; signal pins = the Metal3 edge pads (controls INPUT,
       LATCH_P/N OUTPUT, the rest INOUT/ANALOG); VDD/VSS = the rings (Metal5
       horizontal sides, Metal4 vertical sides) and their Metal5 stubs on the
       left and right edges (USE POWER/GROUND); OBS over the whole macro on
       Metal1/2/4/5 and on Metal3 everywhere except the signal pads;
  lib  timing-free black box (pin directions and an estimated capacitance),
       for synthesis and STA, which treat LATCH_P/N as asynchronous.
"""
import json

import pya

ROOT = "/work/chaotic_rng"
SRC = f"{ROOT}/layout/gen/out/CHAOTIC_RNG_ANALOG.gds"
OUT = f"{ROOT}/layout/pass4/CHAOTIC_RNG_ANALOG"
MANIFEST = f"{ROOT}/netlists/digital_gf180mcu/analog_manifest.json"
TOP = "CHAOTIC_RNG_ANALOG"
PAD = 1.2           # signal pad side (build.py PAD_SIDE)
L = dict(M1=(34, 0), M2=(36, 0), M3=(42, 0), M4=(46, 0), M5=(81, 0), M3_LBL=(42, 10), M5_LBL=(81, 10),
         BND=(0, 0), ISOSUB=(23, 5))

ly = pya.Layout()
ly.read(SRC)
top = ly.cell(TOP)
bb = top.dbbox()
top.transform(pya.DTrans(-bb.left, -bb.bottom))
W, H = round(bb.width(), 3), round(bb.height(), 3)
li = {k: ly.layer(*v) for k, v in L.items()}
top.shapes(li["BND"]).insert(pya.DBox(0, 0, W, H))
# ISOSUB (23/5) is an LVS-only marker (no DRC rule or mask uses it): the
# p-substrate and taps under it extract as their own net instead of the global
# SUB. In a chip, the macro's VSS (VSSA there) is then distinct from the
# digital VSS, whose taps lie outside; physically the two remain joined
# through the shared substrate.
top.shapes(li["ISOSUB"]).insert(pya.DBox(0, 0, W, H))
ly.write(f"{OUT}.gds")

man = json.load(open(MANIFEST))
controls = set(man["control_bus"].values())
outputs = {"LATCH_P", "LATCH_N"}

# signal pins: Metal3 labels at the pad centres
pins = {}
for s in top.shapes(li["M3_LBL"]).each():
    if s.is_text():
        t = s.dtext
        pins[t.string] = pya.DBox(t.x - PAD / 2, t.y - PAD / 2, t.x + PAD / 2, t.y + PAD / 2)
# pads short of the boundary (the right side sits 0.26 um in: the bounding box
# there is set by other layers) are extended to it on Metal3, GDS and LEF alike,
# so every pin is reachable from outside the edge. The strip must be empty.
m3_all = pya.Region(top.begin_shapes_rec(li["M3"]))
for name, b in pins.items():
    side, gap = min((("L", b.left), ("R", W - b.right), ("B", b.bottom), ("T", H - b.top)), key=lambda s: s[1])
    if gap <= 0.0005:
        continue
    assert gap < 2.0, (name, side, gap)
    ext = {"L": pya.DBox(0, b.bottom, b.left, b.top), "R": pya.DBox(b.right, b.bottom, W, b.top),
           "B": pya.DBox(b.left, 0, b.right, b.bottom), "T": pya.DBox(b.left, b.top, b.right, H)}[side]
    strip = pya.Region(pya.Box(ext.to_itype(ly.dbu)))
    # Metal3 touching the pad is the pad's own net (its route may leave towards the edge)
    others = m3_all.not_interacting(pya.Region(pya.Box(b.to_itype(ly.dbu))))
    if not (others & strip).is_empty():
        raise RuntimeError(f"Metal3 between pad {name} and the {side} edge")
    top.shapes(li["M3"]).insert(ext)
    pins[name] = b + ext
ly.write(f"{OUT}.gds")

# supply rings and edge stubs, from the build report (Metal5 horizontal sides
# and stubs, Metal4 vertical sides), moved with the cell
rep = json.load(open(f"{ROOT}/layout/gen/out/{TOP}.json"))
LAYER = {"M4": "Metal4", "M5": "Metal5"}
power = {"VDD": [], "VSS": []}
for net, layer, (x0, y0, x1, y1) in rep["supply_shapes"]:
    power[net].append((LAYER[layer], pya.DBox(x0 - bb.left, y0 - bb.bottom, x1 - bb.left, y1 - bb.bottom)))
# stubs within 1 um of the left/right edge are extended to the cell boundary (GDS and LEF)
for net in power:
    out = []
    for lay, q in power[net]:
        if lay == "Metal5" and q.left < 1.0:
            q = pya.DBox(0.0, q.bottom, q.right, q.top)
        if lay == "Metal5" and q.right > W - 1.0:
            q = pya.DBox(q.left, q.bottom, W, q.top)
        out.append((lay, q))
    power[net] = out
for net in power:
    for lay, q in power[net]:
        if lay == "Metal5" and (q.left == 0.0 or q.right == W):
            top.shapes(li["M5"]).insert(q)
ly.write(f"{OUT}.gds")
vss_v = sorted((q for lay, q in power["VSS"] if lay == "Metal4"), key=lambda q: q.left)
vss_h = sorted((q for lay, q in power["VSS"] if lay == "Metal5" and q.width() > 100), key=lambda q: q.bottom)
core5 = pya.DBox(vss_v[0].right + 0.5, vss_h[0].top + 0.5, vss_v[-1].left - 0.5, vss_h[-1].bottom - 0.5)


def rect(b):
    return f"RECT {b.left:.3f} {b.bottom:.3f} {b.right:.3f} {b.top:.3f} ;"


def antenna_areas():
    """Per-net gate and diffusion area (um^2) from the extracted macro (layout/pex), for the pins'
    ANTENNAGATEAREA / ANTENNADIFFAREA: without them the router's antenna repair cannot see that a
    control pin drives gates inside the macro (sign-off found a 500 um control route with no diode)."""
    import os, re
    pex = f"{ROOT}/layout/pex/chaotic_rng_analog_pex.spice"
    if not os.path.exists(pex) or os.path.getmtime(pex) < os.path.getmtime(SRC):
        raise SystemExit(f"abstract: {pex} missing or older than {SRC}: run build/pex.sh first")
    scale = dict(f=1e-15, p=1e-12, n=1e-9, u=1e-6, m=1e-3)
    num = lambda s: float(s[:-1]) * scale[s[-1]] if s[-1] in scale else float(s)
    gate, diff, body, inside = {}, {}, [], False
    for line in open(pex):
        if line.startswith(".subckt CHAOTIC_RNG_ANALOG_PEX"):
            inside = True; continue
        if inside and line.startswith(".ends"):
            break
        if inside:
            if line.startswith("+") and body:
                body[-1] += " " + line[1:].strip()
            else:
                body.append(line.strip())
    for line in body:
        f = line.split()
        if not f:
            continue
        kv = dict(x.split("=", 1) for x in f if "=" in x)
        if f[0][0] in "XM" and len(f) > 5 and re.match(r"[np]fet", f[5]):
            d, g, s_ = f[1], f[2], f[3]
            w, l, m = num(kv["w"]) * 1e6, num(kv["l"]) * 1e6, float(kv.get("m", kv.get("mult", 1)))
            gate[g] = gate.get(g, 0.0) + w * l * m
            diff[d] = diff.get(d, 0.0) + num(kv.get("ad", "0")) * 1e12 * m
            diff[s_] = diff.get(s_, 0.0) + num(kv.get("as", "0")) * 1e12 * m
        elif f[0][0] == "D" and len(f) > 3:
            for n in f[1:3]:
                diff[n] = diff.get(n, 0.0) + num(kv.get("area", "0")) * 1e12
    return gate, diff


GATE, DIFF = antenna_areas()


def antenna(name):
    out = []
    if GATE.get(name, 0.0) > 0:
        out.append(f"    ANTENNAGATEAREA {GATE[name]:.4f} ;")
    if DIFF.get(name, 0.0) > 0:
        out.append(f"    ANTENNADIFFAREA {DIFF[name]:.4f} ;")
    return out


lef = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "",
       f"MACRO {TOP}", "  CLASS BLOCK ;", f"  FOREIGN {TOP} 0 0 ;", "  ORIGIN 0 0 ;",
       f"  SIZE {W:.3f} BY {H:.3f} ;", "  SYMMETRY X Y ;"]
for name in sorted(pins):
    if name in controls:
        direction, use = "INPUT", "SIGNAL"
    elif name in outputs:
        direction, use = "OUTPUT", "SIGNAL"
    else:
        direction, use = "INOUT", "ANALOG"
    lef += [f"  PIN {name}", f"    DIRECTION {direction} ;", f"    USE {use} ;"] + antenna(name) + ["    PORT",
            "      LAYER Metal3 ;", f"        {rect(pins[name])}", "    END", f"  END {name}"]
for name, use in (("VDD", "POWER"), ("VSS", "GROUND")):
    lef += [f"  PIN {name}", "    DIRECTION INOUT ;", f"    USE {use} ;", "    PORT"]
    for layer in ("Metal4", "Metal5"):
        shapes = [q for lay, q in power[name] if lay == layer]
        if shapes:
            lef += [f"      LAYER {layer} ;"] + [f"        {rect(q)}" for q in shapes]
    lef += ["    END", f"  END {name}"]
# OBS: the whole macro on every layer; on Metal3 everything except the signal
# pads, so a top-level wire reaches each pad straight from outside the edge.
# (The macro's own Metal3 wiring enters the pad band between pads, so a band
# left open lets the top-level router pass too close to it: M3.2a.) A full
# Metal4/Metal5 obstruction keeps the integrator's power grid off the macro's
# VDD/VSS ring (the analogue supply).
full = pya.DBox(0, 0, W, H)
dbu = ly.dbu
m3 = pya.Region(pya.Box(full.to_itype(dbu)))
for b in pins.values():
    m3 -= pya.Region(pya.Box(b.to_itype(dbu)))
m3_polys = list(m3.decompose_trapezoids_to_region(pya.Polygon.TD_htrapezoids).each())
assert all(p.is_box() for p in m3_polys)          # box minus boxes: rectangles only
m3_rects = [p.bbox().to_dtype(dbu) for p in m3_polys]
lef += ["  OBS"]
for layer in ("Metal1", "Metal2", "Metal4", "Metal5"):
    lef += [f"    LAYER {layer} ;", f"      {rect(full)}"]
lef += ["    LAYER Metal3 ;"] + [f"      {rect(r)}" for r in m3_rects] + ["  END", f"END {TOP}", "", "END LIBRARY", ""]
open(f"{OUT}.lef", "w").write("\n".join(lef))

lib = ["library (chaotic_rng_analog) {", "  delay_model : table_lookup ;", '  time_unit : "1ns" ;',
       '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  capacitive_load_unit (1, pf) ;',
       '  pulling_resistance_unit : "1kohm" ;', "  nom_process : 1.0 ;", "  nom_temperature : 25.0 ;",
       "  nom_voltage : 3.3 ;", f"  cell ({TOP}) {{", f"    area : {W * H:.1f} ;", "    dont_touch : true ;",
       "    dont_use : true ;", "    interface_timing : false ;"]
for name in sorted(pins):
    if name in controls:
        lib += [f"    pin ({name}) {{ direction : input ; capacitance : 0.010 ; }}"]
    elif name in outputs:
        lib += [f"    pin ({name}) {{ direction : output ; }}"]
    else:
        lib += [f"    pin ({name}) {{ direction : inout ; capacitance : 0.050 ; }}"]
lib += ["  }", "}", ""]
open(f"{OUT}.lib", "w").write("\n".join(lib))
# Corner-named copies for multi-corner STA/repair (ORFS CORNERS = wc tc bc).
# The black box is corner-independent; OpenSTA refuses to read one library
# name twice, so each corner gets its own library name.
for tag in ("wc", "tc", "bc"):
    open(f"{OUT}_{tag}.lib", "w").write("\n".join(lib).replace(
        "library (chaotic_rng_analog)", f"library (chaotic_rng_analog_{tag})", 1))
print(json.dumps(dict(size_um=[W, H], signal_pins=len(pins), inputs=sum(p in controls for p in pins),
                      outputs=sum(p in outputs for p in pins), power_shapes={n: len(r) for n, r in power.items()})))
