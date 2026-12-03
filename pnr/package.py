#!/usr/bin/env python3
"""Collect the chaotic_rng_macro hard macro for the integrator.

Run on the host from work/chaotic_rng after the ORFS flow and pnr/signoff.sh:
  python3 pnr/package.py
Writes deliverables/chaotic_rng_macro/:
  chaotic_rng_macro.{gds,lef,lib,v,cdl,sdc}   layout, abstract, timing model,
                                              gate netlist, LVS netlist, constraints
  chaotic_rng_macro_pins.csv                  every boundary pin: side, position, layer
  signoff/                                    DRC/antenna/LVS reports, final timing report
  README.md                                   generated from the reports below
  SHA256SUMS
"""
from __future__ import annotations
import csv
import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "pnr/run"
B = RUN / "results/gf180/chaotic_rng/base"
LOGS = RUN / "logs/gf180/chaotic_rng/base"
REPORTS = RUN / "reports/gf180/chaotic_rng/base"
S = ROOT / "pnr/signoff"
OUT = ROOT / "deliverables/chaotic_rng_macro"
NAME = "chaotic_rng_macro"

# With CORNERS set, do-generate_abstract writes one timing model per flow corner
# (<name>_wc/_tc/_bc.lib). The ss model is also shipped as <name>.lib.
FILES = {f"{NAME}.gds": B / "6_final.gds", f"{NAME}.lef": B / f"{NAME}.lef",
         f"{NAME}.lib": B / f"{NAME}_wc.lib", f"{NAME}_ss.lib": B / f"{NAME}_wc.lib",
         f"{NAME}_tt.lib": B / f"{NAME}_tc.lib", f"{NAME}_ff.lib": B / f"{NAME}_bc.lib",
         f"{NAME}.v": B / "6_final.v", f"{NAME}.cdl": S / f"{NAME}.cdl", f"{NAME}.sdc": B / "6_final.sdc"}
PURPOSE = {
    "clk": "system clock, 20 MHz (50 ns) signed off",
    "rst_n": "active-low reset; asynchronous assert, release synchronised (2 flops)",
    "spi_sclk_i": "SPI clock, mode 0; oversampled, half-period >= 4 clk periods (<= clk/8)",
    "spi_cs_n_i": "SPI chip select, active low; one 64-clock frame per assertion",
    "spi_mosi_i": "SPI data in, MSB first",
    "spi_miso_o": "SPI data out",
    "spi_miso_oe_o": "SPI data-out enable (for a tristate pad)",
    "raw_bit_o": "generated bit (source chosen by CONTROL bits 11:10)",
    "raw_valid_o": "one-clk strobe: raw_bit_o is an eligible output bit (all faults clear, running)",
    "raw_monitor_valid_o": "one-clk strobe: every acquisition (raw_bit_o, coarse_bit_o)",
    "coarse_bit_o": "coarse comparison q of the same acquisition",
    "control_fault_o": "sequencer halted: unresolved latch, precharge interlock, arithmetic fault or saturation",
    "health_fault_o": "repetition, proportion or adjacent-agreement test alarm",
    "config_fault_o": "configuration rejected or malformed SPI frame",
    "VRP": "analogue observation: positive reference, buffer output",
    "VCM": "analogue observation: common-mode reference, buffer output",
    "VRN": "analogue observation: negative reference, buffer output",
    "BN": "analogue observation: NMOS bias (diode-connected)",
    "BP": "analogue observation: PMOS bias (diode-connected)",
    "BT": "analogue observation: trim-DAC current-source bias (diode-connected)",
    "VBG": "analogue observation (revision 12): bandgap, about 1.21 V with word 27 BIAS_SEL = 1; ~140 kOhm source, observe at >= 1 GOhm",
    "VREF_EXT": "analogue input (revision 12): external reference for the bias currents (word 27 BIAS_SEL = REF_SEL = 1); high impedance, open when unused",
    "VDD": "digital 3.3 V supply (core ring)",
    "VSS": "digital ground (core ring)",
    "VDDA": "analogue 3.3 V supply (analogue macro ring)",
    "VSSA": "analogue ground (analogue macro ring)",
}


