# Implementation status — 2026-12-03

## Update 2026-12-03: revision 13, fold offset (words 29–31)

See [AUDIT_2026-11.md](AUDIT_2026-11.md) §22–23, [results/rev13](../results/rev13/README.md) and
[PROGRAMMING_GUIDE.md](PROGRAMMING_GUIDE.md) §5.4.
- **Analogue:**
  - input pairs 8 / 0.56 µm; integrator sources 24 / 1 µm; fold-timer capacitors 169 / 55 fF;
  - PEAK_TRIM, a cascoded 7-bit + sign current-steering trim of each fold's peak.
- **RTL (ID `0x43520D`, 107-bit control bus):**
  - word 29: peak codes for folds reading bank 0, enable, peak / μ calibration at each start;
  - word 30: targets, decisions per step, branch skew;
  - word 31: peak codes for folds reading bank 1;
  - registers 0x07–0x09.
- **Verified:**
  - RTL suite and lint; Python tests;
  - closed-loop RTL–SPICE calibration: 30 Monte Carlo dies and corners on the schematic; tt / ss /
    ff on the extracted macro, in both bank directions;
  - SystemC-model output quality at 1M samples (`results/rev13/dynamics`).
- **Post-layout result:**
  - apex jump −2.6 … +1.4 mV after calibration (−13 mV at the reset codes);
  - μ 1.49–1.57;
  - map fit residual about 1 mV.
- **Analogue macro:** 456.4 × 318.43 µm. DRC 0, antenna 0, LVS match. Abstract pins carry antenna
  areas.
- **Hard macro:**
  - mapped equivalence passes;
  - placed and routed against 47 ns, signed off at 50 ns: setup +2.77 ns, hold +2.66 ns
    (ss / 125 °C / 3.0 V);
  - LVS match, DRC 0, antenna 0;
  - post-route zero-delay and SDF (ss, ff) simulation pass.


## Update 2026-11-30: revision 12, μ control (word 27)

See [AUDIT_2026-11.md](AUDIT_2026-11.md) §19, [results/mu_control](../results/mu_control/README.md)
and [PROGRAMMING_GUIDE.md](PROGRAMMING_GUIDE.md) §5.4–5.5. Revision 11 is kept on branch
`rev11-20mhz` (tag `rev11-20mhz-gds`).
- **Analogue (P1–P3):**
  - bandgap or `VREF_EXT` reference → V/R converter → supply-independent BN/BT, behind
    the revision-11 resistor start (the reset);
  - 5-bit fine trim of the fold one-shot (shunted R_TMR sections), with a bottom-plate
    reset for the trim capacitors;
  - 5-bit fold-current steering between the latch's input pairs.
- **RTL (ID `0x43520C`):** word 27, controls 72..90 (91-bit bus); reset `0x000010`
  is revision 11 (equivalence bench: every output and gates 0..71 match each clock).
- **Verified:**
  - RTL suite and lint; model ctest 11/11; Python tests;
  - mapped GF180 equivalence with word 27 programmed;
  - SPICE: calibration, bias block (legacy = revision 11, bandgap, external reference,
    53/53 start-ups), fine-trim linearity, return maps against every control, in both
    bias modes, schematic and post-layout.
- **Analogue macro:** 442 × 314 µm (was 371 × 294), DRC 0, antenna 0, LVS match (flat
  and with 101 pins); PEX netgen-matched (10 PNPs, 3,515 MOS fingers, 4.5 pF).
- **μ range** (typical, schematic): fine trim 1.51–1.69 (+0.006/code), coarse 1.20–1.87,
  steering 1.07–1.64 (peak within ±0.6 mV), together 0.75–1.99. μ supply sensitivity
  −19.6 %/V (resistor bias, = revision 11) → −2.1 %/V (bandgap). Post-layout μ within
  −1.6 … +1.2 % of the schematic; coarse decision errs at x = −4 mV (ff: −10 mV).
- **Coarse-offset calibration (word 28, §20):** CAL_Z zero input + successive approximation at
  each start; post-layout no coarse-decision error down to ±1 mV after calibration (tt/ss/ff).
  Latch re-routed (tail nodes kept off the input tracks); analogue macro 459.6 × 314.4 µm; hard
  macro re-signed off: setup +6.83 ns at ss, DRC/antenna 0, LVS match, post-route equivalence.
