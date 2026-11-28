#!/usr/bin/env bash
# Usage (from OpenRoadUbuntu/): bash work/chaotic_rng/layout/gen/macro_checks.sh
# Full rebuild + checks of the analogue macro (run from OpenRoadUbuntu/)
set -u
G=work/chaotic_rng/layout/gen/out; P=work/chaotic_rng/layout/pass4
timeout 3600 ./run.sh bash -lc 'QT_QPA_PLATFORM=offscreen klayout -e -z -nc -r /work/chaotic_rng/layout/gen/build.py -rd target=TOP' 2>&1 | tail -1 | python3 -c "import sys,json;j=json.loads(sys.stdin.read());print('build',j['bbox_um'],'nets',j['nets_routed'],'failed',j['failed'])"
bash work/chaotic_rng/layout/gen/check.sh CHAOTIC_RNG_ANALOG 2>&1 | tail -2
./run.sh bash -lc 'D=$PDK_ROOT/$PDK/libs.tech/klayout/tech/drc; klayout -b -r $D/gf180mcu.drc -rd input=/work/chaotic_rng/layout/gen/out/CHAOTIC_RNG_ANALOG.gds -rd report=/work/chaotic_rng/layout/gen/out/CHAOTIC_RNG_ANALOG_ant.lyrdb -rd variant=${PDK#gf180mcu} -rd run_mode=deep -rd decks=antenna -rd topcell=CHAOTIC_RNG_ANALOG -rd verbose=false' > $G/ant.log 2>&1
python3 -c "import re;print('ANTENNA',len(re.findall(r'<item>',open('$G/CHAOTIC_RNG_ANALOG_ant.lyrdb').read())))"
bash work/chaotic_rng/layout/gen/lvs_pins.sh CHAOTIC_RNG_ANALOG pins 2>&1 | grep -m1 match
cp $G/CHAOTIC_RNG_ANALOG.spice $G/CHAOTIC_RNG_ANALOG.json $P/
./run.sh bash -lc 'klayout -b -r /work/chaotic_rng/layout/gen/abstract.py' 2>&1 | tail -1
make drc GDS=$P/CHAOTIC_RNG_ANALOG.gds TOP=CHAOTIC_RNG_ANALOG > /dev/null 2>&1
python3 -c "import re;print('DRC delivered GDS',len(re.findall(r'<item>',open('$P/CHAOTIC_RNG_ANALOG.lyrdb').read())))"
