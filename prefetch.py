#!/usr/bin/env python3
"""Warm the history cache for every participant of a contest (threaded).

The performance seed needs each participant's own history. One fetch per user,
cached forever, so a contest costs its field size once and nothing afterwards.

Usage: prefetch.py <contest-id> [--workers 8]
"""
import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from atlib import api  # noqa: E402

lock = threading.Lock()
done = [0]


def fetch(user):
    path = api._path(f'hist__{user.lower()}')
    if os.path.exists(path) and api._read(path) is not None:
        with lock:
            done[0] += 1
        return 'cached'
    try:
        api.get_json(f'https://atcoder.jp/users/{user}/history/json',
                     f'hist__{user.lower()}', ttl=None)
        status = 'ok'
    except Exception:
        status = 'fail'
    with lock:
        done[0] += 1
        if done[0] % 250 == 0:
            print(f'  {done[0]} processed', flush=True)
    return status


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('contest')
    ap.add_argument('--workers', type=int, default=8)
    args = ap.parse_args()
    res = api.results(args.contest)
    users = sorted({e['UserScreenName'] for e in res})
    print(f'{args.contest}: {len(users)} participants, {args.workers} workers')
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(fetch, users))
    print(f'done in {time.time()-t0:.0f}s: ok={results.count("ok")} '
          f'cached={results.count("cached")} fail={results.count("fail")}')


if __name__ == '__main__':
    main()
