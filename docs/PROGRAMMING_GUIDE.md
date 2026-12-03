# chaotic_rng_macro: register and interfacing guide

Revision 13 (SPI device ID `0x43520D`). This guide is for whoever connects the
hard macro to a chip and drives it from a host. It covers the pins and their
timing, the SPI protocol, every register and configuration bit, the COMMIT
procedure, the outputs and faults, and example sequences.

Companion documents:
- `deliverables/chaotic_rng_macro/README.md`: pin positions, supplies, sign-off.
- `docs/BRINGUP.md`: the first-silicon test plan.
- `docs/DIGITAL_SYSTEM.md`: the internal design, arithmetic and revision notes.

Paths are relative to the `chaotic_rng` project. In the deliverable folder,
this guide sits next to the README. Everything here was checked against the
RTL in `rtl/digital/`. The examples of sections 3 and 8 were simulated at
20 MHz with the minimum SPI timing.

## 1. Quick start

1. Power VDD/VDDA (3.3 V) and start `clk`, up to 20 MHz.
2. Hold `rst_n` low, then release it. Wait at least 4 `clk` periods.
3. Read register `0x00`: it returns `0x43520D`.
4. Write the configuration words you need into the shadow bank (`0x10 + word`).
5. Write `1` to register `0x02` (COMMIT).
6. Wait until register `0x03` (accepted samples) reaches TRAIN_SAMPLES (word 4).
7. Take `raw_bit_o` on every `clk` cycle where `raw_valid_o` is high.

After reset the generator is stopped, and the active configuration is all
zero. The shadow bank already holds the reset values, so step 4 can be as
short as one CONTROL write. CONTROL `0x00005F`, for example, runs mode 2 with
learning and production enabled.

With the host helpers (`scripts/rng_spi.py`, `scripts/bringup.py`), where
`exchange` performs one 8-byte mode-0 SPI transfer:

```python
from bringup import Bringup
b = Bringup(exchange)
b.identify()                 # ID 0x43520D, stopped
b.run_profile("recommended") # stage the recommended words, COMMIT, verify
b.wait_trained()             # sample count reaches TRAIN_SAMPLES, no faults
```

## 2. Signals

### 2.1 Digital pins (right edge)

| Pin | Dir | Clocking | Function |
|---|---|---|---|
| `clk` | in | — | System clock. Everything, SPI included, runs on it. Signed off at 20 MHz (50 ns) at ss/125 °C/3.0 V; the reset timing words are also qualified at 10 MHz. Must run for SPI access. |
| `rst_n` | in | asynchronous | Active-low reset. Assertion is asynchronous; release passes a 2-flop synchroniser, so internal reset ends 2 `clk` edges later. |
| `spi_sclk_i`, `spi_cs_n_i`, `spi_mosi_i` | in | asynchronous | SPI mode 0. Each passes a 2-flop synchroniser (section 3). |
| `spi_miso_o` | out | `clk` | SPI data out, registered. |
| `spi_miso_oe_o` | out | combinational | `!spi_cs_n_i` while not in reset: the enable for a tristate pad. |
| `raw_bit_o` | out | `clk` | Generated bit. It changes once per acquisition and holds until the next one. Its source is set by CONTROL bits 11:10. |
| `raw_monitor_valid_o` | out | `clk` | One-clock strobe at every accepted acquisition, whether eligible or not. Noise probes do not strobe. |
| `raw_valid_o` | out | `clk` | One-clock strobe: `raw_bit_o` is an eligible output bit (section 7.3). |
| `coarse_bit_o` | out | `clk` | Coarse (chaotic-symbol) decision q of the same acquisition, strobed with `raw_monitor_valid_o`. |
| `control_fault_o` | out | `clk` | Sequencer halted, or arithmetic fault (section 7.5). |
| `health_fault_o` | out | `clk` | Repetition, proportion or adjacent-agreement alarm (sticky). |
| `config_fault_o` | out | `clk` | Configuration rejected, or malformed SPI frame (sticky). |

All outputs except `spi_miso_oe_o` come from flip-flops or from gates on
flip-flops, all clocked by `clk`. Treat them as synchronous to `clk` and sample
them on a rising `clk` edge. `raw_valid_o` is an AND of registered signals: it
is clean at the sampling edge, but must not be used as a clock or an
asynchronous enable.

**Output timing** (routed design, OpenRCX extraction, 50 fF load, measured from
the `clk` pin):

| Output | Max clock-to-output, ss/125 °C/3.0 V | Min clock-to-output, ff/−40 °C/3.6 V |
|---|---|---|
| `raw_valid_o` | 22.5 ns | 3.5 ns |
| `control_fault_o` | 18.5 ns | 4.3 ns |
| `config_fault_o` | 15.6 ns | 3.7 ns |
| `spi_miso_o` | 12.5 ns | 3.5 ns |
| `raw_bit_o`, `raw_monitor_valid_o` | 11.9 ns | 3.2 ns |
| `health_fault_o` | 11.2 ns | 3.1 ns |
| `coarse_bit_o` | 9.3 ns | 2.5 ns |

At 20 MHz the outputs are stable from 22.5 ns after one rising edge to 2.5 ns
after the next. A receiver on the same clock therefore captures them on the
following edge with about 27 ns of setup margin. The sign-off SDC
(`chaotic_rng_macro.sdc`) declares a 10 ns output delay and treats the SPI
inputs and `rst_n` as asynchronous (false paths).

### 2.2 Analogue pins (bottom edge)

`VRP`, `VCM` and `VRN` are reference-buffer outputs. `BN`, `BP` and `BT` are
diode-connected bias nodes. They are for observation only: measure them
through a high-impedance buffer, or leave them open. Never drive or load them.

Revision 12 adds two:
- **`VBG`** (output, observation only): the on-chip bandgap, about 1.21 V while
  word 27 BIAS_SEL = 1 (meaningless otherwise). Its source impedance is about
  140 kΩ and it feeds the bias reference when REF_SEL = 0, so a load moves the
  bias: observe it at ≥ 1 GΩ (a 10 MΩ meter reads about 1.4 % low and shifts the
  bias by as much), or leave it open.
- **`VREF_EXT`** (input): an external reference voltage, used only with
  BIAS_SEL = 1 and REF_SEL = 1. The bias currents scale with it
  (I_REF = VREF_EXT / R_VR; 1.2 V gives the revision-11 currents, 0.6–1.6 V was
  simulated). High impedance (a MOS gate behind a transmission gate). Leave it
  open, or tie it to a quiet reference, when REF_SEL = 0.

