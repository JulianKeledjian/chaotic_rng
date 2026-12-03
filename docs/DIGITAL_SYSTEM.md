# Digital correction system — revision 13

## Revision 13: per-branch peak trim and the automatic peak / mu calibration, words 29–31

Revision 13 (ID `0x43520D`, `docs/PROPOSAL_FOLD_OFFSET.md`, `docs/AUDIT_2026-11.md` §22–23)
adds configuration words 29–31, registers `0x07`–`0x09` and 14 analogue controls (bus
bits 93..106; the bus is now 107 bits). The analogue fold is resized (input pairs 8/0.56 um,
integrator sources 24/1 um, fold-timer capacitors scaled), so revision 13 does not reproduce
revision 12 at reset; the reset peak trim (+28 on both branches) puts the typical map at
revision 12's operating point. With words 29/30 left at reset, gates 0..92 and every other
output match revision 10/11/12 on every clock (`tb_pipeline_equiv`), and gates 93..106 carry
the reset code (PTP = 28 from U_ROUTE to UPDATE, else 0).

| Word 29 bits | Field | Controls | Reset |
|---|---|---|---|
| 7:0 | Signed peak code for folds with q = 0 that read bank 0 (−127..127; −128 rejected); about 1.6 mV per code post-layout, positive lowers the peak | 93..99 PTP0..6 (positive), 100..106 PTN0..6 (negative) | +28 |
| 15:8 | The same for q = 1 | as above | +28 |
| 16 | Enable the manual codes | — | 1 |
| 17 | Auto-calibrate the peak codes at each start | — | 0 |
| 18 | Auto-calibrate mu (the word-25 coarse and word-27 fine fold-timer trims) at each start | 67..76 (TMR_T, TMR_F) | 0 |

| Word 30 bits | Field | Reset |
|---|---|---|
| 7:0 | Peak target: trim-DAC codes above the word-28 zero code (about 1.6 mV per code post-layout; 0.625 on the schematic) | 31 (50 mV) |
| 15:8 | Signed second-fold target (mu): codes | −20 (mu 1.6) |
| 19:16 | log2 decisions per search bit (0..8) | 4 |
| 23:20 | Signed branch skew s (−8..7): the peak calibration compares q = 0 folds against the target − ⌈s/2⌉ and q = 1 folds against the target + ⌊s/2⌋ (also in the nested q = 1 re-trim) | 5 |

