#!/usr/bin/env python3
"""Compute the rating you *would* have from your virtual contests, automatically.

How it works, end to end, with no manual rank input:

  1. contests you have submissions in come from kenkoooo's submission feed;
  2. `standings/virtual/json` (authenticated) gives your run in each of them:
     score, elapsed, per-task results;
  3. `standings/json` (authenticated) gives the REAL field of that contest;
  4. your run is placed into the real field by (score desc, elapsed asc) - the
     same ordering AtCoder uses - and the rank is the mean tied place among the
     rated participants;
  5. performance from that rank with the official seed, capped by the contest's
     RATEDBOUND+400, exaggerated on your first contest, and chained with the
     official rating formula.

    avirtual.py --contest abc395
    avirtual.py --all                 # every contest with submissions, in order
    avirtual.py --all --csv out/virtual_rating.csv

Needs a live AtCoder session: run tools/session_refresh.py first (see README).
"""
import argparse
import bisect
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api, field as fieldmod, formula, plotting, ranges, session  # noqa: E402

K_WINDOW = 150


def center_for(cid):
    return {'agc': 1200.0, 'arc': 1000.0, 'abc': 800.0}.get(
        ranges.contest_kind(cid), 800.0)


def my_virtual_row(cid, user):
    data = session.virtual_standings(cid)
    for d in data.get('StandingsData', []):
        if (d.get('UserScreenName') or '').lower() == user.lower():
            t = d.get('TotalResult') or {}
            return {'score': t.get('Score', 0), 'elapsed': t.get('Elapsed', 0),
                    'accepted': t.get('Accepted', 0), 'count': t.get('Count', 0),
                    'rank_virtual': d.get('Rank')}
    return None


def place_in_real_field(cid, score, elapsed):
    """Rank in the real field, with the mean tied place among rated participants."""
    rows = session.standings(cid).get('StandingsData', [])
    rated = [d for d in rows if d.get('IsRated') and not d.get('UserIsDeleted')]
    ahead = ties = 0
    order = []
    for d in rated:
        t = d.get('TotalResult') or {}
        s, e = t.get('Score', 0), t.get('Elapsed', 0)
        order.append((-(s or 0), e or 0))
        if s > score or (s == score and e < elapsed):
            ahead += 1
        elif s == score and e == elapsed:
            ties += 1
    order.sort()
    pos = bisect.bisect_left(order, (-score, elapsed))
    return {'rank': ahead + (ties + 1) / 2.0, 'rated': len(rated), 'position': pos + 1}


def performance_for(cid, rank):
    res = api.results(cid)
    members = formula.contest_field(res)
    if not members:
        return None, 0
    amap = fieldmod.aperf_map(cid, k=K_WINDOW)
    seed = [amap.get(res[i]['UserScreenName'], center_for(cid)) for i in members]
    lo, table = formula.seed_table(seed)
    return formula.solve_performance(lo, table, rank - 0.5), len(members)


