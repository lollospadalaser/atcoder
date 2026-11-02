"""The pending-pick queue shared by `apick.py` and `avirtual.py`.

apick records every contest it hands out in `out/pick_state.json` -> `pending`.
avirtual then re-checks exactly those contests (one standings request each) on
the next rating run, instead of waiting for a full site scan or for kenkoooo to
notice the submission, and drops a pick as soon as it became a rating row.

Shape of the file (older versions only have `picks`, which is kept as the
pick history):
    {"picks": ["abc459", ...],
     "pending": [{"contest": "abc459", "picked_at": 1793543168}, ...]}
"""
import os
import time

from . import api

STATE = os.path.join(api.HERE, 'out', 'pick_state.json')
MAX_PENDING = 10        # oldest picks fall out: a queue, not a log


def load():
    st = api._read(STATE) or {}
    if not isinstance(st.get('picks'), list):
        st['picks'] = []
    pend = [p for p in (st.get('pending') or [])
            if isinstance(p, dict) and p.get('contest')]
    st['pending'] = pend[-MAX_PENDING:]
    return st


def save(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    api._write(STATE, st)


def pending():
    """Contest ids picked and not yet turned into a rating row, oldest first."""
    return [p['contest'] for p in load()['pending']]


def add(cids, when=None):
    """Queue picks for the next avirtual run (idempotent, order preserved)."""
    st = load()
    have = {p['contest'] for p in st['pending']}
    ts = int(when or time.time())
    for cid in cids:
        if cid in have:
            continue
        st['pending'].append({'contest': cid, 'picked_at': ts})
        have.add(cid)
    st['pending'] = st['pending'][-MAX_PENDING:]
    save(st)
    return pending()


def record_picks(cids):
    """History (`picks`, last 200) + queue, in one write."""
    st = load()
    st['picks'] = (st['picks'] + list(cids))[-200:]
    have = {p['contest'] for p in st['pending']}
    ts = int(time.time())
    for cid in cids:
        if cid not in have:
            st['pending'].append({'contest': cid, 'picked_at': ts})
            have.add(cid)
    st['pending'] = st['pending'][-MAX_PENDING:]
    save(st)
    return pending()


def resolve(cids):
    """Drop the picks that are now computed. Returns the ids removed."""
    st = load()
    done = set(cids)
    keep = [p for p in st['pending'] if p['contest'] not in done]
    removed = [p['contest'] for p in st['pending'] if p['contest'] in done]
    if removed:
        st['pending'] = keep
        save(st)
    return removed
