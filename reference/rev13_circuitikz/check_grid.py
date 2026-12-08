#!/usr/bin/env python3
"""Check a sheet's SVG against the drawing conventions in gridstyle.tex.

1. Stroke widths: every visible stroke is 1 pt or 2.5 pt. Exempt: white hop
   underlays, the invisible origin marker, outlines of solid filled shapes
   (arrowheads, dots) and TeX typographic rules below 0.5 pt (overbars,
   fraction bars), which are counted and reported separately.
2. Grid: connection points lie on the 1 mm grid. A connection point is
   - a point where two or more axis-aligned 1 pt segments meet (wire corners,
     wire-to-wire and wire-to-pin joins), or
   - the centre of a junction dot or open terminal circle.
   Component artwork (bodies, leads into bodies, glyphs) is not checked. In
   particular, inside transistor symbols the 1 pt lead stubs turn at the level
   of the thick gate plate's ends, and PMOS gate bubbles touch the plate: joins
   at the end level of a thick vertical stroke (within 5 mm of it) and 1 pt
   circles touching a thick stroke are treated as symbol art. Pins (G at the
   centre line, D/S at +-6 mm) are still checked.

Coordinates are reported in TikZ cm relative to \\gridorigin.
Usage: check_grid.py svg/<sheet>.svg [...]   (exit 1 on any violation)
"""
import re
import sys
from collections import defaultdict

MM = 72.0 / 25.4          # SVG user units (bp) per mm
TOL = 0.03 * MM           # 0.03 mm (TeX anchor arithmetic jitter is ~0.02 mm)


def parse_paths(svg):
    svg = re.sub(r"<defs>.*?</defs>", "", svg, flags=re.S)   # glyph outlines
    for m in re.finditer(r"<path\b([^>]*)/>", svg, flags=re.S):
        a = m.group(1)
        attr = dict(re.findall(r'([\w-]+)="([^"]*)"', a))
        yield attr


def transform(attr):
    t = attr.get("transform", "")
    m = re.match(r"matrix\(([^)]*)\)", t)
    if not m:
        return (1, 0, 0, 1, 0, 0)
    return tuple(float(v) for v in re.split(r"[ ,]+", m.group(1).strip()))


def subpaths(d, T):
    a, b, c, dd, e, f = T
    tok = re.findall(r"[MLCZ]|-?[\d.]+(?:e-?\d+)?", d)
    i, cur, out = 0, None, []
    pts = lambda x, y: (a * x + c * y + e, b * x + dd * y + f)
    while i < len(tok):
        t = tok[i]
        if t == "M":
            cur = [("M", pts(float(tok[i + 1]), float(tok[i + 2])))]
            out.append(cur)
            i += 3
        elif t == "L":
            cur.append(("L", pts(float(tok[i + 1]), float(tok[i + 2]))))
            i += 3
        elif t == "C":
            cur.append(("C", pts(float(tok[i + 5]), float(tok[i + 6]))))
            i += 7
        elif t == "Z":
            cur.append(("Z", cur[0][1]))
            i += 1
        else:
            i += 1
    return out


def color(attr, key):
    return attr.get(key, "none").replace(" ", "")


