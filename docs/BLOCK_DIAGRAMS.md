# Block diagrams — digital revision 10 + CHAOTIC_RNG_ANALOG

ASCII block diagrams of the implementation. Each diagram is drawn from the
RTL in `rtl/digital/` and from
`netlists/digital_gf180mcu/chaotic_rng_analog.spice`. The register and
arithmetic details are in `DIGITAL_SYSTEM.md`.

```
  1. System overview              5. Correction datapath (modes 0..3)
  2. Analogue macro               6. Slow path: delay line + up/down counters
  3. Digital top                  7. Programmability: register map, commit flow
  4. One acquisition (sequencer)  8. Output qualification
```

---------------------------------------------------------------------------

## 1. System overview

```
                 SPI (mode 0, 64-clock frames)
 host ──sclk/cs_n/mosi──►┌──────────────────────────────────────────────┐
      ◄──────miso────────│        chaotic_rng_digital_top  (GF180 std   │
                         │        cells, one clock domain `clk`)        │
 clk, rst_n ────────────►│                                              │
                         │  config + coefficients ─► correction math    │
                         │  sequencer (phases)   ─► 67 registered gates │
                         └───────┬───────────────────────────▲──────────┘
                                 │ analog_ctrl_o[71:0]       │ latch_p_i /
                                 │ (gates, DAC switch bits)  │ latch_n_i
                                 ▼                           │ (rails)
                         ┌───────────────────────────────────┴──────────┐
                         │        CHAOTIC_RNG_ANALOG  (196 MOS)         │
                         │  storage banks ─► buffers ─► StrongARM latch │
                         │        ▲                       │   ▲         │
                         │        └── integrator/CMFB ◄───┘   │         │
                         │                 segmented trim DAC ┘         │
                         └──────────────────────────────────────────────┘

 Outputs to the chip: raw_bit_o, raw_valid_o (qualified), raw_monitor_valid_o,
 control/health/config faults, phase_o, mode_o, trim_code_o, sample_count_o
```

| Block | Function |
|---|---|
| Digital top | Holds the configuration. Runs every analogue phase with registered gate signals. Captures the latch decisions. Computes the threshold-correction code. Monitors health and qualifies the output bits. |
| Analogue macro | The entropy source: a chaotic fold map stored on capacitors, plus one latch used twice per acquisition. A coarse comparison reads the state's sign; an entropy comparison is the noise-driven raw bit, with its threshold shifted by the DAC. |
| Gate bus | 67 registered controls, captured together in one clock. Complementary pairs are always driven, so no analogue phase is ever timed by SPI. |
| Latch rails | `LATCH_P/N` are dynamic outputs. The digital side double-synchronises them and accepts a decision only if exactly one rail is high and both are stable for two samples (`good`). |

---------------------------------------------------------------------------

## 2. Analogue macro `CHAOTIC_RNG_ANALOG`

```
 VDD/VSS
   │      ┌──────────────────┐ BN,BP,BT (bias)
   └─────►│  BIAS_REFS_V4    ├──────────────────────────────┐
          │ VRP 1.70 V       │ VRP/VRN (preset)             │ BT
          │ VCM 1.65 V       ├──────────┐                   │
          │ VRN 1.60 V       │          │                   │
          └──────────────────┘          ▼                   ▼
                          ┌───────────────────────────┐   ┌──────────────────────┐
   P0/P0B P1/P1B ────────►│      STORAGE_BANKS        │   │  SEGMENTED_TRIM_DAC  │
   H0/H0B H1/H1B ────────►│  bank0 B0P/B0N 200fF/side │   │ 5 binary (1..16 u) + │◄─ SP0..4,SPT0..14
   W0/W0B W1/W1B ────────►│  bank1 B1P/B1N 200fF/side │   │ 15 x 32-unit segments│◄─ SN0..4,SNT0..14
                          │  P: preset to VRP/VRN     │   │ + 1 fixed unit       │
                          │  H: read bank to HS_P/N   │   │ ET/ET_B: enable, else│◄─ ET/ET_B
                          │  W: write W_P/N into bank │   │ dump into VCM        │
                          └─────┬──────────────▲──────┘   └─────────┬────────────┘
                     HS_P/HS_N  │              │ W_P/W_N            │ LP/LN current
                                ▼              │                    │ (threshold shift)
                     ┌───────────────────┐     │                    ▼
                     │ UNITY_BUFFER x2   │     │      ┌──────────────────────────────┐
                     │ (XBUFP, XBUFN)    ├─────┼─────►│      STRONGARM_AP latch      │
                     └───────────────────┘ H_P/H_N    │ PC_B precharge, PHI_L route  │──► LATCH_P
                                               │      │ E_AL/AM/AH, E_BL/BM/BH tail  │──► LATCH_N
                                               │      │ selects (coarse / balanced / │
                                               │      │ fold polarity)               │
                                               │      └──────────────┬───────────────┘
                                               │                     │ D_P/D_N (input-pair
                                               │                     ▼  drive currents)
                                          ┌────┴─────────────────────────────┐
                    PHI_U/PHI_U_B ───────►│        INTEGRATION_CMFB          │
                    ACT_U/ACT_U_B ───────►│ PHI_U routes D -> W; ACT_U turns │
                                          │ on current sources, CM feedback  │
                                          │ to VCM; integrates for UPDATE    │
                                          │ clocks (3 x 2 ns)                │
                                          └──────────────────────────────────┘
```

