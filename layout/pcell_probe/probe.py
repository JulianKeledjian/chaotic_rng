# Headless PCell access probe: list PDK libraries/PCells, instantiate a few, write GDS.
import pya
OUT = "/work/chaotic_rng/layout/pcell_probe"
libs = [n for n in pya.Library.library_names() if "gf180" in n.lower()]
print("libraries:", libs)
for name in libs:
    lib = pya.Library.library_by_name(name)
    decls = [lib.layout().pcell_declaration(i).name() for i in lib.layout().pcell_ids()]
    print(f"  {name}: {len(decls)} PCells: {', '.join(sorted(decls))}")
ly = pya.Layout(); ly.dbu = 0.001
top = ly.create_cell("PCELL_PROBE")
want = [("gf180mcu_klayoutapi", "nfet", {"w": 4.0, "l": 0.28, "nf": 2, "volt": "3.3V", "bulk": "Bulk Tie"}),
        ("gf180mcu_klayoutapi", "pfet", {"w": 4.0, "l": 0.28, "nf": 2, "volt": "3.3V", "bulk": "Bulk Tie"}),
        ("gf180mcu_klayoutapi", "cap_mim", {"l": 10.0, "w": 10.0, "mim_option": "MIM-B", "metal_level": "M5"}),
        ("gf180mcu_klayoutapi", "ppolyf_u_high_Rs_resistor", {"l": 2.0, "w": 1.0}),
        ("gf180mcu_klayoutapi", "sc_diode", {"pcmpgr": 1}),
        ("gf180mcu", "nfet", {}), ]
for lname, pname, _ in want[:4]:
    d = pya.Library.library_by_name(lname).layout().pcell_declaration(pname)
    print(f"  params {pname}:", ", ".join(f"{q.name}={q.default!r}" for q in d.get_parameters() if q.name not in ("area", "perim")))
x = 0
for lname, pname, params in want:
    lib = pya.Library.library_by_name(lname)
    if lib is None or lib.layout().pcell_declaration(pname) is None:
        print(f"  {lname}/{pname}: NOT FOUND"); continue
    decl = lib.layout().pcell_declaration(pname)
    known = {p.name for p in decl.get_parameters()}
    bad = set(params) - known
    if bad:
        print(f"  {lname}/{pname}: unknown params {bad}; available: {sorted(known)[:25]}"); continue
    cell = ly.create_cell(pname, lname, params)
    if cell is None:
        print(f"  {lname}/{pname}: create failed"); continue
    n = sum(1 for li in ly.layer_indexes() for _ in cell.begin_shapes_rec(li))
    bb = cell.dbbox()
    if n == 0:
        print(f"  {lname}/{pname} {params}: EMPTY cell (not inserted)")
        ly.delete_cell(cell.cell_index()); continue
    top.insert(pya.DCellInstArray(cell.cell_index(), pya.DTrans(x - bb.left, -bb.bottom)))
    x += bb.width() + 5
    print(f"  {lname}/{pname} {params}: {bb.width():.2f} x {bb.height():.2f} um, {n} shapes")
ly.write(f"{OUT}/pcell_probe.gds"); print("wrote pcell_probe.gds")
