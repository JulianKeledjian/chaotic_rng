# SystemC / SystemC-AMS Implementation and Evaluation Plan
## Binary, multiscale DFE, and stochastic-computing MAC alternatives for the single-latch StrongARM RNG

**Purpose:** hand this document to Codex as the implementation specification for a reproducible mixed-signal study. The objective is to determine which combination of short-tap adaptation, block-average features, stochastic coefficient multiplication, and the MUX-chain SC-DAC offers the best trade-off in correction quality, true physical entropy preservation, latency, hardware area, and power.

**Modeling environment:** assume SystemC and SystemC-AMS are installed. Use discrete-event SystemC for digital controller/bit-accurate logic and SystemC-AMS TDF/LSF for analogue dynamics. Keep a portable reference implementation of the equations so results do not depend on one simulator's scheduling details.

**Do not treat this document's assumed parameters as measured CMOS properties.** All noise statistics, transconductances, DAC parameters, timing, and area estimates must remain explicitly marked as assumptions until calibrated from transistor-level simulations or silicon.

---

## 1. Research questions and hypotheses

### Questions

1. Can multiscale block averages compensate long-memory decision interference better than a short-tap DFE?
2. Can stochastic bitstream multiplication replace fixed-point coefficient multiplications in the slow block-average path with lower logic area or energy, without unacceptable numerical error or latency?
3. Does the pipelined MUX-chain SC-DAC outperform a binary trim DAC, direct LFSR-threshold SNG, or a conventional fixed-point MAC for the target coefficient range and update rate?
4. How sensitive is stochastic multiplication to LFSR period, tap choice, seed, phase alignment, reuse across lanes, and correlation with feature streams?
5. Which combination retains the best *conditional* fresh-noise information at the raw latch output? A stream that looks balanced or has low autocorrelation must not be considered sufficient evidence of entropy.
6. What is the area/latency/power trade-off when the slow path is processed by replaying buffered history versus encoding numerical block averages into stochastic streams?
7. Does an SC-MAC correction hold sufficiently constant during the StrongARM's entropy decision, or does pulse ripple/settling inject new bias or memory?

### Hypotheses to test (not assumptions to bake into results)

- H1: two short taps plus the coarse-decision feature handle fast effects; block averages add value only when meaningful long-memory impairment exists.
- H2: an SC-MAC may reduce multiplier/accumulator logic in a slow correction path, but MUX-chain SNGs, history buffers, accumulation and valid/phase alignment can dominate for a small number of coefficients.
- H3: the best initial target is hybrid: binary fast path, SC slow block-average path.
- H4: selector streams from a deterministic LFSR can be suitable for *arithmetic control* but can create deterministic multiplication errors when correlated with stored features. Their sequences must be modeled as known and checked for cross-correlation/phase sensitivity.
- H5: noise-disabled and correlated-noise tests will expose architectures that merely improve marginal balance but do not retain fresh conditional entropy.

---

## 2. System under test

The system is a clocked chaotic analogue-state generator based on one StrongARM-derived regenerative latch. Its normal and anti-parallel input pairs share differential current summing nodes. Both pairs may be active; relative tail strengths determine the net differential transconductance. Separate differential capacitor banks retain the state while the other bank is updated.

### 2.1 Coarse comparison and physical fold

Let the held differential state be `x[n]` and the coarse comparator decision be `Q[n]`:

```text
Q[n] = 1 if x[n] >= 0, else 0
x[n+1] = Vref - a*abs(x[n])
```

The behavioural pair/current model is:

```text
i_delta = (gA - gB) * f(x)
Cbank * dy/dt = -i_delta - gout*y
f(x) = x                              (linear case)
     = Vlin*tanh(x/Vlin)              (nonlinear sensitivity case)
```

During coarse evaluation, use `(gA,gB)=(gH,gL)`. During the physical fold, swap the strengths according to `Q[n]`, so the differential current has the same intended magnitude/sign after folding. The entropy DFE correction must **not** alter the coarse decision or this physical-state update.

Initial values, inherited from the behavioural prototype (only starting assumptions):

- `Vref = 100 mV`
- `a = 1.8`
- `gH = 220 uS`, `gL = 40 uS`, `gM = 130 uS`
- per-side storage capacitance `Cbank = 200 fF`
- master clock tick `Tclk = 250 ps`
- nominal linear-map integration duration `8*Tclk = 2 ns`
- analogue state range for model assertions: initially `[-120 mV,+120 mV]`

