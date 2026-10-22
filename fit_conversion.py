#!/usr/bin/env python3
"""Fit an AtCoder -> Codeforces rating conversion from users on both sites.

There is no official conversion (the community converter is gone), so we build
one from data: take AtCoder contestants, look up the same handle on Codeforces,
and fit a monotone piecewise-linear map with isotonic regression (PAVA). The
result is stored as breakpoints and is explicitly an approximation.

    fit_conversion.py [--min-cf 800] [--out out/cf_atcoder_map.json]
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api, formula  # noqa: E402

CF = 'https://codeforces.com/api/user.info?handles='
MIN_CF_WAIT = 2.0
last = [0.0]


def cf_ratings(handles):
    """handle -> CF rating, batched through user.info."""
    out = {}

    def chunk(batch):
        """user.info fails the whole call if ONE handle is unknown -> bisect.

        Codeforces 403s an IP that polls fast: one request every `MIN_CF_WAIT`
        seconds, and a 403 aborts the whole run instead of retrying deeper.
        """
        if not batch:
            return {}
        wait = MIN_CF_WAIT - (time.time() - last[0])
        if wait > 0:
            time.sleep(wait)
        url = CF + ';'.join(batch)
        last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = json.loads(r.read().decode())
            if body.get('status') != 'OK':
                raise ValueError(body.get('comment'))
            return {u['handle'].lower(): u.get('rating') for u in body['result']}
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                raise SystemExit('codeforces returned 403: rate limited, wait ~30 min '
                                 'and rerun (progress is cached)')
            if len(batch) == 1:
                return {}
            mid = len(batch) // 2
            merged = chunk(batch[:mid])
            merged.update(chunk(batch[mid:]))
            return merged
        except Exception:
            if len(batch) == 1:
                return {}
            mid = len(batch) // 2
            merged = chunk(batch[:mid])
            merged.update(chunk(batch[mid:]))
            return merged

    batches = [handles[i:i + 20] for i in range(0, len(handles), 20)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(chunk, batches):
            if res:
                out.update(res)
    return out


def isotonic(xs, ys):
    """PAVA fit of a non-decreasing function, returns breakpoints."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    blocks = []           # [sum_y, count, sum_x]
    for i in order:
        blocks.append([ys[i], 1, xs[i]])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            y, c, sx = blocks.pop()
            blocks[-1][0] += y
            blocks[-1][1] += c
            blocks[-1][2] += sx
    return [(b[2] / b[1], b[0] / b[1]) for b in blocks]


def write_map(pairs, args):
    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    pts = isotonic(xs, ys)
    compact = []
    for x, y in pts:
        if compact and abs(x - compact[-1][0]) < 40:
            continue
        compact.append([round(x), round(y)])
    errs = [interp(compact, x) - y for x, y in pairs]
    mae = sum(abs(e) for e in errs) / len(errs)
    bias = sum(errs) / len(errs)
    print(f'fit: {len(compact)} breakpoints, in-sample MAE {mae:.0f}, bias {bias:+.0f}')
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    json.dump({'source': 'isotonic fit on users present on AtCoder and Codeforces',
               'n': len(pairs), 'mae_in_sample': round(mae, 1), 'bias': round(bias, 1),
               'points': compact}, open(args.out, 'w'), indent=1)
    print(f'wrote {args.out}')
    for x, y in compact[:5] + compact[-3:]:
        print(f'  AtCoder {x:>5} -> CF {y:>5}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--contests', default='arc180,agc071')
    ap.add_argument('--out', default='out/cf_atcoder_map.json')
    ap.add_argument('--limit', type=int, default=600, help='how many AtCoder handles to probe')
    ap.add_argument('--top', type=int, default=200,
                    help='also include the N highest-rated handles (yield on CF is far higher)')
    args = ap.parse_args()

    # if build_pairs.py already produced pairs, use them: no probing at all
    pairs_path = os.path.join(HERE, 'out', 'cf_sample_pairs.json')
    if os.path.exists(pairs_path) and not os.environ.get('AT_PROBE'):
        pairs = json.load(open(pairs_path))
        print(f'using {len(pairs)} pairs from build_pairs.py (no probing)')
        write_map(pairs, args)
        return

    samples = {}
    for cid in args.contests.split(','):
        try:
            res = api.results(cid)
        except Exception:
            continue
        for e in res:
            if not e.get('IsRated') or not e.get('OldRating'):
                continue
            samples.setdefault(e['UserScreenName'], e['OldRating'])
    print(f'{len(samples)} AtCoder handles sampled')
    import random
    handles = list(samples)
    random.seed(7)
    random.shuffle(handles)
    handles = handles[:args.limit]
    ranked = sorted(samples, key=lambda h: -samples[h])[:args.top]
    handles = list(dict.fromkeys(handles + ranked))

    cache_path = os.path.join(HERE, 'out', 'cf_rating_cache.json')
    cache = {}
    if os.path.exists(cache_path):
        cache = json.load(open(cache_path))
    todo = [h for h in handles if h.lower() not in cache]
    print(f'probing {len(todo)} handles on Codeforces ({len(handles)-len(todo)} cached)')
    fresh = cf_ratings(todo) if todo else {}
    cache.update(fresh)
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    json.dump(cache, open(cache_path, 'w'))
    ratings = {h: cache.get(h.lower()) for h in handles if cache.get(h.lower())}
    pairs = [(samples[h], r) for h, r in ratings.items()
             if r and h.lower() in {k.lower() for k in samples}]
    pairs.sort()
    print(f'{len(pairs)} matched on Codeforces')

    if len(pairs) < 50:
        sys.exit('not enough overlap to fit a conversion')

    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    pts = isotonic(xs, ys)

    # round the breakpoints to something compact and stable
    compact = []
    for x, y in pts:
        if compact and abs(x - compact[-1][0]) < 40:
            continue
        compact.append([round(x), round(y)])

    errs = []
    for x, y in pairs:
        pred = interp(compact, x)
        errs.append(pred - y)
    mae = sum(abs(e) for e in errs) / len(errs)
    bias = sum(errs) / len(errs)
    print(f'fit: {len(compact)} breakpoints, MAE {mae:.0f}, bias {bias:+.0f} '
          f'(raw scatter, not cross-validated)')

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    json.dump(pairs, open(os.path.join(HERE, 'out', 'cf_sample_pairs.json'), 'w'))
    with open(args.out, 'w') as fh:
        json.dump({'source': 'isotonic fit on users present on AtCoder and Codeforces',
                   'contests': args.contests, 'n': len(pairs),
                   'mae': round(mae, 1), 'bias': round(bias, 1),
                   'points': compact}, fh, indent=1)
    print(f'wrote {args.out}')
    for x, y in compact[:6] + compact[-3:]:
        print(f'  AtCoder {x:>5} -> CF {y:>5}')


def interp(points, x):
    if x <= points[0][0]:
        return points[0][1] + (x - points[0][0])
    if x >= points[-1][0]:
        return points[-1][1] + (x - points[-1][0])
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


if __name__ == '__main__':
    main()
