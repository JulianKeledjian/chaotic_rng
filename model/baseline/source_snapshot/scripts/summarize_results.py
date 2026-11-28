#!/usr/bin/env python3
"""Finite-sample descriptive statistics, assumed-model entropy, PPA proxies."""
import argparse, collections, csv, json, math, os, pathlib, warnings
os.environ.setdefault('MPLCONFIGDIR','/tmp/chaotic-rng-matplotlib')
import numpy as np
import yaml
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
LIMITS={'correction_rms_volts':.001,'entropy_degradation_bits':.05,'throughput_ratio_min':.5}

def H(p):
    return 0. if p<=0 or p>=1 else -p*math.log2(p)-(1-p)*math.log2(1-p)

def conditional(bits,k,side=None,min_support=16):
    groups=collections.defaultdict(lambda:[0,0])
    for i in range(k,len(bits)):
        context=tuple(bits[i-k:i])+(tuple(side[i]) if side is not None else ())
        groups[context][bits[i]]+=1
    usable=[g for g in groups.values() if sum(g)>=min_support]
    covered=sum(map(sum,usable));total=max(1,len(bits)-k)
    return {'estimate':sum(sum(g)*H(g[1]/sum(g)) for g in usable)/covered if covered else None,'coverage':covered/total,'contexts':len(groups),'min_context_support':min_support,'supported':covered>=total*.8,'is_lower_bound':False}

def block(bits,k):
    words=[tuple(bits[i:i+k]) for i in range(0,len(bits)-k+1,k)]
    c=collections.Counter(words)
    value=-sum((n/len(words))*math.log2(n/len(words)) for n in c.values())/k if words else None
    return {'estimate_per_bit':value,'nonoverlapping_words':len(words),'supported':len(words)>=16*2**k,'is_lower_bound':False}

def ppa(arch,cfg,duration,accepted):
    fast=0 if arch==0 else 4;slow=4 if arch>=2 else 0;bits=16;lanes=8 if arch==4 else 4 if arch>=3 else 0
    concurrent=1 if cfg['selector']=='time' and lanes else lanes
    history=63 if fast else 0;coef=(fast+slow)*bits;rolling=22 if slow else 0
    lfsr=cfg['lfsr_bits']*(1 if cfg['selector'] in ('shared','time','locked') else concurrent)
    if not lanes:lfsr=0
    elif cfg['selector']=='time' and arch!=5:lfsr+=4*cfg['lfsr_bits'] # persistent numerical-data encoder lane states
    mux=arch==8 or cfg['sng']=='mux';mux_regs=concurrent*cfg['stages'] if mux and lanes else 0
    accum=concurrent*(math.ceil(math.log2(cfg['stream']+1))+1)
    converter=concurrent*bits if lanes and arch!=5 else 0
    # We count sign-selects for fast features; no general fast multiplier.
    binary_products=slow*bits*bits if arch==2 else 0
    arithmetic_ops=fast*bits+(fast+slow)*bits+rolling+binary_products+concurrent+converter+(mux_regs if mux else concurrent*cfg['lfsr_bits'])
    debug=128 if cfg.get('debug',True) else 0
    state=history+coef+rolling+lfsr+mux_regs+accum+debug
    toggles_per_acquisition=(arithmetic_ops*.25+(lfsr+mux_regs+accum)*.5*cfg['stream'] if lanes else arithmetic_ops*.25)
    energy=toggles_per_acquisition*1e-15*1.0**2 # assumed 1 fF, 1 V
    return {'estimate_only':True,'mapped_area':None,'logic_operation_proxy':arithmetic_ops,'state_bits':state,'history_bits':history,'coefficient_bits':coef,'rolling_sum_bits':rolling,'lfsr_bits':lfsr,'mux_pipeline_bits':mux_regs,'accumulator_bits':accum,'converter_comparison_bits':converter,'debug_bits':debug,'analog_dac_switch_proxy':concurrent*2 if cfg['dac']=='direct' and lanes else 16,'analog_buffer_common_mode_proxy':3,'analog_area':None,'assumed_switching_energy_j_per_acquisition':energy,'accepted_bits_per_second':accepted/duration if duration else 0.,'capacitance_assumption_f':1e-15,'supply_assumption_v':1.,'debug_enable':cfg.get('debug',True)}

