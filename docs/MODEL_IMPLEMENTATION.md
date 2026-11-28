# Behavioural model and GF180 implementation: unification

This project now contains both halves of the SC-DFE plan
([SC_DFE_Codex_Implementation_and_Test_Plan.md](SC_DFE_Codex_Implementation_and_Test_Plan.md)):

| Part | Location | What it answers |
|---|---|---|
| Behavioural study (SystemC/SystemC-AMS, A0–A9) | `model/` | Which correction architecture, under assumed analogue parameters |
| Implementation (RTL + GF180 transistor macro) | `rtl/digital/`, `netlists/digital_gf180mcu/` | What is built and how it behaves electrically |
| **Implementation twin** | `model/include/implementation.h`, `model/src/implementation.cpp`, `model/build/rng_impl` | The implementation's exact arithmetic inside the model, with a GF180-calibrated analogue |
| **Calibration** | `scripts/characterize_gf180.py`, `scripts/fit_calibration.py`, `results/calibration/` | Measured analogue parameters for the twin |
| **Closed-loop co-simulation** | `cosim/rtl/cosim_top.sv`, `scripts/run_cosim.py`, `results/cosim/` | RTL (Verilator inside ngspice) driving the transistor macro |
| **Comparison report** | `scripts/compare_model_implementation.py`, `results/comparison/report.md` | Model versus twin versus transistor-level implementation |

The study was migrated without functional changes; the migrated build
reproduces its archived traces byte for byte (`model/baseline/`).

## How the two are tied together

```text
 study (A0..A9)  --same History/Noise classes, same seeds-->  twin (I0..I3)
      |                                                          |  bit-exact arithmetic
      | assumed analogue                                         |  (C++ = RTL = Python oracle,
      v                                                          v   long random vectors)
 noise-shaping results                            RTL digital top (rtl/digital)
                                                                 |
          calibrated analogue <-- characterize_gf180.py --  GF180 macro (ngspice)
                                                                 |
          twin per-step predictions  <-- run_cosim.py -->  RTL + GF180 closed loop
```

1. **Digital equivalence.** `rng_impl --vectors` checks the twin against
   `scripts/digital_reference.py` (ctest `impl_vectors`). Long random
   sequences (`scripts/long_vectors.py`) are run through the Python oracle,
   the RTL (`tests/rtl/tb_correction.sv`) and the twin: all three agree.
2. **Analogue calibration.** The macro is driven by real RTL gate timelines
   (`tests/rtl/tb_timeline.sv`). A testbench-only LP→LN current is the
   comparator actuator. Measured: DAC current per code, volts per code
   referred to one M-pair, comparator offset, state leakage (epsilon),
   memory of previous decisions, and the return map for UPDATE = 1..6 clocks
   including charge sharing with the state-buffer inputs.