### 2.3 Supplies

There are two 3.3 V domains: digital `VDD`/`VSS` (core ring, all four edges)
and analogue `VDDA`/`VSSA` (left edge). See the deliverable README for
positions and the shared-substrate note.

## 3. SPI protocol

### 3.1 Frame

One transaction is exactly 64 SCLK cycles under one CS assertion. The format
is mode 0 (SCLK idles low, data sampled on the rising edge), MSB first.

| SCLK rising edges | MOSI (host → macro) | MISO (macro → host) |
|---|---|---|
| 1 | `write` (1 = write, 0 = read) | 0 |
| 2–8 | `address[6:0]` | 0 |
| 9–32 | `data[23:0]` (ignored for reads) | 0 |
| 33–40 | don't care | 0 |
| 41–64 | don't care | `register[23:0]`, MSB first |

In bytes: send `{write<<7 | address, data[23:16], data[15:8], data[7:0], 0, 0, 0, 0}`
and take the reply from the last three received bytes.

- **Snapshot:** the reply is the register addressed in this same frame,
  captured just after the 32nd rising edge.
- **Writes:** a write takes effect when CS deasserts, and only if exactly 64
  rising edges were counted. The reply to a write frame is the register's
  value before the write.

### 3.2 Timing

SCLK, CS and MOSI are oversampled by `clk` through 2-flop synchronisers, so
all SPI timing is counted in `clk` periods (T).

```text
T = one clk period (50 ns at 20 MHz)

CS_N ‾‾‾‾\__________________________________________ ... _______________/‾‾‾‾‾
          |<-- tCSS -->|                                   |<- tCSH ->|
SCLK ___________________/‾‾‾‾‾‾‾‾\_________/‾‾‾‾‾‾‾‾\__ ... _/‾‾‾‾‾‾\___________
                        |<- tH ->|<- tL  ->|
                        rise 1             rise 2              rise 64
MOSI ======X  write    X=========X  addr6  X========= ...     (change on falling edges)
MISO  0 on rises 1..40, then register[23:0] on rises 41..64 (updates after each falling edge)
```

| Parameter | Requirement | At 20 MHz | At 10 MHz |
|---|---|---|---|
| tH, tL: SCLK high and low time | ≥ 4 T | ≥ 200 ns (SCLK ≤ 2.5 MHz) | ≥ 400 ns (≤ 1.25 MHz) |
| tCSS: CS low to first SCLK rise | ≥ 4 T | ≥ 200 ns | ≥ 400 ns |
| tCSH: last SCLK fall to CS high | ≥ 4 T | ≥ 200 ns | ≥ 400 ns |
| CS high between frames | ≥ 4 T | ≥ 200 ns | ≥ 400 ns |
| MOSI stable around each SCLK rise | ≥ 1 T before and after | ≥ 50 ns | ≥ 100 ns |
| MISO valid after SCLK fall | ≤ 3 T + clock-to-output | ≤ 163 ns | ≤ 313 ns |

Change MOSI on the falling edge, as mode 0 does anyway, and sample MISO on the
rising edge. With the 4 T half-periods, both have at least one `clk` period of
margin. A register access at the maximum SCLK takes about 520 T (26 µs at
20 MHz). The serial pins never clock any logic.

### 3.3 Errors

- **Frame fault.** Raised when CS deasserts after anything other than 0 or 64
  rising edges, or when more than 64 rising edges arrive. A faulted frame
  writes nothing.
  - Shows on `config_fault_o` and STATUS bit 3, and is sticky.
  - It blocks `raw_valid_o`.
  - The next applied COMMIT clears it.
- **Configuration fault.** Raised by a write to a read-only, reserved or
  unused address. Also raised by any write while a COMMIT is pending, by
  writing anything but `1` to `0x02`, and by a COMMIT whose shadow bank fails
  validation (section 5.3).
  - Shows on `config_fault_o`, STATUS bit 3 and register `0x02` bit 1, and is
    sticky.
  - It blocks `raw_valid_o`.
  - The next accepted COMMIT request clears it.
- **Reads never fault.** Unused addresses read 0.

## 4. Register map

| Address | Access | Register |
|---|---|---|
| `0x00` | R | ID: `0x43520D` |
| `0x01` | R | STATUS |
| `0x02` | R/W | COMMIT: write `1` to apply the shadow bank; read for commit status |
| `0x03` | R | Accepted sample count |
| `0x04` | R | Current DAC trim code |
| `0x05` | R | MONITOR |
| `0x06` | R | Live coarse-offset trim (revision 12): bit 11 active, bit 10 calibrated, bits 9:0 signed code |
| `0x07` | R | Live peak trim (revision 13): bit 17 active, bit 16 calibrated, bits 15:8 code for q = 1, bits 7:0 code for q = 0 (signed), folds reading bank 0 |
| `0x08` | R | Live fold-timer trims (revision 13): bit 9 calibrated and applied, bit 8 calibrated, bits 7:5 coarse, bits 4:0 fine |
| `0x09` | R | Live peak trim, folds reading bank 1 (revision 13): bits 15:8 code for q = 1, bits 7:0 code for q = 0 (signed) |
| `0x10`–`0x2F` | R/W | Shadow configuration words 0–31 (address = `0x10 + word`) |
| `0x30`–`0x4F` | R | Active configuration words 0–31 (address = `0x30 + word`) |
| `0x50`–`0x57` | R | Live coefficients w0–w7 |
| `0x58`–`0x5B` | R | Live stochastic LFSR states 0–3 |
| others | — | Read 0; writes rejected |

All registers are 24 bits wide. Unused bits read 0.

### 4.1 `0x00` ID

`0x43520D`: `0x4352` ("CR") followed by the revision. Earlier revisions read
`0x435206` to `0x43520C`. Revision 13 resizes the fold's input pairs and
integrator sources and adds the per-branch peak trim with an automatic peak and
μ calibration (words 29 and 30, registers `0x07`/`0x08`); unlike earlier
revisions it does not reproduce its predecessor at reset, but the reset peak
trim brings the typical map to revision 12's operating point (μ 1.6, peak
50 mV). Revision 12 adds configuration word 27 (μ control,
section 5.4) and the `VBG`/`VREF_EXT` pins; with word 27 at its reset value it
behaves exactly as revision 11. Revision 11 has the same register map as
revision 10; only the clock rate and the timing of the slow-path overlap option
(CONTROL bit 13) differ.

