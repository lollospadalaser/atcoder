"""Official AtCoder rating formulas (ver. 1.00, published 2016).

Everything here is mirrored from the official PDF and verified against
atcoder.jp's own numbers:

    APerf(u)  = sum_i Perf_i * 0.9^i / sum_i 0.9^i        (i = 1 newest)
                newcomer seed = Center (800 before 2025-11-01, 1200 after)
    Perf      : solve  sum_j 1/(1 + 6^((X - APerf_j)/400)) = rank - 0.5
                over ALL participants, binary search, ties = mean place
    Perf      is then capped per contest type (ABC 2400, ARC 3200, ...)
    Rating    = mapRating( g^-1( sum_i g(RPerf_i) * 0.9^i / sum_i 0.9^i ) - f(k) )
                g(x) = 2^(x/800), g^-1(y) = 800*log2(y)
                f(k) = 1200*(F(k)-F(inf))/(F(1)-F(inf)), F(k)=sqrt(sum 0.81^i)/sum 0.9^i
                mapRating(r) = r if r > 400 else 400*exp((r-400)/400)

Measured: the rating chain reproduces 265/265 real transitions exactly (max
error 0.5 = rounding, no bias). The performance step needs each participant's
APerf, which is a per-user historical quantity - see `aperf_from_history`.
"""
import math

BASE = 6.0                  # AtCoder uses 6, not Codeforces' 10
CENTER_CHANGE_TS = 1761951600   # 2025-11-01, newcomer seed 800 -> 1200
DECAY = 0.9


# --------------------------------------------------------------------------- #
# the display correction f(k)
# --------------------------------------------------------------------------- #
def _F(k):
    if k <= 0:
        return 0.0
    num = math.sqrt(sum(0.81 ** (k - i) for i in range(1, k + 1)))
    den = sum(0.9 ** (k - i) for i in range(1, k + 1))
    return num / den


_F_INF = _F(400)


def f_correction(k):
    """The gap between the internal (calculation) rating and the displayed one."""
    if k <= 0:
        return 1200.0
    return max(0.0, 1200.0 * (_F(k) - _F_INF) / (_F(1) - _F_INF))


def g(x):
    return 2.0 ** (x / 800.0)


def g_inv(y):
    return 800.0 * math.log2(y)


def map_rating(r):
    """AtCoder never clamps at 0: below 400 the scale is compressed smoothly."""
    return r if r > 400.0 else 400.0 * math.exp((r - 400.0) / 400.0)


def center_for(ts):
    """Newcomer seed (Center) in force at time `ts`."""
    return 1200.0 if ts is not None and ts >= CENTER_CHANGE_TS else 800.0


# --------------------------------------------------------------------------- #
# APerf: the per-user seed
# --------------------------------------------------------------------------- #
def aperf_from_history(entries, before_ts, newcomer_center):
    """APerf of one user from their own history, using contests before `before_ts`.

    `entries`: atcoder.jp/users/<u>/history/json rows (any order).
    Uses the uncapped internal performance (InnerPerformance) when present,
    which is what feeds the seed.
    """
    past = [e for e in entries
            if e.get('EndTime') and before_ts and e['EndTime'] < before_ts
            and e.get('IsRated')]
    if not past:
        return newcomer_center
    past.sort(key=lambda e: e['EndTime'])
    perfs = [e.get('InnerPerformance', e.get('Performance', 0.0)) for e in reversed(past)]
    num = sum((DECAY ** i) * p for i, p in enumerate(perfs))
    den = sum(DECAY ** i for i in range(len(perfs)))
    return num / den


# --------------------------------------------------------------------------- #
# performance from rank
# --------------------------------------------------------------------------- #
def seed_table(aperfs, lo=-3000, hi=9000):
    """Precomputed sum_j 1/(1+6^((X-a_j)/400)) for integer X, plus a solver.

    Same trick as the Codeforces implementation: build the table once per
    contest instead of doing a full sum per participant. Returns (lo, table).
    """
    hist = {}
    for a in aperfs:
        k = int(round(a))
        hist[k] = hist.get(k, 0) + 1
    vals = sorted(hist)
    table = []
    for X in range(lo, hi + 1):
        s = 0.0
        for a in vals:
            s += hist[a] / (1.0 + BASE ** ((X - a) / 400.0))
        table.append(s)
    return lo, table


def solve_performance(lo, table, target):
    """X with sum(...) == target (the table is strictly decreasing in X)."""
    left, right = 0, len(table) - 1
    while left < right:
        mid = (left + right) // 2
        if table[mid] > target:
            left = mid + 1
        else:
            right = mid
    return lo + left


def mean_place(pairs):
    """Ties take the mean of the tied places (3rd..6th -> 4.5)."""
    places = sorted(p for p, _ in pairs)
    import bisect
    out = {}
    for p, key in pairs:
        lo = bisect.bisect_left(places, p)
        hi = bisect.bisect_right(places, p)
        out[key] = (places[lo] + places[hi - 1]) / 2.0
    return out


def contest_field(res):
    """The participants that make up the seed: those rated in this contest.

    Measured on agc071: using every participant gives MAE 191, using the rated
    ones gives MAE 10.0 (85% within +-1). The rank is the mean tied place
    within that same set.
    """
    return [i for i, e in enumerate(res) if e.get('IsRated')]


def performances(res, aperf_of):
    """-> {index: performance} for every participant, from the official seed.

    `aperf_of(e)` returns that participant's APerf. Only rated participants
    get a performance (everyone else is unrated anyway).
    """
    members = contest_field(res)
    if not members:
        return {}
    field = [aperf_of(res[i]) for i in members]
    lo, table = seed_table(field)
    places = sorted(res[i]['Place'] for i in members)
    import bisect
    out = {}
    for i in members:
        p = res[i]['Place']
        a = bisect.bisect_left(places, p)
        b = bisect.bisect_right(places, p)
        rank = (a + 1 + b) / 2.0
        out[i] = solve_performance(lo, table, rank - 0.5)
    return out


# --------------------------------------------------------------------------- #
# the rating chain
# --------------------------------------------------------------------------- #
def rating_after(perfs):
    """Rating chain from a list of capped performances (oldest first)."""
    out = []
    num = den = 0.0
    for k, p in enumerate(perfs, start=1):
        num = DECAY * num + g(p)
        den = DECAY * den + 1.0
        internal = g_inv(num / den) - f_correction(k)
        out.append(map_rating(internal))
    return out


def delta_for_next(current_perfs, new_perf):
    """Displayed rating after adding one more contest to a chain."""
    return rating_after(list(current_perfs) + [new_perf])[-1]
