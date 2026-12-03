"""Per-block placement recipes for CHAOTIC_RNG_ANALOG (matching built in).

Each recipe takes the Builder, the flat device dict and returns a place.Block
in block-local grid coordinates, plus the list of flat devices it realises
(checked: every device is used exactly once) and any dummy capacitors.
"""
from __future__ import annotations

from place import Block, centre_row, GAP
from prim import PITCH

PROW = 1.6  # um between rows


class Ctx:
    def __init__(self, B, devs):
        self.B, self.devs, self.used, self.dummies, self.diodes = B, devs, [], [], []

    def d(self, name):
        dev = self.devs[name]
        self.used.append(name)
        return dev

    def n(self, name, t):
        return self.devs[name]["nets"][t]


def wf_um(dev, nf):
    return round(dev["w"] * dev["m"] * 1e6 / nf, 4)


def mos(C, name, nf=1, stem=None, swap=False):
    """One device split into nf fingers, sources outside: [s, d, s, ...]."""
    dev = C.d(name)
    a, b = (dev["nets"]["d"], dev["nets"]["s"]) if swap else (dev["nets"]["s"], dev["nets"]["d"])
    strips = [a if k % 2 == 0 else b for k in range(nf + 1)]
    return C.B.mos_chain(dev["kind"], wf_um(dev, nf), dev["l"] * 1e6, strips, [dev["nets"]["g"]] * nf,
                         tie="VSS" if dev["kind"] == "nmos" else "VDD", stem=stem or name.split("/")[-1])


def chain(C, names, strips, gates, w, kind, l=0.28, stem="CH"):
    """Explicit chain realising several devices (LVS checks the topology)."""
    for nme in names:
        C.d(nme)
    return C.B.mos_chain(kind, w, l, strips, gates, tie="VSS" if kind == "nmos" else "VDD", stem=stem)


def res(C, name, stem=None):
    dev = C.d(name)
    return C.B.resistor(round(dev["l"] * 1e6, 4), round(dev["w"] * 1e6, 4), dev["nets"]["a"], dev["nets"]["b"],
                        dev["nets"]["sub"], stem=stem or name.split("/")[-1])


def mim(C, name):
    dev = C.d(name)
    return C.B.mim(round(dev["w"] * 1e6, 4), dev["nets"]["top"], dev["nets"]["bot"], stem=name.split("/")[-1])


def pnp(C, name):
    dev = C.d(name)
    return C.B.pnp(dev["nets"]["c"], dev["nets"]["b"], dev["nets"]["e"], stem=name.split("/")[-1])


def antenna(C, net):
    p = C.B.diode(net)
    C.diodes.append(dict(name=f"ANTD_{net}", net=net, area=p.info["area"], perim=p.info["perim"]))
    return p


def dummy_mim(C, side, tag):
    C.dummies.append(dict(name=f"DUMMY_{tag}_{len(C.dummies)}", w=side))
    return C.B.mim(side, "VSS", "VSS", stem="MIMDUM")


# ------------------------------------------------------------ recipes
def unity_buffer(C, p, blk=None):
    """UNITY_BUFFER at prefix p (e.g. 'XBUFP/'): ABBA mirror and diff pair."""
    n = lambda dev, t: C.n(p + dev, t)
    NL, NR, NT = n("XMPL", "d"), n("XMPR", "d"), n("XMNL", "s")
    gL, gR, OUT = n("XMNL", "g"), n("XMNR", "g"), n("XMOP", "d")
    blk = blk or Block(p.rstrip("/"))
    # PMOS mirror, ABBA, 8 fingers of 2 um, L 0.56 (MPL = A diode, MPR = B)
    mirror = chain(C, [p + "XMPL", p + "XMPR"], ["VDD", NL, "VDD", NR, "VDD", NR, "VDD", NL, "VDD"],
                   [NL] * 8, 2.0, "pmos", l=0.56, stem="BUFMIR")
    mop = mos(C, p + "XMOP", nf=2, stem="BUFOP")
    pair = chain(C, [p + "XMNL", p + "XMNR"], [NT, NL, NT, NR, NT, NR, NT, NL, NT],
                 [gL, gL, gR, gR, gR, gR, gL, gL], 1.0, "nmos", l=0.56, stem="BUFPAIR")
    tail = chain(C, [p + "XMTAIL", p + "XMON"], [NT, "VSS", OUT], ["BN", "BN"], 2.0, "nmos", stem="BUFTAIL")
    rz = res(C, p + "XRZ_0", stem="BUFRZ")
    cc = mim(C, p + "XCC_0")
    y = 0.0
    y = blk.row([rz, cc], y) + PROW
    y = blk.row([tail, pair], y) + PROW
    blk.row([mop, mirror], y, well=True)
    return blk