Word 31 (`0x001C1C`): bits 7:0 / 15:8, the q = 0 / q = 1 codes for the folds that read bank 1
(word 29's serve the folds that read bank 0); word 29's bit 16 enables both words and bits
17/18 calibrate both. The code of a fold is selected by q and the source bank (`bank_o`).
The calibration runs the peak steps once per source bank (four codes).

Branch skew: the calibration folds from a bank zeroed through CAL_Z. Post-layout, that zero is
not the operating one (the destination bank's preset couples into the floating source, and the
clamp's release injects), which leaves an apex jump of about −9 mV after calibration at every
corner and in both directions. It is systematic, so word 30's skew (reset 5, about 8 mV at tt)
removes most of it by offsetting the two branches' calibration targets (`docs/AUDIT_2026-11.md` §23).

Trim drive: from U_ROUTE to the end of UPDATE (the analogue group switches settle into VDD
before ACT_UG opens the fold), the code of the fold's branch q drives |code| on PTP0..6 for
a positive code and on PTN0..6 for a negative one; all fourteen are low otherwise. While
calibrating, q is the forced branch of the step and the code is the trial.

Calibration (`fcal`, after the word-28 calibration, before INIT): no new phase codes; the
fold phases PRESET..U_RELEASE and the coarse-comparison phases C_ROUTE..C_RELEASE are reused
with the flag `fcal` (the CALC/entropy phases and COMMIT are skipped, coarse_o, the coarse-run
monitor and the correction see nothing):
- fold from zero: the source bank routed as in operation; during PRESET also CAL_Z (bus bits
  91/92), which zeroes it through the buffer-input nodes; then it floats through the fold like
  a bank holding x = 0 (a CAL_Z-clamped input missed the layout's branch-dependent coupling
  into the floating bank). The fold tails of the forced branch (never the first-fold code), the
  trial or calibrated peak code;
- mu decisions add a second fold from that bank with q = 1;
- comparison of the bank just written, with the trim DAC at the word-28 code (if active)
  plus the target, clamped to −256..255; decision 1 = above the target.
Steps, each a successive approximation keeping a bit on a majority of 1 among 2^n
decisions: 0/1 the peak code for q = 0/1 (8 bits, offset binary; code = bits − 128, 0 →
−127), 2 the coarse timer trim at fine 0 (3 bits), 3 the fine trim (5 bits), 4/5 the peak
codes again at the final trims. In steps 2/3 every trial timer value first re-trims the
q = 1 peak code (a nested 8-bit search, flag `psub`, decisions against the peak target),
then takes the mu decisions from that peak: the peak moves with the fold time, and against
a fixed target the second fold was not monotonic in the trim (closed-loop SPICE: three of
30 dies ran to mu 2.36 before this). Bit 17 alone runs steps 0/1; bit 18 runs all steps.
The timer gates follow the calibrated trims afterwards (register `0x08` bit 9). A reload
(COMMIT) clears the results; the next start recalibrates. 773 more standard cells than
revision 12 (14,219 vs 13,446, `scripts/synth_digital.py --gf180`).

## Revision 12: tent-map slope (mu) control, word 27

Revision 12 (ID `0x43520C`) adds configuration words 27 and 28 and 21 analogue
controls (bus bits 72..92; the bus is now 93 bits). Word 27 reset `0x000010` reproduces
revision 11: with word 27 left at reset, gates 0..71 and every other output match
revision 10/11 on every clock (`tests/rtl/tb_pipeline_equiv.sv`, 30 random
configurations, 0.94 M clocks), and gates 72..90 hold the revision-11 levels.
The analogue side is in `docs/AUDIT_2026-11.md` §19 and `results/mu_control`.

| Word 27 bits | Field | Controls | Reset |
|---|---|---|---|
| 4:0 | Fine fold-time trim F: R_TMR sections, about 0.105 ns (0.53 %) per code, higher = longer fold = larger mu | 72..76 TMR_F0..4 (static) | 16 (= revision 11) |
| 9:5 | Fold-current steering code S | 77..81 STR_A0..4, 82..86 STR_B0..4 | 0 |
| 10 | Steering enable | — | 0 (off) |
| 11 | BIAS_SEL: 0 = resistor-started BN/BT (revision 11), 1 = supply-independent reference current | 87 BIAS_SEL, 88 BIAS_SEL_B (static) | 0 |
| 12 | REF_SEL: 0 = on-chip bandgap, 1 = the VREF_EXT pin (with BIAS_SEL = 1) | 89 REF_SEL, 90 REF_SEL_B (static) | 0 |

Steering: during UPDATE, with bit 10 set and outside the first fold after INIT,
group i (2^i unit sinks of about 0.68 uA) goes to pair A's tail when S bit i equals q,
else to pair B's (`STR_Ai = steer & (S[i] == q)`, `STR_Bi = steer & (S[i] != q)`);
outside that window all ten are low. With the reset fold code (A gets the H leg for
q = 1) code 31 puts all 31 units on the pair with the larger fold tail and 0 on
the other: S moves the fold drive by 2S − 31 units at constant total current. The
first fold is not steered (its balanced code places the map at its peak).

Word 28 (coarse-offset trim, reset 0 = off): [9:0] signed code, [10] enable,
[11] auto-calibrate, [15:12] log2 decisions per step (0..8). Enabled, the trim DAC
also runs during C_ROUTE..C_CAPTURE with the coarse code (the entropy comparison
keeps the correction's code). Auto-calibration runs at every start from IDLE,
before INIT, in four new phases CAL_ROUTE (21, SETTLE clocks), CAL_EVAL (22,
EVAL clocks or self-timed), CAL_CAPTURE (23) and CAL_RELEASE (24): CAL_Z (bus bits
91/92) ties both bank read nodes to VCM with no bank routed, the latch compares
with the coarse tails, and a 9-bit successive approximation keeps each trial bit
when the majority of 2^n decisions is 1. The result (largest code with a majority
1, minus 256) is applied from INIT on and reads back at register 0x06 {[11] active,
[10] calibrated, [9:0] code}. An unresolved calibration comparison halts, as in
C_CAPTURE. With word 28 at 0 the calibration phases are unreachable and the DAC
stays off outside the entropy comparison.

Change BIAS_SEL or REF_SEL only while stopped, then wait at least 20 us before
setting run: the bias currents settle in 1–8 us after a change (start-up checked
at every corner).

Timing (no functional change): the routed revision-12 macro first failed setup
at ss by 3.6 ns on the phase-duration comparison (`ticks` → incrementer →
compare → `expired_next`), the only violating endpoint. The comparison now
reads `(ticks == 16'hffff) || (d == 1) || (ticks >= d - 2)`, which equals
`ticks_inc >= d - 1` for every 16-bit d, with `d - 2` and `d == 1` registered a
clock early from `duration_of(next_phase)`. The registers are stale only in the
clock after a COMMIT, where `reload_i` forces a phase change and the direct path.
The equivalence bench proves it cycle for cycle against revision 10.

## Revision 11: pipelined for a 20 MHz clock

Revision 11 changes timing only: registers, reset values and results are those
of revision 10. Without the slow-path overlap option (CONTROL 13), every output
and the correction state match revision 10 on every clock. This was checked
against the frozen revision-10 RTL (`tests/rtl/ref_rev10`,
`tests/rtl/tb_pipeline_equiv.sv`) over 720 random configurations, including
faults, mid-run commits and SPI readback: 14.8 M clocks and about 84,000
acquisitions. The ID reads `0x43520B`.

- **Background slow engine.** The mode-2/3 slow term comes from an engine that
  restarts at every capture and reload, like the overlap engine, and pauses
  while `quiet` is high. Without overlap, a timing-only copy of the
  revision-10 engine keeps `busy`, the LFSR readback and the finish clock
  unchanged. Each step's addend (the stochastic delta, or the mode-2 lane
  product from two registered partial products) is registered before it is
  accumulated.
- **Finish pipeline.** The trim code is built ahead, in three registered
  stages, from state that only changes at a capture:
  1. the fast sums for both coarse values;
  2. fast + slow;
  3. round, saturate, noise probe and clamp.

  The finish clock only selects one of two registered codes with the coarse
  bit. The stages hold while `quiet` is high. The code is ready 4 non-quiet
  clocks after a capture, a reload or the engine's last step. The sequencer
  always leaves at least that. The tightest case is the first acquisition
  after a COMMIT in no-map mode with PRESET 1.
- **Sequencer.** The phase-duration, CALC_CYCLES and coarse-run comparisons are
  registered one clock ahead.
- **Arithmetic.** The slow LMS step magnitudes are registered, and their
  rounding uses one adder: floor((v + 2^(s-1) - [v<0]) / 2^s). The slow and
  combined sums are 22 bits, which is exact for any weights.
- **Overlap (CONTROL 13).** Results stay bit-identical. A late engine's finish
  moves by up to 4 clocks: CALC_WAIT = max(1, engine steps + 4 − A), with
  A = PRESET + SETTLE + 7, or PRESET + 4 in no-map mode. The twin models this
  (`ImplRun::iteration_cycles`).
- **Timing.** Pre-layout at ss/125 °C/3.0 V and 50 ns, the worst setup slack
  after repair went from −26.5 ns (revision 10) to +7.2 ns. The routed macro
  closes 50 ns with +3.44 ns setup slack at that corner
  (`results/post_route/TIMING.md`). It grew from 960 × 960 µm to
  1000 × 1000 µm for the extra registers and hold buffers. Mapped area:
  444,237 µm² (revision 10: 411,828 µm²).
- **Clock and timing words.** EVAL, SETTLE, PRESET and UPDATE count clocks.
  The reset words (8 / 2 / 4 / 1) are qualified at both 10 and 20 MHz
  (`results/rev11_20mhz`): at 20 MHz the post-layout return map moves at most
  0.38 mV, and the RTL-SPICE replay passes. So 20 MHz doubles the raw rate
  with the reset bank. SPI: SCLK ≤ clk/8.


- **Adjacent-agreement health test** (word 26, off at reset). Counts
  b[n] = b[n−1] over each 1024-bit window, the same windows as the proportion
  test, and alarms outside [1024 − max, max]. The reset maximum of 640 alarms
  near |lag-1 ρ| > 0.25. The alarm joins `health_fault_o`; monitor word bit 23
  shows it. The repetition and proportion tests cannot see correlation: they
  passed lag-1 ρ up to +0.68 in the twin.
- **FOLD_TIMER comparator power gate** (word 25 bit 4 → control 71 TMR_PG, off
  at reset). Biases the one-shot's comparator only while PHI_U is high, which
  saves about 32 µA. Off reproduces revision 9.

The control bus is 72 bits; the ID read `0x43520A` (revision 11: `0x43520B`).

## Revision 9: fold one-shot and 0.6 pF storage banks

Revision 9 (`AUDIT_2026-11.md` §10) adds `FOLD_TIMER` to the analogue macro
(`spice/common/fold_timer.spice`): an RC ramp (poly R_TMR, MIM ramp capacitor
with a 3-bit trim) compared against VCM ends the fold integration by gating
ACT_U/PHI_U, about 19.8 ns after UPDATE starts (trim 4, typical). The fold length, and
so the map, no longer depends on the digital clock. The storage banks shrink
from 3.333 pF to 0.6 pF. Word 25 holds the enable and trim; it drives the four
new controls TMR_EN, TMR_T0..2 (bus bits 67..70; the bus is now 71 bits). With
the enable cleared the fold lasts UPDATE clocks, as in revision 8. The ID
register reads `0x435209`. Everything else is unchanged from revision 8.

## 10 MHz clock and 3.333 pF storage banks (tape-out step 1)

The digital clock is 10 MHz (clock option (b) of `AUDIT_2026-11.md` §8): the
revision-8 netlist meets 100 ns at ss_125C_3v00 pre-layout. The fold pulse is
UPDATE x clock period, so the storage banks scale with it (`C_STATE` 200 fF ->
3.333 pF, `configs/digital_system.json`). The reset bank is retuned for that
clock: EVAL 8, SETTLE 2, UPDATE 1, PRESET 4 and a balanced first fold
(`0x4A14A1`). That gives about 0.25 Mb/s raw in modes 1-2. Because of this
retune, the reset behaviour is no longer cycle-identical to revision 7;
writing the revision-7 values restores it on a revision-7 macro.

## Revision 8: audit improvements and comparison programmability

Revision 8 follows the architecture/RTL/netlist audit in
[AUDIT_2026-11.md](AUDIT_2026-11.md). Every new option resets to off. With the
revision-7 reset bank the RTL was cycle-identical to revision 7 on every output
(44,919 cycles / 496 captures); the 10 MHz reset bank above has since replaced
those timing defaults. The ID register read `0x435208` (revision 9: `0x435209`).

- **Smaller configuration banks.** Shadow and active words store only their
  defined field bits; a write with any undefined bit is remembered per word
  and still rejected at COMMIT. Mapped GF180 area 466,879 -> 405,390 um2
  (-13 %) with all the additions below.
- **Comparison options** (words 13-15, 24 and CONTROL bits 10-22): output
  select (raw / coarse q / raw XOR q) and the new `coarse_bit_o` port, a
  no-map baseline, programmable tail codes per phase including a balanced
  first fold (unlocks UPDATE = 4..5 without escaping), CALC_CYCLES (one
  analogue timeline for all modes), slow-path overlap (bit-identical, hides
  the mode-2/3 calculation behind the previous acquisition), background
  adaptation, hold-on-saturation.
- **Monitors.** Programmable repetition/proportion cutoffs, health armed after
  training, a noise-alive S-curve monitor, a coarse run-length (chaos)
  monitor with optional auto re-INIT, and a precharge interlock (on by
  default) that halts on stuck or stale latch rails.
- **Hygiene.** Synchronous (reload) clears instead of an asynchronous reset
  derived from logic; a COMMIT clears the sticky SPI frame fault; w0 is
  bounded at +/-127 codes (the 16-bit limit) instead of +/-100.


The current architecture implements all correction arithmetic, stochastic
accumulation, history, coefficient adaptation, sequencing and configuration in
synthesizable SystemVerilog. One analogue macro retains the physical chaotic
source and the final binary current DAC. The V5 current lanes, accumulator
capacitors, held transconductor and SC bias references are absent.

## Revision 7: alignment with the behavioural model

The behavioural SystemC study now lives in `model/` and contains a bit-exact
C++ twin of this RTL. Comparing the two (see
[MODEL_IMPLEMENTATION.md](MODEL_IMPLEMENTATION.md)) led to three changes that
restore the model's noise-shaping result in the implementation:

1. History and rolling sums reset to bipolar +1, as in the model.
2. Slow learning increments are rounded to nearest instead of truncated.
3. The trim DAC unit current is reduced 4.9x (`R_TRIM` 80k -> 320k,
   `configs/digital_system.json`): 26.6 nA instead of 129 nA per code, so one
   code is 0.33 mV at an M-pair input (was 1.71 mV) and +/-200 codes span
   about +/-65 mV (model: +/-80 mV trim, +/-20 mV per coefficient).

The reset register bank also now equals the model's nominal operating point
(mode 2, 23/23 Q8 learning steps = the model's 30 uV rate, 4096 training samples)
and UPDATE = 3 clocks. With UPDATE = 1 the GF180 fold is a contraction to a
fixed point, the coarse decision is constant and its DFE weight becomes
collinear with the constant weight; the model's results (chaotic coarse
decision) are only reproduced with a chaotic fold. UPDATE >= 4 escapes to the
rail from the INIT preset because the integrator's output conductance
(~18 uS) shrinks the map peak below the preset value.

## Entry points

- System integration: `chaotic_rng_system`, generated in
  `netlists/digital_gf180mcu/chaotic_rng_system.v`.
- Digital implementation: `chaotic_rng_digital_top`, in `rtl/digital/`.
- Analogue implementation: `CHAOTIC_RNG_ANALOG`, in
  `netlists/digital_gf180mcu/chaotic_rng_analog.spice`.
- Pin binding: `netlists/digital_gf180mcu/analog_pins.csv` and
  `analog_manifest.json`. The 93-bit registered control bus (72 before revision 12) maps explicitly
  onto the transistor gate terminals. Both members of complementary pairs
  are driven. `LATCH_P/N` feed the digital capture synchronizers.

The system Verilog wrapper declares the analogue macro as a black box for
physical integration. It is not a behavioural substitute for the SPICE circuit.
The macro has internal biases and references; those terminals are observation
outputs, not additional sources to drive. Its 92-terminal simulation interface
does not imply 92 chip pads. I/O pads, power distribution and floorplanning
remain physical integration work.

```mermaid
flowchart LR
  SPI[SPI configuration] --> C[Atomic configuration and coefficient registers]
  H[Captured raw/coarse history] --> F[Fast sign-select arithmetic]
  H --> S[Binary or stochastic slow arithmetic]
  C --> F
  C --> S
  F --> SUM[Digital sum and range check]
  S --> SUM
  SUM --> R[Held DAC code]
  R --> DAC[Analogue segmented DAC]
  DAC --> L[Analogue latch]
  L --> H
  L --> P[Physical fold, storage and CMFB]
  P --> L
```

The remaining analogue circuit contains 196 MOS instances / 3,183 parallel
units, compared with V5's 199 / 3,230. The 47 removed MOS instances are the
44-device slow correction block and three SC bias devices. The trim DAC keeps
its 511 + 1 units and large reference ratio, but its top 4 bits are
thermometer-coded (SEGMENTED_TRIM_DAC: 5 binary slices plus 15 equal 32-unit
segments), which adds 44 MOS instances (152 before) and 22 controls. Under
the PDK mismatch law the binary DAC's major-carry step error (2.6 mV σ) cost
about 0.035 bits on average and up to 0.09 on unlucky chips; segmented it is
0.9 mV σ and about 0.002 bits (`results/dac_requirements/README.md`). Digital standard-cell area is added;
this revision makes no claim of lower total area or power.

## Operating modes and arithmetic

| Mode | Correction |
|---|---|
| 0 | Bypass; DAC disabled |
| 1 | Four fast features: constant, previous two raw bits, current coarse decision |
| 2 | Fast correction plus four binary block-average products |
| 3 | Fast correction plus four stochastic replay products accumulated digitally |

The analogue macro is the same in every mode. These are arithmetic modes,
not two physical analogue topologies. Modes 2 and 3 use disjoint history lags
3..6, 7..14, 15..30 and 31..62. Their lengths are 4, 8, 16 and 32. Signed
rolling sums update using the actual entering and leaving samples. The history
initializes to Boolean one (bipolar +1), the behavioural model's convention
(revision 7; previously Boolean zero). Production-valid is suppressed for
the first two accepted samples in modes 0/1 and first 62 in modes 2/3.

Coefficients use signed 16-bit Q8 DAC-code units: one code is 256 integer
units. The constant w0 is bounded by +/-32,512 (127 codes; revision 8), w1..w3
by +/-25,600 and the slow coefficients by +/-16,384 (64 codes). All eight coefficients are independently loadable and
readable. Fast products are sign selections. Mode 2 uses one shared multiplier
over four clocks; each block product is normalized by its power-of-two length
with an arithmetic shift. The final sum rounds to nearest, ties away from zero.

Mode 3 uses four nonzero 16-bit Fibonacci LFSR states. The update is
`{state[14:0], state[15]^state[13]^state[12]^state[10]}`. For a slow Q8
coefficient `v`, the Boolean coefficient stream is `state < 32768 + 2*v`.
Boolean 1 represents +1. XNOR with the replayed history bit forms the bipolar
product; its signed +/-1 value is added to a digital accumulator. CONTROL
bits 8:7 select the coefficient-stream generator, as an in-silicon
stochastic-computing experiment:

| Bits 8:7 | Generator | Extra clocks |
|---|---|---|
| 0 (reset) | `state < 32768 + 2*v` comparator | 0 |
| 1 | Unbuffered 16-stage MUX chain, `c[i+1] = state[i] ? code[i] : c[i]` | 0 |
| 2 | The same chain with a flip-flop after every MUX. Stage i is selected by `state[15-i]`, because `state[i]` would give every stage the same shifted bit. | 16 fill clocks before the 2^W counted clocks |
| 3 | Rejected at COMMIT | — |

`code = 32768 + 2*v` (all ones at `v = +16384`). In the twin all three give the
same entropy and error (`results/mode3_sng/README.md`). The bits have no
effect outside mode 3. Each lane
replays its whole band repeatedly over `N=2^WINDOW_LOG2` clocks. The normalized
sum is scaled by 64 DAC codes before adding the fast correction. LFSR states
advance only while the stochastic calculation runs, and are readable.

Finite-window stochastic error and cross-stream correlation remain real
algorithmic errors. In particular, a zero coefficient has a 50% coefficient
stream and does not guarantee exactly zero correction over a finite window.
The tests check the actual deterministic sequence against an independent
integer model; they do not assume independent streams or exact equivalence to
the fixed-point result. The LFSRs contribute no credited physical entropy.

The combined command must fit the existing DAC's +/-200-code range. Overflow
raises a sticky fault and halts before enabling the DAC. Coefficient learning
saturates at its bounds and also faults. Fast updates use the captured raw
polarity and the saved fast feature. Slow updates use the signed block average,
`step*sum/length` rounded to nearest with ties away from zero (revision 7;
truncation toward zero slowed learning on the 16- and 32-sample windows
relative to the model). Small slow learning steps can still quantize to zero
for small averages; choose steps accordingly.

Learning occurs only while the accepted sample count is below `TRAIN_SAMPLES`
and the relevant adaptation bit is enabled. Learned coefficients are live
state, separate from the shadow configuration. Production-valid is suppressed
during learning. Clearing adaptation bits freezes coefficients, but applying
any configuration also reloads them: copy desired live coefficients into the
shadow bank before committing if they must be retained.

## Configuration and SPI

The integrator-facing reference (register map, bit fields, SPI timing, COMMIT,
outputs, faults, example sequences) is [PROGRAMMING_GUIDE.md](PROGRAMMING_GUIDE.md).
This section summarises it.

SPI mode 0, MSB first, exactly 64 clocks under one active-low CS assertion:

```text
MOSI first 32 bits:  write[31], address[30:24], data[23:0]
MOSI next 32 bits:   ignored
MISO first 32 bits:  ignored
MISO next 32 bits:   8 zero bits, 24-bit register snapshot
```

Write commands are accepted only when CS deasserts after a complete 64-clock
frame. Truncated/overlong frames set a sticky frame fault and do not write.
Read data is snapshotted after the command phase. Reads and writes are single
register transactions; write responses can contain the previous register value.
MISO has separate data and output-enable ports for connection to an I/O pad.

SCLK, CS and MOSI are synchronized into `clk`; the serial pins never clock
internal logic. **Each SCLK half-period and CS setup/hold interval must be at
least four `clk` periods**, limiting SCLK to `clk/8`. MOSI must be stable before
the rising SCLK edge (mode-0 launch on falling edges). This synchronous
oversampling interface has no asynchronous multi-bit configuration crossing.

| Address | Access | Meaning |
|---|---|---|
| `00` | R | Device/revision ID `0x43520D` (revision 13; revision 12 read `0x43520C`, revision 11 `0x43520B`, revision 10 `0x43520A`) |
| `01` | R | Status: bit 0 run, 1 controller fault, 2 health fault, 3 configuration/frame fault, 4 saturation, 5 arithmetic busy, 6 commit pending, 8:7 mode, 16:9 generation |
| `02` | W | Write exactly `1` to request COMMIT |
| `02` | R | Bit 0 pending, bit 1 configuration rejection, bits 9:2 generation |
| `03` | R | Accepted sample count, saturating at 65,535 |
| `04` | R | Signed, sign-extended actual DAC code |
| `05` | R | Monitors: bits 11:0 last noise-monitor difference (signed), 19:12 escape count, 20 chaos (coarse run) fault, 21 noise-alive fault, 22 precharge-interlock halt, 23 adjacent-agreement fault (revision 10) |
| `06` | R | Revision 12: live coarse-offset trim, bit 11 active, bit 10 calibrated, bits 9:0 signed code |
| `07` | R | Revision 13: live peak trim, bit 17 active, bit 16 calibrated, 15:8 code q = 1, 7:0 code q = 0 |
| `08` | R | Revision 13: live fold-timer trims, bit 9 calibrated and applied, 8 calibrated, 7:5 coarse, 4:0 fine |
| `09` | R | Revision 13: live peak codes for folds reading bank 1, 15:8 q = 1, 7:0 q = 0 |
| `10..2F` | R/W | Shadow words 0..31 (29..31 reserved in revision 12, 27..31 before) |
| `30..4F` | R | Active configuration words 0..31 |
| `50..57` | R | Live fast then slow coefficients, signed low 16 bits |
| `58..5B` | R | Live four LFSR states, low 16 bits |

| Word | Setting | Reset shadow value / accepted range |
|---|---|---|
| 0 | CONTROL | `0x42`: stopped, feedback enabled, mode 2, production/adaptation disabled |
| 1 | Fast learning step, Q8 | 23 / 0..255 |
| 2 | Slow learning step, Q8 | 23 / 0..255 |
| 3 | WINDOW_LOG2 | 8 / 5..12 |
| 4 | TRAIN_SAMPLES | 4096 / 0..65,535 |
| 5..8 | Four LFSR seeds | `1ACE`, `BEEF`, `5317`, `CAFE` / 1..65,535 |
| 9 | Evaluate clocks | 8 / 8..65,535 (rev 7: 256 at the 2 ns fixture clock) |
| 10 | Settle clocks | 2 / 1..65,535 (rev 7: 64) |
| 11 | Integration update clocks | 1 / 1..65,535 (rev 7: 3). With the fold one-shot enabled (word 25, reset) the fold lasts the one-shot pulse and UPDATE is only its window; disabled, the fold lasts UPDATE clocks |
| 12 | Preset clocks | 4 / 1..65,535 (rev 7: 100) |
| 13 | Tail codes {ta,tb} (each {H,M,L}): 5:0 coarse, 11:6 entropy, 17:12 fold for q=1 (q=0 mirrored), 23:18 first fold after INIT | `0x4A14A1` (AH/BL, AM/BM, AH/BL, balanced M/M first fold) / no code all-off. Revision-7 codes: `0x8614A1` |
| 14 | 15:0 CALC_CYCLES (minimum CALC_WAIT clocks, 0 off); 22:16 coarse run limit (0 off, 2..127) | 0 |
| 15 | 6:0 repetition (run) cutoff; 16:7 maximum ones per 1024 (minimum = 1024 - maximum) | 64 / 2..127; 768 / 513..1023 |
| 16 | Fast coefficient w0 (constant) | 0 / signed +/-32,512 (127 codes) |
| 17..19 | Fast coefficients w1..w3 | 0 / signed +/-25,600 |
| 20..23 | Four slow coefficients | 0 / signed +/-16,384 |
| 24 | Noise-alive monitor: 3:0 period log2 p (2..15), 9:4 delta codes (1..63), 13:10 pairs log2 q (1..10), 17:14 lo, 21:18 hi (sixteenths, lo <= hi) | `0x3D1898`: every 256th, delta 9, 64 pairs, 4..15/16 |
| 25 | Fold one-shot (FOLD_TIMER): 0 enable (TMR_EN; 0 = the fold lasts UPDATE clocks), 3:1 ramp trim (TMR_T0..2; about 12.8 + 1.75 x trim ns at typical), 4 comparator power gate (TMR_PG, revision 10). Static levels on controls 67..71 | `0x000009`: enabled, trim 4 (about 19.8 ns), always biased |
| 26 | Revision 10 adjacent-agreement test: 9:0 maximum agreements per 1024 bits (513..1023; minimum = 1024 − maximum), 10 enable | `0x000280`: off, 640 |
| 27 | Revision 12 mu control: 4:0 fine fold trim (TMR_F0..4), 9:5 steering code, 10 steering enable, 11 BIAS_SEL, 12 REF_SEL (controls 72..90; see the revision-12 section) | `0x000010`: fine 16, no steering, resistor bias, bandgap (= revision 11) |
| 28 | Revision 12 coarse-offset trim: 9:0 signed code (−256..255), 10 enable, 11 auto-calibrate at each start, 15:12 log2 decisions per step (0..8); CAL_Z on controls 91/92 | 0: off |
| 29 | Revision 13 peak trim: 7:0 / 15:8 signed codes for q = 0 / 1 (−127..127), 16 enable, 17 auto-calibrate the peak, 18 auto-calibrate mu; not 17/18 with the no-map baseline (controls 93..106) | `0x011C1C`: +28 / +28, on |
| 30 | Revision 13 calibration targets: 7:0 peak (codes), 15:8 signed second fold (codes), 19:16 log2 decisions per step (0..8), 23:20 signed branch skew (calibration targets: q = 0 −⌈s/2⌉, q = 1 +⌊s/2⌋) | `0x54EC1F`: 31, −20, 16, skew 5 |
| 31 | Revision 13 peak codes for folds reading bank 1: 7:0 / 15:8 signed codes for q = 0 / 1 (−127..127) | `0x001C1C`: +28 / +28 |

CONTROL: bit 0 run, bit 1 feedback enable, bit 2 production enable,
bit 3 fast adaptation enable, bit 4 slow adaptation enable, bits 6:5 mode,
bits 8:7 mode-3 generator (0 LFSR comparator, 1 MUX chain, 2 pipelined MUX
chain; 3 is invalid), bit 9 self-timed evaluation. Revision 8 (all 0 at
reset): bits 11:10 output bit (0 raw entropy decision, 1 coarse q, 2 raw XOR q;
3 invalid), 12 no-map baseline (skip the coarse comparison and the fold; each
acquisition reads a freshly preset bank; invalid with output 1/2), 13
slow-path overlap, 14 health tests start after training, 15 disable the
precharge interlock, 16 hold on saturation (clamp the weight or code and flag
status bit 4 instead of halting), 17 re-INIT after an escape, 18 noise-alive
monitor, 22:19 background adaptation log2 k (0 frozen). Bit 23 must be zero.

Revision-8 semantics:

- **Output select.** Learning, history and the noise monitor always use the
  raw entropy decision; only `raw_bit_o` and the health tests change.
  `coarse_bit_o` carries q of the same acquisition with `raw_monitor_valid_o`.
  The chaos fault gates `raw_valid_o` only when the output uses q.
- **Tail codes.** The analogue macro has three tail sources per input pair
  (1, 3.25, 5.5 units). Non-default codes change the latch speed and the fold
  common mode and need SPICE requalification. A balanced (M/M) first fold has
  zero differential drive, so x[1] is the decayed preset (the map peak), inside
  the attractor; with it UPDATE = 4 and 5 run without escaping (twin and SPICE,
  `results/rev8_twin`, `results/first_fold`).
- **CALC_CYCLES** makes CALC_WAIT last max(time to result, CALC_CYCLES), so the
  read-bank hold time, and with it the map, is the same in every mode.
- **Slow-path overlap.** The slow term for acquisition n+1 is computed from
  E_CAPTURE(n)+1, pausing in the coarse aperture and the fold (`quiet`).
  Results are bit-identical; CALC_WAIT shrinks to max(1, engine steps -
  (PRESET + SETTLE + 7)), so mode 3 at W <= 7 costs no extra time at reset
  timing. Revision 11: max(1, engine steps + 4 - (PRESET + SETTLE + 7)).
- **Background adaptation.** After training, the normal LMS update is applied
  to every 2^k-th accepted sample; the output stays eligible.
- **Noise-alive monitor.** Every 2^p-th post-training acquisition is a probe
  at code +/-delta (alternating). Probe decisions are not output and do not
  enter history, learning, the sample count or the health tests. After 2^q
  probes of each sign, ones(-delta) - ones(+delta) must lie in
  [lo, hi] * 2^q / 16; it is ~0.68 * 2^q for delta = sigma, -> 2^q if the
  noise vanishes and -> 0 if the comparator ignores the DAC.
- **Precharge interlock.** At the end of C_ROUTE and E_SETTLE both
  synchronised rails must read low (latch precharged); otherwise HALT and
  monitor bit 22.
- **Health arming.** With bit 14 the repetition/proportion tests see only
  post-training bits (a start-up test on the operating source).

Self-timed evaluation (bit 9): C_EVAL and E_EVAL end as soon as the
synchronised latch rails are complementary and stable (`good`), instead of
after EVAL clocks; EVAL becomes the timeout, after which an unresolved latch
halts exactly as in fixed-time mode. With the GF180 latch (rails valid about
5.5 ns / 10.5 ns after the tails enable, measured in closed-loop
co-simulation) coarse EVAL lasts 7 clocks and entropy EVAL 10 instead of
256: 264 instead of 759 clocks per bit in mode 2 (2.9x; about 1.9 Mb/s raw at
a 2 ns clock). Decisions are unchanged, because the latch has already
resolved when it is captured. The map calibration was fitted with
fixed-time iterations; shorter iterations change bank hold times, so
recalibrate before crediting self-timed output.
Coefficient writes encode two's complement in
the low 16 bits with the upper eight bits zero. Unused high bits of bounded
numeric settings must also be zero. Active configuration resets to stopped.

COMMIT first validates every setting, freezes shadow writes while pending,
then applies the complete register bank at idle or after the current physical
update has been isolated. Every commit restarts the sequence, reloads shadow
coefficients and seeds, clears digital history/training and rearms arithmetic
and raw-health alarms. Starting again presets both physical storage banks.
It is a controlled restart, not seamless state-preserving mode switching.
Read back live coefficients before committing if needed. Invalid configuration
leaves the active bank untouched and blocks production-valid; a subsequent
valid commit clears that configuration error. A serial frame error is cleared
by the next applied COMMIT (revision 8; previously it required external reset). Raw monitoring continues when health checks block production.

`scripts/rng_spi.py` supplies transport-independent Python framing, register
access, coefficient writes and commit acknowledgement. Example with a board
driver implementing `exchange(bytes)->bytes`:

```python
from rng_spi import RNG
rng = RNG(exchange)
assert rng.read(0) == 0x43520B
rng.coefficient(0, 20 * 256)
rng.coefficient(4, 4 * 256)
rng.stage(0, 0x63)  # run + feedback + stochastic mode, production disabled
rng.commit()
```

## Timing and fault behaviour

The sequencer performs preset, coarse comparison/capture, digital calculation,
entropy comparison/capture, physical fold/update, isolation and bank commit.
All 93 transistor controls are registered together (67..71: the static fold one-shot enable, trim and power gate; 72..76 and 87..90: the static revision-12 fine trim and bias/reference selects; 77..86: the steering switches, active only during UPDATE; 91..92: CAL_Z, only in the calibration phases). DAC coding: with
`offset = 256 + trim`, SN0..SN4 = `offset[4:0]` and SP0..SP4 their complement;
SNTj = `offset[8:5] > j` and SPTj its complement (j = 0..14); all DAC switches
are off and ET_B is high outside the entropy aperture. The DAC code remains
constant throughout the entropy aperture. Computation stalls the sequencer
before that aperture; SPI traffic never determines individual analogue phases.
Capture requires complementary rails stable across consecutive synchronized
samples. Invalid rails, arithmetic overflow or an invalid pending/capture
protocol halt with the latch precharged and both integration/latch routes off.

Raw health checks are engineering run-length and proportion alarms inherited
from V4. They are not entropy certification or an extractor. Output remains
raw, with a separate validity flag.

The electrical replay uses a **2 ns fixture clock**, 512 ns comparison windows,
128 ns settling, 200 ns preset and a 6 ns (UPDATE = 3 clocks) physical integration pulse. These are
simulation settings, **not a timing-closed 500 MHz digital implementation**.
Since revision 9 the fold one-shot sets the physical fold duration, so the
clock period no longer does; the timing words still count clocks
(`results/rev11_20mhz` qualifies the reset words at 10 and 20 MHz).
Changing timing registers enforces structural bounds only, not analogue
settling or stability guarantees.

## Build and validation

From the repository root:

```sh
python3 scripts/build_digital_system.py
python3 scripts/build_digital_system.py --check
python3 -m unittest discover -s tests -v
python3 scripts/run_digital_tests.py
python3 scripts/synth_digital.py --gf180
python3 scripts/validate_mapped_digital.py
python3 scripts/validate_digital_system.py --corners typical ff ss fs sf
```

The synthesis script uses installed Yosys or the workspace-local YoWASP
package. To install the latter without modifying system packages:

```sh
python3 -m pip install --target build/tools yowasp-yosys
```

GF180 mapping uses `gf180mcu_fd_sc_mcu9t5v0__tt_025C_3v30.lib`. The mapped
netlist is `results/digital_synthesis_gf180/digital_synth.v`. Synthesis and
validation reports record source/model hashes. The mapped comparison uses
the PDK's functional Verilog models with no SDF timing delays.

Revision 8: the GF180 mapping contains **12,112 standard cells**, summed
Liberty cell area **405,389.8 um2** (revision 7: 13,827 cells / 466,878.6 um2).
This excludes analogue area, placement whitespace, clock distribution, routing
and pads. The mapped netlist matches the RTL over **79,249 cycles and 829
captures** (modes 1-3, self-timed, both MUX generators, and revision-8 option
passes). Revision 8 at reset is cycle-identical to revision 7 (44,919 cycles /
496 captures). Arithmetic tests cover **2,281 reference vectors**; `tb_rev8`
covers every revision-8 option; **23 Python tests** pass; model ctest 10/10
(SystemC = twin, 108/108 runs). All **25 electrical cases** pass across the five
MOS corners. Pre-layout STA (`scripts/sta_digital.sh`) does not meet 20 ns
(tt -17.5 ns, ss -55 ns after buffering/sizing); see AUDIT_2026-11.md section 4.

The independent arithmetic regression covers all four modes, signed rounding,
rolling history boundaries, learning/freeze behaviour, stochastic endpoints
(all three coefficient-stream generators),
multiple stream lengths, seed progression and arithmetic faults. Controller
tests cover SPI readback, atomic mode changes, warmup/training output gating,
raw health failure, malformed frames, stable DAC codes and route isolation.

The electrical check performs three actual physical iterations per mode and
MOS corner. It replays RTL controls into ngspice, samples the measured coarse
and entropy decisions, feeds those decisions back to the RTL and repeats until
the complete decision sequence agrees. This checks digital/analogue feedback
and pin binding. It is deterministic sampled-decision coupling, not continuous
mixed-language transient-noise simulation. Passive corners remain typical;
supply is 3.3 V and temperature 25 C.

## Remaining qualification

Required before silicon claims: digital timing closure and output drive/skew,
CDC/reset implementation checks, measured stochastic accuracy/latency/power
trade-offs, return-map gain and invariant interval, analogue voltage/temperature
and passive corners, mismatch/noise, native schematic/layout, DRC/LVS,
extraction, pad integration and entropy assessment. The original V4/V5
reference files and simulations remain available for comparisons.
