#!/usr/bin/env python3
"""Your AtCoder history, recomputed with the official formulas.

Shows one row per rated contest with the official performance, the recomputed
rating and the delta, and writes a CSV + an HTML plot. The recomputation is an
end-to-end check of the formula: it must match atcoder.jp exactly (max error 0.5,
i.e. rounding).

    ahistory.py [--user lollospadalaser] [--csv out/history.csv] [--html out/history.html]
"""
import argparse
import csv
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from atlib import api, formula  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--user', default='lollospadalaser')
    ap.add_argument('--csv', default=None)
    ap.add_argument('--html', default=None)
    args = ap.parse_args()

    hist = api.history(args.user, ttl=3600)
    rated = sorted([h for h in hist if h.get('IsRated')], key=lambda h: h['EndTime'])
    if not rated:
        sys.exit(f'{args.user}: no rated contests')

    perfs = [h.get('Performance') for h in rated]
    chain = formula.rating_after(perfs)
    names = [h['ContestScreenName'].split('/')[0] for h in rated]

    width = max(len(n) for n in names)
    print(f'{args.user}: {len(rated)} rated contests')
    print(f'{"contest":<{width}}  {"perf":>6}  {"official":>8}  {"computed":>8}  {"delta":>6}')
    for name, h, comp in zip(names, rated, chain):
        print(f'{name:<{width}}  {h.get("Performance"):>6}  {h["NewRating"]:>8}  '
              f'{comp:>8.1f}  {comp - h["NewRating"]:>+6.1f}')

    errs = [c - h['NewRating'] for h, c in zip(rated, chain)]
    print(f'\nmax |computed - official| = {max(abs(e) for e in errs):.2f} '
          f'(bias {statistics.mean(errs):+.2f})')

    rows = []
    for name, h, comp in zip(names, rated, chain):
        rows.append({'contest': name, 'end_time': h['EndTime'], 'place': h.get('Place'),
                     'performance': h.get('Performance'), 'old_rating': h['OldRating'],
                     'official_rating': h['NewRating'], 'computed_rating': round(comp, 1),
                     'delta': h['NewRating'] - h['OldRating']})

    if args.csv:
        os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
        with open(args.csv, 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f'wrote {args.csv}')

    if args.html:
        write_html(args.html, args.user, rows, errs)


def write_html(path, user, rows, errs):
    pts = ' '.join(f'{i},{r["official_rating"]}' for i, r in enumerate(rows))
    labels = ', '.join(f'"{r["contest"]}"' for r in rows)
    vals = ', '.join(str(r['official_rating']) for r in rows)
    club = ', '.join(str(r['computed_rating']) for r in rows)
    html = f'''<!doctype html><meta charset="utf-8">
<title>{user} - AtCoder rating</title>
<style>
body{{font:14px -apple-system,sans-serif;margin:24px;background:#fff;color:#111}}
h1{{font-size:18px}} .meta{{color:#555;margin-bottom:16px}}
canvas{{max-width:900px;width:100%;height:360px}}
table{{border-collapse:collapse;font-size:12px;margin-top:18px}}
th,td{{border-bottom:1px solid #e5e5e5;padding:4px 10px;text-align:right}}
th:first-child,td:first-child{{text-align:left}}
</style>
<h1>{user} &mdash; recomputed with the official formula</h1>
<div class="meta">{len(rows)} rated contests &middot; max deviation from atcoder.jp:
{max(abs(e) for e in errs):.2f}</div>
<canvas id="c" width="900" height="360"></canvas>
<table><tr><th>contest</th><th>place</th><th>perf</th><th>rating</th><th>delta</th></tr>
{''.join(f'<tr><td>{r["contest"]}</td><td>{r["place"]}</td><td>{r["performance"]}</td>'
         f'<td>{r["official_rating"]}</td><td>{r["delta"]:+}</td></tr>' for r in reversed(rows))}
</table>
<script>
const labels=[{labels}], vals=[{vals}], computed=[{club}];
const c=document.getElementById('c'), x=c.getContext('2d');
const lo=Math.min(...vals)-60, hi=Math.max(...vals)+60, W=c.width, H=c.height, pad=40;
const X=i=>pad+i*(W-2*pad)/Math.max(1,vals.length-1), Y=v=>H-pad-(v-lo)*(H-2*pad)/(hi-lo);
x.strokeStyle='#ddd';
for(let v=Math.ceil(lo/100)*100; v<hi; v+=100){{
  x.beginPath();x.moveTo(pad,Y(v));x.lineTo(W-pad,Y(v));x.stroke();
  x.fillStyle='#888';x.font='11px sans-serif';x.fillText(v,4,Y(v)+4);
}}
x.strokeStyle='#111';x.lineWidth=2;x.beginPath();
vals.forEach((v,i)=>i?x.lineTo(X(i),Y(v)):x.moveTo(X(i),Y(v)));x.stroke();
x.fillStyle='#999';x.lineWidth=1;x.beginPath();
computed.forEach((v,i)=>i?x.lineTo(X(i),Y(v)):x.moveTo(X(i),Y(v)));x.stroke();
</script>'''
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w') as fh:
        fh.write(html)
    print(f'wrote {path}')


if __name__ == '__main__':
    main()
