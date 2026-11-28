# Verification plan for V4 and V5

## 0. Test philosophy

Implemented generic-model fixtures and their current coverage are recorded in
`IMPLEMENTATION_STATUS.md`. Run `./scripts/run_ngspice_tests.sh` for numerical
gates and machine-readable evidence. A passing functional report does not imply
that every performance pass condition below has been met.

Every conclusion must be classified as one of:

1. functional correctness;
2. analogue robustness;
3. deterministic processing quality;
4. physical entropy evidence.

Passing statistical tests is not evidence that the physical noise source is healthy. Always include noise-disabled deterministic replay tests.

## 1. Netlist and schematic integrity

### Tests

- Run `python3 scripts/check_spice.py`.
- Rebuild every hierarchy in xschem and compare generated pin order to the SPICE declarations.
- Verify all complements and active-low controls.
- Run ngspice operating-point and transient parse checks.

### Pass conditions

- No undefined subcircuits or pin-count mismatches.
- No floating bulk/well terminals.
- No direct overlap between latch and integration drain destinations.
- V5 reset, accumulation and hold controls satisfy non-overlap assertions.

## 2. Bias and reference generation

### Tests

- Startup from zero initial conditions.
- Supply ramp and abrupt supply step.
- PVT sweeps.
- Monte Carlo resistor/device mismatch.
- Output impedance and reference noise.

### Measurements

- BN, BP, BT, BSCN, BSCP.
- VRP, VCM, VRN and VRP-VRN.
- Startup time and failed-start probability.

### Initial gate

All biases must settle to valid device compliance points without relying on arbitrary initial conditions. Replace the resistor-started references if robust startup cannot be demonstrated.

## 3. StrongARM and anti-parallel input stage

### Modes

- Pair A high / pair B low.
- Pair A low / pair B high.
- Pair A mid / pair B mid.
- Each pair independently disabled.

### Tests

- Differential DC/transient current transfer versus H+-H-.
- Common-mode sweep.
- L/M/H tail-code sweep.
- Input-pair linearity with and without degeneration.
- Decision time versus input magnitude.
- Input-referred offset and mismatch.
- Transient noise and metastability.
- Dynamic-node kickback into H+/H-.

### Required plots

- `i(D+)-i(D-)` versus differential input for every pair mode.
- Effective gm and nonlinearity error.
- Comparator decision probability versus controlled input imbalance.
- Resolution-time distribution.

### Pass conditions

- Swapping H/L pair strengths reverses the differential transfer.
- Mid/mid mode cancels deterministic signal sufficiently for the entropy budget.
- The operating state range remains within the characterized linear region.

## 4. State banks and isolation

### Tests

- Hold droop across the complete iteration.
- Preset accuracy.
- Read/write transmission-gate charge injection.
- Bank swap and break-before-make timing.
- Direct gate drive versus active buffer versus passive sampled replica.
- StrongARM and integration kickback.

### Pass conditions

- Stored-state error does not cause the captured coarse sign and the later integration input sign to disagree.
- State disturbance remains within the return-map error budget across mismatch/PVT.

## 5. Physical fold and CMFB

### Tests

- Positive and negative initial states of equal magnitude.
- State sweep over the complete valid interval.
- Update-duration and tail-current sweep.
- CMFB operating point, loop gain and transient recovery.
- Destination common-mode and differential compliance.

### Measurements

Fit

```text
x_next = Vref - a_eff*abs(x) + error(x)
```

Measure:

- `a_eff`;
- branch mismatch;
- maximum and RMS return-map residual;
- common-mode variation;
- invariant interval and escape rate.

### Pass conditions

- Positive and negative branches match within the allocated map-error budget.
- Local slope magnitude remains greater than one over the intended chaotic region.
- CMFB remains stable with adequate phase/gain margin.

## 6. V4 binary trim DAC

### Tests

- All codes c=-200...200.
- Static differential current and common-mode current.
- DNL/INL, monotonicity and endpoint range.
- Code-transition glitch charge.
- Settling into LP/LN loading.
- Mismatch Monte Carlo and PVT.

