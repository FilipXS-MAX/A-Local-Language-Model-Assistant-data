"""Statistical helpers used by report_set6_v1.py and the article: Wilson interval, cluster bootstrap over
intents (10,000 resamples, seed 42), Cochran's Q test, exact McNemar test."""
import json
import math
import random
from collections import defaultdict

from scipy.stats import binomtest, chi2

LANGS = ("sk", "en", "de")
B = 10000
random.seed(42)


def wilson(k, n, z=1.96):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def cluster_boot(clusters):
    """clusters = [(k_correct, n)]; 95% percentile interval of the proportion."""
    rng = random.Random(42)
    m = len(clusters)
    vals = []
    for _ in range(B):
        s = [clusters[rng.randrange(m)] for _ in range(m)]
        vals.append(sum(k for k, _ in s) / sum(n for _, n in s))
    vals.sort()
    return vals[int(0.025 * B)], vals[int(0.975 * B) - 1]


def cochran_q(rows):
    """rows = [[0/1 x k]], one row per cluster."""
    k = len(rows[0])
    col = [sum(r[j] for r in rows) for j in range(k)]
    rs = [sum(r) for r in rows]
    n = sum(col)
    den = k * n - sum(x * x for x in rs)
    if den == 0:
        return 0.0, 1.0
    q = (k - 1) * (k * sum(c * c for c in col) - n * n) / den
    return q, chi2.sf(q, k - 1)


def mcnemar_exact(b, c):
    return 1.0 if b + c == 0 else binomtest(b, b + c, 0.5).pvalue

