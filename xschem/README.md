# xschem reconstruction guide

The package supplies hierarchical SPICE subcircuits rather than native `.sch` files. Create one xschem symbol per `.subckt` declaration and preserve pin order exactly.

Recommended hierarchy:

```text
single_latch_dfe_v4.sch
  bias_refs_v4.sch
  storage_banks.sch
  unity_buffer.sch x2
  strongarm_ap.sch
  integration_cmfb.sch
  binary_trim_dac.sch

single_latch_dfe_v5.sch
  single_latch_dfe_v4_core.sch
  bias_refs_v5.sch
  sc_slow_trim.sch
    sc_lane.sch x4
    held_gm.sch
```

Use `reference/v4_circuitikz` and `reference/v5_circuitikz` for drawing orientation. The SPICE hierarchy is the electrical contract for this handoff.

## Suggested workflow

1. Import/instantiate the PDK MOS symbols.
2. Build and simulate each subcircuit independently.
3. Generate an xschem symbol from the verified subcircuit.
4. Assemble `*_CORE` first with external ideal biases.
5. Add the transistor bias/reference generators only after core operation is stable.
6. Netlist from xschem and compare subcircuit pin ordering against `scripts/check_spice.py` output.

Do not silently replace the state buffers, CMFB, DAC or V5 held gm cell with ideal behavioural blocks in the final transistor validation. Behavioural replacements are acceptable only for staged debugging.
