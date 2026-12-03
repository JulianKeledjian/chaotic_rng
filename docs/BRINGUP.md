# First-silicon bring-up: chaotic_rng_macro (revision 13)

This is the plan for the first measurements on silicon. Host code:

- `scripts/bringup.py`: the SPI sequence. It is transport-independent, and
  `tests/test_bringup.py` checks it against a register-level fake of the map.
- `scripts/assess_capture.py`: statistics and min-entropy estimates of
  raw-bit captures.
- `scripts/rng_spi.py`: frame and field helpers.

The register map is in `docs/DIGITAL_SYSTEM.md`. Pins and supplies are in
`deliverables/chaotic_rng_macro/README.md`.

## Equipment

| Item | Requirement |
|---|---|
| Supplies | Two 3.3 V supplies, VDD (digital) and VDDA (analogue), each with current readback. VSS and VSSA both at 0 V: they share the substrate. |
| Clock | Square wave on `clk`, up to 20 MHz (signed off at ss/125 °C/3.0 V, revision 11). The reset timing words count clocks; they are qualified at both 10 and 20 MHz, and 20 MHz halves every analogue window (`results/rev11_20mhz`). |
| SPI master | Mode 0, MSB first, 64 clocks per transfer under one CS. SCLK half-period and CS setup/hold of at least 4 `clk` periods, so SCLK ≤ clk/8: 2.5 MHz at 20 MHz, 1.25 MHz at 10 MHz. |
| Capture | Logic analyser or FPGA sampling `raw_bit_o`, `raw_valid_o`, `raw_monitor_valid_o` and `coarse_bit_o` on every rising `clk` edge. Depth ≥ 4 × 10⁷ samples per run, for 10⁶ output bits at about 0.25 Mb/s. |
| Analogue probe | High-impedance buffer, at most 5 pF, on VRP/VCM/VRN/BN/BP/BT (see below). |
| Fault pins | `control_fault_o`, `health_fault_o`, `config_fault_o` on LEDs or the capture. |

## 1. Power-up and reset

1. Hold `rst_n` low and run `clk`.
2. Ramp VDD and VDDA together. No order is required: the digital block drives
   only gates of the analogue block, and the latch outputs drive only gates of
   the synchronisers.
3. Release `rst_n` once both supplies are stable. The release is synchronised
   inside the macro (two flip-flops).
4. Expect all three fault pins low and the generator stopped. The analogue
   standing current is about 0.47 mA at typical (0.44 mA with the comparator
   power gate on). The digital current depends on activity: OpenROAD
   estimates 8.4 mW at its default activity, so use that only as a rough
   ceiling.

## 2. SPI and registers

```python
from bringup import Bringup
b = Bringup(exchange)        # exchange(frame: bytes) -> 8 bytes
b.identify()                 # ID 0x43520D, stopped
b.register_test()            # shadow write/read patterns, restored, no frame fault
```

Pass criteria:
- the ID reads correctly;
- every pattern reads back;
- status bit 3 (configuration/frame fault) stays clear.

A wrong ID with correct framing points to the SPI timing: SCLK must not
exceed `clk`/8.

## 3. Analogue observation pins (DC)

Measure through the high-impedance buffer. Simulated values with no pad load
(`results/pad_loading`):

| Node | tt, 25 °C, 3.3 V | ss, 125 °C, 3.0 V | ff, −40 °C, 3.6 V |
|---|---|---|---|
| VRP | 1.701 | 1.546 | 1.856 |
| VCM | 1.651 | 1.501 | 1.801 |
| VRN | 1.601 | 1.456 | 1.745 |
| BN | 0.903 | 0.934 | 0.856 |
| BP | 2.165 | 1.854 | 2.497 |
| BT | 0.440 | 0.378 | 0.447 |

The reference spacing (VRP − VCM = VCM − VRN, about 50 mV at 3.3 V) scales
with the supply. Loading, from `scripts/study_pad_loading.py`:
- **Stability:** the reference buffers stay stable with up to 10 pF per pin.
  Settling to 0.2 mV after a 10 µA, 20 ns kick slows from 62 ns (unloaded,
  ss) to 288 ns at 5 pF and 392 ns at 10 pF.
