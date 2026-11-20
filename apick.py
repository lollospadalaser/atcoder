#!/usr/bin/env python3
"""Pick a random ABC / ARC / AGC you have never touched.

Eligible = rated (rate_change != '-'), type in abc/arc/agc, started on/after
--since (default: exactly one year before the day the script runs) and, with
--until, at/before that date (inclusive), and NO submissions at all from you in
it (not merely no AC: an attempted contest is not a clean virtual either).
--allow-attempts falls back to the old "no accepted solution" rule.

--first replaces the random draw with the EARLIEST eligible contest at/after
--since (chronological catch-up); --count N then takes the N earliest.

--json prints one JSON array of the picks (id, date, rate_change, rated_range,
virtual_url) and keeps every informational line off stdout.

    apick.py [--type abc,arc,agc] [--since YYYY-MM-DD] [--until YYYY-MM-DD]
             [--count 1] [--exclude abc350,abc351] [--fit-rating]
             [--allow-attempts] [--first] [--json]
"""
import argparse
import datetime as dt
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api, picks as picksq, ranges  # noqa: E402

DAY = 24 * 3600


def epoch(date_str):
    return int(dt.datetime.strptime(date_str, '%Y-%m-%d').replace(
        tzinfo=dt.timezone.utc).timestamp())


def virtual_url(cid):
    """Where a pick is actually entered: AtCoder's virtual-participation page."""
    return f'https://atcoder.jp/contests/{cid}/virtual'


def default_since(now=None):
    """Default window: exactly one year before the day this runs (YYYY-MM-DD).
    Rolling on purpose - a pinned date ages out of relevance. Feb 29 has no
    counterpart in the previous year, so it falls back to Feb 28."""
    today = (now or dt.datetime.now(dt.timezone.utc)).date()
    try:
        return today.replace(year=today.year - 1).isoformat()
    except ValueError:          # Feb 29 -> Feb 28
        return today.replace(year=today.year - 1, day=28).isoformat()


def touched_contests(user, refresh=False):
    """(contest ids with any submission, contest ids with an AC)."""
    key = f'subs__{user.lower()}__touched'
    path = api._path(key)
    cached = api._read(path)
    if cached and not refresh and (dt.datetime.now().timestamp() - os.path.getmtime(path)) < DAY:
        return set(cached['any']), set(cached['ac'])
    subs = api.submissions(user)
    any_c = sorted({s.get('contest_id') or s['problem_id'].rsplit('_', 1)[0]
                    for s in subs})
    ac = sorted({(s.get('contest_id') or s['problem_id'].rsplit('_', 1)[0])
                 for s in subs if s.get('result') == 'AC'})
    api._write(path, {'any': any_c, 'ac': ac})
    return set(any_c), set(ac)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--type', default='abc,arc,agc')
    ap.add_argument('--since', default=None,
                    help='earliest date, YYYY-MM-DD (default: exactly one year '
                         'before today)')
    ap.add_argument('--until', default=None, metavar='YYYY-MM-DD',
                    help='bounds the window from above, inclusive (default: no '
                         'upper bound)')
    ap.add_argument('--count', type=int, default=1)
    ap.add_argument('--exclude', default='')
    ap.add_argument('--refresh', action='store_true')
    ap.add_argument('--allow-attempts', action='store_true',
                    help='include contests you tried but never solved')
    ap.add_argument('--fit-rating', action='store_true',
                    help='only contests whose rated range includes your rating')
    ap.add_argument('--first', action='store_true',
                    help='take the EARLIEST eligible contest at/after --since '
                         'instead of a random one (--count N = the N earliest)')
    ap.add_argument('--json', action='store_true',
                    help='print one JSON array of the picks on stdout, every '
                         'other line goes to stderr')
    args = ap.parse_args()
    # --json owns stdout: the array is the only thing a consumer reads there.
    def log(*a, **kw):
        print(*a, file=sys.stderr if args.json else sys.stdout, **kw)

    kinds = {k.strip().lower() for k in args.type.split(',') if k.strip()}
    since_str = args.since or default_since()
    since = epoch(since_str)
    # the whole --until DAY counts: epoch('YYYY-MM-DD') is midnight UTC, so a
    # contest starting at 12:00 that day must still be inside
    until = (epoch(args.until) + DAY) if args.until else None
    exclude = {c.strip() for c in args.exclude.split(',') if c.strip()}
    if not args.since:
        log(f'window: contests from {since_str} onward (default = one year '
            f'before today; --since to override)'
            + (f', up to {args.until}' if args.until else ''))

    contests = api.contests(refresh=args.refresh)
    touched_any, touched_ac = touched_contests(args.user, refresh=args.refresh)
    skip = touched_ac if args.allow_attempts else touched_any

    base = None
    if args.fit_rating:
        state = api._read(os.path.join(HERE, 'out', 'virtual_state.json'))
        base = (state or {}).get('final_rating')
        if base is None:
            sys.exit('--fit-rating needs out/virtual_state.json: run avirtual.py --all')
        log(f'fit-rating: considering only rounds rated for {base:.0f}')

    pool = []
    for c in contests:
        cid = c['id']
        kind = ''.join(ch for ch in cid if ch.isalpha())
        if kind not in kinds:
            continue
        if c.get('rate_change') in (None, '-'):
            continue
        if c['start_epoch_second'] < since:
            continue
        if until is not None and c['start_epoch_second'] > until:
            continue
        if cid in skip or cid in exclude:
            continue
        if base is not None:
            rr = ranges.parse_rate_change(c.get('rate_change'))
            if not ranges.is_rated_for(base, rr):
                continue
        pool.append(cid)

    if not pool:
        sys.exit('no eligible contest')
    by_id = {c['id']: c for c in contests}
    pool.sort(key=lambda cid: by_id[cid]['start_epoch_second'])
    n = min(args.count, len(pool))
    # --first: chronological catch-up (the pool is date-sorted, so the head of
    # it IS the first untouched contest after --since); otherwise a random draw.
    picks = pool[:n] if args.first else random.sample(pool, n)
    log(f'pool: {len(pool)} untouched contests '
        f'({", ".join(f"{k}:{sum(1 for c in pool if c.startswith(k))}" for k in sorted(kinds))})'
        f' | excluded: {len(touched_any)} touched'
        + (f' ({len(touched_any - touched_ac)} attempted without AC)' if not args.allow_attempts else ''))
    if args.first:
        log(f'first {len(picks)} from {args.since} (chronological, no draw)')
    entries = []
    for cid in picks:
        meta = by_id[cid]
        rr = ranges.parse_rate_change(meta.get('rate_change'))
        entries.append({
            'id': cid,
            'date': dt.datetime.fromtimestamp(meta['start_epoch_second'],
                                              dt.timezone.utc).strftime('%Y-%m-%d'),
            'rate_change': meta.get('rate_change'),
            'rated_range': list(rr) if rr else None,
            'virtual_url': virtual_url(cid),
        })
    if args.json:
        json.dump(entries, sys.stdout)
        sys.stdout.write('\n')
    else:
        for e in entries:
            print(f'{e["id"]}  {e["date"]}  rated {e["rate_change"]}  {e["virtual_url"]}')

    queue = picksq.record_picks(picks)
    log(f'queued for the next avirtual run: {", ".join(queue) or "-"} '
        f'(avirtual.py checks these directly, no site scan)')


if __name__ == '__main__':
    main()
