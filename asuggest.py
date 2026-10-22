#!/usr/bin/env python3
"""Suggest unsolved AtCoder problems at your level, using kenkoooo difficulty.

Difficulty comes straight from AtCoder Problems (`problem-models.json`), an IRT
estimate on the same scale as your rating - no recomputation. The link always
points at the original ABC/ARC/AGC task, not at a practice/ADT mirror.

    asuggest.py --rating 1800 [--count 10] [--spread 200,350]
                [--user lollospadalaser] [--since 2021-01-01] [--include-experimental]
"""
import argparse
import datetime as dt
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api  # noqa: E402

ORIGINAL = re.compile(r'^(abc|arc|agc)\d+$')


def canonical_contests():
    """problem_id -> (contest_id, index) preferring the original series contest."""
    merged = api.get_json('https://kenkoooo.com/atcoder/resources/merged-problems.json',
                          'merged-problems', ttl=24 * 3600)
    best = {}
    for m in merged:
        pid = m['id']
        cid = m.get('contest_id') or ''
        cur = best.get(pid)
        rank = (0 if ORIGINAL.match(cid) else 1, len(cid))
        if cur is None or rank < cur[0]:
            best[pid] = (rank, cid, m.get('problem_index', ''))
    return {k: (v[1], v[2]) for k, v in best.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--rating', type=int, default=None,
                    help='defaults to your current rating from history')
    ap.add_argument('--count', type=int, default=10)
    ap.add_argument('--spread', default='200,350', help='difficulty below,above your rating')
    ap.add_argument('--since', default=None, help='only contests starting on/after this date')
    ap.add_argument('--include-experimental', action='store_true')
    args = ap.parse_args()

    rating = args.rating
    if rating is None:
        hist = api.history(args.user, ttl=None)
        rated = [h for h in hist if h.get('IsRated')]
        if not rated:
            sys.exit('no rated contests: pass --rating')
        rating = rated[-1]['NewRating']
        print(f'rating {rating} (from {args.user})')

    below, above = (int(x) for x in args.spread.split(','))
    lo, hi = rating - below, rating + above

    since_ts = None
    if args.since:
        since_ts = int(dt.datetime.strptime(args.since, '%Y-%m-%d').replace(
            tzinfo=dt.timezone.utc).timestamp())
    starts = {c['id']: c['start_epoch_second'] for c in api.contests()}

    models = api.problem_models()
    merged = canonical_contests()
    solved = {s['problem_id'] for s in api.submissions(args.user)
              if s.get('result') == 'AC'}

    pool = []
    for pid, m in models.items():
        diff = m.get('difficulty')
        if diff is None or pid in solved:
            continue
        if not (lo <= diff <= hi):
            continue
        if m.get('is_experimental') and not args.include_experimental:
            continue
        # 'abc214_f' -> contest 'abc214', index 'F'; merged-problems is only a
        # fallback because it also lists practice/ADT mirrors for the same task
        cid, _, suffix = pid.rpartition('_')
        if cid in starts:
            index = suffix.upper()
        else:
            cid, index = merged.get(pid, (None, ''))
        if not cid:
            continue
        if since_ts and starts.get(cid, 0) < since_ts:
            continue
        pool.append((diff, pid, index, cid))
    if not pool:
        sys.exit(f'no unsolved problems in [{lo}, {hi}]')

    for diff, pid, index, cid in sorted(random.sample(pool, min(args.count, len(pool)))):
        date = dt.datetime.fromtimestamp(starts.get(cid, 0), dt.timezone.utc).strftime('%Y-%m-%d')
        print(f'{diff:>5}  {index:<2} {cid:<10} {date}  https://atcoder.jp/contests/{cid}/tasks/{pid}')
    print(f'\n{len(pool)} candidates in [{lo}, {hi}]')


if __name__ == '__main__':
    main()
