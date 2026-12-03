#!/usr/bin/env python3
"""Min-entropy estimators for binary sequences, after NIST SP 800-90B §6.3.

A reimplementation for comparing configurations of this design. It is not
the NIST reference tool (SP800-90B_EntropyAssessment) and must not be quoted
as a validated assessment. Binary alphabet only (k = 2). Results are bits of
min-entropy per bit; the assessment is the minimum over the ten estimators.

    from entropy_estimators import assess
    report = assess(bits)          # numpy array of 0/1
"""
from __future__ import annotations
import math
import numpy as np
try:
    from numba import njit
except ImportError:          # same results, pure Python (slower): the container image has no numba
    def njit(*a, **k):
        return a[0] if a and callable(a[0]) else (lambda f: f)

Z = 2.576  # 99 % one-sided bound used throughout §6.3


def _upper(p, n):
    return min(1.0, p + Z * math.sqrt(p * (1 - p) / (n - 1)))


# ------------------------------------------------------------- §6.3.1 MCV
def mcv(s):
    p = max(s.mean(), 1 - s.mean())
    return -math.log2(_upper(p, len(s)))


# ------------------------------------------------------- §6.3.2 collision
def collision(s):
    t, i, n = [], 0, len(s)
    while i < n - 1:
        if s[i] == s[i + 1]:
            t.append(2); i += 2
        elif i < n - 2:
            t.append(3); i += 3
        else:
            break
    t = np.array(t, float)
    x = t.mean() - Z * t.std(ddof=1) / math.sqrt(len(t))
    # E[t] = 2p^2 + 2q^2 + 6pq = 2 + 2pq for a binary source; decreasing in p >= 1/2
    if x >= 2.5:
        return 1.0
    lo, hi = .5, 1.0
    for _ in range(60):
        p = (lo + hi) / 2
        (lo, hi) = (p, hi) if 2 + 2 * p * (1 - p) > x else (lo, p)
    return -math.log2(lo)


# ---------------------------------------------------------- §6.3.3 Markov
def markov(s):
    p1 = s.mean(); p0 = 1 - p1
    a, b = s[:-1], s[1:]
    n0, n1 = np.sum(a == 0), np.sum(a == 1)
    p00 = np.sum((a == 0) & (b == 0)) / n0 if n0 else 0.0
    p11 = np.sum((a == 1) & (b == 1)) / n1 if n1 else 0.0
    p01, p10 = 1 - p00, 1 - p11
    with np.errstate(divide="ignore"):
        lg = lambda v: math.log2(v) if v > 0 else -math.inf
        cands = [lg(p0) + 127 * lg(p00), lg(p0) + 64 * lg(p01) + 63 * lg(p10),
                 lg(p0) + lg(p01) + 126 * lg(p11), lg(p1) + lg(p10) + 126 * lg(p00),
                 lg(p1) + 64 * lg(p10) + 63 * lg(p01), lg(p1) + 127 * lg(p11)]
    return min(-max(cands) / 128, 1.0)


# ----------------------------------------------------- §6.3.4 compression
def compression(s, b=6, d=1000):
    n = len(s) // b
    blocks = s[:n * b].reshape(n, b) @ (1 << np.arange(b - 1, -1, -1))
    last = np.zeros(1 << b, np.int64)
    dist = np.empty(n - d, np.int64)
    for i in range(1, n + 1):
        v = blocks[i - 1]
        if i > d:
            dist[i - d - 1] = i - last[v] if last[v] else i
        last[v] = i
    nu = n - d
    lg = np.log2(dist)
    xbar = lg.mean()
    sigma = .5907 * math.sqrt(max(np.sum(lg * lg) / (nu - 1) - xbar * xbar, 0))
    xp = xbar - Z * sigma / math.sqrt(nu)
    u = np.arange(1, n + 1, dtype=float)
    logu = np.log2(u)

    def g(z):
        a = logu * np.exp((u - 1) * math.log1p(-z)) if z < 1 else np.where(u == 1, 0.0, 0.0)
        cs = np.cumsum(a)
        t = np.arange(d + 1, n + 1)
        return (z * z * cs[t - 2].sum() + z * a[t - 1].sum()) / nu

    k = 1 << b
    f = lambda p: g(p) + (k - 1) * g((1 - p) / (k - 1))
    lo, hi = 1 / k, 1 - 1e-12
    if xp >= f(lo):
        return 1.0
    for _ in range(60):
        p = (lo + hi) / 2
        (lo, hi) = (p, hi) if f(p) > xp else (lo, p)
    return min(1.0, -math.log2(lo) / b)


