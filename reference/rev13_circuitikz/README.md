# CHAOTIC_RNG_ANALOG — revision 13 CircuitikZ schematics

These schematics show the analogue macro as laid out and signed off: GF180MCU-D,
3.3 V, 224 MOS devices. They are drawn from
`netlists/digital_gf180mcu/chaotic_rng_analog.spice`, the LVS reference used by
`layout/gen/build.py`. The older `reference/v4_circuitikz` and
`reference/v5_circuitikz` sheets show the earlier architectural drafts. They do
not include the revision 10–13 blocks: the fold one-shot, the bandgap/V-I bias
with its source select, fold steering, CAL_ZERO and the peak trim.

| Sheet | Content | Subcircuits |
|---|---|---|
| `00_functional` | Paper-style functional figure: (a) ideal switches and functional blocks, (b) switch timing per acquisition (from `rtl/digital/rng_sequencer.sv`) | — |
| `01_top_level` | Whole macro: blocks, nets, the state loop | `CHAOTIC_RNG_ANALOG` |
| `02_strongarm_fs` | Comparator / fold engine, transistor level | `STRONGARM_FS`, `OUTBUF` |
| `03_state_path` | Storage banks, state buffers, zero switch, integrator + CMFB | `STORAGE_BANKS`, `UNITY_BUFFER`, `CAL_ZERO`, `INTEGRATION_CMFB` |
| `04_fold_timer` | Fold one-shot: trimmed RC ramp, comparator, gating | `FOLD_TIMER`, `NAND2`, `INV` |
| `05_current_dacs` | Comparator trim DAC and integrator peak trim | `SEGMENTED_TRIM_DAC`, `DAC_SLICE`, `DAC_FIXED_PLUS`, `PEAK_TRIM` |
| `06_bias_refs` | Bandgap, V-I converter, legacy resistors, reference ladder | `BIAS_REFS_V12`, `OTA_P`, `OTA_N`, `REFERENCE_BUFFER` |
| `07_signal_flow` | Signal-processing block diagram of the whole generator, per acquisition n: tent-map loop, coarse and entropy comparators, decision-feedback correction (fast taps, octave band sums), sign-error LMS, start-up calibration, output select and monitors (from `rtl/digital/` and `docs/DIGITAL_SYSTEM.md`) | — |
| `08_signal_flow_blocks` | The same signal flow with blocks and signal names only: no annotations, caption, calibration, acquisition-order or register blocks | — |

Outputs: `pdf/<sheet>.pdf`, `svg/<sheet>.svg`, `png/<sheet>.png` and the
combined `chaotic_rng_analog_rev13.pdf`. Build with `./build.sh`. It runs
`pdflatex` in a throwaway TeX Live container; see `Dockerfile.tex`.

Drawing rules (`gridstyle.tex`, enforced by `check_grid.py`, which `build.sh` runs on every SVG):
- **Grid:** every wire vertex, junction dot, open terminal and component pin is on a 1 mm grid. Coordinates are in cm with one decimal.
- **Symbol geometry:** symbol sizes are chosen so pins land on the grid:
  - MOS height 1.2, giving D/S at ±6 mm and G at −7 mm;
  - op amps 16 × 12 mm, at scale 1 or 0.5;
  - logic gates placed by their output anchor.
- **Strokes:** thin lines are 1 pt and thick lines (component bodies, block outlines) are 2.5 pt, in PostScript points.
- **Exemptions:** TeX typographic rules (overbars, fraction bars, table rules) and arrowhead outlines are exempt. So is artwork inside transistor symbols; their pins are still checked.

Conventions: black = analogue signal, blue = bias, red = digital control from
`analog_ctrl_o`. A switch symbol labelled `X` is a CMOS transmission gate (`TG`):
NMOS gate `X`, PMOS gate `X_B`. NMOS bodies are tied to VSS and PMOS wells to
VDD. Device sizes are W/L in µm, and `×m` is the multiplier. Capacitors are
M4/M5 MIM at 2 fF/µm². Resistors are `ppolyf_u_1k` (1 kΩ/□, W = 1 µm); values
are the design parameters.

---------------------------------------------------------------------------

## Circuit notes (analysis of the netlist)

### What the macro does

The macro implements a discrete-time tent map, x[n+1] = P − μ|x[n]|. The state
x is the differential voltage on one of two ping-pong capacitor banks. A single
StrongARM comparator works in three ways in each acquisition:

