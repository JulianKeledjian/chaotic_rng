import pya
ly=pya.Layout(); ly.read("/opt/orfs/flow/platforms/gf180/gds/9t/gf180mcu_fd_sc_mcu9t5v0__antenna.gds")
c=ly.top_cell(); print(c.name)
for li in ly.layer_indexes():
    r=pya.Region(c.begin_shapes_rec(li))
    if not r.is_empty(): print(ly.get_info(li), r.count(), r.bbox())
