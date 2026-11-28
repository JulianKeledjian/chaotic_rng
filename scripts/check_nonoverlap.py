#!/usr/bin/env python3
"""CSV checker for V5 R_A/E_A/E_H non-overlap waveforms.
Expected columns may be exported by SystemC-AMS or ngspice.
"""
from pathlib import Path
import argparse, csv, sys

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('csv'); ap.add_argument('--high',type=float,default=0.9)
    a=ap.parse_args(); rows=list(csv.DictReader(Path(a.csv).open()))
    bad=[]
    for i,r in enumerate(rows,2):
        ea=float(r['E_A'])>a.high; eh=float(r['E_H'])>a.high; ra=float(r.get('R_A','0'))>a.high
        if ea and eh: bad.append((i,'E_A and E_H overlap'))
        if ra and (ea or eh): bad.append((i,'reset overlaps active path'))
    if bad:
        for x in bad[:20]: print(*x)
        sys.exit(1)
    print(f'Non-overlap check passed for {len(rows)} rows.')
if __name__=='__main__': main()
