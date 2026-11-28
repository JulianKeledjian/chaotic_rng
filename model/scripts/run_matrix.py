#!/usr/bin/env python3
"""Staged, paired experiment matrix. Each simulator invocation has one context."""
import argparse, concurrent.futures, hashlib, json, os, pathlib, platform, subprocess, sys, time
import yaml
ROOT = pathlib.Path(__file__).resolve().parents[1]

def points(profile):
    seeds = range(1, 21 if profile == 'full' else 6)
    n = 8192 if profile == 'full' else 4096
    # A: model validation across fidelity, nonlinearity, and noise laws.
    for scenario, extra in [('nominal', {}), ('noise_off', {'noise':'off'}), ('ar05', {'noise':'ar','rho':.5}), ('ar09', {'noise':'ar','rho':.9}), ('ar099', {'noise':'ar','rho':.99}), ('impulse', {'noise':'impulse'}), ('drift', {'noise':'drift','drift':.002})]:
        for tier, nonlinear in [(0,False),(1,False),(1,True)]:
            for seed in seeds:
                for arch in range(3):
                    yield 'A', arch, dict(scenario=scenario, seed=seed, samples=n, training=n//2, tier=tier, nonlinear=nonlinear, vlin=.08, **extra)
    # C: adaptation benefit on fast/slow memory, retraining, frozen runs.
    for scenario, extra in [('nominal',{}),('fast_memory',{'theta1':.006,'theta2':-.004,'beta':[0.,0.,0.,0.]}),('slow_memory',{'theta1':.0004,'theta2':-.0002,'beta':[.006,-.005,.004,-.003]}),('long_drift',{'noise':'drift','drift':.003})]:
        for seed in seeds:
            for arch in range(10):
                # A7/A8 isolate SNGs, A9 exercises shared control state.
                cfg=dict(scenario=scenario,seed=seed,samples=n,training=n//2,stream=128,**extra)
                if arch==8: cfg['sng']='mux'
                if arch==9: cfg['selector']='shared'
                yield 'C',arch,cfg
    # D: failures, variance reductions and adversarial selectors; every seed.
    controls = [('noise_off',{'noise':'off'}),('noise_half',{'sigma':.003/2**.5}),('noise_tenth',{'sigma':.003/10**.5}),('noise_hundredth',{'sigma':.0003}),('unrelated_replay',{'noise':'off','unrelated_seed':999}),('short_lfsr',{'lfsr_bits':4,'polynomial':12}),('nonmaximal_lfsr',{'polynomial':0x8000}),('shared',{'selector':'shared'}),('locked',{'selector':'locked'}),('raw_selector',{'selector':'raw'}),('direct_dac',{'dac':'direct'}),('pair_mismatch',{'mismatch':.2}),('leakage',{'leakage':1e-6}),('kickback',{'kickback':.1})]
    controls += [(f, {'fault':f,'health_run':8}) for f in ['timeout','rails','stale','stuck0','stuck1','stall','drop','repeat','misalign','bank','saturation','overflow','unsettled']]
    for scenario, extra in controls:
        for seed in seeds:
            yield 'D', 3, dict(scenario=scenario,seed=seed,samples=1024,training=512,**extra)
    # E: one factor at a time; no unbounded Cartesian product.
    factors={'gh':[180e-6,220e-6,260e-6], 'cap':[160e-15,200e-15,240e-15], 'gout':[0,1e-7,1e-6], 'leakage':[0,1e-8,1e-7], 'injection':[0,1e-16,-1e-16], 'buffer_gain':[.9,1,1.1], 'buffer_sigma':[0,.001,.003], 'dac_tau':[.25e-9,1e-9,4e-9], 'tick':[125e-12,250e-12,500e-12], 'resolve_ticks':[2,4,8], 'stream':[16,128,1024], 'stages':[4,6,8,10], 'rate':[.00001,.00003,.0001], 'phase_offset':[0,17,61]}
    for key, vals in factors.items():
        for value in vals:
            for seed in seeds:
                yield 'E',8,dict(scenario=f'sensitivity_{key}',seed=seed,samples=1024,training=512,sng='mux',**{key:value})

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--binary',type=pathlib.Path,default=ROOT/'build/rng_experiments');ap.add_argument('--profile',choices=['default','full'],default='default');ap.add_argument('--out',type=pathlib.Path,default=ROOT.parent/'results/model');ap.add_argument('--stages',default='ABCDE');ap.add_argument('--jobs',type=int,default=4);ap.add_argument('--base-config',type=pathlib.Path);ap.add_argument('--resume',action='store_true');a=ap.parse_args()
    a.out.mkdir(parents=True,exist_ok=True);base=yaml.safe_load(a.base_config.read_text()) if a.base_config else {}
    selected=[]
    for i,(stage,arch,cfg) in enumerate(points(a.profile)):
        if stage not in a.stages:continue
        cfg=dict(base,**cfg);cfg.setdefault('guard',32);prefix=a.out/'runs'/stage/f'{i:05d}_{cfg["scenario"]}_A{arch}_s{cfg["seed"]}'
        selected.append((stage,arch,cfg,prefix))
    source_files=sorted(list((ROOT/'src').glob('*.cpp'))+list((ROOT/'include').glob('*.h'))+list((ROOT/'scripts').glob('*.py')))
    manifest={'profile':a.profile,'seeds':list(range(1,21 if a.profile=='full' else 6)),'python':platform.python_version(),'platform':platform.platform(),'compiler':subprocess.check_output(['c++','--version'],text=True).splitlines()[0],'cmake':subprocess.check_output(['cmake','--version'],text=True).splitlines()[0],'systemc':'3.0.2','systemc_ams':'2.3.4','source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files},'runs':[{'stage':s,'arch':arch,'config':cfg,'prefix':str(pre.relative_to(a.out))} for s,arch,cfg,pre in selected]}
    (a.out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    def run(point):
        stage,arch,cfg,pre=point;pre.parent.mkdir(parents=True,exist_ok=True)
        config=pre.with_suffix('.input.yaml');config.write_text("\n".join(f"{k}: {json.dumps(v)}" for k,v in sorted(cfg.items()))+"\n")
        if a.resume and pre.with_suffix('.json').exists():return
        proc=subprocess.run([str(a.binary),'--config',str(config),'--arch',f'A{arch}','--out',str(pre)],capture_output=True,text=True)
        pre.with_suffix('.log').write_text(proc.stdout+proc.stderr)
        if proc.returncode:raise RuntimeError(f'{pre}: simulator exited {proc.returncode}; see log')
    print(f'{len(selected)} paired runs, profile={a.profile}, seeds={manifest["seeds"]}',flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        for i,_ in enumerate(pool.map(run,selected),1):
            if i%50==0 or i==len(selected):print(f'{i}/{len(selected)} completed',flush=True)
    # Frozen coefficients are taken from each completed training run; do not
    # freeze an untrained all-zero bank and label it a learned comparison.
    frozen=[]
    for stage,arch,cfg,pre in selected:
        if stage!='C' or arch not in (1,2,3,4):continue
        import csv
        with pre.with_suffix('.csv').open() as f:
            learned=next(row for row in csv.DictReader(f) if row['train']=='0')
        fc=dict(cfg,scenario=cfg['scenario']+'_frozen',freeze=True,initial_weights=[float(learned[f'w{j}']) for j in range(8)])
        fp=pre.with_name(pre.name+'_frozen');frozen.append(('C',arch,fc,fp))
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:list(pool.map(run,frozen))
    manifest['runs'] += [{'stage':s,'arch':arch,'config':cfg,'prefix':str(pre.relative_to(a.out))} for s,arch,cfg,pre in frozen]
    (a.out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    if 'B' in a.stages:

        subprocess.run([str(a.binary.parent/'rng_arithmetic'),str(a.out/'arithmetic'),'20' if a.profile=='full' else '5'],check=True)
    subprocess.run([sys.executable,str(ROOT/'scripts/summarize_results.py'),str(a.out),'--out',str(a.out/'summary')],check=True)
    subprocess.run(['ctest','--test-dir',str(a.binary.parent),'--output-on-failure','--output-junit',str(a.out/'tests.xml')],check=True)

if __name__=='__main__':main()
