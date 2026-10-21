"""Anytime-valid confidence sequences for a mean of [0, 1] values, by betting.

A trimmed copy of `confseq.betting.betting_cs` with its default settings (hedged capital process, predictable
plug-in empirical-Bernstein bets, theta = 1/2, trunc_scale = 1/2), from the confseq package
(https://github.com/gostevehoward/confseq, MIT License, Copyright (c) 2021 confseq developers). The package itself
does not install here (it builds a C++ extension), and this one function only needs numpy.

Methods:
- Waudby-Smith & Ramdas, "Estimating means of bounded random variables by betting", JRSS-B 86(1), 2024
  (arXiv 2010.09686).
- Waudby-Smith & Ramdas, "Confidence sequences for sampling without replacement", NeurIPS 2020 (arXiv 2006.04347):
  with a finite population of size N sampled in uniformly random order, the interval targets the population mean
  and shrinks to a point once every member is seen.

"Anytime-valid" is what makes adaptive stopping safe: with probability >= 1 - alpha the intervals contain the true
mean at every step simultaneously, so stopping when the interval first falls inside one tier does not break the
guarantee (a fixed-n bootstrap or t-interval would).
"""
import math

import numpy as np


def _bets(x, alpha, prior_mean=0.5, prior_variance=0.25, fake_obs=1):
    """confseq.betting_strategies.lambda_predmix_eb with fixed_n=None and no truncation."""
    t = np.arange(1, len(x) + 1)
    mu_hat = np.minimum((fake_obs * prior_mean + np.cumsum(x)) / (t + fake_obs), 1)
    sigma2 = (fake_obs * prior_variance + np.cumsum((x - mu_hat) ** 2)) / (t + fake_obs)
    sigma2_prev = np.append(prior_variance, sigma2[:-1])
    lam = np.sqrt(2 * np.log(1 / alpha) / (t * np.log(1 + t) * sigma2_prev))
    lam[np.isnan(lam)] = 0
    return lam


def _capital(x, m, lam, N, sign, trunc_scale=0.5):
    """One-sided capital process (confseq.betting.betting_mart with theta=1 or 0) for every candidate mean in m.

    x: (n,), m: (g, 1). Returns (g, n)."""
    n = len(x)
    if N is not None:
        t = np.arange(1, n + 1)
        s_prev = np.append(0, np.cumsum(x)[:-1])
        mu = (N * m - s_prev) / (N - (t - 1))
    else:
        mu = np.broadcast_to(m, (len(m), n)).astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        if sign > 0:
            lt = np.minimum(lam, trunc_scale / mu)
            lt = np.maximum(lt, -trunc_scale / (1 - mu))
            mult = 1 + lt * (x - mu)
        else:
            lt = np.minimum(lam, trunc_scale / (1 - mu))
            lt = np.maximum(lt, -trunc_scale / mu)
            mult = 1 - lt * (x - mu)
        mult = np.where(np.isinf(lt) & (x - mu == 0), 1.0, mult)
        cap = np.cumprod(mult, axis=1)
    cap[np.isnan(cap)] = 0
    cap[(mu < 0) | (mu > 1)] = math.inf
    return cap


def betting_cs(x, alpha=0.05, N=None, breaks=1000, running_intersection=True):
    """Lower and upper confidence sequences (arrays of len(x)) for the mean of x in [0, 1].

    N: population size when x is a uniformly random draw without replacement from a finite population.
    Same output as confseq.betting.betting_cs(x, alpha=alpha, N=N, breaks=breaks,
    running_intersection=running_intersection) with its other defaults."""
    x = np.clip(np.asarray(x, dtype=float), 0.0, 1.0)
    n = len(x)
    if n == 0:
        return np.zeros(0), np.zeros(0)
    theta = 0.5
    lam = _bets(x, alpha * theta)
    grid = np.arange(0, 1 + 1 / breaks, step=1 / breaks)[:, None]
    pos = _capital(x, grid, lam, N, +1)
    neg = _capital(x, grid, lam, N, -1)
    inside = np.maximum(theta * pos, (1 - theta) * neg) <= 1 / alpha  # (g, n)
    lo, hi = np.zeros(n), np.ones(n)
    for j in range(n):
        idx = np.flatnonzero(inside[:, j])
        if len(idx):
            lo[j], hi[j] = grid[idx[0], 0], grid[idx[-1], 0]
    lo = np.maximum(0, lo - 1 / breaks)
    hi = np.minimum(1, hi + 1 / breaks)
    if N is not None:  # what is known for sure from the values seen so far
        t = np.arange(1, n + 1)
        s = np.cumsum(x)
        lo = np.maximum(lo, s / N)
        hi = np.minimum(hi, 1 - (t - s) / N)
    if running_intersection:
        lo, hi = np.maximum.accumulate(lo), np.minimum.accumulate(hi)
    return lo, hi
