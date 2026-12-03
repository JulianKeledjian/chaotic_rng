# chaotic_rng_macro: hard macro handoff

Chaotic tent-map true random number generator, revision 13 (SPI device ID
`0x43520D`): the analogue core (`CHAOTIC_RNG_ANALOG`) and its digital
correction, sequencing, health-test and SPI logic, placed and routed as one
hard macro. All signal I/O and both supply rings reach the cell edge; chip
aggregation (pads, ESD, fill, top-level power) is done by the integrator.

| | |
|---|---|
| Process | GF180MCU-D, 5 metal (5LM_1TM_9K), Metal5 top |
| Standard cells | `gf180mcu_fd_sc_mcu9t5v0` (9-track), 3.3 V |
| Size | 1000.000 µm × 1000.000 µm |
| Analogue macro | `CHAOTIC_RNG_ANALOG`, 456.40 µm × 318.43 µm, at (20.16, 20.68), orientation FN; p+ substrate guard ring tied to VSSA |
| Standard-cell instances | 21620 (with taps and end caps, without fillers), 714,905 µm², utilisation 92% |
| Clock | `clk`, 20 MHz (50 ns period) at ss/125 °C/3.0 V; the reset timing words are qualified at 10 and 20 MHz |

## Files

| File | Contents |
|---|---|
| `chaotic_rng_macro.gds` | Final layout, analogue macro merged; no metal fill |
| `chaotic_rng_macro.lef` | Abstract: pins, power pins, obstructions |
| `chaotic_rng_macro.lib` | Timing model of the boundary, from the routed design (ss, 125 °C, 3.0 V) |
| `chaotic_rng_macro_ss.lib`, `_tt.lib`, `_ff.lib` | The same model at ss/125 °C/3.0 V, tt/25 °C/3.3 V and ff/−40 °C/3.6 V |
| `chaotic_rng_macro.v` | Gate-level netlist, analogue macro as a black-box instance |
| `chaotic_rng_macro.cdl` | LVS netlist: standard cells (well pins tied to VDD/VSS, fillers included), analogue macro transistor netlist, top level |
| `chaotic_rng_macro.sdc` | Constraints used for sign-off |
| `chaotic_rng_macro_pins.csv` | Every boundary pin shape: side, position along the side, layer, rectangle |
| `PROGRAMMING_GUIDE.md` | Register and interfacing guide: pins and output timing, SPI protocol, register map, configuration words, COMMIT, faults, example sequences |
| `signoff/` | KLayout DRC, antenna and LVS reports, the final timing report |

## Pins

Positions are measured along the side from the lower-left corner of the
cell (the x coordinate on the bottom and top sides, y on the left and right).

### Digital (right side)

| Pin | Direction | Side | Position (µm) | Layer | Purpose |
|---|---|---|---|---|---|
| `clk` | INPUT | right | 26.320 | Metal3 | system clock, 20 MHz (50 ns) signed off |
| `coarse_bit_o` | OUTPUT | right | 376.880 | Metal3 | coarse comparison q of the same acquisition |
| `control_fault_o` | OUTPUT | right | 449.680 | Metal3 | sequencer halted: unresolved latch, precharge interlock, arithmetic fault or saturation |
| `config_fault_o` | OUTPUT | right | 497.840 | Metal3 | configuration rejected or malformed SPI frame |
| `health_fault_o` | OUTPUT | right | 518.000 | Metal3 | repetition, proportion or adjacent-agreement test alarm |
| `raw_valid_o` | OUTPUT | right | 524.720 | Metal3 | one-clk strobe: raw_bit_o is an eligible output bit (all faults clear, running) |
| `raw_monitor_valid_o` | OUTPUT | right | 537.040 | Metal3 | one-clk strobe: every acquisition (raw_bit_o, coarse_bit_o) |
| `spi_miso_o` | OUTPUT | right | 638.960 | Metal3 | SPI data out |
| `raw_bit_o` | OUTPUT | right | 724.080 | Metal3 | generated bit (source chosen by CONTROL bits 11:10) |
| `spi_cs_n_i` | INPUT | right | 910.000 | Metal3 | SPI chip select, active low; one 64-clock frame per assertion |
| `spi_miso_oe_o` | OUTPUT | right | 911.120 | Metal3 | SPI data-out enable (for a tristate pad) |
| `spi_sclk_i` | INPUT | right | 923.440 | Metal3 | SPI clock, mode 0; oversampled, half-period >= 4 clk periods (<= clk/8) |
| `rst_n` | INPUT | right | 971.600 | Metal3 | active-low reset; asynchronous assert, release synchronised (2 flops) |
| `spi_mosi_i` | INPUT | right | 972.720 | Metal3 | SPI data in, MSB first |