# ------------------------------------------------ tuple counts (§6.3.5-6)
def _tuple_counts(s, t, h):
    """Rolling 64-bit hash of every t-tuple (h holds the (t-1)-tuple hashes)."""
    nh = h[:-1] * np.uint64(0x9E3779B97F4A7C15) + s[t - 1:].astype(np.uint64) + np.uint64(1)
    _, counts = np.unique(nh, return_counts=True)
    return nh, counts


def t_tuple_lrs(s):
    n = len(s)
    with np.errstate(over="ignore"):
        h = np.zeros(n + 1, np.uint64)
        pmax_tt, pmax_lrs, t = 0.0, 0.0, 0
        u = None
        while True:
            t += 1
            h, counts = _tuple_counts(s, t, h)
            top = counts.max()
            if top >= 35:
                pmax_tt = max(pmax_tt, (top / (n - t + 1)) ** (1 / t))
            elif u is None:
                u = t
            if u is not None:
                if top < 2:
                    break
                pairs = np.sum(counts * (counts - 1) / 2)
                pw = pairs / ((n - t + 1) * (n - t) / 2)
                pmax_lrs = max(pmax_lrs, pw ** (1 / t))
            if t > 4096:
                break
    return -math.log2(_upper(pmax_tt, n)), -math.log2(_upper(pmax_lrs, n))


# ---------------------------------------------- predictors (§6.3.7-10)
def _local(r, n):
    """P_local from the longest run r-1 of correct predictions in n trials."""
    def prob(p):
        q = 1 - p
        x = 1.0
        for _ in range(10):
            x = 1 + q * p ** r * x ** (r + 1)
        return (1 - p * x) / ((r + 1 - r * x) * q) / x ** (n + 1)
    lo, hi = 1e-12, 1 - 1e-12
    if prob(hi) > .99:
        return hi
    for _ in range(80):
        p = (lo + hi) / 2
        try:
            v = prob(p)
        except (OverflowError, ZeroDivisionError):
            v = 0.0
        (lo, hi) = (p, hi) if v > .99 else (lo, p)
    return lo


def _predictor_entropy(correct):
    n = len(correct)
    c = int(correct.sum())
    pg = 1 - .01 ** (1 / n) if c == 0 else _upper(c / n, n)
    run = best = 0
    for v in correct:
        run = run + 1 if v else 0
        best = max(best, run)
    pl = _local(best + 1, n)
    return -math.log2(max(pg, pl, .5))


@njit(cache=True)
def _multi_mcw(s):
    w = np.array([63, 255, 1023, 4095])
    n = len(s)
    ones = np.zeros(4, np.int64)
    score = np.zeros(4, np.int64)
    out = np.zeros(n - w[0], np.bool_)
    cs = np.zeros(n + 1, np.int64)
    for i in range(n):
        cs[i + 1] = cs[i] + s[i]
    winner = 0
    for i in range(w[0], n):
        pred = np.full(4, -1)
        for j in range(4):
            if i >= w[j]:
                o = cs[i] - cs[i - w[j]]
                pred[j] = 1 if 2 * o > w[j] else 0
        if pred[winner] >= 0:
            out[i - w[0]] = pred[winner] == s[i]
        for j in range(4):
            if pred[j] == s[i]:
                score[j] += 1
                if score[j] >= score[winner]:
                    winner = j
    return out


@njit(cache=True)
def _lag(s, depth=128):
    n = len(s)
    score = np.zeros(depth, np.int64)
    out = np.zeros(n - 1, np.bool_)
    winner = 0
    for i in range(1, n):
        if i > winner:
            out[i - 1] = s[i - winner - 1] == s[i]
        for d in range(depth):
            if i > d and s[i - d - 1] == s[i]:
                score[d] += 1
                if score[d] >= score[winner]:
                    winner = d
    return out


