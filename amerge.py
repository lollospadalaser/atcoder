#!/usr/bin/env python3
"""Merged rating: your Codeforces rating updated by your AtCoder contests too.

Method (no official conversion exists, so this is explicitly an approximation):
  1. every AtCoder performance is mapped to a Codeforces-equivalent performance
     with a monotone conversion fitted on users present on both sites
     (out/cf_atcoder_map.json, see fit_conversion.py / eval_conversion.py);
  2. each converted performance is applied to the running Codeforces rating with
     Codeforces' own rule, delta = (perf - rating) / 2;
  3. real Codeforces contests are applied with their official delta.

    amerge.py --cf-user lollospadalaser --ac-user lollospadalaser
              [--map out/cf_atcoder_map.json] [--csv out/merged.csv]
"""
import argparse
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api  # noqa: E402
from fit_conversion import interp  # noqa: E402


def cf_history(handle):
    url = f'https://codeforces.com/api/user.rating?handle={handle}'
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=40) as r:
        body = json.loads(r.read().decode())
    if body.get('status') != 'OK':
        sys.exit(f'codeforces: {body.get("comment")}')
    return [{'ts': row['ratingUpdateTimeSeconds'], 'name': row['contestName'],
             'rating': row['newRating'], 'delta': row['newRating'] - row['oldRating'],
             'source': 'cf'} for row in body['result']]


def load_map(path):
    if not os.path.exists(path):
        sys.exit(f'missing {path}: run fit_conversion.py first')
    data = json.load(open(path))
    return data['points'], data.get('mae')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cf-user', required=True)
    ap.add_argument('--ac-user', required=True)
    ap.add_argument('--map', default=os.path.join(HERE, 'out', 'cf_atcoder_map.json'))
    ap.add_argument('--csv', default=None)
    args = ap.parse_args()

    points, fit_mae = load_map(args.map)
    cf = cf_history(args.cf_user)
    hist = api.history(args.ac_user, ttl=None)
    ac = [h for h in hist if h.get('IsRated')]
    print(f'{len(cf)} Codeforces contests, {len(ac)} AtCoder contests')
    print(f'conversion: {len(points)} breakpoints, fit MAE {fit_mae} '
          f'(approximation, not official)')

    events = cf[:]
    for h in ac:
        perf = h.get('Performance')
        if perf is None:
            continue
        cfp = interp(points, perf)
        events.append({'ts': h['EndTime'] if isinstance(h['EndTime'], int)
                       else int(__import__('datetime').datetime.fromisoformat(
                           h['EndTime']).timestamp()),
                       'name': h['ContestScreenName'].split('/')[0] + ' (AtCoder)',
                       'perf': perf, 'cf_perf': cfp, 'source': 'ac'})
    events.sort(key=lambda e: e['ts'])

    rating = None
    rows = []
    for e in events:
        if e['source'] == 'cf':
            rating = e['rating']
            rows.append((e['ts'], e['name'], 'CF', None, rating, e['delta']))
        else:
            if rating is None:
                rating = 1500          # CF default for a new account
            delta = round((e['cf_perf'] - rating) / 2.0)
            rating += delta
            rows.append((e['ts'], e['name'], 'AC', e['perf'], rating, delta))

    start = next((r for r in rows if r[2] == 'CF'), None)
    if start is None:
        print('warning: no Codeforces contests found, starting from 1500')
    for ts, name, src, perf, new_rating, delta in rows[-15:]:
        extra = f' perf {perf:>5}' if perf is not None else ''
        print(f'{src}  {name[:42]:<42}{extra}  -> {new_rating:>5}  ({delta:+})')
    print(f'\nmerged final rating: {rating}')

    if args.csv:
        os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
        with open(args.csv, 'w') as fh:
            fh.write('timestamp,contest,source,ac_perf,rating,delta\n')
            for ts, name, src, perf, new_rating, delta in rows:
                fh.write(f'{ts},"{name}",{src},{perf or ""},{new_rating},{delta}\n')
        print(f'wrote {args.csv}')


if __name__ == '__main__':
    main()
