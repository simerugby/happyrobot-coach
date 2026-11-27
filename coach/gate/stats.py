"""Exact statistics for the gate. Pure functions, integer arithmetic where it matters, no I/O.

mixture_L is the uniform-prior mixture likelihood ratio on discordant pairs (S06 §4, STRATEGY §4):
    L(k, m) = 2^m * B(k+1, m-k+1) = 2^m / ((m+1) * C(m, k))
It is a test martingale under H0 (p = 1/2), so it stays valid at any stopping time.
The one-sided halves put the uniform prior on [1/2, 1] (up) or [0, 1/2] (harm), density 2:
    L_up + L_harm = 2 L,  using  I_{1/2}(k+1, m-k+1) = P(Bin(m+1, 1/2) >= k+1).
"""
import math
import random


def _km(k, m):
    for v in (k, m):
        if not isinstance(v, int) or isinstance(v, bool):
            raise TypeError(f"k and m must be integers, got {v!r}")
    if m < 0 or k < 0 or k > m:
        raise ValueError(f"need 0 <= k <= m, got k={k}, m={m}")


def _ratio(num, den):
    try:
        return num / den
    except OverflowError:
        return math.inf


def mixture_L(k, m):
    _km(k, m)
    return _ratio(2 ** m, (m + 1) * math.comb(m, k))


def mixture_L_up(k, m):
    """Evidence that the candidate wins more discordant pairs (prior on p in [1/2, 1])."""
    _km(k, m)
    return _ratio(sum(math.comb(m + 1, j) for j in range(0, k + 1)), (m + 1) * math.comb(m, k))


def mixture_L_harm(k, m):
    """Evidence that the candidate loses more discordant pairs (prior on p in [0, 1/2])."""
    _km(k, m)
    return _ratio(sum(math.comb(m + 1, j) for j in range(k + 1, m + 2)), (m + 1) * math.comb(m, k))


def sign_test_p(wins, losses):
    """Exact two-sided sign test, ties already dropped."""
    n = wins + losses
    if n == 0:
        return 1.0
    t = min(wins, losses)
    tail = sum(math.comb(n, j) for j in range(0, t + 1))
    return min(1.0, 2 * tail / 2 ** n)


def q95_signflip(m):
    """Exact 95th percentile of net = m - 2X, X ~ Bin(m, 1/2): the null spread of a net count over m discordant."""
    if m <= 0:
        return 0
    acc, need = 0, 0.95 * 2 ** m
    for x in range(m, -1, -1):  # net ascending
        acc += math.comb(m, x)
        if acc >= need:
            return m - 2 * x
    return m  # pragma: no cover


def quantile_of_flips(values, q=0.95, seed=0, exact_max=12, draws=4000):
    """q-quantile of sum(e_i * v_i) over random signs e_i (exact enumeration for <= exact_max values)."""
    vals = [v for v in values if v]
    n = len(vals)
    if n == 0:
        return 0.0
    if n <= exact_max:
        sums = []
        for mask in range(2 ** n):
            sums.append(sum(v if mask >> i & 1 else -v for i, v in enumerate(vals)))
    else:
        rng = random.Random(seed)
        sums = [sum(v if rng.random() < 0.5 else -v for v in vals) for _ in range(draws)]
    sums.sort()
    return float(sums[min(len(sums) - 1, max(0, math.ceil(q * len(sums)) - 1))])


def cluster_bootstrap(clusters, boot, seed, q_lo=0.025, q_hi=0.975):
    """Percentile CI of a ratio-of-sums mean, resampling whole clusters (S06 §8).

    clusters: list of (sum, count) in a fixed order. Returns (lo, hi) or (None, None) without data.
    Resample indices depend only on (len(clusters), boot, seed), so the CI moves monotonically with the data.
    """
    c = len(clusters)
    if c == 0 or sum(n for _, n in clusters) == 0:
        return None, None
    rng = random.Random(seed)
    idx = range(c)
    sums = [s for s, _ in clusters]
    cnts = [n for _, n in clusters]
    means = []
    for _ in range(boot):
        pick = rng.choices(idx, k=c)
        n = sum(cnts[i] for i in pick)
        means.append(sum(sums[i] for i in pick) / n if n else 0.0)
    means.sort()
    lo = means[max(0, math.floor(q_lo * boot))]
    hi = means[min(boot - 1, math.ceil(q_hi * boot) - 1)]
    return lo, hi
