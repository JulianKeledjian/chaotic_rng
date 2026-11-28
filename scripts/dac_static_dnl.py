#!/usr/bin/env python3
"""Static step error of candidate trim-DAC structures (same unit model as
study_dac_unit_length.mismatch_mc: independent units, relative sigma s).
Used by results/dac_requirements/README.md."""
import numpy as np
CV=0.327729  # mV per code
def table(k, seg, s, rng):
    nb = 9 - int(np.log2(k)); lb = nb - seg
    bit = np.array([(1 + s*rng.standard_normal(1 << b)).sum() for b in range(lb)])
    segm = (1 + s*rng.standard_normal(((1 << seg) - 1, 1 << lb))).sum(1) if seg else np.zeros(0)
    fixed = 1 + s*rng.standard_normal()
    off = np.arange(1 << nb)
    bits = (off[:, None] >> np.arange(lb)) & 1
    ln = bits @ bit + np.array([segm[:t].sum() for t in off >> lb])
    lp = (1 - bits) @ bit + fixed + np.array([segm[t:].sum() for t in off >> lb])
    return k * (ln - lp) / 2, off - (1 << nb) // 2
for name, k, seg, s in [("9b binary, today", 1, 0, .345), ("9b, 4 MSB thermometer", 1, 4, .345),
                        ("9b, 6 MSB thermometer", 1, 6, .345), ("8b binary, 2x-wide unit", 2, 0, .25),
                        ("8b, 4 MSB thermometer, 2x-wide", 2, 4, .25), ("8b binary, same unit (half area)", 2, 0, .345),
                        ("9b binary, sigma 6.4%", 1, 0, .064)]:
    rng = np.random.default_rng(7); worst = []; mono = 0; carry = []
    for _ in range(2000):
        v, c = table(k, seg, s, rng)
        sel = np.abs(c * k) <= 200
        step = np.diff(v[sel]); ideal = k
        worst.append(np.abs(step - ideal).max() * CV); mono += (step <= 0).any()
        i0 = np.where(c[sel] == 0)[0][0]; carry.append((step[i0 - 1] - ideal) * CV)
    print(f"{name:34s} carry-at-0 step error sigma {np.std(carry):5.2f} mV  worst step error median {np.median(worst):5.2f} mV  P(non-mono) {mono/2000:.2f}")