- **Leakage:** 100 nA of ESD leakage shifts BN by at most 0.3 mV and BT by at
  most 0.7 mV.
- **Return map:** any pad load of 2 pF or more shifts the closed-loop
  map by up to about 2.8 mV at |x| = 77 mV (about 2 % of effective slope) at
  tt and ff, and not at all at ss. The shift saturates: 2 and 5 pF give
  nearly the same.
- **Calibration and probing:** calibrate (COMMIT) with the pins loaded as
  they will be in use, and do not hang a scope probe directly on them while
  capturing entropy data.

### 3.1 Revision 12: bias reference and VBG

Everything above is at reset (resistor-started bias, as revision 11). Then,
stopped, set word 27 BIAS_SEL = 1 (`mu_control(bias="reference")`, `0x000810`),
COMMIT, wait 20 µs and measure again (schematic, `results/mu_control`):
- `VBG` 1.213 V at tt/25 °C (1.209–1.214 V over −40..125 °C, 1.207–1.222 V
  over the corners). Use ≥ 1 GΩ: its source impedance is about 140 kΩ, and it
  sets the bias.
- `BN` stays at about 0.903 V at tt and no longer moves with the supply:
  sweep VDDA 3.0 → 3.6 V and compare with reset, where BN's current rises
  about 23 %.
- `REF_SEL = 1` (`0x001810`) with 1.20 V on `VREF_EXT`: the bias currents
  scale with `VREF_EXT` (0.6–1.6 V simulated), so a sweep of `VREF_EXT` is a
  direct check of the V/R converter.

If the bandgap is wrong, return to BIAS_SEL = 0: that is revision 11.

### 3.2 Revision 12: coarse-offset calibration

Commit word 28 = `coarse_trim()` (`0x004800`: auto-calibrate, 16 decisions per bit) with
run = 1, then read register `0x06`: bits 11:10 = `11` and the signed code in bits 9:0.
Simulated: about −4 codes at every corner post-layout (0.63 mV per code); a die's code
also carries its random comparator offset, so record the spread over dice and
temperature. Repeat with 2^6 or 2^8 decisions per bit: the codes should agree within
one or two; a wider scatter means comparator noise dominates. Compare the coarse-bit
statistics (`coarse_bit_o`) with and without the trim.

### 3.3 Revision 13: peak and mu calibration

With word 28 auto-calibrating, commit word 29 = `peak_trim(calibrate_peak=True,
calibrate_mu=True)` (`0x071C1C`; word 30 at reset, `0x54EC1F`) with run = 1 and wait about 4 ms
(3.3 ms of calibration at 20 MHz), then `b.calibration()` (registers `0x06`–`0x09`): the coarse code,
the four peak codes (two per source bank) and the timer trims, each flagged calibrated.
- Expected (post-layout simulation, `results/rev13` `pexfull_*`): peak codes about +23 / +16
  (bank 0, q = 0 / 1) and +22 / +18 (bank 1) at typical, +45…+37 at ss, +7…+1 at ff (mismatch
  adds about ±30 on silicon); the q = 0 codes sit about 5 above the q = 1 codes (word 30's branch
  skew). Timer trims near coarse 4 at every corner, fine 1–9.
- Repeat with a COMMIT of the unchanged bank at least ten times: the codes should repeat
  within ±2 (comparator noise in the majority votes). A code at ±127 or a timer trim at
  either end of its range means the target is out of reach (check the bias first).
- Check the peak directly: with the observation pins (section 3) or from the coarse-bit
  statistics, compare the map with the calibration off (word 29 = `0x010000`, codes 0) and
  on; the trimmed map should peak at about 50 mV and its two branches meet at the decision
  point.
- Then cross-check the manual path: write the calibrated values back as manual codes
  (word 29 bits 15:0, words 25/27 trims, bits 17/18 clear) and confirm the same behaviour.

