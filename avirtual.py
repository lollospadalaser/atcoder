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
    avirtual.py --all --max-age off   # count every run, however old the contest

--max-age (default 1y) keeps a run out of the chain when its contest was held
more than that before you ran it; 90d/12w/6m/1y or a bare number of days.

Needs a live AtCoder session: run tools/session_refresh.py first (see README).
"""
import argparse
import bisect
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import age, api, field as fieldmod, formula, picks as picksq, plotting, ranges, session  # noqa: E402

K_WINDOW = 150


def center_for(cid):
    """Newcomer seed (Center) in force when the contest was held."""
    return fieldmod.contest_center(cid)


DISCOVERY = os.path.join(HERE, 'out', 'discovery.json')
RECHECK_HOURS = 24      # how often a 'no' verdict may be revisited
RUN_TIMES = os.path.join(HERE, 'out', 'run_times.json')
SERIES = ('abc', 'arc', 'agc')
PRACTICE_SLACK = 2.5 * 3600   # a contest is <= 2h; more than this = separate sessions


def discover(user, since_ts=None, refresh=False, progress=True, restrict=None,
             on_snapshot=None):
    """Which contests have a virtual run of yours?

    kenkoooo's submission feed is the usual source, but it lags: abc215 was not
    indexed at all while AtCoder already listed the run (rank 132). So the
    authoritative check is each contest's virtual standings. A scan of every
    ABC/ARC/AGC since 2019 is ~660 requests at ~1/s, and the verdict per contest
    is cached forever in out/discovery.json, so later runs only check new ones.

    Contests that apick handed out and that are not computed yet (atlib.picks)
    are checked FIRST on every run, whatever the cache says, so a run you just
    finished is picked up without waiting for kenkoooo or rescanning the site.
    `restrict` limits the pass to the given ids (that is what --picked does).
    """
    todo_note = set()
    state = api._read(DISCOVERY) or {}
    if state.get('user') != user:
        state = {'user': user, 'checked': {}}
    checked = state['checked']

    # contests we have already computed ARE virtual runs: no need to ask again
    known = set()
    for name in os.listdir(os.path.dirname(DISCOVERY) or '.') if os.path.isdir(
            os.path.dirname(DISCOVERY) or '.') else []:
        if name.startswith('virtual_state') and name.endswith('.json') \
                and 'practice' not in name:
            data = api._read(os.path.join(os.path.dirname(DISCOVERY), name)) or {}
            # only trust runs that a discovery pass already verified against the
            # site: a state built from kenkoooo/submissions can contain practice
            # contests, and seeding those poisons every later run
            if data.get('source') == 'discover':
                known |= {c['contest'] for c in (data.get('contests') or [])
                          if c.get('contest')}
    seeded = 0
    for cid in known:
        if cid not in checked:
            checked[cid] = {'v': True, 'src': 'already computed'}
            seeded += 1

    # high-yield first: contests where kenkoooo already sees submissions from us
    # (that mirror lags, so it is a hint for ORDER, never the source of truth)
    hinted = set()
    try:
        hinted = {s['contest_id'] for s in api.submissions(user)}
    except Exception:
        pass

    contests = [c for c in api.contests()
                if c['id'].startswith(SERIES)
                and c.get('rate_change') not in (None, '-')
                and (since_ts is None or c['start_epoch_second'] >= since_ts)]
    contests.sort(key=lambda c: c['start_epoch_second'])
    import time as _time
    now = int(_time.time())
    fresh_window = RECHECK_HOURS * 3600
    picked = picksq.pending()
    todo, picked_todo, missing = [], [], []
    if restrict is not None:
        # targeted pass (--picked): only the queue, always re-asked, no scan
        by_id = {c['id']: c for c in contests}
        todo = [cid for cid in restrict if cid in by_id]
        picked_todo = todo[:]
        missing = [cid for cid in restrict if cid not in by_id]
    else:
        for c in contests:
            cid = c['id']
            # a picked contest is asked again on EVERY run until it is computed:
            # that is what replaces a site rescan after a virtual run
            if cid in picked:
                todo.append(cid)
                picked_todo.append(cid)
                continue
            rec = checked.get(cid)
            if refresh or rec is None:
                todo.append(cid)
                continue
            # a verdict of "no" is only as good as when it was taken: you can run
            # a virtual contest TODAY on a 2021 contest. Re-check the plausible
            # ones - those where kenkoooo (which lags by hours) now reports
            # submissions - once per RECHECK_HOURS.
            if (not rec.get('v') and cid in hinted
                    and now - rec.get('at', 0) > fresh_window):
                todo.append(cid)
                todo_note.add(cid)
    todo.sort(key=lambda cid: (cid not in picked, cid not in hinted, cid))  # hits first
    if progress:
        print(f'discovery: {len(contests)} in range | {len(checked)} known '
              f'({seeded} seeded) | {len(todo)} to check'
              + (f' ({len(todo_note)} re-checks: new submissions seen by kenkoooo)'
                 if todo_note else ''), flush=True)
        if picked_todo:
            print(f'  pending picks checked first: {", ".join(picked_todo)}', flush=True)
        if missing:
            print(f'  pending picks not in the rated ABC/ARC/AGC list: '
                  f'{", ".join(missing)}', flush=True)
    # snapshot point: right after the pending picks (a few seconds), or after the
    # first 25 checks when there are no picks waiting
    snap_at = len(picked_todo) if picked_todo else min(25, len(todo))
    for n, cid in enumerate(todo, 1):
        try:
            data = session.get_json_nocache(f'/contests/{cid}/standings/virtual/json')
            mine = any((x.get('UserScreenName') or '').lower() == user.lower()
                       for x in (data.get('StandingsData') or []))
            checked[cid] = {'v': mine, 'at': int(_time.time())}
        except session.SessionError:
            raise
        except Exception:
            checked[cid] = {'v': False, 'unavailable': True}
        if progress and (n % 25 == 0 or n == len(todo)):
            hits = sum(1 for v in checked.values() if v.get('v'))
            print(f'  checked {n}/{len(todo)}  ({hits} virtual runs found)', flush=True)
        if n % 25 == 0:
            os.makedirs(os.path.dirname(DISCOVERY), exist_ok=True)
            api._write(DISCOVERY, state)
        # early view: as soon as the first batch (the pending picks) is checked,
        # hand the runs known SO FAR to the caller so it can plot them while the
        # rest of the scan keeps running
        if on_snapshot and n == snap_at:
            on_snapshot(sorted(c for c, v in checked.items() if v.get('v')),
                        n, len(todo))
            on_snapshot = None
    # tiny scan (or nothing to check): the cached knowledge is all there is
    if on_snapshot:
        on_snapshot(sorted(c for c, v in checked.items() if v.get('v')), 0, len(todo))
        on_snapshot = None
    os.makedirs(os.path.dirname(DISCOVERY), exist_ok=True)
    api._write(DISCOVERY, state)
    found = sorted((cid for cid, v in checked.items() if v.get('v')),
                   key=lambda c: next((x['start_epoch_second'] for x in contests
                                       if x['id'] == c), 0))
    return found


def practice_run(cid, user):
    """Reconstruct a contest run from practice submissions, or explain why not.

    AtCoder records no virtual standings for a practice session, so the run is
    rebuilt from the submissions themselves: first submission = start, each
    solved problem counts its points, elapsed = time of the last accepted one
    (+5 min per wrong attempt on it, like AtCoder's standings). Anything spread
    over more than PRACTICE_SLACK is refused - that is several sittings, and a
    single 'elapsed' would be fiction.
    """
    subs = [s for s in api.submissions(user) if s.get('contest_id') == cid]
    if not subs:
        return None, 'no submissions'
    subs.sort(key=lambda s: s['epoch_second'])
    span = subs[-1]['epoch_second'] - subs[0]['epoch_second']
    if span > PRACTICE_SLACK:
        return None, f'spread over {span/3600:.1f}h - separate sessions, not one run'
    first_ac = {}
    wrong = collections.Counter()
    for s in subs:
        pid = s['problem_id']
        if s.get('result') == 'AC':
            if pid not in first_ac:
                first_ac[pid] = s
        else:
            wrong[pid] += 1
    if not first_ac:
        return None, 'nothing accepted'
    score = 0.0
    last = 0
    for pid, s in first_ac.items():
        pts = s.get('point') or 0
        score += pts
        elapsed = s['epoch_second'] - subs[0]['epoch_second'] + 300 * wrong[pid]
        last = max(last, elapsed)
    return {'score': round(score * 100),          # centipoints, like AtCoder
            'elapsed': int(last) * 10**9,         # nanoseconds, like AtCoder
            'accepted': len(first_ac), 'count': len(subs),
            'start_ts': subs[0]['epoch_second'],
            'rank_virtual': None}, 'practice'


def run_time(cid, user, refresh=False):
    """When the run actually happened (epoch), from the submissions table.

    A virtual run of a 2021 contest done today must sit at today's position in
    the rating chain: f(k) and the 0.9 weights depend on the order of the runs,
    not on the original contest dates.
    """
    cache = api._read(RUN_TIMES) or {}
    key = f'{user}:{cid}'
    if not refresh and key in cache:
        return cache[key]
    try:
        times = session.submission_times(cid, user)
    except Exception:
        times = []
    if not times:
        return None
    import datetime as _dt
    ts = int(_dt.datetime.strptime(times[0], '%Y-%m-%d %H:%M:%S')
             .replace(tzinfo=_dt.timezone.utc).timestamp())
    cache[key] = ts
    os.makedirs(os.path.dirname(RUN_TIMES), exist_ok=True)
    api._write(RUN_TIMES, cache)
    return ts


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
    # hoist the default: center_for() walks contests.json, and as a dict.get()
    # default it ran once per participant (~10k times = 25 s per contest)
    center = center_for(cid)
    seed = [amap.get(res[i]['UserScreenName'], center) for i in members]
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


def compute_rows(only, user, prev, force=False, include_practice=False):
    """Contest ids -> rating rows, reusing whatever the stored state already has."""
    rows = []
    reused = 0
    for cid in only:
        if cid in prev:
            r = dict(prev[cid])
            if r.get('perf') is not None and r.get('rank') is not None:
                # the contest's own date, never the run date: files written
                # before 'contest_date' existed must still give a real age
                held = (r.get('contest_date')
                        or (api.contest_meta(cid) or {}).get('start_epoch_second'))
                rows.append({'contest': cid, 'date': r.get('date'),
                             'contest_date': held,
                             'score': r.get('score', 0), 'elapsed': r.get('elapsed', 0),
                             'rank_virtual': r.get('rank_virtual'),
                             'rank': r.get('rank'), 'rated': r.get('rated', 0),
                             'perf': r['perf'], 'rperf': r.get('rperf', r['perf'])})
                reused += 1
                continue
        try:
            mine = my_virtual_row(cid, user)
        except session.SessionError as exc:
            sys.exit(str(exc))
        except Exception as exc:                 # 404: no virtual standings for it
            mine = None
            if not include_practice:
                print(f'{cid}: skipped ({str(exc)[:60]})')
                continue
        if not mine:
            if not include_practice:
                print(f'{cid}: no virtual participation found, skipped')
                continue
            mine, why = practice_run(cid, user)
            if not mine:
                print(f'{cid}: practice run not usable ({why})')
                continue
            print(f'{cid}: reconstructed from practice submissions ({why})')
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
                     'contest_date': meta.get('start_epoch_second'),
                     'score': mine['score'] / 100.0,  # centipoints
                     'elapsed': mine['elapsed'] / 1e9, 'rank_virtual': mine['rank_virtual'],
                     'rank': place['rank'], 'rated': place['rated'],
                     'perf': perf, 'rperf': rperf})
    if reused:
        print(f'  ({reused} contests reused from the previous state)', flush=True)
    return rows


def render(rows, user, args, partial=False, source='submissions'):
    """Order the runs, chain the official formula, print the table, write plots.

    `partial=True` is the early view taken while the discovery scan is still
    running: it writes the plots (so they can be looked at right away) but it
    must NOT write out/virtual_state.json - asuggest.py reads that as the
    canonical rating - and it must not consume pending picks.

    `--max-age` filters the rows BEFORE the chain: a run of a contest held long
    before you ran it is not a measurement of your current level, so it must not
    move the rating. The rows are kept in the state (marked `valid: false`) so
    widening the window later recovers them without recomputing anything.
    """
    if not rows:
        if partial:
            print('  (no virtual run known yet - nothing to plot)', flush=True)
            return None
        sys.exit('nothing to compute')

    if not partial:
        # a pick that just became a rating row leaves the queue apick.py filled
        removed = picksq.resolve(r['contest'] for r in rows)
        if removed:
            left = picksq.pending()
            print('pending queue: ' + ', '.join(removed) + ' now computed'
                  + (f' (left: {", ".join(left)})' if left else ' (queue empty)'))

    # order by when the run happened, not by the contest's original date
    unknown = 0
    for r in rows:
        ts = run_time(r['contest'], user, refresh=args.force and not partial)
        if ts is None:
            ts = r.get('date')
            unknown += 1
        r['run_ts'] = ts
    rows.sort(key=lambda r: r['run_ts'] or 0)
    if unknown:
        print(f'note: {unknown} runs without a submission timestamp '
              f'(ordered by contest date)')

    max_age = age.parse_max_age(getattr(args, 'max_age', '1y'))
    every = rows
    rows, excluded, unknown_age = age.split_rows(rows, max_age,
                                                 meta_fn=api.contest_meta,
                                                 run_key='run_ts')
    window = age.fmt_age(max_age)
    if max_age:
        print(f'max round age: {window} - a contest counts only if it was held at '
              f'most {window} before you ran it')
    else:
        print('max round age: off - every run counts, however old the contest')
    if unknown_age:
        print(f'note: {unknown_age} runs kept with unknown date (cannot prove '
              f'they are old)')
    if excluded:
        import datetime as _dt
        print(f'not counted (held more than {window} before the run): '
              f'{len(excluded)}')
        for r in excluded:
            held = _dt.datetime.fromtimestamp(r['contest_date'], _dt.timezone.utc)
            ran = _dt.datetime.fromtimestamp(r['run_ts'], _dt.timezone.utc)
            print(f'  {r["contest"]:<10} held {held:%Y-%m-%d}  ran {ran:%Y-%m-%d}'
                  f'  age {r["age_days"]:.0f}d')

    # NO newcomer exaggeration here. Measured against 358,178 real rating
    # transitions (6,673 cached histories): feeding the official performances
    # straight into the chain reproduces official NewRating to MAE 0.25, 100%
    # within +-1; adding (Perf - Center)*1.5 + Center on the debut blows the
    # first contest up to MAE 61.8. A debut rating IS mapRating(perf - 1200).
    # Only the kept rows enter the chain: an excluded run has no performance.
    perfs = [r['rperf'] for r in rows]
    ratings = formula.rating_after(perfs) if perfs else []
    # the second view: the career as if every run counted. Both are computed and
    # plotted on every run (not only with 'off') so the cost of the window is
    # visible at a glance instead of needing a second invocation.
    perfs_all = [r['rperf'] for r in every]
    ratings_all = formula.rating_after(perfs_all)

    window_label = (f'rounds held within {window}' if max_age
                    else 'no age limit (window off)')

    # --since only narrows what is SHOWN: the chain itself is always the full
    # career, otherwise a window would report a made-up rating (as if your
    # earlier runs had not happened)
    cut = None
    if args.since:
        import datetime as _dt
        cut = int(_dt.datetime.strptime(args.since, '%Y-%m-%d')
                  .replace(tzinfo=_dt.timezone.utc).timestamp())
    shown = list(zip(rows, ratings))
    if cut:
        shown = [(r, v) for r, v in shown if (r['run_ts'] or 0) >= cut]
        print(f'since {args.since} (by participation date): showing {len(shown)} '
              f'of {len(rows)} kept runs; the chain still covers every kept run')
    print(f'{"contest":<10}{"ran":<11}{"score":>7}{"rank":>8}{"of rated":>9}'
          f'{"perf":>7}{"rating":>8}{"delta":>7}')
    prev_rating = None
    for r, rating in shown:
        delta = '' if prev_rating is None else f'{rating - prev_rating:+.0f}'
        score = f'{r["score"]:>7.0f}' if r.get('score') is not None else ' ' * 7
        rank = f'{r["rank"]:>8.0f}' if r.get('rank') is not None else ' ' * 8
        rated_n = f'{r["rated"]:>9}' if r.get('rated') is not None else ' ' * 9
        import datetime as _dt
        ran = _dt.datetime.fromtimestamp(r['run_ts'], _dt.timezone.utc).strftime('%Y-%m-%d') \
            if r.get('run_ts') else '-'
        print(f'{r["contest"]:<10}{ran:<11}{score}{rank}{rated_n}'
              f'{r["perf"]:>7.0f}{rating:>8.0f}{delta:>7}')
        prev_rating = rating
    tag = ' (partial)' if partial else ''
    old = len(every) - len(rows)
    left = ((f'{ratings[-1]:.0f} after {len(rows)} runs'
             + (f', {old} older not counted' if old else ''))
            if ratings else '- (no run inside the window)')
    right = f'{ratings_all[-1]:.0f} after {len(every)} runs' if ratings_all else '-'
    print(f'\nfinal rating{tag} - {window_label}: {left} | every virtual: {right}')

    # persisted so asuggest.py can default to the virtual rating
    import time as _time
    # a filtered run must not overwrite the canonical full-career state that
    # asuggest.py reads by default
    if partial:
        state_path = None
    elif args.include_practice:
        state_path = os.path.join(args.outdir, 'virtual_state_practice.json')
    else:
        state_path = os.path.join(args.outdir, 'virtual_state.json')
    if state_path:
        os.makedirs(args.outdir, exist_ok=True)
        chain = {r['contest']: v for r, v in zip(rows, ratings)}
        with open(state_path, 'w') as fh:
            json.dump({'user': user, 'source': ('practice' if args.include_practice
                                                else source),
                       'updated': int(_time.time()),
                       'final_rating': round(ratings[-1], 1) if ratings else None,
                       # EVERY run stays here, excluded or not: only the chain
                       # ignores it, so widening --max-age recovers it for free
                       'contests': [{'contest': r['contest'],
                                     'date': r.get('run_ts') or r['date'],
                                     'contest_date': r.get('contest_date'),
                                     'age_days': r.get('age_days'),
                                     'valid': r.get('valid', True),
                                     'score': r.get('score'), 'elapsed': r.get('elapsed'),
                                     'rank_virtual': r.get('rank_virtual'),
                                     'rank': r.get('rank'), 'rated': r.get('rated'),
                                     'rperf': round(r.get('rperf', r['perf']), 1),
                                     'perf': round(r['perf'], 1),
                                     'rating': (round(chain[r['contest']], 1)
                                                if r['contest'] in chain else None)}
                                    for r in every]}, fh, indent=1)
        print(f'state: {state_path}')

    # plots: BOTH views are always written - the windowed career and the "every
    # virtual counts" one - so the effect of --max-age is visible without a
    # second run; with the window off they are identical, and the print says so.
    # The x axis is when the run happened; --since narrows the view like the table.
    if not args.no_plots and every:
        os.makedirs(args.outdir, exist_ok=True)

        def _series(pairs):
            perf = [{'date': r.get('run_ts') or r['date'], 'value': r['perf'],
                     'label': r['contest']} for r, _ in pairs]
            rating = [{'date': r.get('run_ts') or r['date'], 'value': v,
                       'label': r['contest']} for r, v in pairs]
            return perf, rating

        perf_series, rating_series = _series(shown)
        shown_all = list(zip(every, ratings_all))
        if cut:
            shown_all = [(r, v) for r, v in shown_all if (r['run_ts'] or 0) >= cut]
        perf_all, rating_all = _series(shown_all)
        all_label = ('every virtual' if max_age
                     else 'every virtual - identical, the window is off')
        made = []
        for series, name, title, ylabel in (
                (perf_series, 'virtual_performance.png',
                 f'AtCoder performance over virtual contests - {window_label}',
                 'performance'),
                (rating_series, 'virtual_rating.png',
                 f'Simulated AtCoder rating - {window_label}', 'rating'),
                (perf_all, 'virtual_performance_all.png',
                 f'AtCoder performance over virtual contests - {all_label}',
                 'performance'),
                (rating_all, 'virtual_rating_all.png',
                 f'Simulated AtCoder rating - {all_label}', 'rating')):
            path = os.path.join(args.outdir, name)
            if series and plotting.series_png(series, path, title + tag, ylabel):
                made.append(path)
        html_path = plotting.report_html(
            [(f'performance per virtual contest - {window_label}', perf_series),
             (f'simulated rating - {window_label}', rating_series),
             (f'performance per virtual contest - {all_label}', perf_all),
             (f'simulated rating - {all_label}', rating_all)],
            os.path.join(args.outdir, 'virtual_history.html'),
            f'{user} - AtCoder virtual rating{tag}',
            note=('Ratings come from the official formulas; the rank is this '
                  'virtual run inserted into the contest\'s real field. Two views: '
                  f'{window_label} first, then every virtual (no age limit).'
                  + (' EARLY VIEW: the discovery scan was still running, so more '
                     'runs may exist - the final pass rewrites these plots.'
                     if partial else '')))
        made.append(html_path)
        for path in made:
            print(f'plot: {path}')
        if max_age:
            print(f'plots: both views - {window_label} and every virtual')
        else:
            print('plots: both views - identical, the window is off')

    if args.csv and not partial:
        os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
        with open(args.csv, 'w') as fh:
            fh.write('contest,score,elapsed_s,virtual_rank,real_rank,rated_count,'
                     'performance,rating\n')
            for r, rating in zip(rows, ratings):
                fh.write(f'{r["contest"]},{r["score"]:.0f},{r["elapsed"]:.0f},'
                         f'{r["rank_virtual"]},{r["rank"]:.0f},{r["rated"]},'
                         f'{r["perf"]:.0f},{rating:.0f}\n')
        print(f'wrote {args.csv}')
    return ratings[-1] if ratings else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--contest')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--csv')
    ap.add_argument('--outdir', default=os.path.join(HERE, 'out'))
    ap.add_argument('--discover', action='store_true',
                    help='find your virtual runs by scanning the contests themselves '
                         '(authoritative; kenkoooo lags) - ~1 request per contest, cached')
    ap.add_argument('--include-practice', action='store_true',
                    help='also reconstruct contests you solved in practice mode '
                         '(no virtual run recorded) from your submissions')
    ap.add_argument('--picked', action='store_true',
                    help='check ONLY the contests apick.py queued and that are not '
                         'computed yet, then update the chain - no site scan')
    ap.add_argument('--since', default=None,
                    help='YYYY-MM-DD: only contests starting on/after it (the '
                         'chain then starts at the first one kept)')
    ap.add_argument('--max-age', default='1y', metavar='1y',
                    help='a run counts only if its contest was held at most this '
                         'long before the run (default 1y; 90d/12w/6m/1y or a '
                         'number of days; "off" disables the limit)')
    ap.add_argument('--force', action='store_true',
                    help='recompute every contest (default: reuse out/virtual_state.json)')
    ap.add_argument('--no-plots', action='store_true')
    args = ap.parse_args()
    try:
        age.parse_max_age(args.max_age)
    except ValueError as exc:
        ap.error(str(exc))

    # incremental: a finished contest's virtual standings never change, so reuse
    state_path = os.path.join(args.outdir, 'virtual_state.json')
    prev_state = api._read(state_path) if os.path.exists(state_path) else None
    prev = {}
    if prev_state and not args.force and prev_state.get('user') == args.user:
        prev = {c['contest']: c for c in (prev_state.get('contests') or [])}

    def early(found, scanned, total):
        """Show what is already known while the discovery scan keeps running.

        Plots are rewritten in place (and marked partial); the canonical state
        out/virtual_state.json is NOT touched and no pending pick is consumed.
        """
        if args.no_plots:
            return
        print(f'\n--- early view: {scanned}/{total} checked so far, '
              f'{len(found)} virtual runs known - writing plots now ---', flush=True)
        snapshot_rows = compute_rows(found, args.user, prev)
        render(snapshot_rows, args.user, args, partial=True, source='discover')
        print('--- early view written, the scan continues; the final pass '
              'rewrites it ---\n', flush=True)

    source = 'submissions'
    if args.contest:
        only = [args.contest]
    elif args.picked:
        queued = picksq.pending()
        if not queued:
            sys.exit('the pending queue is empty (apick.py fills it): '
                     'use --all for a full pass')
        only = discover(args.user, refresh=True, restrict=queued)
        print(f'{len(only)} of {len(queued)} pending picks have a virtual run')
    elif args.all:
        if args.discover or not os.environ.get('AT_FROM_SUBMISSIONS'):
            # no date filter here: --since refers to when YOU ran the contest,
            # so an old round run today must still be discovered
            source = 'discover'
            only = discover(args.user, since_ts=None, refresh=False,
                            on_snapshot=early)
            print(f'{len(only)} virtual contests found by scanning')
        else:
            only = contests_with_submissions(args.user)
        # --since is applied later, on the participation date of each run
        print(f'{len(only)} contests with submissions')
    else:
        sys.exit('pass --contest <id> or --all')

    rows = compute_rows(only, args.user, prev, force=args.force,
                        include_practice=args.include_practice)

    # a single-contest (or picked-only) run must not wipe the career: merge the
    # new run into the contests already stored, then rebuild the chain over
    # everything
    if (args.contest or args.picked) and prev:
        have = {r['contest'] for r in rows}
        for cid, r in prev.items():
            if cid in have or r.get('perf') is None or r.get('rank') is None:
                continue
            rows.append({'contest': cid, 'date': r.get('date'),
                         'contest_date': (r.get('contest_date')
                                          or (api.contest_meta(cid) or {})
                                          .get('start_epoch_second')),
                         'score': r.get('score'), 'elapsed': r.get('elapsed'),
                         'rank_virtual': r.get('rank_virtual'),
                         'rank': r.get('rank'), 'rated': r.get('rated', 0),
                         'perf': r['perf'], 'rperf': r.get('rperf', r['perf'])})

    render(rows, args.user, args, partial=False, source=source)


if __name__ == '__main__':
    main()
