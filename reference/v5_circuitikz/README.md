# Single-latch DFE S5 CircuitikZ schematic

S5 retains the S4 chaotic-state path and single StrongARM latch. It adds an optional analogue stochastic-computing slow-correction path for the block-average adaptive-filter terms.

## Sheets

1. Complete analogue system, including compact representative unit cells for both trim paths.
2. Enlarged single StrongARM with normal and anti-parallel input pairs.
3. Full binary DAC plus the four-lane SC current accumulator/hold and held correction transconductor.
4. Static bias and reference generation, including B_SCN and B_SCP.

## Correction modes

- **Binary reference:** the existing weighted current DAC applies all correction terms; the SC path is disabled.
- **Hybrid:** binary DAC applies the fast terms, while the SC accumulator applies the block-average slow terms.
- **Full SC experiment:** the SC hardware can be time-multiplexed; the binary DAC may be disabled.

The SC path uses deterministic product streams. LFSR/MUX-chain streams are arithmetic controls and receive no entropy credit.

## Build

```sh
./build.sh
```

Requires a LaTeX distribution with CircuitikZ and pdfpages.

## Electrical status

This is an unsized architectural transistor schematic. The new SC path has not been transistor-validated. Current-source matching, accumulator capacitance, source/sink compliance, held-transconductor linearity, kickback, ripple, and timing must be extracted in the target PDK and calibrated into the SystemC-AMS model.
