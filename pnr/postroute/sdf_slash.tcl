define_corners ss
read_liberty -corner ss /opt/orfs/flow/platforms/gf180/lib/gf180mcu_fd_sc_mcu9t5v0__ss_125C_3v00.lib.gz
read_liberty -corner ss /work/chaotic_rng/results/post_route/CHAOTIC_RNG_ANALOG_ss.lib
read_db /work/chaotic_rng/pnr/postroute/6_final.odb
read_sdc /work/chaotic_rng/pnr/postroute/6_final.sdc
read_spef -corner ss /work/chaotic_rng/pnr/postroute/6_final.spef
set_propagated_clock [all_clocks]
write_sdf -scene ss -divider / -include_typ -no_timestamp /work/chaotic_rng/results/post_route/routed_ss_slash.sdf
