#!/usr/bin/env python3
"""Predict your AtCoder performance and rating with the official formulas.

Given a contest and a rank (or a performance), this rebuilds the contest's seed
from every rated participant's APerf and solves the official equation

    sum_j 1/(1 + 6^((X - APerf_j)/400)) = rank - 0.5

then feeds the (capped) performance through the official rating chain.

    apredict.py --contest abc300 --rank 1200
    apredict.py --contest abc300 --perf 1850
    apredict.py --contest abc300 --target 1900     # what do I need for 1900?

Participants whose history is not cached fall back to their rating as the APerf
proxy; the coverage line says how much of the seed is exact.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api, field as fieldmod, formula, ranges  # noqa: E402


def center_for(cid, ts=None):
    if ts is not None and ts >= formula.CENTER_CHANGE_TS:
        return 1200.0
    return {'agc': 1200.0, 'arc': 1000.0, 'abc': 800.0}.get(
        ranges.contest_kind(cid), 800.0)


def build_seed(res, cid):
    """APerf per rated participant: exact history when cached, else the
    cheap neighbouring-contest window (~60 requests for the whole field)."""
    end_ts = res[0].get('EndTime')
    center = center_for(cid, None)
    exact = windowed = proxy = 0
    window = None
    field = []
    for i in formula.contest_field(res):
        e = res[i]
        path = api._path(f'hist__{e["UserScreenName"].lower()}')
        hist = api._read(path) if os.path.exists(path) else None
        if hist is not None:
            field.append(formula.aperf_from_history(hist, end_ts, center))
            exact += 1
            continue
        if window is None:
            if os.environ.get('AT_NO_WINDOW'):
                window = {}
            else:
                print('  building APerf from neighbouring contests (cheap fallback)',
                      flush=True)
                window = fieldmod.aperf_map(cid, k=150)
        if e['UserScreenName'] in window:
            field.append(window[e['UserScreenName']])
            windowed += 1
        else:
            field.append(float(e.get('OldRating') or center))
            proxy += 1
    return field, exact, windowed, proxy


def _epoch(value):
    """history EndTime is an ISO string, contest starts are epoch seconds."""
    if isinstance(value, int):
        return value
    import datetime as dt
    try:
        return int(dt.datetime.fromisoformat(value).timestamp())
    except (TypeError, ValueError):
        return 0


def my_chain(user, before_ts=None):
    hist = api.history(user, ttl=None)
    rated = sorted([h for h in hist if h.get('IsRated')], key=lambda h: _epoch(h['EndTime']))
    if before_ts:
        rated = [h for h in rated if _epoch(h['EndTime']) < before_ts]
    return [h.get('Performance') for h in rated]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--contest', required=True)
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--rank', type=int)
    ap.add_argument('--perf', type=int)
    ap.add_argument('--target', type=int, help='rating you want after this contest')
    args = ap.parse_args()

    cid = args.contest
    res = api.results(cid)
    meta = api.contest_meta(cid) or {}
    rr = ranges.parse_rate_change(meta.get('rate_change'))
    cap = ranges.perf_cap(cid, rr)
    field, exact, windowed, proxy = build_seed(res, cid)
    lo, table = formula.seed_table(field)

    rated_n = len(field)
    print(f'{cid}: {len(res)} participants, {rated_n} rated | range {ranges.fmt(rr)} | '
          f'cap {cap if cap else "none"}')
    print(f'seed: {exact} exact APerf, {windowed} from neighbouring contests, '
          f'{proxy} rating proxies ({100*exact/max(1,rated_n):.0f}% exact)')

    def perf_of_rank(rank):
        rank = max(1, min(rated_n, rank))
        return formula.solve_performance(lo, table, rank - 0.5)

    def capped(p):
        return p if cap is None else min(p, cap)

    # only contests BEFORE the target: appending to a future-loaded chain is wrong
    start_ts = meta.get('start_epoch_second')
    chain = my_chain(args.user, before_ts=start_ts)
    base = formula.rating_after(chain)[-1] if chain else 800.0
    print(f'you: {len(chain)} rated contests, current rating {base:.0f}')

    def report_rating(perf):
        p = capped(perf)
        new = formula.rating_after(chain + [p])[-1]
        flag = '' if cap is None or perf <= cap else f'  (capped from {perf:.0f})'
        print(f'performance {perf:7.1f} -> RPerf {p:7.1f} -> rating {new:7.1f} '
              f'({new-base:+.1f}){flag}')
        return new

    if args.perf is not None:
        report_rating(float(args.perf))
    elif args.rank is not None:
        p = perf_of_rank(args.rank)
        print(f'rank {args.rank} of {rated_n} -> performance {p:.1f}')
        report_rating(p)
    elif args.target is not None:
        need = None
        for perf in range(-3000, 8000):
            if formula.rating_after(chain + [capped(perf)])[-1] >= args.target:
                need = perf
                break
        if need is None:
            sys.exit(f'cannot reach {args.target} in one contest from {base:.0f}')
        if base >= args.target:
            floor_rating = formula.rating_after(chain + [capped(-3000)])[-1]
            if floor_rating >= args.target:
                print(f'you are at {base:.0f}; even the worst possible performance '
                      f'(-3000 -> {floor_rating:.0f}) stays above {args.target}')
            else:
                print(f'you are at {base:.0f}: performance >= {need} keeps you at or '
                      f'above {args.target}')
        # nearest rank that yields at least that performance
        rank = 1
        for r in range(1, rated_n + 1):
            if perf_of_rank(r) >= need:
                rank = r
                break
        print(f'you need performance >= {need} (RPerf {capped(need):.0f}) '
              f'-> best rank about {rank} of {rated_n}')
        report_rating(perf_of_rank(rank))
    else:
        sys.exit('pass one of --rank / --perf / --target')


if __name__ == '__main__':
    main()
