#!/usr/bin/env bash
# DRC + LVS of out/<CELL>.gds against out/<CELL>.spice (run from OpenRoadUbuntu/).
set -uo pipefail
CELL=$1
G=work/chaotic_rng/layout/gen/out
make drc GDS=$G/$CELL.gds TOP=$CELL > $G/${CELL}_drc.log 2>&1
python3 - "$G/$CELL.lyrdb" <<'PY'
import re, sys, collections
t = open(sys.argv[1]).read()
c = re.findall(r"<item>.*?<category>.?([^<']+).?</category>.*?<values>(.*?)</values>", t, re.S)
print("DRC", sum(1 for _ in c), dict(collections.Counter(x for x, _ in c)))
for x, v in c[:6]:
    print("  ", x, re.sub(r"\s+", " ", v)[:140])
PY
./run.sh bash -lc "D=\$PDK_ROOT/\$PDK/libs.tech/klayout/tech/lvs; R=/work/chaotic_rng/layout/gen/out/${CELL}_lvs; rm -rf \$R; mkdir -p \$R; python3 \$D/run_lvs.py --layout=/work/chaotic_rng/layout/gen/out/$CELL.gds --netlist=/work/chaotic_rng/layout/gen/out/$CELL.spice --variant=D --run_dir=\$R --topcell=$CELL --combine --run_mode=flat" > $G/${CELL}_lvs.log 2>&1
grep -h "Netlists match\|don't match\|ERROR" $G/${CELL}_lvs.log | sed 's/.*: //' | head -3