- **Monte Carlo (§21–22, open):** trims, steering and bias robust; the map's peak (fold offset) varies
  98 ± 97 mV across 30 dies (4 dies without chaos) and the comparator offset σ ≈ 24 mV. Pre-existing
  in the fold path: the latch input pairs and the integrator's update sources (both minimum length),
  plus the buffers for the apex jump. Proposed (`docs/PROPOSAL_FOLD_OFFSET.md`, not implemented):
  resize both, re-scale the fold timer, and add a per-branch peak trim calibrated at start-up. In
  simulation: 47.6 ± 1.3 mV peak and 0.3 ± 2.2 mV jump over 30 dies.
- **Hard macro:** 1000 × 1000 µm, 20 MHz. A timing-only sequencer change (phase-duration
  compare without the incrementer, proven cycle-exact over 720 lockstep configurations)
  closes setup: +5.03 / +27.6 / +33.3 ns, hold +2.66 / +0.87 / +0.08 ns at ss / tt / ff.
  DRC 0, antenna 0, LVS match; post-route zero-delay and SDF (ss, ff) equivalence pass.

## Update 2026-11-29: revision 11, pipelined for 20 MHz

See [AUDIT_2026-11.md](AUDIT_2026-11.md) §16 and [DIGITAL_SYSTEM.md](DIGITAL_SYSTEM.md).
- **RTL (ID `0x43520B`):**
  - the slow term moves to a background engine;
  - a three-stage finish pipeline, so the finish clock only selects one of two
    precomputed codes;
  - registered sequencer comparisons and LMS step magnitudes;
  - 22-bit exact sums.
- **Equivalence with revision 10:**
  - Lockstep on every output and the correction state, every clock: 720
    random configurations, 14.8 M clocks, about 84,000 acquisitions
    (`tests/rtl/tb_pipeline_equiv.sv` against the frozen `tests/rtl/ref_rev10`).
  - Overlap option: identical records; a late finish moves by 0–4 clocks,
    which the twin now models.
- **Verified:**
  - RTL suite including the equivalence bench, and lint;
  - model ctest 11/11; 26 Python tests;
  - mapped GF180 equivalence;
  - post-route zero-delay equivalence;
  - delay-annotated simulation at 20 MHz (ss/ff SDF).
- **Hard macro:** 1000 × 1000 µm (was 960 × 960 µm), 20 MHz.
  - Setup +3.44 / +26.9 / +32.7 ns and hold +2.79 / +0.91 / +0.07 ns at
    ss / tt / ff (OpenRCX per corner), so the limit at ss is 21.5 MHz.
  - Revision 10 closed at 10.2 MHz.
- **Sign-off:** KLayout DRC 0, antenna 0, LVS match.
- **Analogue at 20 MHz** (`results/rev11_20mhz/README.md`):
  - with the reset timing words (every window halved), the post-layout return
    map moves at most 0.38 mV at tt/ss/ff;
  - RTL-SPICE replay at 50 ns passes 15/15 on the schematic (three corners)
    and all closed-loop modes post-layout;
  - the reset bank and the post-layout twin profile still apply, and the raw
    rate doubles.

## Update 2026-11-28 (later): GDS checklist completed for the hard macro

See [AUDIT_2026-11.md](AUDIT_2026-11.md) §15.
- **Guard ring:** p+ substrate ring around the analogue macro, tied to VSSA.
- **Post-route checks** (`scripts/validate_post_route.py`), all passing:
  - zero-delay equivalence of the routed netlist against the RTL;
  - three-corner STA with per-corner extraction;
  - delay-annotated simulation at ss and ff.
- **Multi-corner repair:** the flow now repairs timing at three corners. The
  single-corner flow had 933 hold violations at ff.
- **Analogue post-layout:**
  - the extraction is netgen-checked against the LVS reference;
  - it found layout asymmetries that broke the map, fixed in the generator:
    internal nodes no longer padded, DAC slices alternate, coupling-aware
    routing, latch keep-out;
  - the return map now matches the schematic within about 2.6 % of slope at
    tt/ss/ff, with a coarse offset of about +3 mV and a bounded attractor.
