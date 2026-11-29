# chaotic_rng_macro: hard macro handoff

Chaotic tent-map true random number generator, revision 11 (SPI device ID
`0x43520B`): the analogue core (`CHAOTIC_RNG_ANALOG`) and its digital
correction, sequencing, health-test and SPI logic, placed and routed as one
hard macro. All signal I/O and both supply rings reach the cell edge; chip
aggregation (pads, ESD, fill, top-level power) is done by the integrator.

| | |
|---|---|
| Process | GF180MCU-D, 5 metal (5LM_1TM_9K), Metal5 top |
| Standard cells | `gf180mcu_fd_sc_mcu9t5v0` (9-track), 3.3 V |
| Size | 1000.000 µm × 1000.000 µm |
| Analogue macro | `CHAOTIC_RNG_ANALOG`, 371.06 µm × 294.00 µm, at (20.16, 20.44), orientation FN; p+ substrate guard ring tied to VSSA |
| Standard-cell instances | 19616 (with taps and end caps, without fillers), 619,582 µm², utilisation 76% |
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
| `clk` | INPUT | right | 30.800 | Metal3 | system clock, 20 MHz (50 ns) signed off |
| `spi_miso_o` | OUTPUT | right | 334.320 | Metal3 | SPI data out |
| `control_fault_o` | OUTPUT | right | 449.680 | Metal3 | sequencer halted: unresolved latch, precharge interlock, arithmetic fault or saturation |
| `raw_monitor_valid_o` | OUTPUT | right | 504.560 | Metal3 | one-clk strobe: every acquisition (raw_bit_o, coarse_bit_o) |
| `raw_valid_o` | OUTPUT | right | 506.800 | Metal3 | one-clk strobe: raw_bit_o is an eligible output bit (all faults clear, running) |
| `config_fault_o` | OUTPUT | right | 509.040 | Metal3 | configuration rejected or malformed SPI frame |
| `health_fault_o` | OUTPUT | right | 515.760 | Metal3 | repetition, proportion or adjacent-agreement test alarm |
| `coarse_bit_o` | OUTPUT | right | 522.480 | Metal3 | coarse comparison q of the same acquisition |
| `raw_bit_o` | OUTPUT | right | 675.920 | Metal3 | generated bit (source chosen by CONTROL bits 11:10) |
| `spi_cs_n_i` | INPUT | right | 843.920 | Metal3 | SPI chip select, active low; one 64-clock frame per assertion |
| `spi_sclk_i` | INPUT | right | 845.040 | Metal3 | SPI clock, mode 0; oversampled, half-period >= 4 clk periods (<= clk/8) |
| `spi_miso_oe_o` | OUTPUT | right | 846.160 | Metal3 | SPI data-out enable (for a tristate pad) |
| `spi_mosi_i` | INPUT | right | 905.520 | Metal3 | SPI data in, MSB first |
| `rst_n` | INPUT | right | 966.000 | Metal3 | active-low reset; asynchronous assert, release synchronised (2 flops) |

### Analogue observation (bottom side)

| Pin | Direction | Side | Position (µm) | Layer | Purpose |
|---|---|---|---|---|---|
| `VRN` | INOUT | bottom | 127.120 | Metal4 | analogue observation: negative reference, buffer output |
| `VRP` | INOUT | bottom | 162.960 | Metal4 | analogue observation: positive reference, buffer output |
| `BN` | INOUT | bottom | 211.120 | Metal4 | analogue observation: NMOS bias (diode-connected) |
| `BP` | INOUT | bottom | 217.840 | Metal4 | analogue observation: PMOS bias (diode-connected) |
| `BT` | INOUT | bottom | 264.880 | Metal4 | analogue observation: trim-DAC current-source bias (diode-connected) |
| `VCM` | INOUT | bottom | 379.120 | Metal4 | analogue observation: common-mode reference, buffer output |

