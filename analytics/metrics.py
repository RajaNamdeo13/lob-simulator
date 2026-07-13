"""
Microstructure analytics on the simulated tape.

Centerpiece: does order-flow imbalance (OFI) at time t predict the sign/
magnitude of the mid-price return over the next k ticks? This is a
textbook microstructure question and directly mirrors "explore trading
ideas by analyzing market data for patterns" from the JD.
"""
import numpy as np
import pandas as pd


def realized_volatility(mid_prices: pd.Series) -> float:
    """Std dev of log returns of the mid price (per-tick, not annualized —
    this is a simulated tick clock, not wall-clock time)."""
    log_ret = np.log(mid_prices).diff().dropna()
    return float(log_ret.std())


def spread_stats(spreads: pd.Series) -> dict:
    return {
        "mean": float(spreads.mean()),
        "median": float(spreads.median()),
        "p95": float(spreads.quantile(0.95)),
    }


def ofi_predictive_regression(df: pd.DataFrame, horizon: int = 5) -> dict:
    """
    Regress forward mid-price return (over `horizon` ticks) on current OFI.
    df must have columns: 'mid', 'ofi'.
    Returns slope, intercept, correlation, and R^2 — the standard first cut
    at 'is this signal worth anything'.
    """
    fwd_ret = df["mid"].shift(-horizon) / df["mid"] - 1.0
    x = df["ofi"].values[:-horizon]
    y = fwd_ret.values[:-horizon]
    mask = ~np.isnan(x) & ~np.isnan(y)
    x, y = x[mask], y[mask]

    if len(x) < 10 or np.std(x) == 0:
        return {"slope": float("nan"), "intercept": float("nan"),
                "corr": float("nan"), "r_squared": float("nan"), "n": len(x)}

    corr = float(np.corrcoef(x, y)[0, 1])
    slope, intercept = np.polyfit(x, y, 1)
    r_squared = corr ** 2
    return {
        "slope": float(slope),
        "intercept": float(intercept),
        "corr": corr,
        "r_squared": float(r_squared),
        "n": int(len(x)),
        "horizon": horizon,
    }


def ofi_hit_rate(df: pd.DataFrame, horizon: int = 5, threshold: float = 0.05) -> dict:
    """
    Directional hit rate: when |OFI| > threshold, how often does the sign
    of OFI match the sign of the forward return? A simple, interview-ready
    complement to the regression (regression can look weak while the
    directional signal is still usable).

    Ties (forward return exactly 0 - common on a discretized price grid
    when the mid genuinely doesn't move over the horizon) are excluded
    from the denominator rather than counted as misses: sign(0) never
    equals sign(nonzero OFI), so folding ties into "wrong" mechanically
    drags the hit rate down and misrepresents the signal. We report
    n_ties separately so the exclusion is visible, not hidden.
    """
    fwd_ret = df["mid"].shift(-horizon) / df["mid"] - 1.0
    sub = df.assign(fwd_ret=fwd_ret).dropna(subset=["fwd_ret"])
    sub = sub[sub["ofi"].abs() > threshold]
    n_signals = len(sub)
    ties = sub[sub["fwd_ret"] == 0]
    sub = sub[sub["fwd_ret"] != 0]
    if len(sub) == 0:
        return {"hit_rate": float("nan"), "n_signals": n_signals, "n_ties": int(len(ties))}
    hits = np.sign(sub["ofi"]) == np.sign(sub["fwd_ret"])
    return {
        "hit_rate": float(hits.mean()),
        "n_signals": n_signals,
        "n_ties": int(len(ties)),
    }


def strategy_performance_summary(pnl_series: pd.Series, inventory_series: pd.Series) -> dict:
    pnl_ret = pnl_series.diff().dropna()
    sharpe_like = (pnl_ret.mean() / pnl_ret.std()) if pnl_ret.std() > 0 else float("nan")
    return {
        "final_pnl": float(pnl_series.iloc[-1]),
        "max_pnl": float(pnl_series.max()),
        "min_pnl": float(pnl_series.min()),
        "max_drawdown": float((pnl_series.cummax() - pnl_series).max()),
        "pnl_volatility": float(pnl_ret.std()),
        "sharpe_like_ratio": float(sharpe_like),
        "avg_abs_inventory": float(inventory_series.abs().mean()),
        "max_abs_inventory": float(inventory_series.abs().max()),
    }
