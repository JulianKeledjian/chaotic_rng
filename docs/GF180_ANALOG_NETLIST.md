# GF180MCU analogue netlist handoff

For the current system with digital correction, use `DIGITAL_SYSTEM.md` and
the `CHAOTIC_RNG_ANALOG` subcircuit in
`netlists/digital_gf180mcu/chaotic_rng_analog.spice`. This document records the retained V4/V5 analogue
reference library and its earlier validation.

## Deliverable and scope

`netlists/gf180mcu/chaotic_rng_analog.spice` is the complete pre-layout analogue
library for the selected **GF180MCU-D** process, at **3.3 V**. It contains 22
design subcircuits: the original 20 architectural blocks and two MOS wrappers
that supply explicit geometry to the installed PDK's device subcircuits.
There are no generic Level-1 models, ideal R/C elements, ideal amplifiers or
behavioural sources inside this DUT library. The external testbenches supply
power and deterministic digital controls.

| Entry point | Pins | Bias/reference source | Slow correction |
|---|---:|---|---|
| `SINGLE_LATCH_DFE_V4` | 70 | Internal transistor bias and reference generators | None |
| `SINGLE_LATCH_DFE_V4_CORE` | 70 | External bias/reference terminals | None |
| `SINGLE_LATCH_DFE_V5` | 88 | Internal transistor bias and reference generators | Four current lanes, accumulator and held gm |
| `SINGLE_LATCH_DFE_V5_CORE` | 88 | External bias/reference terminals | Four current lanes, accumulator and held gm |

Exact terminal order and terminal roles are in `analog_pins.csv` and
`analog_manifest.json` beside the library. All observation terminals are
high-impedance probes, not extra supply connections. In a full top, BN/BP/BT,
BSCN/BSCP and VRP/VCM/VRN are generated outputs. Only the `_CORE` variants accept
external voltage sources on those pins. `LATCH_P/LATCH_N` remain dynamic rails;
the digital controller must capture them before reset.

All controls use **0/3.3 V**. Both members of every complementary control pair
must be driven. The external sequencer must enforce the timing and isolation
contract in `IMPLEMENTATION_CONTRACT.md`. There is no digital controller,
LFSR, adaptation logic, output register or entropy conditioner inside the
analogue library.

## Process mapping and sizing

The installed PDK is the local Ciel GF180MCU-D build under version
`40cee970d8a9b7eaea35a34fe7d6068f05721f0a`. The export manifest records the resolved
model directory and SHA-256 of `design.ngspice`, `sm141064.ngspice`, and
`sm141064_mim.ngspice`, rather than assuming all installations are identical.

The source hierarchy is in `spice/`; GF180-specific choices are in
`configs/gf180mcu.json` and the explicit mapping in `scripts/gf180_port.py`.
Change the profile and rebuild to change passive values: resistor and capacitor
values are converted to physical dimensions at build time.

| Circuit group | Implemented choice | Reason |
|---|---|---|
| MOS devices | `nfet_03v3` / `pfet_03v3`, explicit D/G/S/B | Use the selected process's low-voltage device family |
| Base channel length | 0.28 um | Replace the unsupported 0.13 um scaffold dimensions |
| Buffer input pair and mirror load | Double both W and L; L=0.56 um | Improve finite-gain offset while retaining nominal W/L |
| DAC steering/dump switches | 0.5 um unit width; full branch multiplicity | Retain weight accuracy with lower switched capacitance |
| Large DAC/reference devices | Parallel-unit `m`, rather than enormous individual W | Keep each unit within model dimensions |
| Main bias resistor | 30 kohm | Supply useful GF180 pair/buffer bias current |
| Trim reference resistor | 80 kohm | Keep unit current above leakage across MOS corners |
| Reference ladder | 32:1:1:32 | Nominal 1.70/1.65/1.60 V references at 3.3 V |
| Reference decoupling | 100 pF per buffered reference, tiled MIM (shared profile); **1 pF in the digital-system macro** (`configs/digital_system.json`, user layout limit; re-verified 25/25 blocks, 20/20 replay) | Limit reference disturbance from switching charge |
| Latch capacitance | 60 fF per side | Permit a legal MIM plate instead of the scaffold's 20 fF |
| State capacitance | 200 fF per side | Preserve the architecture's initial state-capacitance assumption |
| SC accumulator | 2 pF per side | Avoid excessive fast-corner accumulation with fixed external biases |
| Resistors | `ppolyf_u_1k`, 1 um width, <=100 um series segments, bulk to VSS | Include resistor process/temperature and substrate effects |
| Capacitors | `cap_mim_2f0_m4m5_noshield`, 5–100 um square plates | Use the installed five-metal MIM model with legal plate areas |

