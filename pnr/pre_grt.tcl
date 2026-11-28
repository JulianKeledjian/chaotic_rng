# Analogue observation nets: never buffered or resized (and the resizer cannot
# build a tree for these edge-pin-to-macro-pin nets).
set_dont_touch [get_nets {VRP VCM VRN BN BP BT}]