1. **Coarse:** asymmetric tails (A = H, B = L) give q = sign(x).
2. **Entropy:** balanced tails (A = M, B = M) plus the trim-DAC current on LP/LN.
   The raw bit then depends on thermal noise.
3. **Fold (UPDATE):** the latch is not regenerating (PHI_L off). Its input pairs
   act as a transconductor. The tails are chosen by q (q = 1: A = H, B = L;
   q = 0: A = L, B = H), so the differential drain current D_P − D_N ∝ |x|. PHI_U
   routes D to the write bus W. The integrator adds PMOS current sources with
   CMFB. The destination bank was preset to VRP/VRN (+100 mV differential) and
   integrates P − μ|x|. The fold one-shot sets how long this lasts, and therefore
   μ. The peak trim injects a signed current into W to set P.

Banks swap every acquisition: one is read (H gates → HS → unity buffers →
latch inputs H_P/H_N) while the other is preset (P) and then written (W).

### Top-level nets

| Net | Meaning |
|---|---|
| B0P/B0N, B1P/B1N | Bank 0/1 capacitor nodes (≈0.59 pF each to VSS) |
| HS_P/HS_N | Read bus (selected bank → buffers); CAL_Z ties both to VCM |
| H_P/H_N | Buffered state at the latch inputs |
| D_P/D_N | Input-pair drains of the latch (shared by pairs A and B) |
| LP/LN | Latch sensing nodes (sources of the regenerative NMOS); trim-DAC current goes in here |
| W_P/W_N | Write bus (integrator output → bank being written); peak trim injects here |
| B_CM | Integrator PMOS current-source gate, set by the CMFB |
| BN / BP / BT | NMOS bias (≈80 µA diode), PMOS bias, DAC/trim unit bias (≈9 µA into a ×1024 diode) |
| VRP / VCM / VRN | 1.70 / 1.65 / 1.60 V buffered ladder, 1 pF decap each |
| PHI_UG, ACT_UG | Fold-route and integrator-enable gated internally by the fold one-shot |

### STRONGARM_FS (sheet 02)
- Regenerative core: PMOS MPP/MPN 5/0.28 (OP, ON cross-coupled), NMOS MNP/MNN
  2.5/0.28 with sources on LP/LN.
- Precharge: four PMOS 4/0.28 (gate PC_B) on OP, ON, LP, LN.
- C_LP and C_LN are 55 fF MIM to VSS (C_LATCH 60 fF).
- TGs XTGLP/XTGLN connect LP↔D_P and LN↔D_N on PHI_L.
- Pair A (normal): MAP gate H_P, drain D_P; MAN gate H_N, drain D_N; 8/0.56.
  Each has R_DEG = 2 kΩ to TA.
- Pair B (anti-parallel): MBP gate H_N, drain D_P; MBN gate H_P, drain D_N. Each
  has 2 kΩ to TB.
- Each tail has three selectable branches: switch 4/0.28 (E_xL/E_xM/E_xH) over a
  BN mirror of 2 / 6.5 / 11 µm (1 : 3.25 : 5.5) at L = 0.28.
- Fold steering, 5 bits: a unit source 0.5/2.87 (BN) of weight ×1, ×2, ×4, ×8,
  ×16. It goes either to TA (STR_Ak) or to TB (STR_Bk) through 0.5/0.28
  switches. This moves current between the pairs at constant total.
- Output buffers: inverters OP→LATCH_P and ON→LATCH_N (1/0.28 N, 2/0.28 P).

### STORAGE_BANKS, UNITY_BUFFER, CAL_ZERO, INTEGRATION_CMFB (sheet 03)
- Each bank side: one MIM capacitor (17.13² µm, 0.59 pF) to VSS and three TGs:
  - P → VRP (P side) or VRN (N side);
  - H → HS_P/HS_N;
  - W → W_P/W_N.

  The switches are 2/0.28 N and 4/0.28 P.
- UNITY_BUFFER (×2 for the state, ×3 as reference buffers):
  - NMOS pair 4/0.56: XMNL gate = OUT, XMNR gate = IN.
  - PMOS mirror load 8/0.56, diode on the NL side.
  - Tail 2/0.28 (BN).
  - Output: PMOS 8/0.28, gate NR, plus an NMOS 2/0.28 sink (BN).
  - Miller compensation: NR → R_Z 5 kΩ → C_C 94 fF → OUT.
