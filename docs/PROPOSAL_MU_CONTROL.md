# Proposal: a controllable, stable tent-map slope (μ)

Status: approved and implemented as revision 12 (2026-11-30): P1 as a local bandgap plus a selectable
external reference pin (`VREF_EXT`), P2 as a 5-bit shunted R_TMR trim with the bottom-plate reset, P3
as 5-bit fold-current steering, all in word 27. See `docs/AUDIT_2026-11.md` §19 and
`results/mu_control/README.md`. The text below is the proposal as written.

**Evidence** (testbench copies of the GF180 schematic, closed-loop return maps at the 20 MHz reset
timing):
- `results/slope_control/README.md`: slope-control techniques, 129 maps (`docs/AUDIT_2026-11.md` §17);
- `results/bias_reference/README.md`: bias and timing references, 104 maps (§18).

μ is the effective slope of the map: share·slope − (1 − share). It is 1.60 at the reset setting
(typical, 3.3 V, 25 °C).

## 1. What the simulations showed

### 1.1 What sets μ, and what makes it drift

| Finding | Evidence |
|---|---|
| **μ falls as the fold tail current rises**, about −0.4 to −0.5 % per 1 % of current. This fits a net fold drive made from a strong, compressed pair (degenerated, short-channel) minus a weak pair whose gm still grows with current. | Fold-current sweep (μ 1.94 → 1.32 for 0.6× → 1.4× current); the supply data; the constant-gm bias's temperature behaviour |
| **The bias current is today's dominant supply path.** BN is a 30 kΩ poly resistor from VDD, so the tail current moves +23 % from 3.0 to 3.6 V, and μ moves −19 %/V. | Today: tail 83 → 103 µA, μ 1.695 → 1.511 |
| **The one-shot is not the problem.** Its pulse moves only −2.6 %/V. An ideal supply-independent current ramp (bandgap-referenced) leaves μ at −21 %/V. | Variant B3 |
| **The bias current's poly dependence causes most of μ's process spread.** The timer and the fold already cancel each other: R_TMR·C_RAMP against R_DEG and C_STATE. | Corner spread: today 23 %; ideal constant current 7 % |
| **Temperature:** μ drifts −8.7 % at most over −40 to 125 °C. About half of that is the bias current's poly temperature coefficient. | Today −8.7 %; ideal constant current −4.3 % |

### 1.2 Bias and reference options

| Variant | μ vs supply | μ vs temperature (worst) | μ corner spread | Comment |
|---|---|---|---|---|
| Today: resistor-started BN | −19.1 %/V | −8.7 % | 23 % | |
| **F2: bandgap / poly R current** | **−0.7 %/V** | −8.4 % | 21 % | Removes the supply term |
| F2z: ideal constant, zero-TC current | −0.7 %/V | **−4.3 %** | **7 %** | Upper bound: needs a trimmed or zero-TC reference |
| F1 / F1c: constant-gm bias | −14 / −3 %/V | −26 / **−38 %** | 31–32 % | Wrong for this circuit: its current rises with temperature |
| B3: bandgap current-ramp timer | −20.9 %/V | −9.3 % | 23 % | Pulse becomes supply-flat; μ doesn't improve |
| F2 + B3 | +1.3 %/V | −9.0 % | 20 % | No gain over F2 alone |

### 1.3 Slope-control techniques (fine and coarse μ adjustment)

| Technique | Range simulated | Peak change per unit μ | Fine step | Robustness vs today | Static current |
|---|---|---|---|---|---|
| 3-bit ramp-capacitor trim (today) | 1.17–1.86, 8 steps | −34 mV | — (coarse; uneven 2→3 / 3→4 steps) | — | 0 |
| **R: tapped R_TMR** | 1.29–1.86 | −34 mV | **0.003, monotonic** | Same | **0** |
| A: string-tap threshold | 1.32–1.88 | −35 mV | 0.004 (4 mV threshold steps) | Worst supply-step response | +21 µA |
| B1 / B2: current ramp | 1.27–1.87 | −33 mV | 0.004 | B1: MOS corners ±6 %, −12.8 %/V on the pulse | +65 µA |
| **C2: fold-current steering** | 0.97–2.75 | **+2 mV** (peak-neutral) | Coarse: about 1.4 μ per unit of current moved | Same as today's tails | 0 |
| C1: fold-current scaling | 1.32–1.94 | +16 mV | — | Changes common mode | 0 |

Combining R with C2 sets μ and the peak independently: about ±5 mV of peak for R ±15 %, and ±10 mV
for ±30 %, at constant μ. Jitter is about 1 ps in every case, against 57 ps fine steps.

### 1.4 Other findings

- **Simulation accuracy.** The characterisation decks' 0.5 ns maximum transient step quantised the
  end of the fold. That faked μ errors of ±0.04 and gave a spurious 2.19 mV 10-vs-20 MHz map shift;
  the real figure is 0.03 mV.
  - Fix: `RNG_TRAN_MAXSTEP=.1n` (added).
  - Consequence: twin calibrations made at 0.5 ns may carry a few-percent μ error.
