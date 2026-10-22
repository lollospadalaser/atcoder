#!/usr/bin/env python3
"""Compare AtCoder -> Codeforces conversion candidates on the same data.

Candidates:
  site    - the two-point line from silverfoxxxy's converter.js (recovered from
            the GitHub repo: x1=0, x2=3900, y1=-940, y2=4215)
  linear  - least squares on the sampled pairs
  isotonic- monotone PAVA fit (our model)

Every candidate is scored with 5-fold cross-validation on users present on both
sites, so nothing is measured in-sample.

    eval_conversion.py [--folds 5]
"""
import argparse
import json
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fit_conversion import isotonic, interp  # noqa: E402


def site_line(ac):
    """convertAC2CFrating() from silverfoxxxy.github.io/rating-converter/converter.js"""
    x1, x2, y1, y2 = 0, 3900, -1000 + 60, 4130 + 85
    return int(((x2 * (ac - y1)) + (x1 * (y2 - ac))) / (y2 - y1))


def site_line_inverse(cf):
    """convertCF2ACrating() from the same file - the other direction."""
    x1, x2, y1, y2 = 0, 3900, -1000 + 60, 4130 + 85
    return int(((y2 * (cf - x1)) + (y1 * (x2 - cf))) / (x2 - x1))


def linear_fit(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return my, 0.0
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    return my - b * mx, b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--folds', type=int, default=5)
    ap.add_argument('--seed', type=int, default=11)
    args = ap.parse_args()

    cache_path = os.path.join(HERE, 'out', 'cf_rating_cache.json')
    map_path = os.path.join(HERE, 'out', 'cf_atcoder_map.json')
    if not os.path.exists(cache_path):
        sys.exit('run fit_conversion.py first')

    cache = json.load(open(cache_path))
    # pairs come from the sampled AtCoder ratings stored in the conversion file
    conv = json.load(open(map_path)) if os.path.exists(map_path) else {}
    samples_path = os.path.join(HERE, 'out', 'cf_sample_pairs.json')
    if not os.path.exists(samples_path):
        sys.exit('run fit_conversion.py again to dump pairs (out/cf_sample_pairs.json)')
    pairs = json.load(open(samples_path))
    print(f'{len(pairs)} pairs, {args.folds}-fold CV')

    random.seed(args.seed)
    idx = list(range(len(pairs)))
    random.shuffle(idx)
    folds = [idx[i::args.folds] for i in range(args.folds)]

    scores = {'site': [], 'linear': [], 'isotonic': [], 'identity': []}
    for f in folds:
        test = [pairs[i] for i in f]
        train = [pairs[i] for i in idx if i not in set(f)]
        xs = [p[0] for p in train]
        ys = [p[1] for p in train]
        a, b = linear_fit(xs, ys)
        pts = [(x, y) for x, y in isotonic(xs, ys)]
        compact = []
        for x, y in pts:
            if compact and abs(x - compact[-1][0]) < 40:
                continue
            compact.append([round(x), round(y)])
        for ac, cf in test:
            scores['site'].append(site_line(ac) - cf)
            scores['linear'].append(round(a + b * ac) - cf)
            scores['isotonic'].append(round(interp(compact, ac)) - cf)
            scores['identity'].append(ac - cf)

    for name in ('site', 'identity', 'linear', 'isotonic'):
        e = scores[name]
        a = sorted(abs(x) for x in e)
        print(f'{name:<9} MAE {statistics.mean(a):6.0f}  RMSE '
              f'{(sum(x*x for x in e)/len(e))**0.5:6.0f}  bias {statistics.mean(e):+6.0f}  '
              f'p90 {a[int(0.9*(len(a)-1))]:5.0f}  within100 {100*sum(1 for x in e if abs(x)<=100)/len(e):4.1f}%')
    print(f'\nfor reference: site maps AC 2000 -> CF {site_line(2000)}, '
          f'AC 2800 -> CF {site_line(2800)}')


if __name__ == '__main__':
    main()
