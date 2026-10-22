"""Rated ranges and performance caps per contest, from AtCoder's own data.

`contests.json` (kenkoooo) carries `rate_change`, the exact range string AtCoder
uses, so eligibility needs no guessing:

    '~ 1999'      -> (0, 1999)      ABC since #126
    '1200 ~ 2799' -> (1200, 2799)   ARC
    '2000 ~'      -> (2000, None)   AGC since #067
    'All' / '~ 0' / '-'             -> everyone / none / unrated

Performance is capped per contest type on top of that (a 3500-rated player in an
ABC still gets at most 2400 performance).
"""
import re

CAP_BY_TYPE = {
    'abc': 2400,
    'arc': 3200,
    'arc--': 2800,
    'agc': None,        # uncapped
}


def parse_rate_change(rc):
    """'1200 ~ 2799' -> (1200, 2799); '~ 1999' -> (0, 1999); '-'> None."""
    if not rc or rc.strip() == '-':
        return None
    rc = rc.strip()
    if rc == 'All':
        return (0, None)
    m = re.match(r'^(\d+)\s*~\s*(\d+)$', rc)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m = re.match(r'^~\s*(\d+)$', rc)
    if m:
        return (0, int(m.group(1)))
    m = re.match(r'^(\d+)\s*~$', rc)
    if m:
        return (int(m.group(1)), None)
    return None


def contest_kind(cid):
    """'abc' | 'arc' | 'agc' | other prefix (the id's leading letters)."""
    m = re.match(r'^([a-z]+)', cid or '')
    return m.group(1) if m else 'other'


def perf_cap(cid, rated_range):
    """Performance cap: RATEDBOUND + 400, i.e. the range's upper end + 401.

    Official PDF: RATEDBOUND is 2000 for ABC, 2800 for ARC and infinite for AGC,
    and RPerf = min(Perf, RATEDBOUND + 400). That is exactly range_hi + 401 for
    the current ranges (ABC 0..1999 -> 2400, ARC 1200..2799 -> 3200,
    ARC-- 800..2399 -> 2800), so the range itself is authoritative.
    """
    kind = contest_kind(cid)
    if kind == 'agc':
        return None
    hi = rated_range[1] if rated_range else None
    if hi is None:
        return CAP_BY_TYPE.get(kind)
    return hi + 401


def is_rated_for(rating, rated_range):
    if rated_range is None:
        return False
    lo, hi = rated_range
    return (lo is None or rating >= lo) and (hi is None or rating <= hi)


def fmt(rated_range):
    if rated_range is None:
        return 'unrated'
    lo, hi = rated_range
    if hi is None:
        return f'{lo or 0}+'
    return f'{lo or 0}..{hi}'
