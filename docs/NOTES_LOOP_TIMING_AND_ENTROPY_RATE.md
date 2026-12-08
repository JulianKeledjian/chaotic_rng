# Notes: loop timing, self-clocking and entropy rate (for a later revision)

Status: discussion notes, 2026-12-04, after revision 13. Nothing here is implemented or decided.
Evidence referred to: `docs/AUDIT_2026-11.md` §9 (fold-timing prototypes), §10, §12 (samplers), §23;
`results/fold_timing/README.md`; `results/rev13/dynamics/`.

## 1. What is self-timed today

- **Fold one-shot (revision 9, word 25):** the fold's duration comes from an analogue timer, not from
  clock counts, so the map does not depend on the digital clock. The revision-13 μ calibration trims
  this timer.
- **Self-timed evaluation (CONTROL bit 9):** each comparison ends when the latch resolves instead of
  after a fixed number of clocks.
- Everything else (phases, CALC, handshakes) is clocked; about 0.49 Mb/s in mode 2 at 20 MHz.

## 2. The question: does a self-clocked loop run at the maximum-entropy rate?

No. A self-clocked loop runs as fast as its own delays allow (one-shots, settling, latch resolution).
Those delays are fixed by design. Nothing in a completion-detection loop measures entropy.

The useful figure is the **entropy rate = bits per second × entropy per bit**, and the two trade off:
- Faster: less settling of the banks, less latch reset, less time for the decision-feedback threshold.
  The previous state leaks into the next decision, the bits correlate, and entropy per bit falls.
- Slower: more entropy per bit, fewer bits per second.

There is an optimum. A self-timed loop sits at "as soon as possible", which tends towards the fast,
correlated side. The only adaptive element today is self-timed evaluation, which waits longer for
small (near-threshold) inputs.

## 3. Architectures considered (SystemC study, audit §9–10)

| Option | What it is | Throughput (model) | Output quality | Verdict |
|---|---|---|---|---|
| Clocked + fold one-shot (current) | Clocked sequencer; analogue-timed fold | ~0.49 Mb/s (mode 2, 20 MHz) | Reference | In use |
| Lockstep self-timed | The analogue loop sequences itself (one-shots, latch completion detection) and hands each decision to the clocked digital by request/acknowledge | 2.5 Mb/s at 10 MHz digital; 4.2–4.5 Mb/s at 50 MHz | Decisions bit-identical to clocked | **Recommended future option**, not implemented |
| Free-running | The analogue loop runs on its own; decisions go to a FIFO; the correction is out of the loop | 6.5–10.7 Mb/s | Model Shannon entropy per bit (h) 0.83 / 0.63 / 0.40 (nominal / fast / slow memory) vs 0.98 with feedback; lag-1 ρ +0.37…+0.62; the repetition and proportion tests saw nothing | **Not recommended** while decision feedback is needed |

Why free-running loses: output quality depends on the decision-feedback threshold (the correction's
prediction from recent history, applied through the trim DAC each sample). If the analogue runs ahead
of the digital, the threshold cannot follow sample by sample.

## 4. Architectures that target entropy explicitly

1. **Closed-loop tuning (measure entropy and adjust).**
   - An on-line noise or entropy estimate drives a knob: timing words, latch tails, μ, rate.
   - The sensor already exists: the noise-alive monitor applies ±Δ threshold probes, and
     ones(−Δ) − ones(+Δ) estimates the comparator noise in DAC codes, which governs entropy per bit.
   - **Possible today in firmware:** sweep words 9–12 (EVAL/SETTLE/UPDATE/PRESET clocks), 13 (latch
     tails), 25/27/30 (μ), and the clock; per setting read register `0x05` and capture bits; keep the
     best entropy rate.
2. **Decimation:** iterate the map k times per output bit. Noise is amplified by about μ per iteration,
   so after k folds the noise has grown by μ^k. Choose k (fixed, or adaptively from the measured noise)
   so that each output bit carries close to one bit. This is the chaotic-map counterpart of
   jitter-accumulation ring-oscillator generators. It trades rate for quality per bit. In RTL it is
   small: output every k-th bit.
3. **Entropy-predictive or event-based samplers** (keep only "good" samples): rejected in audit §12.
   Each discards entropy, and the controller cannot reliably rank samples.

**Caution on self-optimising hardware:** a loop that maximises an on-chip estimate optimises the
estimator, not the true entropy. On-chip estimators are weak: the repetition and proportion tests
missed the free-running correlation. The estimate can also be pushed by an attacker through supply or
temperature. Standard practice (SP 800-90B, AIS-31) is a fixed, characterised operating point plus
health tests plus a conditioner.

## 5. Recommended path

1. **On silicon, choose the operating point by measurement (firmware sweep, §4.1).** Fix the best
   setting in the bring-up profile, and recheck it over temperature and supply. No RTL change.
2. **For throughput: lockstep self-timed**, as its own revision. Steps:
   - validate the model's assumptions in SPICE first: latch resolution time against input, one-shot
     accuracy over corners, settling of the state buffers and DAC, preset τ;
   - design completion detection, a watchdog and req/ack synchronisers in the macro;
   - re-host the revision-13 start-up calibration (it reuses the sequencer phases);
   - extend verification beyond the current STA and replay flow to asynchronous timing.
   - Expected gain 5–9× in rate, with decisions identical to clocked.
3. **For quality per bit: decimation** (§4.2), if silicon shows entropy per bit is too low. Small RTL
   change.
4. **Always: a conditioner** (hash or extractor) after the raw stream for any certified use, whatever
   the architecture.

## 6. Related open items from the same review

- **Reset defaults (user's decision):**
  - background adaptation on at reset (CONTROL 22:19 = 4 + hold): frozen weights tripped health alarms
    in 5 of 9 model cases;
  - BIAS_SEL = 1 (bandgap) at reset: μ stops following the supply.
- **μ target:** revision 13 lands μ at 1.49–1.57; word 30 [15:8] = −21 should centre tt (unverified).
- **Trim step at code 0:** about 3.6 mV either side at ff, which limits resolution near zero.
- **Model:** add a per-branch map (two peaks and slopes) to quantify the residual apex jump's entropy
  cost.
- **Comparator noise:** still unsimulated (C4). Silicon captures (`scripts/assess_capture.py`, the NIST
  SP800-90B tool) are the real test.
- **Selectable bias p:** best done off-chip from the unbiased stream (p = T/2^k). On-chip it would
  need an asymmetric LMS update (+a / −b gives p = b/(a+b)), with health-test bounds and the
  noise-alive check following p.
