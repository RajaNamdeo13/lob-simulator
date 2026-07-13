"""
Core order/trade data types for the limit order book engine.
"""
from dataclasses import dataclass, field
from enum import Enum, auto
from itertools import count


class Side(Enum):
    BUY = auto()
    SELL = auto()

    def opposite(self) -> "Side":
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderType(Enum):
    LIMIT = auto()
    MARKET = auto()


class OrderStatus(Enum):
    NEW = auto()
    PARTIALLY_FILLED = auto()
    FILLED = auto()
    CANCELLED = auto()


_id_counter = count(1)


def next_order_id() -> int:
    return next(_id_counter)


@dataclass
class Order:
    """A single resting/incoming order.

    price is None for MARKET orders (they take liquidity at whatever
    price is available). Quantity is always in integer lot units.
    """
    side: Side
    qty: int
    price: float | None
    order_type: OrderType = OrderType.LIMIT
    timestamp: int = 0
    owner: str = "market"          # e.g. "background" or "market_maker"
    order_id: int = field(default_factory=next_order_id)
    status: OrderStatus = OrderStatus.NEW
    filled_qty: int = 0

    @property
    def remaining(self) -> int:
        return self.qty - self.filled_qty

    def __repr__(self) -> str:
        p = f"{self.price:.2f}" if self.price is not None else "MKT"
        return (f"Order(id={self.order_id}, {self.side.name}, "
                f"px={p}, qty={self.remaining}/{self.qty}, "
                f"owner={self.owner}, status={self.status.name})")


@dataclass
class Trade:
    """A single execution resulting from matching two orders."""
    trade_id: int
    price: float
    qty: int
    buy_order_id: int
    sell_order_id: int
    buy_owner: str
    sell_owner: str
    aggressor_side: Side
    timestamp: int

    def __repr__(self) -> str:
        return (f"Trade(px={self.price:.2f}, qty={self.qty}, "
                f"aggr={self.aggressor_side.name}, t={self.timestamp})")
