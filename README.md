# AtCoder rating toolbox

Same idea as the Codeforces toolbox next door, but built on AtCoder's **published**
formulas, so predictions are reproducible rather than approximated.

The authoritative source is *AtCoder Rating System ver. 1.00* (2016), which
AtCoder itself links. It is reproduced in `atlib/formula.py`, including the two
parts everyone gets wrong: the `g(x)=2^(x/800)` transform and `mapRating`.

## What is verified, and how well

Measured against atcoder.jp's own numbers (`abench.py`):

| step | result |
|---|---|
| rating chain (`g`, `f(k)`, `mapRating`) | **294,838** real transitions (4,888 users over their whole histories): MAE **0.25**, bias 0.00, 100% within ±1, 100% within 0.5 |
| performance, exact seed (agc071) | **MAE 10.0**, 85.5% within ±1, 43% exact, 282 rated |
| performance, cheap seed (agc040) | MAE 19.96, bias +6.4, 69% within ±10, 1849 rated |
| performance, cheap seed (arc180) | MAE 46.24, bias +46.2, p90 75, 4888 rated |

(`abench.py --contest arc180 --chain` reproduces the chain for every participant
of the contest: 294,838 transitions, nothing outside ±0.5. Its performance line
in the same run is not meaningful — the field there was only partly cached, so
uncached participants fell back to the seed and the +88 bias measures the
missing histories, not the formula.)

The cheap seed (`atlib/field.py`) rebuilds everyone's APerf from the K preceding
contests' `results/json` instead of one history fetch per participant. Accuracy
depends almost entirely on K, because ABC performances in that window are capped
at 2400 and truncate the tail (measured on abc300, 6,487 rated participants):

| K | MAE | bias | within ±10 | p90 |
|---|---|---|---|---|
| 60 | 19.15 | +19.2 | 52.9% | 26 |
| 100 | 13.06 | +13.0 | 89.2% | 17 |
| 150 | **9.44** | +9.3 | 90.0% | 16 |

K=150 is the default, and matches the exact-history result (MAE 10.0) at ~150
requests for a whole contest instead of thousands.

### Two different errors, don't mix them up

| what is measured | error |
|---|---|
| **rating** from performances (the chain) | MAE **0.25**, 294,838 transitions, nothing outside ±0.5 |
| **performance** from rank (the seed) | MAE **9-10**, i.e. ±9 performance points |
| **rating** end-to-end (perf from rank -> rating) | MAE **0.35**, 99.7% within ±5, p90 1 point (649 users on abc300) |

The performance error is large but mostly washes out: the chain averages
performances with 0.9 weights, so the newest contest carries only ~10% for an
established user. The exception is the **first** contest, where
`rating = perf - 1200` makes the error 1:1 — a ±9 performance error is a ±9
rating error there.

Two definitions decide everything for the performance step, and both were found
empirically:

1. **The seed is built only from participants rated in that contest** — using all
   1654 participants instead of the 282 rated ones gives MAE 191 instead of 10.
2. **The rank is the mean tied place inside that same rated set.**

`RPerf = min(Perf, RATEDBOUND + 400)`, i.e. the rated range's upper end + 401:
ABC 2400, ARC 3200, ARC-- 2800, AGC uncapped. Taking it from `rate_change`
instead of hardcoding a table keeps old contests right.

## Commands

```bash
prefetch.py abc350                 # warm the history cache for a contest field
abench.py --contest agc071         # verify performance against the official numbers
abench.py --contest arc180 --chain # also verify the rating chain

apredict.py --contest abc350 --rank 1200     # performance + new rating
apredict.py --contest abc350 --perf 1850
apredict.py --contest abc350 --target 1900   # what rank/performance you need

ahistory.py --user lollospadalaser --csv out/history.csv --html out/history.html
asuggest.py --rating 1800 --count 10         # unsolved problems at your level
asuggest.py --max-age off --count 10         # pool every virtual run, however old
apick.py --user lollospadalaser --count 3    # random unsolved ABC/ARC/AGC
apick.py --first --since 2023-01-01          # FIRST untouched contest from that date
asimulate.py --contest abc300 --rank 1500    # rating from a virtual contest
asimulate.py --list                          # the simulated chain so far

fit_conversion.py                            # AtCoder -> CF map from real users
eval_conversion.py                           # score it with cross-validation
amerge.py --cf-user X --ac-user Y            # merged rating
```

