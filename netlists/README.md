# Analogue netlist deliverables

The selected technology is **GF180MCU-D, 3.3 V**.

The current implementation uses
[digital_gf180mcu/chaotic_rng_analog.spice](digital_gf180mcu/chaotic_rng_analog.spice),
entry point **CHAOTIC_RNG_ANALOG**, with all correction arithmetic in RTL.
[chaotic_rng_system.v](digital_gf180mcu/chaotic_rng_system.v) binds the digital
controller to that analogue macro. Per-component netlists of the same macro
(one self-contained file per subcircuit, extracted verbatim) are in
[digital_gf180mcu/components/](digital_gf180mcu/components/README.md);
regenerate them with `python3 scripts/split_analog_netlist.py`. Rebuild with
`python3 scripts/build_digital_system.py`; see
[the system handoff](../docs/DIGITAL_SYSTEM.md) for SPI configuration and tests.

The V4/V5 libraries below are retained comparison designs.

- [GF180 analogue library](gf180mcu/chaotic_rng_analog.spice): complete V4/V5 transistor and passive hierarchy.
- [GF180 pin order](gf180mcu/analog_pins.csv): every terminal of the four entry points.
- [GF180 sizing](gf180mcu/device_sizing.csv): device dimensions, multiplicity, passive segmentation and rationale.
- [Geometry audit](gf180mcu/geometry_audit.json): evaluated MOS dimensions through the complete hierarchy.
- [Manifest](gf180mcu/analog_manifest.json): circuit/model hashes, process profile and installed PDK location.
- [Model setup](gf180mcu/gf180_models.inc): local PDK includes and corners; regenerate after moving machines.

Rebuild from the repository root:

```sh
python3 scripts/build_analog_netlist.py --technology gf180mcu
python3 scripts/build_analog_netlist.py --technology gf180mcu --check
python3 scripts/validate_analog_netlist.py --netlists netlists/gf180mcu \
  --output results/gf180_netlist --corners typical ff ss fs sf
```

The builder discovers `$PDK_ROOT/gf180mcuD`, falling back to
`~/.ciel/gf180mcuD`. Pass `--pdk /path/to/gf180mcuD` for another installation.

Run an example manually:

```sh
cd netlists/gf180mcu
ngspice -b -o tb_v5_sc.log tb_v5_sc.spice
```

Use both model configuration and the analogue library in a custom testbench:

```spice
.include gf180_models.inc
.include chaotic_rng_analog.spice
* Supply/control sources and XDUT instance go here; copy pin order from the manifest.
* Add analyses and .end in the calling testbench.
```

The library itself contains no ideal stimulus sources or simulator control block.
It deliberately has no `.end`, so it can be included by another circuit. Six
`tb_*.spice` examples show the complete explicit port connections for on-chip
and external-bias V4/V5, with the V5 slow path enabled and disabled. The seventh
example sweeps all DAC codes with external digital stimulus.

The generic 1.8 V bundle in this directory's root remains a comparison scaffold;
the GF180 deliverable is in `gf180mcu/`. Include only one technology bundle in a
simulation because their subcircuit names intentionally match.

See [the detailed handoff](../docs/GF180_ANALOG_NETLIST.md) for timing, electrical
interface, validation results and remaining design gates.