## 4. First runs: bypass, then the recommended configuration

```python
b.run_profile("bypass");       b.wait_trained()   # mode 0, no correction
b.run_profile("recommended");  b.wait_trained()   # mode 2 + every revision-8..10 option
```

`recommended` is mode 2 with:
- fast and slow adaptation, and background adaptation with k = 4;
- hold on saturation;
- health tests armed after training;
- the coarse escape monitor (limit 64, re-INIT on escape);
- the noise-alive monitor;
- the adjacent-agreement test (640 of 1024);
- the fold one-shot at trim 4 with the comparator power gate.

Pass criteria:
- the accepted-sample count reaches TRAIN_SAMPLES (4096) with no controller
  or health fault;
- `raw_valid_o` then pulses;
- monitor register `0x05` shows no chaos, noise or interlock fault.

**Calibration** is a COMMIT (`rng.commit()`, which writes 1 to `0x02`) or a
reset. Either one reloads the configuration and retrains. Recalibrate after
any supply or temperature change you want to characterise.

## 5. Comparator noise

```python
b.noise_sweep()     # deltas 3..27 DAC codes, 256 probe pairs each
```

At ±δ DAC codes the monitor counts ones(−δ) − ones(+δ) = (2Φ(δ/σ) − 1)·2^q.
Each δ therefore gives an estimate of the comparator's input-referred noise
σ in DAC codes; `sigma_codes` averages the well-conditioned points. The
fake-device test recovers its σ = 6 codes within 0.3.

Repeat at each supply and temperature: σ is the physical entropy source
that the digital correction relies on.

## 6. Raw-bit capture plan

Capture each configuration for at least 10⁶ production bits (`raw_valid_o`),
then run:

```sh
python3 scripts/assess_capture.py run.bin --binary --json run.json
```

The script reports the output, monitor and coarse streams separately. For each
it gives the ones fraction, lag-1 to lag-8 autocorrelation, longest run,
agreements per 1024 bits and the 90B-style estimators. For any entropy claim,
use the NIST SP800-90B tool on the same files.

| Series | Settings (CONTROL word 0 and others) | Purpose |
|---|---|---|
| A | `bypass` | Uncorrected baseline |
| B | `recommended` | Production candidate |
| C | Modes 1, 2 and 3 (3 with generators 0/1/2), otherwise `recommended` | Correction architectures |
| D | Output select 0 / 1 / 2 (raw, coarse q, raw XOR q) | Chaos vs noise comparator |
| E | Word 25 trims 0–7; power gate on/off; TMR_EN off | Fold one-shot and gating |
| F | Self-timed evaluation on/off | Throughput vs fixed timing |
| G | No-map baseline (CONTROL bit 12) | Contribution of the map |
| H | B at 3.0 / 3.3 / 3.6 V and −40 / 25 / 125 °C | Corners, recalibrating each time |

For each run, record:
- the configuration words read back from `0x30`–`0x4A`;
- the status register;
- the monitor register;
- the bits per clock (`per_clock` in the report).

Expect about 0.25–0.33 Mb/s raw at 10 MHz in modes 1–2 (docs/AUDIT_2026-11.md §9), and twice that at 20 MHz with the reset timing words.

## 7. Health-test checks

Each alarm should assert `health_fault_o` (or the monitor bit) and gate
`raw_valid_o`. Clear it with a COMMIT after each check.

| Check | Setting | Expect |
|---|---|---|
| Repetition count | Word 15 [6:0] = 2 | `health_fault_o` within a few hundred bits |
| Adaptive proportion | Word 15 [16:7] = 513 | `health_fault_o` within one 1024-bit window |
| Adjacent agreement | Word 26 = `agreement_test(True, 513)` | `health_fault_o`, monitor bit 23 |
| Noise-alive | Word 24 with lo = hi = 15 | Monitor bit 21, `raw_valid_o` gated |
| Chaos (coarse run) | Word 14 [22:16] = 2, output select 1 | Monitor bit 20 |
