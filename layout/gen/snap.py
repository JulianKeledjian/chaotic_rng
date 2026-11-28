# Render PNGs of the macro (KLayout LayoutView, PDK layer properties).
import pya, os
gds = "/work/chaotic_rng/layout/gen/out/CHAOTIC_RNG_ANALOG.gds"
lyp = os.path.join(os.environ["PDK_ROOT"], os.environ["PDK"], "libs.tech/klayout/tech/gf180mcu.lyp")
out = "/work/chaotic_rng/layout/gen/out"
v = pya.LayoutView()
v.load_layout(gds, True)
v.load_layer_props(lyp)
v.max_hier()
v.set_config("background-color", "#ffffff")
v.set_config("grid-visible", "false")
v.set_config("text-visible", "false")
cv = v.cellview(0)
bb = cv.cell.dbbox()
def shot(name, box, w, h):
    v.zoom_box(box)
    v.save_image(f"{out}/{name}.png", w, h)
shot("top", bb.enlarged(5, 5), 1600, int(1600 * bb.height() / bb.width()))
