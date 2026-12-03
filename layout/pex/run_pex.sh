#!/usr/bin/env bash
# Post-layout netlist of the analogue macro (run from OpenRoadUbuntu/ after
# layout/gen/macro_checks.sh):
#   bash work/chaotic_rng/layout/pex/run_pex.sh
# 1. Magic extraction of layout/pass4/CHAOTIC_RNG_ANALOG.gds (extract.tcl):
#    devices, C to substrate and coupling C, no wire R
# 2. netgen: extracted devices against the LVS reference (connectivity check)
# 3. layout/pex/chaotic_rng_analog_pex.spice (build_pex_netlist.py), the
#    drop-in post-layout netlist for characterize_gf180.py (RNG_ANALOG_NETLIST)
#    and validate_digital_system.py (--analog-netlist)
set -euo pipefail
P=work/chaotic_rng/layout/pex
./run.sh bash -lc 'cd /work/chaotic_rng/layout/pex && rm -rf ext && magic -dnull -noconsole -rcfile $PDK_ROOT/$PDK/libs.tech/magic/gf180mcuD.magicrc extract.tcl' > $P/extract.log 2>&1
python3 - <<'PY'
# device-only netlists in one style for netgen
import re
P = "work/chaotic_rng/layout/pex"
def logical(t):
    out = []
    for l in t.splitlines():
        if l.startswith("+") and out: out[-1] += " " + l[1:].strip()
        else: out.append(l)
    return out
out = []
for l in logical(open(f"{P}/CHAOTIC_RNG_ANALOG_pex_raw.spice").read()):
    l = l.split(";")[0].rstrip(); f = l.split()
    if not f: continue
    if f[0].lower() == ".subckt": out.append(".subckt CHAOTIC_RNG_ANALOG " + " ".join(f[2:])); continue
    if f[0].lower().startswith(".ends"): out.append(".ends"); continue
    if f[0][0] in "XD" and not ("cap_mim" in l and f[1] == f[2] == "VSS"):
        # revision 12: Magic names every vertical PNP pnp_10p00x00p42 (no emitter-size
        # distinction); all of this macro's are pnp_10p00x10p00 (KLayout LVS checks the size)
        out.append(re.sub(r"\bVSUBS\b", "VSS", l).replace("pnp_10p00x00p42", "pnp_10p00x10p00"))
open(f"{P}/ext_devices.spice", "w").write("\n".join(out) + "\n")
out = []
for l in logical(open("work/chaotic_rng/layout/pass4/CHAOTIC_RNG_ANALOG.spice").read()):
    f = l.split()
    if not f or f[0].startswith("*"): continue
    if f[0].lower() == ".subckt": out.append(l); continue
    if f[0].lower().startswith(".ends"): out.append(".ends"); continue
    p = dict(x.split("=") for x in f if "=" in x)
    if f[0][0] == "M":
        out += [f"X{f[0]}_{k} {' '.join(f[1:6])} w={p['w']} l={p['l']}" for k in range(int(p.get("m", "1")))]
    elif f[0][0] == "R":
        out.append(f"X{f[0]} {f[1]} {f[2]} {f[3]} ppolyf_u_1k r_width={p['w']} r_length={p['l']}")
    elif f[0][0] == "C" and f[1] != f[2]:
        out.append(f"X{f[0]} {f[1]} {f[2]} cap_mim_2f0_m4m5_noshield c_width={p['w']} c_length={p['l']}")
    elif f[0][0] == "Q":
        out.append(f"X{f[0]} {f[1]} {f[2]} {f[3]} pnp_10p00x10p00")
    elif f[0][0] == "D":
        out.append(f"{f[0]} {f[1]} {f[2]} {f[3]} pj={p.get('PJ')} area={p.get('AREA')}")
open(f"{P}/ref_devices.spice", "w").write("\n".join(out) + "\n")
PY
./run.sh bash -lc 'cd /work/chaotic_rng/layout/pex && netgen -batch lvs "ext_devices.spice CHAOTIC_RNG_ANALOG" "ref_devices.spice CHAOTIC_RNG_ANALOG" $PDK_ROOT/$PDK/libs.tech/netgen/gf180mcuD_setup.tcl netgen_lvs.out' > $P/netgen.log 2>&1
# Revision 13: netgen's graph match can resolve the macro's symmetries (the two banks, the binary
# DAC / steering / peak-trim groups) with permuted pin names and then report "failed pin matching"
# although the counts agree. In that case the port census (port_census.py) checks, port by port, that
# Magic attaches the same device terminals (summed MOS widths per role) as KLayout's LVS extraction.
if grep -q "Circuits match uniquely" $P/netgen.log; then
    echo "netgen: extracted devices match the LVS reference"
elif grep -q "Top level cell failed pin matching" $P/netgen.log && \
     [ "$(grep -c 'Circuit 1 contains \([0-9]*\) devices, Circuit 2 contains \1 devices' $P/netgen.log)" = 1 ] && \
     [ "$(grep -c 'Circuit 1 contains \([0-9]*\) nets, *Circuit 2 contains \1 nets' $P/netgen.log)" = 1 ] && \
     ./run.sh bash -lc 'cd /work/chaotic_rng/layout/pex && python3 port_census.py /work/chaotic_rng/layout/gen/out/lvs_pins/CHAOTIC_RNG_ANALOG.cir'; then
    echo "netgen: equal device and net counts, symmetric pin assignment; port census matches"
else
    echo "netgen: extraction does not match the LVS reference"; grep -E "Circuit [12] contains|Final result" -A2 $P/netgen.log | tail -6; exit 1
fi
python3 work/chaotic_rng/layout/pex/build_pex_netlist.py
