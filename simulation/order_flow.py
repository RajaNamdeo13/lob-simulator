"""
Synthetic order flow.

We drive the book with a population of background "noise" traders whose
order arrivals are Poisson and whose limit prices are placed relative to a
latent fair value that itself follows a random walk. This is the standard
way to get a realistic-looking book (mean-reverting spread, occasional
sweeps, natural depth) without needing real exchange tape data.

This is deliberately simple/parametric so it's easy to explain in an
interview: every knob (arrival rates, price placement, size distribution)
is named and justified below.
"""
import random
from dataclasses import dataclass

from lob.matching_engine import MatchingEngine
from lob.order import Side


@dataclass
class FlowParams:
    limit_order_rate: float = 0.55     # P(a background limit order arrives this tick)
    market_order_rate: float = 0.08    # P(a background market order arrives this tick)
    cancel_rate: float = 0.10          # P(a random resting order is cancelled this tick)
    fair_value_vol: float = 0.03       # per-tick std dev of the latent fair-value random walk
    price_placement_scale: float = 0.15  # mean distance of new limit prices from fair value
    min_size: int = 1
    max_size: int = 20
    seed: int | None = 42


class BackgroundTrader:
    """
    Generates one tick of background order flow against a MatchingEngine.
    Keeps its own latent fair-value process, independent of the traded mid,
    so the book has to 'discover' price the way a real market does.
    """
    def __init__(self, engine: MatchingEngine, fair_value: float, params: FlowParams = FlowParams()):
        self.engine = engine
        self.fair_value = fair_value
        self.p = params
        self.rng = random.Random(params.seed)
        self._own_orders: list[int] = []

    def step(self):
        # 1. fair value random walk (the "true" price nobody directly observes)
        self.fair_value += self.rng.gauss(0, self.p.fair_value_vol)
        self.fair_value = max(self.fair_value, 0.5)

        # 2. random cancels of resting background orders (liquidity churn)
        if self._own_orders and self.rng.random() < self.p.cancel_rate:
            oid = self.rng.choice(self._own_orders)
            if self.engine.cancel(oid):
                self._own_orders.remove(oid)
            else:
                self._own_orders.remove(oid)

        # 3. new limit order
        if self.rng.random() < self.p.limit_order_rate:
            side = self.rng.choice([Side.BUY, Side.SELL])
            dist = abs(self.rng.expovariate(1 / self.p.price_placement_scale))
            price = self.fair_value - dist if side is Side.BUY else self.fair_value + dist
            qty = self.rng.randint(self.p.min_size, self.p.max_size)
            order, _ = self.engine.new_limit_order(side, price, qty, owner="background")
            if order.remaining > 0:
                self._own_orders.append(order.order_id)

        # 4. occasional market order (liquidity-taking flow / informed-ish flow)
        if self.rng.random() < self.p.market_order_rate:
            side = self.rng.choice([Side.BUY, Side.SELL])
            qty = self.rng.randint(self.p.min_size, self.p.max_size)
            self.engine.new_market_order(side, qty, owner="background")

    def seed_book(self, levels: int = 10, size: int = 15):
        """Populate an empty book with a few resting levels so it isn't empty at t=0."""
        for i in range(1, levels + 1):
            self.engine.new_limit_order(Side.BUY, self.fair_value - i * 0.05, size, owner="background")
            self.engine.new_limit_order(Side.SELL, self.fair_value + i * 0.05, size, owner="background")
