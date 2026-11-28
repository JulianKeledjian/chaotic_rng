# Tap cells every 20 um (checkerboard): DF.13_MV / DF.14_MV require every PCOMP
# within 15 um of an N-well tap and every NCOMP within 15 um of a substrate
# tap; the 9-track cells are tapless. The platform default (100 um) violates
# them (11,885 DF.13_MV markers in the first run).
tapcell \
  -distance 20 \
  -tapcell_master $::env(TIE_CELL) \
  -endcap_master $::env(ENDCAP_CELL)
