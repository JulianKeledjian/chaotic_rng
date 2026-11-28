#!/usr/bin/env python3
from __future__ import annotations
from pathlib import Path
import re, sys
ROOT = Path(__file__).resolve().parents[1]

def logical_lines(path: Path):
    out=[]; cur=''
    for raw in path.read_text(errors='replace').splitlines():
        line=raw.strip()
        if not line or line.startswith('*'):
            continue
        if line.startswith('+'):
            cur += ' ' + line[1:].strip()
        else:
            if cur: out.append(cur)
            cur=line
    if cur: out.append(cur)
    return out

subckts={}
ends=[]
instances=[]
errors=[]
# Regression runs retain complete source snapshots under results/. Only inspect
# the canonical hierarchy here, not those copies or generated standalone decks.
for path in sorted((ROOT / 'spice').rglob('*.spice')):
    for line in logical_lines(path):
        low=line.lower()
        if low.startswith('.subckt'):
            toks=line.split()
            name=toks[1].upper()
            pins=[]
            for tok in toks[2:]:
                if tok.lower().startswith('params:') or '=' in tok:
                    break
                pins.append(tok)
            if name in subckts:
                errors.append(f'duplicate subckt {name}: {path} and {subckts[name][0]}')
            subckts[name]=(path,pins)
        elif low.startswith('.ends'):
            ends.append((path,line))
        elif line and line[0] in 'Xx':
            toks=line.split()
            # Last non-assignment token is the subckt name.
            idx=len(toks)-1
            while idx>0 and ('=' in toks[idx] or toks[idx].lower().startswith('params:')):
                idx-=1
            if idx<2:
                errors.append(f'cannot parse instance: {path}: {line}')
                continue
            name=toks[idx].upper()
            nodes=toks[1:idx]
            instances.append((path,toks[0],name,nodes,line))

for path,inst,name,nodes,line in instances:
    if name not in subckts:
        errors.append(f'undefined subckt {name}: {path}: {inst}')
        continue
    expected=len(subckts[name][1])
    if len(nodes)!=expected:
        errors.append(f'pin mismatch {path}:{inst} -> {name}: got {len(nodes)}, expected {expected}\n  {line}')

print(f'Parsed {len(subckts)} subcircuits and {len(instances)} X-instances.')
for name,(path,pins) in sorted(subckts.items()):
    print(f'{name:28s} {len(pins):3d} pins  {path.relative_to(ROOT)}')
if errors:
    print('\nERRORS:')
    for e in errors: print('-',e)
    sys.exit(1)
print('\nStructural SPICE hierarchy check passed.')