- **RTL↔SPICE replay with the extracted netlist (typical):** all four
  closed-loop modes pass. The static fixture's held-source error is 3.9 mV
  against its 1 mV schematic limit, from the remaining bank coupling.
- **Twin recalibrated post-layout**
  (`gf180_10mhz_timer_postlayout_update1.yaml`):
  - with background adaptation (k = 4) it matches the schematic, at a
    90B-style min-entropy of 0.69;
  - with weights frozen (the reset configuration) it degrades to 0.39 and
    trips the proportion test, which supports enabling background adaptation
    at reset (user decision).
- **Pad loading:** `results/pad_loading`.
- **Bring-up:** `docs/BRINGUP.md`, `scripts/bringup.py` and
  `scripts/assess_capture.py`.
- **Still to do:** pads, ESD, seal ring, fill and chip-level decoupling belong
  to chip assembly. The extraction is C-only (no wire R).

## Update 2026-11-28: revision 10 and the hard macro

See [AUDIT_2026-11.md](AUDIT_2026-11.md) §14.
- Revision 10 (ID `0x43520A`, 72-bit bus) adds two SPI-switchable test options, both off at reset:
  - adjacent-agreement health test (word 26);
  - one-shot comparator power gate (word 25 bit 4).
- Verified: RTL benches, model ctest 11/11, mapped equivalence, and replay 25/25 at five corners (plus gate-on typical, 5/5).
- Analogue macro, layout pass 4 (`layout/pass4`): DRC/antenna 0, LVS match with all 97 pins.
- Hard macro `chaotic_rng_macro` (`deliverables/chaotic_rng_macro`): the analogue macro and the digital system, routed together with ORFS.
  - 960 × 960 µm, with I/O and the VDD/VSS and VDDA/VSSA rings at the edge.
  - KLayout DRC 0, antenna 0, LVS match.
  - Timing at ss/125 °C/3.0 V: setup +1.13 ns at 10 MHz, hold +0.64 ns.
- Open items since closed: see the later update above.

## Update 2026-11-26: tape-out step 1 and revision 9 (fold one-shot)

See [AUDIT_2026-11.md](AUDIT_2026-11.md) §8-§11.
- 10 MHz digital clock (step 1).
- Revision 9 (ID `0x435209`): `FOLD_TIMER` (RC one-shot against VCM, 3-bit trim,
  word 25) ends the fold, and the storage banks are 0.6 pF. 71-bit control bus.
- Verified: RTL benches and lint; mapped GF180 equivalence; RTL<->SPICE replay
  25/25 at five corners; block regression 25/25; model ctest 11/11 (SystemC =
  twin, 112 runs); 23 Python tests.
- Studies:
  - `results/fold_timer/` (one-shot pulse and SPICE return maps per trim and corner);
  - `results/oscillator_dynamics/` (Poincare maps, ACF, PSD and entropy for 35
    configurations);
  - `results/latch_timing/` (StrongARM decision time, tau 37-63 ps).
- Open decisions:
  - background adaptation at reset;
  - the clock-counted fallback only works at about 50 MHz with 0.6 pF banks;
  - step 2 (layout) targets the revision-9 netlist.

## Update 2026-11-24: architecture/RTL/netlist audit and digital revision 8

See [AUDIT_2026-11.md](AUDIT_2026-11.md). The digital findings are
implemented as revision 8 (`rtl/digital/`, ID `0x435208`). Every option
resets to revision-7 behaviour. The analogue findings (integrator gout,
constant-gm bias, DAC dump node, comparator noise/offset characterisation) and
the 50 MHz timing closure and time-constant rescale are documented next steps.

- **Comparison programmability**: output select (raw / coarse q / raw XOR q)
  and `coarse_bit_o`; a no-map baseline; tail codes per phase including a
  balanced first fold (UPDATE 4/5 without escaping); CALC_CYCLES; slow-path
  overlap (bit-identical); background adaptation; hold on saturation.
- **Monitors**: health armed after training with programmable cutoffs, a
  noise-alive S-curve monitor, a chaos run-length monitor with auto re-INIT,
  and a precharge interlock.
- **Area**: field-width configuration storage and sized health counters;
  mapped GF180 13,827 cells / 466,878.6 um2 -> 12,112 / 405,389.8 um2 (-13 %)
  including all additions.
