"""Grid router for the macro layout (pure Python; geometry via KLayout boxes).

Layers M2 (horizontal), M3 (vertical) and M4 (horizontal) on a square grid of
pitch PITCH anchored at (0, 0). Vias V2 (M2-M3) and V3 (M3-M4). Wires are
WIRE wide; every via gets PAD x PAD landing pads on both metals.

Clearance model: a grid node on a layer is usable by net n if no shape of
another net on that layer comes within SPACE + PAD/2 of the node (the
largest thing the router may draw there is a via pad). Nodes covered by a
pin shape of net n are terminals of n. Routed nodes block only themselves:
at PITCH 0.8 a wire or pad on the next track keeps >= 0.34 um to a pad.
"""
from __future__ import annotations
import heapq
import math

PITCH = 0.8
WIRE = 0.46            # = PAD: no notches between wires and pads
PAD = 0.46
SPACE = 0.30            # >= 0.28 (Metal2..4 min space) with margin
LAYERS = ("M2", "M3", "M4")
DIRS = {"M2": "h", "M3": "v", "M4": "h"}
VIA_COST, STEP_COST = 4.0, 1.0
FREE, BLOCKED = -1, -2


class RouteError(RuntimeError):
    pass


def merge_groups(groups):
    """Union pin groups that share a node (overlapping shapes of one net)."""
    merged = []
    for g in groups:
        g = set(g)
        keep = []
        for m in merged:
            if m & g:
                g |= m
            else:
                keep.append(m)
        keep.append(g)
        merged = keep
    return merged


