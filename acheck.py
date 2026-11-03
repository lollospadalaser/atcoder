#!/usr/bin/env python3
"""Check the two formula steps against atcoder.jp's own numbers - offline.

`abench.py` does the same but with `--chain` it fetches one history per
participant (thousands of requests, minutes to hours). This one only uses what
is already in cache/:

  * performance: rebuild the contest's seed from the 150 neighbouring contests
    (atlib.field), turn every rated participant's rank into a performance and
    compare it with the official `Performance` column;
  * chain: replay every cached user history through the official rating chain
    (capped performances, Center by contest date) and compare with official
    `NewRating`.

    acheck.py                       # the contests in out/virtual_state.json
    acheck.py --contest abc467 abc300
    acheck.py --chain-only
"""
import argparse
import bisect
import datetime
import glob
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api, field as fieldmod, formula, ranges  # noqa: E402

CAP_MARGIN = 1.0        # a performance at the contest cap is not comparable


def perf_check(cid):
    res = api.results(cid)
    members = formula.contest_field(res)
    if not members:
        return None
    amap = fieldmod.aperf_map(cid, k=150)
    center = fieldmod.contest_center(cid)
    seed = [amap.get(res[i]['UserScreenName'], center) for i in members]
    lo, table = formula.seed_table(seed)
    cap = ranges.perf_cap(cid, ranges.parse_rate_change(
        (api.contest_meta(cid) or {}).get('rate_change')))
    places = sorted(res[i]['Place'] for i in members)
    # the last place is shared by everyone who scored nothing (no submissions):
    # a "mean tied place" does not model them and AtCoder gives them no useful
    # performance either - skip that block instead of polluting the MAE
    last = places[-1]
    errs = []
    for i in members:
        off = res[i].get('Performance') or 0
        if not off or res[i]['Place'] == last:
            continue
        if cap is not None and off >= cap - CAP_MARGIN:
            continue
        p = res[i]['Place']
        a = bisect.bisect_left(places, p)
        b = bisect.bisect_right(places, p)
        errs.append(formula.solve_performance(lo, table, (a + 1 + b) / 2.0 - 0.5) - off)
    return errs


def chain_check(limit=None):
    metas = {c['id']: c for c in api.contests()}
    files = sorted(glob.glob(os.path.join(HERE, 'cache', 'hist__*.json')))
    if limit:
        files = files[:limit]
    errs = []
    users = 0
    for path in files:
        try:
            hist = json.load(open(path))
        except (OSError, ValueError):
            continue
        rated = [h for h in hist if h.get('IsRated')]
        rated.sort(key=lambda h: h['EndTime'])
        if len(rated) < 2:
            continue
        perfs = []
        ok = True
        for h in rated:
            cid = h['ContestScreenName'].split('.')[0]
            meta = metas.get(cid)
            if meta is None:
                ok = False
                break
            p = h.get('InnerPerformance', h.get('Performance'))
            if p is None:
                ok = False
                break
            cap = ranges.perf_cap(cid, ranges.parse_rate_change(meta.get('rate_change')))
            perfs.append(min(p, cap) if cap is not None else p)
        if not ok:
            continue
        users += 1
        errs.extend(pred - h['NewRating']
                    for pred, h in zip(formula.rating_after(perfs), rated))
    return errs, users


def show(label, errs):
    if not errs:
        print(f'{label}: no samples')
        return
    a = sorted(abs(x) for x in errs)
    print(f'{label}: n={len(errs)}  MAE {statistics.mean(a):.2f}  bias '
          f'{statistics.mean(errs):+.2f}  p90 {a[int(0.9 * (len(a) - 1))]:.2f}  '
          f'max {a[-1]:.2f}  exact {100 * sum(1 for x in errs if abs(x) < 0.5) / len(errs):.1f}%')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--contest', nargs='*')
    ap.add_argument('--chain-only', action='store_true')
    ap.add_argument('--no-chain', action='store_true')
    args = ap.parse_args()

    if not args.chain_only:
        cids = args.contest
        if not cids:
            state = api._read(os.path.join(HERE, 'out', 'virtual_state.json')) or {}
            cids = [c['contest'] for c in (state.get('contests') or [])]
        for cid in cids:
            errs = perf_check(cid)
            show(f'performance {cid}', errs)
    if not args.no_chain:
        errs, users = chain_check()
        show(f'rating chain ({users} users)', errs)


if __name__ == '__main__':
    main()
