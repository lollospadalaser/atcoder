"""Authenticated AtCoder endpoints (standings need a session).

`results/json` is public. `standings/json` and `standings/virtual/json` return
302 unless you are logged in, and they are what virtual-contest scoring needs
(scores, elapsed times, the whole field).

The session comes from Lollo's own Chrome: `browser_exec(local=True)` reads its
cookies into `.session_cookies.json` (mode 600, gitignored). Nothing here ever
prints a cookie, and an expired session fails loudly instead of silently
returning nothing.

Refresh:
    browser_exec: cdp('Network.getAllCookies') -> write atcoder.jp cookies
or simply re-run the helper in the atcoder-ratings skill.
"""
import json
import os
import time
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COOKIE_FILE = os.path.join(HERE, '.session_cookies.json')
UA = {'User-Agent': ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
                     ' (KHTML, like Gecko) Chrome/124.0 Safari/537.36'),
      'Accept-Language': 'en-US,en;q=0.9'}


class SessionError(Exception):
    pass


def cookie_header():
    if not os.path.exists(COOKIE_FILE):
        raise SessionError(
            f'missing {COOKIE_FILE}: capture it from the logged-in Chrome '
            f"(cdp('Network.getAllCookies'), keep only atcoder.jp)")
    cookies = json.load(open(COOKIE_FILE))
    now = time.time()
    live = [c for c in cookies if not c.get('expires') or c['expires'] > now]
    if not live:
        raise SessionError('all cached AtCoder cookies are expired: re-capture them')
    return '; '.join(f"{c['name']}={c['value']}" for c in live)


def get_json(path, key, ttl=None):
    """Authenticated GET against atcoder.jp, cached like atlib.api."""
    from atlib import api
    cache_path = api._path(key)
    if os.path.exists(cache_path) and (ttl is None or
                                      time.time() - os.path.getmtime(cache_path) < ttl):
        cached = api._read(cache_path)
        if cached is not None:
            return cached
    url = path if path.startswith('http') else 'https://atcoder.jp' + path
    headers = dict(UA)
    headers['Cookie'] = cookie_header()
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 403):
            raise SessionError(f'{url}: HTTP {exc.code} - session expired or not '
                               f'signed in; refresh .session_cookies.json') from None
        raise
    body = json.loads(raw.decode('utf-8'))
    api._write(cache_path, body)
    return body


def get_json_nocache(path, timeout=60):
    """Authenticated GET that is NOT cached on disk (for big one-shot scans)."""
    url = path if path.startswith('http') else 'https://atcoder.jp' + path
    headers = dict(UA)
    headers['Cookie'] = cookie_header()
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 403):
            raise SessionError(f'{url}: HTTP {exc.code} - session expired') from None
        raise


def standings(cid):
    """Real standings of a finished contest (rank, score, elapsed per user)."""
    return get_json(f'/contests/{cid}/standings/json', f'standings__{cid}')


def virtual_standings(cid):
    """Standings of the virtual runs of a contest."""
    return get_json(f'/contests/{cid}/standings/virtual/json', f'vstandings__{cid}')
