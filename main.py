#!/usr/bin/env python3
"""BTC Ledger bot — "Trade 3 Assets, Keep the Most BTC" (make.fun).

Reads one NDJSON candle line per asset (ETH, SOL, RAY, quoted in pBTC)
on stdin, answers each line with exactly one decision line on stdout,
then exits cleanly on EOF.

Strategy (see STRATEGY.md for the full write-up):
  * Slow trend filter: per asset, compare the 12-candle average close
    against the 48-candle average close (12h trend on 15-minute bars).
    Only trade in the direction of the slow trend.
  * Enter in 20% tranches of total holdings (max 50% of holdings per
    asset) when price sits >= 0.6% above its 48-candle average and the
    fast average is above the slow one.
  * Pyramid one extra tranche while the trend strengthens.
  * Exit the whole position when the fast average falls back below the
    slow one, or price drops 2% below the 48-candle average.
  * Portfolio drawdown guard: if tracked equity falls 4% below its
    peak, liquidate every position (score is final BTC x (1 - worst
    drawdown), so a deep drawdown is punished even if price recovers).
  * No new buys in the last 16 steps; a late buy pays the round-trip
    fee for almost no time to earn it back.
  * Cooldown of 4 steps per asset between trades, so 15-minute noise
    cannot churn the book at 0.3% per fill.

Ledger: the bot tracks its own BTC balance, positions and orders with
exact integer math (pBTC), mirroring the harness rules. Per the rules
every order of a step fills at the next step's opens, before that
step's first line is sent — so when a new step begins, pending buys
are settled out of the balance at once (their exact quantity is fixed
when the asset's own line arrives and reveals its open; until then
the position is estimated at the latest close for sizing). All
decisions are pure functions of the candles seen so far — no clock,
no randomness, no network, no files. Fully deterministic.
"""

import json
import sys

START_PBTC = 1_000_000_000_000  # 1 BTC in pBTC
FEE_NUM = 9970                  # keep 99.7% after the 0.3% fee
FEE_DEN = 10000
SCALE = 10 ** 12                # pBTC per BTC; qty is counted in 1e-12 units

FAST = 12                       # fast average window (candles)
SLOW = 48                       # slow average window (candles)
ENTRY_ABOVE_BP = 60             # enter when close >= slow avg + 0.60%
PYRAMID_ABOVE_BP = 90           # pyramid when close >= slow avg + 0.90%
EXIT_BELOW_BP = 200             # exit when close <= slow avg - 2.00%
TRANCHE_PCT = 20                # buy size, percent of total holdings
MAX_ASSET_PCT = 50              # max position value, percent of holdings
COOLDOWN = 4                    # steps between trades on the same asset
DD_GUARD_BP = 400               # liquidate all if equity < peak - 4%
LAST_BUY_STEP = 272             # no new buys after step 272 of 288
MIN_PCT = 20
MAX_PCT = 100


class AssetState:
    __slots__ = ("closes", "pos", "pending", "awaiting", "last_trade")

    def __init__(self):
        self.closes = []        # closes seen so far, pBTC ints
        self.pos = 0            # quantity held, in 1e-12 units
        self.pending = None     # (kind, amount) decided this step
        self.awaiting = None    # (kind, amount, fill_step, est_qty)
        self.last_trade = -10 ** 9


