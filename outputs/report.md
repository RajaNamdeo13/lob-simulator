# Limit Order Book Simulator — Results

## Simulation
- Ticks simulated: 8000
- Trades executed: 4607
- Final mid price: 96.73 (started at 100.00)

## Market Microstructure
- Realized volatility (per-tick log-return std dev): 0.00105
- Spread — mean: 0.0814, median: 0.0500, p95: 0.1000

## Signal Research: Order Flow Imbalance -> Forward Returns (horizon = 5 ticks)
- Correlation: 0.1961
- R²: 0.0384
- Regression slope: 0.000342, intercept: -0.000058, n = 7995
- Directional hit rate when |OFI| > 0.1: 0.567 (n_signals = 6438, of which 2659 were zero-return ties and excluded)

## Market Maker Strategy Performance
- Final mark-to-market PnL: -902.03
- Max PnL: 0.04 | Min PnL: -902.03
- Max drawdown: 902.07
- PnL volatility (per-tick): 1.0869
- Sharpe-like ratio (mean/std of PnL changes): -0.1037
- Avg |inventory|: 3.45 | Max |inventory|: 28.00