- **Timing (measured, not fixed)**: at 20 ns pre-layout after OpenROAD repair,
  tt WNS -17.5 ns and ss_125C_3v00 -55 ns. 50 MHz needs pipelining.

Re-validated (see the audit, section 6): rev-7 cycle equivalence at reset;
2,281 oracle vectors; config, top and revision-8 RTL benches plus lint;
23 Python tests; model ctest 10/10; mapped netlist = RTL over 79,249 cycles;
twin studies in `results/rev8_twin`; RTL-to-SPICE replay and first-fold
replay as reported in the audit. The layout (`layout/`) is unaffected:
there is no netlist change.


## Current deliverable: model/implementation unification (revision 7)

The behavioural SystemC/SystemC-AMS study is now part of this project
(`model/`), with a bit-exact C++ twin of the digital RTL, GF180 calibration of
the analogue macro and a closed-loop Verilator-in-ngspice co-simulation. See
[MODEL_IMPLEMENTATION.md](MODEL_IMPLEMENTATION.md) and the generated
`results/comparison/report.md`.

Design changes made to match the model (digital revision 7):

- RTL history and rolling sums reset to bipolar +1 (model convention).
- Slow learning increments rounded to nearest instead of truncated.
- Trim DAC unit current 129 -> 26.6 nA per code (`R_TRIM` 80k -> 320k, macro
  override in `configs/digital_system.json`): 0.33 mV per code instead of 1.71 mV.
- Reset bank = model operating point: mode 2, 23/23 Q8 steps, 4096 training
  samples, UPDATE = 3 clocks (chaotic fold; UPDATE = 1 is a fixed point,
  UPDATE >= 4 escapes from INIT at every MOS corner).

Re-validated after the changes: model ctest 8/8; twin = RTL = Python oracle on
68,542 long random samples; digital regression (822 vectors, config tests,
330 captures / 7 commits, lint); 23 Python tests; GF180 synthesis 13,313 cells
/ 451,761.8 um2, mapped netlist = RTL over 23,738 cycles; 20 electrical cases
/ 955 checks across five MOS corners.

## Update 2026-11-22: self-timed evaluation; near-threshold flag studied

CONTROL bit 9 (reset 0) ends C_EVAL/E_EVAL when the synchronised latch rails
are complementary and stable; EVAL remains the timeout. In closed-loop
co-simulation (real GF180 latch) a mode-2 bit takes 264 instead of 759
clocks (2.9x, ~1.9 Mb/s raw at 2 ns); rails are valid 5.5 / 10.5 ns after the
tails enable (twin/SystemC calibration: coarse_latch_clocks 3,
entropy_latch_clocks 6). Re-validated: RTL tests (self-timed EVAL = 4 clocks
with ideal rails), 23 Python tests, model ctest 10/10 (SystemC 88/88, cycles
260/260/264/516 = twin), gate-level equivalence 44,919 cycles / 496
captures, RTL-to-SPICE replay 25/25 across five corners (incl. self-timed).
The map calibration was fitted with fixed-time iterations: recalibrate before
crediting self-timed output. Synthesis 13,827 cells / 466,878.6 um2.

A resolution-time "near-threshold" flag was evaluated at transistor level and
is not recommended (`results/slow_flag/README.md`): tau 24/42/62 ps
(ff/typ/ss), only 30-170 ps of timing signal over the 1-30 code range that
decides entropy, while the base delay moves 444 ps across corners; it also
measures |deterministic + noise| rather than noise dominance.

## Update 2026-11-22: routed analogue layout (pass 3) and 1 pF decoupling

