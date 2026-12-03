# CHAOTIC_RNG_ANALOG layout (GF180MCU-D, 3.3 V, 5 metals, MIM-B)

## Post-layout fixes and guard ring (2026-11-28)

`pass4/` was regenerated after parasitic extraction (`pex/run_pex.sh`, Magic,
netgen-checked against the LVS reference). The netlist is unchanged; only the
layout changed. The first extraction showed a coarse-comparator offset of
about −95 mV and a ±35 mV fold-direction error in the return map. In closed
loop that map escapes.

| Change | Cause found in the extraction |
|---|---|
| **80 pins instead of 95.** The 15 internal nodes (B0P..B1N, HS, H, D, LP/LN, W, B_CM) are labelled on their own Metal2 wiring, not routed to edge pads (the hard macro leaves them open). | 10–90 µm pad stubs ran beside control lines, e.g. B0N beside W1B for 87 µm (3.9 fF into a 0.6 pF bank) and H_P beside PHI_L for 80 µm. |
| **DAC slices alternate `LP NC LN NC` / `LN NC LP NC`** (8×32 vs 7×32+31 units). | The first net of a chain gets the nearest bar row and the end strip, so LN carried about 145 µm² more Metal1. The result was 211 vs 186 fF and about 50 mV of coarse offset. |
| **Coupling-aware routing** (`router.set_classes`). Wires of switching nets (the 72 controls, latch outputs, one-shot outputs) never take the track beside a high-impedance analogue net, and vice versa. | Long parallel runs on adjacent tracks. |
| **Latch keep-out** (`router.add_keepout`, Metal2/3). Switching lines without a terminal in the latch's input, regeneration, precharge and transmission-gate rows route around them. | The tail enables (A left, B right) crossed those rows. E_BL put 0.55 fF into ON and E_AH 0.19 fF into OP, kicking OP/ON unequally at every decision. |
| **p+ substrate guard ring** under the VSS ring: 1 µm diffusion and Metal1, tied to the ring by Via1–Via3 stacks every 16 µm. | None. This keeps substrate current from the digital logic out of the core. |

Results:
- Checks: DRC 0, antenna 0, LVS match (flat and with the 80 + 2 pins).
- Extraction: 3,309 MOS fingers and 2,189 parasitic capacitors (3.37 pF).
- LP/LN: 201.6 / 200.0 fF.
- Return map, post-layout vs schematic (`results/post_layout/README.md`):
  - effective slope within +1.8 / +0.4 / −2.6 % at tt / ss / ff;
  - coarse offset about +3 mV (1–2 decisions near x = +2 mV);
  - a remaining ±8 mV fold-direction term (bank and control crossings, which
    the router cannot avoid).
- Iterated with noise, the post-layout map stays bounded at every corner,
  e.g. −55..+54 mV at typical against −32..+49 mV in the schematic.

`build.py -rd diag_labels=1` writes `out/CHAOTIC_RNG_ANALOG_diag.gds`, with
every internal net labelled, for coupling diagnosis (not delivered).

## Pass 4: revision 10 netlist, supply rings (2026-11-27)

`pass4/CHAOTIC_RNG_ANALOG.gds` is the macro for the revision-10 netlist. It
adds the FOLD_TIMER block (one-shot with power gate, 38 devices) and 0.6 pF
storage banks, and moves the integrator onto the gated PHI_UG/ACT_UG nets.
There are 97 pins: 95 signal pads on Metal3 at the edge, plus VDD/VSS as rings.

| Check | Result |
|---|---|
| PDK KLayout DRC (all decks except density and antenna) | **0 violations** |
| Antenna deck | **0 violations** |
| LVS (flat, combine) | **match** |
| LVS with top-level pins | **match, 97/97 pins** (VDD/VSS taken from the Metal5 ring labels) |
| Block-level DRC/LVS of the changed blocks (XTMR, XBANK, XINT) | 0 DRC, match |