These are internal analogue nodes brought out for observation only. VRP,
VCM and VRN are reference-buffer outputs, each decoupled with about 1 pF. BN,
BP and BT are diode-connected bias nodes. Measure them through a
high-impedance buffer or leave them unconnected; do not drive or load them.
The effect of pad capacitance and ESD leakage on them has not been simulated.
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
| `VDDA` | INOUT | left | 111.440 | Metal5 | analogue 3.3 V supply (analogue macro ring) |
| `VSSA` | INOUT | left | 119.440 | Metal5 | analogue ground (analogue macro ring) |
| `VDDA` | INOUT | left | 216.240 | Metal5 | analogue 3.3 V supply (analogue macro ring) |
| `VSSA` | INOUT | left | 224.240 | Metal5 | analogue ground (analogue macro ring) |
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

## Sign-off

| Check | Result |
|---|---|
| KLayout DRC (gf180mcu deck, variant D, all rule decks except density) | 0 (clean) |
| KLayout antenna | 0 (clean) |
| KLayout LVS (hierarchical, against `chaotic_rng_macro.cdl`) | match |
| Detailed-route DRC (OpenROAD) | 0 |
| Setup, worst slack at ss/125 °C/3.0 V, 50 ns clock (ORFS) | +3.44 ns (fmax 21.48 MHz) |
| Hold, worst slack (ORFS, repaired at all three corners) | +0.13 ns |

### Post-route verification (`scripts/validate_post_route.py`)

| Check | Result |
|---|---|
| Routed netlist vs RTL, zero delay, all outputs and 72 controls | pass: 86597 cycles, 942 captures, clock 2.0 ns |
| STA ss_125C_3v00, wst RC | setup +3.44 ns, hold +2.79 ns, 0 violations; controls arrive within 1.31 ns |
| STA tt_025C_3v30, typ RC | setup +26.92 ns, hold +0.91 ns, 0 violations; controls arrive within 0.62 ns |
| STA ff_n40C_3v60, bst RC | setup +32.71 ns, hold +0.07 ns, 0 violations; controls arrive within 0.34 ns |
| Delay-annotated simulation, ss SDF, 20 MHz | pass: 86597 cycles, 942 captures, clock 50.0 ns (clk-to-Q 1.77 ns) |
| Delay-annotated simulation, ff SDF, 20 MHz | pass: 86597 cycles, 942 captures, clock 50.0 ns (clk-to-Q 0.51 ns) |

### Analogue post-layout (`scripts/study_post_layout.py`)

Return map of the extracted analogue macro against the schematic (10 MHz reset timing, trim 4).

| Corner | Effective slope schematic / post-layout | Coarse-decision errors | Max x_next shift |
|---|---|---|---|
| typical | 1.588 / 1.616 | 1 | 15.7 mV |
| ss | 1.642 / 1.648 | 1 | 13.9 mV |
| ff | 1.466 / 1.429 | 2 | 12.4 mV |

### Analogue at 20 MHz (`scripts/study_20mhz.py`)

Return map with the reset timing words at a 50 ns clock (every analogue window halved) against 10 MHz,
same netlist and corner (trim 4).

| Corner | Netlist | Effective slope 10 / 20 MHz | Coarse-decision errors at 20 MHz | Max x_next shift |
|---|---|---|---|---|
| typical | schematic | 1.588 / 1.625 | 0 | 2.2 mV |
| typical | post_layout | 1.616 / 1.613 | 1 | 0.1 mV |
| ss | schematic | 1.642 / 1.631 | 0 | 0.3 mV |
| ss | post_layout | 1.648 / 1.646 | 1 | 0.1 mV |
| ff | schematic | 1.466 / 1.464 | 0 | 0.4 mV |
| ff | post_layout | 1.429 / 1.439 | 2 | 0.4 mV |

The typical schematic row carries a simulator time-step artefact (0.5 ns maximum step); with a
0.1 ns step the 10 and 20 MHz maps agree within 0.03 mV (effective slope 1.602 at both).

### Not covered here

- **Density and metal fill.** The density rules were not run and no fill
  was inserted; both belong to chip assembly. The analogue macro holds MIM
  storage capacitors with matched pairs, so keep fill off its area, or
  re-verify matching with fill present.
- **Chip-level decoupling, pads, ESD and seal ring** are chip assembly.
- **Post-layout limits.** The analogue extraction is C-only (no wire
  resistance), and closed-loop post-layout checks cover the return map at
  three corners; see `results/post_layout/README.md` in the source tree.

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
python3 scripts/study_post_layout.py                    # analogue return maps, schematic vs extracted
python3 pnr/package.py                                  # this directory
```
