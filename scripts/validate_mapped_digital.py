#!/usr/bin/env python3
"""Compare GF180 standard-cell functional simulation against the source RTL."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
from build_analog_netlist import ROOT
from run_digital_tests import run


def main():
    out=ROOT/"results/digital_synthesis_gf180"
    report=json.loads((out/"summary.json").read_text())
    report.pop("functional_equivalence",None)
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    for path,sha in report["sources"].items():
        if hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=sha:
            raise SystemExit("Mapped netlist is stale; rerun scripts/synth_digital.py --gf180")
    original=(out/"digital_synth.v").read_text()
    if hashlib.sha256(original.encode()).hexdigest()!=report["netlist_sha256"]:
        raise SystemExit("Mapped netlist hash changed; rerun synthesis")
    renamed,count=re.subn(r"\bmodule chaotic_rng_digital_top\b","module chaotic_rng_mapped",original)
    if count!=1:raise ValueError("missing or duplicate mapped top")
    (out/"mapped_for_test.v").write_text(renamed)
    manifest=json.loads((ROOT/"netlists/digital_gf180mcu/analog_manifest.json").read_text())
    models=Path(manifest["pdk_path"])/"libs.ref/gf180mcu_fd_sc_mcu9t5v0/verilog"
    command=["iverilog","-g2012","-DFUNCTIONAL","-s","tb_gate_equivalence",
             "-o",str(out/"equivalence.vvp"),"-c","rtl/digital/files.f",
             str(out/"mapped_for_test.v"),str(models/"primitives.v"),
             str(models/"gf180mcu_fd_sc_mcu9t5v0.v"),"tests/rtl/tb_gate_equivalence.sv"]
    run(command,out/"equivalence_compile.log")
    stdout=run(["vvp",str(out/"equivalence.vvp")],out/"equivalence.log",timeout=5400)   # rev 13: the start-up calibrations lengthen it
    if "PASS mapped" not in stdout:raise RuntimeError("missing success marker")
    report["functional_equivalence"]=dict(passed=True,output=stdout,
        scope="cycle comparison with GF180 functional models; no SDF delays",
        testbench_sha256=hashlib.sha256((ROOT/"tests/rtl/tb_gate_equivalence.sv").read_bytes()).hexdigest())
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    print(stdout.strip())


if __name__=="__main__":main()