Derive `a` from parameters; do not hard-code the tent-map update in the production model. Include non-linearity, output conductance, leakage, charge injection, kickback, buffer offset/noise, and bank switching as configurable impairments.

### 2.2 Entropy-phase comparator model

The same latch is reset and reused to acquire a separate raw entropy bit `R[n]`. During this phase the pairs are brought near balance and an additive differential trim is applied:

```text
d[n] = theta0
     + theta1*s[n-1] + theta2*s[n-2]
     + thetaQ*c[n]
     + sum_j beta[j]*A[j][n]
     + slow_drift[n] + epsilon*f(x[n])
     - u[n] + eta[n]
R[n] = 1 if d[n] >= 0, else 0
s[n] = 2*R[n]-1
c[n] = 2*Q[n]-1
```

`eta[n]` represents fresh acquisition noise. Its distribution and conditional dependence must be configurable; default cases may use Gaussian innovation, but do not assume Gaussian noise in all experiments. Support noise-off, iid Gaussian, AR(1)-correlated Gaussian, non-Gaussian impulsive noise, and slow drift.

Use explicit StrongARM reset/evaluate/resolve/capture sequencing, dual-rail validity, finite resolve time, and a separate static decision register. An unresolved comparison must fault; never silently repeat the prior result, retry until a preferred result appears, or discard unresolved samples without accounting for selection.

### 2.3 Existing binary adaptive correction

The reference short-feature vector is:

```text
phi_fast[n] = [1, s[n-1], s[n-2], c[n]]
```

The existing short-path correction is:

```text
u_fast[n] = w0 + w1*s[n-1] + w2*s[n-2] + wQ*c[n]
```

Since `s` and `c` are bipolar +/-1, multiplying by an individual feature is a conditional sign change; it does not require a general multiplier. Preserve full programmability and observability: coefficients readable/writable through a debug/config interface, adaptation enable, coefficient freeze, step/rate control, tap count configuration where implemented, coefficient saturation indication, trim command/actual value telemetry, counters, and phase/state visibility.

### 2.4 Multiscale block-average feature bank

Use signed bipolar history samples `s` and disjoint lag bands:

| Feature | Lag indices | Length |
|---|---:|---:|
| `A1` | 3..6 | 4 |
| `A2` | 7..14 | 8 |
| `A3` | 15..30 | 16 |
| `A4` | 31..62 | 32 |

```text
A[j][n] = (1/M[j]) * sum(s[n-k] for k in block_j)
```

The binary multiscale correction is:

```text
u_slow[n] = sum_j v[j] * A[j][n]
u[n] = u_fast[n] + u_slow[n]
```

Reference rolling-sum update for a contiguous window:

```text
S[n+1] = S[n] + entering_bipolar_bit - leaving_bipolar_bit
A[n] = S[n]/M
```

For the specified disjoint lag bands, implement and unit-test the correct entering/leaving indices. Do not accidentally implement cumulative counters instead of rolling window sums. Sum widths must be signed and sufficient for `[-M,+M]`; 4/8/16/32-sample sums need signed widths sufficient to represent endpoints (conservatively 4, 5, 6, 7 bits respectively). Keep normalized averages or unnormalized sums explicitly distinguished in coefficient scaling.

---

## 3. Architectures to compare

Build each variant on one shared source model, same initial conditions, same physical-noise samples per paired experiment, same controller timing unless latency is part of the factor being tested, and same training/test split.

### A0 — Physical source only (no trim)

Baseline used to establish the amount and type of decision memory in each impairment scenario.

### A1 — Existing short DFE

Four features `[1,s[n-1],s[n-2],c[n]]`; binary fixed-point correction; fully adaptive coefficients.

### A2 — Binary multiscale DFE

A1 plus block averages A1..A4 and four fully adaptive block-average coefficients. This is the best non-SC reference for SC implementation comparison.

### A3 — Binary fast path + SC slow path (primary candidate)

Keep `u_fast` binary. Replace each `v[j]*A[j]` multiplication with SC coefficient multiplication and accumulation. Only the slow block-average path is stochastic.

