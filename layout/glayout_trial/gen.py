from glayout_gf180 import pdk, write_gds
from glayout.flow.blocks.elementary.diff_pair import diff_pair
c = diff_pair(pdk, width=4, length=0.28, fingers=2); c.name = "diff_pair"
print("wrote cell", write_gds(c, "diff_pair_img.gds"))
