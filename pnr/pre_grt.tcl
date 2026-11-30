# Analogue observation nets: never buffered or resized (and the resizer cannot
# build a tree for these edge-pin-to-macro-pin nets). Revision 12 adds the
# external reference input VREF_EXT and the bandgap monitor VBG.
set_dont_touch [get_nets {VRP VCM VRN BN BP BT VREF_EXT VBG}]