### Analogue pins (bottom side)

| Pin | Direction | Side | Position (µm) | Layer | Purpose |
|---|---|---|---|---|---|
| `VREF_EXT` | INOUT | bottom | 40.880 | Metal4 | analogue input (revision 12): external reference for the bias currents (word 27 BIAS_SEL = REF_SEL = 1); high impedance, open when unused |
| `VBG` | INOUT | bottom | 42.000 | Metal4 | analogue observation (revision 12): bandgap, about 1.21 V with word 27 BIAS_SEL = 1; ~140 kOhm source, observe at >= 1 GOhm |
| `VRN` | INOUT | bottom | 206.640 | Metal4 | analogue observation: negative reference, buffer output |
| `VRP` | INOUT | bottom | 243.600 | Metal4 | analogue observation: positive reference, buffer output |
| `BN` | INOUT | bottom | 267.120 | Metal4 | analogue observation: NMOS bias (diode-connected) |
| `BP` | INOUT | bottom | 298.480 | Metal4 | analogue observation: PMOS bias (diode-connected) |
| `BT` | INOUT | bottom | 327.600 | Metal4 | analogue observation: trim-DAC current-source bias (diode-connected) |
| `VCM` | INOUT | bottom | 459.760 | Metal4 | analogue observation: common-mode reference, buffer output |

VRP, VCM, VRN, BN, BP, BT and VBG are internal analogue nodes brought out for
observation only. VRP, VCM and VRN are reference-buffer outputs, each
decoupled with about 1 pF. BN, BP and BT are diode-connected bias nodes.
Measure them through a high-impedance buffer or leave them unconnected; do not
drive or load them.

VBG and VREF_EXT (revision 12) belong to the bias reference (word 27):
- `VBG` is the on-chip bandgap, about 1.21 V while BIAS_SEL = 1 (meaningless
  otherwise). Its source impedance is about 140 kOhm and it feeds the bias when
  REF_SEL = 0, so any load moves the bias: observe it at 1 GOhm or more, or
  leave it open.
- `VREF_EXT` is an input: an external reference voltage, used only with
  BIAS_SEL = 1 and REF_SEL = 1. The bias currents scale with it (1.2 V gives
  the revision-11 currents; 0.6-1.6 V simulated). It is high impedance (a MOS
  gate behind a transmission gate). Leave it open, or tie it to a quiet
  reference, while REF_SEL = 0.
- Details: `PROGRAMMING_GUIDE.md` sections 2.2 and 5.4.

The effect of pad capacitance and ESD leakage on these pins has not been
simulated.
The noise-alive and chaos monitors have no pins: they are in register `0x05`
and they gate `raw_valid_o`.

### Supplies

Two 3.3 V domains; their metal is not connected inside the macro.

- **`VDD`/`VSS`, digital:** the core ring. The horizontal sides are on Metal5
  and the vertical sides on Metal4, 5 µm wide. The ring is extended to the
  cell boundary on all four sides
  (16 boundary pins).
- **`VDDA`/`VSSA`, analogue:** the analogue macro's own ring, brought to the
  left edge as 3 µm Metal5 straps
  (4 boundary pins).
  Bring these to separate pads, or join them to `VDD`/`VSS` only at the pad
  ring.
- **Shared substrate.** `VSS` and `VSSA` are separate metal nets, but both
  tie to the common p-substrate, so they are joined through the substrate
  resistance. Keep both at 0 V. For LVS, the analogue macro carries an
  ISOSUB (23/5) marker. This LVS-only layer makes its substrate extract as
  `VSSA`; without it, KLayout merges `VSSA` into `VSS`. Keep the marker if
  the GDS is re-streamed.

