# Power network for chaotic_rng_macro.
#   Digital VDD/VSS: core ring (horizontal sides Metal5, vertical sides Metal4)
#   extended to the cell boundary, Metal1 rails, Metal4/Metal5 straps; pins on
#   Metal4/Metal5 at the boundary.
#   Analogue VDDA/VSSA: the macro's own VDD/VSS ring, brought to the cell's
#   left edge by analog_supply.tcl (POST_PDN_TCL). Not part of the CORE domain.
add_global_connection -net {VDDA} -inst_pattern {^analog$} -pin_pattern {^VDD$} -power
add_global_connection -net {VSSA} -inst_pattern {^analog$} -pin_pattern {^VSS$} -ground
add_global_connection -net {VDD} -inst_pattern {^(?!analog$).*} -pin_pattern {^VDD$} -power
add_global_connection -net {VDD} -inst_pattern {^(?!analog$).*} -pin_pattern {^VNW$}
add_global_connection -net {VSS} -inst_pattern {^(?!analog$).*} -pin_pattern {^VSS$} -ground
add_global_connection -net {VSS} -inst_pattern {^(?!analog$).*} -pin_pattern {^VPW$}
global_connect
set_voltage_domain -name {CORE} -power {VDD} -ground {VSS}
define_pdn_grid -name {block} -voltage_domains {CORE} -pins {Metal4 Metal5}
add_pdn_ring -grid {block} -layers {Metal5 Metal4} -widths {5.0} -spacings {2.0} -core_offsets {2.0} -extend_to_boundary
add_pdn_stripe -grid {block} -layer {Metal1} -width {0.900} -pitch {5.040} -offset {0} -followpins
add_pdn_stripe -grid {block} -layer {Metal4} -width {4.480} -spacing {0.56} -pitch {44.8} -offset {22.4} -extend_to_core_ring
add_pdn_stripe -grid {block} -layer {Metal5} -width {4.480} -pitch {89.6} -offset {44.8} -extend_to_core_ring
# plain via stacks: the platform's -ongrid/-split_cuts variant generated 13,120 off-grid,
# wrong-size Via2/Via3 (KLayout V2.1/V3.1/OFFGRID)
add_pdn_connect -grid {block} -layers {Metal1 Metal4}
add_pdn_connect -grid {block} -layers {Metal4 Metal5}
