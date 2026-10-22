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

The cheap seed (`atlib/field.py`, ~60 neighbouring `results/json` calls instead of
one history fetch per participant) is measurably worse than exact histories, and
the gap grows with how many ABC rounds sit in the window: ABC performances are
capped at 2400, so a 3500-rated player's APerf comes out too low and the whole
field looks weaker (that is the +46 bias on arc180). Use cached exact histories
when you have them.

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
apick.py --user lollospadalaser --count 3    # random unsolved ABC/ARC/AGC

fit_conversion.py                            # AtCoder -> CF map from real users
eval_conversion.py                           # score it with cross-validation
amerge.py --cf-user X --ac-user Y            # merged rating
```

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

## Cache

Everything under `cache/`, one file per request, atomic writes, corrupt entries
read as misses, history cached forever. `out/` holds generated artefacts and the
conversion map.