@njit(cache=True)
def _multi_mmc(s, depth=16, max_entries=100000):
    n = len(s)
    # counts[d][ctx, y] in a flat array; d = 1..depth, ctx < 2^d
    offs = np.zeros(depth + 1, np.int64)
    for d in range(1, depth + 1):
        offs[d] = offs[d - 1] + (1 << d) * 2 if d > 1 else 4
    offs = np.zeros(depth + 2, np.int64)
    for d in range(1, depth + 1):
        offs[d + 1] = offs[d] + (1 << d) * 2
    counts = np.zeros(offs[depth + 1], np.int64)
    entries = np.zeros(depth + 1, np.int64)
    score = np.zeros(depth + 1, np.int64)
    out = np.zeros(n - 2, np.bool_)
    winner = 1
    for i in range(2, n):
        # train on the transition ending at s[i-1]
        for d in range(1, depth + 1):
            if d < i:
                ctx = 0
                for k in range(i - 1 - d, i - 1):
                    ctx = ctx * 2 + s[k]
                idx = offs[d] + ctx * 2 + s[i - 1]
                if counts[idx] == 0:
                    if entries[d] >= max_entries:
                        continue
                    entries[d] += 1
                counts[idx] += 1
        pred = np.full(depth + 1, -1)
        for d in range(1, depth + 1):
            if d <= i:
                ctx = 0
                for k in range(i - d, i):
                    ctx = ctx * 2 + s[k]
                c0 = counts[offs[d] + ctx * 2]
                c1 = counts[offs[d] + ctx * 2 + 1]
                if c0 + c1 > 0:
                    pred[d] = 1 if c1 >= c0 else 0
        if pred[winner] >= 0:
            out[i - 2] = pred[winner] == s[i]
        for d in range(1, depth + 1):
            if pred[d] == s[i]:
                score[d] += 1
                if score[d] >= score[winner]:
                    winner = d
    return out


@njit(cache=True)
def _lz78y(s, b=16, max_dict=65536):
    n = len(s)
    offs = np.zeros(b + 2, np.int64)
    for j in range(1, b + 1):
        offs[j + 1] = offs[j] + (1 << j)
    present = np.zeros(offs[b + 1], np.bool_)
    counts = np.zeros(offs[b + 1] * 2, np.int64)
    size = 0
    out = np.zeros(n - b - 1, np.bool_)
    for i in range(b + 1, n):
        for j in range(b, 0, -1):
            ctx = 0
            for k in range(i - j - 1, i - 1):
                ctx = ctx * 2 + s[k]
            e = offs[j] + ctx
            if not present[e] and size < max_dict:
                present[e] = True
                size += 1
            if present[e]:
                counts[e * 2 + s[i - 1]] += 1
        pred, best = -1, 0
        for j in range(b, 0, -1):
            ctx = 0
            for k in range(i - j, i):
                ctx = ctx * 2 + s[k]
            e = offs[j] + ctx
            if present[e]:
                c0, c1 = counts[e * 2], counts[e * 2 + 1]
                y, c = (1, c1) if c1 >= c0 else (0, c0)
                if c > best:
                    pred, best = y, c
        out[i - b - 1] = pred == s[i]
    return out


def assess(bits):
    s = np.ascontiguousarray(np.asarray(bits, dtype=np.int64) & 1)
    r = dict(mcv=mcv(s), collision=collision(s), markov=markov(s), compression=compression(s))
    r["t_tuple"], r["lrs"] = t_tuple_lrs(s)
    r["multi_mcw"] = _predictor_entropy(_multi_mcw(s))
    r["lag"] = _predictor_entropy(_lag(s))
    r["multi_mmc"] = _predictor_entropy(_multi_mmc(s))
    r["lz78y"] = _predictor_entropy(_lz78y(s))
    r = {k: float(v) for k, v in r.items()}
    r["min"] = min(r.values())
    r["n_bits"] = int(len(s))
    return r


if __name__ == "__main__":
    import json, sys
    rng = np.random.default_rng(1)
    for name, bits in (("uniform", rng.integers(0, 2, 1 << 17)),
                       ("bias 0.75", (rng.random(1 << 17) < .75).astype(int))):
        print(name, json.dumps({k: round(v, 4) for k, v in assess(bits).items()}))
