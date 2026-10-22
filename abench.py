#!/usr/bin/env python3
"""Verify the AtCoder formulas against atcoder.jp's own numbers.

Ground truth: the contest results JSON (`Performance`, `NewRating`).
Checks, per contest:
  * performance  -> implied X vs official Performance (uncapped ones only)
  * rating chain -> recompute every user's rating from their official
                    performances and compare with official NewRating

The performance step needs each participant's APerf, i.e. their own historical
weighted mean of performances. `--field-mode exact` fetches those histories
(cached forever); `--field-mode rating` approximates APerf by the rating, which
is the cheap fallback for contests with thousands of participants.

Usage:
    abench.py --contest agc071 [--field-mode exact|rating] [--chain]
"""
import argparse
import statistics
import sys

sys.path.insert(0, '/Users/lollo/Desktop/Programmi/atcoder')
from atlib import api, formula, ranges  # noqa: E402


def center_for_contest(cid, ts):
    base = cid[:3]
    if ts is not None and ts >= formula.CENTER_CHANGE_TS:
        return 1200.0
    return {'agc': 1200.0, 'arc': 1000.0, 'abc': 800.0}.get(base, 800.0)


def make_aperf(res, mode):
    end_ts = res[0].get('EndTime')
    cid = res[0].get('ContestScreenName', '').split('/')[0]
    center = center_for_contest(cid, None)
    cache = {}

    def aperf_of(e):
        name = e['UserScreenName']
        if name in cache:
            return cache[name]
        if mode == 'rating':
            val = float(e.get('OldRating') or center)
        else:
            try:
                hist = api.history(name, ttl=None)
            except Exception:
                hist = []
            val = formula.aperf_from_history(hist, end_ts, center)
        cache[name] = val
        return val
    return aperf_of


def stats(label, errs):
    if not errs:
        print(f'{label}: no samples')
        return
    a = sorted(abs(x) for x in errs)
    print(f'{label}: n={len(errs):>5}  MAE {statistics.mean(a):7.2f}  bias {statistics.mean(errs):+7.2f}  '
          f'median {statistics.median(errs):+6.1f}  p90 {a[int(0.9*(len(a)-1))]:6.1f}  '
          f'within1 {100*sum(1 for x in errs if abs(x)<=1)/len(errs):5.1f}%  '
          f'exact {100*sum(1 for x in errs if abs(x)<0.5)/len(errs):5.1f}%')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--contest', required=True)
    ap.add_argument('--field-mode', default='exact', choices=['exact', 'rating'])
    ap.add_argument('--chain', action='store_true', help='also verify the rating chain')
    args = ap.parse_args()
    cid = args.contest

    res = api.results(cid)
    meta = api.contest_meta(cid) or {}
    rr = ranges.parse_rate_change(meta.get('rate_change'))
    cap = ranges.perf_cap(cid, rr)
    print(f'{cid}: {len(res)} participants | rated range {ranges.fmt(rr)} | perf cap {cap} '
          f'| rated {sum(1 for e in res if e.get("IsRated"))}')

    computed = formula.performances(res, make_aperf(res, args.field_mode))
    errs = []
    for i, X in computed.items():
        e = res[i]
        off = e.get('Performance') or 0
        if not off:
            continue
        if cap is not None and off >= cap - 1:
            continue
        errs.append(X - off)
    stats(f'performance (field={args.field_mode})', errs)

    if args.chain:
        derrs, perrs = [], []
        for e in res:
            if not e.get('IsRated'):
                continue
            hist = api.history(e['UserScreenName'], ttl=None)
            rated = [h for h in hist if h.get('IsRated')]
            rated.sort(key=lambda h: h['EndTime'])
            perfs = [h.get('Performance') for h in rated]
            if not perfs:
                continue
            chain = formula.rating_after(perfs)
            for pred, row in zip(chain, rated):
                derrs.append(pred - row['NewRating'])
                perrs.append(pred - row['NewRating'])
        stats('rating chain (new - official)', derrs)


if __name__ == '__main__':
    main()
