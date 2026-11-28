# Feasibility probe: headless netlist import + auto-placement of one macro block.
#   QT_QPA_PLATFORM=offscreen klayout -e -z -nc -r probe_place.py  (inside ic-design)
import os, sys, time, pya
sys.path.insert(0, os.path.expanduser("~/.klayout/salt/gf180_netlist_layout/python"))
from gf180nl import placer
from gf180nl import autoplace as AP
NET = "/work/chaotic_rng/netlists/digital_gf180mcu/components"
OUT = "/work/chaotic_rng/layout"
block = os.environ.get("BLOCK", "STRONGARM_AP")
layout = pya.Layout(); layout.dbu = 0.001
layout.technology_name = "gf180mcu"
t = time.time()
rep = placer.import_netlist(layout, placer.ImportOptions(netlist=f"{NET}/{block}.spice", top=block, cell_name=block))
print("import:", rep.summary(), f"{time.time()-t:.1f}s")
for name, why in rep.skipped[:10]: print("  skipped", name, why)
for n in rep.warnings[:5]: print("  warning", n)
t = time.time()
ap = placer.autoplace(layout, rep.cell, AP.Options())
print("autoplace:", ap.summary(), f"{time.time()-t:.1f}s")
bb = rep.cell.dbbox(); print(f"bbox {bb.width():.1f} x {bb.height():.1f} um, instances {rep.cell.child_instances()}")
layout.write(f"{OUT}/{block}_placed.gds"); print("wrote", f"{OUT}/{block}_placed.gds")
