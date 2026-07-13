# Limit Order Book Simulator & Microstructure Research Toolkit

A from-scratch limit order book (LOB) with a price-time-priority matching
engine, a synthetic order-flow generator, a simple inventory-aware market
maker, and a small microstructure research module that asks a concrete
question of the simulated tape: **does order-flow imbalance predict
short-horizon price moves?**

Built as a portfolio project for quant trading internship applications
(this repo was written with AlphaGrep's Quant Trading Intern JD in mind).
The design choices below are made to mirror what that JD actually asks
for, not just to look busy:

| JD bullet | Where it shows up here |
|---|---|
| "Developing, augmenting, and calibrating exchange simulators" | `lob/` — the matching engine itself |
| "Exploring trading ideas by analyzing market data and market microstructure for patterns" | `analytics/metrics.py` — OFI vs. forward-return regression, hit-rate |
| "Creating tools to analyze data for patterns" | `scripts/run_backtest.py` — full pipeline producing plots + report |
| "Contributing to libraries of analytical computations" | `analytics/`, `strategy/market_maker.py` |
| "Designing, implementing, and deploying high-frequency trading algorithms" | `strategy/market_maker.py` — inventory-skewed quoting |
| C++ / Python, Linux | `cpp/order_book.cpp` (C++17 port of the core engine) alongside the Python version |

## Architecture

```
simulation/order_flow.py  →  lob/matching_engine.py  →  lob/order_book.py
   (background "noise"         (order-entry API)          (price-time
    traders, Poisson                                        priority
    arrivals, random-walk                                   matching)
    fair value)
        │                              ▲
        ▼                              │
strategy/market_maker.py  ─────────────┘
   (inventory-aware quoting,
    reads the book, sends orders)
        │
        ▼
backtest/engine.py  →  analytics/metrics.py  →  scripts/run_backtest.py
   (ties it all           (OFI regression,          (plots + report.md)
    together, logs         vol, spread stats,
    a per-tick             strategy PnL)
    DataFrame)
```

## Key design decisions (and why)

- **Price levels as sorted price ladders + `OrderedDict` per level.**
  `OrderedDict` gives O(1) amortized insert-at-back and O(1) delete-by-id,
  which is exactly what FIFO time priority needs. `sortedcontainers`
  wasn't available in the build environment, so price ladders are
  maintained with `bisect` on a plain list instead — fine for a simulator
  with a bounded number of live price levels; a real engine would use a
  fixed-size array indexed by price tick for O(1) best-price access.
- **A `Trade` object records the resting order's price**, not the
  aggressor's — the aggressor gets price improvement when it crosses
  inside its own limit, which is how real exchanges settle a marketable
  limit order.
- **Synthetic order flow is driven by a latent fair-value random walk**
  that the book never directly observes — background traders place limit
  orders at a random distance from it. This produces natural-looking book
  dynamics (mean-reverting spread, occasional sweeps) without needing to
  fabricate a "real" price series.
- **The market maker's own resting quotes are excluded when computing
  the OFI signal it trades on** (`order_flow_imbalance(..., exclude_owner=...)`).
  This was a real bug I hit and fixed during development (see below) — a
  symmetric market maker quoting equal size on both sides is a wash in a
  depth-imbalance formula, and including its own footprint pulls the
  measured signal toward zero. Excluding it measures the imbalance in the
  *rest of the market*, which is the thing actually worth trading on.

## Two bugs worth mentioning explicitly

I'm leaving this section in deliberately — I'd rather show the debugging
than pretend the first version was correct.

1. **The market maker's inventory silently never moved.** The original
   PnL-tracking code only credited fills returned directly by the
   strategy's own `new_limit_order()` calls. But most of a market maker's
   fills are *passive* — a background trader's order later hits a quote
   you left resting on a previous tick — and those fills never flow back
   through that call. Inventory and PnL sat at exactly zero for the whole
   run. Fixed by having the strategy scan the shared trade tape
   (`MarketMaker.sync_fills`) for anything involving its own owner tag,
   regardless of who was the aggressor.
2. **The OFI→forward-return hit rate initially came out at 27%** — a
   strong result, just inverted from what the correlation and regression
   slope both said (positive ~0.20 correlation). Root cause: ~40% of
   5-tick forward returns were *exactly zero* on the discretized price
   grid, and `sign(0) != sign(nonzero OFI)` mechanically counted every
   flat tick as a miss. Fixed by excluding zero-return ties from the
   hit-rate denominator and reporting the excluded count explicitly
   (`analytics/metrics.py:ofi_hit_rate`).

## Results (8,000-tick run, see `outputs/report.md` for the live numbers)

- **4,607 trades** executed over the run.
- **OFI → 5-tick-forward-return**: correlation **0.196**, R² **0.038**,
  directional hit rate **56.7%** (excluding zero-return ties). Weak but
  real and correctly signed — a believable result for a first-cut linear
  signal, not overfit noise.
- **Market maker PnL: -902** over the run, with the fair value drifting
  from 100 → 96.7. This is the expected failure mode of a naively
  symmetric market maker: in a trending market it keeps buying into a
  falling price (inventory accumulates on the wrong side) faster than the
  inventory-skew term can correct for it — classic adverse selection. I
  left this losing rather than hand-tuning it to look good; see "What I'd
  do next" below for the actual fix.

Plots in `outputs/`: `mid_price_and_book.png`, `pnl_and_inventory.png`,
`ofi_vs_forward_return.png`, `spread_distribution.png`.

## What I'd do next (natural extensions)

- Widen quotes with recent realized volatility instead of a fixed
  half-spread, and increase `inventory_skew_coef` — the current strategy
  under-skews relative to how fast inventory can build in a trend.
- Replace the discrete-tick loop with a true event-driven simulation
  (priority queue of timestamped events) — the current tick-stepped
  design is a reasonable simplification but isn't how a real exchange or
  a production backtester is built.
- Feed the engine real tape data (e.g. LOBSTER-format order book files)
  instead of synthetic flow, and re-run the same OFI regression.
- Multi-level OFI (not just top-of-book) and a short lookback EWMA of it,
  which is closer to what's used in practice.

## Running it

```bash
pip install -r requirements.txt
python3 tests/test_order_book.py       # unit tests for the matching engine
python3 scripts/run_backtest.py        # full simulation + plots + report.md

# optional: C++ port of the core engine
cd cpp && g++ -O2 -std=c++17 -o order_book order_book.cpp && ./order_book
```

## Repository layout

```
lob/                  order, order book, matching engine (the exchange)
simulation/           synthetic background order flow
strategy/             inventory-aware market maker
analytics/            microstructure metrics, OFI signal research
backtest/             wires it all together into a per-tick DataFrame
scripts/               run_backtest.py — main entry point
cpp/                   C++17 port of the core matching engine + benchmark
tests/                 unit tests (price-time priority, partials, cancels)
outputs/               generated plots + report.md (from the last run)
```
