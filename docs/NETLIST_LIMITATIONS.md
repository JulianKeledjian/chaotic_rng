# Netlist limitations and assumptions

The current digital-correction implementation and its specific limits are in
`DIGITAL_SYSTEM.md`. Moving the correction into RTL does not resolve the
physical return-map, noise, layout or timing-closure gates below. The V5
analogue slow-path limitations apply only to the retained V5 reference.

The canonical `spice/` hierarchy is a **simulation scaffold**, not a completed
integrated-circuit design. The generated `netlists/gf180mcu/` library now ports
that hierarchy to actual GF180MCU-D MOS, poly resistor and MIM capacitor models.
Its separate sizing, verification and limitations are documented in
`GF180_ANALOG_NETLIST.md`. The placeholder list below describes the generic
source hierarchy, not the process-specific generated library.

## Deliberate placeholders

- Generic Level-1 MOS models.
- Nominal 1.8 V supply and 130 nm-like minimum length.
- Unsized current mirrors and regeneration devices.
- Approximate L/M/H tail-current width ratios.
- Provisional resistor, capacitor and compensation values.
- No explicit ESD, pad, substrate, well or guard-ring network.
- No extracted parasitics.
- No flicker, thermal or random-telegraph noise calibration.
- No mismatch statistics tied to a PDK.

## Important modelling gaps

- The StrongARM noise distribution and metastability tail require transient-noise simulation.
- State-buffer and CMFB stability depend on the PDK and loading.
- The binary DAC current devices and their steering/dump switches are represented by width multipliers; matching/layout effects are absent. Scaling the switches fixes static weighting but increases switched capacitance; glitch and settling remain uncharacterized.
- V5 PMOS-source and NMOS-sink currents will not match automatically.
- The held V5 transconductor is only an architectural topology; its gain and common-mode cancellation require sizing.
- The schematic does not prove that the state isolation buffers are preferable to passive sampling.

## Tool status

The original handoff was structurally checked only. Continuation on 2026-10-25
used installed ngspice 46 to execute a numerical generic-model regression.
See `IMPLEMENTATION_STATUS.md` for its exact coverage and remaining gates.
Subsequent continuation added GF180MCU-D simulation across five MOS corners.
No native xschem reconstruction, DRC, LVS, extracted simulation or entropy
validation is claimed.