- CAL_ZERO: TG HS_P→VCM and TG HS_N→VCM on CAL_Z (1/0.28 N, 2/0.28 P).
- INTEGRATION_CMFB:
  - TG D_P→W_P and TG D_N→W_N on PHI_UG.
  - PMOS sources 24/1 (gate B_CM), each through a PMOS switch 6/0.28 (gate
    ACT_UG_B), into W_P and W_N.
  - CMFB pair: XMS1 gate W_P and XMS2 gate W_N, drains joined at NSIG. XMR1 and
    XMR2 both gate VCM, drains joined at B_CM. All four are 2/0.28, each with
    2 kΩ to NTAIL.
  - PMOS mirror 8/0.28: diode on NSIG, output on B_CM. C_CM 192 fF on B_CM.
  - Tail: switch XMEN 2/0.28 (ACT_UG) over source XMTL 4/0.28 (BN).
  - Clamp TG BP→B_CM when ACT_UG_B is high, i.e. B_CM is parked at BP when idle.

### FOLD_TIMER (sheet 04)
- Charge switch: PMOS XMSW 4/0.28 (gate ACT_U_B) from VDD to NS.
- Series chain NS → NF0 → … → NF4 → R_TMF 6.1 kΩ → RAMP. Each stage k is a
  series R_TSk with R_THk added in parallel when TMR_Fk = 0. Its TG is driven by
  the inverted F, so F = 1 gives higher R and a longer pulse.

  | Stage | R_TS | R_TH | ΔR |
  |---|---|---|---|
  | 0 | 4k | 77k | ≈0.2k |
  | 1 | 4k | 29.5k | ≈0.5k |
  | 2 | 4k | 10.4k | ≈1.1k |
  | 3 | 8k | 23.5k | ≈2.0k |
  | 4 | 16k | 50k | ≈3.9k |

  Binary-weighted fine trim (word 27 bits 4:0).
- RAMP capacitance: C_T 161 fF fixed, plus 50 / 104 / 211 fF switched in by
  NMOS (TMR_T0..2: 2/4/8 µm wide). These are the coarse trim, word 25 bits 3:1.
  Each switched capacitor's bottom node is reset by an NMOS 1/0.28 on PHI_U_B.
- RAMP reset: NMOS 2/0.28 on PHI_U_B.
- Comparator, 5-transistor:
  - NMOS pair 4/0.56: XMNR gate VCM (diode side NM), XMNP gate RAMP (output OC).
  - PMOS mirror 4/0.56.
  - Tail XMTL 2/0.28 (BN) in series with XMTE 4/0.28, gate TEN = NAND(PHI_U_B,
    TMR_PG). The comparator is therefore powered only during PHI_U when PG = 1.
- Logic:
  - EXP = INV(OC), high when RAMP > VCM.
  - STOP_B = NAND(TMR_EN, EXP).
  - PHI_UG = PHI_U · STOP_B; ACT_UG = ACT_U · STOP_B. Each is built as NAND + INV;
    the inverted forms are also outputs.

### SEGMENTED_TRIM_DAC and PEAK_TRIM (sheet 05)
- DAC_SLICE (×m):
  - Sink XMI 1/0.28 ×m (gate BT) at NC.
  - NC is steered by 0.5/0.28 ×m switches: SP → LP, SN → LN, ET_B → VCM (dump
    when disabled).
  - Five binary slices m = 1, 2, 4, 8, 16 (SP0..4/SN0..4) and fifteen m = 32
    thermometer segments (SPT0..14/SNT0..14).
- DAC_FIXED_PLUS: one unit to LP when ET, to VCM when ET_B.
- In total 512 units of I_BT/1024 (BT diode is 1/0.28 ×1024). The command is
  256 + trim.
- PEAK_TRIM:
  - Reference: XMRB 1/0.28 ×27 (BT) → NR. PMOS mirror 4/1.12 (diode XMPD → XMPM)
    → NPT. NMOS diode 4/1.12 ×16 at NPT.
  - Per bit k (k = 0..6): sink XMIk 4/1.12 ×2^k (NPT) at NUk, steered to MP
    (switch PTPk, 0.5/0.28) or MN (PTNk). If neither is set, it goes through the
    two series NMOS (PTPBk, PTNBk; 1/0.28) to MD, i.e. the dump.
  - Cascodes 4/0.28 (gate BN): MP→Y_P, MN→Y_N, MD→VDD.
  - Output: Y_P → W_P via XMOP 1/0.28 (ACT_UG), or → VDD via XMDP (ACT_UG_B).
    Y_N likewise to W_N. So the trim sinks a signed current from W_P or W_N only
    during the fold.
  - Inverters generate PTPBk and PTNBk locally.

