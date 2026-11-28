import re, json, collections, sys
controls=set(json.load(open('netlists/digital_gf180mcu/analog_manifest.json'))['control_bus'].values())
L=open('layout/pex_diag/CHAOTIC_RNG_ANALOG_pex_raw.spice').read().replace('\n+',' ').split('\n')
cc=collections.defaultdict(collections.Counter); tot=collections.Counter()
for l in L:
    f=l.split()
    if not f or not f[0].startswith('C'): continue
    m=re.match(r'([\d.eE+-]+)([afpn]?)',f[3]); v=float(m[1])*{'a':1e-3,'f':1,'p':1e3,'n':1e6,'':1e15}[m[2]]
    a,b=[x.replace('VSUBS','VSS') for x in f[1:3]]; cc[a][b]+=v; cc[b][a]+=v; tot[a]+=v; tot[b]+=v
coarse=["PC_B","PHI_L","PHI_L_B","E_AL","E_AM","E_AH","E_BL","E_BM","E_BH","ET","ET_B"]
for p_,n_ in (("LP","LN"),("XLATCH_OP","XLATCH_ON"),("H_P","H_N"),("D_P","D_N"),("XLATCH_TA","XLATCH_TB"),("XLATCH_SAP","XLATCH_SAN"),("XLATCH_SBP","XLATCH_SBN")):
    print(f"{p_}/{n_} total {tot[p_]:.1f}/{tot[n_]:.1f}:", " ".join(f"{c}:{cc[p_][c]:.2f}/{cc[n_][c]:.2f}" for c in coarse if cc[p_][c]+cc[n_][c]>0.05))
for p_,n_ in (("B0P","B0N"),("B1P","B1N")):
    print(f"{p_}/{n_} total {tot[p_]:.1f}/{tot[n_]:.1f} controls {sum(v for k,v in cc[p_].items() if k in controls):.2f}/{sum(v for k,v in cc[n_].items() if k in controls):.2f}")
