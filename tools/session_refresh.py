#!/usr/bin/env python3
"""Refresh AtCoder session cookies from the dedicated Chrome-for-Testing profile.

The profile at ~/.hermes/browser-profiles/atcoder belongs to the agent: its
session is created by ONE manual login in that window, then reused. This script
talks to it over CDP, copies the atcoder.jp cookies into .session_cookies.json
(mode 600, gitignored) so the plain-urllib tools in atlib can authenticate.

Run with a Python that has `websockets` (the Hermes venvs do):
    ~/.hermes/installs/*/environments/*/venv/bin/python3 tools/session_refresh.py

Options:
    --port 9334     CDP port of the profile
    --check         only report whether the session is signed in, no rewrite
"""
import argparse
import asyncio
import json
import os
import sys
import urllib.request

import websockets

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COOKIE_FILE = os.path.join(HERE, '.session_cookies.json')
KEEP = ('REVEL_SESSION',)


def _ws_target(port):
    """Network domain lives on a PAGE target, not on the browser endpoint
    (Chrome 145 answers -32601 for Network.getAllCookies there)."""
    with urllib.request.urlopen(f'http://[::1]:{port}/json/list', timeout=10) as r:
        targets = json.load(r)
    pages = [t for t in targets if t.get('type') == 'page' and t.get('webSocketDebuggerUrl')]
    if pages:
        return pages[0]['webSocketDebuggerUrl']
    with urllib.request.urlopen(f'http://[::1]:{port}/json/version', timeout=10) as r:
        return json.load(r)['webSocketDebuggerUrl']


async def cdp_call(port, method, params=None):
    ws_url = _ws_target(port)
    async with websockets.connect(ws_url, max_size=200 * 1024 * 1024) as ws:
        await ws.send(json.dumps({'id': 1, 'method': method, 'params': params or {}}))
        while True:
            msg = json.loads(await ws.recv())
            if msg.get('id') == 1:
                if 'error' in msg:
                    raise SystemExit(f'CDP error: {msg["error"]}')
                return msg['result']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=9334)
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args()

    cookies = asyncio.run(cdp_call(args.port, 'Network.getAllCookies'))['cookies']
    at = [c for c in cookies if 'atcoder.jp' in c.get('domain', '')]
    names = sorted(c['name'] for c in at)
    has_session = any(c['name'] in KEEP and c.get('value') for c in at)
    print(f'atcoder cookies in profile: {len(at)} ({", ".join(names) or "none"})')
    print(f'signed in: {"yes" if has_session else "NO - log in in the profile window"}')
    if args.check or not has_session:
        return

    payload = [{k: c[k] for k in ('name', 'value', 'domain', 'path', 'expires', 'secure',
                                  'httpOnly') if k in c} for c in at]
    tmp = COOKIE_FILE + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(payload, fh)
    os.chmod(tmp, 0o600)
    os.replace(tmp, COOKIE_FILE)
    print(f'wrote {os.path.basename(COOKIE_FILE)} (0600)')


if __name__ == '__main__':
    main()
