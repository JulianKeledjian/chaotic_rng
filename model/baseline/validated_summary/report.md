# Evaluation report

3780 mixed-signal runs. Parameters and PPA are uncalibrated assumptions.

Predeclared SC acceptance: RMS correction <= 0.001 V, model-state entropy degradation <= 0.05 bits, throughput >= 0.5 times A2, and an improvement in a declared PPA proxy. No mapped silicon area or physical entropy credit is reported. These recommendations apply to the implemented controller and selector/encoder schedules.

| Scenario | Architecture | Seeds | Model-state Shannon | RMS trim error (mV) | Fault fraction | State bits | Bits/s |
|---|---|---:|---:|---:|---:|---:|---:|
| fast_memory | A0 | 20 | 0.5278 | 0.000 | 0.050 | 128 | 5.99e+07 |
| fast_memory | A1 | 20 | 0.9801 | 0.001 | 0.000 | 255 | 6.25e+07 |
| fast_memory | A2 | 20 | 0.9746 | 0.002 | 0.000 | 341 | 6.25e+07 |
| fast_memory | A3 | 20 | 0.3915 | 16.308 | 0.000 | 441 | 2.08e+07 |
| fast_memory | A4 | 20 | 0.3557 | 16.744 | 0.000 | 541 | 2.08e+07 |
| fast_memory | A5 | 20 | 0.2179 | 13.695 | 0.000 | 441 | 4.17e+07 |
| fast_memory | A6 | 20 | 0.3915 | 16.308 | 0.000 | 441 | 2.08e+07 |
| fast_memory | A7 | 20 | 0.3915 | 16.308 | 0.000 | 441 | 2.08e+07 |
| fast_memory | A8 | 20 | 0.6546 | 3.518 | 0.000 | 473 | 2.01e+07 |
| fast_memory | A9 | 20 | 0.4019 | 15.096 | 0.000 | 393 | 2.08e+07 |
| fast_memory_frozen | A1 | 20 | 0.9801 | 0.001 | 0.000 | 255 | 6.25e+07 |
| fast_memory_frozen | A2 | 20 | 0.9746 | 0.002 | 0.000 | 341 | 6.25e+07 |
| fast_memory_frozen | A3 | 20 | 0.3931 | 16.730 | 0.000 | 441 | 2.08e+07 |
| fast_memory_frozen | A4 | 20 | 0.3545 | 17.032 | 0.000 | 541 | 2.08e+07 |
| long_drift | A0 | 20 | 0.5530 | 0.000 | 0.981 | 128 | 1.08e+07 |
| long_drift | A1 | 20 | 0.5597 | 0.001 | 0.531 | 255 | 4.59e+07 |
| long_drift | A2 | 20 | 0.8877 | 0.001 | 0.000 | 341 | 6.25e+07 |
| long_drift | A3 | 20 | 0.3970 | 17.399 | 0.000 | 441 | 2.08e+07 |
| long_drift | A4 | 20 | 0.3629 | 17.972 | 0.000 | 541 | 2.08e+07 |
| long_drift | A5 | 20 | 0.2132 | 13.640 | 0.000 | 441 | 4.17e+07 |
| long_drift | A6 | 20 | 0.3970 | 17.399 | 0.000 | 441 | 2.08e+07 |
| long_drift | A7 | 20 | 0.3970 | 17.399 | 0.000 | 441 | 2.08e+07 |
| long_drift | A8 | 20 | 0.6107 | 3.532 | 0.000 | 473 | 2.01e+07 |
| long_drift | A9 | 20 | 0.4113 | 15.623 | 0.000 | 393 | 2.08e+07 |
| long_drift_frozen | A1 | 20 | 0.5725 | 0.001 | 0.856 | 255 | 1.99e+07 |
| long_drift_frozen | A2 | 20 | 0.8877 | 0.001 | 0.000 | 341 | 6.25e+07 |
| long_drift_frozen | A3 | 20 | 0.3974 | 17.598 | 0.000 | 441 | 2.08e+07 |
| long_drift_frozen | A4 | 20 | 0.3621 | 17.964 | 0.000 | 541 | 2.08e+07 |
| nominal | A0 | 20 | 0.6021 | 0.000 | 0.125 | 128 | 5.64e+07 |
| nominal | A1 | 20 | 0.9569 | 0.001 | 0.000 | 255 | 6.25e+07 |
| nominal | A2 | 20 | 0.9742 | 0.001 | 0.000 | 341 | 6.25e+07 |
| nominal | A3 | 20 | 0.4010 | 16.306 | 0.000 | 441 | 2.08e+07 |
| nominal | A4 | 20 | 0.3648 | 16.854 | 0.000 | 541 | 2.08e+07 |
| nominal | A5 | 20 | 0.2168 | 13.663 | 0.000 | 441 | 4.17e+07 |
| nominal | A6 | 20 | 0.4010 | 16.306 | 0.000 | 441 | 2.08e+07 |
| nominal | A7 | 20 | 0.4010 | 16.306 | 0.000 | 441 | 2.08e+07 |
| nominal | A8 | 20 | 0.6544 | 3.536 | 0.000 | 473 | 2.01e+07 |
| nominal | A9 | 20 | 0.4095 | 14.738 | 0.000 | 393 | 2.08e+07 |
| nominal_frozen | A1 | 20 | 0.9569 | 0.001 | 0.000 | 255 | 6.25e+07 |
| nominal_frozen | A2 | 20 | 0.9742 | 0.001 | 0.000 | 341 | 6.25e+07 |
| nominal_frozen | A3 | 20 | 0.3998 | 15.621 | 0.000 | 441 | 2.08e+07 |
| nominal_frozen | A4 | 20 | 0.3652 | 16.778 | 0.000 | 541 | 2.08e+07 |
| slow_memory | A0 | 20 | 0.4585 | 0.000 | 0.195 | 128 | 5.39e+07 |
| slow_memory | A1 | 20 | 0.6002 | 0.001 | 0.000 | 255 | 6.25e+07 |
| slow_memory | A2 | 20 | 0.9779 | 0.001 | 0.000 | 341 | 6.25e+07 |
| slow_memory | A3 | 20 | 0.4335 | 15.280 | 0.000 | 441 | 2.08e+07 |
| slow_memory | A4 | 20 | 0.3926 | 15.689 | 0.000 | 541 | 2.08e+07 |
| slow_memory | A5 | 20 | 0.2219 | 13.419 | 0.000 | 441 | 4.17e+07 |
| slow_memory | A6 | 20 | 0.4335 | 15.280 | 0.000 | 441 | 2.08e+07 |
| slow_memory | A7 | 20 | 0.4335 | 15.280 | 0.000 | 441 | 2.08e+07 |
| slow_memory | A8 | 20 | 0.6544 | 3.532 | 0.000 | 473 | 2.01e+07 |
| slow_memory | A9 | 20 | 0.4458 | 13.692 | 0.000 | 393 | 2.08e+07 |
| slow_memory_frozen | A1 | 20 | 0.6008 | 0.001 | 0.000 | 255 | 6.25e+07 |
| slow_memory_frozen | A2 | 20 | 0.9779 | 0.001 | 0.000 | 341 | 6.25e+07 |
| slow_memory_frozen | A3 | 20 | 0.4311 | 15.197 | 0.000 | 441 | 2.08e+07 |
| slow_memory_frozen | A4 | 20 | 0.3903 | 15.526 | 0.000 | 541 | 2.08e+07 |

