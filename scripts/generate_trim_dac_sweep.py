#!/usr/bin/env python3
"""Generate ngspice decks for trim codes -200..200.

This deliberately keeps the digital offset-binary decode outside the analogue
DAC netlist. Codex can run one deck per code in parallel and compare measured
I(LP)-I(LN) against the expected -2*c*Iu relationship.
"""
from pathlib import Path
import argparse

HEADER = r'''* Auto-generated binary trim-DAC deck for code {code}.
.title trim_code_{code}
.include spice/common/design_params.inc
.include spice/common/generic_cmos_models.spice
.include spice/common/binary_trim_dac.spice
VDD VDD 0 {{VDD_NOM}}
VBT BT 0 0.55
VVCM VCM 0 0.90
VLPC LPCL 0 0.90
VLNC LNCL 0 0.90
VSLP LPCL LP 0
VSLN LNCL LN 0
'''

def deck(code: int, *, enabled: bool = True) -> str:
    d = 256 + code
    if not -200 <= code <= 200:
        raise ValueError(code)
    bits=[(d>>k)&1 for k in range(9)]
    lines=[HEADER.format(code=code)]
    for k,b in enumerate(bits):
        lines.append(f'VSP{k} SP{k} 0 {"{VDD_NOM}" if enabled and not b else "0"}\n')
        lines.append(f'VSN{k} SN{k} 0 {"{VDD_NOM}" if enabled and b else "0"}\n')
    suffix = '' if enabled else '_disabled'
    lines += [
        f'VET ET 0 {"{VDD_NOM}" if enabled else "0"}\n',
        f'VETB ETB 0 {"0" if enabled else "{VDD_NOM}"}\n',
        'XDAC LP LN VCM ' + ' '.join(f'SP{k}' for k in range(9)) + '\n',
        '+ ' + ' '.join(f'SN{k}' for k in range(9)) + ' ET ETB BT VDD 0 BINARY_TRIM_DAC\n',
        '.op\n',
        '.control\nset wr_singlescale\nset wr_vecnames\nset numdgt=15\nrun\n',
        f'wrdata results/trim_code_{code:+04d}{suffix}.csv i(VSLP) i(VSLN)\n',
        'quit\n.endc\n.end\n'
    ]
    return ''.join(lines)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--out', default='generated_trim_sweep')
    ap.add_argument('--step', type=int, default=1)
    args=ap.parse_args()
    if args.step <= 0:
        ap.error('--step must be positive')
    out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    for c in range(-200,201,args.step):
        (out/f'trim_{c:+04d}.spice').write_text(deck(c))
    print(f'Wrote {len(range(-200,201,args.step))} decks to {out}')
if __name__=='__main__': main()
