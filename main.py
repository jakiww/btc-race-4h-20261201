"""DipGrid: a pullback ladder bot for the cbBTC scalp race.

Idea, in one paragraph: Bitcoin drifts up more often than down on this
window, and every round trip costs about 40 bps in fee plus slippage plus
impact, so a trade has to catch a move bigger than that. The bot buys small
dips in $100 tranches (at most ten), sells each tranche once it is 65 bps
above the price it actually filled at, and recycles capital that has been
stuck underwater for five hours by selling the two oldest tranches together
as one order. Buys are spaced at least five bars apart so one dip cannot
swallow the whole $1,000. No trend filter and no trend exit: on the dev
window every trend filter tested lost money and killed the trade count,
because it sold the bottom of every dip the market then recovered from.
Integer math throughout; no network, no clock, no randomness, so two runs
on the same bars produce the same orders byte for byte.

Why these numbers: the race is a 240-bar cold start, so the bot is tuned
on cold-start 240-bar slices, not on the warm 24 h window. A 30-bar high
lets it start trading at bar 30 instead of bar 120 (a 120-bar high wastes
half the race window building history); the cold slices then make 20-26
trades each, clearing the race's 20-trade bar, while the warm dev window
still clears its gate with margin.

Parameters (tuned on the frozen 24 h dev window, 1,440 bars):
  HIGH_BARS  = 30    buy when the close is DIPS_BPS below the 30-bar high
  DIPS_BPS   = 25    pullback depth that triggers a buy
  TAKE_BPS   = 65    sell a tranche this far above its fill price
  TRANCHE    = $100  one buy, the minimum the rules allow
  MAX_LOTS   = 10    ten tranches is the whole $1,000
  SPACING    = 5     bars between buy decisions
  STALE_BARS = 300   an underwater tranche this old is recycled, two at a time

Lots are tracked from fills, not from orders: a lot is only added when its
buy fill arrives, and only removed when its sell fill arrives. A rejected
sell leaves its lot in place (it can be sold again later); a lot with a sell
order still in flight is not sold twice. The recycle sells its two lots as
ONE order: the market rejects a sell worth under $100 unless it empties the
position, and one underwater $100 lot is worth under $100, so two of them
must go in a single order whose combined value clears the minimum.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"
TRANCHE = 100_000_000          # $100 in quote units (USDC, 6 decimals)
MAX_LOTS = 10
HIGH_BARS = 30
DIPS_BPS = 25
TAKE_BPS = 65
SPACING = 5
STALE_BARS = 300
MIN_NOTIONAL = 100_000_000     # $100: a sell below this is rejected unless it empties the position
MAX_SLIPPAGE_BPS = 10_000      # accept the next open as it comes; the strategy is priced off fills


class DipGrid:
    def __init__(self):
        self.closes = []        # closes of CBBTC bars seen, in order
        self.bar_idx = 0        # index of the bar being answered (0-based)
        # lots, in fill order: [qty, fill_price, fill_bar, pending_client_id or None]
        self.lots = []
        self.pending_buy = False
        self.last_buy_bar = -10 ** 9
        self.position_qty = 0

    def _apply_fills(self, batch):
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL:
                continue
            cid = fill.get("client_id", "")
            status = fill.get("status")
            if cid.startswith("b"):
                self.pending_buy = False
                if status == "filled":
                    qty = int(fill["qty"])
                    price = int(fill["price"])
                    self.lots.append([qty, price, self.bar_idx, None])
                    self.position_qty += qty
            elif cid.startswith("s"):
                marked = [lot for lot in self.lots if lot[3] == cid]
                for lot in marked:
                    lot[3] = None
                if status == "filled":
                    self.position_qty -= int(fill["qty"])
                    for lot in marked:
                        self.lots.remove(lot)

    def on_batch(self, state, batch):
        # A batch with no CBBTC bar carries no new price: nothing to decide.
        bars = [b for b in batch.get("bars", []) if b.get("symbol") == SYMBOL]
        if not bars:
            return []
        close = int(bars[0]["c"])
        self.closes.append(close)
        self._apply_fills(batch)
        if state.warming_up:
            self.bar_idx += 1
            return []
        orders = self._decide(state, close)
        self.bar_idx += 1
        return orders

    def _decide(self, state, close):
        seq = state.seq
        if self.lots:
            # 1. Sell every free lot that is TAKE_BPS above its fill price.
            sell = []   # (lot, client_id)
            for i, lot in enumerate(self.lots):
                qty, price, _fb, pend = lot
                if pend is not None:
                    continue
                if (close - price) * 10_000 // price >= TAKE_BPS:
                    if qty * close // 10 ** 7 >= MIN_NOTIONAL:
                        sell.append((lot, "s%d_%d" % (seq, i)))
            if sell:
                total = sum(lot[0] for lot, _cid in sell)
                if total <= self.position_qty:
                    orders = []
                    for lot, cid in sell:
                        lot[3] = cid
                        orders.append({"side": "sell", "client_id": cid,
                                       "symbol": SYMBOL, "qty": lot[0],
                                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    return orders
            # 2. Recycle: the oldest free lot has been underwater for
            #    STALE_BARS. One underwater $100 lot is worth under $100, so
            #    the market rejects it alone; sell the two oldest together
            #    as ONE order, whose combined value clears the minimum.
            free = [lot for lot in self.lots if lot[3] is None]
            if len(free) >= 2:
                qty0, price0, fb0, _p0 = free[0]
                qty1 = free[1][0]
                if (self.bar_idx - fb0 >= STALE_BARS and close < price0
                        and (qty0 + qty1) * close // 10 ** 7 >= MIN_NOTIONAL
                        and qty0 + qty1 <= self.position_qty):
                    cid = "s%d_r" % seq
                    free[0][3] = cid
                    free[1][3] = cid
                    return [{"side": "sell", "client_id": cid,
                             "symbol": SYMBOL, "qty": qty0 + qty1,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        # 3. Buy one $100 tranche on a pullback from the 30-bar high.
        if not self.pending_buy and len(self.lots) < MAX_LOTS:
            if self.bar_idx - self.last_buy_bar >= SPACING:
                if len(self.closes) >= HIGH_BARS:
                    high = max(self.closes[-HIGH_BARS:])
                    if (high - close) * 10_000 // high >= DIPS_BPS:
                        if state.cash >= TRANCHE:
                            self.pending_buy = True
                            self.last_buy_bar = self.bar_idx
                            return [{"side": "buy", "client_id": "b%d" % seq,
                                     "symbol": SYMBOL,
                                     "notional_quote_units": TRANCHE,
                                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []


def main():
    bot = DipGrid()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