## Recommendation

SC configurations passing all provisional criteria: none. Retain binary correction as the reference; no SC replacement is accepted by this study.
Assumed-model binary Pareto set for fast_memory: A1.
Assumed-model binary Pareto set for fast_memory_frozen: A1.
Assumed-model binary Pareto set for long_drift: A2.
Assumed-model binary Pareto set for long_drift_frozen: A2.
Assumed-model binary Pareto set for nominal: A1, A2.
Assumed-model binary Pareto set for nominal_frozen: A1, A2.
Assumed-model binary Pareto set for slow_memory: A1, A2.
Assumed-model binary Pareto set for slow_memory_frozen: A1, A2.

## Interpretation and limitations

Sensitivity points that physically escape retain their faults and unbounded raw state; undefined or overflowed summary metrics are null and explicitly listed. All entropy estimates are descriptive or conditional on the assumed noise law. Empirical histories and side-information contexts include coverage and support counts; unsupported contexts cannot establish entropy. Sparse contexts bias plug-in estimates. Block words are nonoverlapping; uncertainty summaries are spread across independently seeded runs, not IID intervals for overlapping words. Unresolved acquisitions remain in all-attempt fault/model metrics; a resolved-only entropy value is separately labeled and is not credited.

The MUX/LFSR control streams are deterministic side information. The encoded per-lane mode deliberately uses consecutive LFSR states for coefficient and numeric data comparisons; per-lane states do not imply coefficient/data independence. Shared mode replays lane windows from one common phase and rotates that phase by one state per acquisition. The controlled iid and time-sharing arithmetic studies isolate other selector policies. A separate coefficient/data generator design could change the architecture conclusions. Noise-off runs have zero model-state entropy and block production-valid even if their marginal stream is balanced. Raw-source selectors reuse past samples and receive no additional entropy credit. No uniform lower bound is claimed: distribution bounds and deadline selection have not been calibrated.

Tier 0 uses sampled physical pair integration; Tier 1 adds first-order settling, leakage, nonlinearity, finite regenerative resolution, and configurable noise/mismatch/injection. Tier 2/3 require SPICE or silicon data. The simplified macro is not transistor co-simulation. PPA is an operation/state/switching proxy (1 fF, 1 V), not synthesized cell area or calibrated analog power. Reference-width and optimized-width RTL and foundry signoff are outside the behavioral results.

Health monitoring implements repetition and protocol faults; it is not a complete NIST SP 800-90B validation or certification. Available numerical entropy and calibration data do not justify cryptographic entropy credit.

Generated plots: architecture_comparison.png, entropy_ppa.png, noise_off_controls.png, arithmetic_accuracy.png (if Stage B ran). Machine-readable metrics contain every seed and all run/configuration metadata.
