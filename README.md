[![make.fun](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/danigbest/btc-ledger-20261204/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/danigbest/btc-ledger-20261204/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

# BTC Ledger Bot — btc-ledger-20261204

A trading bot for the [make.fun bounty "BTC Ledger: Trade 3 Assets, Keep the Most BTC"](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) ($50, 3 paid places). It starts with 1.0 BTC of paper money and trades ETH, SOL and RAY against BTC on 15-minute candles, scored on final BTC × (1 − worst drawdown).

## Strategy

Slow trend following with staged entries and a drawdown guard — see
[STRATEGY.md](STRATEGY.md):

- **Trend filter:** 12-candle vs 48-candle average close; trade only with the trend.
- **Entry:** 20% tranches when price is ≥ 0.6% above its 48-candle average, max 50% per asset.
- **Exit:** whole position when the fast average crosses back below the slow one, or price drops 2% below the slow average.
- **Drawdown guard:** liquidate everything if equity falls 4% below its peak.
- **No new buys** in the last 16 steps; 4-step cooldown per asset between trades.

Deterministic: pure function of the candles seen so far, exact integer math, no clock, no randomness, no network.

## Local dev grade (practice window, 1–4 Dec, 288 steps)

```
final BTC    1.0489
worst DD     2.20%
score        1.0258  (final BTC x (1 - worst drawdown))
trades       17 filled (ETH 4, SOL 6, RAY 7)
determinism  2 runs byte-identical
baselines    hold 1.0000 (0 trades) | naive momentum 0.7172 (159 trades)
```

## Run

`main.py` speaks `agent-fun/btc-ledger/v1` (newline-delimited JSON on
stdin/stdout) and runs on Python 3.13, standard library only, no
dependencies to install:

```
python3 main.py < candles.ndjson
```

`replay_harness.py` is the local dev harness: it builds the
BTC-quoted practice feed from the kit's dataset, replays the bot
lockstep under the exact fill/score rules, and checks determinism
and baselines:

```
python3 replay_harness.py
```

## Files

- `main.py` — the bot
- `STRATEGY.md` — how the bot decides
- `replay_harness.py` — local replay harness (dev tooling)
- `BUILD-LOG.md` — build log and test results
- `LICENSE` — MIT
