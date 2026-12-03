# Single-latch chaotic RNG: digital correction implementation

The current system moves correction arithmetic, stochastic accumulation,
coefficient learning and programmable control into synthesizable RTL. Its
analogue macro retains the physical source and the trim DAC, now segmented
(top 4 bits thermometer-coded) for linearity under mismatch.
Start with [the current system handoff](docs/DIGITAL_SYSTEM.md). The
[2026-11 audit](docs/AUDIT_2026-11.md) explains digital revision 8: comparison
options for the chaotic bit vs the noise comparator, a balanced first fold
for steeper maps, one analogue timeline for all modes, health and noise-alive
monitors, -13 % digital area, and the 50 MHz timing/rescale plan.

- System top: [chaotic_rng_system](netlists/digital_gf180mcu/chaotic_rng_system.v).
- Digital top: [chaotic_rng_digital_top](rtl/digital/chaotic_rng_digital_top.sv).
- Analogue top: [CHAOTIC_RNG_ANALOG](netlists/digital_gf180mcu/chaotic_rng_analog.spice), GF180MCU-D at 3.3 V.
- [Pin binding](netlists/digital_gf180mcu/analog_pins.csv) and [SPI host helpers](scripts/rng_spi.py).

The behavioural SystemC/SystemC-AMS study now lives in [`model/`](model/README.md),
together with a bit-exact C++ twin of the digital RTL, GF180 calibration and a
closed-loop RTL + transistor co-simulation. See
[the unification and comparison](docs/MODEL_IMPLEMENTATION.md) and the generated
[comparison report](results/comparison/report.md). Digital revision 7 aligns the
implementation with the model (history reset, slow-update rounding, 4x finer
trim DAC, model-equivalent reset defaults).

SPI selects bypass, fast DFE, binary multiscale or stochastic multiscale
correction. Configuration commits restart at a safe iteration boundary.
Revision 8 adds an output select (raw entropy bit, chaotic coarse bit or their
XOR, plus `coarse_bit_o`), a no-map baseline, per-phase tail codes and the
monitors described in the audit; all options reset to off. The reset bank runs
a 10 MHz clock (EVAL 8, SETTLE 2, UPDATE 1, PRESET 4, balanced first fold).
Revision 9 (ID `0x435209`) adds the fold one-shot `FOLD_TIMER` (word 25: enable +
3-bit trim, controls 67..70 of a 71-bit bus) and 0.6 pF storage banks, so the
map no longer depends on the clock (docs/AUDIT_2026-11.md §8-§11).
Revision 10 (ID `0x43520A`, 72-bit bus) adds two SPI-switchable test options,
both off at reset: an adjacent-agreement health test (word 26) and a power
gate for the one-shot comparator (word 25 bit 4).
Revision 11 (ID `0x43520B`) pipelines the correction and sequencer for a
20 MHz clock (revision 10: 10 MHz). Results and clocks are those of revision
10, so the twin and SystemC models still apply. The one exception is the
slow-path overlap option, whose late finish moves by up to 4 clocks
(docs/DIGITAL_SYSTEM.md, docs/AUDIT_2026-11.md §16).
Revision 12 (ID `0x43520C`, 91-bit bus) adds control of the tent-map slope μ
(word 27; docs/AUDIT_2026-11.md §19, results/mu_control): an on-chip bandgap
or an external reference (`VREF_EXT` pin) can replace the resistor-started
bias, so μ no longer follows the supply; a 5-bit fine trim of the fold
one-shot; and fold-current steering that changes μ with the map's peak nearly
fixed. Word 27 resets to revision 11 exactly. Word 28 trims the coarse
comparator's offset, calibrated automatically at each start through a zero-input
switch (CAL_Z). A coarse Monte Carlo (§21, results/mismatch) shows the map's peak
is sensitive to mismatch.
Revision 13 (ID `0x43520D`, 107-bit bus) fixes it (docs/PROPOSAL_FOLD_OFFSET.md,
docs/AUDIT_2026-11.md §22–23, results/rev13). It has:
- resized integrator sources and latch input pairs;
- a per-branch peak trim (PEAK_TRIM) with codes per fold branch and per source bank (words 29 and
  31);
