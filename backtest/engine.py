"""
Main backtest loop. Wires together:
  - MatchingEngine (the exchange)
  - BackgroundTrader (synthetic noise flow that makes the book move)
  - MarketMaker (the strategy under test)

Logs a full per-tick DataFrame (mid, spread, OFI, best bid/ask, depth,
strategy inventory/PnL) for downstream analytics and plotting.
"""
import pandas as pd

from lob.matching_engine import MatchingEngine
from simulation.order_flow import BackgroundTrader, FlowParams
from strategy.market_maker import MarketMaker, MMParams


def run_backtest(n_ticks: int = 5000,
                  initial_fair_value: float = 100.0,
                  flow_params: FlowParams = FlowParams(),
                  mm_params: MMParams = MMParams(),
                  seed: int = 7) -> tuple[pd.DataFrame, MarketMaker, MatchingEngine]:
    engine = MatchingEngine()
    trader = BackgroundTrader(engine, fair_value=initial_fair_value, params=flow_params)
    trader.seed_book()
    mm = MarketMaker(engine, params=mm_params)

    rows = []
    for _ in range(n_ticks):
        engine.tick()
        trader.step()
        mm.step()

        book = engine.book
        mid = book.mid_price()
        rows.append({
            "t": book.clock,
            "fair_value": trader.fair_value,
            "mid": mid,
            "best_bid": book.best_bid(),
            "best_ask": book.best_ask(),
            "spread": book.spread(),
            "ofi": book.order_flow_imbalance(levels=1, exclude_owner=mm.owner),
            "n_trades_cum": len(book.trades),
            "mm_inventory": mm.inventory,
            "mm_pnl_mtm": mm.history["pnl_mtm"][-1] if mm.history["pnl_mtm"] else 0.0,
        })

    df = pd.DataFrame(rows).dropna(subset=["mid"]).reset_index(drop=True)
    return df, mm, engine
