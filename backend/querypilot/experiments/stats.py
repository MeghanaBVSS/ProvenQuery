"""Statistics for paired latency samples. Seeded, so the same samples always give the same verdict."""

import math
import random
import statistics

P95_MIN_SAMPLES = 20


def percentile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def p95(xs: list[float]) -> float | None:
    """None below 20 samples: with fewer, the 95th percentile is just the maximum under another name."""
    return percentile(xs, 0.95) if len(xs) >= P95_MIN_SAMPLES else None


def bootstrap_ratio(base: list[float], cand: list[float], n: int = 2000, seed: int = 7) -> tuple[float, float]:
    """95% confidence interval of median(base) / median(cand)."""
    rng = random.Random(seed)  # noqa: S311, resampling needs no cryptographic quality
    ratios = sorted(
        statistics.median(rng.choices(base, k=len(base))) / max(statistics.median(rng.choices(cand, k=len(cand))), 1e-6) for _ in range(n)
    )
    return ratios[int(n * 0.025)], ratios[int(n * 0.975) - 1]


def mann_whitney_p(a: list[float], b: list[float]) -> float:
    """Two-sided p-value, normal approximation with tie correction."""
    pooled = sorted([(v, 0) for v in a] + [(v, 1) for v in b])
    n = len(pooled)
    ranks = [0.0] * n
    ties = 0.0
    i = 0
    while i < n:
        j = i
        while j + 1 < n and pooled[j + 1][0] == pooled[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        t = j - i + 1
        ties += t**3 - t
        i = j + 1
    n1, n2 = len(a), len(b)
    u = sum(r for r, (_, g) in zip(ranks, pooled, strict=True) if g == 0) - n1 * (n1 + 1) / 2
    var = n1 * n2 / 12 * ((n + 1) - ties / (n * (n - 1)))
    if var <= 0:
        return 1.0
    z = (abs(u - n1 * n2 / 2) - 0.5) / math.sqrt(var)
    return min(1.0, math.erfc(max(z, 0) / math.sqrt(2)))
