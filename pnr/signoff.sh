#!/usr/bin/env bash
# Sign-off of the chaotic_rng_macro hard macro (run from OpenRoadUbuntu/ after the ORFS flow):
#   bash work/chaotic_rng/pnr/signoff.sh            (SKIP_DRC=1 for CDL + LVS only)
# 1. CDL of the routed design (write_cdl; masters = std-cell CDL + analogue LVS reference)
# 2. hierarchical (deep) KLayout LVS of 6_final.gds against that CDL; separate
#    VDD/VSS and VDDA/VSSA pins, so a digital-analogue supply short fails it
# 3. KLayout DRC (all decks except density; density/fill is the integrator's) and antenna
# 4. ORFS abstract (LEF + timing model) for the integrator; do-generate_abstract
#    writes it from the routed results without re-making them (generate_abstract
#    once rebuilt the whole flow from synthesis after DRC/LVS had run)
set -uo pipefail
B=work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base
S=work/chaotic_rng/pnr/signoff
mkdir -p $S
./run.sh bash -lc '
set -e
B=/work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base; S=/work/chaotic_rng/pnr/signoff
# CDL masters (the PDK SPICE writes transistors as X subcircuit calls, which
# KLayout does not extract as devices). Its antenna-cell diode lines use
# positional area/perimeter, which KLayout rejects: rewrite them as named parameters.
python3 /work/chaotic_rng/pnr/cdl_fix.py $PDK_ROOT/$PDK/libs.ref/gf180mcu_fd_sc_mcu9t5v0/cdl/gf180mcu_fd_sc_mcu9t5v0.cdl $S/sc_fixed.cdl
SC=$S/sc_fixed.cdl
A=/work/chaotic_rng/layout/pass4/CHAOTIC_RNG_ANALOG.spice
cat > /tmp/cdl.tcl <<EOF
read_db $B/6_final.odb
write_cdl -include_fillers -masters "$SC $A" $S/chaotic_rng_macro_top_raw.cdl
EOF
openroad -no_init -exit /tmp/cdl.tcl > $S/cdl.log 2>&1
# The LEF has no VNW/VPW pins, so write_cdl leaves the wells unconnected; the
# layout ties them to VDD/VSS through the tap cells. Fillers are included:
# their masters are defined in the CDL, so LVS (align) keeps them as circuits.
python3 /work/chaotic_rng/pnr/cdl_wells.py $SC $A $S/chaotic_rng_macro_top_raw.cdl $S/chaotic_rng_macro_top.cdl $S/sc_lvs.cdl >> $S/cdl.log
cat $S/sc_lvs.cdl $A $S/chaotic_rng_macro_top.cdl > $S/chaotic_rng_macro.cdl
' || { echo "CDL failed"; tail -5 $S/cdl.log; exit 1; }
echo "CDL: $(grep -c '^X' $S/chaotic_rng_macro_top.cdl) instances"
./run.sh bash -lc "D=\$PDK_ROOT/\$PDK/libs.tech/klayout/tech/lvs; R=/work/chaotic_rng/pnr/signoff/lvs; rm -rf \$R; mkdir -p \$R; python3 \$D/run_lvs.py --layout=/work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base/6_final.gds --netlist=/work/chaotic_rng/pnr/signoff/chaotic_rng_macro.cdl --variant=D --run_dir=\$R --topcell=chaotic_rng_macro --combine --run_mode=deep --top_lvl_pins" > $S/lvs.log 2>&1
echo "LVS: $(grep -h "Netlists match\|don't match" $S/lvs.log | sed 's/.*: //' | head -1)"
if [ -n "${SKIP_DRC:-}" ]; then exit 0; fi   # SKIP_DRC=1: CDL + LVS only
./run.sh bash -lc "D=\$PDK_ROOT/\$PDK/libs.tech/klayout/tech/drc; klayout -b -r \$D/gf180mcu.drc -rd input=/work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base/6_final.gds -rd report=/work/chaotic_rng/pnr/signoff/drc.lyrdb -rd variant=D -rd run_mode=deep -rd decks=all,-density,-antenna -rd topcell=chaotic_rng_macro -rd verbose=false" > $S/drc.log 2>&1
./run.sh bash -lc "D=\$PDK_ROOT/\$PDK/libs.tech/klayout/tech/drc; klayout -b -r \$D/gf180mcu.drc -rd input=/work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base/6_final.gds -rd report=/work/chaotic_rng/pnr/signoff/antenna.lyrdb -rd variant=D -rd run_mode=deep -rd decks=antenna -rd topcell=chaotic_rng_macro -rd verbose=false" > $S/antenna.log 2>&1
python3 - "$S" <<'PY'
import re, sys, collections
for name in ("drc", "antenna"):
    t = open(f"{sys.argv[1]}/{name}.lyrdb").read()
    c = re.findall(r"<item>.*?<category>.?([^<']+).?</category>", t, re.S)
    print(f"{name.upper()}: {len(c)} {dict(collections.Counter(c).most_common(8))}")
PY
./run.sh bash -lc 'cd $ORFS_HOME/flow && make WORK_HOME=/work/chaotic_rng/pnr/run DESIGN_CONFIG=/work/chaotic_rng/pnr/config.mk do-generate_abstract' > $S/abstract.log 2>&1
ls work/chaotic_rng/pnr/run/results/gf180/chaotic_rng/base/ | grep -E "chaotic_rng_macro\.(lef|lib)" || tail -5 $S/abstract.log