def check(path):
    svg = open(path).read()
    widths = defaultdict(int)
    origin = None
    ends = defaultdict(list)            # rounded point -> list of segment ids
    exact = {}                          # rounded point -> an exact point
    dots = []
    circles = []                        # (centre, radius, is_open) checked after thick strokes known
    thickv = []                         # thick vertical strokes: (x, ylo, yhi)
    bad_width = []
    typo = 0
    for attr in parse_paths(svg):
        stroke = color(attr, "stroke")
        fill = color(attr, "fill")
        w = float(attr.get("stroke-width", "1")) if stroke != "none" else None
        sp = [s for s in subpaths(attr.get("d", ""), transform(attr)) if len(s) > 1]
        if not sp:
            continue
        if stroke.startswith("rgb(100%,99.6") and origin is None:
            origin = sp[0][0][1]
            continue
        solid = fill != "none" and fill == stroke          # arrowheads, dots
        if w is not None and w < 0.5:
            typo += 1                                        # TeX rules: overbars, fractions
        elif w is not None and stroke != "rgb(100%,100%,100%)" and not solid:
            widths[round(w, 2)] += 1
            if abs(w - 1) > 0.01 and abs(w - 2.5) > 0.01:
                bad_width.append((w, sp[0][0][1]))
        has_curve = any(k == "C" for s in sp for k, _ in s)
        if has_curve and len(sp) == 1:  # circle-like: junction dot / open terminal
            is_dot = (fill not in ("none", "rgb(100%,100%,100%)")) or (w is not None and abs(w - 1) < 0.01)
            if not is_dot:              # 2.5 pt symbol bubbles (inverter, PMOS gate)
                continue
            xs = [p[0] for _, p in sp[0]]
            ys = [p[1] for _, p in sp[0]]
            wbox, hbox = max(xs) - min(xs), max(ys) - min(ys)
            if 0.5 < wbox < 3.5 * MM and abs(wbox - hbox) < 0.2:
                circles.append((((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2), wbox / 2))
            continue
        if w is not None and abs(w - 2.5) < 0.01:
            for s in sp:
                for (k0, p0), (k1, p1) in zip(s, s[1:]):
                    if k1 in ("L", "Z") and abs(p0[0] - p1[0]) < 0.01 and abs(p0[1] - p1[1]) > 0.5:
                        thickv.append((p0[0], min(p0[1], p1[1]), max(p0[1], p1[1])))
        if w is None or abs(w - 1) > 0.01 or stroke == "rgb(100%,100%,100%)":
            continue
        for s in sp:
            for (k0, p0), (k1, p1) in zip(s, s[1:]):
                if k1 not in ("L", "Z"):
                    continue
                if abs(p0[0] - p1[0]) > 0.01 and abs(p0[1] - p1[1]) > 0.01:
                    continue                       # diagonal: component art
                if abs(p0[0] - p1[0]) < 0.01 and abs(p0[1] - p1[1]) < 0.01:
                    continue
                sid = id(s), id(p0)
                for p in (p0, p1):
                    key = (round(p[0], 1), round(p[1], 1))
                    ends[key].append(sid)
                    exact.setdefault(key, p)
    if origin is None:
        print(f"{path}: no \\gridorigin marker found")
        return 1
    ox, oy = origin

    def off(p):
        dx, dy = (p[0] - ox) / MM, (oy - p[1]) / MM
        rx, ry = dx - round(dx), dy - round(dy)
        return abs(rx) * MM > TOL or abs(ry) * MM > TOL, dx / 10, dy / 10

    def symbol_art(p):
        for x, lo, hi in thickv:
            if abs(p[0] - x) <= 5 * MM and (abs(p[1] - lo) < 0.05 * MM or abs(p[1] - hi) < 0.05 * MM):
                return True
        return False

    def touches_thick(c, r):
        return any(abs(abs(c[0] - x) - r) < 0.15 * MM and lo - r <= c[1] <= hi + r for x, lo, hi in thickv)

    dots = [c for c, r in circles if not touches_thick(c, r)]
    conn = [exact[k] for k, s in ends.items() if len(s) >= 2 and not symbol_art(exact[k])]
    bad = []
    for kind, pts in (("join", conn), ("dot", dots)):
        for p in pts:
            o, x, y = off(p)
            if o:
                bad.append((kind, x, y))
    name = path.split("/")[-1]
    wstr = ", ".join(f"{k:g}pt x{v}" for k, v in sorted(widths.items()))
    print(f"{name}: widths [{wstr}]; {len(conn)} joins + {len(dots)} dots checked; "
          f"{len(bad)} off grid; {len(bad_width)} bad widths; {typo} text rules exempt")
    for w, p in bad_width[:20]:
        _, x, y = off(p)
        print(f"   width {w:g} at ({x:.3f}, {y:.3f})")
    for kind, x, y in sorted(bad, key=lambda t: (-t[2], t[1]))[:60]:
        print(f"   {kind:4s} off grid at ({x:.3f}, {y:.3f}) cm")
    if len(bad) > 60:
        print(f"   ... {len(bad) - 60} more")
    return 1 if (bad or bad_width) else 0


if __name__ == "__main__":
    rc = 0
    for p in sys.argv[1:]:
        rc |= check(p)
    sys.exit(rc)