### 4.2 `0x01` STATUS

| Bits | Name | Meaning |
|---|---|---|
| 0 | run | Active CONTROL bit 0 |
| 1 | controller fault | Sequencer halted, or arithmetic fault (= `control_fault_o`) |
| 2 | health fault | = `health_fault_o` |
| 3 | config fault | Configuration rejection or SPI frame fault (= `config_fault_o`) |
| 4 | saturation | A coefficient or the trim code reached its bound (sticky until COMMIT) |
| 5 | busy | The slow-term engine is running (modes 2–3) |
| 6 | commit pending | A COMMIT is waiting for an iteration boundary |
| 8:7 | mode | Active CONTROL bits 6:5. The effective mode is 0 when CONTROL bit 1 is 0. |
| 16:9 | generation | Number of applied COMMITs, modulo 256 |
| 23:17 | — | 0 |

### 4.3 `0x02` COMMIT

- **Write `1`:** request a COMMIT (section 6).
- **Read:**
  - bit 0: commit pending;
  - bit 1: configuration rejection (register faults only, without the SPI
    frame fault);
  - bits 9:2: generation.

### 4.4 `0x03` SAMPLES

Accepted acquisitions since the last COMMIT, 16 bits, saturating at 65,535.
Noise probes are not counted. Training lasts while this is below TRAIN_SAMPLES.

### 4.5 `0x04` TRIM

The DAC code used for the current or last entropy comparison: signed, range
±200, sign-extended to 24 bits. In bypass (mode 0) the DAC is switched off
whatever this reads.

### 4.6 `0x05` MONITOR

| Bits | Meaning |
|---|---|
| 11:0 | Last noise-monitor result: ones(−Δ) − ones(+Δ) over the last window, signed |
| 19:12 | Escape count: coarse-run trips, saturating at 255 |
| 20 | Chaos fault: the coarse decision repeated the word-14 limit times in a row (sticky) |
| 21 | Noise-alive fault (sticky) |
| 22 | Precharge-interlock halt (sticky) |
| 23 | Adjacent-agreement fault (sticky; also sets the health fault) |

COMMIT clears all of these.

### 4.7 Shadow and active configuration

The shadow words (`0x10 + word`) are written and read by the host. A COMMIT
copies the whole shadow bank to the active bank (`0x30 + word`) atomically.

- **Stored bits:** each word stores only its defined bits; reads return those.
- **Undefined bits:** writing a 1 to an undefined bit is remembered, and makes
  the next COMMIT fail.

After reset the shadow bank holds the reset values of section 5, and the
active bank is all zero (stopped, bypass).

### 4.8 Live state

- **`0x50`–`0x57`:** coefficients w0–w7 as signed 16-bit Q8 values in bits
  15:0. Bits 23:16 read 0; they are not sign-extended.
- **`0x58`–`0x5B`:** the four 16-bit LFSR states. They change only while the
  mode-3 calculation runs.

## 5. Configuration words

### 5.1 Summary

| Word | Address | Name | Stored bits | Reset value | Valid values (checked at COMMIT) |
|---|---|---|---|---|---|
| 0 | `0x10` | CONTROL | 22:0 | `0x000042` | see 5.2 |
| 1 | `0x11` | Fast learning step (Q8) | 7:0 | 23 | 0–255 |
| 2 | `0x12` | Slow learning step (Q8) | 7:0 | 23 | 0–255 |
| 3 | `0x13` | WINDOW_LOG2 | 3:0 | 8 | 5–12 |
| 4 | `0x14` | TRAIN_SAMPLES | 15:0 | 4096 | 0–65,535 |
| 5–8 | `0x15`–`0x18` | LFSR seeds 0–3 | 15:0 | `0x1ACE`, `0xBEEF`, `0x5317`, `0xCAFE` | 1–65,535 (not 0) |
| 9 | `0x19` | EVAL clocks | 15:0 | 8 | ≥ 8 |
| 10 | `0x1A` | SETTLE clocks | 15:0 | 2 | ≥ 1 |
| 11 | `0x1B` | UPDATE clocks | 15:0 | 1 | ≥ 1 |
| 12 | `0x1C` | PRESET clocks | 15:0 | 4 | ≥ 1 |
| 13 | `0x1D` | Latch tail codes | 23:0 | `0x4A14A1` | each 6-bit field ≠ 0 |
| 14 | `0x1E` | CALC_CYCLES, coarse run limit | 22:0 | 0 | limit 0 or 2–127 |
| 15 | `0x1F` | Health-test cutoffs | 16:0 | `0x018040` (64, 768) | run 2–127; max ones 513–1023 |
| 16 | `0x20` | w0, fast constant | 15:0 | 0 | ±32,512 |
| 17–19 | `0x21`–`0x23` | w1–w3, fast | 15:0 | 0 | ±25,600 |
| 20–23 | `0x24`–`0x27` | w4–w7, slow | 15:0 | 0 | ±16,384 |
| 24 | `0x28` | Noise-alive monitor | 21:0 | `0x3D1898` | see below |
| 25 | `0x29` | Fold one-shot | 4:0 | `0x000009` | any |
| 26 | `0x2A` | Adjacent-agreement test | 10:0 | `0x000280` | max 513–1023 |
| 27 | `0x2B` | μ control (revision 12) | 12:0 | `0x000010` | any |
| 28 | `0x2C` | Coarse-offset trim (revision 12) | 15:0 | 0 | code −256…255; bits 15:12 ≤ 8 |
| 29 | `0x2D` | Peak trim and calibration (revision 13) | 18:0 | `0x011C1C` | codes −127…127 (not −128); bits 17/18 not with the no-map baseline |
| 30 | `0x2E` | Calibration targets and branch skew (revision 13) | 23:0 | `0x54EC1F` | bits 19:16 ≤ 8 |
| 31 | `0x2F` | Peak trim, folds reading bank 1 (revision 13) | 15:0 | `0x001C1C` | codes −127…127 (not −128) |

### 5.2 Word 0: CONTROL