### A4 — Full SC correction (upper-bound/exploratory)

Represent all products, including fast features, with stochastic streams. This is likely a poor area/latency candidate because bipolar fast taps are essentially coefficient sign-selects already, but include it as a measured reference.

### A5 — SC coefficient with replayed block history (preferred first SC realization)

For block j of M[j] stored bipolar bits, replay those bits as the data stream. Generate a coefficient stream `Cj[t]`, multiply bitwise, and integrate/popcount the `M[j]` signed products:

```text
Pj[t] = Cj[t] * s_history[t]                 (bipolar product)
Ahat_product[j] = (1/M[j]) * sum_t Pj[t]
```

Here `Cj[t]` is bipolar `{-1,+1}` with ideal mean `alpha_j = v[j]/Vscale_j`. Then `E[Cj*s]=alpha_j*E[s]` only if the coefficient stream and data feature are uncorrelated/independent under the model. For a fixed deterministic LFSR stream and fixed history, measure the actual finite-block product error directly; do not simply assume independence.

For Boolean encodings, bipolar multiplication is XNOR for equal bit polarity conventions, while unipolar multiplication uses AND. Document encoding at every port and test truth tables exhaustively.

### A6 — SC coefficient times encoded average (converter overhead study)

Convert numeric `A[j]` into a stochastic data stream and multiply by coefficient stream. Include the required extra SNG/encoding logic, selector demand, latency and correlation. This is algebraically clean but may lose the area benefit due to needing a second stochastic representation.

### A7 — Direct LFSR-threshold coefficient SNG

Convert coefficient code to a threshold and compare an LFSR state against it. This is the control case for the pipelined MUX-chain SNG. It need not be a production preference; it offers a reference for coefficient quantization, area, sequence period, and correlation.

### A8 — Pipelined MUX-chain SC-DAC

Implement the discussed MUX-chain coefficient encoding with a parameterized number of stages. For the ideal model, each stage obeys:

```text
Y_i[t] = b_i,       if U_i[t] = 1
       = Y_(i-1)[t], if U_i[t] = 0
p_i = (b_i + p_(i-1))/2                    (only if selector assumptions hold)
```

Test deterministic LFSR selector streams. Do not assume all stages are independent simply because different LFSR taps are used. Measure the empirical probability of every supported coefficient code and the joint/cross-correlation between selector streams, products, feature streams, and raw entropy decisions. Model pipeline registers and sample alignment exactly; test an impulse/tag through every stage to detect off-by-one latency.

Use coefficient MUX-chain SNG streams solely as arithmetic control unless the experiment explicitly intends to consume physical source samples as selectors. No stochastic control or LFSR output receives an entropy credit.

### A9 — Shared versus independent deterministic selector generators

For A3/A5/A6/A8, compare:

1. one shared LFSR sequence for all product lanes;
2. one LFSR per lane with distinct documented polynomial/seed/phase;
3. one LFSR time-multiplexed across lanes;
4. MUX-chain selector generation;
5. threshold SNG;
6. deliberately same-phase and deliberately phase-offset streams.

The different LFSRs remain deterministic and are not claimed to be statistically independent. Compare joint patterns and arithmetic error. Keep seeds/polynomials public to the test harness so deterministic replay is possible.

---

## 4. Stochastic arithmetic equations and guardrails

Use bipolar representation for filter multiplication unless a measured hardware advantage favors unipolar:

```text
x_bipolar in {-1,+1}
C_bipolar in {-1,+1}
product = x_bipolar * C_bipolar
```

For coefficient `v[j]`, select explicit scale `Vscale[j]` such that `alpha[j]=v[j]/Vscale[j]` lies in [-1,1]. The SC-DAC/current scaling must map the estimated mean back to physical trim units. Track coefficient quantization and finite-window multiplication error separately.

For each term and sum, log:

- ideal product `v[j]*A[j]`;
- measured finite-bitstream product;
- absolute and RMS estimation error;
- error versus LFSR phase and history block;
- peak/mean differential trim current;
- residual ripple at comparator sample time;
- settling time and latency.

**Correlation guardrail:**

```text
E[C*D] = E[C]E[D]
```