| Block | Function |
|---|---|
| `BIAS_REFS_V4` | On-chip bias currents (BN/BP/BT) and buffered reference ladder (VRP/VCM/VRN = 1.70/1.65/1.60 V, 1 pF decoupling each). These pins are observation outputs; nothing should drive them. |
| `STORAGE_BANKS` | Two differential capacitor banks hold the chaotic state x. One bank is read (H) while the other is preset (P) and then written (W). The banks swap every acquisition (ping-pong). |
| `UNITY_BUFFER` ×2 | Buffer the read bank onto the latch inputs, so latch kickback doesn't disturb the stored state. |
| `STRONGARM_AP` | Single comparator, used twice per acquisition. **Coarse:** asymmetric tail selects (AH/BL) give q = sign(x). **Entropy:** balanced tails (AM/BM) plus the DAC current on LP/LN decide the raw bit from thermal noise. **Update:** the tail polarity is set by q, so the input-pair drive D is the fold \|x\|. |
| `INTEGRATION_CMFB` | Integrates the latch input-pair drive D into the other bank for UPDATE clocks, with common-mode feedback. This forms x[n+1] = f(x[n]). At UPDATE = 3 the GF180 fold is chaotic (slopes about −1.1/+1.3, 57 mV peak). |
| `SEGMENTED_TRIM_DAC` | 9-bit current DAC plus one fixed unit, steering differential current into the latch tail nodes. The command is `256 + trim` (trim = ±200 codes, about 0.33 mV/code at the comparator). Bits 4:0 drive binary slices (1–16 units); the top 4 bits are thermometer-coded onto 15 equal 32-unit segments, which cuts the major-carry step error from 2.6 to 0.9 mV σ under unit mismatch (`results/dac_requirements`). When disabled, current is dumped into VCM so the load stays the same. |

---------------------------------------------------------------------------

## 3. Digital top `chaotic_rng_digital_top`

```
          ┌───────────────────┐ write,addr[6:0],data[23:0]  ┌─────────────────────────┐
 SPI ────►│ spi_register_port ├────────────────────────────►│       rng_config        │
 pins ◄───│ 2-FF sync, 64-clk │◄──────────── readback[23:0]─│ 24 shadow words         │
          │ frame, frame fault│                             │ validate ─► COMMIT      │
          └───────────────────┘                             │ active cfg[575:0]       │
                                                            │ generation counter      │
                       status, samples, trim, weights, seeds│ readback mux            │
                     ┌─────────────────────────────────────►│                         │
                     │                                      └──┬───────────┬──────▲───┘
                     │                          cfg[575:0]     │           │      │ safe
                     │                          reload pulse   │           │      │
                     │            ┌────────────────────────────┘           │      │
                     │            ▼                                        ▼      │
     ┌───────────────┴────────────────────────┐   start, capture  ┌──────────────┴────────┐
     │           digital_correction           │◄──────────────────│     rng_sequencer     │
     │ history + band counters, 8 Q8 weights, │  coarse q, raw bit│ 21-phase FSM, ticks   │
     │ fast sign-select sum, shared multiplier│◄──────────────────│ latch sync + `good`   │
     │ (mode 2) / 4 LFSR SC lanes (mode 3),   │  pending, fault   │ registered gates[71:0]├──► analog_ctrl_o
     │ rounding, ±200 range check, LMS update ├──────────────────►│ DAC offset = 256+trim │◄── latch_p/n
     │                                        │                   │ [8:5] → thermometer   │
     │                                        │  trim[9:0]        │ HALT on any fault     │
     └──────┬────────────────────────────┬────┘──────────────────►└───────────────────────┘
            │ raw_o, monitor_valid       │ eligible (warmed & !learning)
            ▼                            ▼
     ┌──────────────┐  health_fault ┌────────────────────────────────────────────┐
     │  raw_health  ├──────────────►│ raw_valid_o = monitor_valid & eligible &   │
     │ run<64, ones │               │ production & run & !pending & !reload &    │
     │ 256..768/1024│               │ !control_fault & !health & !config_fault   │
     └──────────────┘               └────────────────────────────────────────────┘
```

