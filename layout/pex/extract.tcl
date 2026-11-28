# Parasitic extraction of CHAOTIC_RNG_ANALOG (Magic, GF180MCU-D): devices plus
# node-to-substrate and coupling capacitance; no wire resistance.
crashbackups stop
drc off
gds read /work/chaotic_rng/layout/pass4/CHAOTIC_RNG_ANALOG.gds
load CHAOTIC_RNG_ANALOG
select top cell
flatten CHAOTIC_RNG_ANALOG_FLAT
load CHAOTIC_RNG_ANALOG_FLAT
port makeall
extract path /work/chaotic_rng/layout/pex/ext
extract style ngspice()
extract do capacitance
extract do coupling
extract do resistance
extract all
ext2spice format ngspice
ext2spice cthresh 0
ext2spice scale off
ext2spice subcircuit top on
ext2spice -p /work/chaotic_rng/layout/pex/ext -o /work/chaotic_rng/layout/pex/CHAOTIC_RNG_ANALOG_pex_raw.spice
quit -noprompt