`layout/pass3/CHAOTIC_RNG_ANALOG.gds` is the complete, routed analogue macro:
291.6 x 274.0 um (79,898 um2; pass 2's unrouted placement was 389,297 um2).
PDK KLayout DRC 0 (all decks except density, which needs chip-level fill),
antenna 0, LVS match including all 92 top-level pins; each of the 7 blocks
is DRC/LVS clean on its own. Matching: ABBA mirrors and pairs, common-
centroid latch input quad, cross-quad bank caps with dummies, interleaved
reference ladder, symmetric DAC segment order. Built by the programmatic
generator in `layout/gen/` (PDK PCells + a grid router); see `layout/README.md`.

Per the user's layout limit, reference decoupling is now 1 pF on each of
VRP/VCM/VRN (was 100 pF; `configs/digital_system.json`). Re-verified: GF180
block regression 25/25 (the latch fixture's 30 DACs now dump into a buffered
VCM copy; the macro has one DAC) and RTL-to-SPICE replay 20/20 across five
corners. Layout-only additions in the LVS reference: 6 dummy MIMs (VSS) and
9 antenna diodes on SP0..3, SN0..3, ET. Not done: metal fill, PEX, power grid.

## Update 2026-11-22: segmented trim DAC (top 4 bits thermometer)

The digital-system macro's trim DAC is now `SEGMENTED_TRIM_DAC`
(`spice/common/segmented_trim_dac.spice`): the same 511 + 1 units and unit
device, with bits 4:0 as binary slices and offset[8:5] thermometer-coded onto
15 equal 32-unit segments. Under the PDK mismatch law (34.5 % unit sigma) the
binary DAC's major-carry step error was 2.6 mV σ and cost about 0.035 bits
on average (0.09 worst) in the twin; segmented it is 0.9 mV σ and about
0.002 bits (`results/dac_requirements/README.md`). V4/V5 reference netlists
keep `BINARY_TRIM_DAC`. The control bus grows from 45 to 67 bits:
SP0..4 25..29, SPT0..14 30..44, SN0..4 45..49, SNT0..14 50..64, ET 65, ET_B 66.
The macro has 196 MOS instances (152 before) and 3,183 parallel units
(unchanged). Re-validated:
- Block regression 25/25 across five MOS corners. The typical-corner DAC sweep
  is unchanged (unit 25.619 nA, INL 0.026 LSB, DNL 0.0001 LSB), so the
  calibration carries over.
- 15 components load and solve alone.
- RTL tests: 1,492 vectors, an independent DAC-coding check in `tb_digital_top`
  (mutation-tested), config, controller and lint.
- 23 Python tests and model ctest 10/10.
- GF180 synthesis 13,846 cells / 467,194.7 um2 (+256 cells, +5,250 um2);
  mapped netlist = RTL over 40,268 cycles / 405 captures.
- RTL-to-SPICE replay 20/20 cases / 955 checks across five corners.
- A 32-sample closed-loop co-simulation: 0 digital mismatches, 100 %
  comparator-prediction agreement.

Not re-run: whole-macro characterisation/calibration (the nominal DAC is
unchanged) and the full co-simulation batch. The layout (`layout/`) is stale.

## Update 2026-11-22: selectable mode-3 coefficient-stream generator

CONTROL bits 8:7 (reset 0) select each mode-3 lane's generator: the
`lfsr < 32768 + 2w` comparator, an unbuffered 16-stage MUX chain on the same
LFSR state, or the same chain pipelined with a flip-flop after every MUX
(+16 fill clocks). Value 3 is rejected. These are in-silicon SC experiments;
the study is in `results/mode3_sng/README.md`, and other converter placements
are evaluated (none recommended) in `results/sc_placements/README.md`. The
twin key is `sc_generator`. Re-validated: model ctest 10/10 (SystemC vs twin
80/80, including four MUX-chain cases); 1,492 reference vectors, 11
invalid-configuration cases, controller tests and lint; 23 Python tests;
GF180 synthesis 13,590 cells / 461,945.0 um2 (+277 cells, +10,183 um2,
+2.3 %); mapped netlist = RTL over 40,268 cycles / 405 captures, including
a pass with each MUX generator; 20/20 electrical cases across five MOS
corners. Not yet re-run: the transistor co-simulation batch.

## Previous deliverable: digital correction system (revision 6)

`rtl/digital/` implements programmable SPI configuration, fast DFE, binary and
stochastic multiscale correction, digital accumulation, adaptation, static
capture, health gating and a registered analogue phase controller. The system
top is `chaotic_rng_system`; the analogue top is `CHAOTIC_RNG_ANALOG` in
`netlists/digital_gf180mcu/`. That macro contains the V4 physical circuitry and
binary DAC, with no V5 analogue slow path. See `DIGITAL_SYSTEM.md` for the
protocol, register map, numerical formats, timing and build commands.

Validation completed:

- 23 Python infrastructure/export/host-protocol tests.
- 822 independently checked arithmetic vectors across all four modes.
- Pending-register freeze and ten invalid-configuration cases.
- SPI/controller regression: 327 captures, seven safe commits; malformed
  frames, arithmetic and unresolved-rail faults, health gating and isolation.
- Verilator lint and Yosys synthesis with no inferred latches.
- GF180 3.3 V mapping: 13,138 standard cells; summed Liberty cell area
  444,875.1552 um2 (approximately 0.445 mm2, excluding placement overhead,
  routing, clock tree, pads and analogue area).
- GF180 mapped functional simulation matches RTL for 23,380 clock cycles
  and 245 captures, including at least 70 captures in each correction mode.
- 20 electrical cases / 955 checks across `typical`, `ff`, `ss`, `fs`, `sf`:
  five analogue fixtures plus three-iteration RTL/SPICE decision replay for
  each of the three correction modes at every corner. All replay cases
  converged after two runs. Supply 3.3 V, temperature 25 C, passive corners
  typical. No transient noise was injected.

Reports: `results/digital/latest.json`,
`results/digital_synthesis_gf180/summary.json`, and
`results/digital_system/latest.json`. Source/model hashes identify each build.
The mapped netlist is `results/digital_synthesis_gf180/digital_synth.v`.

The analogue count drops from V5's 199 MOS instances to 152. Digital logic is
added; no total area/power saving is claimed. Synthesis is not timing closure:
the 2 ns fixture clock does not demonstrate a realizable 500 MHz digital
implementation. Return-map, full PVT/noise/mismatch, physical implementation
and entropy qualifications remain open.

The sections below record the previous analogue-only milestones.

## Previous deliverable: GF180MCU-D V4/V5 analogue netlist

The user selected GF180MCU. The complete pre-layout analogue netlist is
`netlists/gf180mcu/chaotic_rng_analog.spice`, with four V4/V5 entry points,
explicit process MOS/resistor/MIM devices, pin manifests, device sizing,
geometry checks, and runnable examples. All 35 cases across five MOS corners
at 3.3 V/25 C pass (30 transients plus 4,010 DAC operating points); 20 Python
tests pass. See `GF180_ANALOG_NETLIST.md` for reproduction, sizing changes,
electrical interface and remaining design gates.

The sections below record the earlier generic-model milestone. Its numerical
results and proposed work order should not be mistaken for the GF180 results.

## Completed: initial generic-model functional regression

The installed ngspice 46 executes the actual transistor scaffolds. Run:

```sh
python3 scripts/check_spice.py
python3 -m unittest discover -s tests -v
./scripts/run_ngspice_tests.sh
```

The regression runs 413 simulations: nine fixtures, 401 enabled binary DAC
codes, and disabled DAC cases at -200, 0 and +200. A unique run directory under
`results/ngspice/` retains the simulated source snapshot, validator scripts,
generated sweep decks, waveform tables, logs, `dac_sweep.csv` and `summary.json`.
`latest.json` also contains the full latest report. Reports record the simulator
version, source SHA-256, git revision, numerical limits, measurements and open
performance gates. The source hash distinguishes uncommitted/untracked work from
the recorded parent repository revision.

The runner fails on simulator errors/warnings, timeouts, missing outputs,
malformed/nonfinite data, incomplete coverage and numerical failures. It removes
each expected output before launching its simulation inside the new run
directory. Infrastructure tests deliberately exercise stale data, successful
process exits with errors, invalid dual rails, overlap, bad complements, missing
codes and a reversed DAC step.

### Circuit correction

The binary DAC originally scaled only the current-source transistor in each
weighted slice. Its three steering/dump switches retained unit width, causing
weight-dependent voltage drops. At BT=0.55 V and LP=LN=0.9 V, the original
401-code sweep exhibited:

- one non-monotonic code transition;
- worst DNL approximately 2.7754 LSB;
- zero-code error approximately 1.3950 LSB.

All three switches now scale with the slice multiplier, representing replicated
complete unit branches. The fixed +1 branch is unchanged. The corrected
generic-model sweep has worst INL and DNL below 0.000003 LSB, common-mode current
constant within the regression limit, and disabled latch-port currents below
10 pA. These tiny errors reflect ideal matching in the generic model. They are
not silicon accuracy predictions. The larger switch capacitance requires
subsequent glitch/settling characterization and physical unit-array layout.

### Fixture changes and coverage

| Fixture | Automated functional gate | Still unproven |
|---|---|---|
| Bias/reference startup | VRP/VCM/VRN endpoints and final ripple; BN/BP/BT settling from zero | Supply ramp, PVT, mismatch, noise |
| StrongARM | Route armed during reset; tails enabled after reset release; opposite coarse decisions for opposite inputs; swapped-pair branch decision; return to reset | Near-zero decision probability, offset, resolve-time distribution, static digital capture |
| Pair transfer | H/L and L/H reverse transfer; M/M cancels; monotonic transfer and odd symmetry over +/-120 mV | Target gm, PVT/mismatch, operating common-mode range |
| Physical fold | Equal-magnitude positive/negative branches match; update reduces preset; destination stays off rails | Gain >1, invariant interval, CMFB stability, full return-map sweep |
| Binary DAC | All 401 codes, DNL/INL, monotonicity, constant common mode, disabled output | Dynamic transitions, latch loading, PVT/mismatch |
| SC lane | Correct source/sink polarity and reversal for both products; measured source/sink mismatch | Calibration, window accuracy, mismatch/PVT |
| V5 accumulator/held gm | Reset accuracy, complementary controls, non-overlap, off-rail accumulator, correction polarity | Acquisition-aperture settling/ripple, enable kickback, long hold, calibrated scale |

The pair-current fixture uses tighter ngspice tolerances to resolve symmetry
residuals below 0.1 nA. Its fitted gm difference is about 34.9 uS; the planning
value of 180 uS is not achieved by the current sizing.

The fold fixture's single-point update ratio is about 0.448 for +/-100 mV,
with destination common mode about 1.065 V. This ratio is not a fitted slope.
Branch symmetry passing does **not** meet the required chaotic-map gain gate.

The original V5 fixture drove the 500 fF accumulator to roughly AP=1.37 V and
AN=0.079 V during its window. The smoke fixture now uses explicit low-current
external biases BSCN=0.47 V, BSCP=1.328 V. They are fixture assumptions, not
validated on-chip references. Held accumulator drift and current variation
remain reported measurements without a performance pass claim.

In the 19–25 ns hold window, the accumulator differential has approximately
35.5 mV peak-to-peak variation and the differential held current approximately
16.5 uA peak-to-peak variation. The fixture keeps toggling product controls
during hold, so these figures include switching feedthrough. Compare a frozen
product stream against this case and establish an acquisition settling guard;
the current fixture does not demonstrate a constant correction aperture.

### Regression limits

The numerical limits in `scripts/spice_results.py` are explicit generic-model
functional limits. For example, DAC INL/DNL must stay below 0.05 LSB, the fold
branches must agree within 1 uV, and pair reversal/M/M residuals within 0.1 nA.
These detect topology/decoding regressions. Performance budgets must be derived
from the intended acquisition aperture, PDK sizing and noise model.

## Work identified after the generic-model milestone

1. PDK selection and the initial device port are now complete for GF180MCU-D.
   Further pair-gm characterization and sizing optimization remain.
2. Size the pair/CMFB/integration path and add the full return-map sweep. Establish
   the slope, common-mode stability, linear region and invariant interval before
   any entropy conclusions.
3. Add storage-bank isolation/kickback tests, DAC transition/loading tests, and
   V5 accumulation-sum and held-aperture settling tests.
4. Reconstruct native xschem hierarchy and verify its generated electrical
   connectivity and pin order. No native schematics have been added yet.
5. Implement the SystemC/SystemC-AMS baseline and digital protocol integration
   described in `SC_DFE_Codex_Implementation_and_Test_Plan.md`, then the SC
   arithmetic comparison. No SystemC libraries were found in the inspected
   host installation; confirm an alternate environment or install them first.
6. Continue PVT/noise/mismatch, synthesis, layout/extraction and entropy work.

The V5 RTL file remains an interface contract, not a complete SC filter.
The separately documented GF180 simulations do not imply layout, synthesis,
mixed-signal closed-loop or physical entropy validation.