| Bit | Name | 0 | 1 |
|---|---|---|---|
| 0 | run | stopped | running |
| 1 | feedback | correction off: effective mode 0 | correction in the mode of bits 6:5 |
| 2 | production | `raw_valid_o` never asserts | `raw_valid_o` asserts for eligible bits |
| 3 | fast adaptation | w0–w3 frozen | w0–w3 learn (modes 1–3) |
| 4 | slow adaptation | w4–w7 frozen | w4–w7 learn (modes 2–3) |
| 6:5 | mode | 0 bypass (DAC off), 1 fast features, 2 fast + binary multiscale, 3 fast + stochastic multiscale | |
| 8:7 | mode-3 generator | 0 LFSR comparator, 1 MUX chain, 2 pipelined MUX chain (16 extra clocks), 3 invalid | |
| 9 | self-timed evaluation | EVAL lasts EVAL clocks | EVAL ends when the latch has resolved; EVAL becomes the timeout |
| 11:10 | output select | 0 raw entropy bit, 1 coarse q, 2 raw XOR q, 3 invalid | |
| 12 | no-map baseline | normal | skip the coarse comparison and the fold (invalid with output select 1 or 2) |
| 13 | slow-path overlap | slow term computed in CALC_WAIT | computed from the previous capture, in the background |
| 14 | health after training | health tests see every bit | health tests start when training ends |
| 15 | interlock disable | precharge interlock on | off |
| 16 | hold on saturation | saturation halts (controller fault) | clamp and set STATUS bit 4 |
| 17 | re-INIT on escape | no | restart from INIT after a chaos trip |
| 18 | noise-alive monitor | off | probes per word 24 |
| 22:19 | background adaptation k | 0: frozen after training | learn on every 2^k-th accepted sample after training |
| 23 | — | must be 0 | |

The reset value `0x42` is stopped, feedback on, mode 2, with production and
adaptation off. Other useful values:

- **Mode 2 with learning and production, nothing else:** `0x00005F`.
- **Recommended:** `0x27405F`, the same plus health-after-training, hold,
  re-INIT, noise monitor and k = 4 (section 8.2).

Mode-1 and mode-3 variants differ only in bits 6:5.

### 5.3 COMMIT validation

A COMMIT request is rejected (configuration fault; active bank unchanged) if
any of the following holds:
- an undefined bit was written in any word;
- CONTROL bits 8:7 = 3, or bits 11:10 = 3, or bit 12 = 1 with bits 11:10 ≠ 0;
- WINDOW_LOG2 is outside 5–12;
- EVAL < 8, SETTLE = 0, UPDATE = 0 or PRESET = 0;
- any 6-bit field of word 13 is 0;
- the coarse run limit (word 14 bits 22:16) is 1;
- the repetition cutoff is < 2, or max ones is < 513;
- in word 24: p < 2, Δ = 0, q outside 1–10, or lo > hi;
- word 26 max agreements is < 513;
- any LFSR seed is 0;
- a coefficient is outside its bound.

### 5.4 Word details

**Words 1–2: learning steps.**
- Q8 DAC-code units: 256 = one code.
- Fast update: w ± step, by whether the captured bit agreed with the feature.
- Slow update: w ± step × (window sum / window length), rounded to nearest
  with ties away from zero.

**Word 3: WINDOW_LOG2 (W).** The mode-3 stochastic calculation runs 2^W clocks
per acquisition. Ignored in modes 0–2.

**Word 4: TRAIN_SAMPLES.** Adaptation runs, and output is not eligible, while
the accepted sample count is below this value. Use 0 for no training.

**Words 5–8: LFSR seeds.** Loaded at every COMMIT. Only mode 3 uses them.

**Words 9–12: phase durations, in clocks.**
- EVAL: both comparator evaluation windows, or their timeout in self-timed
  mode.
- SETTLE: the routing settle before each comparison.
- UPDATE: the fold window. With the fold one-shot enabled, the fold itself
  lasts the one-shot pulse (about 20 ns) and UPDATE only has to be longer.
- PRESET: bank preset, and INIT.

These count clocks: at 20 MHz the reset values halve every analogue window
against 10 MHz. Both clock rates are qualified with the reset values
(`results/rev11_20mhz`). Other values need analogue requalification.

**Word 13: latch tail codes.**
- Four 6-bit fields, each `{AH, AM, AL, BH, BM, BL}` (bit 5 down to bit 0):
  - 5:0 coarse comparison;
  - 11:6 entropy comparison;
  - 17:12 fold when q = 1 (mirrored A↔B for q = 0);
  - 23:18 the first fold after INIT.
- The reset value `0x4A14A1` is AH/BL, AM/BM, AH/BL, and a balanced AM/BM first
  fold.
- Non-default codes change latch speed and fold common mode, and need SPICE
  requalification.

**Word 14.**
- Bits 15:0 are CALC_CYCLES: the minimum CALC_WAIT length in clocks (0 = off),
  so that every mode can share one analogue timeline.
- Bits 22:16 are the coarse run limit: that many equal coarse decisions in a
  row trip the chaos monitor (0 = off).

**Word 15: health tests on the output stream.**
- Bits 6:0, repetition cutoff: a run of that many equal bits trips.
- Bits 16:7, maximum ones per 1024-bit window: the window must hold between
  1024 − max and max ones.

**Words 16–23: initial coefficients.** Signed Q8 in bits 15:0; write
two's-complement values, with bits 23:16 zero. They are loaded at every
COMMIT.
- w0: constant offset.
- w1, w2: weights of the previous two raw bits.
- w3: weight of the current coarse decision.
- w4–w7: slow weights on the history bands at lags 3–6, 7–14, 15–30 and 31–62.

**Word 24: noise-alive monitor** (active when CONTROL bit 18 is set).

| Bits | Field | Reset |
|---|---|---|
| 3:0 | p: every 2^p-th post-training acquisition is a probe (2–15) | 8 |
| 9:4 | Δ: probe offset in DAC codes (1–63) | 9 |
| 13:10 | q: 2^q probes of each sign per check (1–10) | 6 |
| 17:14 | lo, in sixteenths | 4 |
| 21:18 | hi, in sixteenths | 15 |

- **Probes:** a probe's code is offset by ±Δ, alternating sign. Its bit is not
  output, learned from or counted.
- **Check:** after 2^q probes of each sign, ones(−Δ) − ones(+Δ) must lie
  within [lo, hi] × 2^q / 16, or the noise-alive fault sets. With the reset
  values that is 16–60 out of 64.
- **What it detects:** the difference collapses if the comparator stops
  responding to the DAC, and saturates if the noise disappears.

