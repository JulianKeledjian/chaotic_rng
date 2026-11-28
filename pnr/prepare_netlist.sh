#!/usr/bin/env bash
# Build the ORFS input netlist (SYNTH_NETLIST_FILES) from the verified
# revision-11 mapped netlist (scripts/synth_digital.py --gf180, checked by
# scripts/validate_mapped_digital.py) plus the RTL wrapper (two reset-sync flops).
# Run from OpenRoadUbuntu/:  bash work/chaotic_rng/pnr/prepare_netlist.sh
set -euo pipefail
./run.sh bash -lc '
set -e
L=$PDK_ROOT/$PDK/libs.ref/gf180mcu_fd_sc_mcu9t5v0/lib/gf180mcu_fd_sc_mcu9t5v0__tt_025C_3v30.lib
C=gf180mcu_fd_sc_mcu9t5v0
cd /work/chaotic_rng
cat > /tmp/prep.ys <<EOF
read_liberty -lib $L
read_liberty -lib layout/pass4/CHAOTIC_RNG_ANALOG.lib
read_verilog results/digital_synthesis_gf180/digital_synth.v
read_verilog rtl/system/chaotic_rng_macro.v
hierarchy -top chaotic_rng_macro
proc; opt_clean; simplemap
dfflibmap -liberty $L
abc -liberty $L
flatten
setundef -zero
hilomap -singleton -hicell ${C}__tieh Z -locell ${C}__tiel ZN
splitnets
opt_clean -purge
insbuf -buf ${C}__buf_2 I Z
opt_clean -purge
check -assert
stat -liberty $L
write_verilog -noexpr -noattr -nohex -nodec pnr/chaotic_rng_macro_netlist.v
EOF
/opt/orfs/tools/install/yosys/bin/yosys -q -l pnr/prepare_netlist.log /tmp/prep.ys
'
grep -E "Chip area|cells$" work/chaotic_rng/pnr/prepare_netlist.log | tail -3