| | Pass 3 | **Pass 4** |
|---|---:|---:|
| Macro | 291.6 × 274.0 µm | **370.8 × 294.0 µm (109,015 µm²)** |
| Devices | 242 | 280 (229 MOS, 4 + 6 dummy MIM, 9 antenna diodes) |
| Nets routed | 168 | 193 |
| Supply | VDD/VSS routed as signals to edge pads | **Rings**: VSS inner (4–7 µm from the core), VDD outer (9–12 µm), 3 µm wide. Horizontal sides on Metal5, vertical sides on Metal4, with Via4 arrays at the corners. Metal5 taps every 16 µm, and the Metal4 sides are router terminals, so every supply terminal is routed to its nearest ring point. Each ring leaves on 3 µm Metal5 stubs at 30 % and 70 % of the height on the left and right edges; the inner ring's stubs cross the outer ring's Metal4 sides. At chip level these are the analogue supply (VDDA/VSSA). |

Abstracts (`gen/abstract.py`; pin ANTENNAGATEAREA / ANTENNADIFFAREA from the extraction in `pex/`, so run
`build/pex.sh` first after a layout change) are in `pass4/`, 371.06 × 294.0 µm:
- `CHAOTIC_RNG_ANALOG.gds`: origin at (0, 0), with PR_bndry and an ISOSUB (23/5) LVS marker over the whole macro.
  - ISOSUB makes the macro's substrate extract as its own VSS (VSSA at chip level) instead of the global SUB, so the chip's digital VSS stays a separate net.
  - The nine right-side pads, 0.26 µm short of the boundary, are extended to it on Metal3.
  - DRC 0; LVS with top-level pins: match.
- `.lef`: 95 Metal3 signal pins (72 INPUT, LATCH_P/N OUTPUT, 21 INOUT/ANALOG), all flush with the boundary.
  - VDD/VSS are POWER/GROUND on the ring sides and edge stubs.
  - OBS covers the whole macro on Metal1/2/4/5, and on Metal3 everywhere except the pads.
  - Top-level wires therefore reach each pad from outside the edge, instead of running in the pad band beside the macro's own Metal3 (that caused M3.2a in the chip).
- `.spice`: the LVS reference; VDD and VSS are its last two ports.
- `.lib`: timing-free black box.

`gen/macro_checks.sh` rebuilds the macro and runs every check above.

New block `XTMR` (57.0 × 55.1 µm), with matching built in:
- comparator pair (VCM / RAMP) and PMOS mirror interdigitated ABBA;
- tail and power-gate switch on one diffusion;
- ramp MIM and its three trim MIMs in one row, beside the 38.65 µm poly ramp resistor.

`XBANK` grows to 88.8 × 74.3 µm (17.13 µm capacitor plates, dummies to match).

## Pass 3: routed, DRC-, antenna- and LVS-clean (2026-11-22)

`pass3/CHAOTIC_RNG_ANALOG.gds` is the complete analogue macro: the segmented
trim DAC (top 4 bits thermometer), 1 pF reference decoupling, every device
routed, and 92 labelled pins on Metal3 pads around the edge.

| Check | Result |
|---|---|
| PDK KLayout DRC (all decks except density) | **0 violations** |
| Antenna deck | **0 violations** (9 antenna diodes on the small-gate DAC controls) |
| PDK KLayout LVS (flat, combine) | **match** |
| LVS with top-level pins | **match, 92/92 pins**. A negative test (one latch input drain swapped) fails as it should. |
| Density deck | not met: metal and poly density need fill, added at chip level |
| Per-block DRC and LVS (each block routed on its own) | all 7 blocks: 0 DRC, match |

| | Pass 2 (placement only) | **Pass 3** |
|---|---:|---:|
| Macro | 654 × 595 µm = 389,297 µm² | **291.6 × 274.0 µm = 79,898 µm² (−79 %)** |
| Routed | no | yes: 168 nets |
| Reference decoupling | 3 × 100 pF | 3 × 1 pF (user limit) |
| Devices (netlist) | 152 MOS | 242 primitive devices (196 MOS instances), 216 placed cells |

### Blocks (µm)