### BIAS_REFS_V12 (sheet 06)
- Bandgap:
  - PMOS mirror 4/4: XMD diode on PG; XM1 → VA; XM2 → VB; XM3 → VBG.
  - VA: PNP Q1 (1×, 10×10, diode-connected: base = collector = VSS).
  - VB: R1 13.4 kΩ → VC: Q2 = 8 PNP in parallel.
  - VBG: R2 = 10 × 13.7 kΩ (137 kΩ) → VD: Q3 (1×).
  - OTA_P (VA, VB) → OBG, with C 984 fF to VSS. OBG drives NMOS XMX 2/1, which
    pulls PG down and closes the loop. VBG ≈ 1.21 V.
- Start-up:
  - Weak PMOS XMSP 0.5/40 (gate BIAS_SEL_B) pulls SU up, and NMOS XMSU 0.5/4
    pulls PG down.
  - Once the bias is up, NMOS XMSN 8/2 (gate NBS) holds SU low.
  - XMSD 1/0.28 forces SU low when disabled.
- Disable (BIAS_SEL = 0): XMPD pulls PG to VDD, XMOD pulls OBG to VSS, and XMPD2
  pulls OVR to VDD.
- NBS: PMOS XMNBP 4/4 (gate PG) → NMOS diode 2/2. This is OTA_N's tail bias.
- Reference select: TG VBG→VSEL when REF_SEL = 0; TG VREF_EXT→VSEL when
  REF_SEL = 1.
- V-I converter:
  - OTA_N (X, VSEL) → OVR drives PMOS XMVR 4/4 into X.
  - R_VR = 136 kΩ from X to VSS, so I_REF = VSEL/R_VR ≈ 8.9 µA.
  - C 984 fF from OVR to VDD.
- Reference-mode copies (BIAS_SEL = 1):
  - PMOS 4/4 ×9 (gate OVR) → switch 8/0.28 (gate BIAS_SEL_B) → BN, ≈80 µA.
  - PMOS 4/4 ×1 → switch 4/0.28 → BT, ≈9 µA.
- Legacy resistor mode (BIAS_SEL = 0):
  - VDD → PMOS switch 8/0.28 (gate BIAS_SEL) → R 29.4 kΩ → BN.
  - VDD → PMOS switch 4/0.28 → R 319 kΩ → BT.
- Load diodes:
  - BN: NMOS diode 4/0.28, 1 pF.
  - BP: PMOS diode 8/0.28 fed by NMOS 4/0.28 (gate BN), 1 pF.
  - BT: NMOS diode 1/0.28 ×1024, 1 pF.
- Reference ladder: VDD –320k– VRP_RAW –10k– VCM_RAW –10k– VRN_RAW –320k– VSS.
  Each tap feeds a REFERENCE_BUFFER (UNITY_BUFFER, BN), giving VRP/VCM/VRN with
  1 pF decap each.
- OTA_P: PMOS input pair 8/2, PMOS tail 4/4 (gate PB = PG), NMOS mirror 4/2,
  output on the INR side.
- OTA_N: NMOS input pair 8/1, NMOS tail 4/2 (gate NB = NBS), PMOS mirror 4/2.

### Observations made while drawing (none look like errors)
- **DAC_SLICE:** with ET = 1 and neither SP nor SN set, node NC floats. The
  digital side must always assert one of them.
- **PEAK_TRIM:** with PTPk and PTNk both 1, MP and MN are shorted through NUk.
  The codes must be exclusive.
- **PEAK_TRIM pin names:** the pins are named ACT_U/ACT_U_B, but the top level
  drives them with the timer-gated ACT_UG/ACT_UG_B.
- **FOLD_TIMER:** STOP_B is not latched. It relies on RAMP rising monotonically
  until PHI_U falls; PHI_U_B then resets RAMP.
- **STRONGARM_FS steering:** the steering unit sources have no enable. With
  STR_Ak = STR_Bk = 0, NSUk floats and that bit is off.
- **BP generator:** XMBP_P/XMBP_N runs from BN in both bias modes.
- **VBG pin:** VBG feeds VSEL directly (≈140 kΩ source) when REF_SEL = 0, so a
  load on the VBG pin moves the bias.
