"""The implementation twin must reproduce every digital_reference.py vector."""
import pathlib, subprocess, sys, tempfile
build, model = map(pathlib.Path, sys.argv[1:3])
sys.path.insert(0, str(model.parent / "scripts"))
from digital_reference import vectors
with tempfile.TemporaryDirectory() as d:
    path = pathlib.Path(d) / "vectors.txt"
    count = vectors(path)
    out = subprocess.run([str(build / "rng_impl"), "--vectors", str(path)], capture_output=True, text=True)
    print(out.stdout, out.stderr)
    assert out.returncode == 0, "twin mismatch"
    assert f"{count} reference vectors" in out.stdout, (count, out.stdout)