| Block | Size | Matching |
|---|---|---|
| XDAC (segmented trim DAC) | 110.8 × 154.1 | Each slice is a row of shared-NC switch, dump and unit-source finger chains. The 15 thermometer segments are ordered for symmetric switching around the binary row (T0 just above, T1 just below, alternating outwards). The antenna diode row sits at the centre. |
| XBIAS | 278.2 × 96.2 | Reference-ladder resistors RRP/RRN interleaved. XMBT is 1,024 × 1 µm fingers (16 chains of 64), the same unit as the DAC current sources. Three reference buffers. Six 1 pF MIMs. |
| XLATCH | 41.0 × 75.1 | Input quad in common-centroid order MAP MBP / MBN MAN, with the inputs alternating. Regeneration, precharge, TG and inverter devices mirror-symmetric about the latch axis. CLP/CLN MIMs between dummies. |
| XBANK | 57.5 × 59.9 | Storage caps as a cross-quad (B0P/B1N over B1P/B0N) with a dummy column on each side. P and N switches mirrored. |
| XINT | 40.7 × 49.5 | CM load as an ABBA chain. Signal and reference pairs on shared-drain chains. P and N sides mirrored. |
| XBUFP, XBUFN (and the three in XBIAS) | 20.4 × 32.7 | PMOS mirror and NMOS differential pair each ABBA-interdigitated (4 + 4 fingers). |

## How it is built (`gen/`)

Programmatic generator, run in KLayout inside the ic-design container:

```sh
./run.sh bash -lc 'QT_QPA_PLATFORM=offscreen klayout -e -z -nc -r /work/chaotic_rng/layout/gen/build.py -rd target=TOP'
work/chaotic_rng/layout/gen/check.sh CHAOTIC_RNG_ANALOG          # DRC + LVS
work/chaotic_rng/layout/gen/lvs_pins.sh CHAOTIC_RNG_ANALOG pins  # LVS with top-level pins
```

`target=XDAC` (or any block) builds and routes one block with its external
nets on edge pads, for block-level DRC/LVS.

- `netlist.py` flattens `netlists/digital_gf180mcu/chaotic_rng_analog.spice`
  into 242 primitive devices. It is also the source of the LVS reference
  (`pass3/CHAOTIC_RNG_ANALOG.spice`).
- `prim.py` holds the primitives, all PDK PCells (`gf180mcu_klayoutapi`):
  - **MOS finger chain:** nfet/pfet with a bulk tie. Every source/drain strip
    and gate finger can carry its own net, which gives single devices,
    multi-finger devices, ABBA pairs and shared-diffusion stacks. Gates are
    contacted above the diffusion and strips extended below, each net onto
    its own Metal2 bar on a routing-grid row.
  - **Poly resistor:** `ppolyf_u_high_Rs_resistor`; the PCell's `w` is the
    extracted length.
  - **MIM-B capacitor.** The bottom plate is extended and contacted only from
    Metal5 through Via4 (MIMTM.10). Both plates leave on Metal5 and drop to
    Metal4 pins outside the 1.2 µm keep-out around the virtual plate
    (MIMTM.1).
  - **`diode_nd2ps` antenna diode** inside LVPWELL. The LVS deck extracts it
    only there.
- `router.py`: a grid router (0.8 µm pitch) on Metal2 (horizontal), Metal3
  (vertical) and Metal4 (horizontal), with A* tree growth per net. Clearance
  comes from the real shapes: a node is usable only if every other net's
  metal is ≥ 0.53 µm away. Wires and via pads are 0.46 µm, so there are no
  notches. Metal4 is kept out of MIM areas and Metal3 out from under them.
- `blocks.py`: per-block placement recipes with the matching above. Every
  netlist device must be used exactly once.
- `place.py`: rows on the grid, merged n-well per PMOS row, MIM spacing.
- `build.py`: floorplan, pin pads, routing, labels, LVS reference netlist.
- `test_small.py` and `test_diode.py`: small regression cells for the
  primitives.

## Differences from the simulation netlist

- **Reference decoupling: 1 pF each on VRP/VCM/VRN** (was 100 pF),
  following the user's limit. This is in the netlist itself
  (`configs/digital_system.json`) and was re-verified electrically: GF180
  block regression 25/25 and RTL↔SPICE replay 20/20 across five corners. The
  latch fixture's DACs now dump into a buffered copy of VCM. With 1 pF, the
  fixture's 30 DACs (about 400 µA) overloaded the reference; the macro has
  one DAC (13 µA).
