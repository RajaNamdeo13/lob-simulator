"""
Limit order book with strict price-time priority.

Design notes (why it's built this way):
- Each price level is an OrderedDict[order_id -> Order]. OrderedDict gives
  O(1) amortized insert-at-end and O(1) delete-by-key, which is exactly what
  FIFO time priority within a price level needs (new orders queue at the
  back, cancels remove from wherever they sit without disturbing order).
- Active price levels are kept in a sorted list (via bisect) per side, since
  `sortedcontainers` isn't available in this environment. For a simulator
  with a bounded number of live price levels (tens to low hundreds) this is
  fast in practice; at HFT-production scale you'd swap this for a proper
  indexed structure (e.g. a fixed-size array indexed by price tick) which is
  what real exchange engines do to get O(1) best-price access.
- A global order_id -> (side, price) index gives O(1) cancel lookup.
"""
import bisect
from collections import OrderedDict
from typing import Optional

from lob.order import Order, Trade, Side, OrderType, OrderStatus, next_order_id


class OrderBook:
    def __init__(self, symbol: str = "SIM"):
        self.symbol = symbol
        # price -> OrderedDict[order_id -> Order]
        self.bids: dict[float, OrderedDict[int, Order]] = {}
        self.asks: dict[float, OrderedDict[int, Order]] = {}
        # sorted price ladders: bid_prices descending, ask_prices ascending
        self._bid_prices: list[float] = []   # kept ascending, read reversed
        self._ask_prices: list[float] = []   # ascending
        self.order_index: dict[int, tuple[Side, float]] = {}
        self.trades: list[Trade] = []
        self._trade_id = 0
        self.clock = 0  # logical timestamp, advanced by the caller

    # ------------------------------------------------------------------ #
    # Book state helpers
    # ------------------------------------------------------------------ #
    def best_bid(self) -> Optional[float]:
        return self._bid_prices[-1] if self._bid_prices else None

    def best_ask(self) -> Optional[float]:
        return self._ask_prices[0] if self._ask_prices else None

    def mid_price(self) -> Optional[float]:
        bb, ba = self.best_bid(), self.best_ask()
        if bb is None or ba is None:
            return None
        return (bb + ba) / 2.0

    def spread(self) -> Optional[float]:
        bb, ba = self.best_bid(), self.best_ask()
        if bb is None or ba is None:
            return None
        return ba - bb

    def depth_at(self, side: Side, price: float, exclude_owner: str | None = None) -> int:
        book = self.bids if side is Side.BUY else self.asks
        level = book.get(price)
        if not level:
            return 0
        if exclude_owner is None:
            return sum(o.remaining for o in level.values())
        return sum(o.remaining for o in level.values() if o.owner != exclude_owner)

    def book_snapshot(self, levels: int = 5, exclude_owner: str | None = None) -> dict:
        """Top-of-book depth snapshot, best price first on each side.

        exclude_owner: if set, strips that owner's resting size out of the
        depth counts. Useful for a strategy that wants to read a "clean"
        market signal without its own quotes contaminating the picture
        (see order_flow_imbalance below for why this matters).
        """
        bid_prices = list(reversed(self._bid_prices[-levels:]))
        ask_prices = self._ask_prices[:levels]
        return {
            "bids": [(p, self.depth_at(Side.BUY, p, exclude_owner)) for p in bid_prices],
            "asks": [(p, self.depth_at(Side.SELL, p, exclude_owner)) for p in ask_prices],
        }

    def order_flow_imbalance(self, levels: int = 1, exclude_owner: str | None = None) -> float:
        """
        Simple order-flow imbalance signal: (bid_depth - ask_depth) /
        (bid_depth + ask_depth) over the top `levels` price levels.
        Ranges [-1, 1]; positive => buy-side pressure.

        exclude_owner matters in practice: a market maker quoting
        symmetric size on both sides is, by construction, a wash in this
        formula and will pull the observed imbalance toward zero -
        diluting exactly the signal the strategy is trying to read. Pass
        the strategy's own owner tag here to measure the imbalance in the
        *rest of the market*, independent of the strategy's own footprint.
        """
        snap = self.book_snapshot(levels=levels, exclude_owner=exclude_owner)
        bid_vol = sum(q for _, q in snap["bids"])
        ask_vol = sum(q for _, q in snap["asks"])
        total = bid_vol + ask_vol
        if total == 0:
            return 0.0
        return (bid_vol - ask_vol) / total

    # ------------------------------------------------------------------ #
    # Internal price-ladder maintenance
    # ------------------------------------------------------------------ #
    def _add_price_level(self, side: Side, price: float):
        ladder = self._bid_prices if side is Side.BUY else self._ask_prices
        idx = bisect.bisect_left(ladder, price)
        if idx >= len(ladder) or ladder[idx] != price:
            ladder.insert(idx, price)

    def _remove_price_level_if_empty(self, side: Side, price: float):
        book = self.bids if side is Side.BUY else self.asks
        if price in book and not book[price]:
            del book[price]
            ladder = self._bid_prices if side is Side.BUY else self._ask_prices
            idx = bisect.bisect_left(ladder, price)
            if idx < len(ladder) and ladder[idx] == price:
                ladder.pop(idx)

    # ------------------------------------------------------------------ #
    # Order entry
    # ------------------------------------------------------------------ #
    def submit(self, order: Order) -> list[Trade]:
        """Submit a new order (limit or market). Returns resulting trades."""
        order.timestamp = self.clock
        if order.order_type is OrderType.MARKET:
            trades = self._match(order)
            # unfilled market order qty is simply cancelled (no resting)
            if order.remaining > 0:
                order.status = OrderStatus.CANCELLED if order.filled_qty == 0 \
                    else OrderStatus.PARTIALLY_FILLED
            return trades

        # LIMIT order: match what crosses, rest the remainder
        trades = self._match(order)
        if order.remaining > 0:
            self._rest(order)
        return trades

    def cancel(self, order_id: int) -> bool:
        if order_id not in self.order_index:
            return False
        side, price = self.order_index[order_id]
        book = self.bids if side is Side.BUY else self.asks
        level = book.get(price)
        if level and order_id in level:
            level[order_id].status = OrderStatus.CANCELLED
            del level[order_id]
            self._remove_price_level_if_empty(side, price)
        del self.order_index[order_id]
        return True

    # ------------------------------------------------------------------ #
    # Matching
    # ------------------------------------------------------------------ #
    def _crosses(self, order: Order, opposite_price: float) -> bool:
        if order.order_type is OrderType.MARKET:
            return True
        if order.side is Side.BUY:
            return order.price >= opposite_price
        return order.price <= opposite_price

    def _match(self, order: Order) -> list[Trade]:
        trades = []
        opp_prices = self._ask_prices if order.side is Side.BUY else self._bid_prices
        opp_book = self.asks if order.side is Side.BUY else self.bids

        while order.remaining > 0 and opp_prices:
            best_opp_price = opp_prices[0] if order.side is Side.BUY else opp_prices[-1]
            if not self._crosses(order, best_opp_price):
                break

            level = opp_book[best_opp_price]
            # walk the FIFO queue at this price level
            for resting_id in list(level.keys()):
                if order.remaining == 0:
                    break
                resting = level[resting_id]
                fill_qty = min(order.remaining, resting.remaining)

                order.filled_qty += fill_qty
                resting.filled_qty += fill_qty

                self._trade_id += 1
                buy_id, sell_id, buy_owner, sell_owner = (
                    (order.order_id, resting.order_id, order.owner, resting.owner)
                    if order.side is Side.BUY else
                    (resting.order_id, order.order_id, resting.owner, order.owner)
                )
                trade = Trade(
                    trade_id=self._trade_id,
                    price=best_opp_price,   # resting order's price -> price improvement for aggressor
                    qty=fill_qty,
                    buy_order_id=buy_id,
                    sell_order_id=sell_id,
                    buy_owner=buy_owner,
                    sell_owner=sell_owner,
                    aggressor_side=order.side,
                    timestamp=self.clock,
                )
                trades.append(trade)
                self.trades.append(trade)

                if resting.remaining == 0:
                    resting.status = OrderStatus.FILLED
                    del level[resting_id]
                    del self.order_index[resting_id]
                else:
                    resting.status = OrderStatus.PARTIALLY_FILLED

            self._remove_price_level_if_empty(
                Side.SELL if order.side is Side.BUY else Side.BUY, best_opp_price
            )
            # refresh local price ladder reference after possible removal
            opp_prices = self._ask_prices if order.side is Side.BUY else self._bid_prices

        order.status = (
            OrderStatus.FILLED if order.remaining == 0 else
            (OrderStatus.PARTIALLY_FILLED if order.filled_qty > 0 else OrderStatus.NEW)
        )
        return trades

    def _rest(self, order: Order):
        book = self.bids if order.side is Side.BUY else self.asks
        book.setdefault(order.price, OrderedDict())[order.order_id] = order
        self._add_price_level(order.side, order.price)
        self.order_index[order.order_id] = (order.side, order.price)
