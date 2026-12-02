"""Data layer: AtCoder's own endpoints + AtCoder Problems (kenkoooo).

Everything is cached on disk once and reused forever (or for a TTL), writes are
atomic, and a truncated/corrupt cache entry reads as a miss.

Verified endpoints (2026-10-22):
  * https://atcoder.jp/contests/<id>/results/json   public, full field with
    Place / OldRating / NewRating / Performance / Competitions / IsRated
  * https://atcoder.jp/users/<user>/history/json    public, per-contest
    Performance + InnerPerformance + Old/NewRating
  * https://atcoder.jp/contests/<id>/standings/json REQUIRES LOGIN - not used
  * https://kenkoooo.com/atcoder/resources/contests.json, problems.json,
    problem-models.json (difficulty), merged-problems.json
  * https://kenkoooo.com/atcoder/atcoder-api/v3/user/submissions?user=&from_second=
    (note: /atcoder/atcoder-api, and from_second - not from_epoch)
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(HERE, 'cache')
# AtCoder 403s an IP that hammers /users/<u>/history/json: keep one request
# in flight, ~1/s, with a browser UA. Losing the IP costs hours.
UA = {'User-Agent': ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
                     ' (KHTML, like Gecko) Chrome/124.0 Safari/537.36'),
      'Accept-Language': 'en-US,en;q=0.9'}
MIN_INTERVAL = 1.0
# Submission pages: the newest one answers "did he solve X yet", so it must not
# sit in the cache for hours; the older pages never change and stay cheap.
SUBS_FIRST_PAGE_TTL = 15 * 60
SUBS_OLD_PAGE_TTL = 6 * 3600
_last = [0.0]


class ApiError(Exception):
    pass


def _path(key):
    safe = re.sub(r'[^A-Za-z0-9._=-]+', '_', key)[:180]
    return os.path.join(CACHE_DIR, safe + '.json')


def _read(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _write(path, body):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w') as fh:
            json.dump(body, fh, separators=(',', ':'))
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def get_json(url, key, ttl=None, retries=3):
    """Cached GET. `ttl=None` means cache forever."""
    path = _path(key)
    if os.path.exists(path):
        age = time.time() - os.path.getmtime(path)
        if ttl is None or age < ttl:
            cached = _read(path)
            if cached is not None:
                return cached
    last_err = None
    for attempt in range(retries):
        wait = MIN_INTERVAL - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode('utf-8'))
            _last[0] = time.time()
            _write(path, body)
            return body
        except urllib.error.HTTPError as exc:
            _last[0] = time.time()
            stale = _read(path)
            if stale is not None:
                return stale
            last_err = exc
            if exc.code == 403:
                # blocked: stop immediately, retrying only digs deeper
                raise ApiError(f'{url}: HTTP 403 - AtCoder is rate-limiting this IP, '
                               f'wait before retrying (concurrency must stay at 1)')
            if 400 <= exc.code < 500 and exc.code != 429:
                raise ApiError(f'{url}: HTTP {exc.code}')
            time.sleep(1.5 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            _last[0] = time.time()
            time.sleep(1.5 * (attempt + 1))
    stale = _read(path)
    if stale is not None:
        return stale
    raise ApiError(f'{url}: {last_err}')


# --------------------------------------------------------------------------- #
# AtCoder Problems (kenkoooo) resources
# --------------------------------------------------------------------------- #
KENKOO = 'https://kenkoooo.com/atcoder/resources/'
DAY = 24 * 3600


def contests(refresh=False):
    return get_json(KENKOO + 'contests.json', 'contests', ttl=None if refresh else DAY)


def problems(refresh=False):
    return get_json(KENKOO + 'problems.json', 'problems', ttl=None if refresh else DAY)


def problem_models(refresh=False):
    """problem_id -> {difficulty, discrimination, irt_users, is_experimental, ...}"""
    return get_json(KENKOO + 'problem-models.json', 'problem-models',
                    ttl=None if refresh else DAY)


_META_MEMO = {}


def contest_meta(cid):
    # memoised: callers ask per participant and the list has ~700 entries
    if cid in _META_MEMO:
        return _META_MEMO[cid]
    hit = next((c for c in contests() if c['id'] == cid), None)
    _META_MEMO[cid] = hit
    return hit


# --------------------------------------------------------------------------- #
# AtCoder itself
# --------------------------------------------------------------------------- #
_RESULTS_MEMO = {}


def results(cid, ttl=None):
    """Full field of a finished contest (public, no login).

    Memoised in-process: building a seed reads 150 neighbouring contests, and a
    multi-contest run would otherwise re-parse the same multi-megabyte files
    dozens of times (measured: ~15 GB of JSON parsing for a 25-contest run).
    """
    if cid in _RESULTS_MEMO:
        return _RESULTS_MEMO[cid]
    data = get_json(f'https://atcoder.jp/contests/{cid}/results/json',
                    f'results__{cid}', ttl=ttl)
    _RESULTS_MEMO[cid] = data
    return data


def history(user, ttl=6 * 3600):
    return get_json(f'https://atcoder.jp/users/{user}/history/json',
                    f'hist__{user.lower()}', ttl=ttl)


# --------------------------------------------------------------------------- #
# submissions (kenkoooo v3)
# --------------------------------------------------------------------------- #
def submissions(user, from_second=0, sleep=0.7):
    """All submissions of a user, newest first, paged by `from_second`.

    The NEWEST page gets a short TTL (SUBS_FIRST_PAGE_TTL) and the older pages
    the long one: the question every caller actually asks ("did he solve this
    yet?") is answered by the newest page alone, and a 6h TTL there made the
    practice app keep offering a task he had AC'd minutes earlier. One extra
    request per run is the whole cost.
    """
    out, start, guard = [], int(from_second), 0
    while True:
        url = ('https://kenkoooo.com/atcoder/atcoder-api/v3/user/submissions'
               f'?user={urllib.parse.quote(user)}&from_second={start}')
        ttl = SUBS_FIRST_PAGE_TTL if start == 0 else SUBS_OLD_PAGE_TTL
        chunk = get_json(url, f'subs__{user.lower()}__{start}', ttl=ttl)
        if not chunk:
            break
        out.extend(chunk)
        if len(chunk) < 500:
            break
        start = int(chunk[-1]['epoch_second']) + 1
        guard += 1
        if guard > 200:
            break
        time.sleep(sleep)
    return out