def read_trace(path):
    with open(path) as f:
        names=f.readline().strip().split(',')
        return np.loadtxt(f,delimiter=',',dtype=[(k,np.float64) for k in names],ndmin=1)

def finite_json(value,path='',issues=None):
    if issues is None:issues=[]
    if isinstance(value,dict):return {k:finite_json(v,path+'.'+k,issues) for k,v in value.items()}
    if isinstance(value,list):return [finite_json(v,path+f'[{i}]',issues) for i,v in enumerate(value)]
    if isinstance(value,float) and not math.isfinite(value):issues.append(path);return None
    return value

@np.errstate(over="ignore",invalid="ignore")
def load_run(path):
    meta=json.loads(path.read_text());cfg=yaml.safe_load(path.with_suffix('.yaml').read_text());d=read_trace(path.with_suffix('.csv'));d=np.atleast_1d(d)
    test=d[d['train']==0];observed=test[test['raw']>=0];acquired=test[test['acquired']==1];bits=acquired['raw'].astype(int).tolist();
    if len(bits)>1:
        b=np.array(bits,dtype=float);centered=b-b.mean();var=np.mean(centered**2)
        acf=[float(np.mean(centered[:-k]*centered[k:])/var) if var and k<len(b) else None for k in range(1,33)]
    else:acf=[None]*32
    side=[(int(r['q']),int(r['selector'])%16,int(round(r['command']/.001)),int(round(r['w0']/.001))) for r in acquired]
    stage=path.parent.name;arch=int(meta['architecture'][1:]);duration=float(d['ticks'][-1]*cfg['tick'])
    metric=dict(meta,stage=stage,config=cfg,trace=str(path.with_suffix('.csv')),attempts=len(d),heldout_attempts=len(test),resolved_attempts=len(observed),heldout_acquired=len(bits),production_valid=int(test['valid'].sum()),fault_rate=float(np.mean(test['fault'])),bias=float(np.mean(bits))-.5 if bits else None,marginal_shannon=H(np.mean(bits)) if bits else None,history_conditional={str(k):conditional(bits,k) for k in (1,2,4,8,16)},block_entropy={str(k):block(bits,k) for k in (1,2,4,8)},state_side_information_empirical=conditional(bits,4,side),model_state_shannon_all_attempts=float(test['h'].mean()),model_state_shannon_resolved=float(observed['h'].mean()) if len(observed) else None,model_state_min_entropy_average=float(test['minh'].mean()),uniform_min_entropy_bound=None,entropy_model_includes_prior_noise_state=cfg['noise']=='ar',noise_off_deterministic=cfg['noise']=='off',conditional_entropy_is_assumed_model=True,raw_health_pass=cfg['noise']!='off' and not np.any(test['fault']),acf=acf,correction_rms=float(np.sqrt(np.mean(test['error']**2))),correction_max=float(np.max(np.abs(test['error']))),quantization_rms=float(np.sqrt(np.mean((test['quantized']-test['ideal'])**2))),sample_ripple_max=float(test['ripple'].max()),return_map_rms=float(np.sqrt(np.mean((d['xnext']-(cfg['vref']-(cfg['gh']-cfg['gl'])*8*cfg['tick']/cfg['cap']*np.abs(d['x'])))**2))),physical_escape_rate=float(np.mean(np.abs(d['xnext'])>cfg['range'])),fault_detection_first_attempt=int(d["n"][d["fault"]==1][0]) if np.any(d["fault"]) else None,effective_latency_ticks=float(np.mean(np.diff(d['ticks']))),peak_trim_current_a=float(np.max(np.abs(d['actual']))/cfg['trim_impedance']),mean_trim_current_a=float(np.mean(d['actual'])/cfg['trim_impedance']),ppa=ppa(arch,cfg,duration,int(d['valid'].sum())))
    for variable in ('q','selector','ripple','f4','f5','f6','f7'):
        if len(acquired)>1 and np.std(acquired[variable]) and np.std(acquired['raw']):metric['raw_corr_'+variable]=float(np.corrcoef(acquired[variable],acquired['raw'])[0,1])
        else:metric['raw_corr_'+variable]=None
    issues=[];metric=finite_json(metric,issues=issues);metric["undefined_or_overflow_metrics"]=issues
    return metric