- **The DAC bias (BT) has the same resistor start.** The DAC unit current moves +22 % from 3.0 to
  3.6 V, so the correction's code size drifts with supply. LMS adaptation tracks it, but it is the
  same root cause.

## 2. Proposed changes

### P1: Supply-independent bias current for BN (and BT). Highest value.

Replace the 30 kΩ resistor start of BN with a reference current, and derive BT from the same
reference. In simulation this cuts μ's supply sensitivity from −19 %/V to below 1 %/V. With a zero-TC
or trimmed reference it also halves the temperature drift and shrinks the process spread from 23 %
to about 7 %.

Options, best first:

| Option | What it is | For | Against |
|---|---|---|---|
| **P1a: external reference** | Accept a reference current from the integrator's chip-level bandgap on a new input pin, IREF. Keep the present resistor start as an SPI-selectable fallback. | Smallest macro change; best reference accuracy; no local bandgap | Depends on the chip providing it: ask your teammate |
| **P1b: local bandgap** | Bandgap + V/R (poly) + start-up inside the analogue macro | Self-contained | Area (PNPs, resistors, op-amp); about 30–60 µA; start-up and finite-PSRR verification |
| **P1c: add-on to P1a or P1b** | Zero-TC composite resistor (poly plus a positive-TC resistor), and/or a 4-bit current trim on SPI | Approaches the F2z bound: temperature −4 %, process about 7 % | Trim needs a calibration step |

Not recommended: a constant-gm (beta-multiplier) bias, nor moving the one-shot to a current ramp.

### P2: Fine μ trim, a tapped R_TMR

- **Structure:** a 5-bit (32-tap) section of about 4 kΩ inside R_TMR, giving about 0.003 μ per tap.
  It is linear and monotonic by construction, adds no static current and no new supply path, and
  behaves like today's design across corners, supply and temperature.
- **Keep the 3-bit capacitor trim as the coarse range.** Add reset switches for the switched-out
  capacitors' floating bottom plates, driven by PHI_U_B; these are the suspected cause of the uneven
  steps.
- **Purpose:** recentres μ per chip across process (today's spread 1.40–1.77) and sets the operating
  point finely.

### P3 (optional): Peak-neutral μ control, fold-current steering

- **Structure:** a 4–5-bit current-steering DAC that moves fold current between pair A and pair B at
  a constant total. It uses fold-only legs mirrored from BN, enabled only during UPDATE and mirrored
  by q like the fold tail code.
- **What it gives:** a range of about ±0.3 unit covers μ ≈ 1.25–2.1 with the peak unchanged.
  Together with P2 it lets μ and the peak be set independently.

### Unchanged

- The RC one-shot and its comparator.
- The fold one-shot word (25), and every reset value: the new controls reset to today's behaviour.

## 3. Digital and model changes these imply

| Item | Change |
|---|---|
| Configuration | Word 27 (reserved today): [4:0] fine fold-time tap (P2, reset = today's R_TMR); [9:5] signed steering code (P3, reset 0); [10] reference select (P1a, reset 0 = present resistor start); [14:11] reference trim (P1c, reset mid) |
| Analogue control bus | 72 → about 83 static lines (5 + 5 + 1 + 4), or decoded inside the macro |
| Sequencer | Steering legs gated to UPDATE and mirrored by q (as the fold tail code) |
| ID | `0x43520C` (revision 12); behaviour at reset unchanged, checked with the equivalence bench |
| Models | Twin: μ and peak as calibrated functions of the new codes; SystemC/oracle parity; `rng_spi`/`bringup` encoders; `PROGRAMMING_GUIDE.md` |
| Pins | P1a only: one analogue input (IREF) at the macro edge |

## 4. Verification plan

1. **SPICE**, with `RNG_TRAN_MAXSTEP=.1n`:
   - pulse and μ versus every code at all corners, 3.0–3.6 V and −40 to 125 °C;
   - a non-ideal reference: real bandgap PSRR, start-up, accuracy.
2. **Monte Carlo** of the tap and steering DACs (DNL, monotonicity), the reference current and
   comparator offset.
3. **Layout:** regenerate the analogue macro (`layout/gen`), then DRC/LVS, the extraction (PEX),
   netgen, and post-layout return maps.
4. **Digital:**
   - RTL suite and the revision-11 equivalence bench (unchanged at reset);
   - synthesis, ORFS, sign-off, post-route checks, RTL-SPICE replay.
5. **Twin recalibration** at 0.1 ns; re-check the existing profiles for the time-step error.

## 5. Decisions needed

1. **Approve analogue changes P1–P3**, or a subset. P1 and P2 give most of the benefit; P3 adds
   peak-neutral control.
2. **P1a:** can the chip provide a reference current (or a bandgap voltage) to the macro? If not,
   use P1b.
3. **Calibration procedure:** how μ is to be measured and set per chip. For example, from coarse-bit
   run-length statistics, or with a bring-up step using the observation pins. This needs defining
   before the trim ranges are fixed.

## Not covered by the simulations

- Mismatch and Monte Carlo;
- non-ideal bandgaps and op-amps (they were ideal sources);
- the extracted layout;
- fold-only steering legs: the study changed the shared legs;
- the twin's entropy at μ settings other than 1.60.