`apick.py` draws only from contests starting on/after `--since` (default:
**exactly one year before the day it runs**, so the window rolls forward on its
own) that you have never submitted to; pass an earlier date to widen it.

`apredict.py` needs the contest's participant histories. It says how much of the
seed is exact; `prefetch.py` makes it 100%.

## Rate limits (learned the hard way)

* AtCoder **403s the IP** if you hammer `/users/<u>/history/json` with
  concurrency. One request at a time, ~1/s, browser UA. A block lasts tens of
  minutes; `atlib/api.py` enforces `MIN_INTERVAL` and aborts on 403 rather than
  digging deeper.
* Codeforces `user.info` fails a whole batch if one handle does not exist, so
  `fit_conversion.py` bisects on failure — and must stay at ~1 request / 2 s or
  Codeforces 403s as well.

## The AtCoder -> Codeforces conversion

There is no official conversion. The one linked from Codeforces blog 93069
(`silverfoxxxy.github.io/rating-converter`) is offline, but its source survives
in `SilverFoxxxy/SilverFoxxxy.github.io/converter.js` and it is only a
two-point straight line:

```
x1=0, x2=3900 (AtCoder)   y1=-940, y2=4215 (Codeforces)
CF = 0.7565 * AC + 711
```

`fit_conversion.py` fits a monotone (isotonic) map instead, and
`eval_conversion.py` scores every candidate with 5-fold cross-validation on held
out users. Measured on 8,635 matched pairs (`build_pairs.py` intersects
Codeforces' single `user.ratedList` call with AtCoder handles already cached):

| candidate | MAE | RMSE | bias | within 100 |
|---|---|---|---|---|
| silverfoxxxy's line | 412 | 525 | -240 | 16.4% |
| pure linear fit | 296 | 391 | +0 | 22.1% |
| isotonic fit | **295** | 392 | -19 | 22.6% |
| identity (AC = CF) | 797 | 938 | -736 | 6.5% |

So the widely linked converter is the worst option, and the relationship is
essentially linear. The scatter is huge: a rating conversion carries roughly
+-300 points of uncertainty per person, which no formula fixes. `amerge.py`
ships the isotonic map and labels it as an approximation.

Merged-rating recipe (`amerge.py`): convert each AtCoder performance to a
CF-equivalent performance, then apply Codeforces' own `delta = (perf - rating)/2`
to the running CF rating, with real CF contests applied at their official delta.

## Session (virtual standings need a login)

`results/json` is public; `standings/json` and `standings/virtual/json` are 302
unless signed in. A dedicated Chrome for Testing profile belongs to the agent:

```bash
# one manual login, ever (you type the credentials in the visible window)
"$HOME/.hermes/tools/chromium-1208/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing" \
  --user-data-dir="$HOME/.hermes/browser-profiles/atcoder" \
  --remote-debugging-port=9334 "https://atcoder.jp/login"

# copy the session into .session_cookies.json (0600, gitignored)
~/.hermes/installs/*/environments/*/venv/bin/python3 tools/session_refresh.py
```

The profile is separate from Lollo's own Chrome, so nothing is harvested from it.
Afterwards it runs `--headless=new` on the same user-data-dir and the session
survives restarts. Expired cookies fail loudly (`SessionError`), never silently.

## Virtual contests (no rated history)

`avirtual.py` does the whole job automatically for contests where AtCoder has a
virtual run recorded: your run's score/elapsed come from
`standings/virtual/json`, your rank from inserting that run into the contest's
real `standings/json` by (score desc, elapsed asc), limited to the rated
participants; then performance, cap, chain.

Two things this had to get right, both measured against atcoder.jp's own numbers
(`cache/hist__*`, 358,178 real rating transitions):

* **Center is a function of the contest date.** 800 for ABC / 1000 for ARC /
  1200 for AGC up to 2025-10-31, 1200 for everything from ABC430 on. Picking it
  by series alone understates the seed of every recent contest and drags every
  performance down: MAE 38.2 on abc459 and 50.6 on abc467, against 9.3 / 14.2
  with the right Center (bias went from -26 / -31 to +9 / +14).
* **There is no newcomer exaggeration.** Feeding the official performances
  straight into the chain reproduces NewRating to MAE 0.25, 100% within +-1. The
  `(Perf - Center)*1.5 + Center` step put the debut at MAE 61.8 - it does not
  exist. A debut rating IS `mapRating(perf - 1200)`.

```bash
avirtual.py --contest abc395
avirtual.py --all --csv out/virtual_rating.csv
avirtual.py --picked        # only what apick.py queued, no site scan
avirtual.py --all --max-age 2y   # widen the window (off = every run counts)
```

**Recency window (`--max-age`).** A virtual run mixes two dates: the contest was
held long before you ran it, and a 2021 round run in 2026 measures neither
today's field nor your current level, so it adds noise to the chain instead of
signal. A run counts only if `run_date - contest_start <= max-age`. The default
is `1y` (a fixed 365.25 days, never a calendar year); acceptable forms are
`90d`, `12w`, `6m`, `1y` or a bare number of days, and `off` / `none` / `all` /
`0` disables the limit. Excluded runs contribute no performance and no rating
and stay out of `asuggest.py`'s pool and base rating; a run with a missing date
is kept and reported as unknown rather than dropped silently. Each excluded run
is printed with the contest, the date it was held, the date you ran it and its
age in days, and it stays in `out/virtual_state.json` with `valid: false`,
`contest_date` and `age_days`, so widening the window later recovers it without
recomputing anything. `--since` still only narrows what is shown - the chain
always covers every kept run.

Both views are written on every run: `out/virtual_performance.png` and
`out/virtual_rating.png` are the windowed career,
`out/virtual_performance_all.png` and `out/virtual_rating_all.png` are the
second chain over every run (identical when the window is off), and
`out/virtual_history.html` carries all four, windowed first. The closing line
prints both final ratings side by side.

`apick.py` records every contest it hands out in `out/pick_state.json -> pending`
(`atlib/picks.py`). `avirtual.py` re-checks those first on every run - one
standings request each, even when the discovery cache says "no" - so a virtual
you just finished is picked up without rescanning the site; `--picked` checks
nothing else. A pick leaves the queue as soon as it became a rating row
(queue capped at the 10 most recent picks).

**Early view.** `--all` does not wait for the scan to finish before showing
anything: as soon as the first batch is checked (the pending picks, or 25
contests when there are none) it chains everything known so far, prints the
table and rewrites the four `out/virtual_*.png` / `out/virtual_history.html` in
place, all marked `(partial)`. The scan then continues and the final pass
rewrites the same files unstamped. A partial pass never writes
`out/virtual_state.json` and never consumes a pending pick, so `asuggest.py` can
never read a half-scanned rating.

Measured on Lollo's own runs: 28 real virtual participations (the others among
his 56 contests with submissions are practice runs, which AtCoder does not
record as virtual runs). With the default window the chain ends at **1472**
(27 runs - abc215 was held 2021-08-21 and run 2026-10-29, 1,895 days, so it does
not count); counting every run gives **1504** after 28.