The selected HRES resistor and MIM options must be part of the intended process
configuration. Device W/L ranges are checked through every hierarchy and
parameter override. MIM dimensions include typical area and perimeter terms;
resistor dimensions include typical terminal resistance and width/length bias.
Series/parallel segmentation is explicit in the exported circuit.

The 0.28 um MOS minimum is documented in the [GF180 MOS instance parameters](https://gf180mcu-pdk.readthedocs.io/en/latest/analog/model_parameters/LV/LV_1_5_1.html).
The MIM plate limits and top-metal placement follow [MIM Option B](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_10_4_2.html).
The selected resistor width follows the [HRES rules](https://gf180mcu-pdk.readthedocs.io/en/latest/physical_verification/design_manual/drm_10_03.html).

MOS junction area/perimeter uses the installed xschem symbol's simple 0.18 um
diffusion-extension estimate, with one finger per repeated unit. This is a
pre-layout estimate; final source/drain geometry, fingers, routing parasitics,
well taps, guard rings and matching require layout and extraction. Large unit
arrays and reference capacitors are not area-optimized.

## Reproduction

From the repository root:

```sh
python3 scripts/build_analog_netlist.py --technology gf180mcu
python3 scripts/build_analog_netlist.py --technology gf180mcu --check
python3 -m unittest discover -s tests -v
python3 scripts/validate_analog_netlist.py --netlists netlists/gf180mcu \
  --output results/gf180_netlist --corners typical ff ss fs sf
```

Set `PDK_ROOT` to the directory containing `gf180mcuD`, or pass
`--pdk /path/to/gf180mcuD` to the builder. The builder validates dependencies,
electrical pin counts, body wiring, hierarchy recursion and geometry. `--check`
rejects stale generated files. The validator copies only the exported bundle
into a fresh run directory; simulation does not depend on the original `spice/`
directory. PDK models remain external, addressed through `gf180_models.inc`.

Each run retains source netlists, the model manifest, full waveform tables,
logs and a JSON summary under `results/gf180_netlist/run_*/`.
`results/gf180_netlist/latest.json` contains the latest complete report.

## Verification completed

With ngspice 46, all **35 test cases** passed at **3.3 V, 25 C**:

- Six complete-hierarchy transients per MOS corner (`typical`, `ff`, `ss`,
  `fs`, `sf`), totaling 30 transients.
- All 401 enabled and 401 disabled DAC codes at each corner, totaling 4,010
  operating points across five sweep cases.
- 1,540 numerical checks across these cases, plus 20 Python infrastructure,
  fault-injection, geometry, dependency and sequencing tests.

Resistor and capacitor corners remain `res_typical` and `mimcap_typical` in this
matrix. It is a MOS process-corner check, not a complete voltage, temperature,
passive-corner or mismatch qualification.

The transient gates cover preset, coarse polarity, valid dual-rail capture,
non-overlapping routes, mutually exclusive bank selection, held-source error,
fold branch sign, destination update, bank swap, buffer settling, control
complements and V5 reset/accumulate/hold sequencing. The example SC product is
constant +1 and stays frozen during hold. This exercises the analogue path,
not a completed stochastic filter.

Worst DAC INL was approximately **0.00887 LSB** and worst DNL approximately
**0.000047 LSB** over the five MOS corners, with no mismatch. The DAC sweep uses
the actual on-chip bias/reference generator at each corner. Unit current was
approximately 74–117 nA; these are simulation results, not silicon guarantees.

## Limits and next design work

The examples start from an operating point, use a 2 us total sequence, and
allow hundreds of nanoseconds for comparisons. Their 2 ns integration pulse
is separated by explicit guards. They do not establish the intended 250 ps
master-clock throughput. The raw comparison is deterministic test stimulus;
its bit value is not an entropy or correction-polarity acceptance criterion.
Disabled V5 still adds transistor capacitance at the latch, so bit-for-bit raw
trajectory equivalence to V4 is not asserted.

The following remain before treating this as a finished RNG IC:

1. Supply-ramp startup, voltage/temperature/passive-corner sweeps and mismatch.
2. Return-map sweep, fitted gain >1, invariant interval and CMFB/reference-loop stability.
3. Nominal-rate latch resolution, reset-memory suppression, DAC transients,
   SC held-current linearity/settling and calibrated noise/current scales.
4. Digital integration with static capture, adaptive coefficients, health checks
   and deterministic SC generation.
5. Native schematic/layout reconstruction, DRC/LVS, extraction and post-layout runs.
6. Transient-noise and physical entropy assessment.

These open gates do not prevent using the delivered GF180 SPICE library for
analogue simulation and further implementation. They do prevent claims of
silicon signoff, target-throughput compliance or validated entropy.