- **Layout-only devices, included in the LVS reference:**
  - 6 dummy MIM capacitors, both plates on VSS (latch CL pair, bank cross-quad).
  - 9 `diode_nd2ps_03v3` antenna diodes, 4 µm² each, reverse-biased from VSS
    to SP0–SP3, SN0–SN3 and ET. They add about 4 fF to digital control
    inputs. Not in the simulation netlist.

## Not done

- **Metal fill and density:** chip-level.
- **Parasitic extraction:** PEX back into the SPICE regression is the next
  check, especially for LP/LN, H_P/H_N and the bank nodes.
- **Floorplan:** block boxes fill about 66 % of the macro. The space below
  the latch column and above the bias resistors could be recovered (perhaps
  15 %) by re-flowing the bias block.
- **Power:** VDD and VSS are routed like signals at 0.46 µm. The largest DC
  currents are about 0.1 mA per reference buffer; there is no power grid or
  ring for chip integration yet.

# History: placement-only passes 1 and 2 (superseded by pass 3)

Placement-level layout of the analogue macro (GF180MCU-D, 3.3 V, variant D:
5 metal layers, MIM option B). Every device is a PDK PCell with its netlist
size. **Nothing is routed yet**, so full LVS cannot match. Instead, devices
are checked against the netlist by type and size.

## Reproduce (inside the container, from `OpenRoadUbuntu/`)

```sh
./run.sh bash -lc 'cd /work/chaotic_rng/layout && QT_QPA_PLATFORM=offscreen klayout -e -z -nc -r build_layout.py -rd pass=2'
make drc GDS=work/chaotic_rng/layout/pass2/CHAOTIC_RNG_ANALOG.gds TOP=CHAOTIC_RNG_ANALOG
python3 work/chaotic_rng/layout/label_terminals.py work/chaotic_rng/layout/pass2/CHAOTIC_RNG_ANALOG.gds CHAOTIC_RNG_ANALOG
make lvs GDS=work/chaotic_rng/layout/pass2/CHAOTIC_RNG_ANALOG_labelled.gds \
         NETLIST=work/chaotic_rng/netlists/digital_gf180mcu/components/CHAOTIC_RNG_ANALOG.spice TOP=CHAOTIC_RNG_ANALOG
python3 work/chaotic_rng/layout/compare_devices.py pass2
```

## How it is built (`build_layout.py`)

Layout hierarchy matches the netlist (7 instances, 6 block cells):

| Block | Method |
|---|---|
| STRONGARM_AP, STORAGE_BANKS, INTEGRATION_CMFB, UNITY_BUFFER (×2) | gf180_netlist_layout plugin: import → PCells → anneal to minimise flight-line crossings |
| BIAS_REFS_V4 | Plugin for 48 ordinary devices. `XMBT` (m = 1024, W = 1 µm) is a 16 × 8 array of 8-finger nfets. Pass 2 also packs the 33 reference decoupling MIM segments into a 6 × 6 array, two columns per reference net |
| BINARY_TRIM_DAC | Plugin-placed unit slice (4 devices) and fixed cell, arrayed 32 × 16: 511 slices (bit *k* gets 2^k) plus 1 fixed |
| Top | Floorplan of the 7 instances |

## Results

| | Pass 1 | Pass 2 (iteration) |
|---|---:|---:|
| Macro bounding box | 862 × 768 µm = 662,353 µm² | **654 × 595 µm = 389,297 µm² (−41 %)** |
| Block-box fill of the macro box | 70 % | 86 % |
| Weighted top-level HPWL (H/HS/LP/LN/D/W nets ×3) | 14,804 µm | **5,618 µm (−62 %)** |
| PDK DRC (all decks except density and antenna) | 1,056 × `via4_OFFGRID` | **0 violations** |
| Units placed (netlist: 3,259) | 3,259 | 3,259 |
| Device sizes vs netlist (nfet/pfet W per L, poly R L/W, MIM area) | match (MIM area within rounding) | **exact match** |
| DAC bit centroid offset, bits 1–8 (unit pitches) | 2.0 – 15.9 | **0.000** |
| DAC bit 0 / fixed cell offset | 17.2 | 0.7 (innermost pair) |
| Bias core (without decoupling) | 536 × 620 µm | 223 × 107 µm |
| Flight-line crossings latch / banks / integrator / bias | 11 / 33 / 6 / 12 | 13 / 27 / 7 / 7 |