is valid only if the relevant independence/uncorrelatedness condition holds. For deterministic selector streams, compute the actual joint product; never infer accuracy from the coefficient stream's marginal probability alone. Shared selectors can induce coherent errors across several MAC lanes.

**Entropy guardrail:** LFSR selectors and SC coefficient streams are deterministic given their states/seeds. They may change the analog operating point and the observed raw entropy, but they do not create new physical entropy. When assessing raw entropy, condition on the deterministic selector state/phase and the available system state. If physical entropy samples are reused as SC selectors, model their joint dependency and don't double-count them as both independent selector randomness and independent output entropy.

---

## 5. SystemC / SystemC-AMS software architecture

Use IEEE 1666-compatible SystemC plus SystemC-AMS (TDF/LSF where appropriate). Keep the discrete/continuous interface explicit. Accellera lists IEEE 1666-2023 for SystemC and IEEE 1666.1-2016 for SystemC AMS; its downloads page lists SystemC 3.0.2 and SystemC AMS 2.3.4 releases. Confirm the installed simulator version and examples before selecting APIs: https://systemc.org/resources/standards/ and https://www.accellera.org/downloads/standards/systemc.

Suggested source tree:

```text
project/
  CMakeLists.txt
  README.md
  configs/
    nominal.yaml
    slow_memory.yaml
    correlated_noise.yaml
    noise_off.yaml
    sc_area_sweep.yaml
  include/
    model_config.h
    rng_noise.h
    entropy_metrics.h
  src/
    digital/
      controller.cpp
      strongarm_receiver.cpp
      history_bank.cpp
      rolling_average_bank.cpp
      dfe_binary.cpp
      dfe_sc.cpp
      mux_chain_sng.cpp
      lfsr_sng.cpp
      sc_multiplier.cpp
      sc_accumulator.cpp
      calibration.cpp
      raw_health.cpp
    analog/
      strongarm_macro_ams.cpp
      differential_pair.cpp
      storage_bank.cpp
      pair_current_router.cpp
      trim_dac_binary.cpp
      trim_dac_sc_ams.cpp
      common_mode_loop.cpp
    integration/
      rng_top.cpp
      result_logger.cpp
  tests/
    unit/
    protocol/
    regression/
    stress/
  scripts/
    run_matrix.py
    summarize_results.py
  results/
```

### Digital components (SystemC DE)

- phase sequencer and valid/error protocol;
- coarse and raw dual-rail capture, synchronizer and freshness check;
- history shift register;
- rolling block sums;
- binary adaptive DFE;
- LFSR and MUX-chain SNG;
- SC bit multiplier (XNOR/AND according to encoding);
- popcount/integrator or current accumulation control;
- coefficient learning, fixed-point saturation, read/write register interface;
- health monitors, production-valid gate, debug telemetry.

### Analog components (SystemC-AMS)

- held differential state and two ping-pong storage banks;
- normal and anti-parallel pair transconductance models, including `tanh` nonlinearity and independent mismatch;
- StrongARM macro: precharge, seed gain, exponential regeneration, resolution deadline, output rail state, reset memory, offset and noise;
- pair tail-bias dynamics and current router;
- charge injection, Cgd/Cgs feedthrough and kickback abstractions;
- common-mode behavior and output resistance;
- binary current DAC and SC current-steering DAC;
- first-order DAC/current-filter response;
- follower or passive gate-hold alternative;
- noise source module with configurable distributions/covariances and reproducible streams.

Use SystemC-AMS TDF for fixed-step analog/state equations and appropriate LSF models for continuous signal-flow elements where supported. Cross the DE/AMS boundary using documented interfaces and explicit rate/time-step relationships. Do not rely on unspecified delta-cycle ordering to represent comparator capture. Add explicit synchronization/handshake events.

### Model fidelity tiers

- **Tier 0, algebraic:** exact equations, quick architecture screening.
- **Tier 1, sampled mixed signal:** finite DAC settle, storage dynamics, pair nonlinearity, latch resolve deadline, quantization and kickback model.
- **Tier 2, calibrated macro-model:** fit analog parameters to SPICE/PDK transient/noise results.
- **Tier 3, transistor-level co-simulation:** validate a shortlisted design only; not required for every design matrix point.

Each result must state its tier.

---

## 6. Noise and state models

Provide independent, explicitly seeded noise channels; do not share a single global PRNG stream among components unless the sharing itself is under test.