class Router:
    def __init__(self, x0, y0, x1, y1, layers=LAYERS):
        self.ix0, self.iy0 = math.floor(x0 / PITCH) - 2, math.floor(y0 / PITCH) - 2
        self.nx = math.ceil(x1 / PITCH) + 2 - self.ix0 + 1
        self.ny = math.ceil(y1 / PITCH) + 2 - self.iy0 + 1
        self.layers = list(layers)
        self.owner = {l: [[FREE] * self.nx for _ in range(self.ny)] for l in self.layers}
        self.pins = {}          # net -> list of sets of (l, ix, iy)
        self.paths = {}         # net -> list of node lists
        self.net_ids = {}
        self.keep = {}          # nodes reserved for a net by a pin (cannot be stolen)
        self.klass = {}         # net id -> "s" (sensitive) or "a" (aggressor)
        self.wire = {l: [[FREE] * self.nx for _ in range(self.ny)] for l in self.layers}   # routed nodes
        self.zones = []         # (ix0, iy0, ix1, iy1, exempt net ids): aggressor keep-outs
        self.apart = {}         # net id -> net ids whose shapes its routed wires may not run beside

    def add_keepout(self, b, exempt, layers=("M2", "M3")):
        """No aggressor wire on `layers` over box b (x0, y0, x1, y1), except
        nets in `exempt` (those with terminals inside). Metal4, two layers
        above the terminal bars, stays open for detours."""
        x0, y0, x1, y1 = b
        self.zones.append((math.floor(x0 / PITCH) - self.ix0, math.floor(y0 / PITCH) - self.iy0,
                           math.ceil(x1 / PITCH) - self.ix0, math.ceil(y1 / PITCH) - self.iy0,
                           {self.nid(n) for n in exempt}, set(layers)))

    def kept_out(self, l, ix, iy, n):
        for zx0, zy0, zx1, zy1, ex, ls in self.zones:
            if l in ls and zx0 <= ix <= zx1 and zy0 <= iy <= zy1 and n not in ex:
                return True
        return False

    def set_classes(self, sensitive, aggressor):
        """A routed wire of an aggressor may not take the track beside a
        sensitive net's shape (wire or terminal) on the same layer, and vice
        versa. Terminals themselves are exempt (as targets): their adjacency is
        set by the primitives. Counting only routed wires let aggressors hug
        sensitive terminals and then boxed those nets in (failed routes)."""
        for net in sensitive:
            self.klass[self.nid(net)] = "s"
        for net in aggressor:
            self.klass[self.nid(net)] = "a"

    def keep_apart(self, pairs):
        """Pairwise separation on top of the classes (revision 12): for each (a, b), routed
        wires of a never take the track beside a shape of b, and vice versa."""
        for a, b in pairs:
            ia, ib = self.nid(a), self.nid(b)
            self.apart.setdefault(ia, set()).add(ib)
            self.apart.setdefault(ib, set()).add(ia)

    def conflict(self, l, ix, iy, k, n=None):
        avoid = self.apart.get(n, ()) if n is not None else ()
        if k is None and not avoid:
            return False
        own = self.owner[l]
        side = ((ix, iy - 1), (ix, iy + 1)) if DIRS[l] == "h" else ((ix - 1, iy), (ix + 1, iy))
        for jx, jy in side:
            if 0 <= jx < self.nx and 0 <= jy < self.ny:
                o = own[jy][jx]
                if o >= 0 and ((k is not None and self.klass.get(o) not in (None, k)) or o in avoid):
                    return True
        return False

    # ------------------------------------------------------------ setup
    def nid(self, net):
        if net not in self.net_ids:
            self.net_ids[net] = len(self.net_ids)
        return self.net_ids[net]

    def node_xy(self, ix, iy):
        return (self.ix0 + ix) * PITCH, (self.iy0 + iy) * PITCH

    def _range(self, lo, hi, origin, n):
        a = max(0, math.ceil(lo / PITCH - 1e-9) - origin)
        b = min(n - 1, math.floor(hi / PITCH + 1e-9) - origin)
        return range(a, b + 1)

    def add_shape(self, layer, b, net, pin=False):
        """b: (x0, y0, x1, y1). Marks clearance; pin shapes become terminals."""
        if layer not in self.owner:
            return
        own = self.owner[layer]
        n = self.nid(net) if net else None
        c = SPACE + PAD / 2
        x0, y0, x1, y1 = b
        for iy in self._range(y0 - c, y1 + c, self.iy0, self.ny):
            for ix in self._range(x0 - c, x1 + c, self.ix0, self.nx):
                x, y = self.node_xy(ix, iy)
                dx = max(x0 - x, 0, x - x1)
                dy = max(y0 - y, 0, y - y1)
                if dx * dx + dy * dy >= c * c - 1e-9:
                    continue
                cur = own[iy][ix]
                if n is None:
                    own[iy][ix] = BLOCKED
                elif cur == FREE:
                    own[iy][ix] = n
                elif cur != n:
                    own[iy][ix] = BLOCKED
        if pin and net:
            nodes = set()
            for iy in self._range(y0, y1, self.iy0, self.ny):
                for ix in self._range(x0, x1, self.ix0, self.nx):
                    nodes.add((layer, ix, iy))
            if nodes:
                self.pins.setdefault(net, []).append(nodes)
            return bool(nodes)
        return True

    # ----------------------------------------------------------- search
    def usable(self, l, ix, iy, n):
        o = self.owner[l][iy][ix]
        return o == FREE or o == n

    def neighbours(self, node):
        l, ix, iy = node
        if DIRS[l] == "h":
            if ix > 0: yield (l, ix - 1, iy), STEP_COST
            if ix < self.nx - 1: yield (l, ix + 1, iy), STEP_COST
        else:
            if iy > 0: yield (l, ix, iy - 1), STEP_COST
            if iy < self.ny - 1: yield (l, ix, iy + 1), STEP_COST
        k = self.layers.index(l)
        if k > 0: yield (self.layers[k - 1], ix, iy), VIA_COST
        if k < len(self.layers) - 1: yield (self.layers[k + 1], ix, iy), VIA_COST

    def route_net(self, net, max_expand=4_000_000):
        groups = merge_groups([g for g in self.pins.get(net, []) if g])
        if len(groups) < 2:
            self.paths[net] = []
            return
        n = self.nid(net)
        k = self.klass.get(n)
        for g in groups:
            for node in g:
                if not self.usable(*node, n):
                    pass  # pin node shadowed by another net: still a terminal for this net
        tree = set(groups[0])
        remaining = groups[1:]
        paths = []
        while remaining:
            targets = {}
            for gi, g in enumerate(remaining):
                for node in g:
                    targets[node] = gi
            tx = [t[1] for t in targets]; ty = [t[2] for t in targets]
            bx0, bx1, by0, by1 = min(tx), max(tx), min(ty), max(ty)

            def h(node):
                _, ix, iy = node
                return (max(bx0 - ix, 0, ix - bx1) + max(by0 - iy, 0, iy - by1)) * STEP_COST
            openq, best, parent = [], {}, {}
            for node in tree:
                best[node] = 0.0
                heapq.heappush(openq, (h(node), 0.0, node))
            found, expanded = None, 0
            while openq:
                f, g, node = heapq.heappop(openq)
                if g > best.get(node, math.inf):
                    continue
                if node in targets and node not in tree:
                    found = node
                    break
                expanded += 1
                if expanded > max_expand:
                    break
                for nb, cost in self.neighbours(node):
                    if nb not in targets and (not self.usable(*nb, n) or self.conflict(*nb, k, n)
                                              or (k == "a" and self.kept_out(*nb, n))):
                        continue
                    # a via needs both landing nodes usable
                    ng = g + cost
                    if ng < best.get(nb, math.inf):
                        best[nb] = ng
                        parent[nb] = node
                        heapq.heappush(openq, (ng + h(nb), ng, nb))
            if found is None:
                raise RouteError(f"net {net}: {len(remaining)} pin group(s) unreachable")
            path = [found]
            while path[-1] not in tree:
                path.append(parent[path[-1]])
            path.reverse()
            paths.append(path)
            gi = targets[found]
            tree |= set(path) | remaining[gi]
            for node in path:
                l, ix, iy = node
                if self.owner[l][iy][ix] in (FREE, n):
                    self.owner[l][iy][ix] = n
                self.wire[l][iy][ix] = n
            remaining.pop(gi)
        self.paths[net] = paths

    # -------------------------------------------------------- geometry
    def geometry(self, net):
        """Return [(layer, (x0,y0,x1,y1))] wires, pads and via cuts of a net."""
        out = []
        for path in self.paths.get(net, []):
            for a, b in zip(path, path[1:]):
                la, xa, ya = a
                lb, xb, yb = b
                pa, pb = self.node_xy(xa, ya), self.node_xy(xb, yb)
                if la == lb:
                    x0, x1 = sorted((pa[0], pb[0])); y0, y1 = sorted((pa[1], pb[1]))
                    hw = WIRE / 2
                    out.append((la, (x0 - hw, y0 - hw, x1 + hw, y1 + hw)))
                else:
                    lo, hi = sorted((la, lb), key=self.layers.index)
                    cut = {"M2": "V2", "M3": "V3"}[lo]
                    x, y = pa
                    p = PAD / 2
                    out += [(lo, (x - p, y - p, x + p, y + p)), (hi, (x - p, y - p, x + p, y + p)),
                            (cut, (x - 0.13, y - 0.13, x + 0.13, y + 0.13))]
        return out
