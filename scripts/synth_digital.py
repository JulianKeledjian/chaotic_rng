#!/usr/bin/env python3
"""Synthesize and structurally check the digital top with Yosys."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
from build_analog_netlist import ROOT


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gf180",action="store_true",help="map to installed 3.3 V GF180 standard cells")
    args=parser.parse_args()
    out=ROOT/("results/digital_synthesis_gf180" if args.gf180 else "results/digital_synthesis")
    out.mkdir(parents=True,exist_ok=True)
    files=(ROOT/"rtl/digital/files.f").read_text().splitlines()
    executable=shutil.which("yosys")
    env=os.environ.copy()
    if executable:
        command=[executable]
    else:
        runner=ROOT/"build/tools/bin/yowasp-yosys"
        if not runner.exists():
            raise SystemExit("Install yosys or: python3 -m pip install --target build/tools yowasp-yosys")
        command=[sys.executable,str(runner)]
        env["PYTHONPATH"]=str(ROOT/"build/tools")
        env["XDG_CACHE_HOME"]=str(ROOT/"build/tool_cache")
    commands=["read_verilog -sv "+" ".join(files),
              "hierarchy -check -top chaotic_rng_digital_top",
              "synth -top chaotic_rng_digital_top -flatten"+(" -noabc" if args.gf180 else "")]
    liberty=None
    if args.gf180:
        manifest=json.loads((ROOT/"netlists/digital_gf180mcu/analog_manifest.json").read_text())
        liberty=Path(manifest["pdk_path"])/"libs.ref/gf180mcu_fd_sc_mcu9t5v0/lib/gf180mcu_fd_sc_mcu9t5v0__tt_025C_3v30.lib"
        shutil.copy2(liberty,out/"cells.lib")
        lib=str((out/"cells.lib").relative_to(ROOT))
        commands += [f"dfflibmap -liberty {lib}",f"abc -liberty {lib}","clean",
                     f"read_liberty -lib {lib}"]
    commands += ["check -assert", "stat"+(f" -liberty {lib}" if args.gf180 else ""),
                 f"write_verilog -noattr {out.relative_to(ROOT)}/digital_synth.v",
                 f"write_json {out.relative_to(ROOT)}/digital_synth.json"]
    script=out/"synth.ys"
    script.write_text("\n".join(commands)+"\n")
    with (out/"yosys.log").open("w") as log:
        result=subprocess.run(command+["-T","-s",str(script.relative_to(ROOT))],
                              cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=300)
    if result.returncode:
        raise SystemExit((out/"yosys.log").read_text()[-5000:])
    design=json.loads((out/"digital_synth.json").read_text())
    cells={name:cell for name,cell in design["modules"]["chaotic_rng_digital_top"]["cells"].items()
           if cell["type"]!="$scopeinfo"}
    counts={}
    for cell in cells.values(): counts[cell["type"]]=counts.get(cell["type"],0)+1
    if any("LATCH" in name.upper() for name in counts):
        raise SystemExit("Unexpected inferred latch")
    report=dict(passed=True,scope=("GF180 3.3 V standard cells; no placement, parasitics or timing closure"
                                 if args.gf180 else "generic gates; not GF180 standard-cell PPA or timing closure"),
        cell_count=len(cells),cells=counts,
        sources={f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files})
    if liberty:
        report.update(liberty=str(liberty),liberty_sha256=hashlib.sha256(liberty.read_bytes()).hexdigest())
        if any(not name.startswith("gf180mcu_fd_sc_mcu9t5v0__") for name in counts):
            raise SystemExit("Unmapped logic remains")
        areas={name:float(area) for name,area in re.findall(
            r"cell\s*\(\s*([^\s)]+)\s*\)\s*\{\s*area\s*:\s*([\d.]+)",liberty.read_text())}
        report["summed_cell_area_um2"]=sum(areas[name]*count for name,count in counts.items())
    report["netlist_sha256"]=hashlib.sha256((out/"digital_synth.v").read_bytes()).hexdigest()
    (out/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    print(f"PASS synthesis: {len(cells)} {'GF180' if args.gf180 else 'generic'} cells; {out/'summary.json'}")


if __name__=="__main__": main()