| Pin | Direction | Side | Position (µm) | Layer | Purpose |
|---|---|---|---|---|---|
| `VDD` | INOUT | left | 8.660 | Metal5 | digital 3.3 V supply (core ring) |
| `VSS` | INOUT | left | 15.660 | Metal5 | digital ground (core ring) |
| `VDDA` | INOUT | left | 118.880 | Metal5 | analogue 3.3 V supply (analogue macro ring) |
| `VSSA` | INOUT | left | 126.880 | Metal5 | analogue ground (analogue macro ring) |
| `VDDA` | INOUT | left | 232.480 | Metal5 | analogue 3.3 V supply (analogue macro ring) |
| `VSSA` | INOUT | left | 240.480 | Metal5 | analogue ground (analogue macro ring) |
| `VSS` | INOUT | left | 982.260 | Metal5 | digital ground (core ring) |
| `VDD` | INOUT | left | 989.260 | Metal5 | digital 3.3 V supply (core ring) |
| `VDD` | INOUT | bottom | 8.660 | Metal4 | digital 3.3 V supply (core ring) |
| `VSS` | INOUT | bottom | 15.660 | Metal4 | digital ground (core ring) |
| `VSS` | INOUT | bottom | 984.500 | Metal4 | digital ground (core ring) |
| `VDD` | INOUT | bottom | 991.500 | Metal4 | digital 3.3 V supply (core ring) |
| `VDD` | INOUT | right | 8.660 | Metal5 | digital 3.3 V supply (core ring) |
| `VSS` | INOUT | right | 15.660 | Metal5 | digital ground (core ring) |
| `VSS` | INOUT | right | 982.260 | Metal5 | digital ground (core ring) |
| `VDD` | INOUT | right | 989.260 | Metal5 | digital 3.3 V supply (core ring) |
| `VDD` | INOUT | top | 8.660 | Metal4 | digital 3.3 V supply (core ring) |
| `VSS` | INOUT | top | 15.660 | Metal4 | digital ground (core ring) |
| `VSS` | INOUT | top | 984.500 | Metal4 | digital ground (core ring) |
| `VDD` | INOUT | top | 991.500 | Metal4 | digital 3.3 V supply (core ring) |

## Operation

- **Reset:** `rst_n` asserts asynchronously. Its release is synchronised to
  `clk`. After reset the generator is stopped; configure it over SPI and set
  CONTROL bit 0 (run).
- **SPI:** mode 0, MSB first, exactly 64 clocks per frame. The first 32 MOSI
  bits are `write, address[6:0], data[23:0]`. The last 24 MISO bits are the
  register snapshot. SCLK, CS and MOSI are oversampled by `clk`, so each SCLK
  half-period and the CS setup/hold must last at least four `clk` periods
  (SCLK ≤ 2.5 MHz at 20 MHz). Every register, configuration bit, the SPI
  timing, COMMIT and example sequences are in `PROGRAMMING_GUIDE.md` (in this
  folder). `scripts/rng_spi.py` provides host helpers.
- **Calibration:** a COMMIT (write 1 to address `0x02`) applies the staged
  configuration at an iteration boundary and retrains the correction. The
  host triggers calibration with a COMMIT or a reset.
- **Output:** `raw_bit_o` is valid on cycles where `raw_valid_o` is high.
  `raw_monitor_valid_o` and `coarse_bit_o` expose every acquisition for test.

### Switchable test features

All are configuration words, staged at address `0x10 + word` and applied by
COMMIT. Reset values are in brackets.

| Word | Feature | Helper |
|---|---|---|
| 0 | CONTROL: mode, output select, feedback/adaptation, self-timed evaluation, no-map baseline, noise monitor enable, interlock disable [`0x42`] | — |
| 13 | Latch tail codes per phase [`0x4A14A1`] | `tails()` |
| 14 | CALC_CYCLES and coarse run limit (chaos monitor) [0] | — |
| 15 | Repetition and proportion health-test limits [64, 768] | — |
| 24 | Noise-alive monitor (probe period, delta, pairs, limits) [`0x3D1898`] | `noise_monitor()` |
| 25 | Fold one-shot: enable, 3-bit trim, comparator power gate (revision 10) [enabled, trim 4, gate off] | `fold_timer()` |
| 26 | Adjacent-agreement health test (revision 10): enable, limit [off, 640 of 1024] | `agreement_test()` |
| 27 | Tent-map slope (mu) control (revision 12): fine fold trim, fold-current steering, bias select (resistor / reference), reference select (bandgap / VREF_EXT) [fine 16, off, resistor, bandgap = revision 11] | `mu_control()` |
| 28 | Coarse-offset trim (revision 12): manual code or automatic calibration at each start (zero input through CAL_Z, successive approximation); register 0x06 reads it [off] | `coarse_trim()` |
| 29 | Peak trim (revision 13): signed code per branch for folds reading bank 0, enable, automatic peak and mu calibration at each start; registers 0x07 / 0x08 read the codes and timer trims [+28 / +28, on, no calibration] | `peak_trim()` |
| 30 | Calibration targets (revision 13): peak and second-fold targets in trim-DAC codes, decisions per step, signed branch skew of the two branches' targets [31, −20, 16, skew 5: 50 mV, mu 1.6, most of the systematic −9 mV post-layout jump removed] | `cal_targets()` |
| 31 | Peak trim for folds reading bank 1 (revision 13): signed code per branch, calibrated with word 29; register 0x09 reads them [+28 / +28] | `peak_trim_bank1()` |

## Sign-off

