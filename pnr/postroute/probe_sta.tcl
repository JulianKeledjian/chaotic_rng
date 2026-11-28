define_corners ss ff
read_liberty -corner ss /opt/orfs/flow/platforms/gf180/lib/gf180mcu_fd_sc_mcu9t5v0__ss_125C_3v00.lib.gz
read_liberty -corner ff /opt/orfs/flow/platforms/gf180/lib/gf180mcu_fd_sc_mcu9t5v0__ff_n40C_3v60.lib.gz
foreach c {ss ff} { read_liberty -corner $c /work/chaotic_rng/pnr/postroute/CHAOTIC_RNG_ANALOG_$c.lib }
read_db /work/chaotic_rng/pnr/postroute/6_final.odb
read_sdc /work/chaotic_rng/pnr/postroute/6_final.sdc
foreach c {ss ff} { read_spef -corner $c /work/chaotic_rng/pnr/postroute/6_final.spef }
set_propagated_clock [all_clocks]
set p [lindex [find_timing_paths -scenes ss -path_delay max -group_path_count 1] 0]
puts "props: slack=[get_property $p slack] start=[get_full_name [get_property $p startpoint]] end=[get_full_name [get_property $p endpoint]]"
catch {puts "arrival=[get_property $p arrival]"} e; puts $e
catch {puts "data_arrival=[get_property $p data_arrival_time]"} e; puts $e
set pin [get_pins analog/PC_B]
puts "dir [get_property $pin direction] name [get_property $pin name]"
set q [find_timing_paths -through $pin -scenes ss -path_delay max -unconstrained -group_path_count 1]
puts "n=[llength $q]"
if {[llength $q]} { catch {puts "arr=[get_property [lindex $q 0] arrival]"} e; puts $e; catch {puts "slack=[get_property [lindex $q 0] slack]"} e; puts $e }
report_checks -through $pin -scenes ss -unconstrained -format end
report_checks -through $pin -scenes ss -unconstrained -path_delay min -format full -digits 3