3. **Closed loop.** `cosim_top` configures the real digital top over SPI,
   then runs against the transistor macro. The study's disturbance law
   (theta/beta terms on the study's history convention) plus the twin's
   per-acquisition noise and drift samples are injected as current. Each run
   checks digital replay exactness, per-step comparator/coarse/map
   predictions, and closed-loop statistics against the free-running twin.

## Findings and changes

See `results/comparison/report.md` for the generated tables. Summary:

Model-state Shannon entropy (study metric, held-out, 20 seeds, 8192 samples,
3 mV noise). Study = behavioural model A1/A2; twin = implemented arithmetic +
GF180 calibration.

| Scenario | A1 study | I1 before | I1 after | A2 study | I2 before | I2 after |
|---|---:|---:|---:|---:|---:|---:|
| nominal | 0.957 | 0.934 | 0.967 | 0.974 | 0.918 | 0.979 |
| fast_memory | 0.980 | 0.957 | 0.987 | 0.975 | 0.927 | 0.980 |
| slow_memory | 0.600 | 0.586 | 0.598 | 0.978 | 0.959 | 0.981 |
| long_drift | 0.560 | 0.536 | 0.563 | 0.888 | 0.735 | 0.885 |

Four differences explained the gap. Each was isolated in the twin before
the design was changed:

1. **Trim DAC resolution.** One code was 1.71 mV at an M-pair input against
   the study's 3 mV noise (sigma/LSB = 1.8) and 1 uV trim resolution. Frozen
   integer codes then leave up to +/-0.5 code of static bias. Fix: `R_TRIM`
   80k -> 320k for the system macro only (26.6 nA, 0.33 mV per code; +/-200
   codes = +/-65 mV).
2. **History reset polarity.** The RTL reset its history to -1; the model (and
   the study's own `rolling_history` RTL block) use +1. Before the 16/32-sample
   windows fill, slow learning was pushed the wrong way and did not recover
   within training (paired nominal A2 - I2 = +0.0070 +/- 0.0019 bits; with +1
   reset: -0.0006 +/- 0.0017). Fix: reset to +1.
3. **Slow-update truncation.** `step*sum/len` truncated toward zero shrank every
   update on long windows (slow_memory paired gap +0.0054 -> +0.0025 with
   rounding). Fix: round to nearest, ties away from zero.
4. **Fold gain / chaos.** The default UPDATE = 1 gives a fold slope of 0.59:
   the state contracts to a fixed point and the coarse decision is constant,
   making its DFE weight collinear with the constant weight. The study's
   results need a chaotic coarse decision (long_drift I2 0.809 with UPDATE=1,
   0.885 with UPDATE=3, 0.883 with the study's own map). The study's slope of
   1.8 is not reachable: the integrator's output conductance (about 18 uS)
   shrinks the map peak from the 0.1 V preset to 0.040 V at 5 clocks, and
   UPDATE >= 4 escapes to the rail from the INIT preset at every MOS corner.
   UPDATE = 3 (slope 1.31, effective slopes -1.11/+1.29) is chaotic and does
   not escape at any corner. Fix: UPDATE reset value 1 -> 3.

The reset register bank now equals the model's nominal operating point: mode
2, 23/23 Q8 learning steps (the study's 30 uV at 0.328 mV/code), 4096 training
samples, UPDATE = 3.

The noise sensitivity (`results/comparison/report.md`, section 4) shows that
the aligned design tracks the study from sigma = 1.5 mV to 6 mV, while the
pre-alignment design collapsed below 3 mV. At 0.75 mV the 0.33 mV step again
limits I2 (0.57 versus the study's 0.64).

### Closed-loop transistor co-simulation

Fourteen runs of 2048 acquisitions each (28,672 in total; seed 1,
TRAIN_SAMPLES 1024) used the real RTL inside ngspice against the GF180 macro,
seven before and seven after alignment. Each run took about 2.7 hours with
14 runs in parallel.

| Check | Result |
|---|---|
| RTL codes, weights and LFSR states versus the twin's arithmetic, replayed on the circuit's own decisions | 0 mismatches in 28,672 acquisitions |
| Entropy decision predicted from the logged code and disturbance | 99.6-99.9 % (aligned), 97.5-99.7 % (before); every miss within 0.12 code of threshold |
| Coarse decision predicted from the measured state | 100 % (UPDATE=1); 94-95 % (UPDATE=3), misses only for abs(x) < 1.5 mV |
| Return map (twin's open-loop fit applied to the measured state) | 0.55-1.08 mV RMS error |

Held-out model-state Shannon entropy, transistor implementation versus free-running twin
(same noise realization):

| Case | Before: implementation / twin | After: implementation / twin |
|---|---|---|
| nominal I1 | 0.849 / 0.977 | 0.982 / 0.963 |
| nominal I2 | 0.757 / 0.758 | 0.979 / 0.987 |
| nominal I3 | 0.224 / 0.227 | 0.734 / 0.758 |
| slow_memory I2 | 0.871 / 0.889 | 0.928 / 0.921 |
| long_drift I2 | – | 0.844 / 0.855 |
| nominal I2, UPDATE=1 | 0.757 / 0.758 | 0.986 / 0.991 |

These are single-seed runs with half the study's training length, so the
twin matrix above is the statistical comparison. The co-simulation shows that
the twin predicts the transistor implementation step by step. The one large
before-alignment mismatch (nominal I1) is the coarse-DAC sensitivity in
action: after the trajectories diverged, the frozen 1.7 mV integer code
settled on a different value.



### Study figure versus implementation figure

`model/scripts/summarize_implementation.py` produces
`results/model/implementation_summary/implementation_comparison.png`: the
study's `architecture_comparison.png` (stage C, slow_memory, seed 1) drawn for
I0..I3 through the study's own unchanged `plots()` function, with the same
sample count, training length and noise realization. It also writes a paired
overlay (`paired_comparison.png`: A0/A1/A2/A5 dashed, I0/I1/I2/I3 solid), a
table (`report.md`), and the study figure regenerated from the archived study
traces in `model/baseline/validated_runs/C/` as a pipeline check.

Panel conventions: DAC voltage = applied code x volts/code; correction error =
applied - exact real-valued sum(w*f) (the twin's `ideal_q8` column, the study's
`ScResult::ideal`); the resource panel uses the mapped GF180 flip-flop count
(one design for all modes) and the study's accepted-acquisition definition
(training included; the RTL's production rate is half that for I1..I3 and is
in the table).

## Remaining differences (not changed)

- **Throughput.** The implementation runs the 2 ns fixture clock with
  conservative timing registers (512 ns comparisons, 128 ns settle, 200 ns
  preset): 6.6e5 acquisitions/s against the study's assumed 6.25e7/s at a
  250 ps master clock. Faster timing needs analogue settling characterization.
- **Map amplitude.** The fold's peak is 57 mV (UPDATE = 3), not the study's
  0.1 V, and 9% charge sharing with the state-buffer inputs adds a
  (1-share)*x term. Reaching slope 1.8 needs a higher-output-impedance
  integrator (longer channels or cascodes), not a register change.
- **State leakage and memory.** In the noise-free, mismatch-free transistor
  netlist, state leakage into the entropy comparison is about 0.02 codes/V
  (the study assumes 0.01 V/V), and memory of previous decisions is under
  0.15 codes. The study's theta/beta terms are therefore injected as a
  testbench disturbance; real silicon mismatch must be characterized.
- **Noise.** ngspice transients contain no device noise. Every entropy figure
  rests on the study's 3 mV assumption; the required trim step scales with
  the real comparator noise.
- **Stochastic mode 3.** The RTL's digital stochastic replay (closest to A5)
  improved with the finer DAC (scale 64 codes = 21 mV) but remains well below
  mode 2 (nominal 0.754 versus 0.979). The study's recommendation stands:
  use binary correction.
- **Coefficient range.** With 0.33 mV codes, the fast-coefficient bound
  (+/-100 codes) is +/-33 mV. A Monte Carlo comparator offset beyond that would
  saturate w0 and halt. `configs/digital_system.json` sets the trade-off.
- **DAC unit current.** 26.6 nA unit devices are likely in weak inversion;
  their matching needs a mismatch-aware layout review.


## Reproduce

```sh
# model + twin
cmake -S model -B model/build -DCMAKE_BUILD_TYPE=Release && cmake --build model/build -j
ctest --test-dir model/build --output-on-failure
# implementation regressions (unchanged entry points)
python3 scripts/build_digital_system.py --check
python3 scripts/run_digital_tests.py
python3 scripts/synth_digital.py --gf180 && python3 scripts/validate_mapped_digital.py
python3 scripts/validate_digital_system.py --corners typical ff ss fs sf
# calibration -> twin profiles
python3 scripts/characterize_gf180.py && python3 scripts/fit_calibration.py
# twin matrix (study scenarios, 20 seeds)
python3 model/scripts/run_twin_matrix.py --profile model/configs/implementation/gf180_update3.yaml \
    --label aligned --out results/model/twin_aligned
# implementation counterpart of the study's architecture_comparison.png
python3 model/scripts/summarize_implementation.py
# closed-loop co-simulation (about 1.2 s of wall time per iteration per case)
python3 scripts/run_cosim_batch.py cosim/cases/aligned_design.txt --jobs 7
python3 scripts/compare_model_implementation.py
```

The co-simulation builds the d_cosim library with `cosim/build_vlng.sh`
(ngspice's `vlnggen` script fails with Verilator 5.x). Ports on the Verilator
top must be at most 31 bits wide, and logging uses `$display` because
Verilator's `$fopen` table crashes inside the ngspice shim.
