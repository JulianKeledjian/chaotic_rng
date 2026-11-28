import pya
src = "/opt/pdk/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu9t5v0/gds/gf180mcu_fd_sc_mcu9t5v0.gds"
ly = pya.Layout(); ly.read(src)
keep = "gf180mcu_fd_sc_mcu9t5v0__nand2_1"
out = pya.Layout(); out.dbu = ly.dbu
top = out.create_cell("ONE")
c = out.create_cell(keep); c.copy_tree(ly.cell(keep))
top.insert(pya.CellInstArray(c.cell_index(), pya.Trans()))
out.write("/work/chaotic_rng/pnr/signoff/cellcheck/one.gds")
