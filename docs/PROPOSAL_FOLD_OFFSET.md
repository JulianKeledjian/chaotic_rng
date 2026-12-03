# Proposal: a robust fold offset (the map's peak)

Status: proposed 2026-12-01; implemented as revision 13 (2026-12-03), with per-direction codes (word 31)
and a branch skew (word 30 [23:20]) added after post-layout simulation: `docs/AUDIT_2026-11.md` §23. Evidence: `results/fold_offset/README.md`
(`scripts/study_fold_offset.py`) and `results/mismatch/README.md` (`scripts/study_mismatch.py`);
`docs/AUDIT_2026-11.md` §21–22. Schematic simulations at the 20 MHz reset timing, typical, 25 °C, 3.3 V
unless stated; mismatch from the PDK (MOS, PNP) plus an assumed poly A_R = 1.5 %·µm.

## 1. The problem

The coarse Monte Carlo of revision 12 (§21) put the map's peak, its fold offset, at 98 ± 97 mV against a
design value of 50 mV. Four of 30 dies had a negative peak: the map collapses to a fixed point and there
is no chaos. The two branches also missed each other at the decision point by ±51 mV (σ, the "apex
jump"). No control of revision 12 moves the peak by more than a few mV.

## 2. What the simulations showed

### 2.1 Where it comes from (mismatch in one block at a time, 10 dies)

| Block | Peak (RMS, mV) | Apex jump (RMS, mV) | σ μ |
|---|---|---|---|
| Latch input pairs (4 / 0.28 µm) and their degeneration | **64** | **41** | 0.007 |
| Integrator update sources XMPCSP/XMPCSN (12 / 0.28 µm PMOS) | **48** | 0 | 0.001 |
| Unity buffers | 6 | **25** | 0.007 |
| Latch tails | 0 | 1 | **0.047** |
| Bias | 0.5 | 0 | 0.032 |
| Switches, logic, regeneration, steering legs | ≤ 1 | 0 | ≤ 0.001 |

- **Integrator sources.** Their mismatch is a differential current integrated straight onto the
  destination bank during UPDATE. It shifts the peak and does not cause a jump.
- **Input pairs and buffers.** Their offsets move the fold's apex away from x = 0, and the coarse
  decision is taken at x = 0. The two branches then meet off the decision point, which shows up as the
  jump.

### 2.2 The coarse comparator does not track the apex

Raw coarse threshold against the fold apex, 26 dies: correlation 0.11. Threshold σ is 26 mV, apex σ
13 mV, and 4 dies have no threshold within ±60 mV.

So the word-28 calibration does not remove the jump. It zeroes the decision at the bank input, but the
apex offset comes from the same buffers and input pairs, weighted differently.

### 2.3 Resizing

Each variant is re-timed so that its nominal μ equals revision 12's (1.595):

- **Why re-timing is needed.** Longer devices raise the fold's gain, because the output conductance of
  the minimum-length devices was leaking charge from the integrating and drain nodes.
- **How.** Every fold-timer ramp capacitor is scaled by k, which shortens the pulse.

| Variant | Timer k | Peak at μ ≈ 1.6 (mV) | Integrator peak (mV RMS) | Input-pair peak / jump (mV RMS) | Buffer jump (mV RMS) |
|---|---|---|---|---|---|
| revision 12 | 1 | 49.7 | 48.0 | 64.1 / 40.7 | 24.6 |
| sources 24 / 1 µm | 0.84 | 66.7 | **8.6** | 63.2 / 40.3 | 24.4 |
| sources 48 / 2 µm | 0.87 | 65.1 | **4.0** | 63.4 / 40.4 | 24.4 |
| input pairs 8 / 0.56 µm | 0.70 | 80.0 | 42.5 | **29.6 / 25.7** | 24.4 |
| input pairs 16 / 1.12 µm | 0.68 | 82.8 | 41.0 | **18.7 / 22.0** | 24.7 |
| **sources 24 / 1 + pairs 8 / 0.56 µm** | **0.635** | 94.2 | **7.6** | **29.6 / 25.8** | 24.6 |

- **Resizing alone is not enough.** The buffer's 25 mV jump does not respond to it, and the input
  pairs would need about 100 times their area to reach a few mV.
- **Side effect: much better robustness.** Nominal μ for the combined variant against revision 12,
  legacy (resistor) bias:
  - corner spread 10 % (revision 12: 22 %);
  - supply −3.4 %/V (revision 12: −22 %/V).

  The output conductance of the short devices was a large part of μ's process and supply dependence.
  Temperature drift is about unchanged (1.63 → 1.47 over −40 to 125 °C).

### 2.4 Peak trim, one code per branch

- **Structure.** A signed current trim on the integrator nodes during UPDATE: units are NMOS copies of
  the DAC unit (gate BT), sinking from W_P or W_N.
- **Why a code per branch.** The branches are straight lines, so an apex offset θ with the decision at
  x = 0 is a branch-dependent offset P ± μθ. A code per branch, selected by q as the steering legs are,
  removes both the peak error and the jump.
- **Calibration**, as it would run on chip: the fold from a zero input (the balanced preset) with the
  branch forced, once per branch. The code that moves the result to the target is chosen, then each die
  is simulated again.

30 dies, mismatch everywhere:

| | Revision 12 + trim (target 49.7 mV) | Resized + trim (target 50 mV) |
|---|---|---|
| Trim step | 1.0 mV / unit | 1.48 mV / unit |
| Peak, untrimmed | 97.5 ± 96.9 mV (−136 … 268) | 103.0 ± 32.0 mV (34 … 159) |
| Peak, one common code | 52.4 ± 21.9 mV | 47.6 ± 1.4 mV (jump unchanged, ±40 mV) |
| **Peak, per branch** | 53.9 ± 22.9 mV (−6 … 134) | **47.6 ± 1.3 mV (44.7 … 49.7)** |
| **Apex jump, per branch** | 5.3 ± 25.1 mV | **0.3 ± 2.2 mV** |
| Fit residual, per branch | 8.4 mV | 2.7 mV (untrimmed 17.8) |
| Codes (8-bit signed, ±127) | 17 of 60 at the end of the range | −32 … +89, none at the end |

- **The trim cannot rescue the revision-12 sizes:** the codes saturate. Resizing plus the trim works.
- The 2.4 mV mean shortfall against the target comes from the simulated calibration picking each code
  in one linear step. A successive approximation against the comparator converges on the target itself.
- **Temperature.** Dies trimmed at 25 °C and run at −40 / 125 °C with the same codes stay within
  2.0 / 4.2 mV RMS of the nominal peak, with a 2.6 / 5.5 mV RMS jump. A start-up calibration is enough.
  The trim units come from BT and the fold current from BN, and both follow the same reference.
- **Process and supply move the nominal peak** of the resized variant by at most about ±8 mV, about
  ±6 codes.

### 2.5 Bandgap amplifier (from §21)

At four times the area and current of the bandgap OTA (OTA_P devices MULT = 4), 200 dies:

| | Revision 12 | OTA_P × 4 |
|---|---|---|
| VBG σ | 41 mV | 21 mV |
| Tail current σ, reference mode | 4.9 % | 4.0 % |
| DAC unit σ | 3.5 % | 2.1 % |
| Start-up | 200 of 200 | 200 of 200 |

μ and the DAC scale are both calibrated, so this change is optional.

## 3. Conclusions

### 3.1 Revision 12's μ control (P1–P3): keep all three

The Monte Carlo finds the trims, the steering DAC and the bias robust:
- monotonic on every die;
- start-up 200 of 200 in both modes.

The μ spread left after resizing comes from the latch tails and the bias: σ 0.06–0.07, range 1.40–1.70
over 30 dies. That needs the coarse trim and the fine trim together. The fine trim's ±0.09 alone is not
enough. The μ calibration procedure (decision 3 of `docs/PROPOSAL_MU_CONTROL.md`) is still undefined,
and now matters.

### 3.2 The fold offset needs both a resize and a per-branch trim

Neither one alone suffices. Recommended, as revision 13:

| | Change | Cost |
|---|---|---|
| **F1** | Integrator update sources XMPCSP/XMPCSN 12 / 0.28 → **24 / 1 µm** (enable switches unchanged). The CMFB loop sets their current, so no bias change is needed. | About 40 µm² more gate area |
| **F2** | Latch input pairs XMAP/XMAN/XMBP/XMBN 4 / 0.28 → **8 / 0.56 µm** | 4× the gate capacitance on H_P/H_N. In these maps the charge share is unchanged and every coarse decision is correct; decision time and noise are not yet checked. |
| **F3** | Fold-timer ramp capacitors × **0.635** (main and coarse), so the reset codes give μ ≈ 1.6 again; re-trim R_TMF and the fine-trim shunts as in the revision-12 calibration | Smaller capacitors |
| **F4** | **Per-branch peak trim:** 127 units per side, NMOS 0.5 / 0.28 µm copies of BT (about 1.5 mV each), in binary groups 1…64, sinking from W_P or W_N through a switch enabled during UPDATE. The digital side drives the groups from the code of the current branch (q), as it drives the steering legs. | 14 dynamic control lines; at most about 1.6 µA (127 × 12.8 nA), only during UPDATE |
| F5 (optional) | Bandgap OTA at four times the area and current | A few µA |

Not recommended:
- **Resizing alone:** the jump stays.
- **The trim alone:** it saturates.
- **One common trim code:** the jump stays.
- **Aiming the word-28 calibration at the apex:** the comparator does not track the apex, and finding
  the apex on chip needs a small known input, which the macro cannot produce.

## 4. Digital changes these imply

| Item | Change |
|---|---|
| Configuration | **Word 29**: [7:0] signed code for q = 0, [15:8] signed code for q = 1, [16] enable, [17] auto-calibrate, [23:18] target peak in trim-DAC codes (reset about 50 mV). Reset: off (trim 0). |
| Auto-calibration | After the word-28 coarse calibration, for each branch: balanced preset (x = 0), the fold with q forced, then a coarse comparison of the result against the target, using the trim DAC as the reference (0.63 mV per code, word-28 code added). An 8-step successive approximation on the branch code, with the majority of 2^n decisions per step (as word 28). The codes are readable back. |
| Triggering (as word 28) | **Automatic:** at every start (each COMMIT with run = 1) when the auto-calibrate bit is set. **Manual re-run:** a COMMIT of the unchanged shadow bank (`W 0x02 0x000001`) recalibrates at any time; generation pauses for the calibration (about 2 ms at 20 MHz with 16 decisions per step, as implemented) and the usual restart. **Manual codes:** with auto-calibrate off, the two peak codes (word 29) and the μ trims (words 25 / 27) are written directly. The live codes are readable back in every mode. Calibration uses the core, so it cannot run in the background while bits are produced; a single calibration holds from −40 to 125 °C (§2.4). |
| Sequencer | Trim groups enabled only during UPDATE, selected by q; never in the first fold unless calibrating (as steering) |
| Models | The twin's peak as a function of the two codes; SystemC and the oracle; `rng_spi`, `bringup`; `PROGRAMMING_GUIDE.md` |
| ID | Revision 13. Behaviour at reset is **not** the same as revision 12: F1–F3 change the analogue part even with the trim off. |

## 5. Verification plan

1. **SPICE, after F1–F3 are implemented:**
   - re-calibrate the timer (`study_mu_control.py --stage cal`);
   - return maps against every control, corners, supply and temperature, both bias modes;
   - the trim's linearity and monotonicity under mismatch of its own units (as the steering DAC);
   - the coarse comparison and the entropy comparison with the larger input pairs: decision time,
     noise S-curve, the DAC correction range.
2. **The calibration in closed loop** in the RTL-SPICE replay, at 30+ Monte Carlo dies and the extreme
   corners.
3. **Layout:** regenerate `layout/gen`, then DRC/LVS, PEX, post-layout maps with the calibrated codes.
4. **Digital:** RTL suite, the equivalence bench, synthesis, ORFS, sign-off.
5. **Twin** re-calibration; entropy at the trimmed operating point.

## 6. Decisions

1. **Resizing (F1–F3): approved (2026-12-01).** Resizing alone already cuts the untrimmed peak spread
   from 97.5 ± 96.9 mV to 103 ± 32 mV, with every die's peak positive (34 … 159 mV), so no die loses its
   chaos. The trim (F4) is still needed for the jump and the remaining spread; F5 is optional.
2. **Target peak: 50 mV (default, programmable in word 29).** It keeps the DFE, the DAC ranges and the
   twin as they are. The resized fold reaches about 94 mV untrimmed, and a higher target could be tried
   on silicon.
3. **μ calibration: automatic at start-up, using the same mechanism as the peak trim.**
   - **How μ is measured.** From the balanced preset (x = 0) one fold gives x1 = P and a second gives
     x2 = P(1 − μ). Comparing x2 with the target P(1 − μ_target) gives the sign of the μ error: −30 mV
     for μ 1.6 at a 50 mV peak, using the trim DAC as the reference.
   - **The search.** A successive approximation on the coarse and fine fold trims (word 25 bits 3:1,
     word 27 bits 4:0).
   - **Order.** Peak, then μ, then peak again: the fine trim moves the peak by a few mV.
   - **Status.** Proposed; to be verified in SPICE with the implementation.

## Not covered

- Transient noise:
  - with the larger input pairs;
  - in the calibration itself (8 bits × 2^n decisions).
- Post-layout parasitics of the resized devices and the trim; wire resistance.
- Mismatch inside the trim DAC (ideal units in this study; its DNL is expected to resemble the steering
  DAC's: monotonic, worst step 0.6 LSB).
- Mismatch at the PVT corners (typical only); the latch tails' contribution to μ (σ 0.047, not resized:
  they are mirrors of BN and must keep its length).
- Entropy at the new operating point.
