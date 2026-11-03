#!/usr/bin/env python3
"""Simulate an AtCoder rating from virtual contests.

AtCoder records nothing for virtual participation, so there is no history to
extend: this keeps its own chain. You give the rank you got in the virtual run
(the standings page of your run shows it), the tool turns it into a performance
with the official seed and appends it to a saved chain.

    asimulate.py --contest abc300 --rank 1500
    asimulate.py --contest abc300 --perf 1750
    asimulate.py --list
    asimulate.py --reset

No newcomer exaggeration: measured on 358,178 real rating transitions, the
official chain applied to the official performances reproduces NewRating to MAE
0.25, and a debut rating is exactly mapRating(perf - 1200). Adding the 1.5
"exaggeration" pushed the first rating to MAE 61.8 - that step does not exist.

State lives in out/sim_<handle>.json.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api, field as fieldmod, formula, ranges  # noqa: E402

STATE_DIR = os.path.join(HERE, 'out')


def center_for(cid):
    return {'agc': 1200.0, 'arc': 1000.0, 'abc': 800.0}.get(
        ranges.contest_kind(cid), 800.0)


def state_path(handle):
    return os.path.join(STATE_DIR, f'sim_{handle}.json')


def load(handle):
    path = state_path(handle)
    if os.path.exists(path):
        return json.load(open(path))
    return {'handle': handle, 'contests': []}


def save(handle, state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = state_path(handle) + '.tmp'
    json.dump(state, open(tmp, 'w'), indent=1)
    os.replace(tmp, state_path(handle))


def rating_now(state):
    perfs = [c['rperf'] for c in state['contests']]
    return formula.rating_after(perfs)[-1] if perfs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--handle', default='lollospadalaser')
    ap.add_argument('--contest')
    ap.add_argument('--rank', type=int)
    ap.add_argument('--perf', type=float)
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--reset', action='store_true')
    ap.add_argument('--no-window', action='store_true',
                    help='refuse the neighbouring-contest seed (needs cached histories)')
    args = ap.parse_args()

    state = load(args.handle)

    if args.reset:
        save(args.handle, {'handle': args.handle, 'contests': []})
        print('simulation reset')
        return

    if args.list or not args.contest:
        if not state['contests']:
            print('no simulated contests yet')
            return
        chain = formula.rating_after([c['rperf'] for c in state['contests']])
        print(f'{"contest":<12}{"rank":>6}{"perf":>7}{"rperf":>7}{"rating":>8}{"delta":>7}')
        prev = None
        for c, rating in zip(state['contests'], chain):
            delta = '' if prev is None else f'{rating - prev:+.0f}'
            print(f'{c["contest"]:<12}{c["rank"]:>6}{c["perf"]:>7.0f}'
                  f'{c["rperf"]:>7.0f}{rating:>8.0f}{delta:>7}')
            prev = rating
        print(f'\nsimulated rating: {chain[-1]:.0f} after {len(chain)} contests')
        return

    cid = args.contest
    res = api.results(cid)
    meta = api.contest_meta(cid) or {}
    rr = ranges.parse_rate_change(meta.get('rate_change'))
    cap = ranges.perf_cap(cid, rr)
    rated_n = sum(1 for e in res if e.get('IsRated'))
    print(f'{cid}: {len(res)} participants, {rated_n} rated | range {ranges.fmt(rr)} '
          f'| cap {cap if cap else "none"}')

    # a first contest needs no special case: the chain's f(1) already gives
    # rating = perf - 1200, exactly what AtCoder does for a debut
    first = not state['contests']
    if args.perf is not None:
        perf = float(args.perf)
        rank = args.rank or 0
    elif args.rank is not None:
        rank = args.rank
        field_vals = None
        if not args.no_window:
            print('  building the seed from neighbouring contests (~150 requests)', flush=True)
            amap = fieldmod.aperf_map(cid, k=150)
            center = center_for(cid)   # not as a get() default: it walks contests.json
            field_vals = [amap.get(res[i]['UserScreenName'], center)
                          for i in formula.contest_field(res)]
        else:
            field_vals = []
            for i in formula.contest_field(res):
                e = res[i]
                hist = api._read(api._path(f'hist__{e["UserScreenName"].lower()}'))
                if hist is None:
                    sys.exit('missing cached history; drop --no-window or run prefetch.py')
                field_vals.append(formula.aperf_from_history(hist, res[0].get('EndTime'),
                                                             center_for(cid)))
        lo, table = formula.seed_table(field_vals)
        rank = max(1, min(rated_n, rank))
        perf = formula.solve_performance(lo, table, rank - 0.5)
    else:
        sys.exit('pass --rank or --perf')

    rperf = perf if cap is None else min(perf, cap)
    state['contests'].append({'contest': cid, 'rank': rank, 'perf': perf, 'rperf': rperf})
    save(args.handle, state)

    before = rating_now({'contests': state['contests'][:-1]})
    after = rating_now(state)
    print(f'performance {perf:.1f} -> RPerf {rperf:.1f}')
    if before is None:
        print(f'rating after 1st contest: {after:.0f}')
    else:
        print(f'rating {before:.0f} -> {after:.0f} ({after - before:+.0f})')


if __name__ == '__main__':
    main()