AtCoder stores nothing for virtual participation, so there is no history to
extend. `asimulate.py` keeps its own chain in `out/sim_<handle>.json`: give it
the rank from your virtual run (the standings page of that run) and it computes
the performance with the official seed, and appends the
capped performance to the chain. The first contest therefore lands at
`rating = perf - 1200`, exactly like a real first participation.

Score -> rank would be nicer than rank -> performance, but `standings/json` is
login-only (302), so the rank has to come from you.

## Cache

Everything under `cache/`, one file per request, atomic writes, corrupt entries
read as misses, history cached forever. `out/` holds generated artefacts and the
conversion map.

Four caches keep `avirtual.py --all` at ~3 s warm:

| file | what it saves |
|---|---|
| `out/discovery.json` | the per-contest virtual-run verdict (`v`, `at`), 693 contests: only new/unchecked ones and stale `no` verdicts (24 h, kenkoooo now shows submissions) get re-asked |
| `out/run_times.json` | when each run happened (from the submissions HTML) |
| `out/seed_<contest>_k150.json` | the recomputed performance seed per contest (the 150 neighbouring `results/json`) |
| `out/virtual_state.json` | finished rows, reused instead of re-read standings; `--force` recomputes |

Plus the HTTP level: `cache/contests.json` (1 day TTL), `cache/standings__<cid>` and
`cache/vstandings__<cid>` (forever), `cache/hist__<user>`. The discovery scan is
the one deliberate exception - it calls `standings/virtual/json` uncached,
because a "no" of five minutes ago can already be a "yes".
