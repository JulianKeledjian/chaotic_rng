# V4/V5 netlist map

The current digital-correction system uses `CHAOTIC_RNG_ANALOG` in
`netlists/digital_gf180mcu/chaotic_rng_analog.spice`, with the V4 physical
hierarchy and binary DAC. `rtl/digital/` supplies both binary and stochastic
arithmetic. The V4/V5 map below describes the retained reference variants.

The selected-process export is `netlists/gf180mcu/chaotic_rng_analog.spice`.
See `GF180_ANALOG_NETLIST.md` for its 3.3 V interface and verification. The
tables below describe the canonical architecture sources used by the exporter.

## Shared analogue blocks

| File | Primary subcircuit | Purpose |
|---|---|---|
| `spice/common/strongarm_ap.spice` | `STRONGARM_AP` | StrongARM regeneration, normal and anti-parallel input pairs, selectable L/M/H tails |
| `spice/common/storage_banks.spice` | `STORAGE_BANKS` | Two differential ping-pong storage banks and all transmission gates |
| `spice/common/unity_buffer.spice` | `UNITY_BUFFER` | Active state/reference isolation buffer |
| `spice/common/integration_cmfb.spice` | `INTEGRATION_CMFB` | D-to-W routing, common-mode sourcing and CMFB |
| `spice/common/binary_trim_dac.spice` | `BINARY_TRIM_DAC` | Nine weighted current slices and fixed balancing branch |
| `spice/common/bias_refs.spice` | `BIAS_REFS_V4/V5` | Biases and buffered voltage references |

## V4 hierarchy

- `spice/v4/v4_core_external_bias.spice`: core with external bias/reference pins.
- `spice/v4/v4_top.spice`: full analogue hierarchy with on-chip bias/reference generators.
- `spice/v4/v4_design.spice`: aggregate include.

## V5 hierarchy

- `spice/v5/sc_slow_trim.spice`: SC lanes, differential accumulator and held gm cell.
- `spice/v5/v5_core_external_bias.spice`: V4 core plus SC slow path, external biases.
- `spice/v5/v5_top.spice`: complete V5 analogue hierarchy.
- `spice/v5/v5_design.spice`: aggregate include.

## Testbench intent

| Deck | Purpose |
|---|---|
| `tb_bias_refs_v4.spice` | Bias/reference startup smoke test |
| `tb_strongarm_ap.spice` | Regenerative latch and pair-polarity smoke test |
| `tb_pair_transfer.spice` | Clamped-drain H/L, L/H and M/M current transfer across +/-120 mV |
| `tb_fold_symmetry.spice` | Positive/negative physical-fold branch symmetry |
| `tb_binary_trim_dac_*.spice` | Endpoint and zero-code operating points; runner adds all 401 codes and disabled cases |
| `tb_sc_lane.spice` | Complementary source/sink steering for both Boolean products |
| `tb_sc_slow_trim_v5.spice` | V5 stochastic accumulator and held-current path |

The decks are starting points. Codex should add PDK-specific PVT, mismatch, transient-noise and extracted-netlist variants.