1. `noise_off`: deterministic replay test.
2. iid Gaussian sensing noise.
3. AR(1) noise: `eta[n]=rho*eta[n-1]+sqrt(1-rho^2)*sigma*z[n]`, sweep `rho`.
4. non-Gaussian impulse/mixture noise with same RMS as the Gaussian control.
5. 1/f-like or multi-pole slow drift approximation (separate drift and fresh innovation).
6. shared/common-mode and independent differential noise components.
7. separate noise contributions for StrongARM input pair A/B, regeneration nodes, buffer, DAC current, and storage-switch injection where the model tier supports it.

For entropy calculations with correlated noise, condition on previous noise state when assessing fresh innovation. Do not use unconditional noise RMS as if it were independent innovation sigma.

The model should support a switch for whether ADC/latch internal states are observable to the entropy assessor. Report at least:

- output-only empirical metrics;
- finite-bit-history conditional metrics;
- metrics conditioned on `Q`, known LFSR phase, coefficient state, and commanded trim;
- model-state-conditioned entropy from the known pre-decision drive and conditional innovation law;
- conservative assumed-model lower bound only if all uniform bounds are explicitly checked.

These quantities are different and must not be conflated.

---

## 7. Digital implementation and PPA accounting

Preserve programmability/observability. Include read/write access to:

- coefficient bank and coefficient precision;
- per-feature enable and tap/block configuration;
- each coefficient learning rate/step and saturation status;
- LFSR polynomial/seed/phase and SNG mode;
- SC stream length / accumulation window;
- binary/SC blend per term;
- DAC range, unit scale and measured/commanded trim;
- adaptation enable, freeze, calibration start/restart;
- health thresholds and status;
- controller phase, coarse bit, raw bit, pending/capture/resolve status;
- debug counters for stream period, correlation estimate, overflow/clip and timing fault.

Never remove debug logic from the functional reference. PPA can use a build-time `DEBUG_ENABLE=0` comparison, but the fully observable configuration remains an explicit supported mode.

For synthesis, record both reference-width and optimized-width RTL. Keep arithmetic signedness explicit. Use saturation, not wraparound. Do not accept a smaller implementation unless bit-accurate golden-model comparison passes over the complete supported code range and randomized long runs.

Area accounting should include selector generators and state, not just the XNOR gates. Report separately:

- logic gate/cell area;
- flip-flops and registers;
- history storage;
- LFSR state;
- coefficient registers;
- MUX-chain stages/pipeline registers;
- SC counters/accumulators;
- binary MAC arithmetic;
- DAC switch cells and unit currents (analog area proxy);
- buffer/common-mode/DAC analog area proxy;
- latency and throughput;
- estimated dynamic switching activity and energy under stated capacitance assumptions.

If no synthesis tool is available, report logic-operation and state-bit counts as estimates; do not call them mapped area.

---

## 8. Experimental matrix

Run a staged matrix; do not immediately run the full Cartesian product.

### Stage A: validate reference behavior

- A0/A1/A2 binary models;
- linear pair model and nonlinear `tanh` model;
- ideal analog and Tier 1 analog;
- noise-off, iid Gaussian, AR(1), drift, impulse noise.

### Stage B: stochastic arithmetic accuracy

Compare A2 with A3/A4/A5/A6/A7/A8, first with fixed learned coefficients and stored feature history. Test:

- bitstream lengths 16, 32, 64, 128, 256, 512, 1024, 4096;
- MUX-chain stage count 4, 6, 8, 10 (quantization/range/overhead trade-off);
- selector source: LFSR-threshold, MUX chain, shared LFSR, separate LFSRs, phase offsets;
- one lane vs parallel lanes vs a single time-multiplexed lane;
- fixed phase vs changing/rotated phase;
- balanced and deliberately correlated selector/features;
- coefficient boundary values -1, -0.5, -1/2^N, 0, +1/2^N, +0.5, +1;
- step changes in coefficients mid-window (expected settling/latency test).

For every point compare stochastic product against exact fixed-point product using same sample history and coefficient. Measure mean, RMS, max error, error spectrum, cross-lane covariance, and computation throughput.

### Stage C: adaptation benefit

Compare short binary, binary multiscale, hybrid SC multiscale, and full SC with:

- nominal memory;
- memory dominated by first/second delay taps;
- memory dominated by block-average terms;
- long slow drift;
- coefficient/analogue gain variation;
- AR(0.5), AR(0.9), AR(0.99) noise;
- paired same-noise runs;
- retraining and frozen-coefficient tests;
- wrong phase/one-cycle misalignment fault.

Keep training samples separate from held-out data. Also run multi-seed replicates and report intervals across seeds; do not treat overlapping words as independent trials.

### Stage D: failure and adversarial controls

Mandatory:

- physical noise disabled;
- fresh-noise variance reduced by factors of 2, 10, 100;
- identical replay with different unrelated simulator PRNG seeds;
- wrong LFSR polynomial/seed, all-zero lockup prevention and maximal-period test;
- short LFSR period;
- same LFSR stream shared by all SC product lanes;
- selector sequence phase locked to source history;
- selector stream reused from raw entropy samples;
- SNG selector dropped/stalled/repeated;
- MUX pipeline misalignment;
- analog DAC not settled by sampling;
- DAC saturation, coefficient saturation and overflow;
- output-stage stuck-at-one/zero;
- pair mismatch, imbalance and excessive saturation;
- StrongARM resolve timeout, invalid dual rail, stale output;
- state-bank leakage/kickback causes coarse decision and integration state mismatch.

The noise-off system must be identified as deterministic from model state. Do not declare it healthy based solely on marginal Shannon entropy, balance, runs, or low autocorrelation.

### Stage E: sensitivity and model calibration

Use parameter sweeps or DoE over:

- pair `gH/gL/gM`, nonlinearity scale `Vlin`, mismatch and offsets;
- storage C, output conductance, leakage and switching charge;
- buffer gain/offset/noise versus passive sample/hold;
- binary-DAC vs SC-DAC settling and ripple;
- SC bitstream length, accumulation window and coefficient rate;
- SC-DAC unit current, load capacitance, filter pole and sample phase;
- clock period and StrongARM resolve limit.

If transistor-level SPICE data is supplied later, fit Tier-2 macromodel parameters to those traces, keeping fitting and validation traces separate.

---

## 9. Metrics and how to interpret them

### 9.1 Adaptive correction quality

- MSE and maximum error of `u_SC - u_binary_reference`;
- error spectrum / in-band ripple at the instant of StrongARM sampling;
- coefficient convergence time and residual coefficient error;
- output trim settling and dynamic range;
- saturation rate;
- sensitivity to coefficient updates, LFSR phase and bitstream length;
- autocorrelation of residual decision error and correlation with `Q`, history averages, selector state and DAC ripple.

### 9.2 Entropy/statistics

Report separately:

1. marginal Shannon entropy `H(R[n])`;
2. empirical conditional Shannon entropy given previous `k` bits (e.g. k=1,2,4,8,16 where sample count supports it);
3. block entropy per bit for several fixed block lengths;
4. `H(R[n] | previous raw history, Q[n], LFSR state/phase, trim command)` from empirical contexts where data allows;
5. model-state-conditioned entropy based on the simulated pre-decision drive and fresh conditional innovation law;
6. a conservative uniform probability/min-entropy bound only when the assumed distribution, bounded drive and deadline-selection conditions hold;
7. raw bias, ACF, cross-correlation with selector streams, spectrum, runs, repeated sequence length and fault detection latency.

Plug-in Shannon estimates are finite-sample estimates, **not lower bounds**. Block words overlap in sliding-window estimates; do not claim IID confidence intervals for them. Output-only metrics may be high when state-conditioned entropy is zero. LFSR state and phase are deterministic side information in this evaluation.

For a cryptographic RNG objective, do not convert Shannon entropy or visual randomness directly into credited entropy. Use the physical-source model, raw health tests and entropy-assessment methods appropriate to NIST SP 800-90B and the intended construction. NIST SP 800-90B defines entropy-source design and validation requirements: https://csrc.nist.gov/pubs/sp/800/90/b/final.

### 9.3 Analogical/physical metrics