**Word 25: fold one-shot.**

| Bit | Meaning | Reset |
|---|---|---|
| 0 | Enable: the one-shot ends the fold. 0 = the fold lasts UPDATE clocks | 1 |
| 3:1 | Ramp trim: pulse ≈ 12.8 + 1.75 × trim ns at typical | 4 (≈ 19.8 ns) |
| 4 | Comparator power gate: bias only from U_ROUTE to UPDATE (saves about 32 µA) | 0 |

**Word 26: adjacent-agreement test.**
- Bit 10 enables it; it is off at reset.
- Bits 9:0 are the maximum agreements per 1024-bit window, 513–1023
  (reset 640).
- It counts b[n] = b[n−1] per window, and alarms outside [1024 − max, max].
  640 corresponds to a lag-1 correlation of about ±0.25.

**Word 27: μ control (revision 12).** Reset `0x000010` is exactly revision 11.

| Bits | Field | Meaning | Reset |
|---|---|---|---|
| 4:0 | Fine fold trim F | Fine trim of the fold one-shot (a tapped R_TMR): about 0.105 ns (0.53 % of the pulse) per code, monotonic. Higher = longer fold = larger μ (about +0.006 per code at typical: 1.51 … 1.69 over 0–31) | 16 |
| 9:5 | Steering code S | Fold-current steering: during each fold except the first after INIT, S moves fold current between the two input pairs at constant total. μ about 1.07 … 1.64 over 0–31 (about +0.018 per code) with the peak within about ±0.6 mV; enabling it at S = 31 gives about the unsteered μ (1.60), lower codes lower μ. Active only with bit 10 | 0 |
| 10 | Steering enable | 0 = no steering (revision 11) | 0 |
| 11 | BIAS_SEL | 0 = BN/BT started by resistors from VDD (revision 11; μ moves about −19 %/V with supply). 1 = BN/BT copied from a supply-independent reference current | 0 |
| 12 | REF_SEL | Reference for BIAS_SEL = 1: 0 = on-chip bandgap, 1 = the `VREF_EXT` pin | 0 |

- **Coarse and fine together.** The coarse trim (word 25 bits 3:1) moves the
  pulse about 1.75 ns per code; the fine trim spans about 3.2 ns (codes 0–31),
  more than one coarse step, so every pulse between the coarse codes can be set
  to about 0.1 ns.
- **Steering** changes μ in coarser steps than the fine trim (and mostly
  downwards) but leaves the map's peak (the fold offset) nearly unchanged, so μ
  and the peak can be set independently. The first fold after INIT is never
  steered. Coarse, fine and steering together reach μ about 0.75–1.99 at typical.
- **Bias select.** Change BIAS_SEL or REF_SEL only while stopped (CONTROL bit 0
  = 0, committed), then wait at least 20 µs before committing run = 1: the bias
  settles in 1–8 µs and the start-up was checked at every corner. In reference
  mode, μ no longer follows the supply (below 1 %/V); the bandgap draws about
  40 µA more.
- With REF_SEL = 1, `VREF_EXT` sets the bias currents in proportion
  (1.2 V gives the revision-11 values).

Values per code: `results/mu_control/README.md`. Section 5.5 gives a tuning
procedure.

**Word 28: coarse-offset trim (revision 12).** Reset 0: off, as revision 11.

| Bits | Field | Meaning | Reset |
|---|---|---|---|
| 9:0 | Code | Signed trim-DAC code applied during every coarse (fold-direction) comparison when bit 10 is set; about 0.63 mV per code at the comparator input | 0 |
| 10 | Enable | Apply the manual code | 0 |
| 11 | Auto-calibrate | At every start from IDLE (each COMMIT with run = 1), before INIT: tie the comparator input to zero (CAL_Z), search the code (9-bit successive approximation, majority of 2^n decisions per bit), then apply it. Overrides bits 10:0 | 0 |
| 15:12 | n | 2^n decisions per search bit, 0–8 (4: 16, about 0.2 ms at 20 MHz with the reset timing) | 0 |

- **What it trims.** The coarse comparison decides on which side of the tent's
  peak the state lies. Its offset (buffers, latch, layout, mismatch) moves the
  fold point off zero; the map then overshoots its peak by about μ × offset,
  which costs headroom near μ = 2. The calibration measures the offset with a
  true zero input through the same buffers and nulls it to within about one
  code (0.6 mV) plus noise.
- **Register `0x06`** reads the code in use: bit 11 = a coarse trim is applied,
  bit 10 = it comes from a completed calibration.
- The entropy comparison is unaffected: its offset is part of what the learning
  correction (word 16, w0) removes.
- Recommended: `coarse_trim()` (`0x004800`, auto-calibrate, 16 decisions per bit).

**Word 29: peak trim and calibration (revision 13).** Reset `0x011C1C`: the
trim on with +28 on both branches, which puts the typical die's peak at about
50 mV (the untrimmed revision-13 fold peaks near 92 mV); no calibration.

| Bits | Field | Meaning | Reset |
|---|---|---|---|
| 7:0 | Code q = 0 | Signed peak-trim code (−127…127) for the folds of branch q = 0 that read bank 0 (B0 → B1); about 1.5 mV per code at the fold, a positive code lowers the peak | +28 |
| 15:8 | Code q = 1 | The same for branch q = 1 | +28 |
| 16 | Enable | Apply the manual codes (words 29 and 31) | 1 |
| 17 | Auto-calibrate peak | At every start (after the word-28 calibration, before INIT) find all four codes (word 29's and word 31's): for each source bank and branch, zero that bank (CAL_Z with the bank routed, during PRESET), fold from it as in operation with that branch forced, compare the result against word 30's peak target, and search the code (8-bit successive approximation, majority of 2^n decisions per bit). Overrides bits 16:0 | 0 |
| 18 | Auto-calibrate μ | Also set the coarse and fine fold-timer trims (words 25 bits 3:1 and 27 bits 4:0) so that a second fold from the target peak lands on word 30's second-fold target: coarse search at fine 0, then the fine search; at every trial timer value the q = 1 peak code is first re-trimmed (the peak moves with the fold time), then the peak codes are trimmed again at the final timer values. Implies bit 17. Overrides those trim fields | 0 |

- **What it trims.** The map's peak is the fold's own offset. Mismatch in the
  latch input pairs and the integrator moves it by tens of mV per die, and the
  branches by different amounts, so the two branches meet off the decision
  point (an "apex jump"). One code per branch removes both (results below and in
  `docs/AUDIT_2026-11.md` §23).
