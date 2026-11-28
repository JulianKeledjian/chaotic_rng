# Single-latch RNG and stochastic DFE study (behavioural model)

> **Location.** This study was migrated from `~/Documents/chaotic_rng` into the
> GF180 implementation project (`model/`). It is unchanged except for paths:
> SystemC sources are in `third_party/`, the plan is
> `../docs/SC_DFE_Codex_Implementation_and_Test_Plan.md`, new matrix output
> goes to `../results/model/`, and the evaluated 20-seed baseline is kept in
> `baseline/`. The migrated build reproduces the baseline traces byte for byte.
>
> **Implementation twin.** `rng_impl` (`include/implementation.h`,
> `src/implementation.cpp`) is a bit-exact C++ port of the GF180 digital
> correction RTL coupled to a calibrated abstraction of the GF180 analogue
> macro. It shares this study's `History` and `Noise` classes, so twin seed S
> sees the same noise realization as study seed S. See
> `../docs/MODEL_IMPLEMENTATION.md`.

This project executes the behavioral study in [the development plan](../docs/SC_DFE_Codex_Implementation_and_Test_Plan.md). It provides a portable C++17 reference, a SystemC DE controller with an explicitly synchronized SystemC-AMS TDF analog macro, A0–A9 experiment modes, deterministic paired noise streams, arithmetic sweeps, RTL golden comparisons, raw traces, plots, and entropy/PPA reports. All physical parameters are **uncalibrated assumptions**.

```sh
./scripts/build_libs.sh        # only if .deps/ is missing
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j4
ctest --test-dir build --output-on-failure
./build/rng_experiments --config configs/nominal.yaml --matrix default
# implementation twin
./build/rng_impl --config configs/implementation/gf180_update1.yaml --mode 2 --out ../results/model/example_I2
python3 scripts/run_twin_matrix.py --profile configs/implementation/gf180_update1.yaml --label aligned --out ../results/model/twin_aligned
```

The default matrix uses five seeds. Use `python3 scripts/run_matrix.py --profile full --jobs 4` for twenty seeds. Both run staged A–E experiments and create `results/summary/report.md`; `--resume` skips completed runs. Run a single architecture with `./build/rng_A3 --config configs/nominal.yaml --seed 1 --out results/example/A3`. Use `rng_reference` with identical arguments for simulator-independent traces. `rng_arithmetic results/arithmetic 5` runs arithmetic-only sweeps; `python3 scripts/summarize_results.py results --out results/summary` rebuilds reports. The executed twenty-seed evaluation is in `results/validated/`; its arithmetic development sweep uses five seeds.

Dependencies: C++17, CMake, Python 3, NumPy, Matplotlib, PyYAML; Icarus Verilog is optional for RTL checks. `scripts/build_libs.sh` installs the bundled SystemC 3.0.2 and AMS 2.3.4 under `.deps`, applies the existing force-include compatibility shim, and uses the AMS sentinel patch already present in its source. `JOBS=4` controls dependency build concurrency. No global installation is needed. Set `-DSYSTEMC_HOME=/prefix -DSYSTEMC_AMS_HOME=/prefix` for existing libraries (headers in `include`, libraries in `lib` or `lib64`). The shim is for this bundled version pairing, not a generic compatibility guarantee.