- coarse return map `x[n+1]` versus `x[n]` and residual from `Vref-a*abs(x)`;
- physical range/escape rate (never silently clip state to keep it bounded);
- Lyapunov-like exponent only for deterministic runs where its interpretation is justified;
- map branch errors when captured `Q` disagrees with the sign of the state used for integration;
- per-phase settling, kickback, common mode, current compliance and capacitor charge loss;
- analogue trim mean and ripple during the decision aperture;
- estimated power/energy per accepted raw acquisition.

Do not use “chaotic” as synonym for “entropic.” Run separate deterministic/noise-off and physical-noise-enabled tests.

---

## 10. SC-DAC and SNG implementation details to test

### 10.1 MUX-chain coefficient generator

Implement a parameterized chain with explicit constants `b[i]`, selector inputs `U[i][t]`, pipeline registers, and valid/tag propagation. Define coefficient format, scale, signed mapping and end-of-block semantics. Verify exact output against a pure C++ bit-accurate golden model for every coefficient code for small stage counts, and by exhaustive/Monte-Carlo tests for larger counts.

The nominal recurrence `p_i=(b_i+p_(i-1))/2` applies only under the required selector probability and independence assumptions. For deterministic LFSRs, measure the actual sequence probability for every phase/code and compute finite-window error. Document the LFSR polynomial, seed, period and output phase.

### 10.2 SC multiply

Provide explicit modules:

- bipolar XNOR multiplier;
- unipolar AND multiplier;
- coefficient-stream producer;
- data-stream input (raw history replay or encoded `A[j]`);
- signed product accumulator/current steering;
- block valid/ready handshake;
- output mean/scale reconstruction.

For each product, the reference is the binary product computed with exactly the same coefficient and underlying data samples. Report error caused by finite duration separately from coefficient quantization and analogue DAC error.

### 10.3 SC analog summation

Two configurations:

- digital count/popcount then binary DAC: isolates stochastic arithmetic from analog ripple;
- direct current-steering sum into the analog integration/filter: measures potential DAC-area/power advantage and actual settling ripple.

Do not compare the direct current sum against an ideal value without modeling device mismatch, load, unit current, current compliance, output resistance and filtering.

### 10.4 Resource sharing and schedule

Compare parallel product lanes with one time-multiplexed lane. Time-multiplexing can reduce combinational area, but increases correction latency and requires buffering feature histories and coefficients. The raw entropy acquisition should continue only if the held correction is valid and settled; otherwise insert wait/guard slots or lower throughput. Report accepted raw bits/s, not just master clock rate.

---

## 11. Test requirements / pass conditions

### Unit tests

- bipolar/unipolar coding truth tables;
- block average and rolling-sum correctness at all all-zero/all-one bipolar extremes;
- signed scaling and saturation boundaries;
- MUX-chain probability for deterministic selector traces;
- LFSR period for configured nonzero seeds;
- pipeline tag/latency alignment;
- coefficient update uses features captured for that decision, not shifted-new history;
- SC product against binary golden model for all tiny exhaustive cases;
- SC accumulation scale and sign;
- no arithmetic wraparound.

### Protocol tests

- coarse `Q` is captured before reset;
- correction is prepared before acquisition and does not change during the StrongARM decision aperture;
- history shifts only on accepted raw acquisitions;
- adaptation updates only during requested calibration and can be frozen/read/written;
- no cross-connection between entropy trim and chaotic state update;
- storage banks swap only after all routes are disconnected;
- analog selector chain and SC-DAC `valid` tags remain aligned;
- unresolved latch, invalid rails, stuck code, overrange, stale result, and health fault block production-valid.

### Regression and acceptance

- A0/A1/A2 results match the existing reference equations within declared numeric tolerances.
- Deterministic noise-off run repeats bit-for-bit for identical initial state and controls; changing an unrelated PRNG stream does not change the output.
- The SC correction's RMS error versus binary correction decreases as stream length increases for controlled independent reference selectors. For LFSR selectors, show phase/seed distribution and any deterministic worst-case rather than claiming monotonic convergence for every phase.
- No SC architecture is accepted solely because marginal Shannon entropy improves.
- Hybrid SC must improve a declared PPA objective (area, energy or throughput) while remaining within predeclared correction-error, latency and conditional-entropy degradation limits versus A2.
- The block-average method is retained only if it improves held-out metrics on measured/justified slow-memory scenarios enough to justify its registers/counters.
- Results must include all seed lists, parameter files, versions, and raw output traces.