def latch(C):
    p = "XLATCH/"
    n = lambda dev, t: C.n(p + dev, t)
    OP, ON = n("XMPP", "d"), n("XMPN", "d")
    TA, TB = n("XMSAL", "d"), n("XMSBL", "d")
    blk = Block("XLATCH")
    pre_l = chain(C, [p + "XMPR2", p + "XMPR0"], ["LP", "VDD", OP], ["PC_B", "PC_B"], 4.0, "pmos", stem="PREL")
    regen_p = chain(C, [p + "XMPP", p + "XMPN"], [OP, "VDD", ON], [ON, OP], 5.0, "pmos", stem="REGP")
    pre_r = chain(C, [p + "XMPR1", p + "XMPR3"], [ON, "VDD", "LN"], ["PC_B", "PC_B"], 4.0, "pmos", stem="PRER")
    tgp_l = chain(C, [p + "XTGLP/XMP0"], ["D_P", "LP"], ["PHI_L_B"], 4.0, "pmos", stem="TGPL")
    tgp_r = chain(C, [p + "XTGLN/XMP0"], ["LN", "D_N"], ["PHI_L_B"], 4.0, "pmos", stem="TGPR")
    inv_pl = chain(C, [p + "XOP/X0/XMP0"], ["LATCH_P", "VDD"], [OP], 2.0, "pmos", stem="INVPL")
    inv_pr = chain(C, [p + "XON/X0/XMP0"], ["VDD", "LATCH_N"], [ON], 2.0, "pmos", stem="INVPR")
    regen_nl = chain(C, [p + "XMNP"], ["LP", OP], [ON], 2.5, "nmos", stem="REGNL")
    regen_nr = chain(C, [p + "XMNN"], [ON, "LN"], [OP], 2.5, "nmos", stem="REGNR")
    tgn_l = chain(C, [p + "XTGLP/XMN0"], ["D_P", "LP"], ["PHI_L"], 2.0, "nmos", stem="TGNL")
    tgn_r = chain(C, [p + "XTGLN/XMN0"], ["LN", "D_N"], ["PHI_L"], 2.0, "nmos", stem="TGNR")
    inv_nl = chain(C, [p + "XOP/X0/XMN0"], ["LATCH_P", "VSS"], [OP], 1.0, "nmos", stem="INVNL")
    inv_nr = chain(C, [p + "XON/X0/XMN0"], ["VSS", "LATCH_N"], [ON], 1.0, "nmos", stem="INVNR")
    # input quad, common centroid: MAP MBP | MBN MAN (pairs A at 0/3, B at 1/2)
    SAP, SAN, SBP, SBN = n("XMAP", "s"), n("XMAN", "s"), n("XMBP", "s"), n("XMBN", "s")
    # revision 13 (F2): the quad's width and length come from the netlist (8 / 0.56 um)
    w_in, l_in = wf_um(C.devs[p + "XMAP"], 1), round(C.devs[p + "XMAP"]["l"] * 1e6, 4)
    in_l = chain(C, [p + "XMAP", p + "XMBP"], [SAP, "D_P", SBP], ["H_P", "H_N"], w_in, "nmos", l=l_in, stem="INL")
    in_r = chain(C, [p + "XMBN", p + "XMAN"], [SBN, "D_N", SAN], ["H_P", "H_N"], w_in, "nmos", l=l_in, stem="INR")
    r_ap, r_bp, r_bn, r_an = (res(C, p + x) for x in ("XRAM_0", "XRBP_0", "XRBN_0", "XRAN_0"))
    NAL, NAM, NAH = n("XMSAL", "s"), n("XMSAM", "s"), n("XMSAH", "s")
    NBL, NBM, NBH = n("XMSBL", "s"), n("XMSBM", "s"), n("XMSBH", "s")
    sw_a = chain(C, [p + "XMSAL", p + "XMSAM"], [NAL, TA, NAM], ["E_AL", "E_AM"], 4.0, "nmos", stem="SWA")
    sw_ah = chain(C, [p + "XMSAH"], [TA, NAH], ["E_AH"], 4.0, "nmos", stem="SWAH")
    sw_b = chain(C, [p + "XMSBL", p + "XMSBM"], [NBL, TB, NBM], ["E_BL", "E_BM"], 4.0, "nmos", stem="SWB")
    sw_bh = chain(C, [p + "XMSBH"], [TB, NBH], ["E_BH"], 4.0, "nmos", stem="SWBH")
    mi = {k: mos(C, p + f"XMI{k}", nf=nf, stem=f"MI{k}") for k, nf in
          (("AL", 1), ("AM", 2), ("AH", 2), ("BL", 1), ("BM", 2), ("BH", 2))}
    clp, cln = mim(C, p + "XCLP_0"), mim(C, p + "XCLN_0")
    d0, d1 = dummy_mim(C, 5.26, "CL"), dummy_mim(C, 5.26, "CL")
    # Revision 12 (P3): fold-current steering. 31 unit sinks (W_STU/L_STU, gate BN) as finger
    # pairs sharing VSS strips, in the symmetric order 4 3 4 2 4 3 4 1 4 3 4 2 4 3 4 (+ the
    # single unit of group 0 at the end), over four rows; each group's A/B switches as one
    # chain TA N TB N TA ... (gates A B B A ...), so A and B of a group share its node.
    NSU = {k: n(f"XMSU{k}", "d") for k in range(5)}
    wu, lu = wf_um(C.devs[p + "XMSU0"], 1), round(C.devs[p + "XMSU0"]["l"] * 1e6, 4)
    plan_u = [[4, 3, 4, 2], [4, 3, 4, 1], [4, 3, 4, 2], [4, 3, 4]]
    units = []
    for r, pairs in enumerate(plan_u):
        strips = ["VSS"]
        for k in pairs:
            strips += [NSU[k], "VSS"]
        if r == len(plan_u) - 1:
            strips.append(NSU[0])
        units.append(chain(C, [p + f"XMSU{k}" for k in range(5)] if r == 0 else [], strips,
                           ["BN"] * (len(strips) - 1), wu, "nmos", l=lu, stem=f"STU{r}"))
    sws = {}
    for k in range(5):
        m = 1 << k
        # groups 1 and 3 start with TB, the others with TA: 18 diffusion strips on each tail node
        first, other = (TB, TA) if k in (1, 3) else (TA, TB)
        strips = [(first if (j // 2) % 2 == 0 else other) if j % 2 == 0 else NSU[k] for j in range(2 * m + 1)]
        gates = [f"STR_A{k}" if (strips[j] if j % 2 == 0 else strips[j + 1]) == TA else f"STR_B{k}"
                 for j in range(2 * m)]
        sws[k] = chain(C, [p + f"XMSA{k}", p + f"XMSB{k}"], strips, gates,
                       wf_um(C.devs[p + f"XMSA{k}"], m), "nmos", stem=f"STSW{k}")
    # antenna diodes on the small steering gates (0.14..1.12 um2), as on the DAC controls
    # (group 0, 0.14 um2: next to its switches, so they join below Metal3)
    st_diodes = [antenna(C, f"STR_{ab}{k}") for k in range(1, 4) for ab in "AB"]
    d0_ab = [antenna(C, "STR_A0"), antenna(C, "STR_B0")]
    rows = [(units[0:1], False), (units[1:2], False), (units[2:3], False), (units[3:4], False),
        (st_diodes, False), ([sws[3], sws[2], sws[1], d0_ab[0], sws[0], d0_ab[1]], False), ([sws[4]], False),
        ([mi["AH"], mi["AM"], mi["AL"], mi["BL"], mi["BM"], mi["BH"]], False),
        ([sw_ah, sw_a, sw_b, sw_bh], False),
        ([r_ap, r_bp, r_bn, r_an], False),
        ([in_l, in_r], False),
        ([inv_nl, tgn_l, regen_nl, regen_nr, tgn_r, inv_nr], False),
        ([inv_pl, tgp_l, pre_l, regen_p, pre_r, tgp_r, inv_pr], True),
        ([d0, clp, cln, d1], False),
    ]
    width = max(sum(q.bbox.width() for q in r) + GAP * PITCH * len(r) for r, _ in rows)
    y = 0.0
    for prims, well in rows:
        y = centre_row(blk, prims, y, width, well=well) + PROW
    return blk


def bank(C):
    p = "XBANK/"
    blk = Block("XBANK")
    nrow, prow = [], []
    for b in "01":
        for s, ref in (("P", "VRP"), ("N", "VRN")):
            B_, HS, W_ = f"B{b}{s}", f"HS_{s}", f"W_{s}"
            for kind, row, suf, w in (("nmos", nrow, "", 2.0), ("pmos", prow, "B", 4.0)):
                dev = "XMN0" if kind == "nmos" else "XMP0"
                row.append(chain(C, [f"{p}XP{b}{s}/{dev}", f"{p}XH{b}{s}/{dev}"], [ref, B_, HS],
                                 [f"P{b}{suf}", f"H{b}{suf}"], w, kind, stem=f"BK{b}{s}{kind[0]}"))
                row.append(chain(C, [f"{p}XW{b}{s}/{dev}"], [B_, W_], [f"W{b}{suf}"], w, kind,
                                 stem=f"BKW{b}{s}{kind[0]}"))
    # storage caps: cross-quad (B0P/B1N over B1P/B0N) with a dummy column each side
    c = {k: mim(C, f"{p}XCH{k}_0") for k in ("0P", "1N", "1P", "0N")}
    side = round(C.devs[p + "XCH0P_0"]["w"] * 1e6, 4)      # dummies match the storage caps
    dums = [dummy_mim(C, side, "CH") for _ in range(4)]
    rows = [(nrow, False), (prow, True), ([dums[0], c["1P"], c["0N"], dums[1]], False),
            ([dums[2], c["0P"], c["1N"], dums[3]], False)]
    width = max(sum(q.bbox.width() for q in r) + GAP * PITCH * len(r) for r, _ in rows)
    y = 0.0
    for prims, well in rows:
        y = centre_row(blk, prims, y, width, well=well) + PROW
    return blk


def integrator(C):
    p = "XINT/"
    n = lambda dev, t: C.n(p + dev, t)
    NSP, NSN, NSIG, NTAIL, NT2 = n("XMPCSP", "d"), n("XMPCSN", "d"), n("XMS1", "d"), n("XMEN", "d"), n("XMEN", "s")
    SS1, SS2, SR1, SR2 = n("XMS1", "s"), n("XMS2", "s"), n("XMR1", "s"), n("XMR2", "s")
    blk = Block("XINT")
    # revision 9+: the integration switch and current sources are driven by the
    # FOLD_TIMER-gated controls (PHI_UG/ACT_UG); take the gate nets from the netlist
    PU, PUB = n("XTGPU/XMN0", "g"), n("XTGPU/XMP0", "g")
    AU, AUB = n("XMEN", "g"), n("XMCSEP", "g")
    # revision 13 (F1): the update sources as 6 um fingers, count and length from the netlist (24 / 1 um)
    ncs = max(2, round(C.devs[p + "XMPCSP"]["w"] * C.devs[p + "XMPCSP"]["m"] * 1e6 / 6.0))
    lcs = round(C.devs[p + "XMPCSP"]["l"] * 1e6, 4)
    csp = chain(C, [p + "XMPCSP"], [("VDD" if k % 2 == 0 else NSP) for k in range(ncs + 1)], ["B_CM"] * ncs,
                6.0, "pmos", l=lcs, stem="CSP")
    cep = chain(C, [p + "XMCSEP"], [NSP, "W_P"], [AUB], 6.0, "pmos", stem="CEP")
    csn = chain(C, [p + "XMPCSN"], [("VDD" if k % 2 == 0 else NSN) for k in range(ncs + 1)], ["B_CM"] * ncs,
                6.0, "pmos", l=lcs, stem="CSN")
    cen = chain(C, [p + "XMCSEN"], ["W_N", NSN], [AUB], 6.0, "pmos", stem="CEN")
    cm = chain(C, [p + "XMCML", p + "XMCMR"], [NSIG, "VDD", "B_CM", "VDD", NSIG], [NSIG, NSIG, NSIG, NSIG],
               4.0, "pmos", stem="CMLOAD")
    tgpu_p = chain(C, [p + "XTGPU/XMP0"], ["D_P", "W_P"], [PUB], 4.0, "pmos", stem="TGUPP")
    tgnu_p = chain(C, [p + "XTGNU/XMP0"], ["W_N", "D_N"], [PUB], 4.0, "pmos", stem="TGUNP")
    clamp_p = chain(C, [p + "XCLAMP/XMP0"], ["BP", "B_CM"], [AU], 4.0, "pmos", stem="CLAMPP")
    tgpu_n = chain(C, [p + "XTGPU/XMN0"], ["D_P", "W_P"], [PU], 2.0, "nmos", stem="TGUPN")
    tgnu_n = chain(C, [p + "XTGNU/XMN0"], ["W_N", "D_N"], [PU], 2.0, "nmos", stem="TGUNN")
    clamp_n = chain(C, [p + "XCLAMP/XMN0"], ["BP", "B_CM"], [AUB], 2.0, "nmos", stem="CLAMPN")
    sig = chain(C, [p + "XMS1", p + "XMS2"], [SS1, NSIG, SS2], ["W_P", "W_N"], 2.0, "nmos", stem="SIGPAIR")
    ref = chain(C, [p + "XMR1", p + "XMR2"], [SR1, "B_CM", SR2], ["VCM", "VCM"], 2.0, "nmos", stem="REFPAIR")
    tl = chain(C, [p + "XMEN", p + "XMTL"], [NTAIL, NT2, "VSS", NT2], [AU, "BN", "BN"], 2.0, "nmos", stem="TAIL")
    rs = [res(C, p + x) for x in ("XRS1_0", "XRR1_0", "XRR2_0", "XRS2_0")]
    cpcm = mim(C, p + "XCPCM_0")
    rows = [([cpcm] + rs, False), ([tl, sig, ref], False), ([tgpu_n, clamp_n, tgnu_n], False),
            ([tgpu_p, cep, csp, cm, csn, cen, tgnu_p, clamp_p], True)]
    width = max(sum(q.bbox.width() for q in r) + GAP * PITCH * len(r) for r, _ in rows)
    y = 0.0
    for prims, well in rows:
        y = centre_row(blk, prims, y, width, well=well) + PROW
    return blk


def dac(C):
    p = "XDAC/"
    blk = Block("XDAC")

    def slice_row(tag, mult, name, sp, sn, lead_ln=False):
        q = f"{p}{name}/"
        NC = C.n(q + "XMSP", "s")
        if name == "XFIX":
            sw = chain(C, [q + "XMSP", q + "XMSD"], ["LP", NC, "VCM"], ["ET", "ET_B"], 0.5, "nmos", stem="DFIXSW")
            mi = chain(C, [q + "XMI"], ["VSS", NC], ["BT"], 1.0, "nmos", stem="DFIXMI")
            return [sw, mi]
        # switches: LP NC LN NC LP ... gates SP SN SN SP (shared NC), 2*mult fingers.
        # Alternate slices start with LN: a chain's first net gets the nearest
        # Metal2 bar row and the extra end strip, so a fixed order loaded LN
        # with ~145 um2 more Metal1 than LP across the DAC (PEX: 18 fF, about
        # 35 mV of coarse-comparator offset).
        strips, gates = [], []
        if lead_ln:
            pat_s, pat_g = ["LN", NC, "LP", NC], [sn, sp, sp, sn]
        else:
            pat_s, pat_g = ["LP", NC, "LN", NC], [sp, sn, sn, sp]
        for k in range(2 * mult):
            strips.append(pat_s[k % 4]); gates.append(pat_g[k % 4])
        strips.append(pat_s[(2 * mult) % 4])
        sw = chain(C, [q + "XMSP", q + "XMSN"], strips, gates, 0.5, "nmos", stem=f"DSW{tag}")
        dump = chain(C, [q + "XMSD"], [("VCM" if k % 2 == 0 else NC) for k in range(mult + 1)], ["ET_B"] * mult,
                     0.5, "nmos", stem=f"DDMP{tag}")
        mi = chain(C, [q + "XMI"], [("VSS" if k % 2 == 0 else NC) for k in range(mult + 1)], ["BT"] * mult,
                   1.0, "nmos", stem=f"DMI{tag}")
        return [sw, dump, mi]
    segs = {j: slice_row(f"T{j}", 32, f"XT{j}", f"SPT{j}", f"SNT{j}", lead_ln=bool(j % 2)) for j in range(15)}
    binary = []
    # 7 of the 15 thermometer slices lead with LN, and so do all the binary
    # slices (31 units): 8 x 32 = 256 units lead with LP, 7 x 32 + 31 = 255 with LN
    for k in range(5):
        binary += slice_row(f"B{k}", 1 << k, f"X{k}", f"SP{k}", f"SN{k}", lead_ln=True)
    binary += slice_row("F", 1, "XFIX", None, None)
    # antenna diodes on the small-gate controls (gate area <= 1.12 um2), beside their slices
    diodes = [antenna(C, n_) for n_ in ("SP0", "SN0", "SP1", "SN1", "SP2", "SN2", "SP3", "SN3", "ET")]
    # symmetric switching order around the binary row
    above = [14, 12, 10, 8, 6, 4, 2, 0]
    below = [1, 3, 5, 7, 9, 11, 13]
    order = ([segs[j] for j in reversed(below)] + [diodes, binary[:9], binary[9:]] +
             [segs[j] for j in reversed(above)])
    width = max(sum(q.bbox.width() for q in r) + GAP * PITCH * len(r) for r in order)
    y = 0.0
    for prims in order:
        y = blk.row(prims, y, x0=0.0) + PROW
    return blk


def bias(C):
    p = "XBIAS/"
    blk = Block("XBIAS")
    # reference ladder resistors interleaved (matched), BT string, BN resistor
    ladder = []
    for k in range(4):
        ladder += [res(C, f"{p}XRRP_{k}"), res(C, f"{p}XRRN_{3 - k}")]
    # revision 12: legacy (resistor-start) BT/BN resistors and the V/R resistor
    rbt = [res(C, f"{p}XRLBT_{k}") for k in range(4)] + [res(C, f"{p}XRVR_{k}") for k in range(2)]
    small = [res(C, f"{p}XRLBN_0"), res(C, f"{p}XRRC1_0"), res(C, f"{p}XRRC2_0")]
    legacy_sw = [mos(C, p + "XMSBNL", nf=2, stem="SBNL"), mos(C, p + "XMSBTL", stem="SBTL")]
    # XMBT: 1024 x 1 um fingers as 16 chains of 64 (diode, source VSS)
    C.d(p + "XMBT")
    mbt = [C.B.mos_chain("nmos", 1.0, 0.28, [("VSS" if k % 2 == 0 else "BT") for k in range(65)], ["BT"] * 64,
                         tie="VSS", stem="MBT") for _ in range(16)]
    bn = chain(C, [p + "XMBN", p + "XMBP_N"], ["BN", "VSS", "BP"], ["BN", "BN"], 4.0, "nmos", stem="BNMIR")
    bpp = mos(C, p + "XMBP_P", nf=2, stem="BPP")
    caps = [mim(C, f"{p}{x}") for x in ("XCBN_0", "XCBP_0", "XCBT_0", "XDEC_VRP_0", "XDEC_VCM_0", "XDEC_VRN_0")]
    # three columns: resistors | mirrors | buffers with the caps above
    col_r, col_m, col_b = Block("R"), Block("M"), Block("B")
    y = 0.0
    for r in ladder + rbt:
        y = col_r.row([r], y) + PROW * 0.5
    col_r.row(small, y)
    y = 0.0
    for k in range(8):
        y = col_m.row([mbt[2 * k], mbt[2 * k + 1]], y) + PROW
    y = col_m.row([bn], y) + PROW
    col_m.row([bpp] + legacy_sw, y, well=True)
    x = 0.0
    for pre in ("XBRP", "XBRC", "XBRN"):
        sub = Block(pre)
        unity_buffer(C, f"{p}{pre}/XBUF/", sub)
        graft(col_b, sub, x, 0.0)
        x = col_b.bbox().right + GAP * PITCH * 2
    y = col_b.bbox().top + PROW
    y = col_b.row(caps[:3], y) + PROW
    col_b.row(caps[3:], y)
    x = 0.0
    for col in (col_r, col_m, col_b):
        graft(blk, col, x, 0.0)
        x = blk.bbox().right + GAP * PITCH * 3
    return blk


def bandgap(C):
    """Revision 12 (P1) part of BIAS_REFS_V12, placed as its own column (devices of XBIAS):
    bandgap, start-up, reference select, V/R converter and the BN/BT reference sources.
    Matching: Q1 in the centre of the eight Q2 (common centroid), Q3 beside the array;
    R_BG1 in the middle of the ten R_BG2 units; the PG mirror (M1/M2 symmetric about the
    MD diode) on one diffusion; both OTA pairs and loads ABBA; the V/R copies (MVR, MBTR
    and the nine MBNR units) interleaved on two diffusions."""
    p = "XBIAS/"
    n = lambda dev, t: C.n(p + dev, t)
    blk = Block("XBIAS_BG")
    VA, VB, PG, NBS = n("XM1", "d"), n("XM2", "d"), n("XMD", "d"), n("XMNBP", "d")
    VBG, OBG = n("XM3", "d"), n("XMX", "g")
    NT1, NL1 = n("XA1/XMT", "d"), n("XA1/XM1", "d")
    NT2, NL2, X, VSEL, OVR = n("XA2/XMT", "d"), n("XA2/XM1", "d"), n("XMVR", "d"), n("XA2/XM2", "g"), n("XMVR", "g")
    NBNR, NBTR = n("XMBNR", "d"), n("XMBTR", "d")
    # PNPs: rows Q2 Q2 Q2 / Q2 Q1 Q2 / Q2 Q2 Q2, then Q3
    q = {k: pnp(C, p + f"XQ2{k}") for k in "ABCDEFGH"}
    q1, q3 = pnp(C, p + "XQ1"), pnp(C, p + "XQ3")
    pnp_rows = [[q["A"], q["B"], q["C"]], [q["D"], q1, q["E"]], [q["F"], q["G"], q["H"]], [q3]]
    rb = {k: res(C, p + f"XRBG2{k}_0", stem=f"RBG2{k}") for k in "ABCDEFGHIJ"}
    rb1 = res(C, p + "XRBG1_0", stem="RBG1")
    r_rows = [[rb["A"], rb["B"], rb["C"]], [rb["D"], rb1, rb["E"]], [rb["F"], rb["G"], rb["H"]], [rb["I"], rb["J"]]]
    # PG mirror: NBS VA PG VB VBG (two 2 um fingers each, L 4 um)
    mir = chain(C, [p + x for x in ("XM1", "XM2", "XM3", "XMD", "XMNBP")],
                ["VDD", NBS, "VDD", VA, "VDD", PG, "VDD", VB, "VDD", VBG, "VDD"], [PG] * 10, 2.0, "pmos",
                l=4.0, stem="BGMIR")
    ota_p_tail = mos(C, p + "XA1/XMT", nf=2, stem="OTAPT")
    ota_p_pair = chain(C, [p + "XA1/XM1", p + "XA1/XM2"], [NT1, NL1, NT1, OBG, NT1, OBG, NT1, NL1, NT1],
                       [VA, VA, VB, VB, VB, VB, VA, VA], 2.0, "pmos", l=2.0, stem="OTAPP")
    ota_p_load = chain(C, [p + "XA1/XM3", p + "XA1/XM4"], ["VSS", NL1, "VSS", OBG, "VSS", OBG, "VSS", NL1, "VSS"],
                       [NL1] * 8, 1.0, "nmos", l=2.0, stem="OTAPL")
    ota_n_tail = mos(C, p + "XA2/XMT", nf=2, stem="OTANT")
    ota_n_pair = chain(C, [p + "XA2/XM1", p + "XA2/XM2"], [NT2, NL2, NT2, OVR, NT2, OVR, NT2, NL2, NT2],
                       [X, X, VSEL, VSEL, VSEL, VSEL, X, X], 2.0, "nmos", l=1.0, stem="OTANP")
    ota_n_load = chain(C, [p + "XA2/XM3", p + "XA2/XM4"], ["VDD", NL2, "VDD", OVR, "VDD", OVR, "VDD", NL2, "VDD"],
                       [NL2] * 8, 1.0, "pmos", l=2.0, stem="OTANL")
    # V/R copies: 11 units of 4u/4u (two 2 um fingers each), gate OVR
    vr1 = chain(C, [p + "XMVR", p + "XMBTR", p + "XMBNR"],
                ["VDD", NBNR, "VDD", NBNR, "VDD", X, "VDD", NBTR, "VDD", NBNR, "VDD", NBNR, "VDD"],
                [OVR] * 12, 2.0, "pmos", l=4.0, stem="VRMIR1")
    vr2 = chain(C, [], ["VDD", NBNR, "VDD", NBNR, "VDD", NBNR, "VDD", NBNR, "VDD", NBNR, "VDD"],
                [OVR] * 10, 2.0, "pmos", l=4.0, stem="VRMIR2")
    singles_n = [mos(C, p + x, nf=nf, stem=x[1:]) for x, nf in
                 (("XMX", 1), ("XMSU", 1), ("XMSN", 4), ("XMSD", 1), ("XMOD", 1), ("XMNBD", 1))]
    singles_p = [mos(C, p + x, stem=x[1:]) for x in ("XMSP", "XMPD", "XMPD2")]
    tg_p = [mos(C, p + x, stem=x.replace("/", "")[1:]) for x in ("XTGI/XMP0", "XTGE/XMP0")]
    tg_n = [mos(C, p + x, stem=x.replace("/", "")[1:]) for x in ("XTGI/XMN0", "XTGE/XMN0")]
    sw_ref = [mos(C, p + "XMSBNR", nf=2, stem="SBNR"), mos(C, p + "XMSBTR", stem="SBTR")]
    caps = [mim(C, p + "XCC1_0"), mim(C, p + "XCC2_0")]
    rows = ([(caps, False)] + [(r, False) for r in r_rows] + [(r, False) for r in pnp_rows] +
            [([ota_p_load] + singles_n[:4], False), ([ota_p_tail, ota_p_pair], True), ([mir], True),
             (singles_p + tg_p, True), ([ota_n_tail, ota_n_pair] + singles_n[4:] + tg_n, False),
             ([ota_n_load] + sw_ref, True), ([vr1], True), ([vr2], True)])
    width = max(sum(q_.bbox.width() for q_ in r) + GAP * PITCH * len(r) for r, _ in rows)
    y = 0.0
    for prims, well in rows:
        y = centre_row(blk, prims, y, width, well=well) + PROW
    return blk


def timer(C):
    """FOLD_TIMER (revision 9/10): RC ramp, VCM comparator, gating logic.
    Matching: comparator pair (MNR VCM / MNP RAMP) and PMOS mirror (MPD diode /
    MPO) interdigitated ABBA; the ramp MIM and its three trim MIMs in one row
    (same orientation as the bank caps); tail + power-gate switch share a
    diffusion."""
    p = "XTMR/"
    n = lambda dev, t: C.n(p + dev, t)
    NM, OC, CT, NTL = n("XMPD", "d"), n("XMPO", "d"), n("XMNR", "s"), n("XMTL", "s")
    RAMP, TEN, NS = n("XMNP", "g"), n("XMTE", "g"), n("XMSW", "d")
    blk = Block("XTMR")
    pair = chain(C, [p + "XMNR", p + "XMNP"], [CT, NM, CT, OC, CT, OC, CT, NM, CT],
                 ["VCM", "VCM", RAMP, RAMP, RAMP, RAMP, "VCM", "VCM"], 1.0, "nmos", l=0.56, stem="TMRPAIR")
    mirror = chain(C, [p + "XMPD", p + "XMPO"], ["VDD", NM, "VDD", OC, "VDD", OC, "VDD", NM, "VDD"],
                   [NM] * 8, 1.0, "pmos", l=0.56, stem="TMRMIR")
    tail = chain(C, [p + "XMTL", p + "XMTE"], [CT, NTL, "VSS", NTL], ["BN", TEN, TEN], 2.0, "nmos", stem="TMRTAIL")
    sw = mos(C, p + "XMSW", nf=2, stem="TMRSW")
    rst = mos(C, p + "XMRST", stem="TMRRST")
    trims = [mos(C, p + f"XMT{k}", nf=1 << k, stem=f"TMRT{k}") for k in range(3)]

    def nand(q):
        Y, A, B, M = n(q + "XMPA", "d"), n(q + "XMPA", "g"), n(q + "XMPB", "g"), n(q + "XMNA", "s")
        pp = chain(C, [p + q + "XMPA", p + q + "XMPB"], ["VDD", Y, "VDD"], [A, B], 2.0, "pmos", stem="TMRNANDP")
        nn = chain(C, [p + q + "XMNA", p + q + "XMNB"], [Y, M, "VSS"], [A, B], 2.0, "nmos", stem="TMRNANDN")
        return pp, nn

    def inv(q):
        Y, A = n(q + "XMP0", "d"), n(q + "XMP0", "g")
        pp = chain(C, [p + q + "XMP0"], ["VDD", Y], [A], 2.0, "pmos", stem="TMRINVP")
        nn = chain(C, [p + q + "XMN0"], [Y, "VSS"], [A], 1.0, "nmos", stem="TMRINVN")
        return pp, nn
    gates = [nand(q) for q in ("XNG/", "XNS/", "XNP/", "XNA/")] + [inv(q) for q in ("XI1/", "XIP/", "XIA/")]
    # revision 12 (P2): R_TMR as fine-trim sections with gated shunts, then the fixed part
    rts = {k: res(C, p + f"XRTS{k}_0", stem=f"TMRS{k}") for k in range(5)}
    rth = {k: res(C, p + f"XRTH{k}_0", stem=f"TMRH{k}") for k in range(1, 5)}
    rth0a, rth0b = res(C, p + "XRTH0A_0", stem="TMRH0A"), res(C, p + "XRTH0B_0", stem="TMRH0B")
    rtf = res(C, p + "XRTMF_0", stem="TMRF")
    r_rows = [[rth[4]], [rth0a, rts[0]], [rth0b, rts[1]], [rth[1], rth[2]], [rth[3], rts[4]], [rts[2], rts[3], rtf]]
    tg_n = [mos(C, p + f"XTF{k}/XMN0", stem=f"TMRTGN{k}") for k in range(5)]
    tg_p = [mos(C, p + f"XTF{k}/XMP0", stem=f"TMRTGP{k}") for k in range(5)]
    if_n = [mos(C, p + f"XIF{k}/XMN0", stem=f"TMRIFN{k}") for k in range(5)]
    if_p = [mos(C, p + f"XIF{k}/XMP0", stem=f"TMRIFP{k}") for k in range(5)]
    brst = [mos(C, p + f"XMRT{k}", stem=f"TMRBR{k}") for k in range(3)]   # bottom-plate resets
    caps = [mim(C, p + x) for x in ("XCT_0", "XCT2_0", "XCT1_0", "XCT0_0")]
    rows = ([(caps, False)] + [(r, False) for r in r_rows] + [([tail, pair, rst] + trims, False),
            (brst + [g[1] for g in gates], False), (tg_n + if_n, False),
            ([mirror, sw] + [g[0] for g in gates], True), (tg_p + if_p, True)])
    width = max(sum(q.bbox.width() for q in r) + GAP * PITCH * len(r) for r, _ in rows)
    y = 0.0
    for prims, well in rows:
        y = centre_row(blk, prims, y, width, well=well) + PROW
    return blk


def cal_zero(C):
    """Revision 12: CAL_ZERO (coarse-offset calibration), HS_P and HS_N to VCM through two small
    transmission gates; the P-side gate left, the N-side gate right, mirror-symmetric."""
    p = "XCALZ/"
    blk = Block("XCALZ")
    n_row = [mos(C, p + "XTZP/XMN0", stem="CALZPN"), mos(C, p + "XTZN/XMN0", stem="CALZNN")]
    p_row = [mos(C, p + "XTZP/XMP0", stem="CALZPP"), mos(C, p + "XTZN/XMP0", stem="CALZNP")]
    rows = [(n_row, False), (p_row, True)]
    width = max(sum(q.bbox.width() for q in r) + GAP * PITCH * len(r) for r, _ in rows)
    y = 0.0
    for prims, well in rows:
        y = centre_row(blk, prims, y, width, well=well) + PROW
    return blk


def peak_trim(C):
    """Revision 13 (F4): PEAK_TRIM. The 127 units and the 16-unit bias diode (W_PTU / L_PTU, gate
    NPT) as finger pairs sharing VSS strips: pair slot i (1..63) belongs to group 6 - tz(i) (tz =
    trailing zeros), so every group's centroid is the array's centre; the diode's 8 pairs at the
    two ends, group 0's single unit last. Then the BT copies and the PMOS mirror, the cascodes and
    output switches, each group's steering and dump switches, the inverters (complements), and
    antenna diodes on the 14 control nets and on ACT_UG / ACT_UG_B (small gates)."""
    p = "XPTRIM/"
    n = lambda dev, t: C.n(p + dev, t)
    blk = Block("XPTRIM")
    NR, NPT = n("XMRB", "d"), n("XMDD", "d")
    MP, MN, MD = n("XMCP", "s"), n("XMCN", "s"), n("XMCD", "s")
    YP, YN = n("XMCP", "d"), n("XMCN", "d")
    AU, AUB = n("XMOP", "g"), n("XMDP", "g")
    NU = {k: n(f"XMI{k}", "d") for k in range(7)}
    ND = {k: n(f"XMDA{k}", "s") if n(f"XMDA{k}", "s") != NU[k] else n(f"XMDA{k}", "d") for k in range(7)}
    du = C.devs[p + "XMI0"]
    wu, lu = wf_um(du, 1), round(du["l"] * 1e6, 4)
    for k in range(7):
        C.d(p + f"XMI{k}")
    C.d(p + "XMDD")
    tz = lambda i: (i & -i).bit_length() - 1
    pairs = [NPT] * 4 + [NU[6 - tz(i)] for i in range(1, 64)] + [NPT] * 4
    rows_u, per = [], 36                       # two wide rows: the block fits above the timer
    for r in range(0, len(pairs), per):
        chunk = pairs[r:r + per]
        strips = ["VSS"]
        for d_ in chunk:
            strips += [d_, "VSS"]
        if r + per >= len(pairs):
            strips.append(NU[0])            # group 0: one unit at the very end
        rows_u.append(C.B.mos_chain("nmos", wu, lu, strips, [NPT] * (len(strips) - 1), tie="VSS",
                                    stem=f"PTU{r // per}"))
    nrb = C.devs[p + "XMRB"]["m"]
    rb = chain(C, [p + "XMRB"], [("VSS" if k % 2 == 0 else NR) for k in range(nrb + 1)], ["BT"] * nrb,
               wf_um(C.devs[p + "XMRB"], nrb), "nmos", stem="PTRB")
    wpm = wf_um(C.devs[p + "XMPD"], 2)
    pmir = chain(C, [p + "XMPD", p + "XMPM"], ["VDD", NR, "VDD", NPT, "VDD"], [NR] * 4, wpm, "pmos",
                 l=round(C.devs[p + "XMPD"]["l"] * 1e6, 4), stem="PTPM")
    cas = [mos(C, p + x, stem=f"PTC{x[-1]}") for x in ("XMCP", "XMCD", "XMCN")]
    wo = wf_um(C.devs[p + "XMOP"], 1)
    outp = chain(C, [p + "XMOP", p + "XMDP"], ["W_P", YP, "VDD"], [AU, AUB], wo, "nmos", stem="PTOP")
    outn = chain(C, [p + "XMDN", p + "XMON"], ["VDD", YN, "W_N"], [AUB, AU], wo, "nmos", stem="PTON")
    steer, dump, invn, invp = [], [], [], []
    for k in range(7):
        PB, NB = n(f"XMDA{k}", "g"), n(f"XMDB{k}", "g")
        steer.append(chain(C, [p + f"XMSP{k}", p + f"XMSN{k}"], [MP, NU[k], MN], [f"PTP{k}", f"PTN{k}"], 0.5,
                           "nmos", stem=f"PTS{k}"))
        dump.append(chain(C, [p + f"XMDA{k}", p + f"XMDB{k}"], [NU[k], ND[k], MD], [PB, NB],
                          wf_um(C.devs[p + f"XMDA{k}"], 1), "nmos", stem=f"PTD{k}"))
        for q, a_, y_ in (("XIP", f"PTP{k}", PB), ("XIN", f"PTN{k}", NB)):
            invp.append(chain(C, [p + f"{q}{k}/XMP0"], ["VDD", y_], [a_], wf_um(C.devs[p + f"{q}{k}/XMP0"], 1),
                              "pmos", stem=f"PTIP{k}"))
            invn.append(chain(C, [p + f"{q}{k}/XMN0"], [y_, "VSS"], [a_], wf_um(C.devs[p + f"{q}{k}/XMN0"], 1),
                              "nmos", stem=f"PTIN{k}"))
    # the 14 controls, and the timer-gated ACT_UG / ACT_UG_B, whose only gates here are the 0.5 um
    # output switches (a 52 um Metal2 run reached them before the drivers joined: ANT.16 ratio 410)
    diodes = [antenna(C, f"PT{s}{k}") for k in range(7) for s in "PN"] + [antenna(C, AU), antenna(C, AUB)]
    rows = ([(r, False) for r in ([u] for u in rows_u)] +
            [([rb] + cas + [outp, diodes[14], diodes[15], outn] + steer, False), (dump + diodes[:14], False),
             (invn, False),
             ([pmir] + invp, True)])
    width = max(sum(q.bbox.width() for q in r) + GAP * PITCH * len(r) for r, _ in rows)
    y = 0.0
    for prims, well in rows:
        y = centre_row(blk, prims, y, width, well=well) + PROW
    return blk


def graft(dst, src, x, y):
    """Copy block src into dst with its bbox bottom-left at (x, y) (um, snapped)."""
    import math
    bb = src.bbox()
    dx = math.ceil((x - bb.left) / PITCH - 1e-9)
    dy = math.ceil((y - bb.bottom) / PITCH - 1e-9)
    for p, ix, iy, m in src.items:
        dst.put(p, ix + dx, iy + dy, m)
    for w in src.wells:
        dst.wells.append(w.moved(dx * PITCH, dy * PITCH))
    return bb.top + dy * PITCH


RECIPES = {"XBIAS": bias, "XBIAS_BG": bandgap, "XCALZ": cal_zero, "XPTRIM": peak_trim, "XBANK": bank, "XLATCH": latch, "XINT": integrator, "XDAC": dac, "XTMR": timer,
           "XBUFP": lambda C: unity_buffer(C, "XBUFP/"), "XBUFN": lambda C: unity_buffer(C, "XBUFN/")}
