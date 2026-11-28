# Analogue macro at the core's bottom-left corner, mirrored (MY): its pad-rich
# left/top edges face the digital core, its bias/reference pins (bottom edge)
# face the cell's bottom edge, and the supply stubs of its original right edge
# face the cell's left edge (VDDA/VSSA pins, analog_supply.tcl).
place_macro -macro_name analog -location {20.16 20.16} -orientation MY
