"""Rank agreement and paired lift statistics used by the benches (pure, stdlib)."""
import random


def kendall_tau(x, y):
    """Tau-a over all pairs; ties count as neither concordant nor discordant."""
    n, s = len(x), 0
    for i in range(n):
        for j in range(i + 1, n):
            a, b = (x[i] > x[j]) - (x[i] < x[j]), (y[i] > y[j]) - (y[i] < y[j])
            s += a * b
    return s / (n * (n - 1) / 2) if n > 1 else 0.0


def discordant_pairs(rates):
    """Pairs out of the known order, where rates are listed best-first; a tie counts as out of order."""
    return sum(1 for i in range(len(rates)) for j in range(i + 1, len(rates)) if rates[i] <= rates[j])


def _ranks(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x, y):
    rx, ry = _ranks(x), _ranks(y)
    n = len(x)
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx) ** 0.5
    vy = sum((b - my) ** 2 for b in ry) ** 0.5
    return cov / (vx * vy) if vx and vy else 0.0


def paired_bootstrap(a, b, iters=2000, seed=0, alpha=0.05):
    """Mean of a_i - b_i and its percentile CI over resampled pairs: (lift, lo, hi)."""
    d = [float(x) - float(y) for x, y in zip(a, b)]
    if not d:
        return 0.0, 0.0, 0.0
    lift = sum(d) / len(d)
    rng = random.Random(seed)
    means = sorted(sum(d[rng.randrange(len(d))] for _ in d) / len(d) for _ in range(iters))
    lo = means[int(alpha / 2 * iters)]
    hi = means[min(iters - 1, int((1 - alpha / 2) * iters))]
    return round(lift, 12), round(lo, 12), round(hi, 12)


def icc_binary(groups):
    """Share of the variance of a 0/1 outcome that sits between groups (one-way ANOVA ICC(1)), clamped to [0, 1]."""
    groups = [g for g in groups if len(g) >= 2]
    if len(groups) < 2:
        return 0.0
    k = sum(len(g) for g in groups) / len(groups)
    grand = sum(sum(g) for g in groups) / sum(len(g) for g in groups)
    msb = sum(len(g) * (sum(g) / len(g) - grand) ** 2 for g in groups) / (len(groups) - 1)
    msw = sum(sum((x - sum(g) / len(g)) ** 2 for x in g) for g in groups) / sum(len(g) - 1 for g in groups)
    den = msb + (k - 1) * msw
    return max(0.0, min(1.0, (msb - msw) / den)) if den else 0.0
