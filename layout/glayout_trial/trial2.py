import sys; sys.path.insert(0, "/work/docker_helper")
from glayout_gf180 import pdk, write_gds
from glayout.flow.primitives.fet import nmos
from glayout.flow.blocks.elementary.diff_pair import diff_pair
from glayout.flow.blocks.elementary.current_mirror import current_mirror
for name, c in {"nmos": nmos(pdk, width=4, length=0.28, fingers=2), "diff_pair": diff_pair(pdk, width=4, length=0.28, fingers=2),
                "current_mirror": current_mirror(pdk, numcols=2)}.items():
    c.name = name
    print(name, write_gds(c, f"/work/chaotic_rng/layout/glayout_trial/{name}.gds"))
