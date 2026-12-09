# STRATEGY.md — BTC Ledger bot

## The game

Start with 1.0 BTC of paper money, trade ETH, SOL and RAY against BTC
on 15-minute candles (288 steps, 72 hours). Score = **final BTC ×
(1 − worst drawdown)**. Only 3 places pay, so the bot must earn real
upside while keeping drawdown shallow — a 10% drawdown costs 10% of
the score even if price later recovers. Every trade pays 0.3% and
fills at the *next* candle's open, so a round trip costs ~0.6% plus
fill noise before it earns anything.

## Signals (per asset, closes only — volume is always 0)

* **Slow trend filter.** 12-candle average close vs 48-candle average
  close (3h vs 12h on 15-minute bars). Trade only with the slow trend:
  long when the fast average is above the slow one.
* **Entry.** When price is ≥ 0.6% above its 48-candle average *and*
  the fast average is above the slow one, buy a 20% tranche of total
  holdings. The 0.6% cushion keeps the bot out of flat chop where the
  fee would eat the move.
* **Pyramid.** While the trend strengthens (fast average ≥ 0.2% above
  the slow one *and* price ≥ 0.9% above the slow average), add one
  more 20% tranche, up to a 50% position per asset.
* **Exit.** Sell the whole position when the fast average falls back
  below the slow one, or when price drops 2% below the 48-candle
  average. Exits are momentum reversals, not hard price stops — a
  fixed stop gets swept by 15-minute noise.
* **Cooldown.** At most one trade per asset every 4 steps (1 hour),
  so whipsaw cannot churn the book at 0.3% a fill.

## Sizing and drawdown control

* **Staged entries, 20% at a time, max 50% per asset.** The three
  assets correlate (0.5–0.8 in the practice window), so the bot never
  triple-downs blindly: each asset is capped, and a buy is only placed
  when the tracked BTC balance can actually fund it after pending
  orders are reserved.
* **Portfolio drawdown guard.** The bot tracks its own equity peak;
  if equity falls 4% below peak, it liquidates every position back to
  BTC. In the practice window this never triggered (worst drawdown
  2.20%) — it exists for a down-trending final window, where riding
  a trend down would destroy the score multiplier.
* **Late-window discipline.** No new buys after step 272 (the last
  16 steps / 4 hours). A late buy pays the full round-trip fee for
  almost no time to earn it back, and the final liquidation sells
  everything at the last close anyway.

## Ledger (why the bot's own accounting matters)

The harness sends no balance — only candles. The bot therefore keeps
its own ledger in exact integer pBTC: BTC balance, quantities held,
and orders. Per the rules, every order of a step fills at the next
step's opens *before that step's first line is sent*, so at each new
step the bot settles the previous step's orders out of its balance at
once (estimating the new position at the latest close until the
asset's own line reveals its open, when the quantity is fixed
exactly). This keeps total-holdings estimates — and therefore
position sizing — correct from the first line of every step, instead
of lagging one line behind. An order whose asset gets no candle at
its fill step is cancelled and a settled buy is refunded.

## What it does NOT do

* No volume signal (volume is always "0" in this feed).
* No high/low signals (they are the widest possible ratio, not
  traded prices; only open/close fill or mark).
* No randomness, no clock, no network, no files. Every decision is a
  pure function of the candles seen so far, computed in integers, so
  two runs on the same feed produce byte-identical action logs.

## Practice-window result (local replay, exact fill/score rules)

* Final BTC **1.0489**, worst drawdown **2.20%**, score **1.0258**
* 17 filled trades: ETH 4, SOL 6, RAY 7
* Baselines on the same window: hold 1.0000 (0 trades, ineligible for
  prizes); naive fast momentum 0.7172 (159 trades, drawdown 15.58%)

Calibration note: the practice window (1–4 Dec) trended up for all
three assets (+7% to +10% vs BTC), so the slow 48-candle filter looks
conservative there — it deliberately gives up early-trend gains to
survive a final window that may trend down or chop. Parameter
sensitivity is flat near the chosen point (neighbouring
fast/slow/threshold variants score 1.023–1.026), so the choice is
robust rather than fitted to one wiggle of the practice data.
