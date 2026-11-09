#!/usr/bin/env python3
"""Suggest unsolved AtCoder problems from the contests you did virtually.

Same shape as the Codeforces tool: the base rating is your simulated virtual
rating (or --rating), the cutoff is base + 400, and only the contests you
actually took part in virtually are considered - not the whole problem set.
Difficulty comes from AtCoder Problems (`problem-models.json`), an IRT estimate
on the same scale as your rating, and the link is always the original
ABC/ARC/AGC task, never a practice/ADT mirror.

    asuggest.py [--count 10] [--threshold 400] [--min R] [--max-age 1y]
                [--user lollospadalaser] [--rating N] [--all-contests]

--max-age (default 1y) is the same recency window as in avirtual.py: a contest
held more than that before you ran it stays out of the suggestion pool and out
of the virtual base rating (the chain is rebuilt over the kept runs only).
Accepts 90d/12w/6m/1y or a bare number of days; "off" disables the limit.

The virtual contest list comes from out/virtual_state.json, written by
`avirtual.py --all`.
"""
import argparse
import datetime as dt
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import age, api, formula  # noqa: E402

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


def state_contests(user):
    """The stored virtual runs, or None. Their 'date' is when YOU ran the round."""
    state_path = os.path.join(HERE, 'out', 'virtual_state.json')
    state = api._read(state_path) if os.path.exists(state_path) else None
    if state and state.get('user') == user and state.get('contests'):
        return state['contests']
    return None


def split_contests(rows, max_age):
    """(kept, dropped, unknown) under the recency window.

    Validity is recomputed from the stored dates instead of trusting a 'valid'
    field: a state written before the window existed has no such field, and one
    written with a wider window must not smuggle an old run into the pool after
    the window was narrowed. Missing dates are kept, never dropped silently.
    """
    return age.split_rows(rows, max_age, meta_fn=api.contest_meta, run_key='date')


def base_rating(args, rows, max_age):
    if args.rating is not None:
        return float(args.rating), 'given'
    hist = api.history(args.user, ttl=None)
    rated = [h for h in hist if h.get('IsRated')]
    if rated:
        return float(rated[-1]['NewRating']), f'rated history of {args.user}'
    if not rows:
        sys.exit('no rated contests and no virtual simulation yet: run '
                 '"avirtual.py --all" first, or pass --rating')
    kept, _, _ = split_contests(rows, max_age)
    perfs = [r['rperf'] for r in kept if r.get('rperf') is not None]
    if not perfs:
        sys.exit('no virtual run inside the window: widen --max-age or pass --rating')
    scope = f'within {age.fmt_age(max_age)}' if max_age else 'with no age limit'
    # never the stored final_rating: it may have been chained over runs this
    # window now excludes, which would quietly bring them back in
    return (float(formula.rating_after(perfs)[-1]),
            f'virtual simulation, {len(perfs)} runs {scope}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--rating', type=float, default=None,
                    help='base rating (default: rated history, else the virtual simulation)')
    ap.add_argument('--threshold', type=int, default=400,
                    help='suggest up to base + threshold (default 400, like Codeforces)')
    ap.add_argument('--min', type=int, default=None, help='lower bound on difficulty')
    ap.add_argument('--count', type=int, default=10)
    ap.add_argument('--since', default=None, help='only contests starting on/after this date')
    ap.add_argument('--max-age', default='1y', metavar='1y',
                    help='a virtual contest counts only if it was held at most '
                         'this long before you ran it (default 1y; 90d/12w/6m/1y '
                         'or a number of days; "off" disables the limit)')
    ap.add_argument('--include-experimental', action='store_true')
    ap.add_argument('--all-contests', action='store_true',
                    help='ignore the virtual list and scan every problem')
    args = ap.parse_args()
    try:
        max_age = age.parse_max_age(args.max_age)
    except ValueError as exc:
        ap.error(str(exc))

    rows = state_contests(args.user)
    kept, dropped = [], []
    if rows:
        kept, dropped, unknown = split_contests(rows, max_age)
        window = age.fmt_age(max_age)
        scope = f'within {window}' if max_age else 'with no age limit'
        if max_age:
            print(f'max round age: {window} - a contest counts only if it was '
                  f'held at most {window} before you ran it')
        else:
            print('max round age: off - every run counts, however old the contest')
        print(f'state contests: {len(kept)} of {len(rows)} {scope}, '
              f'{len(dropped)} dropped'
              + (f' ({unknown} kept with unknown date)' if unknown else '')
              + ''.join(f'\n  dropped {r["contest"]} (age '
                        f'{r["age_days"]:.0f}d)' for r in dropped))

    rating, src = base_rating(args, rows, max_age)
    lo, hi = args.min, rating + args.threshold
    print(f'rating {rating:.0f} ({src}) -> suggest up to {hi:.0f}')

    contests = None
    if not args.all_contests:
        if rows:
            contests = [r['contest'] for r in kept]
            if not contests:
                sys.exit(f'no virtual run younger than --max-age '
                         f'{age.fmt_age(max_age)}: widen it, use --all-contests, '
                         f'or pass --rating')
        else:
            print('no virtual-contest list yet: run avirtual.py --all '
                  '(scanning every problem for now)')
    if contests is not None:
        print(f'scanning the {len(contests)} contests you did virtually')

    since_ts = None
    if args.since:
        since_ts = int(dt.datetime.strptime(args.since, '%Y-%m-%d')
                       .replace(tzinfo=dt.timezone.utc).timestamp())
    starts = {c['id']: c['start_epoch_second'] for c in api.contests()}

    models = api.problem_models()
    merged = canonical_contests()
    solved = {s['problem_id'] for s in api.submissions(args.user)
              if s.get('result') == 'AC'}

    allowed = set(contests) if contests is not None else None
    pool = []
    for pid, m in models.items():
        diff = m.get('difficulty')
        if diff is None or pid in solved:
            continue
        if diff > hi or (lo is not None and diff < lo):
            continue
        if m.get('is_experimental') and not args.include_experimental:
            continue
        # 'abc214_f' -> contest 'abc214', index 'F'; merged-problems is only a
        # fallback because it also lists practice/ADT mirrors for the same task
        cid, _, suffix = pid.rpartition('_')
        if cid not in starts:
            cid, _ = merged.get(pid, (None, ''))
        if not cid:
            continue
        if allowed is not None and cid not in allowed:
            continue
        if since_ts and starts.get(cid, 0) < since_ts:
            continue
        pool.append((diff, pid, suffix.upper(), cid))
    if not pool:
        sys.exit(f'no unsolved problems at or below {hi:.0f} in '
                 f'{"your virtual contests" if allowed else "any contest"}')

    picked = random.sample(pool, min(args.count, len(pool)))
    for diff, pid, index, cid in sorted(picked, key=lambda x: x[0]): #  I want from lowest to highest
        date = dt.datetime.fromtimestamp(starts.get(cid, 0), dt.timezone.utc).strftime('%Y-%m-%d')
        print(f'{diff:>5}  {index:<2} {cid:<10} {date}  '
              f'https://atcoder.jp/contests/{cid}/tasks/{pid}')
    print(f'\n{len(pool)} candidates')


if __name__ == '__main__':
    main()
