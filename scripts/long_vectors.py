#!/usr/bin/env python3
"""Long random closed-form vectors for three-way RTL / Python / C++ twin checks.

Each case runs thousands of samples with adaptation enabled, so learning,
saturation, rolling-window boundaries and LFSR progression are exercised far
beyond the short unit vectors in digital_reference.py.
"""
from __future__ import annotations
import argparse, random
from pathlib import Path
from digital_reference import Reference, configuration, packed


def build(path: Path, seed: int, samples: int) -> int:
    rng = random.Random(seed)
    lines = []; count = 0
    for case in range(12):
        mode = case % 4
        weights = [rng.randrange(-6000, 6001) for _ in range(4)] + [rng.randrange(-16384, 16385) for _ in range(4)]
        cfg = configuration(mode, weights, adapt=True, window=rng.choice((5, 6, 7, 8)),
                            training=rng.choice((samples // 2, samples, 65535)))
        cfg[1] = rng.choice((1, 13, 64, 255)); cfg[2] = rng.choice((1, 7, 64, 255))
        cfg[5:9] = [rng.randrange(1, 65536) for _ in range(4)]
        lines.append(f"0 {packed(cfg,24):0144x}\n")
        model = Reference(cfg)
        bias = rng.random()
        n = samples if mode != 3 else samples // 4
        for k in range(n):
            coarse = rng.randrange(2)
            raw = int(rng.random() < bias) if case % 3 else (k * 7919 >> 3) & 1
            line, fault = model.sample(coarse, raw)
            lines.append(line); count += 1
            if fault: break
    path.write_text("".join(lines))
    return count


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path); ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--samples", type=int, default=2000)
    a = ap.parse_args()
    print(build(a.out, a.seed, a.samples))