| Check | Result |
|---|---|
| KLayout DRC (gf180mcu deck, variant D, all rule decks except density) | 0 (clean) |
| KLayout antenna | 0 (clean) |
| KLayout LVS (hierarchical, against `chaotic_rng_macro.cdl`) | match |
| Detailed-route DRC (OpenROAD) | 0 |
| Setup, worst slack at ss/125 °C/3.0 V (ORFS, placed and routed against a 47 ns clock, 3 ns over-constrained; the 50 ns sign-off STA is under Verification) | -0.23 ns at 47 ns (fmax 21.17 MHz) |
| Hold, worst slack (ORFS, repaired at all three corners) | +0.11 ns |

### Post-route verification (`scripts/validate_post_route.py`)

| Check | Result |
|---|---|
| Routed netlist vs RTL, zero delay, all outputs and 107 controls (peak / mu calibration enabled) | pass: 113117 cycles, 966 captures, clock 2.0 ns |
| STA ss_125C_3v00, wst RC | setup +2.77 ns, hold +2.66 ns, 0 violations; controls arrive within 2.45 ns |
| STA tt_025C_3v30, typ RC | setup +27.08 ns, hold +0.86 ns, 0 violations; controls arrive within 1.24 ns |
| STA ff_n40C_3v60, bst RC | setup +32.83 ns, hold +0.06 ns, 0 violations; controls arrive within 0.73 ns |
| Delay-annotated simulation, ss SDF, 20 MHz | pass: 113117 cycles, 966 captures, clock 50.0 ns (clk-to-Q 1.85 ns) |
| Delay-annotated simulation, ff SDF, 20 MHz | pass: 113117 cycles, 966 captures, clock 50.0 ns (clk-to-Q 0.53 ns) |

### Revision 13 fold offset: resizing, peak trim, peak / mu calibration (`scripts/study_rev13.py`)

Timer re-tuning, the peak trim's step and linearity, the trim-DAC scale, and the closed-loop
RTL-SPICE calibration (every search decision from a transistor-level deck of the RTL's own folds
and comparisons) on 30 Monte Carlo dies, the corners, temperature and the extracted macro, each
verified by return maps: `signoff/rev13.md`. Schematic: peak after calibration 48.6 ± 4.3 mV and
apex jump −0.3 ± 0.8 mV over 30 dies (untrimmed 60 ± 32 mV, ±40 mV). Extracted macro (tt / ss /
ff, both bank directions, reset word 30): apex jump −2.6 … +1.4 mV after calibration (−13 mV at the
reset codes), mu 1.49–1.57, map fit residual about 1 mV. The design study behind it:
`signoff/fold_offset.md`.

### Not covered here

- **Density and metal fill.** The density rules were not run and no fill
  was inserted; both belong to chip assembly. The analogue macro holds MIM
  storage capacitors with matched pairs, so keep fill off its area, or
  re-verify matching with fill present.
- **Chip-level decoupling, pads, ESD and seal ring** are chip assembly.
- **Post-layout limits.** The analogue extraction is C-only (no wire
  resistance); post-layout return maps and the closed-loop RTL-SPICE replay
  cover three corners (`signoff/rev13.md`, `signoff/mu_control.md`; revision-11 evidence remains
  in `results/post_layout` and `results/rev11_20mhz` in the source tree).

## Reproducing

From `OpenRoadUbuntu/` (ic-design container through `./run.sh`):

```sh
bash work/chaotic_rng/layout/gen/macro_checks.sh        # analogue macro: build, DRC, LVS, abstract
bash work/chaotic_rng/layout/pex/run_pex.sh             # analogue extraction (netgen-checked)
bash work/chaotic_rng/pnr/prepare_netlist.sh            # verified gate netlist for ORFS
./run.sh bash -lc 'cd $ORFS_HOME/flow && make WORK_HOME=/work/chaotic_rng/pnr/run DESIGN_CONFIG=/work/chaotic_rng/pnr/config.mk'
bash work/chaotic_rng/pnr/signoff.sh                    # CDL, LVS, DRC, antenna, abstract
cd work/chaotic_rng
python3 scripts/validate_post_route.py --stage          # routed netlist vs RTL, 3-corner STA, SDF simulation
                                                        # (SDF wire delays need Icarus Verilog >= 13 on PATH; the
                                                        #  image's 12.0 falls back to cell delays only)
python3 scripts/validate_digital_system.py --corners typical ff ss --clock-ns 50 --analog-netlist layout/pex/chaotic_rng_analog_pex.spice   # closed-loop replay, post-layout
python3 scripts/study_mu_control.py --stage all         # revision 12 mu control (bias, pulse, maps, post-layout)
python3 scripts/study_rev13.py --stage tune|lsb|mvcode|t2|cal|verify   # revision 13 calibration and closed loop
python3 scripts/study_fold_offset.py --stage ...        # revision 13 design study (resizing, peak trim)
python3 pnr/package.py                                  # this directory
```
