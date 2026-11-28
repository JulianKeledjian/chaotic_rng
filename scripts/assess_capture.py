#!/usr/bin/env python3
"""Statistics and min-entropy estimates of a raw-bit capture from silicon.

Capture the output pins synchronously to clk (one sample per clk rising edge,
at the 10 MHz system clock), with a logic analyser or FPGA, as a text file of
one sample per line or a packed binary file:
  text   lines "raw_bit raw_valid raw_monitor_valid coarse_bit" (0/1, any separator)
  binary --binary: one byte per clock, bit 0 raw_bit_o, 1 raw_valid_o,
         2 raw_monitor_valid_o, 3 coarse_bit_o
Streams extracted:
  output   raw_bit_o where raw_valid_o (production bits: trained, no faults)
  monitor  raw_bit_o where raw_monitor_valid_o (every acquisition)
  coarse   coarse_bit_o where raw_monitor_valid_o (the chaotic symbol q)
For each: count, ones fraction, lag-1..8 autocorrelation, longest run,
acquisitions per clock, adjacent agreements per 1024 (the word-26 statistic)
and the 90B-style estimators of scripts/entropy_estimators.py (not the NIST
tool; use SP800-90B_EntropyAssessment on the same files for any claim).
At least 1,000,000 bits per stream are needed for meaningful estimates.

    python3 scripts/assess_capture.py capture.txt [--binary] [--json out.json]
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

import numpy as np


def load(path: Path, binary: bool) -> np.ndarray:
    if binary:
        b = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        return np.stack([(b >> k) & 1 for k in range(4)], axis=1)
    rows = np.loadtxt(path, dtype=np.int64, ndmin=2)
    if rows.shape[1] != 4:
        raise SystemExit("expected 4 columns: raw_bit raw_valid raw_monitor_valid coarse_bit")
    return rows & 1


def stats(bits: np.ndarray, clocks: int) -> dict:
    n = len(bits)
    r = dict(n_bits=int(n), per_clock=round(n / clocks, 6) if clocks else 0.0)
    if n < 2:
        return r
    s = bits.astype(np.int8)
    x = 2 * s.astype(np.float64) - 1
    r["ones"] = round(float(s.mean()), 6)
    r["autocorrelation"] = {k: round(float(np.mean(x[:-k] * x[k:])), 5) for k in range(1, 9) if n > k}
    change = np.flatnonzero(np.diff(s)) + 1
    runs = np.diff(np.r_[0, change, n])
    r["longest_run"] = int(runs.max())
    blocks = (n - 1) // 1024
    if blocks:
        agree = (s[1:1 + blocks * 1024] == s[:blocks * 1024]).reshape(blocks, 1024).sum(axis=1)
        r["agreements_per_1024"] = dict(min=int(agree.min()), mean=round(float(agree.mean()), 1), max=int(agree.max()))
    if n >= 1000:
        from entropy_estimators import assess
        r["min_entropy"] = {k: round(v, 4) if isinstance(v, float) else v for k, v in assess(s).items()}
        if n < 1_000_000:
            r["warning"] = "fewer than 1e6 bits: estimates are indicative only"
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path)
    ap.add_argument("--binary", action="store_true")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    c = load(a.capture, a.binary)
    raw, valid, mon, coarse = (c[:, k] for k in range(4))
    out = dict(capture=str(a.capture), clocks=int(len(c)),
               output=stats(raw[valid == 1], len(c)),
               monitor=stats(raw[mon == 1], len(c)),
               coarse=stats(coarse[mon == 1], len(c)))
    text = json.dumps(out, indent=1)
    if a.json:
        a.json.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
