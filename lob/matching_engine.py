"""
Matching engine: owns the clock and the order book, exposes a small
order-entry API (new/cancel) that mirrors what an exchange gateway looks
like from a trading strategy's point of view.
"""
from lob.order import Order, Side, OrderType
from lob.order_book import OrderBook


class MatchingEngine:
    def __init__(self, symbol: str = "SIM"):
        self.book = OrderBook(symbol)

    def tick(self):
        self.book.clock += 1

    def new_limit_order(self, side: Side, price: float, qty: int, owner: str = "market"):
        order = Order(side=side, qty=qty, price=round(price, 2),
                      order_type=OrderType.LIMIT, owner=owner)
        trades = self.book.submit(order)
        return order, trades

    def new_market_order(self, side: Side, qty: int, owner: str = "market"):
        order = Order(side=side, qty=qty, price=None,
                      order_type=OrderType.MARKET, owner=owner)
        trades = self.book.submit(order)
        return order, trades

    def cancel(self, order_id: int) -> bool:
        return self.book.cancel(order_id)
