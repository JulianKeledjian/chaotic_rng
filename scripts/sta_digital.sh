#!/usr/bin/env bash
# Pre-layout timing assessment of chaotic_rng_digital_top (docs/AUDIT_2026-11.md §4).
#
#   scripts/sta_digital.sh [period_ns]      (default 20 ns = 50 MHz)
#
# Runs inside the existing ic-design image (OpenSTA, OpenROAD, native Yosys);
# it never builds or pulls an image. Three netlists, tt_025C_3v30 and
# ss_125C_3v00 libraries:
#   1. the area-mapped netlist of scripts/synth_digital.py --gf180;
#   2. a timing-driven remap (abc -D <period>);
#   3. (2) after OpenROAD repair_design + repair_timing (buffering, sizing,
#      cloning). No placement: wires have no parasitics, so post-layout timing
#      will be worse.
# Reports: results/sta/. Asynchronous inputs (SPI, latch rails, reset) are
# false paths; they are synchronised in the RTL.
set -euo pipefail
period=${1:-20}
here=$(cd "$(dirname "$0")/.." && pwd)            # work/chaotic_rng
work=$(dirname "$here")                            # mounted as /work
image=${IMAGE:-ic-design:latest}
out=$here/results/sta; tmp=$here/build/sta
mkdir -p "$out" "$tmp"
[[ -f $here/results/digital_synthesis_gf180/digital_synth.v ]] || { echo "run scripts/synth_digital.py --gf180 first"; exit 1; }
pdk=$(python3 -c "import json;print(json.load(open('$here/netlists/digital_gf180mcu/analog_manifest.json'))['pdk_path'])")
lib=$pdk/libs.ref/gf180mcu_fd_sc_mcu9t5v0
cp "$lib/lib/gf180mcu_fd_sc_mcu9t5v0__tt_025C_3v30.lib" "$tmp/tt.lib"
cp "$lib/lib/gf180mcu_fd_sc_mcu9t5v0__ss_125C_3v00.lib" "$tmp/ss.lib"
cp "$lib/techlef/gf180mcu_fd_sc_mcu9t5v0__nom.tlef" "$tmp/tech.tlef"
cp "$lib/lef/gf180mcu_fd_sc_mcu9t5v0.lef" "$tmp/cells.lef"
# OpenSTA's Verilog reader does not accept `signed` port declarations.
sed 's/\bsigned //' "$here/results/digital_synthesis_gf180/digital_synth.v" > "$tmp/area.v"
sed -e "s|abc -liberty |abc -D $((period*1000)) -liberty |" \
    -e "s|results/digital_synthesis_gf180/digital_synth.v|build/sta/timing.v|" -e "/write_json/d" \
    "$here/results/digital_synthesis_gf180/synth.ys" > "$tmp/timing.ys"
constraints="create_clock -name clk -period $period [get_ports clk]
set_input_delay 0 -clock clk [delete_from_list [all_inputs] [get_ports clk]]
set_output_delay 0 -clock clk [all_outputs]
set_false_path -from [get_ports {spi_sclk_i spi_cs_n_i spi_mosi_i latch_p_i latch_n_i rst_n}]"
for corner in tt ss; do
  for netlist in area timing; do
    cat > "$tmp/${netlist}_$corner.tcl" <<EOF
read_liberty /work/chaotic_rng/build/sta/$corner.lib
read_verilog /work/chaotic_rng/build/sta/$netlist.v
link_design chaotic_rng_digital_top
$constraints
report_worst_slack -max -digits 3
report_tns -digits 3
report_checks -path_delay max -digits 3
EOF
  done
  cat > "$tmp/repair_$corner.tcl" <<EOF
read_lef /work/chaotic_rng/build/sta/tech.tlef
read_lef /work/chaotic_rng/build/sta/cells.lef
read_liberty /work/chaotic_rng/build/sta/$corner.lib
read_verilog /work/chaotic_rng/build/sta/timing.v
link_design chaotic_rng_digital_top
$constraints
set_wire_rc -signal -layer Metal2
set_wire_rc -clock -layer Metal3
repair_design
repair_timing -setup -setup_margin 0
report_worst_slack -max -digits 3
report_tns -digits 3
report_checks -path_delay max -digits 3 -format end -group_path_count 20
report_checks -path_delay max -digits 3
report_design_area
EOF
done
run() { docker run --rm --network=none --security-opt label=disable -v "$work:/work" -w /work/chaotic_rng "$image" bash -lc "$1"; }
run "/opt/orfs/tools/install/yosys/bin/yosys -q -T -s build/sta/timing.ys -l build/sta/timing.log >/dev/null && sed -i 's/\bsigned //' build/sta/timing.v" >/dev/null 2>&1
for corner in tt ss; do
  for netlist in area timing; do
    run "sta -no_init -exit build/sta/${netlist}_$corner.tcl" > "$out/${netlist}_$corner.rpt" 2>&1 &
  done
  run "openroad -no_init -exit build/sta/repair_$corner.tcl" > "$out/repair_$corner.rpt" 2>&1 &
done
wait
{
  echo "period $period ns (pre-layout, no wire parasitics)"
  for corner in tt ss; do
    for stage in area timing repair; do
      printf "%-3s %-7s %s\n" "$corner" "$stage" "$(grep -m1 '^worst slack' "$out/${stage}_$corner.rpt" || echo 'no result')"
    done
  done
} | tee "$out/summary.txt"
