#!/usr/bin/env python3
"""GF180 analogue checks and iterative RTL/SPICE sampled-decision replay.

This is a deterministic, zero-noise functional coupling, not continuous-time
mixed-language co-simulation. Each replay feeds measured coarse/raw decisions
back into the RTL, rerunning until all three iterations agree with the circuit.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
from build_analog_netlist import ROOT
from build_digital_system import build, OUT, TOP
from run_ngspice_regression import simulate
from spice_results import Checks, dac_checks
from validate_analog_netlist import validate_trace


def replay_deck(rows, manifest):
    pins=manifest["entry_points"][TOP]
    controls=list(manifest["control_bus"].values())
    lines=["RTL gate replay, 3.3V GF180", ".include gf180_models.inc",
           ".include chaotic_rng_analog.spice", "VDD VDD 0 3.3"]
    stop=rows[-1][0]+100
    for bit,pin in enumerate(controls):
        previous=(rows[0][1]>>bit)&1
        points=[(0,previous*3.3)]
        for time,gates,*_ in rows[1:]:
            value=(gates>>bit)&1
            if value!=previous:
                points.extend([(time-.02,previous*3.3),(time,value*3.3)])
                previous=value
        points.append((stop,previous*3.3))
        lines.append(f"V{pin} {pin} 0 PWL("+" ".join(f"{t:.3f}n {v:g}" for t,v in points)+")")
    lines.append("XDUT "+" ".join("0" if pin=="VSS" else pin for pin in pins)+" "+TOP)
    if "VREF_EXT" in pins:   # revision 12: external reference input (unused at reset, REF_SEL = 0)
        lines.append("VREFX VREF_EXT 0 1.2")
    outputs=[pin for pin in pins if pin not in ("VSS","VDD")]
    lines += [f".tran .5n {stop:.3f}n 0 .5n", ".control", "set wr_singlescale",
              "set wr_vecnames", "set numdgt=15", "run",
              "wrdata replay.csv "+" ".join(f"v({pin})" for pin in outputs),
              "quit", ".endc", ".end"]
    return "\n".join(lines)+"\n"


def check_replay(trace, rows):
    c=Checks()
    decisions=[]
    for iteration in range(3):
        result=0
        for phase in (5,12):
            capture=next(row[0] for row in rows if row[2]==phase and row[4]==iteration)
            bits=[]
            for delay in (0,2,4,6):
                p=trace.at("v(LATCH_P)",(capture-delay)*1e-9)
                n=trace.at("v(LATCH_N)",(capture-delay)*1e-9)
                c.require(f"iteration{iteration}_phase{phase}_valid_at_minus{delay}ns",
                          (p>2.97 and n<.33) or (n>2.97 and p<.33))
                bits.append(int(p>n))
            c.require(f"iteration{iteration}_phase{phase}_stable_capture",len(set(bits))==1)
            result=(result<<1)|bits[0]
        decisions.append(result)
        for phase in (4,11):
            selected=[row for row in rows if row[2]==phase and row[4]==iteration]
            bank=iteration%2
            a,b=selected[0][0]*1e-9,selected[-1][0]*1e-9
            values=[p-n for t,p,n in zip(trace["time"],trace[f"v(B{bank}P)"],trace[f"v(B{bank}N)"])
                    if a<=t<=b]
            c.limit(f"iteration{iteration}_phase{phase}_held_state_drift",max(values)-min(values),0,.001,"V")
        # Both differential state banks must stay inside the supply rails.
    for pin in ("B0P","B0N","B1P","B1N"):
        c.limit(pin+"_minimum",min(trace[f"v({pin})"]),.2,3.1,"V")
        c.limit(pin+"_maximum",max(trace[f"v({pin})"]),.2,3.1,"V")
    for a,b in (("PHI_L","PHI_U"),("H0","H1"),("W0","W1"),("H0","W0"),("H1","W1")):
        c.require(a+"_excludes_"+b,all(x<1.65 or y<1.65 for x,y in zip(trace[f"v({a})"],trace[f"v({b})"])))
    et_bit=[int(k) for k,v in json.loads((OUT/"analog_manifest.json").read_text())["control_bus"].items() if v=="ET"][0]
    c.require("trim_only_entropy",all(not ((gates>>et_bit)&1) or phase in (9,10,11,12)
                                      for _,gates,phase,_,_ in rows))
    c.metrics["measured_decisions"]=decisions
    return c.result(),decisions


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corners",nargs="+",default=["typical"],choices=["typical","ff","ss","fs","sf"])
    parser.add_argument("--clock-ns",type=float,default=100.0,help="replay clock period (default 100 ns: the 10 MHz reset bank)")
    parser.add_argument("--timing",nargs="*",default=[],help="register overrides, e.g. eval=8 settle=2 preset=4 update=1")
    parser.add_argument("--timeout",type=float,default=3600,help="seconds per ngspice replay (mode 3 needs > 1200 at 100 ns)")
    parser.add_argument("--jobs",type=int,default=5,help="corners simulated in parallel")
    parser.add_argument("--latch-delay-ns",type=float,nargs=2,default=[5.5,10.5],
                        help="coarse/entropy rail delay for self-timed cases (measured 5.5/10.5 ns)")
    parser.add_argument("--analog-netlist",type=Path,
                        help="replace chaotic_rng_analog.spice, e.g. layout/pex/chaotic_rng_analog_pex.spice (post-layout)")
    parser.add_argument("--tag",default="",help="suffix for results/digital_system/latest<tag>.json")
    args=parser.parse_args()
    timing=[f"+{item}" for item in args.timing]+[f"+half={args.clock_ns/2}"]
    manifest=build(check=True)
    output=ROOT/"results/digital_system"
    output.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix="run_",dir=output))
    compile_result=subprocess.run(["iverilog","-g2012","-s","tb_rtl_spice","-o",str(work/"replay.vvp"),
                                  "-c","rtl/digital/files.f","tests/rtl/tb_rtl_spice.sv"],
                                 cwd=ROOT,capture_output=True,text=True,timeout=30)
    (work/"compile.log").write_text(compile_result.stdout+compile_result.stderr)
    compile_result.check_returncode()
    report=dict(passed=True,run_directory=str(work),analog_sha256=manifest["sha256"],
                analog_netlist=str(args.analog_netlist) if args.analog_netlist else "schematic",
                analog_netlist_sha256=hashlib.sha256(args.analog_netlist.read_bytes()).hexdigest()
                if args.analog_netlist else manifest["sha256"],
                clock_ns=args.clock_ns,timing=args.timing,
                scope="sampled-decision RTL/SPICE replay; no transient noise or timing closure",
                temperature_C=25,passive_corners="typical",tests=[],
                rtl_sha256={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest()
                            for p in (ROOT/"rtl/digital/files.f").read_text().splitlines()})
    def run_corner(corner):
        tests=[]
        base=work/corner
        base.mkdir();(base/"logs").mkdir()
        for source in OUT.iterdir():
            if source.is_file():shutil.copy2(source,base/source.name)
        if args.analog_netlist:shutil.copy2(args.analog_netlist,base/"chaotic_rng_analog.spice")
        include=(base/"gf180_models.inc").read_text().replace('sm141064.ngspice" typical',f'sm141064.ngspice" {corner}')
        (base/"gf180_models.inc").write_text(include)
        trace=simulate("ngspice",base,base/"tb_analog.spice",base/"tb_analog.csv",args.timeout)
        result=validate_trace(trace,"SINGLE_LATCH_DFE_V4",False,3.3)
        tests.append(dict(name="analogue_fixture",corner=corner,**result))
        print(f"[{'PASS' if result['passed'] else 'FAIL'}] analogue fixture / {corner}",flush=True)
        for mode,self_timed in ((1,0),(2,0),(3,0),(2,1)):
            tag=f"mode{mode}"+("_selftimed" if self_timed else "")
            decisions=[3,3,3]
            converged=False
            for attempt in range(5):
                target=base/f"{tag}_attempt{attempt}"
                target.mkdir();(target/"logs").mkdir()
                for name in ("gf180_models.inc","chaotic_rng_analog.spice"):
                    shutil.copy2(base/name,target/name)
                (target/"decisions.hex").write_text("\n".join(f"{x:x}" for x in decisions)+"\n")
                proc=subprocess.run(["vvp",str(work/"replay.vvp"),f"+decisions={target/'decisions.hex'}",
                                     f"+trace={target/'controls.txt'}",f"+mode={mode}",f"+selftimed={self_timed}",
                                     # measured latch delay (co-simulation): 5.5 / 10.5 ns -> 3 / 6 clocks at 2 ns
                                     f"+cdelay={math.ceil(args.latch_delay_ns[0]/args.clock_ns) if self_timed else 0}",
                                     f"+edelay={math.ceil(args.latch_delay_ns[1]/args.clock_ns) if self_timed else 0}",
                                     *timing],
                                    capture_output=True,text=True,timeout=30)
                (target/"rtl.log").write_text(proc.stdout+proc.stderr)
                proc.check_returncode()
                rows=[]
                for line in (target/"controls.txt").read_text().splitlines():
                    time,gates,phase,code,index=line.split()
                    rows.append((float(time),int(gates,16),int(phase),int(code),int(index)))
                (target/"replay.spice").write_text(replay_deck(rows,manifest))
                try:
                    trace=simulate("ngspice",target,target/"replay.spice",target/"replay.csv",args.timeout)
                except Exception as error:   # timeout or ngspice failure: record, don't abort the run
                    result=dict(passed=False,checks=[],metrics={},error=f"{type(error).__name__}: {error}"[:400])
                    break
                result,measured=check_replay(trace,rows)
                if not result["passed"]: break
                if measured==decisions:
                    converged=True;break
                decisions=measured
            result["passed"] &= converged
            tests.append(dict(name=f"rtl_{tag}_three_iterations",corner=corner,
                attempts=attempt+1,converged=converged,**result))
            print(f"[{'PASS' if result['passed'] else 'FAIL'}] RTL {tag} / {corner}, {attempt+1} replays",flush=True)

        return tests
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for tests in pool.map(run_corner,args.corners):
            report["tests"].extend(tests)
    report["passed"]=all(t["passed"] for t in report["tests"])
    (work/"summary.json").write_text(json.dumps(report,indent=2)+"\n")
    (output/f"latest{args.tag}.json").write_text(json.dumps(report,indent=2)+"\n")
    print(work/"summary.json")
    if not report["passed"]: raise SystemExit(1)


if __name__=="__main__":main()
