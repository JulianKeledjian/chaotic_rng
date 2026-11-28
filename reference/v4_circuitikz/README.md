# Single-latch DFE schematic - S4 consolidated views

S4 is a schematic-layout revision of the S3 transistor topology. It does not
introduce another analogue latch or change the controller timing or RTL.

## Sheets

1. **Complete analogue system (A0 landscape, 1189 x 841 mm).** Both storage
   banks and all 12 transmission gates, both state-isolation buffers, the entire
   latch and both anti-parallel pairs, all six selectable tail branches,
   integration switches, common-mode circuitry, and all nine trim-DAC slices
   plus the balancing unit appear on one sheet. Only digital logic is drawn as
   abstract blocks, with named input/output ports. The principal H+/H- and D+/D-
   signal paths are physically wired. Other repeated labels are same-sheet nets.
2. **StrongARM latch detail (A2 landscape, 594 x 420 mm).** One continuous,
   conventional top-to-bottom drawing: supply and PMOS regeneration at the top,
   cross-coupled NMOS regeneration, sensing/reset nodes, route switches, both
   differential input pairs, and both complete selectable tails below. The four
   reset transistors are wired directly to their nodes. The output inverters
   and sensing-node capacitors are included. This is an enlarged view of the
   SAME circuit on sheet 1, not a second physical latch.
3. **Bias and reference generation (A2 landscape).** B_N, B_P, B_T, the reference
   ladder, and all three transistor-level reference buffers appear together.
   Only VDD/VSS remain external analogue supplies.

## Build

A TeX distribution with pdfLaTeX, CircuitikZ, TikZ, geometry, pdfpages, lmodern,
amsmath and the usual LaTeX packages is required. No raster images are used in
any of the schematic PDFs. From the directory containing this README:

```sh
sh build.sh
```

This builds the three individual sheet PDFs and `single_latch_dfe_s4.pdf`.

Edit `circuits/latch.tex` to modify the latch. Both sheet 1 and sheet 2 include
that SAME source file, so the two drawings cannot silently diverge. The other
analogue subcircuits are similarly editable CircuitikZ source files.

`rtl/` contains the unchanged S3 companion modules. Their inclusion does not
imply that technology-mapped synthesis or timing closure has been completed.

## Drawing conventions

- Solid dots indicate electrical junctions. Crossing lines without dots are
  separate nets; selected crossings use a small white break for clarity.
- NMOS bodies are at VSS; PMOS wells are at VDD unless an isolated-well design
  is explicitly developed later. Body connections follow that sheet convention.
- H+ and H- are the buffered held-state voltages. Pair A is normal; pair B has
  reversed gate connections. 'Negative gm' means the reversed differential
  transfer at the shared output-current nodes, not a negative intrinsic gm.
- D+/D- are the common pair-current nodes. LP/LN are latch sensing nodes.
  OP/ON are regenerative outputs, followed by the displayed CMOS inverters.
- All same-name labels on a sheet are electrically connected; cross-sheet
  bias/reference names join sheets 1 and 3. No hidden analogue op-amp or current
  source blocks are used on the complete analogue sheet.
- MOS symbol counts are before transistor-width / parallel-unit multiplicities
  in current mirrors and the binary-weighted DAC.

## Validation boundary

The drawings were compiled with pdfLaTeX, rendered and visually inspected.
The latch was also checked with the independent Poppler renderer. All three
individual PDFs have exactly one page, with no LaTeX overfull-box or missing-
character warnings. Device-symbol inventories and unchanged RTL file hashes
are recorded in `checks.json`.

No new SPICE simulation, transistor sizing, noise qualification, analogue
stability analysis, RTL synthesis, or Shannon-entropy validation was performed
for this layout-only revision. Prior behavioural results do not establish the
performance of these unsized transistor circuits. Effective gm, common-mode
compliance, leakage, DAC currents, buffer settling and charge injection still
require the target PDK.
