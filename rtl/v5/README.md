# V5 RTL boundary

V5 retains the V4/S4 controller for the latch, banks, binary trim DAC and chaotic update. It additionally requires an SC-MAC controller that produces:

- `z[3:0]` and complementary `z_b[3:0]` product streams;
- accumulator reset controls `r_a/r_a_b`;
- stochastic accumulation controls `e_a/e_a_b`;
- held-output controls `e_h/e_h_b`.

The supplied `v5_sc_control_contract.sv` only registers these signals and checks the mandatory non-overlap rules. Codex should replace or wrap it with the selected deterministic SNG, MUX-chain coefficient generator, feature-stream scheduler, coefficient adaptation and observability registers.

Mandatory invariant:

```text
!(E_A && E_H)
!(R_A && (E_A || E_H))
z_b == ~z
```
