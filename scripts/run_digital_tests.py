#!/usr/bin/env python3
"""Compile and test the digital implementation against independent arithmetic."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from build_analog_netlist import ROOT
from digital_reference import vectors


def run(command, log, timeout=90):
    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=timeout)
    log.write_text(result.stdout+result.stderr)
    if result.returncode:
        raise RuntimeError(f"failed: {' '.join(map(str,command))}\n{log.read_text()[-6000:]}")
    return result.stdout


def main():
    output=ROOT/"results/digital"
    output.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix="run_",dir=output))
    vector_file=work/"vectors.txt"
    count=vectors(vector_file)
    results=[]
    for top in ("tb_correction","tb_config","tb_digital_top","tb_rev8"):
        executable=work/(top+".vvp")
        run(["iverilog","-g2012","-s",top,"-o",str(executable),"-c","rtl/digital/files.f",
             f"tests/rtl/{top}.sv"],work/(top+"_compile.log"))
        stdout=run(["vvp",str(executable),f"+vectors={vector_file}"],work/(top+".log"),timeout=900)
        if "PASS " not in stdout: raise RuntimeError("test did not report PASS")
        print(stdout.strip())
        results.append(dict(name=top,passed=True,output=stdout))
    # Revision 11 pipelining against the frozen revision-10 RTL (tests/rtl/ref_rev10):
    # lockstep on every output without overlap, per-acquisition records with overlap.
    executable=work/"tb_pipeline_equiv.vvp"
    run(["iverilog","-g2012","-s","tb_pipeline_equiv","-o",str(executable),"-c","rtl/digital/files.f",
         "-c","tests/rtl/ref_rev10/files.f","tests/rtl/tb_pipeline_equiv.sv"],work/"tb_pipeline_equiv_compile.log")
    stdout=run(["vvp",str(executable),"+configs=30","+overlap=8","+seed=7"],work/"tb_pipeline_equiv.log",timeout=1800)
    if "PASS " not in stdout: raise RuntimeError("tb_pipeline_equiv did not report PASS")
    print("\n".join(l for l in stdout.splitlines() if l.startswith(("lockstep","PASS"))))
    results.append(dict(name="tb_pipeline_equiv",passed=True,output=stdout))
    run(["verilator","--lint-only","-Wall","-Wno-UNUSEDSIGNAL","-Wno-UNUSEDPARAM",
         "-Wno-PINCONNECTEMPTY","--top-module","chaotic_rng_digital_top","-f","rtl/digital/files.f"],work/"lint.log")
    source_paths=[ROOT/p for p in (ROOT/"rtl/digital/files.f").read_text().splitlines()]
    source_paths += sorted((ROOT/"tests/rtl").glob("*.sv"))+sorted((ROOT/"tests/rtl/ref_rev10").glob("*.sv"))
    source_paths += [Path(__file__),ROOT/"scripts/digital_reference.py"]
    report=dict(passed=True,run_directory=str(work),arithmetic_vectors=count,tests=results,
                sources={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_paths})
    (work/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    (output/"latest.json").write_text(json.dumps(report,indent=2)+"\n")
    print(f"PASS lint; report: {work/'summary.json'}")


if __name__=="__main__": main()
