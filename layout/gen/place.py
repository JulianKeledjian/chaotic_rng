"""Placement helpers: blocks of primitive cells on the routing grid."""
from __future__ import annotations
import math

import pya

from prim import PITCH, box, snap

GAP = 2  # grid pitches between neighbouring primitives
MIM_GAP = 4  # next to a MIM


class Block:
    """Primitives placed in block-local grid units, plus n-well boxes."""

    def __init__(self, name):
        self.name = name
        self.items = []   # (Prim, ix, iy, mirror)
        self.wells = []   # DBox in block-local um

    def put(self, p, ix, iy, mirror=False):
        self.items.append((p, ix, iy, mirror))

    @staticmethod
    def trans(ix, iy, mirror):
        return pya.DTrans(pya.DTrans.M90 if mirror else pya.DTrans.R0, ix * PITCH, iy * PITCH)

    def bbox(self):
        b = pya.DBox()
        for p, ix, iy, m in self.items:
            b += p.bbox.transformed(self.trans(ix, iy, m))
        for w in self.wells:
            b += w
        return b

    # ---------------------------------------------------------- rows
    def row(self, prims, y_cursor, x0=0.0, gap=GAP, mirrors=None, align="bottom", well=False):
        """Place prims left to right; returns the top of the row (um)."""
        x = x0
        boxes = []
        ys = []
        prev = None
        for k, p in enumerate(prims):
            if p is None:  # spacer of one gap
                x += gap * PITCH
                continue
            if prev is not None and "mim" in (p.kind, prev.kind):
                x += max(0, MIM_GAP - gap) * PITCH  # MIMTM.1: 1.2 um to the neighbour's virtual plate
            prev = p
            m = bool(mirrors and mirrors[k])
            bb = p.bbox.transformed(pya.DTrans(pya.DTrans.M90 if m else pya.DTrans.R0))
            ix = math.ceil((x - bb.left) / PITCH - 1e-9)
            iy = math.ceil((y_cursor - bb.bottom) / PITCH - 1e-9)
            self.put(p, ix, iy, m)
            tb = p.bbox.transformed(self.trans(ix, iy, m))
            boxes.append(tb)
            x = tb.right + gap * PITCH
            ys.append(tb.top)
        if well and boxes:
            self.merge_well(boxes)
        return max(ys) if ys else y_cursor

    def merge_well(self, boxes):
        """One n-well over a row of pfets (all wells are VDD): no well spacing."""
        b = pya.DBox()
        for q in boxes:
            b += q
        self.wells.append(box(b.left + 0.0, b.bottom + 0.0, b.right, b.top))

    def width(self):
        return self.bbox().width()


def centre_row(block, prims, y, width, gap=GAP, mirrors=None, well=False):
    """Row centred in a field of the given width (um)."""
    total = sum(p.bbox.width() for p in prims if p is not None) + gap * PITCH * (len(prims) - 1)
    x0 = max(0.0, (width - total) / 2)
    return block.row(prims, y, x0=x0, gap=gap, mirrors=mirrors, well=well)