| Block | Function |
|---|---|
| `spi_register_port` | SPI slave sampled in `clk` (nothing is clocked by SCLK). Frame: `{W, addr[6:0], data[23:0]}`, then 32 readback bits. A frame that isn't exactly 64 clocks sets a sticky frame fault. |
| `rng_config` | Shadow and active register banks with range validation. COMMIT copies shadow to active only when the sequencer reports a safe phase. The resulting `reload` pulse reloads weights and seeds, clears history, the sample count and faults, and resets health. Holds all readback. |
| `rng_sequencer` | Owns analogue timing. Steps through the phase FSM with programmable durations, produces every gate signal from the *next* state and registers them together, captures the coarse bit, and stalls for the arithmetic before the entropy aperture. Halts with the latch precharged on any fault. |
| `digital_correction` | The adaptive decision-feedback correction: features from past bits, weighted sum, rounding to a DAC code, range fault, and LMS learning while training. |
| `raw_health` | Engineering alarms: a run of 64 identical bits, or a 1024-bit window with fewer than 256 or more than 768 ones. The alarm latches until the next reload. It is not an entropy test. |

---------------------------------------------------------------------------

## 4. One acquisition (sequencer phases)

```
 phase (cycles at reset)   latch / tails           DAC          banks              digital
 ───────────────────────   ─────────────────────   ──────────   ────────────────   ──────────────────
 INIT (100, first only)    precharged              off          preset both        —
 GUARD (1)                 precharged              off          read bank n        —
 C_ROUTE (settle 64)       route H, tails AH/BL    off          read bank n        —
 C_EVAL (eval 256)         compare sign(x)         off          read bank n        —
 C_CAPTURE, C_RELEASE (2)  release                 off          read bank n        q ← rail (if good)
 CALC_START, CALC_WAIT     precharged              compute      read bank n        start ─► math ─►
   (1 + 1 / 4 / 2^W)                                                               pending
 E_ROUTE (1)               route H, tails AM/BM    ON, held     read bank n        —
 E_SETTLE (settle 64)      DAC settles             ON, held     read bank n        —
 E_EVAL (eval 256)         noise decides raw bit   ON, held     read bank n        —
 E_CAPTURE, E_RELEASE (2)  release                 ON → off     read bank n        capture raw:
                                                                                   history, sums, LMS
 PRESET (100)              —                       off          preset bank n+1    —
 U_ROUTE, U_GUARD (2)      —                       off          route integrator   —
 UPDATE (update 3)         tails by q (fold |x|)   off          integrate D into   —
                                                                bank n+1
 U_RELEASE (1)             —                       off          bank swap          —
 COMMIT (1)                safe point              off          —                  apply pending cfg
 └► GUARD (next acquisition)

 Total at reset values: ~755 cycles + calc (mode 2: 759; mode 3, W=8: 1011)
 = about 1.5 µs per acquisition with the 2 ns fixture clock (about 6.6e5/s)
```

| Phase group | What happens |
|---|---|
| INIT / PRESET | Preset the capacitors to VRP/VRN (`preset_cycles`). INIT runs only once after start; PRESET runs every acquisition on the bank that is about to be written. |
| C_* (coarse) | Connect the read bank to the latch with asymmetric tails, evaluate for `eval_cycles`, capture q = sign(x) if the rails are `good`. |
| CALC_START / WAIT | `start` triggers the correction calculation. The sequencer waits for `pending`: 1 cycle in modes 0/1, 4 in mode 2, 2^W in mode 3. |
| E_* (entropy) | Same latch, balanced tails, DAC enabled with the held code. After `settle_cycles` + `eval_cycles` the raw bit is captured. Capture updates the history, counters and learning. |
| U_* / UPDATE | Route the integrator to the other bank. For `update_cycles` integrate the fold current, with polarity from q, to form x[n+1]. |
| COMMIT | Bank swap. This is also a safe point where a pending configuration may be applied. |