class Bot:
    def __init__(self):
        self.bal = START_PBTC
        self.assets = {}
        self.latest = {}        # asset -> latest close, pBTC
        self.step = -1
        self.last_t = None
        self.peak_equity = START_PBTC

    def state(self, asset):
        st = self.assets.get(asset)
        if st is None:
            st = AssetState()
            self.assets[asset] = st
        return st

    def equity(self):
        """Total holdings E: balance + positions + settling buys,
        all valued at the latest close."""
        total = self.bal
        for asset, st in self.assets.items():
            close = self.latest.get(asset)
            if close:
                if st.pos:
                    total += st.pos * close // SCALE
                if st.awaiting is not None and st.awaiting[0] == "buy":
                    total += st.awaiting[3] * close // SCALE
        return total

    def reserved(self):
        """BTC committed to buy orders decided this step, not yet filled."""
        total = 0
        for st in self.assets.values():
            if st.pending is not None and st.pending[0] == "buy":
                total += st.pending[1]
        return total

    def begin_step(self):
        """A new step started: settle last step's orders (they fill at
        this step's opens, before the first line), and cancel any
        awaiting order whose asset got no candle at its fill step."""
        for asset, st in self.assets.items():
            if st.awaiting is not None and st.awaiting[2] < self.step:
                # Asset had no candle at its fill step: order never fills.
                if st.awaiting[0] == "buy":
                    self.bal += st.awaiting[1]  # refund the settled spend
                st.awaiting = None
            if st.pending is not None:
                kind, amount = st.pending
                st.pending = None
                est_qty = 0
                if kind == "buy":
                    self.bal -= amount
                    close = self.latest.get(asset)
                    if close:
                        est_qty = (amount * FEE_NUM // FEE_DEN) * SCALE // close
                st.awaiting = (kind, amount, self.step, est_qty)

    def apply_fill(self, st, open_price):
        """Fix an awaiting order's exact quantity at this candle's open."""
        if st.awaiting is None or st.awaiting[2] != self.step:
            return
        kind, amount, _fill_step, _est = st.awaiting
        st.awaiting = None
        if open_price <= 0:
            if kind == "buy":
                self.bal += amount  # fill impossible: refund
            return
        if kind == "buy":
            qty = (amount * FEE_NUM // FEE_DEN) * SCALE // open_price
            if qty > 0:
                st.pos += qty
            else:
                self.bal += amount  # quantity floored to 0: rejected
        else:  # sell
            qty = amount if amount < st.pos else st.pos
            if qty > 0:
                self.bal += (qty * open_price // SCALE) * FEE_NUM // FEE_DEN
                st.pos -= qty

    def decide(self, asset, t, open_price, close):
        st = self.state(asset)

        if self.last_t is None:
            self.last_t = t
            self.step = 0
        elif t != self.last_t:
            self.step += 1
            self.last_t = t
            self.begin_step()
        self.apply_fill(st, open_price)

        st.closes.append(close)
        self.latest[asset] = close

        if close <= 0:
            return "hold", None

        # Track the equity peak (after this line's close is known).
        eq = self.equity()
        if eq > self.peak_equity:
            self.peak_equity = eq

        n = len(st.closes)
        if n < SLOW:
            return "hold", None
        if self.step - st.last_trade < COOLDOWN:
            return "hold", None

        slow_sum = sum(st.closes[-SLOW:])
        fast_sum = sum(st.closes[-FAST:])
        # fast avg > slow avg  <=>  fast_sum/FAST > slow_sum/SLOW
        trend_up = fast_sum * SLOW > slow_sum * FAST
        # close >= slow avg * (1 + ENTRY_ABOVE_BP/10000)
        above_entry = close * SLOW * 10000 >= slow_sum * (10000 + ENTRY_ABOVE_BP)
        # close <= slow avg * (1 - EXIT_BELOW_BP/10000)
        below_exit = close * SLOW * 10000 <= slow_sum * (10000 - EXIT_BELOW_BP)

        # --- drawdown guard: liquidate everything on a deep pullback ---
        if st.pos > 0 and eq * 10000 < self.peak_equity * (10000 - DD_GUARD_BP):
            st.last_trade = self.step
            qty = st.pos
            st.pending = ("sell", qty, )
            return "sell", MAX_PCT

        if st.pos == 0:
            if self.step > LAST_BUY_STEP:
                return "hold", None
            if trend_up and above_entry:
                spend = eq * TRANCHE_PCT // 100
                if spend > 0 and self.bal - self.reserved() >= spend:
                    st.last_trade = self.step
                    st.pending = ("buy", spend)
                    return "buy", TRANCHE_PCT
            return "hold", None

        # --- holding a position: pyramid, or exit on trend break ---
        pos_value = st.pos * close // SCALE
        frac_pct = pos_value * 100 // eq if eq else 0
        if frac_pct < MAX_ASSET_PCT and self.step <= LAST_BUY_STEP:
            strong = fast_sum * SLOW * 10000 > slow_sum * FAST * (10000 + 20)
            above_pyramid = (
                close * SLOW * 10000 >= slow_sum * (10000 + PYRAMID_ABOVE_BP)
            )
            if trend_up and strong and above_pyramid:
                room = MAX_ASSET_PCT - frac_pct
                pct = TRANCHE_PCT if TRANCHE_PCT < room else room
                if pct >= MIN_PCT:
                    spend = eq * pct // 100
                    if spend > 0 and self.bal - self.reserved() >= spend:
                        st.last_trade = self.step
                        st.pending = ("buy", spend)
                        return "buy", pct
        if (not trend_up) or below_exit:
            st.last_trade = self.step
            qty = eq * MAX_PCT // 100 * SCALE // close
            if qty > st.pos:
                qty = st.pos
            st.pending = ("sell", qty)
            return "sell", MAX_PCT
        return "hold", None


def main():
    bot = Bot()
    out = sys.stdout
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        try:
            msg = json.loads(line)
            asset = msg["asset"]
            t = int(msg["t"])
            open_price = int(msg["open"])
            close = int(msg["close"])
            if not isinstance(asset, str) or not asset:
                raise ValueError("bad asset")
        except (ValueError, KeyError, TypeError):
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        try:
            action, pct = bot.decide(asset, t, open_price, close)
        except Exception:
            action, pct = "hold", None
        if action == "hold" or pct is None:
            out.write('{"action":"hold"}\n')
        else:
            out.write('{"action":"%s","pct":%d}\n' % (action, pct))
        out.flush()


if __name__ == "__main__":
    main()
