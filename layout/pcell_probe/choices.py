import pya
lib = pya.Library.library_by_name("gf180mcu_klayoutapi")
for p in ("nfet", "cap_mim", "sc_diode"):
    d = lib.layout().pcell_declaration(p)
    for q in d.get_parameters():
        try:
            ch = list(zip(q.choice_descriptions(), q.choice_values()))
        except Exception as e:
            ch = str(e)
        print("CHOICE", p, q.name, "default", repr(q.default), ch)