---------------------------------------------------------------------------

## 5. Correction datapath `digital_correction` (modes 0..3)

```
 raw bit (captured) ──► 62-bit history (bit0 = newest) ──┬─► h[1] = bit 0 ─┐
 coarse q (this acq) ───────────────────────────────────┐├─► h[2] = bit 1 ─┤
                                                        ││                 │   FAST PATH (modes 1,2,3)
          weights w0..w3 (Q8, ±100 codes) ──────────────┼┼────────────┐    │
                                                        ▼▼            ▼    ▼
                                                 ┌───────────────────────────┐
                                                 │ fast_sum = w0 + ±w1 + ±w2 │  sign selects only,
                                                 │          + ±w3 (by q)     │  no multiplier
                                                 └────────────┬──────────────┘
                                                              │ fast_saved
   SLOW PATH (see §6)                                         │
   4 band counters sums[0..3] ──┬─────────────────────┐       │
   weights w4..w7 (±64 codes) ──┤                     │       │
                                ▼                     ▼       │
              ┌─────────────────────────┐ ┌──────────────────────────────┐
   mode 2     │ 1 shared 16x7 multiplier│ │ 4 LFSR lanes (16-bit Fib.)   │  mode 3
   (I2)       │ lane k: w(4+k)*sum_k    │ │ coef bit = lfsr < 32768+2w   │  (I3)
              │                         │ │  or (CONTROL 8:7) 16-MUX2    │
              │                         │ │  chain, unbuffered/pipelined │
              │   >>> (2+k)  (÷ length) │ │ product = XNOR(coef bit,     │
              │ 4 clocks, accumulate    │ │   replayed history bit)      │
              └───────────┬─────────────┘ │ ±1 per lane per clock,       │
                          │               │ 2^W clocks, then scale by 64 │
                          │               └──────────────┬───────────────┘
                          ▼                              ▼
                 ┌─────────────────────────────────────────────────────┐
     mode 0 ────►│ MODE MUX:  0 → 0      1 → fast                      │
                 │            2 → fast + Σ binary   3 → fast + SC sum  │
                 └──────────────────────────┬──────────────────────────┘
                                            ▼
                         ┌──────────────────────────────────────┐
                         │ round Q8 → code (nearest, ties away) │
                         │ |code| > 200 ? fault, HALT          │──► trim[9:0] ──► sequencer
                         └──────────────────────────────────────┘     (DAC 256 + trim)

 LEARNING (at capture, only while samples < TRAIN_SAMPLES and the enable bit is set)
   fast k=0..3 : w_k += fast_step if raw == feature_k else −fast_step     (control[3])
   slow k=4..7 : w_k += ±round(slow_step · sum_k / len_k), sign = raw     (control[4])
   saturate at ±25,600 (fast) / ±16,384 (slow) ─► sticky saturation fault
```

| Mode | Name in twin/study | Correction | Calc cycles |
|---|---|---|---:|
| 0 | I0 / A0 | None, DAC off | 1 |
| 1 | I1 / A1 | Constant + 2 previous bits + coarse q | 1 |
| 2 | I2 / A2 | Fast + exact binary band-average products (reset default) | 4 |
| 3 | I3 / ≈A5 | Fast + stochastic replay of the same bands | 2^W (W = 5..12) |

The slow weights always learn from the exact binary band averages, in mode 3
as well. Mode 3 changes only how the correction is computed.

---------------------------------------------------------------------------

## 6. Slow path: delay line with taps feeding up/down counters

