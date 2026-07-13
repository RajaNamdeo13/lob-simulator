import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lob.matching_engine import MatchingEngine
from lob.order import Side


def test_resting_limit_orders_no_cross():
    eng = MatchingEngine()
    eng.new_limit_order(Side.BUY, 99.0, 100, owner="a")
    eng.new_limit_order(Side.SELL, 101.0, 100, owner="b")
    assert eng.book.best_bid() == 99.0
    assert eng.book.best_ask() == 101.0
    assert eng.book.spread() == 2.0
    assert eng.book.mid_price() == 100.0
    print("PASS: resting orders, no cross")


def test_price_time_priority():
    eng = MatchingEngine()
    # two resting asks at same price, different times -> first in, first filled
    o1, _ = eng.new_limit_order(Side.SELL, 100.0, 50, owner="first")
    o2, _ = eng.new_limit_order(Side.SELL, 100.0, 50, owner="second")
    # incoming buy market order for 50 should fill 'first' entirely, not 'second'
    _, trades = eng.new_market_order(Side.BUY, 50, owner="taker")
    assert len(trades) == 1
    assert trades[0].sell_owner == "first"
    assert eng.book.depth_at(Side.SELL, 100.0) == 50  # second still resting
    print("PASS: price-time priority (FIFO within level)")


def test_partial_fill_and_walk_the_book():
    eng = MatchingEngine()
    eng.new_limit_order(Side.SELL, 100.0, 30, owner="s1")
    eng.new_limit_order(Side.SELL, 100.5, 30, owner="s2")
    eng.new_limit_order(Side.SELL, 101.0, 30, owner="s3")
    order, trades = eng.new_limit_order(Side.BUY, 101.0, 70, owner="taker")
    # should sweep s1 (30) + s2 (30) + partial s3 (10), resting 0 remaining? no: 70 filled fully
    assert sum(t.qty for t in trades) == 70
    assert order.filled_qty == 70
    assert order.remaining == 0
    assert eng.book.depth_at(Side.SELL, 101.0) == 20  # 30 - 10 left at top
    print("PASS: partial fill sweeping multiple price levels")


def test_cancel_removes_order_and_empty_level():
    eng = MatchingEngine()
    order, _ = eng.new_limit_order(Side.BUY, 99.0, 10, owner="a")
    assert eng.book.best_bid() == 99.0
    ok = eng.cancel(order.order_id)
    assert ok is True
    assert eng.book.best_bid() is None
    assert eng.cancel(order.order_id) is False  # already gone
    print("PASS: cancel removes order and clears empty price level")


def test_market_order_partial_when_book_thin():
    eng = MatchingEngine()
    eng.new_limit_order(Side.SELL, 100.0, 10, owner="s1")
    order, trades = eng.new_market_order(Side.BUY, 50, owner="taker")
    assert order.filled_qty == 10
    assert order.remaining == 40
    assert eng.book.best_ask() is None
    print("PASS: market order fills what's available, rest is cancelled (no resting)")


def test_order_flow_imbalance_signal_range():
    eng = MatchingEngine()
    eng.new_limit_order(Side.BUY, 99.0, 100, owner="a")
    eng.new_limit_order(Side.SELL, 101.0, 10, owner="b")
    ofi = eng.book.order_flow_imbalance(levels=1)
    assert -1.0 <= ofi <= 1.0
    assert ofi > 0  # much more bid depth than ask depth
    print("PASS: order flow imbalance signal in range and directionally correct")


if __name__ == "__main__":
    test_resting_limit_orders_no_cross()
    test_price_time_priority()
    test_partial_fill_and_walk_the_book()
    test_cancel_removes_order_and_empty_level()
    test_market_order_partial_when_book_thin()
    test_order_flow_imbalance_signal_range()
    print("\nALL TESTS PASSED")
