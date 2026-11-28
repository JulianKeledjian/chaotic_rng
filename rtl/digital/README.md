# Current digital implementation

Top: `chaotic_rng_digital_top`. Compile `files.f` from the repository root.
Connect its registered `analog_ctrl_o[71:0]` bus using the generated
`netlists/digital_gf180mcu/analog_pins.csv` binding. The complete structural
wrapper is `netlists/digital_gf180mcu/chaotic_rng_system.v`.

All correction, including stochastic accumulation, is synthesizable RTL.
The physical source, common-mode loop and final trim DAC (segmented: 5 binary
bits plus the top 4 bits thermometer-coded) remain analogue.
Modes select bypass, fast correction, binary multiscale correction or stochastic
multiscale correction using the same analogue macro.

Revision 8 (`rng_health.sv`, `noise_monitor.sv` and options in the other
modules) is described in [the audit](../../docs/AUDIT_2026-11.md); every option
resets to off. Revision 9 adds word 25 (fold one-shot enable and trim), which
drives `analog_ctrl_o[71:67]` as static levels (audit §10); revision 10 adds
the comparator power gate (word 25 bit 4) and the adjacent-agreement health
test (word 26).

See [the system handoff](../../docs/DIGITAL_SYSTEM.md) for SPI framing, register
addresses, fixed-point conventions, timing, build commands and qualification
limits. `rtl/v4/` and `rtl/v5/` retain the previous implementations
(`rtl/v4/raw_health.sv` is the V4 health block; the digital top now uses
`rng_health.sv`).
