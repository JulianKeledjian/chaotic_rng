#!/usr/bin/env bash
# Build an ngspice d_cosim shared library from Verilog using Verilator.
# Usage: build_vlng.sh OUT.so TOP_MODULE file.v [more.v ...]
# Equivalent to ngspice's scripts/vlnggen, which fails with Verilator 5.x
# because ngspice lowercases its "--Mdir" option. Ports must be <= 31 bits:
# the ngspice shim builds bit masks with 32-bit integer shifts.
set -euo pipefail
out=$(realpath -m "$1"); top=$2; shift 2
SRC=/usr/share/ngspice/scripts/src
obj=$(mktemp -d "${out%.so}_obj.XXXX"); hdr="$obj/ports"; mkdir -p "$hdr"
verilator -Wno-fatal -Wno-lint -Wno-style -Mdir "$obj" --prefix Vlng --top-module "$top" --cc "$@" >/dev/null
for pair in INOUT:inouts IN:inputs OUT:outputs; do
  k=${pair%%:*}; f="$hdr/${pair##*:}.h"
  echo "/* Generated */" > "$f"
  (grep -E "VL_${k}(8|16|32|64|W)?\(" "$obj/Vlng.h" || true) | sed -E "s/.*VL_${k}(8|16|32|64|W)?\(&([^,]+),(.*)\);.*/VL_DATA(32\1,\2,\3)/" >> "$f"
done
verilator -Wno-fatal -Wno-lint -Wno-style -Mdir "$obj" --prefix Vlng --top-module "$top" --CFLAGS "-I$hdr -I$SRC -fpic -O2" --cc --build --exe -j 8 \
  $SRC/verilator_main.cpp $SRC/verilator_shim.cpp "$@" >"$obj/build.log" 2>&1 || { tail -30 "$obj/build.log"; exit 1; }
g++ --shared "$obj"/verilator_shim.o "$obj"/verilated.o "$obj"/verilated_threads.o "$obj"/Vlng__ALL.a -pthread -o "$out"
cp "$hdr"/inputs.h "${out%.so}.inputs.h"; cp "$hdr"/outputs.h "${out%.so}.outputs.h"
echo "built $out"