- **The trim drives** gates 93–99 (PTP, positive codes) or 100–106 (PTN,
  negative codes) from U_ROUTE to the end of UPDATE of every fold, with the
  code of that fold's branch.
- **Time.** About 3.3 ms at 20 MHz with 16 decisions per step and both
  calibrations (200 comparisons of about 20 clocks, each repeated 2^n times;
  0.8 ms with 4 decisions per step; 0.5 ms for the peak alone), plus word 28's
  0.1 ms. The generator does not produce
  bits meanwhile.
- **Re-running.** Every COMMIT with run = 1 recalibrates, including a COMMIT of
  the unchanged shadow bank (`W 0x02 0x000001`). One calibration holds from
  −40 to 125 °C (peak within 2–4 mV in simulation); recalibrate after a large
  supply or bias change.
- **Manual codes.** With bits 17/18 clear, bits 15:0 apply directly and the
  timer trims come from words 25/27. Calibrate once, read `0x07`/`0x08`, and
  write the results back as manual codes to skip the start-up time.
- **Registers `0x07` / `0x09` / `0x08`** read the codes (bank 0, bank 1) and timer trims in use.
- Recommended: `peak_trim(calibrate_peak=True, calibrate_mu=True)`
  (`0x071C1C`) with word 28 auto-calibrating and word 30 at its reset value
  (`cal_targets()` = `0x54EC1F`).