```
 raw ──►[d1][d2]│[d3 ... d6]│[d7 ...... d14]│[d15 ......... d30]│[d31 ................ d62]
                │ tap        │ tap           │ tap               │ tap                     tap
                ▼            ▼               ▼                   ▼                         ▼
              enter0      leave0/enter1   leave1/enter2      leave2/enter3              leave3
                │            │   │           │   │               │   │                     │
                ▼            ▼   ▼           ▼   ▼               ▼   ▼                     ▼
            ┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐
            │ sums[0] 7b ±     │ │ sums[1] 7b ±     │ │ sums[2] 7b ±     │ │ sums[3] 7b ±     │
            │ += enter − leave │ │ += enter − leave │ │ += enter − leave │ │ += enter − leave │
            │ len 4,  ÷4 (>>2) │ │ len 8,  ÷8 (>>3) │ │ len 16, ÷16(>>4) │ │ len 32, ÷32(>>5) │
            └────────┬─────────┘ └────────┬─────────┘ └────────┬─────────┘ └────────┬─────────┘
                     ▼ × w4               ▼ × w5               ▼ × w6               ▼ × w7
                     └───────────────►  Σ (slow correction)  ◄──────────────────────┘

   d1, d2 feed the fast path. 5 taps drive 4 signed up/down counters (one 62-bit line,
   bipolar ±1 bits). Neighbouring bands share a tap. Reset/reload state: all bits +1,
   so sums[k] = len_k.
   Mode 3 also reads the band bits directly (index = first + tick mod len) to replay them.
```

Each counter holds the running sum of one octave band of past decisions.
Weighting the bands removes slow, bit-driven threshold memory. See
`results/model/bank_exploration/` for the comparison of this split against
nested counters, neighbouring-counter differences, 8 bands and leaky
integrators.

---------------------------------------------------------------------------

## 7. Programmability

### 7a. Configuration flow

```
   SPI write 0x10..0x27          SPI write 0x02 = 1             sequencer reaches
   (words 0..23, not 13..15)     (COMMIT request)               IDLE / COMMIT / HALT
           │                            │                               │
           ▼                            ▼                               ▼
   ┌───────────────┐  valid?  ┌───────────────────┐  safe_i   ┌──────────────────────┐
   │ SHADOW bank   ├─────────►│ pending = 1       ├──────────►│ ACTIVE ← SHADOW      │
   │ 24 x 24 bit   │  no ─► config_fault        │ writes now│ generation += 1      │
   │ (read 0x10..) │          │ rejected (fault)  │           │ reload pulse:        │
   └───────────────┘          └───────────────────┘           │  · weights ← words16..23
                                                              │  · LFSRs  ← words 5..8
                                                              │  · history=+1, sums=len
                                                              │  · samples=0, faults clr
                                                              │  · health monitor reset
                                                              │  · sequencer → IDLE
                                                              └──────────────────────┘
   Live state (weights, LFSRs) evolves separately from the shadow bank. To keep
   learned weights across a commit, read 0x50..0x57 and write them back to 0x20..0x27 first.
```

### 7b. Register map

```
 SPI addr  word  field                       reset    range           controls
 ────────  ────  ──────────────────────────  ───────  ──────────────  ─────────────────────────
  0x10      0    CONTROL  bit0 run           0x42     bits 23:7 = 0   sequencer start/stop
                          bit1 feedback                               0 forces mode 0, DAC off
                          bit2 production                             enables raw_valid_o
                          bit3 fast adapt                             learning of w0..w3
                          bit4 slow adapt                             learning of w4..w7
                          bit6:5 mode                                 0 / 1 / 2 / 3 (§5)
                          bit8:7 SC generator                         mode 3: 0 comparator, 1 MUX chain,
                                                                      2 pipelined MUX chain
                          bit9 self-timed eval                        EVAL ends when the rails resolve
                          bit11:10 output bit                         0 raw, 1 coarse q, 2 raw^q
                          bit12 no-map                                skip coarse/fold (baseline)
                          bit13 slow overlap                          slow term from E_CAPTURE+1
                          bit14 health after training                 start-up test semantics
                          bit15 interlock off                         precharge check (default on)
                          bit16 hold on saturation                    clamp + flag, no halt
                          bit17 auto re-INIT                          after a chaos escape
                          bit18 noise monitor                         S-curve probes (word 24)
                          bit22:19 background k                       LMS every 2^k after training
  0x11      1    FAST_STEP (Q8)              23       0..255          fast LMS step
  0x12      2    SLOW_STEP (Q8)              23       0..255          slow LMS step
  0x13      3    WINDOW_LOG2                 8        5..12           mode-3 stream = 2^W clocks
  0x14      4    TRAIN_SAMPLES               4096     0..65535        learning length; output
                                                                      is withheld until done
  0x15-18   5-8  LFSR seeds 0..3             1ACE,BEEF,5317,CAFE      mode-3 lane seeds (≠0)
  0x19      9    EVAL cycles                 256      8..65535        latch compare windows
  0x1A     10    SETTLE cycles               64       1..65535        route/DAC settle
  0x1B     11    UPDATE cycles               3        1..65535        fold integration pulse
                                                                      (sets the map slope!)
  0x1C     12    PRESET cycles               100      1..65535        bank preset
  0x1D     13    tail codes {ta,tb}x4        8614A1   no code all-off  coarse, entropy, fold, first fold
                                                                      (balanced first fold: 4A14A1)
  0x1E     14    CALC_CYCLES | run limit<<16 0        16b / 0,2..127  common timeline / chaos monitor
  0x1F     15    RCT | APT max<<7            018040   2..127 / 513..1023  health cutoffs (64, 768)
  0x20     16    w0 fast (Q8)                0        ±32512 (±127 codes)  constant / offset
  0x21-23 17-19  w1..w3 fast (Q8)            0        ±25600 (±100 codes)  initial/fixed fast weights
  0x24-27 20-23  w4..w7 slow (Q8)            0        ±16384 (±64 codes)   initial/fixed slow weights
  0x28     24    noise-alive monitor         3D1898   p,delta,q,lo,hi probe period/size, band
  0x29     25    fold one-shot (rev 9/10)    000009   0 enable, 3:1 trim, 4 comparator power gate
  0x2A     26    agreement test (rev 10)     000280   9:0 max agreements/1024, 10 enable
  0x2B-2F 27-31  reserved                    —        writes rejected

 Read-only
  0x00  ID 0x43520B      0x01  STATUS (run, faults, saturation, busy, pending, mode, generation)
  0x02  commit status    0x03  accepted samples (sat. 65535)     0x04  current DAC code
  0x05  monitors (noise difference, escapes, chaos/noise/interlock faults)
  0x30-0x4F active words 0..31   0x50-0x57 live weights   0x58-0x5B live LFSR states
```