Images: `passN/top.png`, `passN/dac.png`, `passN/latch.png`. Metrics:
`passN/metrics.json` and `passN/device_comparison.json`.

## What the iteration changed

1. **Passive dimensions on the manufacturing grid.** The netlist generator
   (`scripts/gf180_port.py`) now snaps MIM plate sides and poly-resistor
   lengths to 10 nm. The change in value is at most 0.13 % (the 5.2567 µm
   plate became 5.26 µm). That removed all 1,056 `via4_OFFGRID` errors and
   made the drawn MIM area equal the netlist exactly. The netlist was rebuilt
   and re-validated electrically; see the end of this file.
2. **Common-centroid DAC.** Unit slices are assigned in point-symmetric pairs,
   dealt across bits in proportion to their size. Each bit from 1 to 8 has its
   centroid exactly at the array centre and spans the whole array (RMS radius
   about 10.3 pitches for bits ≥ 3), so linear gradients cancel for every bit.
3. **Packed reference decoupling.** The plugin's shelf packing spread the 33
   decoupling segments with large gaps. A dedicated 6 × 6 array (2 µm gaps)
   shrank the bias block, and with it the macro by 41 %.
4. **Floorplan search.** Shelf packings over all block orders, minimising
   weighted HPWL plus area and aspect-ratio terms. The DAC now sits next to
   the latch, which shortens the LP/LN trim nets, and the signal blocks form
   one row.

## Findings

- **KLayout LVS drops completely floating devices.** Unrouted pfets (own
  n-well) and MIM capacitors vanish from the extracted netlist, while nfets
  and resistors survive through their substrate terminal.
  `label_terminals.py` labels those terminals in a verification copy so their
  sizes can be checked before routing. The labelled copy is not for tape-out.
- **MIM model name.** KLayout's deck extracts `cap_mim_2f0fF`, while the
  macro netlist uses the simulation model `cap_mim_2f0_m4m5_noshield`. Full
  LVS will need an alias in the schematic netlist or the deck.
- **The `gf180mcu` (gdsfactory) PCell library is unusable** with
  gdsfactory 9: it gives empty cells with blank names, which break GDS
  reading. Everything here uses `gf180mcu_klayoutapi`.
- **The plugin auto-placer ignores matching.** Latch input pairs and buffer
  pairs are not symmetric yet.

## Next iteration (not done)

1. Fill the empty notch above the bias core, about 220 × 310 µm left of the
   decoupling array. Moving the signal row into it would cut the area roughly
   a further 15 %.
2. Matched placement: latch anti-parallel pairs common-centroid, BUFP/BUFN
   mirrored about the latch axis, the two banks symmetric.
3. Routing: supply rails and guard rings, then signal routing per block, then
   top-level routing. After that, full LVS with the MIM alias, then PEX into
   the SPICE regression.

## Electrical re-validation of the grid-snapped netlist

After the passive snap, the netlist was rebuilt with
`scripts/build_digital_system.py` and the component netlists with
`scripts/split_analog_netlist.py` (15 components, 152 MOS).

| Check | Result |
|---|---|
| GF180 block regression, 5 MOS corners (`results/gf180_blocks/run_zkk4ha2g`) | **25/25 pass** |
| Fold at typical: peak and slope | 48.0 mV and 1.4441 (before: 48.0 mV and 1.4442) |
| Coarse comparator threshold | +1.5 to +2.0 mV, unchanged |
| RTL ↔ SPICE replay at typical, modes 1–3 (`results/digital_system/run_bz3h_pdw`) | **4/4 pass** |

The twin calibration (`results/calibration`) was fitted on the pre-snap
netlist. With a value change of at most 0.13 %, it was not re-run.