**Word 31: peak trim for folds reading bank 1 (revision 13).** Reset
`0x001C1C`. Bits 7:0 and 15:8 are the q = 0 and q = 1 codes, as word 29's, for
the folds that read bank 1 (B1 → B0); word 29's codes serve the folds that read
bank 0. Word 29's bit 16 enables both words and its bits 17/18 calibrate both.
The extracted layout showed why: the fold's offset depends on which bank it
reads (the two banks' switch and wiring parasitics differ): at the reset codes
the apex jump is −13.0 mV reading bank 0 and −8.8 mV reading bank 1 (typical
die). With a code pair per bank the two directions calibrate to within about
1.5 mV of each other (`docs/AUDIT_2026-11.md` §23). `peak_trim_bank1()` encodes it;
register `0x09` reads the codes in use.

**Word 30: calibration targets and branch skew (revision 13).** Reset `0x54EC1F`.

| Bits | Field | Meaning | Reset |
|---|---|---|---|
| 7:0 | Peak target | Trim-DAC codes above the word-28 zero code (about 1.6 mV per code at the coarse comparison of the extracted macro; 0.625 on the schematic): the peak the calibration aims for | 31 (50 mV) |
| 15:8 | Second-fold target | Signed trim-DAC codes: where the second fold from the peak should land; sets μ | −20 (μ 1.6) |
| 19:16 | n | 2^n decisions per search bit, 0–8 | 4 (16) |
| 23:20 | Branch skew s | Signed (−8…7). The peak calibration aims the q = 0 folds at the peak target − ⌈s/2⌉ and the q = 1 folds at + ⌊s/2⌋, so in operation the apex jump moves by about s codes (1.6 mV each post-layout, 1.3–2.3 over the corners) and the mean peak stays. It acts only through the calibration; manual codes apply as written | 5 |

- `cal_targets(peak_mV, mu)` computes both fields at the post-layout DAC scale:
  on the extracted macro the second fold from a peak P lands at about
  P (0.95 − μ) (closed-loop post-layout calibration: −26 codes gave μ 1.78–1.80 at
  every corner); `cal_targets()` = the reset value `0x54EC1F`;
  `cal_targets(skew=…)` sets the branch skew.
- **Why the skew.** The calibration folds from a bank zeroed through CAL_Z. On the
  extracted layout that zero is not the operating one: in operation the preset of
  the destination bank couples into the floating source (+0.8 mV) and the clamp's
  release injects on the calibration's zero, so the operating map is left with an
  apex jump of about −9 mV after calibration, the same at every corner and in both
  bank directions (post-layout SPICE, `results/rev13`, `docs/AUDIT_2026-11.md` §23).
  It is systematic, not die-to-die, so a fixed skew removes most of it; the calibration
  still removes the random part. Because the skew is a target, the search measures it
  through the real fold (an offset added to the codes instead fell on the trim's step
  at code 0 and over-corrected at ff/ff). Re-measure on silicon and adjust s if needed.
- The targets are in trim-DAC codes at the coarse comparison, whose size in mV
  follows the DAC current over the input pairs' transconductance. Across process
  corners the calibrated peak therefore moves in mV (extracted macro, reset
  targets: 39 mV at ss/ss, 51 mV typical, 70 mV at ff/ff) but stays at 31 codes,
  the units the digital correction works in; μ, a ratio, moves much less.
- **Accuracy, extracted macro (closed-loop RTL–SPICE, reset word 30, both bank
  directions, `results/rev13` `pexfull_*`).** Apex jump −2.6 … +1.4 mV after
  calibration (−13.1 … −7.6 mV at the reset codes); μ 1.49–1.57 (target 1.6:
  each code of the second-fold target is about 0.04 in μ, so −21 instead of −20
  would centre the typical die); the map's fit residual falls from 4–6.5 mV to
  about 1 mV. Timer trims land mid-range (coarse 4).
- **Accuracy, schematic (closed-loop RTL–SPICE, 30 Monte Carlo dies, schematic
  targets).**
  Peak 48.6 ± 4.3 mV and apex jump −0.3 ± 0.8 mV after calibration (untrimmed:
  60 ± 32 mV, −2 ± 40 mV). μ after calibration 1.65 ± 0.09: the calibration
  removes the process, supply and temperature drift of μ but not its random
  die-to-die part, which comes from mismatch between the two branches' slopes
  (the latch tails) and which a timer trim, common to both branches, cannot
  correct; it measures the q = 1 branch.

### 5.5 Setting the map slope μ

μ (the effective slope of the tent map) is about 1.60 at reset (typical,
3.3 V, 25 °C) and varies from die to die with process and mismatch (revision 13:
about 1.50–1.66 over the corners, σ about 0.07 from mismatch). The tent map is
chaotic for 1 < μ ≤ 2; above 2 the state escapes.

Revision 13: set word 29 bit 18 (with bit 17 and word 28 auto-calibrating) and
the sequencer sets μ itself at every start (section 5.4). To set it by hand
instead:
1. Optionally select the reference bias first (word 27 bit 11, stopped, wait
   20 µs), so that μ no longer depends on the supply.
2. Measure μ, for example from the coarse-bit run-length statistics or with the
   bring-up observation pins (`docs/BRINGUP.md`).
3. Use the coarse trim (word 25) to get within one coarse step, then the fine
   trim (word 27 bits 4:0) to finish. Steering (bits 10, 9:5) is the
   alternative when the peak must stay where it is.
4. Commit with run = 0, then run = 1. A μ change does not need retraining,
   but the learned coefficients were adapted to the previous map: keep
   training enabled (word 4) after a large change.

## 6. Applying a configuration: COMMIT

1. Check that no COMMIT is pending (register `0x02` bit 0 = 0). Writes during a
   pending COMMIT are rejected.
2. Write the shadow words that should change. The active configuration, and
   the running generator, are not affected yet.
3. Write `1` to `0x02`. If the shadow bank fails validation (5.3), the request
   is rejected: `0x02` bit 1 sets, and nothing else changes.
4. The COMMIT is applied at the next safe point:
   - immediately when stopped or halted (within a few clocks);
   - otherwise at the end of the current acquisition, at most one acquisition
     period (section 7.2).

   When it is applied, the generation count increments and `0x02` bit 0
   clears. Poll `0x02` until bit 0 = 0 and the generation has changed; this is
   what `RNG.commit()` does.

An applied COMMIT is a controlled restart, not a seamless change:
- the sequencer returns to idle and, if run is set, restarts from INIT, which
  presets both storage banks;
- coefficients reload from words 16–23, and LFSRs from words 5–8;
- the bit history, sample count and training restart;
- every fault and monitor clears: frame, configuration, controller,
  saturation, health, chaos, noise-alive, interlock and the escape count.

**Keeping learned coefficients.** Read `0x50`–`0x57` and write the values into
words 16–23 before committing. Otherwise training starts again from the shadow
values.

A COMMIT with an unchanged shadow bank is the way to clear faults and restart
(recalibrate). There is no automatic recalibration.

## 7. Operation

### 7.1 Acquisition sequence

One acquisition (one output bit) runs these phases. "Quiet" phases are
analogue-sensitive: the digital engines pause during them.

| Phase | Clocks | Activity |
|---|---|---|
| (INIT) | PRESET | Only after a start, COMMIT or re-INIT: preset both banks |
| GUARD | 1 | Isolation before the coarse comparison |
| C_ROUTE | SETTLE | Route the source bank to the latch |
| C_EVAL | EVAL (self-timed: until resolved) | Coarse comparison (quiet) |
| C_CAPTURE | 1 | Capture q (quiet) |
| C_RELEASE | 1 | Release the latch |
| CALC_START, CALC_WAIT | 1 + CALC | Digital correction: the DAC code for this acquisition |
| E_ROUTE | 1 | Route for the entropy comparison; DAC on |
| E_SETTLE | SETTLE | Settle with the DAC code applied |
| E_EVAL | EVAL (self-timed: until resolved) | Entropy comparison |
| E_CAPTURE | 1 | Capture the raw bit; learning; outputs update |
| E_RELEASE | 1 | Release |
| PRESET | PRESET | Preset the destination bank |
| U_ROUTE, U_GUARD | 2 | Route for the fold |
| UPDATE | UPDATE | Fold integration (the one-shot ends it; quiet) |
| U_RELEASE | 1 | Isolate; swap banks |
| COMMIT | 1 | Iteration boundary: a pending COMMIT applies here |

No-map mode (CONTROL bit 12) skips the coarse and fold phases.

### 7.2 Acquisition rate

Clocks per acquisition, with fixed-time evaluation:

- normal: 11 + 2·SETTLE + 2·EVAL + PRESET + UPDATE + CALC;
- no-map: 8 + SETTLE + EVAL + PRESET + CALC.

CALC = max(c, CALC_CYCLES), where c is:
- 1 in modes 0–1;
- 5 in mode 2;
- 2^W + 1 in mode 3 (+16 with generator 2).

With slow-path overlap, CALC = max(1, c + 3 − A), where A = PRESET + SETTLE + 7,
or PRESET + 4 in no-map mode.

With the reset timing words:

| Mode | Clocks | 10 MHz | 20 MHz |
|---|---|---|---|
| 0, 1 | 37 | 3.7 µs, 270 k/s | 1.85 µs, 541 k/s |
| 2 | 41 | 4.1 µs, 244 k/s | 2.05 µs, 488 k/s |
| 3, W = 8 | 293 | 29.3 µs, 34 k/s | 14.7 µs, 68 k/s |

Self-timed evaluation shortens both EVAL phases to the latch resolution time
plus about 4 clocks.

### 7.3 Output bits

Per acquisition:
- `raw_monitor_valid_o` pulses for one clock;
- `raw_bit_o` and `coarse_bit_o` take that acquisition's values in the same
  clock and hold them until the next.

`raw_valid_o` pulses in that clock only if all of the following hold:
- CONTROL bits 0 (run) and 2 (production) are set;
- the acquisition is eligible: training has ended (sample count ≥
  TRAIN_SAMPLES, or adaptation off), and at least 2 samples (modes 0–1) or 62
  (modes 2–3) have been accepted since COMMIT;
- no COMMIT is pending or being applied;
- no controller, health or configuration fault;
- no noise-alive fault, and no chaos fault while the output carries q
  (output select 1 or 2).

Bits outside `raw_valid_o` are for monitoring and test only. The health tests
use `raw_bit_o`. With CONTROL bit 14 set, they use it only after training.

### 7.4 Training and adaptation

- **During training** (sample count < TRAIN_SAMPLES), the enabled coefficients
  learn on every accepted sample.
- **After training,** they are frozen, unless background adaptation is on: with
  k ≠ 0, every 2^k-th accepted sample is learned from, and output stays
  eligible.
- **Saturation:** a coefficient that would pass its bound either halts the
  sequencer (controller fault), or with hold-on-saturation clamps and sets
  STATUS bit 4. A trim code beyond ±200 behaves the same way.

The recommended configuration enables background adaptation (k = 4) and hold.
The post-layout twin shows that with frozen weights, extraction-level offsets
degrade the output.

### 7.5 Faults

| Condition | Flags | Effect | Cleared by |
|---|---|---|---|
| Latch unresolved at the end of EVAL, or rails not complementary at capture | `control_fault_o`, STATUS 1 | Halt | COMMIT |
| Rails not precharged at the end of C_ROUTE/E_SETTLE (interlock on) | `control_fault_o`, STATUS 1, MONITOR 22 | Halt | COMMIT |
| Coefficient or trim saturation, hold off | `control_fault_o`, STATUS 1 and 4 | Halt | COMMIT |
| Coefficient or trim saturation, hold on | STATUS 4 | Clamped, continues | COMMIT |
| Repetition or proportion alarm | `health_fault_o`, STATUS 2 | Output invalid; monitoring continues | COMMIT |
| Adjacent-agreement alarm | `health_fault_o`, STATUS 2, MONITOR 23 | Output invalid | COMMIT |
| Noise-alive alarm | MONITOR 21 | Output invalid | COMMIT |
| Coarse-run (chaos) trip | MONITOR 20, escape count | Output invalid only with output select 1 or 2; re-INIT if CONTROL 17 | COMMIT |
| Configuration rejection | `config_fault_o`, STATUS 3, `0x02` bit 1 | Output invalid; active bank unchanged | Next accepted COMMIT request |
| SPI frame fault | `config_fault_o`, STATUS 3 | Output invalid; frame ignored | Next applied COMMIT |

In a halt, the latch stays precharged and the integration routes stay off.
A COMMIT, even with an unchanged shadow bank, restarts the generator.

## 8. Example sequences

The register writes are given as `W addr data` and reads as `R addr`.

### 8.1 Power-up check

```text
rst_n low, then high; wait >= 4 clk
R 0x00          -> 0x43520D
R 0x01          -> run 0, no faults (generation 0, mode field 0)
R 0x10..0x2F    -> reset shadow values (section 5.1); 0x30..0x4F read 0
```

### 8.2 Start with the recommended configuration

This is `bringup.py` profile `recommended`: the reset bank plus these words.

```text
W 0x10 0x27405F   CONTROL: run, feedback, production, fast+slow learning, mode 2,
                  health after training, hold, re-INIT on escape, noise monitor, k = 4
W 0x1E 0x400000   coarse run limit 64
W 0x29 0x000019   fold one-shot on, trim 4, comparator power gate on
W 0x2A 0x000680   adjacent-agreement test on, max 640
W 0x2C 0x004800   coarse-offset calibration at every start, 16 decisions per bit (revision 12)
W 0x2D 0x071C1C   peak and mu calibration at every start (revision 13)
W 0x2E 0x54EC1F   calibration targets (= reset): peak 31 codes (50 mV), mu 1.60, 16 decisions, skew 5
W 0x02 0x000001   COMMIT
R 0x02            repeat until bit 0 = 0 and the generation has incremented; bit 1 must be 0
R 0x06..0x09      after about 2 ms: the calibrated coarse code, peak codes (bank 0), timer trims, peak codes (bank 1)
R 0x03            repeat until >= 4096 (training: about 8.4 ms at 20 MHz in mode 2)
```

Then take `raw_bit_o` on each `raw_valid_o` strobe. Periodically check
`config_fault_o`, `health_fault_o` and `control_fault_o`, or STATUS and
MONITOR.

### 8.3 Change a setting while running, keeping the learned coefficients

```text
R 0x50..0x57      read w0..w7
W 0x20..0x27      write them back as initial coefficients
W 0x1A 0x000003   example: SETTLE = 3
W 0x02 0x000001   COMMIT (applies at the end of the current acquisition)
```

TRAIN_SAMPLES still applies after the restart: set word 4 to 0 to skip
training.

### 8.4 Stop

```text
W 0x10 <CONTROL with bit 0 clear>
W 0x02 0x000001
```

### 8.5 Recover from a fault

```text
R 0x01, R 0x05    record the cause (STATUS bits 1-3, MONITOR bits 20-23)
W 0x02 0x000001   COMMIT the unchanged shadow bank: clears all faults and restarts
```

If `0x02` bit 1 is set after the COMMIT, the shadow bank itself is invalid.
Check it against section 5.3.

### 8.6 Reference bias and a finer fold (revision 12)

```text
W 0x10 <CONTROL with bit 0 clear>
W 0x2B 0x000810   word 27: BIAS_SEL = 1 (bandgap), fine trim 16, no steering
W 0x02 0x000001   COMMIT while stopped
                  wait >= 20 us (bias settles)
W 0x2B 0x000813   fine trim 19 (pulse about 0.3 ns longer)
W 0x10 <CONTROL with bit 0 set>
W 0x02 0x000001   COMMIT: run
```

With `scripts/rng_spi.py`: `mu_control(fine=19, bias="reference")` returns
`0x000813`; `mu_control(fine=16, steer=20)` enables steering with code 20.

### 8.7 Noise-monitor sweep and capture assessment

`Bringup.noise_sweep()` estimates comparator noise from the probe results
(`docs/BRINGUP.md` §5). `scripts/assess_capture.py` evaluates a captured bit
file.

## 9. Host software

| File | Contents |
|---|---|
| `scripts/rng_spi.py` | `frame()`, `RNG(exchange)` with `read`, `write`, `stage` (refuses while a COMMIT is pending), `coefficient` (bound-checked), `commit` (polls; raises on rejection or timeout) and `monitor` (decodes `0x05`), plus encoders `tails()`, `noise_monitor()`, `fold_timer()`, `agreement_test()`, `mu_control()` (word 27), `coarse_trim()` (word 28, revision 12), `peak_trim()`, `peak_trim_bank1()` and `cal_targets()` (words 29/31/30, revision 13), and the decoders `decode_peak_trim()` / `decode_timer_trim()` / `decode_peak_trim_bank1()` (`0x07`/`0x08`/`0x09`) |
| `scripts/bringup.py` | `control()` CONTROL encoder; `RESET_WORDS`; profiles `bypass`, `recommended`, `mode1` and `mode3`; class `Bringup` with `identify`, `register_test`, `configure`, `run_profile`, `calibration` (revision 13: reads back `0x06`–`0x09`), `wait_trained` and `noise_sweep` |
| `scripts/assess_capture.py` | Statistics of a captured raw-bit file |

`exchange(frame: bytes) -> bytes` must perform one 8-byte transfer under one
CS assertion, with the timing of section 3.2. Both modules are
transport-independent and touch no hardware on import.
