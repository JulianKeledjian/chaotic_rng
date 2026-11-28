import csv, pathlib, subprocess, sys, tempfile
binary, root = map(pathlib.Path, sys.argv[1:])
with tempfile.TemporaryDirectory(prefix='rng-protocol-') as tmp:
    tmp = pathlib.Path(tmp)
    for arch in range(10):
        cfg = tmp/'case.yaml'
        cfg.write_text('samples: 64\ntraining: 32\nstream: 16\nnoise: off\n')
        for exe, label in [('rng_reference', 'ref'), ('rng_experiments', 'ams')]:
            subprocess.run([str(binary/exe), '--config', str(cfg), '--arch', f'A{arch}', '--out', str(tmp/label)], check=True, capture_output=True)
        with (tmp/'ref.csv').open() as a, (tmp/'ams.csv').open() as b:
            ra, rb = list(csv.DictReader(a)), list(csv.DictReader(b))
        assert len(ra) == len(rb) == 64
        for i, (a,b) in enumerate(zip(ra,rb)):
            for k in a:
                assert abs(float(a[k])-float(b[k])) < 1e-12, (arch,i,k,a[k],b[k])
print('All ten architectures: DE/TDF and portable reference agree on every trace field')
