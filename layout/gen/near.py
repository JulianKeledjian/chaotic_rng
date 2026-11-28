import sys, klayout.db as db
ly = db.Layout(); ly.read(sys.argv[1]); top = ly.top_cell()
x, y, r = map(float, sys.argv[2:5])
win = db.DBox(x - r, y - r, x + r, y + r)
for li in ly.layer_indexes():
    info = ly.get_info(li)
    if (info.layer, info.datatype) not in [(46, 0), (75, 0), (41, 0), (81, 0), (40, 0), (117, 5)]:
        continue
    it = top.begin_shapes_rec_touching(li, win)
    out = []
    while not it.at_end():
        b = it.shape().dbbox().transformed(it.dtrans()); out.append(f"({b.left:.3f},{b.bottom:.3f};{b.right:.3f},{b.top:.3f})"); it.next()
    print(info.layer, info.datatype, len(out), " ".join(out[:8]))
