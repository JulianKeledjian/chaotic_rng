#!/usr/bin/env bash
# LVS with top-level pins: lvs_pins.sh <reference stem> <run tag>
REF=$1; TAG=$2
./run.sh bash -lc "D=\$PDK_ROOT/\$PDK/libs.tech/klayout/tech/lvs; R=/work/chaotic_rng/layout/gen/out/lvs_$TAG; rm -rf \$R; mkdir -p \$R; python3 \$D/run_lvs.py --layout=/work/chaotic_rng/layout/gen/out/CHAOTIC_RNG_ANALOG.gds --netlist=/work/chaotic_rng/layout/gen/out/$REF.spice --variant=D --run_dir=\$R --topcell=CHAOTIC_RNG_ANALOG --combine --run_mode=flat --top_lvl_pins > \$R/run.log 2>&1; grep -h 'match' \$R/run.log | sed 's/.*: //'; grep -o 'SUBCKT CHAOTIC_RNG_ANALOG.\{0,100\}' \$R/*.cir"
