# Codex handoff instructions

## Current implementation override — 2026-10-27

The user requested moving correction into digital logic. Continue from
`DIGITAL_SYSTEM.md`, `rtl/digital/` and `netlists/digital_gf180mcu/`.
The current analogue entry point is `CHAOTIC_RNG_ANALOG` (V4 physical source
and binary DAC). SPI configuration, fixed-point/stochastic correction,
accumulation and adaptation are implemented in the digital top. V5's analogue
slow path is a retained reference, not the current integration target.
The original handoff below remains useful for physical source requirements.

## Objective

Build, simulate, size and lay out two revisions of the single-latch chaotic RNG front end:

- **V4:** binary adaptive correction only;
- **V5:** V4 plus the optional stochastic-computing slow-correction MAC/DAC.

The goal is not merely to make the netlists converge. The implementation must preserve:

- the physical absolute-value fold produced by the normal and anti-parallel input pairs;
- isolation between the held source bank and destination bank;
- valid StrongARM precharge/evaluate behaviour;
- deterministic, registered, break-before-make analogue controls;
- raw-source observability and fully adaptive coefficients;
- separation of deterministic processing from entropy accounting.

## Recommended work sequence

Read `IMPLEMENTATION_STATUS.md` and `GF180_ANALOG_NETLIST.md` before resuming.
The GF180MCU-D analogue netlist and initial process-corner regressions are
implemented; remaining analogue performance and signoff gates still apply.

### 1. Reconstruct the hierarchy in xschem

Create symbols for these SPICE subcircuits:

- `STRONGARM_AP`
- `STORAGE_BANKS`
- `UNITY_BUFFER`
- `INTEGRATION_CMFB`
- `BINARY_TRIM_DAC`
- `BIAS_REFS_V4`
- `BIAS_REFS_V5`
- `SC_LANE`
- `SC_SLOW_TRIM`
- `SINGLE_LATCH_DFE_V4_CORE`
- `SINGLE_LATCH_DFE_V5_CORE`

Use the CircuitikZ PDFs only as a visual reference. Treat the SPICE pin lists as the electrical source of truth for this handoff.

### 2. Port to the selected PDK

Replace the generic MOS models and dimensions with PDK devices. Keep all body/well connections explicit. Add source/drain area and perimeter fields once layout dimensions exist.

Parameterize:

- latch regeneration devices;
- input-pair devices and degeneration;
- L/M/H tail currents;
- state and accumulator capacitances;
- binary DAC unit current;
- SC source/sink unit current;
- CMFB compensation;
- state/reference-buffer compensation.

### 3. Pass block-level tests before assembling the top level

Use the order in `TEST_PLAN_XSCHEM_NGSPICE_KLAYOUT.md`. Do not proceed to entropy simulations while any of the following are unresolved:

- wrong latch polarity;
- pair-strength swap not producing an absolute-value current;
- insufficient input-pair linearity;
- storage kickback large enough to change the selected branch;
- trim DAC non-monotonicity or code-dependent common-mode error;
- unstable CMFB or state buffers;
- V5 source/sink mismatch or accumulator saturation;
- overlap of reset, accumulate and held-output phases.

### 4. Integrate the RTL

For V4, start with `rtl/v4/` and the existing analogue control names.

For V5, retain the V4 controller and add:

- deterministic coefficient-stream generation;
- stochastic product generation;
- product-window timing;
- `R_A`, `E_A` and `E_H` sequencing;
- LFSR state/phase readback and programming;
- SC accumulator readback or calibration hooks;
- assertions for complementary controls and non-overlap.

The supplied V5 contract is not a complete SC filter.

### 5. Couple to SystemC/SystemC-AMS

Build three abstraction levels:

1. equation-level map and entropy source;
2. SystemC-AMS electrical macro-model calibrated from SPICE;
3. transistor netlist for selected critical windows.

Use the same test vectors, phase schedule and seed/LFSR state across all levels.

### 6. Layout and extraction

Create separate KLayout cells for the blocks in `klayout/matching_groups.yaml`. Run DRC and LVS block-by-block, then assemble the top level. Repeat all critical transient and noise tests after extraction.

## Required deliverables from Codex

- xschem schematics and symbols;
- PDK-specific SPICE netlists;
- device-sizing table with rationale;
- automated ngspice regression suite;
- SystemC/SystemC-AMS models and cross-level comparison plots;
- synthesis reports for V4 and V5 digital logic;
- KLayout GDS/OASIS, DRC and LVS reports;
- extracted-netlist simulations;
- entropy and failure-mode report distinguishing physical entropy from deterministic whitening.

