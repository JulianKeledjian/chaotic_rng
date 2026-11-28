#!/usr/bin/env python3
import argparse, pathlib, os
os.environ.setdefault('MPLCONFIGDIR','/tmp/chaotic-rng-matplotlib')
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ap=argparse.ArgumentParser();ap.add_argument('trace',type=pathlib.Path);ap.add_argument('--out',type=pathlib.Path,required=True);ap.add_argument('--tick',type=float,default=250e-12);a=ap.parse_args()
x=np.genfromtxt(a.trace,names=True,delimiter=',');x=x[x['n']<2];time=x['ticks']*a.tick*1e9
fig,axes=plt.subplots(3,1,figsize=(12,8),sharex=True)
axes[0].plot(time,x['state']*1e3,label='Held bank');axes[0].set_ylabel('State (mV)')
axes[1].plot(time,x['trim']*1e3,label='Filtered DAC');axes[1].plot(time,x['command']*1e3,alpha=.4,label='DAC pulse/command');axes[1].set_ylabel('Input-equivalent trim (mV)')
axes[2].plot(time,x['phase'],drawstyle='steps-post');axes[2].set_yticks(range(10),['idle','coarse reset','coarse evaluate','fold','disconnect','swap','raw reset','prepare','raw evaluate','capture']);axes[2].set_xlabel('Time (ns)')
for ax in axes:
 ax.grid(alpha=.2)
 for t in time[x['phase']==8]:ax.axvspan(t-a.tick*1e9,t,color='orange',alpha=.06)
axes[0].legend();axes[1].legend();fig.suptitle('Tier 1 DAC ripple and held correction during raw evaluation (orange)')
fig.tight_layout();a.out.parent.mkdir(parents=True,exist_ok=True);fig.savefig(a.out,dpi=150)