### 7c. Programmable behaviour

```
                       ┌──────────────── what you can change ────────────────┐
  ARCHITECTURE  mode 0..3, feedback bit ──► I0 bypass / I1 fast / I2 binary / I3 stochastic
  LEARNING      adapt bits, steps, TRAIN_SAMPLES ──► learn then freeze, or no learning
                (initial weights w0..w7) ──► preload known weights; with adapt off,
                                             a fixed correction
  STOCHASTIC    WINDOW_LOG2, seeds ──► accuracy vs. time (32..4096 clocks); repeatable streams
                CONTROL 8:7 ──► coefficient-stream generator: comparator / MUX chain / pipelined
  ANALOGUE      EVAL / SETTLE / PRESET ──► comparator and settling margins
  TIMING        UPDATE ──► fold gain: 1 = stable fixed point, 3 = chaotic, ≥4 = escape
                (all timing values change only structural bounds; each needs SPICE requalification)
  OUTPUT        production bit ──► raw_valid_o on/off; raw_bit_o always observable
  OBSERVE       status, live weights, LFSRs, DAC code, sample count, active config readback
                └─────────────────────────────────────────────────────────────────────┘
  CHAOS         output select, no-map, tail codes per phase / first fold ──► compare the
                chaotic bit with the noise comparator; slope beyond UPDATE 3 without escape
  FAIRNESS      CALC_CYCLES, slow overlap ──► one analogue timeline for every arithmetic mode
  MONITORS      health cutoffs/arming, noise-alive probes, chaos run limit, interlock
  Fixed in hardware: band taps (3/7/15/31/63), counter widths, DAC range ±200,
  health window 1024, LFSR polynomial, rounding rules.
```

---------------------------------------------------------------------------

## 8. Output qualification

```
  capture ──► raw_o ─────────────────────────────────────────────────► raw_bit_o
          └─► monitor_valid ──┬────────────────────────────────────► raw_monitor_valid_o
                              │                                       (every captured bit)
                              ▼
   eligible = warmed (≥2 acq. in modes 0/1, ≥62 in modes 2/3) & !learning
   production (control[2]) & run (control[0])
   !commit_pending & !reload
   !control_fault (HALT / arithmetic)       ──► AND ──► raw_valid_o
   !health_fault (rng_health alarm)
   !config_fault (invalid commit / SPI frame)
   !noise_fault (noise-alive monitor)
   !chaos_fault when the output carries q
```

`raw_valid_o` marks bits suitable for production use. The bits are raw: there
is no conditioner or extractor on chip, and health alarms are engineering
checks, not entropy certification.