The source uses the DE converter interfaces and fixed token rates described in the [Accellera AMS guide](https://www.accellera.org/images/downloads/standards/systemc/Accellera_SystemC_AMS_Users_Guide_January_2020.pdf). A TDF step processes the DE command, writes rails, and signals completion; the controller waits for that event and the converter's delta-cycle commit before consuming rails. Capture does not depend on process registration order. The installed simulator banner is retained in each run's log.

`Config` uses a strict **flat YAML subset**: scalar keys and inline numeric lists. Unknown keys and invalid modes fail. Values use SI units, coefficient trim uses volts, history uses bipolar ±1, and rolling averages are normalized by 4/8/16/32. All effective configuration fields are saved alongside every trace. Initial history is explicitly 63 positive bits; initial analog state is 37 mV. Configurations include noise-off, iid Gaussian, conditional AR noise, equal-RMS Gaussian-mixture impulse noise, and independently seeded slow drift. Separate input-pair, regeneration, buffer, equivalent DAC, common-mode and storage-switch noise channels are configurable. Default extra noise channels are zero.

A0 disables trim. A1 uses four binary sign features. A2 adds four binary block products. A3 uses binary fast and encoded SC slow products; A4 makes all products SC. A5 replays each disjoint history block once; its effective windows stay 4/8/16/32 irrespective of the encoded-stream length. A6 explicitly measures encoded-average overhead using the same arithmetic as A3. A7 is the threshold-SNG control (same arithmetic as A3 when `sng: threshold`). A8 selects a pipelined MUX SNG. A9 selects shared deterministic generators in the matrix. `sng` and `selector` expose additional control comparisons. These modes share the source, controller, and coefficient learner. `independent` means separate state per lane, not probabilistic independence: encoded coefficients and data use consecutive states within each lane. Shared mode replays the same starting window per lane, rotating the common starting phase by one LFSR state per acquisition. Time mode advances one coefficient generator while retaining four numerical-data encoder states; PPA includes those states. The `iid` arithmetic control is deliberately decoupled from the data encoder. These exact selector schedules limit the scope of any architecture recommendation.

Each coefficient snapshot belongs to the pre-acquisition feature snapshot. Only training acquisitions update coefficients; frozen experiments initialize from their matched trained banks. `Dfe::write/read`, `weights`, `rates`, `enabled`, `saturation`, and `updates` provide the typed debug/config interface; `initial_weights`, `learning_rates`, and `feature_enable` configure all eight lanes. `freeze`, `adaptation`, `rate`, precision/range, LFSR polynomial/seed/phase, stream length, SNG/DAC modes, phase timing, and health threshold are configurable. Every acquisition logs features, coefficients, command/actual trim, selector state, phase timing, acquisition and production validity, and faults. The supported tap/band geometry is fixed to the plan. The baseline guard is 32 ticks (8 ns); deliberate short-guard/fault sweeps expose settling failures. `waveform_samples` saves per-tick phase/state/trim/rail traces for up to 256 acquisitions; `scripts/plot_transients.py` plots them.

The physical fold integrates the normal/anti-parallel pair current into the alternate bank. Its nominal slope is derived as `(gH-gL)*8*Tclk/Cbank`; it is not a hard-coded tent map. Trim only enters the entropy comparator. State escape is reported, without clipping. Tier 1 adds held-bank leakage, injection/kickback, finite latch regeneration, nonlinear pairs, mismatch/output conductance and first-order DAC settling. The SC direct-DAC option applies the actual lane pulses before settling; the count option reconstructs a held trim. Time multiplexing adds guard slots and its latency reduces the reported accepted throughput. The raw receiver enforces dual-rail validity and freshness, and protocol/health faults block production.

MUX stage 0 starts at zero. Bit `b[i]` contributes `2^(i-N)` to probability; the signed coefficient is `2*code/2^N - 1`. Positive unity has an explicit bypass. Pipeline tags delay by `N-1` master ticks relative to the first stage token. Deterministic taps share state and are never treated as independent physical randomness. Threshold code quantization, finite-window product error, DAC error, and ripple are reported separately. A repeated/locked selector can have a correct coefficient marginal and a wrong product. The controlled iid arithmetic reference is a simulator PRNG solely for arithmetic validation; it receives no entropy credit.

`rtl/arithmetic.sv` provides reference and optimized signed binary arithmetic, rolling history, saturation, LFSR and tagged MUX building blocks. RTL checks cover the complete 16-bit coefficient range, endpoint feature signs, and random long runs. These components are not a synthesized top-level chip. Resource reporting separates state/register/history/LFSR/pipeline/converter bits, logic-operation proxies, analog switch counts and assumed switching energy. No mapped cell area is reported.

Reports distinguish marginal, finite-history, block, sparse side-information, and model-state-conditioned Shannon values. History contexts report support and coverage; unsupported estimates cannot establish entropy. Model-state calculations condition on previous AR state and use the fresh innovation distribution. No lower bound or cryptographic entropy is credited. Unresolved outputs stay in fault/all-attempt accounting. Noise-off runs are deterministic and never production-valid, even when their marginal entropy is large. The report also gives predeclared acceptance criteria, seed spread, provisional Pareto sets and limitations. [NIST SP 800-90B](https://csrc.nist.gov/pubs/sp/800/90/b/final) describes the entropy-source assessment context; these simulations do not constitute that validation.

Tier 2 calibration needs external SPICE/PDK data with separate fitting and validation traces. Tier 3 transistor co-simulation, calibrated common-mode/current-compliance and transistor-tail dynamics, full synthesizable control/debug RTL, mapped PPA and silicon entropy validation are not provided by the behavioral model. See the evaluation report for the measured consequences of these limitations.

Noise streams reproduce within the recorded C++ standard-library implementation; `std::normal_distribution` is not guaranteed bit-identical across different standard libraries. Raw acquisition noise values are retained in traces for replay/auditing. The source snapshot in the evaluated-results directory records the code used for numerical runs; current C++ sources received formatting-only edits afterward.
