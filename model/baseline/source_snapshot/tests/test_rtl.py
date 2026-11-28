import pathlib, subprocess, sys, tempfile
root=pathlib.Path(sys.argv[1])
with tempfile.TemporaryDirectory(prefix='rng-rtl-') as t:
    exe=pathlib.Path(t)/'rtl'
    subprocess.run(['iverilog','-g2012','-o',str(exe),str(root/'rtl/arithmetic.sv'),str(root/'rtl/test_arithmetic.sv')],check=True)
    subprocess.run(['vvp',str(exe)],check=True)

with tempfile.TemporaryDirectory(prefix='rng-sng-') as t:
    exe=pathlib.Path(t)/'sng'
    subprocess.run(['iverilog','-g2012','-o',str(exe),str(root/'rtl/arithmetic.sv'),str(root/'rtl/test_sng.sv')],check=True)
    subprocess.run(['vvp',str(exe)],check=True)
with tempfile.TemporaryDirectory(prefix='rng-sc-') as t:
    exe=pathlib.Path(t)/'sc'
    subprocess.run(['iverilog','-g2012','-o',str(exe),str(root/'rtl/arithmetic.sv'),str(root/'rtl/test_sc.sv')],check=True)
    subprocess.run(['vvp',str(exe)],check=True)