- an automatic peak and μ calibration at each start (word 30: targets and a branch skew that
  removes a systematic post-layout offset).

On the extracted macro, calibration takes the apex jump from −13 mV to within ±3 mV and the map's
residual to about 1 mV, with μ 1.49–1.57.
Revision 11 is kept on branch `rev11-20mhz`.

**Hard macro for chip integration:** `deliverables/chaotic_rng_macro/` holds
the analogue macro and the digital system, placed and routed together on
GF180MCU-D (1000 × 1000 µm, 20 MHz). It contains:
- GDS, LEF, timing model, gate and LVS netlists, a pin list and a README;
- I/O and both supply rings at the cell edge: digital VDD/VSS, and analogue
  VDDA/VSSA on the left.

It is KLayout DRC-, antenna- and LVS-clean, verified after routing and after
analogue extraction (docs/AUDIT_2026-11.md §14–15; bring-up: docs/BRINGUP.md;
registers and interfacing: docs/PROGRAMMING_GUIDE.md; proposed μ-control and bias changes:
docs/PROPOSAL_MU_CONTROL.md, implemented in revision 12). The
flow lives in `layout/gen` (analogue macro) and `pnr/` (place-and-route,
sign-off, packaging).
The new macro excludes the V5 analogue slow path: 224 MOS instances (196 before
the fold one-shot, 152 before the segmented trim DAC). The added standard-cell logic must be included in any area comparison.

```sh
python3 scripts/build_digital_system.py --check
python3 scripts/run_digital_tests.py
python3 scripts/synth_digital.py --gf180
python3 scripts/validate_mapped_digital.py
python3 scripts/study_20mhz.py                # analogue return maps at the 20 MHz clock
python3 scripts/validate_digital_system.py --corners typical ff ss fs sf
python3 scripts/study_rev8_twin.py            # audit twin studies
python3 scripts/study_first_fold.py --cases 4:default 4:balanced 3:balanced --iterations 6
```

The sections below describe the retained V4/V5 reference implementations.

The selected-process analogue netlist is now available for **GF180MCU-D at
3.3 V**: [SPICE library](netlists/gf180mcu/chaotic_rng_analog.spice),
[usage](netlists/README.md), and [validation/sizing handoff](docs/GF180_ANALOG_NETLIST.md).
It includes V4, V5, and their external-bias variants, with foundry MOS, resistor
and MIM-capacitor models. Five MOS-corner regressions pass; pre-layout design
limits and remaining qualification are documented in the handoff.

This package is intended for a Codex instance with **xschem, ngspice, KLayout, SystemC and SystemC-AMS**.

It contains:

- the original V4 and V5 CircuitikZ sources and PDFs;
- hierarchical transistor-level SPICE scaffolds for V4 and V5;
- block-level ngspice testbenches and a numerical regression runner;
- the V4 companion SystemVerilog and a V5 SC-control interface contract;
- xschem and KLayout handoff instructions;
- a staged verification and layout plan.

## Revision distinction

**V4** contains the single StrongARM-derived latch, normal and anti-parallel input pairs, two ping-pong storage banks, state isolation buffers, integration/CMFB path and the binary current-steering trim DAC.

**V5** preserves that complete V4 path and adds an optional four-lane stochastic slow-correction path:

```text
stochastic product bits
  -> complementary source/sink current lanes
  -> differential A+/A- accumulator
  -> held complementary transconductor
  -> existing LP/LN latch trim nodes
```

The V5 stochastic path may be disabled, retaining the V4 signal paths. Added
device capacitance remains, so identical raw-bit trajectories are not assumed.

## Important status

The canonical `spice/` files remain **architecture-level transistor netlists**,
reconstructed from the CircuitikZ schematics with generic Level-1 MOS models.
The generated GF180 library under `netlists/gf180mcu/` is the selected-process
implementation; it has separate device sizing and a 3.3 V interface.