def plots(metrics,out):
    # Choose paired slow-memory runs so differences have the same physical noise seed.
    selected=[m for m in metrics if m['stage']=='C' and m['scenario']=='slow_memory' and m['seed']==1]
    if not selected:selected=metrics[:10]
    fig,axes=plt.subplots(3,3,figsize=(15,12));axes=axes.ravel()
    errors=np.concatenate([read_trace(m['trace'])['error'] for m in selected]) if selected else np.array([-.001,.001])
    extent=max(.001,float(np.max(np.abs(errors))));hist_bins=np.linspace(-extent,extent,61)
    for m in selected:
        d=read_trace(m['trace']);label=m['architecture'];t=d[d['train']==0]
        axes[0].plot(d['x'][:1000],d['xnext'][:1000],'.',ms=1,label=label)
        axes[1].plot(d['n'][:128],d['actual'][:128],label=label)
        axes[2].plot(d['n'],d['w4'],label=label)
        axes[3].hist(t['error'],bins=hist_bins,histtype='step',density=True,label=label)
        e=t['error']-t['error'].mean();axes[4].semilogy(np.fft.rfftfreq(len(e)),np.abs(np.fft.rfft(e))**2/max(1,len(e)),label=label)
        axes[5].plot(np.arange(1,33),[np.nan if x is None else x for x in m['acf']],label=label)
        axes[6].plot([1,2,4,8,16],[np.nan if not m['history_conditional'][str(k)]['supported'] else m['history_conditional'][str(k)]['estimate'] for k in (1,2,4,8,16)],'o-',label=label)
        axes[7].bar(label,m['model_state_shannon_all_attempts'])
        axes[8].scatter(m['ppa']['state_bits'],m['ppa']['accepted_bits_per_second'],label=label)
    axes[3].set_yscale('log')
    titles=['Return map (V)','DAC command-equivalent voltage','Slow coefficient v1 convergence (V)','Correction error histogram (V)','Correction error spectrum (cycles/acquisition)','Raw ACF','Empirical history-conditional Shannon (coverage in JSON)','Assumed model-state Shannon (bits)','Resource state bits vs accepted bits/s']
    for ax,title in zip(axes,titles):ax.set_title(title);ax.grid(alpha=.2)
    if selected:axes[0].legend(fontsize=7,ncol=2)
    fig.tight_layout();fig.savefig(out/'architecture_comparison.png',dpi=150);plt.close(fig)
    fig,ax=plt.subplots(figsize=(10,4))
    for m in metrics:
        if m['scenario'] in ('noise_off','unrelated_replay') and m['seed']==1 and m['tier']==1:
            ax.scatter(m['marginal_shannon'] or 0,m['model_state_shannon_all_attempts'],label=f'{m["stage"]}/{m["architecture"]}')
    ax.set(xlabel='Marginal Shannon estimate (bits)',ylabel='Model-state Shannon (bits)',title='Noise-off controls: deterministic physical noise law');ax.grid(alpha=.2)
    fig.tight_layout();fig.savefig(out/'noise_off_controls.png',dpi=150);plt.close(fig)
    fig,axes=plt.subplots(1,3,figsize=(13,4))
    for m in selected:
        d=read_trace(m['trace']);raw=d['raw'][d['train']==0];counts=[int(np.sum(raw==b)) for b in (0,1)]
        axes[0].plot([0,1],counts,'o-',label=m['architecture'])
        axes[1].plot([1,2,4,8],[m['block_entropy'][str(k)]['estimate_per_bit'] for k in (1,2,4,8)],'o-',label=m['architecture'])
        axes[2].scatter(m['ppa']['state_bits'],m['ppa']['assumed_switching_energy_j_per_acquisition'],label=m['architecture'])
    for ax,title in zip(axes,['Raw bit counts (held out)','Block entropy (nonoverlapping words)','Estimated state/energy trade-off']):ax.set_title(title);ax.grid(alpha=.2)
    if selected:axes[0].legend(fontsize=7)
    fig.tight_layout();fig.savefig(out/'entropy_ppa.png',dpi=150);plt.close(fig)

