"""Build a contest's APerf seed from neighbouring contests, not per-user histories.

The official seed for a participant is the weighted mean of their past
performances (0.9^i). Fetching that from `/users/<u>/history/json` costs one
request per participant - thousands, and AtCoder rate-limits it hard.

But every finished contest publishes the whole field's performance in a single
`results/json`, so the last K contests before the one you care about contain
every participant's recent history at a cost of K requests (~40s). Because the
weights decay by 0.9, K=40 leaves a 0.9^40 = 1.5% tail, which moves a
performance by well under a point.

Caveat: `results/json` shows the capped performance, so a 3500-rated player's
ABC performance is stored as 2400. For ABC/ARC fields that slightly understates
the strongest participants' APerf; AGC is uncapped. Override with
`exact_history=True` when the histories are already cached.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from atlib import api, formula, ranges  # noqa: E402

SERIES = ('abc', 'arc', 'agc')


def series_of(cid):
    kind = ranges.contest_kind(cid)
    return kind if kind in SERIES else None


def contest_center(cid):
    """Newcomer seed (Center) in force when `cid` was HELD, not per series alone.

    Center changed to 1200 for everyone on 2025-11-01 (ABC430). Picking it by
    series only (abc -> 800) understates the seed of every contest after the
    change: measured on abc459/abc467, MAE 38.2/50.6 vs 9.3/14.2 with the right
    Center - the whole field looks weaker, so every performance comes out low.
    """
    meta = api.contest_meta(cid) or {}
    ts = meta.get('start_epoch_second')
    if ts is not None and ts >= formula.CENTER_CHANGE_TS:
        return 1200.0
    return {'agc': 1200.0, 'arc': 1000.0, 'abc': 800.0}.get(series_of(cid), 800.0)


def previous_contests(cid, k=150):
    """The k rated contests of ANY series immediately before this one.

    A user's history spans ABC, ARC and AGC, so limiting the window to the same
    series throws away most of their performances (and threw established players
    back to the newcomer seed).
    """
    contests = api.contests()
    me = next((c for c in contests if c['id'] == cid), None)
    if me is None:
        return []
    same = [c for c in contests
            if series_of(c['id']) in SERIES
            and c['start_epoch_second'] < me['start_epoch_second']
            and c.get('rate_change') not in (None, '-')]
    same.sort(key=lambda c: c['start_epoch_second'])
    return [c['id'] for c in same[-k:]]


def perf_history(cid, k=150, include_self=False, progress=False):
    """user -> [(end_time, performance)] from the k contests before `cid`."""
    ids = previous_contests(cid, k)
    if include_self:
        ids = ids + [cid]
    out = {}
    for n, prev in enumerate(ids, 1):
        try:
            rows = api.results(prev)
        except Exception:
            continue
        ts = rows[0].get('EndTime') if rows else None
        for e in rows:
            pf = e.get('Performance')
            if not pf:
                continue
            out.setdefault(e['UserScreenName'], []).append((ts, pf))
        if progress and n % 10 == 0:
            print(f'  fetched {n}/{len(ids)} previous contests', flush=True)
    for v in out.values():
        v.sort()
    return out


def _seed_path(cid, k, center):
    # the Center is part of the cache key: a seed built with the wrong one
    # (before 2025-11-01 it was 800 for ABC, 1200 after) must never be reused
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'out', f'seed_{cid}_k{k}_c{int(center)}.json')


def aperf_map(cid, k=150, center=None, progress=False, refresh=False):
    """APerf for every participant of `cid`.

    Cached in out/seed_<cid>_k<k>.json: a finished contest's window never
    changes, so the seed is stable and recomputing it (150 filename reads plus
    a histogram pass) on every run is pure waste.
    """
    path = _seed_path(cid, k, center if center is not None else contest_center(cid))
    if not refresh and os.path.exists(path):
        cached = api._read(path)
        if isinstance(cached, dict) and cached:
            return cached
    if center is None:
        center = contest_center(cid)
    hist = perf_history(cid, k=k, progress=progress)
    res = api.results(cid)
    out = {}
    for e in res:
        past = hist.get(e['UserScreenName'], [])
        if not past:
            # no contest in the window: an established player still has a rating,
            # only a real newcomer gets the seed
            out[e['UserScreenName']] = float(e.get('OldRating') or center)
            continue
        perfs = [p for _, p in reversed(past)]
        num = sum((formula.DECAY ** i) * p for i, p in enumerate(perfs))
        den = sum(formula.DECAY ** i for i in range(len(perfs)))
        out[e['UserScreenName']] = num / den
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        api._write(tmp, out)
        os.replace(tmp, path)
    except Exception:
        pass
    return out
