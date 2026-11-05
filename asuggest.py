#!/usr/bin/env python3
"""Suggest unsolved AtCoder problems from the contests you did virtually.

Same shape as the Codeforces tool: the base rating is your simulated virtual
rating (or --rating), the cutoff is base + 400, and only the contests you
actually took part in virtually are considered - not the whole problem set.
Difficulty comes from AtCoder Problems (`problem-models.json`), an IRT estimate
on the same scale as your rating, and the link is always the original
ABC/ARC/AGC task, never a practice/ADT mirror.

    asuggest.py [--count 10] [--threshold 400] [--min R]
                [--user lollospadalaser] [--rating N] [--all-contests]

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


def base_rating(args):
    if args.rating is not None:
        return float(args.rating), 'given'
    hist = api.history(args.user, ttl=None)
    rated = [h for h in hist if h.get('IsRated')]
    if rated:
        return float(rated[-1]['NewRating']), f'rated history of {args.user}'
    state_path = os.path.join(HERE, 'out', 'virtual_state.json')
    state = api._read(state_path) if os.path.exists(state_path) else None
    if not state or not state.get('final_rating'):
        sys.exit('no rated contests and no virtual simulation yet: run '
                 '"avirtual.py --all" first, or pass --rating')
    return float(state['final_rating']), f'virtual simulation ({len(state.get("contests") or [])} contests)'


def virtual_contests(user):
    """Contests where the user has an actual virtual participation."""
    state_path = os.path.join(HERE, 'out', 'virtual_state.json')
    state = api._read(state_path) if os.path.exists(state_path) else None
    if state and state.get('user') == user and state.get('contests'):
        return [c['contest'] for c in state['contests']]
    return None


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
    ap.add_argument('--include-experimental', action='store_true')
    ap.add_argument('--all-contests', action='store_true',
                    help='ignore the virtual list and scan every problem')
    args = ap.parse_args()

    rating, src = base_rating(args)
    lo, hi = args.min, rating + args.threshold
    print(f'rating {rating:.0f} ({src}) -> suggest up to {hi:.0f}')

    contests = None if args.all_contests else virtual_contests(args.user)
    if contests is None:
        if not args.all_contests:
            print('no virtual-contest list yet: run avirtual.py --all '
                  '(scanning every problem for now)')
    else:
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
