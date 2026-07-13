"""
Run the full simulation end-to-end and produce:
  - outputs/mid_price_and_book.png
  - outputs/pnl_and_inventory.png
  - outputs/ofi_vs_forward_return.png
  - outputs/spread_distribution.png
  - outputs/report.md   (all the numbers, written out)

Usage:
    python3 scripts/run_backtest.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from backtest.engine import run_backtest
from simulation.order_flow import FlowParams
from strategy.market_maker import MMParams
from analytics.metrics import (
    realized_volatility, spread_stats, ofi_predictive_regression,
    ofi_hit_rate, strategy_performance_summary,
)

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "outputs")
os.makedirs(OUT, exist_ok=True)


def main():
    print("Running backtest...")
    df, mm, engine = run_backtest(
        n_ticks=8000,
        initial_fair_value=100.0,
        flow_params=FlowParams(seed=42),
        mm_params=MMParams(),
    )
    print(f"Simulated {len(df)} ticks, {len(engine.book.trades)} trades executed.")

    # ---------------------------------------------------------------- #
    # Analytics
    # ---------------------------------------------------------------- #
    vol = realized_volatility(df["mid"])
    spr = spread_stats(df["spread"].dropna())
    reg = ofi_predictive_regression(df, horizon=5)
    hit = ofi_hit_rate(df, horizon=5, threshold=0.1)
    perf = strategy_performance_summary(df["mm_pnl_mtm"], df["mm_inventory"])

    # ---------------------------------------------------------------- #
    # Plot 1: mid price vs fair value + best bid/ask band
    # ---------------------------------------------------------------- #
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.plot(df["t"], df["mid"], label="Simulated mid price", color="#1f77b4", linewidth=1)
    ax.plot(df["t"], df["fair_value"], label="Latent fair value", color="#888888",
            linewidth=1, linestyle="--", alpha=0.7)
    ax.fill_between(df["t"], df["best_bid"], df["best_ask"], color="#1f77b4", alpha=0.15,
                     label="Best bid/ask band")
    ax.set_xlabel("Tick")
    ax.set_ylabel("Price")
    ax.set_title("Simulated Order Book: Mid Price vs Latent Fair Value")
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "mid_price_and_book.png"), dpi=150)
    plt.close(fig)

    # ---------------------------------------------------------------- #
    # Plot 2: strategy PnL and inventory over time
    # ---------------------------------------------------------------- #
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 6), sharex=True)
    ax1.plot(df["t"], df["mm_pnl_mtm"], color="#2ca02c")
    ax1.axhline(0, color="black", linewidth=0.6)
    ax1.set_ylabel("Mark-to-market PnL")
    ax1.set_title("Market Maker: PnL and Inventory")
    ax2.plot(df["t"], df["mm_inventory"], color="#d62728")
    ax2.axhline(0, color="black", linewidth=0.6)
    ax2.set_ylabel("Inventory (units)")
    ax2.set_xlabel("Tick")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "pnl_and_inventory.png"), dpi=150)
    plt.close(fig)

    # ---------------------------------------------------------------- #
    # Plot 3: OFI vs forward return scatter + fitted line
    # ---------------------------------------------------------------- #
    horizon = 5
    fwd_ret = df["mid"].shift(-horizon) / df["mid"] - 1.0
    x = df["ofi"].values[:-horizon]
    y = fwd_ret.values[:-horizon]
    mask = ~np.isnan(x) & ~np.isnan(y)
    x, y = x[mask], y[mask]

    fig, ax = plt.subplots(figsize=(7, 6))
    ax.scatter(x, y, s=6, alpha=0.25, color="#1f77b4")
    if not np.isnan(reg["slope"]):
        xs = np.linspace(x.min(), x.max(), 50)
        ax.plot(xs, reg["slope"] * xs + reg["intercept"], color="#d62728", linewidth=2,
                label=f"fit: corr={reg['corr']:.3f}, R²={reg['r_squared']:.3f}")
        ax.legend()
    ax.set_xlabel("Order Flow Imbalance (t)")
    ax.set_ylabel(f"Forward {horizon}-tick mid return")
    ax.set_title("Does Order Flow Imbalance Predict Forward Returns?")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "ofi_vs_forward_return.png"), dpi=150)
    plt.close(fig)

    # ---------------------------------------------------------------- #
    # Plot 4: spread distribution
    # ---------------------------------------------------------------- #
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.hist(df["spread"].dropna(), bins=40, color="#9467bd", edgecolor="white")
    ax.axvline(spr["mean"], color="black", linestyle="--", label=f"mean={spr['mean']:.3f}")
    ax.set_xlabel("Bid-ask spread")
    ax.set_ylabel("Frequency")
    ax.set_title("Spread Distribution")
    ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "spread_distribution.png"), dpi=150)
    plt.close(fig)

    # ---------------------------------------------------------------- #
    # Report
    # ---------------------------------------------------------------- #
    report = f"""# Limit Order Book Simulator — Results

## Simulation
- Ticks simulated: {len(df)}
- Trades executed: {len(engine.book.trades)}
- Final mid price: {df['mid'].iloc[-1]:.2f} (started at 100.00)

## Market Microstructure
- Realized volatility (per-tick log-return std dev): {vol:.5f}
- Spread — mean: {spr['mean']:.4f}, median: {spr['median']:.4f}, p95: {spr['p95']:.4f}

## Signal Research: Order Flow Imbalance -> Forward Returns (horizon = {reg['horizon']} ticks)
- Correlation: {reg['corr']:.4f}
- R²: {reg['r_squared']:.4f}
- Regression slope: {reg['slope']:.6f}, intercept: {reg['intercept']:.6f}, n = {reg['n']}
- Directional hit rate when |OFI| > 0.1: {hit['hit_rate']:.3f} (n_signals = {hit['n_signals']}, of which {hit['n_ties']} were zero-return ties and excluded)

## Market Maker Strategy Performance
- Final mark-to-market PnL: {perf['final_pnl']:.2f}
- Max PnL: {perf['max_pnl']:.2f} | Min PnL: {perf['min_pnl']:.2f}
- Max drawdown: {perf['max_drawdown']:.2f}
- PnL volatility (per-tick): {perf['pnl_volatility']:.4f}
- Sharpe-like ratio (mean/std of PnL changes): {perf['sharpe_like_ratio']:.4f}
- Avg |inventory|: {perf['avg_abs_inventory']:.2f} | Max |inventory|: {perf['max_abs_inventory']:.2f}
"""
    with open(os.path.join(OUT, "report.md"), "w") as f:
        f.write(report)

    print(report)
    print(f"Plots + report written to {OUT}/")


if __name__ == "__main__":
    main()
