#!/usr/bin/env python3
"""Build AtCoder <-> Codeforces rating pairs with zero extra requests.

Codeforces publishes every rated user in a single `user.ratedList` call, and the
AtCoder handles come from results we already cached. Intersecting the two gives
matched pairs without probing either site handle by handle.

    build_pairs.py [--cf-json /tmp/cf_rated.json] [--out out/cf_sample_pairs.json]

Caveat: the AtCoder rating is the one from the cached contest (OldRating at that
date) while the Codeforces rating is current, so the scatter includes real
time drift. It biases every candidate the same way, which is what matters when
comparing them.
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def atcoder_ratings():
    """handle -> AtCoder rating, newest cached contest wins."""
    out = {}
    files = sorted(glob.glob(os.path.join(HERE, 'cache', 'results__*.json')),
                   key=os.path.getmtime)
    for path in files:
        try:
            rows = json.load(open(path))
        except (OSError, ValueError):
            continue
        for e in rows:
            if not e.get('IsRated'):
                continue
            rating = e.get('OldRating') or 0
            if rating:
                out[e['UserScreenName']] = rating
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cf-json', default='/tmp/cf_rated.json')
    ap.add_argument('--out', default=os.path.join(HERE, 'out', 'cf_sample_pairs.json'))
    args = ap.parse_args()

    ac = atcoder_ratings()
    print(f'{len(ac)} AtCoder handles from cached contests')
    if not os.path.exists(args.cf_json):
        sys.exit(f'missing {args.cf_json}: '
                 f'curl -o /tmp/cf_rated.json "https://codeforces.com/api/'
                 f'user.ratedList?activeOnly=false&includeRetired=true"')

    cf = {}
    with open(args.cf_json) as fh:
        body = json.load(fh)
    for u in body['result']:
        r = u.get('rating')
        if r:
            cf[u['handle'].lower()] = r
    print(f'{len(cf)} Codeforces rated users')

    pairs = sorted((ac[h], cf[h.lower()]) for h in ac if h.lower() in cf)
    print(f'{len(pairs)} matched pairs')
    if len(pairs) < 30:
        sys.exit('too few pairs')

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    json.dump(pairs, open(args.out, 'w'))
    print(f'wrote {args.out}')
    lo = [p for p in pairs if p[0] < 1500]
    hi = [p for p in pairs if p[0] >= 2000]
    print(f'  AtCoder < 1500: {len(lo)} pairs, mean CF {sum(p[1] for p in lo)/max(1,len(lo)):.0f}')
    print(f'  AtCoder >= 2000: {len(hi)} pairs, mean CF {sum(p[1] for p in hi)/max(1,len(hi)):.0f}')


if __name__ == '__main__':
    main()
