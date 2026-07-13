"""
A simple symmetric market-making strategy with inventory skew.

Logic each tick:
  1. Cancel existing quotes (naive requote-every-tick; a production version
     would only requote when the touch price moves or the quote is stale).
  2. Compute a target quote around the current mid, widened/narrowed
     slightly by the order-flow-imbalance signal (skew toward the side with
     less resting size, i.e. lean into where the book is thin).
  3. Skew both quotes away from current inventory: if long, lower both
     quotes to encourage selling and discourage further buying (classic
     Avellaneda-Stoikov-style inventory control, simplified to a linear skew).
  4. Submit new bid/ask limit orders sized by a fixed clip size.

Tracks realized + mark-to-market PnL and inventory over time so it can be
plotted and reported on.
"""
from dataclasses import dataclass, field

from lob.matching_engine import MatchingEngine
from lob.order import Side


@dataclass
class MMParams:
    half_spread: float = 0.05          # base half-spread quoted around mid
    inventory_skew_coef: float = 0.01  # price shift per unit of inventory
    imbalance_skew_coef: float = 0.02  # additional shift from OFI signal
    clip_size: int = 10                # size quoted on each side
    max_inventory: int = 200           # hard stop: stop quoting the side that would breach this


class MarketMaker:
    def __init__(self, engine: MatchingEngine, params: MMParams = MMParams(), owner: str = "market_maker"):
        self.engine = engine
        self.p = params
        self.owner = owner
        self.inventory = 0
        self.cash = 0.0
        self.realized_pnl = 0.0
        self._bid_id: int | None = None
        self._ask_id: int | None = None
        self._trade_ptr = 0  # index into engine.book.trades already processed for PnL

        # time series logs (filled in by the backtest loop)
        self.history: dict[str, list] = {
            "t": [], "mid": [], "inventory": [], "cash": [], "pnl_mtm": [],
        }

    def _cancel_quotes(self):
        if self._bid_id is not None:
            self.engine.cancel(self._bid_id)
            self._bid_id = None
        if self._ask_id is not None:
            self.engine.cancel(self._ask_id)
            self._ask_id = None

    def sync_fills(self):
        """
        Scan the book's trade tape from where we last left off. This is the
        piece that matters: a market maker's fills mostly happen PASSIVELY,
        i.e. some other participant (the background trader) hits a quote we
        left resting on a previous tick. Only crediting trades returned by
        our own `new_limit_order()` calls (the aggressive/self-crossing
        case) would silently miss almost all real fills, so we instead scan
        every new trade in the shared tape and pick up anything where we
        were on either side, regardless of who was the aggressor.
        """
        trades = self.engine.book.trades
        for t in trades[self._trade_ptr:]:
            if t.buy_owner == self.owner:
                self.inventory += t.qty
                self.cash -= t.price * t.qty
            if t.sell_owner == self.owner:
                self.inventory -= t.qty
                self.cash += t.price * t.qty
        self._trade_ptr = len(trades)

    def step(self):
        book = self.engine.book
        # pick up any passive fills from background flow that hit our
        # resting quotes since the last tick, BEFORE we cancel/replace them
        self.sync_fills()

        mid = book.mid_price()
        self._cancel_quotes()
        if mid is None:
            return  # book empty this tick, nothing to quote against

        ofi = book.order_flow_imbalance(levels=1, exclude_owner=self.owner)
        # lean quotes toward thinner side: if OFI > 0 (more bid depth), we
        # nudge our own prices up slightly (expect upward pressure), etc.
        skew = (self.p.imbalance_skew_coef * ofi
                - self.p.inventory_skew_coef * self.inventory)

        bid_px = mid - self.p.half_spread + skew
        ask_px = mid + self.p.half_spread + skew

        if self.inventory < self.p.max_inventory:
            order, _ = self.engine.new_limit_order(Side.BUY, bid_px, self.p.clip_size, owner=self.owner)
            self._bid_id = order.order_id if order.remaining > 0 else None
        if self.inventory > -self.p.max_inventory:
            order, _ = self.engine.new_limit_order(Side.SELL, ask_px, self.p.clip_size, owner=self.owner)
            self._ask_id = order.order_id if order.remaining > 0 else None

        # catch any fill that happened immediately on submission (aggressive cross)
        self.sync_fills()

        # mark-to-market PnL: cash + inventory valued at current mid
        mid_now = book.mid_price() or mid
        pnl_mtm = self.cash + self.inventory * mid_now

        self.history["t"].append(book.clock)
        self.history["mid"].append(mid_now)
        self.history["inventory"].append(self.inventory)
        self.history["cash"].append(self.cash)
        self.history["pnl_mtm"].append(pnl_mtm)
