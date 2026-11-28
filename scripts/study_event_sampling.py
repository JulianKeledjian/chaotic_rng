#!/usr/bin/env python3
"""Event-based (non-uniform) samplers against every-decision output.

Runs the calibrated twin (revision-9 one-shot profile) and applies event
samplers to the raw noise-comparator decisions:
  pair events (Von Neumann), window events (|comparator input| < T, an ideal
  detector using the twin's ground-truth input), and a random walk with an
  adaptive centre (first passage of +/-T).
Reports events per decision, output bias, lag-1 correlation, the SP 800-90B-
style min-entropy of the event bits (scripts/entropy_estimators.py; not the
NIST tool) and their product, bit per decision. Two cases: corrected (mode 2,
background adaptation) and uncorrected (mode 0, slow-memory disturbance).
See docs/AUDIT_2026-11.md §13 and ../notes/adaptive_event_sampling.md.
"""
from __future__ import annotations
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from entropy_estimators import assess  # noqa: E402

PROFILE = ROOT / "model/configs/implementation/gf180_10mhz_timer_update1.yaml"
CODE_V = 0.000305721            # comparator-input volts per DAC code (profile)
SIGMA = 0.003 / CODE_V          # assumed comparator noise, codes
TRAIN, N = 4096, 400_000


def run(extra, mode=None):
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        t = re.sub(r"(?m)^samples:.*$", f"samples: {TRAIN + N}", PROFILE.read_text()) + extra
        if mode is not None:
            t = re.sub(r"(?m)^mode:.*$", f"mode: {mode}", t)
        (d / "p.yaml").write_text(t)
        subprocess.run([str(ROOT / "model/build/rng_impl"), "--config", str(d / "p.yaml"), "--out", str(d / "r")],
                       check=True, capture_output=True)
        return pd.read_csv(d / "r.csv").iloc[TRAIN:]


def von_neumann(b):
    a, c = b[0:len(b) // 2 * 2:2], b[1:len(b) // 2 * 2:2]
    k = a != c
    return a[k], k.sum() / len(b)


def window(m, t_codes):
    v = m.det_codes.to_numpy() + m.noise_v.to_numpy() / CODE_V   # comparator input, codes
    k = np.abs(v) < t_codes
    return m.raw.to_numpy()[k], k.mean()


def random_walk(b, t, step=.25):
    out, s, centre = [], 0, 0.0
    for x in b:
        s += 1 if x else -1
        if s >= t + centre or s <= -t + centre:
            up = s >= t + centre
            out.append(int(up))
            centre += step if up else -step   # adaptive calibration: equalise the two events
            s = 0
    return np.array(out), len(out) / len(b)


def line(name, bits, rate):
    bits = np.asarray(bits, int)
    h = assess(bits[:1 << 17])["min"] if len(bits) >= 20000 else float("nan")
    lag = np.corrcoef(bits[:-1], bits[1:])[0, 1]
    print(f"   {name:36s} events/decision {rate:6.3f}  ones {bits.mean():.3f}  lag1 {lag:+.3f}  "
          f"min-H {h:.3f}  -> {rate * h:.3f} bit/decision")


def main():
    cases = (("nominal, mode 2, background adaptation", "background_log2: 4\nhold_on_saturation: true\n", None),
             ("slow memory, mode 0 (no correction)",
              "theta1: 0.0004\ntheta2: -0.0002\nbeta: [0.006, -0.005, 0.004, -0.003]\n", 0))
    for label, extra, mode in cases:
        m = run(extra, mode)
        raw = m.raw.to_numpy()
        print(f"{label}: true mean min-entropy {(-np.log2(np.maximum(m.p, 1 - m.p))).mean():.3f} bit/decision")
        line("every decision", raw, 1.0)
        line("pair events (Von Neumann)", *von_neumann(raw))
        for t in (0.1, 0.3):
            line(f"window |v| < {t} sigma (ideal detector)", *window(m, t * SIGMA))
        for t in (2, 4):
            line(f"random walk +/-{t}, adaptive centre", *random_walk(raw[:200_000], t))


if __name__ == "__main__":
    main()
