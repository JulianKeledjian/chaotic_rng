# gLayout functional trial: generate GF180 primitives and write GDS.
from glayout.flow.pdk.gf180_mapped import gf180_mapped_pdk as pdk
from glayout.flow.primitives.fet import nmos, pmos
from glayout.flow.blocks.elementary.diff_pair import diff_pair
from glayout.flow.blocks.elementary.current_mirror import current_mirror
from glayout.flow.primitives.via_gen import via_stack
import gdsfactory as gf, numpy
pdk.gds_write_settings.precision = 1e-9  # PDK DRC requires DBU 0.001 um
print("gdsfactory", gf.__version__, "numpy", numpy.__version__)
cells = {
    "nmos": nmos(pdk, width=4, length=0.28, fingers=2),
    "pmos": pmos(pdk, width=4, length=0.28, fingers=2),
    "diff_pair": diff_pair(pdk, width=4, length=0.28, fingers=2),
    "current_mirror": current_mirror(pdk, numcols=2),
    "via_stack": via_stack(pdk, "met1", "met4"),
}
for name, c in cells.items():
    c.name = name
    c.write_gds(f"/work/chaotic_rng/layout/glayout_trial/{name}.gds")
    print("wrote", name, c.bbox if hasattr(c, "bbox") else "")
