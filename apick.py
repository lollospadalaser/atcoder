#!/usr/bin/env python3
"""Pick a random ABC / ARC / AGC you have never solved a problem in.

Eligible = rated (rate_change != '-'), type in abc/arc/agc, started on/after
--since, and zero accepted submissions from you in it. Results are drawn from a
persisted pool, so the contest list is fetched once and refreshed daily.

    apick.py --user lollospadalaser [--type abc,arc,agc] [--since 2019-01-01]
             [--count 1] [--exclude abc350,abc351]
"""
import argparse
import datetime as dt
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api  # noqa: E402

STATE = os.path.join(HERE, 'out', 'pick_state.json')
DAY = 24 * 3600


def epoch(date_str):
    return int(dt.datetime.strptime(date_str, '%Y-%m-%d').replace(
        tzinfo=dt.timezone.utc).timestamp())


def solved_contests(user, refresh=False):
    key = f'subs__{user.lower()}__solved'
    cached = api._read(api._path(key))
    if cached and not refresh and (dt.datetime.now().timestamp() - os.path.getmtime(api._path(key))) < DAY:
        return set(cached)
    subs = api.submissions(user)
    out = sorted({s['problem_id'].split('_')[0] for s in subs
                  if s.get('result') == 'AC'})
    api._write(api._path(key), out)
    return set(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--type', default='abc,arc,agc')
    ap.add_argument('--since', default='2019-01-01')
    ap.add_argument('--count', type=int, default=1)
    ap.add_argument('--exclude', default='')
    ap.add_argument('--refresh', action='store_true')
    args = ap.parse_args()

    kinds = {k.strip().lower() for k in args.type.split(',') if k.strip()}
    since = epoch(args.since)
    exclude = {c.strip() for c in args.exclude.split(',') if c.strip()}

    contests = api.contests(refresh=args.refresh)
    solved = solved_contests(args.user, refresh=args.refresh)

    pool = []
    for c in contests:
        cid = c['id']
        kind = ''.join(ch for ch in cid if ch.isalpha())
        if kind not in kinds:
            continue
        if c.get('rate_change') in (None, '-'):
            continue
        if c['start_epoch_second'] < since:
            continue
        if cid in solved or cid in exclude:
            continue
        pool.append(cid)

    if not pool:
        sys.exit('no eligible contest')
    picks = random.sample(pool, min(args.count, len(pool)))
    print(f'pool: {len(pool)} eligible contests '
          f'({", ".join(f"{k}:{sum(1 for c in pool if c.startswith(k))}" for k in sorted(kinds))})')
    for cid in picks:
        meta = next(c for c in contests if c['id'] == cid)
        date = dt.datetime.fromtimestamp(meta['start_epoch_second'],
                                         dt.timezone.utc).strftime('%Y-%m-%d')
        print(f'{cid}  {date}  rated {meta["rate_change"]}  https://atcoder.jp/contests/{cid}')

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    hist = api._read(STATE) or {'picks': []}
    hist['picks'] = (hist.get('picks', []) + picks)[-200:]
    api._write(STATE, hist)


if __name__ == '__main__':
    main()
