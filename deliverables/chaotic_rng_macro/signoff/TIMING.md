# chaotic_rng_macro timing (revision 11, final routed design, 2026-11-29)

Source: `scripts/validate_post_route.py` (OpenSTA with per-corner OpenRCX
parasitics); the reports are in this directory. Clock `clk` 50 ns (20 MHz),
uncertainty 1 ns, output delay 10 ns.

## Slack by corner

| Corner | RC | Setup WNS | Hold WNS | Min period | Max clock |
|---|---|---|---|---|---|
| ss, 125 °C, 3.0 V (sign-off) | wst | +3.44 ns | +2.79 ns | 46.6 ns | **21.5 MHz** |
| tt, 25 °C, 3.3 V | typ | +26.9 ns | +0.91 ns | 23.1 ns | 43.3 MHz |
| ff, −40 °C, 3.6 V | bst | +32.7 ns | +0.07 ns | 17.3 ns | 57.8 MHz |

There are no violations at any corner. The 72 analogue controls arrive within
1.31 / 0.63 / 0.34 ns of each other at ss / tt / ff.

Revision 10 (100 ns clock) had +2.07 ns at ss, a 97.9 ns minimum period
(10.2 MHz).

## Critical path (ss)

`correction.combined_pipe[0][21]` → `correction.code_pipe[0]`: stage 3 of the
finish pipeline (`rtl/digital/digital_correction.sv`). It has 27 cells and
takes 42.1 ns after a 2.1 ns clock-to-Q. In one clock it:
1. rounds to nearest, ties away from zero: (c + 128 − [c < 0]) >>> 8, a 22-bit add;
2. compares against the ±200 saturation limit;
3. applies the noise-probe offset (±DELTA);
4. clamps to ±200.

The worst path of revision 10 ran through everything from the stochastic
evaluator to `trim_o` in one clock (70 stages). That logic is now split over
the background engine, three pipeline stages, and a finish clock that is only
a 2:1 multiplexer.

## Endpoints near the limit (ss)

| Register group | Endpoints | Worst slack | Logic |
|---|---|---|---|
| `code_pipe` | 20 | +3.4 ns | finish stage 3 (above) |
| `weight` | 72 | +4.9 ns | LMS update at capture: ± step, bound compare |
| `partial_high` | 19 | +5.3 ns | mode-2 lane operand multiplexer, 16×4 partial product |
| `lms_step` | 54 | +6.0 ns | 8×7 product, rounded shift |
| `acquisitions` | 16 | +7.2 ns | probe schedule counter |
| `lfsr` / `slow_lfsr` | 128 | +8.3 ns | readable and background stochastic LFSRs |
| `fast_pipe` | 36 | +8.5 ns | finish stage 1, the fast sums |

All 1,966 endpoints at ss meet 50 ns. At 45 ns, 9 would fail; at 40 ns, 79;
at 33 ns, 471.

## How much faster

| Step | Change | Estimated ss limit |
|---|---|---|
| As built (revision 11) | — | 21.5 MHz (43 MHz at tt) |
| Split finish stage 3 | Register the rounded code before the probe and clamp. The finish code is then ready 5 clocks after a capture. The sequencer's tightest case leaves only 4 (first acquisition after a COMMIT, no-map, PRESET 1), so that case would need a CALC_CYCLES floor, or a one-clock-longer INIT. | about 23 MHz (next: LMS weights) |
| Precompute the LMS candidates | Register w ± step and its bound check for both raw polarities, so the capture clock only selects. | about 25 MHz (next: the mode-2 partial products, the LMS step) |
| Timing-driven mapping | The mapped netlist is area-optimised (minimum-drive cells). A timing-driven ABC run did not help pre-layout here (§16 of the audit). | — |

The analogue side doesn't set the limit. With the fold one-shot, the fold
does not depend on the clock. The timing words EVAL, SETTLE, PRESET and
UPDATE count clocks, so at 20 MHz the reset words halve every window; the
return maps and the RTL-SPICE replay qualify that
(`results/rev11_20mhz/README.md`).

## Interactive view

From `OpenRoadUbuntu/`:

```sh
./run.sh bash -lc 'GUI_CORNER=ss openroad -gui /work/chaotic_rng/pnr/gui/timing_gui.tcl'   # or tt, ff
```

This opens `6_final.odb` with one corner's library, the SDC and that corner's
extracted parasitics (`routed_<corner>.spef`), so the figures match this file.
It shows the Endpoint Slack chart and the Timing Report: pick a path to
highlight it on the layout.

Do not use `make gui_final`. With the flow's three corners (`CORNERS = wc tc
bc`), this OpenROAD build segfaults when the slack chart opens
(`gui::STAGuiInterface::getGroupPathsNames` → `sta::Scene::sdc`), and ORFS's
`open.tcl` opens that chart automatically. The headless `make ... open_final`
works, for Tcl `report_checks` across all corners.

## Files

| File | Contents |
|---|---|
| `crit_ss_nets.rpt` | ss critical path, every stage with fanout and net names |
| `endpoints_ss.rpt` | the 300 worst ss endpoints |
| `all_endpoints_ss.txt` | every ss endpoint: slack, endpoint, startpoint |
| `sta_{ss,tt,ff}_{setup,hold}.rpt` | worst path per corner, clock expanded |
| `clock_skew_*.rpt`, `control_arrival_*.json` | clock skew; arrival of the 72 controls at the analogue macro |
| `summary.json` | all of the above in numbers, plus the equivalence and SDF results |
| `../../pnr/run/reports/gf180/chaotic_rng/base/6_finish.rpt` | ORFS final report |
