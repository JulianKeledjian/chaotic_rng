# OpenROAD GUI with timing for the routed chaotic_rng_macro, one corner at a time.
#
#   cd OpenRoadUbuntu
#   ./run.sh bash -lc 'GUI_CORNER=ss openroad -gui /work/chaotic_rng/pnr/gui/timing_gui.tcl'   (ss | tt | ff)
#
# Why not `make gui_final`: in this OpenROAD build the GUI's slack chart
# segfaults (gui::STAGuiInterface::getGroupPathsNames -> sta::Scene::sdc) when
# several corners are defined, which the flow now does (CORNERS = wc tc bc).
# A single-corner session avoids it. Parasitics: the per-corner extraction
# from scripts/validate_post_route.py (results/post_route/routed_<corner>.spef),
# so the figures match results/post_route/TIMING.md.
set corner [expr {[info exists ::env(GUI_CORNER)] ? $::env(GUI_CORNER) : "ss"}]
array set lib {ss ss_125C_3v00 tt tt_025C_3v30 ff ff_n40C_3v60}
array set tag {ss wc tt tc ff bc}
if {![info exists lib($corner)]} { error "GUI_CORNER must be ss, tt or ff" }
set W /work/chaotic_rng
read_liberty /opt/orfs/flow/platforms/gf180/lib/gf180mcu_fd_sc_mcu9t5v0__$lib($corner).lib.gz
read_liberty $W/layout/pass4/CHAOTIC_RNG_ANALOG_$tag($corner).lib
read_db $W/pnr/run/results/gf180/chaotic_rng/base/6_final.odb
read_sdc $W/pnr/run/results/gf180/chaotic_rng/base/6_final.sdc
set spef $W/results/post_route/routed_$corner.spef
if {![file exists $spef]} { set spef $W/pnr/run/results/gf180/chaotic_rng/base/6_final.spef }
read_spef $spef
set_propagated_clock [all_clocks]
puts "chaotic_rng_macro timing: corner $corner ($lib($corner)), parasitics [file tail $spef]"
report_worst_slack -max -digits 3
report_worst_slack -min -digits 3
if {[gui::enabled]} {
  gui::set_title "chaotic_rng_macro: $corner"
  gui::select_chart "Endpoint Slack"
  gui::update_timing_report
}