The initial GF180 device port and sizing are complete. Before final circuit
performance conclusions:

1. characterize the full return map and required integration gain;
2. optimize sizing and timing for the target acquisition rate;
3. verify operating points, compliance and common-mode loops;
4. run transient-noise and mismatch simulations;
5. perform extracted post-layout simulation;
6. reconnect the measured circuit behaviour to the entropy model.

The earlier **generic-model functional regression** corrected the binary DAC
weighting error. Its automated gates
now cover startup, comparator polarity, pair-current symmetry, fold branch
symmetry, SC lane polarity, and V5 control non-overlap. This does not establish
the required return-map gain, CMFB stability, held-correction settling or entropy.
See [implementation status](docs/IMPLEMENTATION_STATUS.md) for measurements and
the next work items.

## Directory map

```text
reference/v4_circuitikz/  Original V4 schematic source/PDF
reference/v5_circuitikz/  Original V5 schematic source/PDF
spice/common/             Shared transistor subcircuits
spice/v4/                 V4 hierarchy
spice/v5/                 V5 hierarchy and SC slow path
spice/testbenches/        Initial ngspice decks
configs/                  GF180 process and sizing profile
netlists/gf180mcu/         Generated GF180 library, pin map, sizing and examples
netlists/digital_gf180mcu/ Current reduced analogue macro and system wrapper
rtl/digital/              Current SPI, arithmetic, adaptation and sequencing RTL
rtl/v4/                   Existing controller/adaptation RTL
rtl/v5/                   V5 analogue-control contract
xschem/                   Schematic reconstruction instructions
klayout/                  Layout/LVS handoff files
layout/                   Analogue macro layout generator (gen/) and passes 1-4
pnr/                      ORFS place-and-route of the hard macro, sign-off, packaging
deliverables/             Hard macro for the chip integrator (chaotic_rng_macro/)
docs/                     Implementation contract and test plan
model/                    Behavioural study (SystemC/AMS) + implementation twin
cosim/                    Verilator-in-ngspice closed-loop co-simulation top
configs/digital_system.json  Macro-only analogue overrides (trim DAC R_TRIM)
scripts/                  Structural checks and test runners
tests/                    Export, geometry, sequencing and runner tests
```

## First commands

Check the selected-process export and run its MOS-corner regression:

```sh
python3 scripts/build_analog_netlist.py --technology gf180mcu --check
python3 scripts/validate_analog_netlist.py --netlists netlists/gf180mcu \
  --output results/gf180_netlist --corners typical ff ss fs sf
```

Run the structural netlist check:

```sh
python3 scripts/check_spice.py
```

Run the original generic-model numerical regression (ngspice required; Python
uses only its standard library):

```sh
./scripts/run_ngspice_tests.sh
```

This executes nine fixtures, all 401 permitted binary DAC codes, and three
disabled-code cases. Each run retains its source snapshot, generated decks,
waveforms, logs, DAC sweep table and JSON report in `results/ngspice/run_*/`.
`results/ngspice/latest.json` contains the latest report. Nonzero exits, simulator
warnings/errors, missing or malformed data, and failed numerical gates make the
command fail. Outputs are isolated so stale waveforms cannot produce a pass.

Run the regression infrastructure's failure-path tests:

```sh
python3 -m unittest discover -s tests -v
```

Generate the complete binary-DAC code sweep:

```sh
python3 scripts/generate_trim_dac_sweep.py --out generated_trim_sweep
```

The generated standalone decks expect to run from the repository root with a
`results/` directory. The regression runner creates and runs these automatically.
Files with a `.csv` suffix emitted by ngspice are whitespace-delimited tables
with vector headers; the combined `dac_sweep.csv` uses conventional comma CSV.

Read these first:

1. `docs/CODEX_HANDOFF.md`
2. `docs/IMPLEMENTATION_CONTRACT.md`
3. `docs/TEST_PLAN_XSCHEM_NGSPICE_KLAYOUT.md`
4. `docs/NETLIST_LIMITATIONS.md`