### Ideal relation

```text
I(LP)-I(LN) = -2*c*Iunit
I(LP)+I(LN) = 512*Iunit
```

### Pass conditions

- Monotonic over the permitted code range.
- Settling error and common-mode disturbance remain within the entropy-decision residual budget.

## 7. V5 stochastic lanes and accumulator

### Tests

- Each lane individually with constant +1 and -1 products.
- Known-density deterministic product sequences.
- All four lanes in combinations whose expected sum is zero and nonzero.
- LFSR polynomial, phase, period and stream-sharing sweeps.
- Accumulation-window length sweep.
- Source/sink current mismatch.
- A+/A- reset accuracy and leakage.
- Accumulator saturation and compliance.

### Measurements

- Mean accumulated differential voltage versus exact finite-window product sum.
- Variance and deterministic ripple.
- Error versus stream correlation and LFSR phase.
- Energy per stochastic multiply-accumulate window.

### Pass conditions

- Error is predictable and bounded for every allowed coefficient/feature combination.
- No hidden phase combination produces a large systematic product bias.
- The selected accumulation window fits inside throughput requirements.

## 8. V5 held transconductor

### Tests

- Differential transfer from A+-A- to LP/LN current.
- Common-mode current cancellation.
- Enable/disable charge injection.
- Gain linearity, offset, noise and PVT.
- Interaction with the V4 binary DAC.

### Pass conditions

- Binary fast and stochastic slow corrections sum with the expected polarity.
- The held correction remains sufficiently constant throughout StrongARM sensing.
- `E_A` and `E_H` never overlap, including clock skew.

## 9. Mixed-signal closed-loop simulation

Use SystemC/SystemC-AMS to run the RTL controller, adaptive coefficients, LFSR/SNG and analogue macro-model together.

Compare:

- V4 all-binary filter;
- V5 hybrid fast-binary/slow-stochastic filter;
- V5 digital-popcount stochastic reference using the V4 DAC;
- optional full stochastic filter.

Sweep:

- history partition and block lengths;
- coefficient word width;
- LFSR width/polynomial/phase;
- stochastic window length;
- physical noise magnitude/correlation;
- memory coefficients and slow drift;
- DAC and held-gm settling;
- PVT/mismatch macro-parameters.

## 10. Entropy and failure tests

For raw and corrected streams, plot:

- marginal Shannon entropy;
- conditional Shannon entropy versus history depth;
- block Shannon entropy per sample;
- model-state-conditioned Shannon entropy;
- conditional min-entropy bound under the physical noise model;
- autocorrelation and cross-correlation with LFSR phase;
- restart and deterministic replay behaviour.

Mandatory fault cases:

- physical noise disabled;
- strongly correlated physical noise;
- LFSR reset to the same phase every acquisition;
- frozen/stuck stochastic product stream;
- binary DAC or SC lane stuck;
- coefficient saturation;
- CMFB failure;
- unresolved comparator decision;
- state-bank leakage or charge-sharing fault.

A high marginal entropy in a noise-disabled run is a failure indication, not a success.

## 11. Synthesis comparison

Synthesize V4 and each V5 filter variant with identical library, voltage and timing constraints.

Report:

- sequential and combinational area;
- coefficient/history/register bits;
- SNG/MUX-chain area;
- critical paths;
- clock gating and dynamic power;
- observability/programming overhead;
- throughput per accepted raw bit.

Retain full adaptive coefficients and debug/programming access in every compared implementation.

## 12. Layout, extraction and sign-off

### KLayout tasks

- Common-centroid/interdigitated input pairs and DAC units.
- Symmetric routing for OP/ON, LP/LN, D+/D-, H+/H- and A+/A-.
- Shield dynamic nodes and trim/current buses.
- Separate noisy digital/LFSR routing from the StrongARM input and accumulator.
- Guard rings and well isolation.
- Matched state/accumulator capacitors.
- Dummy units at current-array edges.

### Post-layout tests

Repeat sections 2-10 using extracted RC and device parasitics. Compare schematic and extracted results with automated tolerances.