def lef_pins(text: str):
    size = tuple(map(float, re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", text).groups()))
    pins = []
    for name, body in re.findall(r"\n\s*PIN\s+(\S+)\s*\n(.*?)\n\s*END\s+\1\b", text, re.S):
        direction = (re.search(r"DIRECTION\s+(\w+)", body) or [None, ""])[1]
        use = (re.search(r"USE\s+(\w+)", body) or [None, "SIGNAL"])[1]
        layer, rects = None, []
        for tok in re.finditer(r"LAYER\s+(\S+)\s*;|RECT\s+(?:MASK\s+\d+\s+)?([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", body):
            if tok.group(1):
                layer = tok.group(1)
            else:
                rects.append((layer, *map(float, tok.groups()[1:])))
        pins.append(dict(name=name, direction=direction, use=use, rects=rects))
    return size, pins


def side_of(r, w, h):
    _, x0, y0, x1, y1 = r
    gaps = dict(left=x0, right=w - x1, bottom=y0, top=h - y1)
    side = min(gaps, key=gaps.get)
    return side, gaps[side]


def metrics():
    m = {}
    for f in sorted(LOGS.glob("*.json")):
        try:
            m.update(json.loads(f.read_text()))
        except (json.JSONDecodeError, OSError):
            pass
    return m


def pick(m, *patterns):
    for p in patterns:
        for k, v in m.items():
            if re.fullmatch(p, k):
                return v
    return None


def lyrdb_counts(path: Path):
    if not path.exists():
        return None
    cats = re.findall(r"<item>.*?<category>.?([^<']+).?</category>", path.read_text(), re.S)
    out = {}
    for c in cats:
        out[c] = out.get(c, 0) + 1
    return out


def verification_section():
    """Post-route and post-layout results, when their summaries exist."""
    L = []
    pr = ROOT / "results/post_route/summary.json"
    if pr.exists():
        d = json.loads(pr.read_text())
        L += ["### Post-route verification (`scripts/validate_post_route.py`)", "",
              "| Check | Result |", "|---|---|"]
        if "zero_delay" in d:
            L.append(f"| Routed netlist vs RTL, zero delay, all outputs and 107 controls (peak / mu calibration enabled) | "
                     f"{'pass' if d['zero_delay']['passed'] else 'FAIL'}: {d['zero_delay']['result'].replace('PASS post-route: ', '')} |")
        for c, r in d.get("sta", {}).items():
            L.append(f"| STA {r['corner']}, {r['rc']} RC | setup {r['setup_ws_ns']:+.2f} ns, hold {r['hold_ws_ns']:+.2f} ns, "
                     f"{r['setup_violations'] + r['hold_violations']} violations; controls arrive within {r['controls']['spread_ns']:.2f} ns |")
        for c in ("ss", "ff"):
            r = d.get(f"sdf_{c}")
            if r:
                L.append(f"| Delay-annotated simulation, {c} SDF, 20 MHz | {'pass' if r['passed'] else 'FAIL'}: "
                         f"{r['result'].replace('PASS post-route: ', '')} (clk-to-Q {r.get('probe_clk_to_q_ns', 0):.2f} ns) |")
        L.append("")
    pl = ROOT / "results/post_layout/maps.json"
    # revision 12: results/post_layout and results/rev11_20mhz are revision-11 evidence; the
    # revision-12 post-layout comparison is in results/mu_control (below)
    if False and pl.exists():
        d = json.loads(pl.read_text())
        L += ["### Analogue post-layout (`scripts/study_post_layout.py`)", "",
              "Return map of the extracted analogue macro against the schematic (10 MHz reset timing, trim 4).", "",
              "| Corner | Effective slope schematic / post-layout | Coarse-decision errors | Max x_next shift |", "|---|---|---|---|"]
        for c, m in d.get("maps", {}).items():
            s_, p_ = m["schematic"]["fit"], m["post_layout"]["fit"]
            L.append(f"| {c} | {s_['effective_slope']:.3f} / {p_['effective_slope']:.3f} | {p_['coarse_errors']} | {m['max_shift_mV']:.1f} mV |")
        L.append("")
    r13 = ROOT / "results/rev13/README.md"
    if r13.exists():
        L += ["### Revision 13 fold offset: resizing, peak trim, peak / mu calibration (`scripts/study_rev13.py`)", "",
              "Timer re-tuning, the peak trim's step and linearity, the trim-DAC scale, and the closed-loop",
              "RTL-SPICE calibration (every search decision from a transistor-level deck of the RTL's own folds",
              "and comparisons) on 30 Monte Carlo dies, the corners, temperature and the extracted macro, each",
              "verified by return maps: `signoff/rev13.md`. Schematic: peak after calibration 48.6 ± 4.3 mV and",
              "apex jump −0.3 ± 0.8 mV over 30 dies (untrimmed 60 ± 32 mV, ±40 mV). Extracted macro (tt / ss /",
              "ff, both bank directions, reset word 30): apex jump −2.6 … +1.4 mV after calibration (−13 mV at the",
              "reset codes), mu 1.49–1.57, map fit residual about 1 mV. The design study behind it:",
              "`signoff/fold_offset.md`.", ""]
    mu = ROOT / "results/mu_control/README.md"
    if mu.exists():
        L += ["### Revision 12 mu control (`scripts/study_mu_control.py`)", "",
              "Calibration, bias block (legacy / bandgap / external reference, start-up at every corner), fold",
              "one-shot fine trim, and return maps against the coarse, fine and steering codes, in both bias",
              "modes, schematic and post-layout, and the coarse-offset calibration: `signoff/mu_control.md`.", "",
              "### Coarse Monte Carlo (`scripts/study_mismatch.py`)", "",
              "Mismatch only (schematic, typical, revision-12 sizes): `signoff/mismatch.md`, with the per-block",
              "breakdown that led to revision 13 (docs/AUDIT_2026-11.md §21-23).", ""]
    tw = ROOT / "results/rev11_20mhz/maps.json"
    if False and tw.exists():
        d = json.loads(tw.read_text())
        L += ["### Analogue at 20 MHz (`scripts/study_20mhz.py`)", "",
              "Return map with the reset timing words at a 50 ns clock (every analogue window halved) against 10 MHz,",
              "same netlist and corner (trim 4).", "",
              "| Corner | Netlist | Effective slope 10 / 20 MHz | Coarse-decision errors at 20 MHz | Max x_next shift |", "|---|---|---|---|---|"]
        for key, m in d.get("maps", {}).items():
            corner, netlist, case = key.split("/")
            if case != "20mhz_reset":
                continue
            ref = d["maps"][f"{corner}/{netlist}/10mhz"]["fit"]
            L.append(f"| {corner} | {netlist} | {ref['effective_slope']:.3f} / {m['fit']['effective_slope']:.3f} | "
                     f"{m['fit']['coarse_errors']} | {m['max_shift_mV']:.1f} mV |")
        L += ["", "The typical schematic row carries a simulator time-step artefact (0.5 ns maximum step); with a",
              "0.1 ns step the 10 and 20 MHz maps agree within 0.03 mV (effective slope 1.602 at both).", ""]
    return "\n".join(L)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "signoff").mkdir(exist_ok=True)
    for dst, src in FILES.items():
        shutil.copy2(src, OUT / dst)
    shutil.copy2(ROOT / "docs/PROGRAMMING_GUIDE.md", OUT / "PROGRAMMING_GUIDE.md")
    # The corner copies get distinct library names, so they can be read
    # together (OpenSTA refuses a repeated library name).
    for c in ("ss", "tt", "ff"):
        f = OUT / f"{NAME}_{c}.lib"
        f.write_text(f.read_text().replace(f"library ({NAME})", f"library ({NAME}_{c})", 1))
    for f in ("drc.lyrdb", "antenna.lyrdb", "lvs.log", "drc.log", "antenna.log"):
        if (S / f).exists():
            shutil.copy2(S / f, OUT / "signoff" / f)
    lvsdb = sorted((S / "lvs").glob("*.lvsdb"))
    if lvsdb:
        shutil.copy2(lvsdb[0], OUT / "signoff" / f"{NAME}.lvsdb")
    for f in ("6_finish.rpt",):
        if (REPORTS / f).exists():
            shutil.copy2(REPORTS / f, OUT / "signoff" / f)
    for src, dst in ((ROOT / "results/post_route/summary.json", "post_route_summary.json"),
                     (ROOT / "results/mu_control/README.md", "mu_control.md"),
                     (ROOT / "results/mismatch/README.md", "mismatch.md"),
                     (ROOT / "results/rev13/README.md", "rev13.md"),
                     (ROOT / "results/fold_offset/README.md", "fold_offset.md"),
                     (ROOT / "results/post_route/TIMING.md", "TIMING.md")):
        if src.exists():
            shutil.copy2(src, OUT / "signoff" / dst)

    (w, h), pins = lef_pins((OUT / f"{NAME}.lef").read_text())
    rows = []
    for p in pins:
        for r in p["rects"]:
            side, gap = side_of(r, w, h)
            if gap > 0.001:
                continue                       # interior power shapes are not boundary pins
            along = (r[2] + r[4]) / 2 if side in ("left", "right") else (r[1] + r[3]) / 2
            rows.append(dict(pin=p["name"], direction=p["direction"], use=p["use"], side=side,
                             position_um=f"{along:.3f}", layer=r[0],
                             rect_um=" ".join(f"{v:.3f}" for v in r[1:]),
                             purpose=PURPOSE.get(p["name"], "")))
    rows.sort(key=lambda r: (r["use"] in ("POWER", "GROUND"), ["left", "bottom", "right", "top"].index(r["side"]),
                             float(r["position_um"])))
    with open(OUT / f"{NAME}_pins.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)

    m = metrics()
    drc = lyrdb_counts(S / "drc.lyrdb")
    ant = lyrdb_counts(S / "antenna.lyrdb")
    lvs_log = (S / "lvs.log").read_text() if (S / "lvs.log").exists() else ""
    lvs = "match" if "Netlists match" in lvs_log else ("MISMATCH" if "don't match" in lvs_log else "not run")
    setup_ws = pick(m, r"finish__timing__setup__ws", r"finish__timing__setup__ws__.*")
    hold_ws = pick(m, r"finish__timing__hold__ws", r"finish__timing__hold__ws__.*")
    fmax = pick(m, r"finish__timing__fmax__clock:clk", r"finish__timing__fmax.*")
    cells = pick(m, r"finish__design__instance__count__stdcell")
    area = pick(m, r"finish__design__instance__area__stdcell")
    util = pick(m, r"finish__design__instance__utilization__stdcell", r"finish__design__instance__utilization")
    route_drc = pick(m, r"detailedroute__route__drc_errors")

    a_lef = (ROOT / "layout/pass4/CHAOTIC_RNG_ANALOG.lef").read_text()
    aw, ah = map(float, re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", a_lef).groups())
    place = re.search(r"-\s+analog\s+CHAOTIC_RNG_ANALOG\s+\+\s+\w+\s+\(\s*(\d+)\s+(\d+)\s*\)\s+(\w+)",
                      (B / "6_final.def").read_text())
    units = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", (B / "6_final.def").read_text())[1])
    ax, ay, aorient = int(place[1]) / units, int(place[2]) / units, place[3]
    signal = [p for p in pins if p["use"] not in ("POWER", "GROUND")]
    power = [p for p in pins if p["use"] in ("POWER", "GROUND")]

    def fmt(v, spec):
        return "n/a" if v is None else format(v, spec)

    def counts(c):
        if c is None:
            return "not run"
        return "0 (clean)" if not c else f"{sum(c.values())}: " + ", ".join(f"{k} {v}" for k, v in sorted(c.items()))

    def pin_table(sel):
        out = ["| Pin | Direction | Side | Position (µm) | Layer | Purpose |", "|---|---|---|---|---|---|"]
        seen = set()
        for r in rows:
            key = (r["pin"], r["side"], r["position_um"], r["layer"])
            if r["pin"] in sel and key not in seen:
                seen.add(key)
                out.append(f"| `{r['pin']}` | {r['direction']} | {r['side']} | {r['position_um']} | "
                           f"{r['layer']} | {r['purpose']} |")
        return "\n".join(out)

    verification = verification_section()
    readme = f"""# chaotic_rng_macro: hard macro handoff

Chaotic tent-map true random number generator, revision 13 (SPI device ID
`0x43520D`): the analogue core (`CHAOTIC_RNG_ANALOG`) and its digital
correction, sequencing, health-test and SPI logic, placed and routed as one
hard macro. All signal I/O and both supply rings reach the cell edge; chip
aggregation (pads, ESD, fill, top-level power) is done by the integrator.

| | |
|---|---|
| Process | GF180MCU-D, 5 metal (5LM_1TM_9K), Metal5 top |
| Standard cells | `gf180mcu_fd_sc_mcu9t5v0` (9-track), 3.3 V |
| Size | {w:.3f} µm × {h:.3f} µm |
| Analogue macro | `CHAOTIC_RNG_ANALOG`, {aw:.2f} µm × {ah:.2f} µm, at ({ax:.2f}, {ay:.2f}), orientation {aorient}; p+ substrate guard ring tied to VSSA |
| Standard-cell instances | {fmt(cells, 'd')} (with taps and end caps, without fillers), {fmt(area, ',.0f')} µm², utilisation {fmt(util * 100 if util is not None and util <= 1 else util, '.0f')}% |
| Clock | `clk`, 20 MHz (50 ns period) at ss/125 °C/3.0 V; the reset timing words are qualified at 10 and 20 MHz |

## Files

| File | Contents |
|---|---|
| `{NAME}.gds` | Final layout, analogue macro merged; no metal fill |
| `{NAME}.lef` | Abstract: pins, power pins, obstructions |
| `{NAME}.lib` | Timing model of the boundary, from the routed design (ss, 125 °C, 3.0 V) |
| `{NAME}_ss.lib`, `_tt.lib`, `_ff.lib` | The same model at ss/125 °C/3.0 V, tt/25 °C/3.3 V and ff/−40 °C/3.6 V |
| `{NAME}.v` | Gate-level netlist, analogue macro as a black-box instance |
| `{NAME}.cdl` | LVS netlist: standard cells (well pins tied to VDD/VSS, fillers included), analogue macro transistor netlist, top level |
| `{NAME}.sdc` | Constraints used for sign-off |
| `{NAME}_pins.csv` | Every boundary pin shape: side, position along the side, layer, rectangle |
| `PROGRAMMING_GUIDE.md` | Register and interfacing guide: pins and output timing, SPI protocol, register map, configuration words, COMMIT, faults, example sequences |
| `signoff/` | KLayout DRC, antenna and LVS reports, the final timing report |

## Pins

Positions are measured along the side from the lower-left corner of the
cell (the x coordinate on the bottom and top sides, y on the left and right).

### Digital (right side)

{pin_table([n for n in PURPOSE if n[0].islower()])}

### Analogue pins (bottom side)

{pin_table(["VRP", "VCM", "VRN", "BN", "BP", "BT", "VBG", "VREF_EXT"])}

VRP, VCM, VRN, BN, BP, BT and VBG are internal analogue nodes brought out for
observation only. VRP, VCM and VRN are reference-buffer outputs, each
decoupled with about 1 pF. BN, BP and BT are diode-connected bias nodes.
Measure them through a high-impedance buffer or leave them unconnected; do not
drive or load them.

VBG and VREF_EXT (revision 12) belong to the bias reference (word 27):
- `VBG` is the on-chip bandgap, about 1.21 V while BIAS_SEL = 1 (meaningless
  otherwise). Its source impedance is about 140 kOhm and it feeds the bias when
  REF_SEL = 0, so any load moves the bias: observe it at 1 GOhm or more, or
  leave it open.
- `VREF_EXT` is an input: an external reference voltage, used only with
  BIAS_SEL = 1 and REF_SEL = 1. The bias currents scale with it (1.2 V gives
  the revision-11 currents; 0.6-1.6 V simulated). It is high impedance (a MOS
  gate behind a transmission gate). Leave it open, or tie it to a quiet
  reference, while REF_SEL = 0.
- Details: `PROGRAMMING_GUIDE.md` sections 2.2 and 5.4.

The effect of pad capacitance and ESD leakage on these pins has not been
simulated.
The noise-alive and chaos monitors have no pins: they are in register `0x05`
and they gate `raw_valid_o`.

### Supplies

Two 3.3 V domains; their metal is not connected inside the macro.

- **`VDD`/`VSS`, digital:** the core ring. The horizontal sides are on Metal5
  and the vertical sides on Metal4, 5 µm wide. The ring is extended to the
  cell boundary on all four sides
  ({len({(r['pin'], r['side'], r['position_um']) for r in rows if r['pin'] in ('VDD', 'VSS')})} boundary pins).
- **`VDDA`/`VSSA`, analogue:** the analogue macro's own ring, brought to the
  left edge as 3 µm Metal5 straps
  ({len({(r['pin'], r['side'], r['position_um']) for r in rows if r['pin'] in ('VDDA', 'VSSA')})} boundary pins).
  Bring these to separate pads, or join them to `VDD`/`VSS` only at the pad
  ring.
- **Shared substrate.** `VSS` and `VSSA` are separate metal nets, but both
  tie to the common p-substrate, so they are joined through the substrate
  resistance. Keep both at 0 V. For LVS, the analogue macro carries an
  ISOSUB (23/5) marker. This LVS-only layer makes its substrate extract as
  `VSSA`; without it, KLayout merges `VSSA` into `VSS`. Keep the marker if
  the GDS is re-streamed.

{pin_table(["VDD", "VSS", "VDDA", "VSSA"])}

## Operation

- **Reset:** `rst_n` asserts asynchronously. Its release is synchronised to
  `clk`. After reset the generator is stopped; configure it over SPI and set
  CONTROL bit 0 (run).
- **SPI:** mode 0, MSB first, exactly 64 clocks per frame. The first 32 MOSI
  bits are `write, address[6:0], data[23:0]`. The last 24 MISO bits are the
  register snapshot. SCLK, CS and MOSI are oversampled by `clk`, so each SCLK
  half-period and the CS setup/hold must last at least four `clk` periods
  (SCLK ≤ 2.5 MHz at 20 MHz). Every register, configuration bit, the SPI
  timing, COMMIT and example sequences are in `PROGRAMMING_GUIDE.md` (in this
  folder). `scripts/rng_spi.py` provides host helpers.
- **Calibration:** a COMMIT (write 1 to address `0x02`) applies the staged
  configuration at an iteration boundary and retrains the correction. The
  host triggers calibration with a COMMIT or a reset.
- **Output:** `raw_bit_o` is valid on cycles where `raw_valid_o` is high.
  `raw_monitor_valid_o` and `coarse_bit_o` expose every acquisition for test.

### Switchable test features

All are configuration words, staged at address `0x10 + word` and applied by
COMMIT. Reset values are in brackets.

| Word | Feature | Helper |
|---|---|---|
| 0 | CONTROL: mode, output select, feedback/adaptation, self-timed evaluation, no-map baseline, noise monitor enable, interlock disable [`0x42`] | — |
| 13 | Latch tail codes per phase [`0x4A14A1`] | `tails()` |
| 14 | CALC_CYCLES and coarse run limit (chaos monitor) [0] | — |
| 15 | Repetition and proportion health-test limits [64, 768] | — |
| 24 | Noise-alive monitor (probe period, delta, pairs, limits) [`0x3D1898`] | `noise_monitor()` |
| 25 | Fold one-shot: enable, 3-bit trim, comparator power gate (revision 10) [enabled, trim 4, gate off] | `fold_timer()` |
| 26 | Adjacent-agreement health test (revision 10): enable, limit [off, 640 of 1024] | `agreement_test()` |
| 27 | Tent-map slope (mu) control (revision 12): fine fold trim, fold-current steering, bias select (resistor / reference), reference select (bandgap / VREF_EXT) [fine 16, off, resistor, bandgap = revision 11] | `mu_control()` |
| 28 | Coarse-offset trim (revision 12): manual code or automatic calibration at each start (zero input through CAL_Z, successive approximation); register 0x06 reads it [off] | `coarse_trim()` |
| 29 | Peak trim (revision 13): signed code per branch for folds reading bank 0, enable, automatic peak and mu calibration at each start; registers 0x07 / 0x08 read the codes and timer trims [+28 / +28, on, no calibration] | `peak_trim()` |
| 30 | Calibration targets (revision 13): peak and second-fold targets in trim-DAC codes, decisions per step, signed branch skew of the two branches' targets [31, −20, 16, skew 5: 50 mV, mu 1.6, most of the systematic −9 mV post-layout jump removed] | `cal_targets()` |
| 31 | Peak trim for folds reading bank 1 (revision 13): signed code per branch, calibrated with word 29; register 0x09 reads them [+28 / +28] | `peak_trim_bank1()` |

## Sign-off

| Check | Result |
|---|---|
| KLayout DRC (gf180mcu deck, variant D, all rule decks except density) | {counts(drc)} |
| KLayout antenna | {counts(ant)} |
| KLayout LVS (hierarchical, against `{NAME}.cdl`) | {lvs} |
| Detailed-route DRC (OpenROAD) | {fmt(route_drc, 'd')} |
| Setup, worst slack at ss/125 °C/3.0 V (ORFS, placed and routed against a 47 ns clock, 3 ns over-constrained; the 50 ns sign-off STA is under Verification) | {fmt(setup_ws, '+.2f')} ns at 47 ns (fmax {fmt(fmax / 1e6 if fmax else None, '.2f')} MHz) |
| Hold, worst slack (ORFS, repaired at all three corners) | {fmt(hold_ws, '+.2f')} ns |

{verification}
### Not covered here

- **Density and metal fill.** The density rules were not run and no fill
  was inserted; both belong to chip assembly. The analogue macro holds MIM
  storage capacitors with matched pairs, so keep fill off its area, or
  re-verify matching with fill present.
- **Chip-level decoupling, pads, ESD and seal ring** are chip assembly.
- **Post-layout limits.** The analogue extraction is C-only (no wire
  resistance); post-layout return maps and the closed-loop RTL-SPICE replay
  cover three corners (`signoff/rev13.md`, `signoff/mu_control.md`; revision-11 evidence remains
  in `results/post_layout` and `results/rev11_20mhz` in the source tree).

## Reproducing

From `OpenRoadUbuntu/` (ic-design container through `./run.sh`):

```sh
bash work/chaotic_rng/layout/gen/macro_checks.sh        # analogue macro: build, DRC, LVS, abstract
bash work/chaotic_rng/layout/pex/run_pex.sh             # analogue extraction (netgen-checked)
bash work/chaotic_rng/pnr/prepare_netlist.sh            # verified gate netlist for ORFS
./run.sh bash -lc 'cd $ORFS_HOME/flow && make WORK_HOME=/work/chaotic_rng/pnr/run DESIGN_CONFIG=/work/chaotic_rng/pnr/config.mk'
bash work/chaotic_rng/pnr/signoff.sh                    # CDL, LVS, DRC, antenna, abstract
cd work/chaotic_rng
python3 scripts/validate_post_route.py --stage          # routed netlist vs RTL, 3-corner STA, SDF simulation
                                                        # (SDF wire delays need Icarus Verilog >= 13 on PATH; the
                                                        #  image's 12.0 falls back to cell delays only)
python3 scripts/validate_digital_system.py --corners typical ff ss --clock-ns 50 --analog-netlist layout/pex/chaotic_rng_analog_pex.spice   # closed-loop replay, post-layout
python3 scripts/study_mu_control.py --stage all         # revision 12 mu control (bias, pulse, maps, post-layout)
python3 scripts/study_rev13.py --stage tune|lsb|mvcode|t2|cal|verify   # revision 13 calibration and closed loop
python3 scripts/study_fold_offset.py --stage ...        # revision 13 design study (resizing, peak trim)
python3 pnr/package.py                                  # this directory
```
"""
    (OUT / "README.md").write_text(readme)
    sums = []
    for f in sorted(OUT.rglob("*")):
        if f.is_file() and f.name != "SHA256SUMS":
            sums.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(OUT)}")
    (OUT / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print(json.dumps(dict(out=str(OUT), size_um=[w, h], signal_pins=len(signal), power_pins=len(power),
                          boundary_shapes=len(rows), drc=counts(drc), antenna=counts(ant), lvs=lvs,
                          setup_ws=setup_ws, hold_ws=hold_ws, fmax=fmax)))


if __name__ == "__main__":
    main()