Use at least 5 deterministic seeds for development sweeps and at least 20 for final architectural comparisons unless run cost clearly precludes that; report each seed result and aggregate spread. For entropy estimation, choose block sizes relative to the available sample count and report estimator bias/limitations.

---

## 12. Required deliverables from Codex

1. CMake project that builds with the installed SystemC and SystemC-AMS versions; document include/library environment variables.
2. Executable for each architecture variant and a single command to run the full staged experiment matrix.
3. A shared deterministic noise/test-vector framework with component-specific random streams and complete seed logging.
4. C++ reference models for each digital arithmetic unit and tests for all supported encodings.
5. SystemC DE digital modules and SystemC-AMS analog modules with explicit interfaces, units and sampling conventions.
6. Machine-readable CSV/JSON results for each run, with configuration hash, seed, variant, model tier and git revision.
7. Plots: return map; analogue transient and DAC ripple; coefficient convergence; correction error histogram/PSD; raw bit histogram; ACF; marginal/conditional Shannon entropy; block entropy; conditional entropy vs LFSR phase/bitstream length; physical-noise-off controls; estimated area/energy/throughput comparison.
8. Unit, protocol, regression and fault tests with a summary report.
9. A recommendation that identifies the Pareto-optimal configuration and explains cases where binary DFE beats stochastic processing.
10. A clear limitations section: behavioural simulation does not equal silicon entropy validation or foundry signoff.

### Suggested single entry point

```text
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DSYSTEMC_HOME=<path> -DSYSTEMC_AMS_HOME=<path>
cmake --build build -j
ctest --test-dir build --output-on-failure
./build/rng_experiments --config configs/nominal.yaml --matrix default
python3 scripts/summarize_results.py results/ --out results/summary
```

Adjust flags to the actual installed SystemC-AMS package; don't hard-code an API or library layout before inspecting the local installation. The Accellera SystemC-AMS user's guide provides the TDF/LSF and DE/AMS interface model: https://www.accellera.org/images/downloads/standards/systemc/Accellera_SystemC_AMS_Users_Guide_January_2020.pdf.

---

## 13. Recommended staged decision process

1. **Establish truth:** validate A0/A1/A2 and noise-off failure behavior in SystemC/AMS.
2. **Measure the arithmetic problem:** freeze trained coefficients/history and compare binary products with SC products offline. This isolates SC arithmetic from feedback stability.
3. **Validate SNG:** measure MUX-chain coefficient accuracy, LFSR phase dependence, cross-lane correlations and period before integrating feedback.
4. **Close the analogue loop:** include current DAC ripple/settling and ensure correction is constant over the latch's decision aperture.
5. **Enable adaptation:** verify coefficient convergence and freeze behavior for binary and hybrid versions.
6. **Compare PPA:** account for SNG state, history storage, accumulators, pipeline registers, DAC devices, and added latency—not only XNOR count.
7. **Stress failures:** noise off, correlated noise, deterministic selector/source phase lock, time-out, and analogue saturation.
8. **Choose Pareto point:** recommend stochastic processing only when it provides measured area/power or other system benefit at acceptable correction error, throughput and entropy robustness.

The expected first candidate is **binary fast DFE + multiscale block features + SC multiplication only on the slow terms**, with an option to fall back to binary correction. This is a hypothesis to evaluate, not a predetermined winner.

---

## 14. References

- Accellera, *SystemC standards and implementations* (IEEE 1666-2023 and SystemC AMS IEEE 1666.1-2016; release information): https://systemc.org/resources/standards/
- Accellera, *Download SystemC / SystemC AMS* (available versions and reference implementations): https://www.accellera.org/downloads/standards/systemc
- Accellera, *SystemC AMS User's Guide* (TDF, LSF and DE/AMS communication): https://www.accellera.org/images/downloads/standards/systemc/Accellera_SystemC_AMS_Users_Guide_January_2020.pdf
- NIST SP 800-90B, *Recommendation for the Entropy Sources Used for Random Bit Generation*: https://csrc.nist.gov/pubs/sp/800/90/b/final

The references define modeling and entropy-assessment context; they do not validate the proposed circuit. Physical parameter bounds, independence assumptions, conditional entropy, and actual PPA must be established by these experiments and later transistor-level/silicon evidence.
