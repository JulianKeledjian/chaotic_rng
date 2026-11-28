# KLayout handoff

Use the hierarchical SPICE netlists as the initial LVS source and the CircuitikZ/xschem drawings as connectivity references.

## Recommended cells

- `strongarm_ap`
- `tail_bank_a`, `tail_bank_b`
- `state_bank_0`, `state_bank_1`
- `state_buffer_p`, `state_buffer_n`
- `integration_cmfb`
- `binary_trim_dac`
- `bias_refs_v4`
- `sc_lane_unit`
- `sc_accumulator`
- `held_gm`
- `bias_refs_v5`
- `single_latch_dfe_v4`
- `single_latch_dfe_v5`

## Layout priorities

- Match normal and anti-parallel pair devices geometrically; swap only gate routing.
- Match LP/LN, OP/ON and D+/D- parasitics.
- Interdigitate L/M/H tail devices where practical.
- Place state capacitors symmetrically and shield their held nodes.
- Use common-centroid/unit-array methods for binary DAC currents.
- Match V5 PMOS source and NMOS sink effective currents through calibration-aware sizing.
- Keep LFSR and high-toggle stochastic logic physically separated from the latch and A+/A-.
- Add guard rings, well taps and substrate contacts according to the PDK.

Run DRC/LVS on each block before top-level assembly. After extraction, rerun the complete ngspice and SystemC-AMS regression suite.