def sensitivity_plots(metrics,out):
    fig,axes=plt.subplots(1,2,figsize=(11,4))
    for ax,key in zip(axes,('stream','phase_offset')):
        groups=collections.defaultdict(list)
        for m in metrics:
            if m['scenario']=='sensitivity_'+key:groups[m['config'][key]].append(m['model_state_shannon_all_attempts'])
        x=sorted(groups);ax.errorbar(x,[np.mean(groups[v]) for v in x],yerr=[np.std(groups[v]) for v in x],marker='o')
        ax.set(xlabel=key,ylabel='Assumed model-state Shannon (bits)',title='Entropy sensitivity; error bars are seed SD');ax.grid(alpha=.2)
    fig.tight_layout();fig.savefig(out/'entropy_selector_sensitivity.png',dpi=150);plt.close(fig)

def arithmetic_summary(root,out):
    p=root/'arithmetic/products.csv'
    if not p.exists():return {}
    groups=collections.defaultdict(lambda:[0.,0.,0.,0]);cov={}
    # Stream large sweeps without holding raw CSVs in memory.
    with p.open() as f:
        for r in csv.DictReader(f):
            key=(r['arch'],r['selector'],r['stages'],r['length'],r['phase']);e=float(r['total_error']);g=groups[key];g[0]+=e;g[1]+=e*e;g[2]=max(g[2],abs(e));g[3]+=1
            if r['lane']=='0' or r['lane']=='4' and r['arch']!='4':vector=np.zeros(8)
            vector[int(r['lane'])]=e
            if r['lane']=='7':
                if key not in cov:cov[key]=[np.zeros(8),np.zeros((8,8)),0]
                cg=cov[key];cg[0]+=vector;cg[1]+=np.outer(vector,vector);cg[2]+=1
    rows=[]
    for k,(s,sq,peak,n) in groups.items():rows.append(dict(arch=k[0],selector=k[1],stages=int(k[2]),length=int(k[3]),phase=int(k[4]),mean_error=s/n,rms=math.sqrt(sq/n),max_error=peak,products=n))
    covariance=[{'arch':k[0],'selector':k[1],'stages':int(k[2]),'length':int(k[3]),'phase':int(k[4]),'samples':n,'cross_lane_covariance':(outer/n-np.outer(total/n,total/n)).tolist()} for k,(total,outer,n) in cov.items()]
    (out/'cross_lane_covariance.json').write_text(json.dumps(covariance,indent=2))
    (out/'arithmetic_metrics.json').write_text(json.dumps(rows,indent=2))
    fig,axes=plt.subplots(1,2,figsize=(11,4))
    for sel in ('iid','independent','shared','locked'):
        rr=[r for r in rows if r['arch']=='3' and r['selector']==sel and r['stages']==8 and r['phase']==0];rr.sort(key=lambda r:r['length'])
        axes[0].loglog([r['length'] for r in rr],[r['rms'] for r in rr],'o-',label=sel)
    for phase in (0,17,61):
        rr=[r for r in rows if r['arch']=='8' and r['selector']=='independent' and r['stages']==8 and r['phase']==phase];rr.sort(key=lambda r:r['length']);axes[1].loglog([r['length'] for r in rr],[r['rms'] for r in rr],'o-',label=f'phase {phase}')
    axes[0].set_title('Finite arithmetic RMS versus stream length');axes[1].set_title('MUX-chain phase sensitivity')
    for ax in axes:ax.legend();ax.grid(alpha=.2);ax.set_xlabel('Stream length');ax.set_ylabel('RMS voltage error')
    fig.tight_layout();fig.savefig(out/'arithmetic_accuracy.png',dpi=150);plt.close(fig)
    return {'product_groups':len(rows),'products':sum(r['products'] for r in rows)}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('root',type=pathlib.Path);ap.add_argument('--out',type=pathlib.Path,required=True);ap.add_argument('--cached',action='store_true',help='Reuse existing per-run metrics to regenerate tables/plots');a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    metrics=[]
    if a.cached:
        metrics=json.loads((a.out/'metrics.json').read_text())
    else:
        for i,p in enumerate(sorted((a.root/'runs').glob('*/*.json'))):
            metrics.append(load_run(p))
            if (i+1)%100==0:print(f'summarized {i+1} runs',flush=True)
    (a.out/'metrics.json').write_text(json.dumps(metrics,indent=2,allow_nan=False))
    groups=collections.defaultdict(list)
    for m in metrics:
        if m['stage']=='C':groups[(m['scenario'],m['architecture'])].append(m)
    aggregates=[]
    for (scenario,arch),ms in sorted(groups.items()):
        row={'scenario':scenario,'arch':arch,'seeds':[m['seed'] for m in ms]}
        for key in ('model_state_shannon_all_attempts','correction_rms','fault_rate'):
            values=[m[key] for m in ms];row[key+'_mean']=float(np.mean(values));row[key+'_seed_min']=min(values);row[key+'_seed_max']=max(values);row[key+'_seed_q025']=float(np.quantile(values,.025));row[key+'_seed_q975']=float(np.quantile(values,.975))
        row['state_bits']=ms[0]['ppa']['state_bits'];row['logic_proxy']=ms[0]['ppa']['logic_operation_proxy'];row['energy_j']=float(np.mean([m['ppa']['assumed_switching_energy_j_per_acquisition'] for m in ms]));row['throughput_mean']=float(np.mean([m['ppa']['accepted_bits_per_second'] for m in ms]));aggregates.append(row)
    (a.out/'aggregates.json').write_text(json.dumps(aggregates,indent=2))
    if aggregates:
        with (a.out/'architectures.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=list(aggregates[0]));w.writeheader();w.writerows(aggregates)
    plots(metrics,a.out);sensitivity_plots(metrics,a.out);arithmetic=arithmetic_summary(a.root,a.out)
    lines=['# Evaluation report','',f'{len(metrics)} mixed-signal runs. Parameters and PPA are uncalibrated assumptions.','',f'Predeclared SC acceptance: RMS correction <= {LIMITS["correction_rms_volts"]} V, model-state entropy degradation <= {LIMITS["entropy_degradation_bits"]} bits, throughput >= {LIMITS["throughput_ratio_min"]} times A2, and an improvement in a declared PPA proxy. No mapped silicon area or physical entropy credit is reported. These recommendations apply to the implemented controller and selector/encoder schedules.','', '| Scenario | Architecture | Seeds | Model-state Shannon | RMS trim error (mV) | Fault fraction | State bits | Bits/s |','|---|---|---:|---:|---:|---:|---:|---:|']
    for r in aggregates:lines.append(f'| {r["scenario"]} | {r["arch"]} | {len(r["seeds"])} | {r["model_state_shannon_all_attempts_mean"]:.4f} | {r["correction_rms_mean"]*1e3:.3f} | {r["fault_rate_mean"]:.3f} | {r["state_bits"]} | {r["throughput_mean"]:.3g} |')
    lines+=['','## Recommendation','']
    accepted=[]
    for r in aggregates:
        if r['arch'] not in ('A3','A4','A5','A6','A7','A8','A9'):continue
        baseline=next((b for b in aggregates if b['scenario']==r['scenario'] and b['arch']=='A2'),None)
        if baseline:
            accept=(r['correction_rms_mean']<=LIMITS['correction_rms_volts'] and r['model_state_shannon_all_attempts_mean']>=baseline['model_state_shannon_all_attempts_mean']-LIMITS['entropy_degradation_bits'] and r['throughput_mean']>=baseline['throughput_mean']*LIMITS['throughput_ratio_min'] and (r['state_bits']<baseline['state_bits'] or r['energy_j']<baseline['energy_j']) and r['fault_rate_mean']==0)
            if accept:accepted.append(r['scenario']+'/'+r['arch'])
    lines.append('SC configurations passing all provisional criteria: '+(', '.join(accepted) if accepted else 'none. Retain binary correction as the reference; no SC replacement is accepted by this study.'))
    for scenario in sorted(set(r['scenario'] for r in aggregates)):
        candidates=[r for r in aggregates if r['scenario']==scenario and r['arch'] in ('A0','A1','A2') and r['fault_rate_mean']==0]
        pareto=[r for r in candidates if not any(o['state_bits']<=r['state_bits'] and o['throughput_mean']>=r['throughput_mean'] and o['model_state_shannon_all_attempts_mean']>=r['model_state_shannon_all_attempts_mean'] and (o['state_bits']<r['state_bits'] or o['throughput_mean']>r['throughput_mean'] or o['model_state_shannon_all_attempts_mean']>r['model_state_shannon_all_attempts_mean']) for o in candidates)]
        lines.append(f'Assumed-model binary Pareto set for {scenario}: '+(', '.join(r['arch'] for r in pareto) if pareto else 'no fault-free candidate')+'.')
    lines+=['','## Interpretation and limitations','','Sensitivity points that physically escape retain their faults and unbounded raw state; undefined or overflowed summary metrics are null and explicitly listed. All entropy estimates are descriptive or conditional on the assumed noise law. Empirical histories and side-information contexts include coverage and support counts; unsupported contexts cannot establish entropy. Sparse contexts bias plug-in estimates. Block words are nonoverlapping; uncertainty summaries are spread across independently seeded runs, not IID intervals for overlapping words. Unresolved acquisitions remain in all-attempt fault/model metrics; a resolved-only entropy value is separately labeled and is not credited.','','The MUX/LFSR control streams are deterministic side information. The encoded per-lane mode deliberately uses consecutive LFSR states for coefficient and numeric data comparisons; per-lane states do not imply coefficient/data independence. Shared mode replays lane windows from one common phase and rotates that phase by one state per acquisition. The controlled iid and time-sharing arithmetic studies isolate other selector policies. A separate coefficient/data generator design could change the architecture conclusions. Noise-off runs have zero model-state entropy and block production-valid even if their marginal stream is balanced. Raw-source selectors reuse past samples and receive no additional entropy credit. No uniform lower bound is claimed: distribution bounds and deadline selection have not been calibrated.','','Tier 0 uses sampled physical pair integration; Tier 1 adds first-order settling, leakage, nonlinearity, finite regenerative resolution, and configurable noise/mismatch/injection. Tier 2/3 require SPICE or silicon data. The simplified macro is not transistor co-simulation. PPA is an operation/state/switching proxy (1 fF, 1 V), not synthesized cell area or calibrated analog power. Reference-width and optimized-width RTL and foundry signoff are outside the behavioral results.','','Health monitoring implements repetition and protocol faults; it is not a complete NIST SP 800-90B validation or certification. Available numerical entropy and calibration data do not justify cryptographic entropy credit.','','Generated plots: architecture_comparison.png, entropy_ppa.png, noise_off_controls.png, arithmetic_accuracy.png (if Stage B ran). Machine-readable metrics contain every seed and all run/configuration metadata.']
    (a.out/'report.md').write_text('\n'.join(lines)+'\n');(a.out/'acceptance_limits.json').write_text(json.dumps(LIMITS,indent=2))
    print(f'Report: {a.out/"report.md"}; arithmetic: {arithmetic}',flush=True)
if __name__=='__main__':main()