def contests_with_submissions(user):
    subs = api.submissions(user)
    seen = {}
    for s in subs:
        cid = s.get('contest_id') or ''
        if not cid:
            continue
        seen[cid] = min(seen.get(cid, s['epoch_second']), s['epoch_second'])
    starts = {c['id']: c['start_epoch_second'] for c in api.contests()}
    return sorted([c for c in seen if c in starts], key=lambda c: starts[c])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--contest')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--csv')
    ap.add_argument('--outdir', default=os.path.join(HERE, 'out'))
    ap.add_argument('--since', default=None,
                    help='YYYY-MM-DD: only contests starting on/after it (the '
                         'chain then starts at the first one kept)')
    ap.add_argument('--force', action='store_true',
                    help='recompute every contest (default: reuse out/virtual_state.json)')
    ap.add_argument('--no-plots', action='store_true')
    args = ap.parse_args()

    if args.contest:
        only = [args.contest]
    elif args.all:
        only = contests_with_submissions(args.user)
        if args.since:
            import datetime as _dt
            since_ts = int(_dt.datetime.strptime(args.since, '%Y-%m-%d')
                           .replace(tzinfo=_dt.timezone.utc).timestamp())
            starts = {c['id']: c['start_epoch_second'] for c in api.contests()}
            before = len(only)
            only = [c for c in only if starts.get(c, 0) >= since_ts]
            print(f'{len(only)} contests with submissions since {args.since} '
                  f'({before - len(only)} earlier ones excluded)')
        else:
            print(f'{len(only)} contests with submissions')
    else:
        sys.exit('pass --contest <id> or --all')

    # incremental: a finished contest's virtual standings never change, so reuse
    state_path = os.path.join(args.outdir, 'virtual_state.json')
    prev_state = api._read(state_path) if os.path.exists(state_path) else None
    prev = {}
    if prev_state and not args.force and prev_state.get('user') == args.user:
        prev = {c['contest']: c for c in (prev_state.get('contests') or [])}

    rows = []
    reused = 0
    for cid in only:
        if cid in prev:
            r = dict(prev[cid])
            if r.get('perf') is not None and r.get('rank') is not None:
                rows.append({'contest': cid, 'date': r.get('date'),
                             'score': r.get('score', 0), 'elapsed': r.get('elapsed', 0),
                             'rank_virtual': r.get('rank_virtual'),
                             'rank': r.get('rank'), 'rated': r.get('rated', 0),
                             'perf': r['perf'], 'rperf': r.get('rperf', r['perf'])})
                reused += 1
                continue
        try:
            mine = my_virtual_row(cid, args.user)
        except session.SessionError as exc:
            sys.exit(str(exc))
        except Exception as exc:                 # 404: no virtual standings for it
            print(f'{cid}: skipped ({str(exc)[:60]})')
            continue
        if not mine:
            print(f'{cid}: no virtual participation found, skipped')
            continue
        try:
            place = place_in_real_field(cid, mine['score'], mine['elapsed'])
        except Exception as exc:
            print(f'{cid}: no real standings ({str(exc)[:50]})')
            continue
        try:
            perf, rated_n = performance_for(cid, place['rank'])
        except Exception as exc:
            print(f'{cid}: seed failed ({str(exc)[:50]})')
            continue
        if perf is None:
            print(f'{cid}: no rated participants, skipped')
            continue
        meta = api.contest_meta(cid) or {}
        rr = ranges.parse_rate_change(meta.get('rate_change'))
        cap = ranges.perf_cap(cid, rr)
        rperf = perf if cap is None else min(perf, cap)
        rows.append({'contest': cid, 'date': meta.get('start_epoch_second'),
                     'score': mine['score'] / 100.0,  # centipoints
                     'elapsed': mine['elapsed'] / 1e9, 'rank_virtual': mine['rank_virtual'],
                     'rank': place['rank'], 'rated': place['rated'],
                     'perf': perf, 'rperf': rperf})
        if reused:
            print(f'  ({reused} contests reused from {os.path.basename(state_path)})', flush=True)
            reused = 0

    if not rows:
        sys.exit('nothing to compute')

    # first contest: newcomer exaggeration, then the official chain
    perfs = [r['rperf'] for r in rows]
    first_cid = rows[0]['contest']
    perfs[0] = (perfs[0] - center_for(first_cid)) * 1.5 + center_for(first_cid)
    ratings = formula.rating_after(perfs)

    print(f'{"contest":<10}{"score":>7}{"rank":>8}{"of rated":>9}{"perf":>7}{"rating":>8}{"delta":>7}')
    prev = None
    for r, rating in zip(rows, ratings):
        delta = '' if prev is None else f'{rating - prev:+.0f}'
        score = f'{r["score"]:>7.0f}' if r.get('score') is not None else ' ' * 7
        rank = f'{r["rank"]:>8.0f}' if r.get('rank') is not None else ' ' * 8
        rated_n = f'{r["rated"]:>9}' if r.get('rated') is not None else ' ' * 9
        print(f'{r["contest"]:<10}{score}{rank}{rated_n}'
              f'{r["perf"]:>7.0f}{rating:>8.0f}{delta:>7}')
        prev = rating
    print(f'\nfinal simulated rating: {ratings[-1]:.0f} after {len(rows)} contests')

    # persisted so asuggest.py can default to the virtual rating
    import time as _time
    # a filtered run must not overwrite the canonical full-career state that
    # asuggest.py reads by default
    fname = ('virtual_state.json' if not args.since
             else f'virtual_state_since_{args.since}.json')
    state_path = os.path.join(args.outdir, fname)
    os.makedirs(args.outdir, exist_ok=True)
    with open(state_path, 'w') as fh:
        json.dump({'user': args.user, 'updated': int(_time.time()),
                   'final_rating': round(ratings[-1], 1),
                   'contests': [{'contest': r['contest'], 'date': r['date'],
                                 'score': r.get('score'), 'elapsed': r.get('elapsed'),
                                 'rank_virtual': r.get('rank_virtual'),
                                 'rank': r.get('rank'), 'rated': r.get('rated'),
                                 'rperf': round(r.get('rperf', r['perf']), 1),
                                 'perf': round(r['perf'], 1), 'rating': round(v, 1)}
                                for r, v in zip(rows, ratings)]}, fh, indent=1)
    print(f'state: {state_path}')

    if not args.no_plots and rows:
        os.makedirs(args.outdir, exist_ok=True)
        perf_series = [{'date': r['date'], 'value': r['perf'], 'label': r['contest']}
                       for r in rows]
        rating_series = [{'date': r['date'], 'value': v, 'label': r['contest']}
                         for r, v in zip(rows, ratings)]
        made = []
        for series, name, title, ylabel in (
                (perf_series, 'virtual_performance.png',
                 'AtCoder performance over virtual contests', 'performance'),
                (rating_series, 'virtual_rating.png',
                 'Simulated AtCoder rating', 'rating')):
            path = os.path.join(args.outdir, name)
            if plotting.series_png(series, path, title, ylabel):
                made.append(path)
        html_path = plotting.report_html(
            [('performance per virtual contest', perf_series),
             ('simulated rating', rating_series)],
            os.path.join(args.outdir, 'virtual_history.html'),
            f'{args.user} - AtCoder virtual rating',
            note=('Ratings come from the official formulas; the rank is this '
                  'virtual run inserted into the contest\'s real field.'))
        made.append(html_path)
        for path in made:
            print(f'plot: {path}')

    if args.csv:
        os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
        with open(args.csv, 'w') as fh:
            fh.write('contest,score,elapsed_s,virtual_rank,real_rank,rated_count,'
                     'performance,rating\n')
            for r, rating in zip(rows, ratings):
                fh.write(f'{r["contest"]},{r["score"]:.0f},{r["elapsed"]:.0f},'
                         f'{r["rank_virtual"]},{r["rank"]:.0f},{r["rated"]},'
                         f'{r["perf"]:.0f},{rating:.0f}\n')
        print(f'wrote {args.csv}')


if __name__ == '__main__':
    main()
