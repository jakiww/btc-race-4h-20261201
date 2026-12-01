# DipGrid — BTC scalp race bot

[![make.fun](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/jakiww/btc-race-4h-20261201/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/jakiww/btc-race-4h-20261201/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)

Entry for the [BTC scalp race on 1-minute bars](https://make.fun/bounty/btc-race-4h-20261201-1000) — a bot that trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars with $1,000 of paper money.

## Strategy

DipGrid buys small dips in $100 tranches (at most ten, so the whole $1,000),
sells each tranche once it is 65 bps above the price it actually filled at,
and recycles capital that has been stuck underwater for five hours by selling
the two oldest tranches together as one order. Buys are spaced at least five
bars apart so one dip cannot swallow the whole $1,000. No trend filter and
no trend exit: on the dev window every trend filter tested lost money and
killed the trade count, because it sold the bottom of every dip the market
then recovered from.

Why this shape: every round trip costs about 40 bps in fee plus slippage
plus price impact, so a trade has to catch a move bigger than that. A ladder
of small tranches turns one round trip into many counted trades (the race
needs at least 20), while each tranche only pays its own ~40 bps once.

Why these numbers: the race is a 240-bar cold start, so the bot is tuned on
cold-start 240-bar slices, not on the warm 24 h window. A 30-bar high lets
it start trading at bar 30 instead of bar 120 — a 120-bar high wastes half
the race window building history, and a bot tuned that way makes only 10-19
trades in a cold 240-bar window, likely failing the race's 20-trade bar.
Tuned cold, every 4 h slice of the dev window makes 20-26 trades.

Parameters (tuned on the frozen 24 h dev window, 1,440 bars):

| Parameter | Value | Meaning |
|---|---|---|
| `HIGH_BARS` | 30 | buy when the close is this far below the 30-bar high |
| `DIPS_BPS` | 25 | pullback depth that triggers a buy |
| `TAKE_BPS` | 65 | sell a tranche this far above its fill price |
| `TRANCHE` | $100 | one buy, the minimum the rules allow |
| `MAX_LOTS` | 10 | ten tranches is the whole $1,000 |
| `SPACING` | 5 | bars between buy decisions |
| `STALE_BARS` | 300 | an underwater tranche this old is recycled, two at a time |

## Dev-window result (grade-local)

- Net PnL: **+$13.30** (dev gate: must be > $0)
- Trades: **127** over 24 h, **0 rejected**
- Max drawdown: **3.0%** (race guardrail: ≤ 25%)
- Cost sensitivity: **+$5.67** with fees doubled (still positive)
- Determinism: two runs produce the same action log
  (`action_log_sha256 2d05225b02d02bb10bd4c0137ba8b28dc0d46160ad798caba615b219e64e14d3`)

For comparison, the kit baselines on the same window: buy-and-hold +$25.32
(1 trade — it cannot meet the race's 20-trade bar), momentum +$19.38
(1 trade), hold-cash $0.00, rsi-bollinger −$13.57 (14 trades), adx-momentum
−$53.91 (28 trades), ema-cross −$74.32 (56 trades). DipGrid beats every
baseline that actually trades, by $27–$87, while staying invested through
the window's rally. Buy-and-hold's higher number is not beatable by any
bot that meets the trade bar: it pays one round trip of fees for the whole
window, while any qualifying bot must pay for 20+ trades.

## Race window

The race is 4 hours, 240 bars from a cold start, and ranks only entries
with at least 20 trades and at most 25% drawdown. Replaying each 4 h slice
of the dev window as a cold start, DipGrid makes:

| Slice (market) | Net PnL | Trades |
|---|---|---|
| 0 (dip, then flat) | −$5.5 | 22 |
| 1 (grind down) | −$1.1 | 26 |
| 2 (flat, then rally) | +$6.4 | 22 |
| 3 (recovery) | −$0.9 | 20 |
| 4 (strong rally) | +$1.5 | 20 |
| 5 (rally) | +$5.2 | 25 |

Every slice clears the 20-trade bar. The two rally slices pay (+$6.4,
+$5.2); the flat and down slices roughly break even or lose a little.
The stale-recycle rule is what keeps the count up in the flat windows:
without it the bot once sat fully invested and underwater for nine hours
with zero trades.

## How to run

```sh
python3 -P -s main.py
```

Python 3.13, standard library only. `vendor/makefun_bars.py` is a
byte-identical copy of the kit's `sdk/makefun_bars.py` (the bars-replay
protocol shim); it is not edited. The bot reads one JSON line per batch on
stdin and answers one reply per batch on stdout. Integer math throughout;
no network, no wall clock, no randomness — two runs on the same bars produce
the same orders byte for byte.

## Files

- `main.py` — the bot
- `vendor/makefun_bars.py` — the protocol shim (vendored, unedited)
- `README.md` — this file
- `LICENSE` — MIT
