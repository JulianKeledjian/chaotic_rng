# S4 to S5 analogue changes

## Unchanged

The following source files are electrically unchanged from S4 (their SHA-256 hashes match the S4 package):

- `circuits/latch.tex`: one StrongARM core, normal pair, anti-parallel pair, selectable tail currents, route gates and output inverters.
- `circuits/banks.tex`: two differential ping-pong storage banks and transmission gates.
- `circuits/integration_cmfb.tex`: destination-bank integration routing and common-mode control.

The stored-state isolation-buffer option is also retained.

## Added for the direct-current stochastic-MAC experiment

- Four complementary source/sink SC current-steering lanes. Each lane is controlled by a deterministic bipolar product bit `z_j` and its complement.
- Differential accumulator/hold capacitors `C_A+` and `C_A-`, reset to `VCM` before every SC window.
- A complementary held transconductor that converts the accumulated differential voltage into a differential correction at the latch trim ports `LP/LN`.
- New `B_SCN` and `B_SCP` source/sink bias references.
- Registered reset/accumulate/hold interlocks at the analogue interface.

## Retained binary path

The original nine-slice weighted current DAC and balancing branch are retained. It supports:

- the original all-binary correction reference;
- the fast correction terms in hybrid mode;
- a digital-popcount SC implementation in which stochastic products are accumulated digitally and returned through the existing DAC.

## Required sequencing

1. Reset `A+` and `A-` to `VCM`.
2. Disable the held output transconductor.
3. Enable the SC current bridges for the programmed product window.
4. Disable all SC bridges and wait a non-overlap guard interval.
5. Enable the held transconductor and binary fast DAC.
6. Evaluate/capture the StrongARM while the correction is constant.
7. Disable both correction paths before the next reset/update phase.

`E_A` (accumulate) and `E_H` (held output) must never overlap.

## Validation status

The S5 addition is an unsized architectural topology. Device matching, accumulator capacitance, current compliance, output-transconductor linearity, kickback, DAC ripple, timing, power and entropy impact remain SystemC-AMS and transistor-level validation items.
