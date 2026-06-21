# BTC Multi-Indicator Signal Engine

Modular BTC analysis tool: aggregates ~22 indicators across 5 families into a single
directional call with confidence %, trend-vs-reversal classification, suggested hold
duration, and market-manipulation flags. Pulls free realtime data from Binance (no API
key needed for market data).

## Quick start (Windows 11 PC)
```bash
pip install requests pandas numpy
cd btc_signal
python run.py            # defaults to BTCUSDT
python run.py ETHUSDT    # any Binance symbol
```

## Files
| file | role |
|------|------|
| `indicators.py` | All indicator math, self-contained (no pandas-ta version lock) |
| `manipulation.py` | Liquidity-hunt / spoof / stop-run / funding-divergence heuristics |
| `engine.py` | Family-weighted scoring, confidence, trend-vs-reversal, duration logic |
| `run.py` | Binance data layer + formatted terminal report |

## Indicator inventory (grouped so redundant signals don't double-count)
- **Trend (5):** EMA stack 20/50/200, MACD, ADX/DI, Supertrend, Ichimoku cloud
- **Momentum (6):** RSI, StochRSI, CCI, Williams %R, ROC, MFI
- **Volatility (3):** Bollinger %b/width, Keltner break, BB/Keltner squeeze
- **Volume (4):** OBV slope, CVD proxy, VWAP, volume-spike
- **Structure (2):** fractal S/R proximity, HH-HL / LH-LL market structure
- **Manipulation (6 heuristics):** wick-hunt, volume z-score outlier, price/volume
  divergence, funding divergence, stop-run reversal (bull/bear trap)

Multi-timeframe: H4 (bias) → H1 (primary/entry) → M15 (timing).

## How confidence is built (and why it's capped at 85%)
Each indicator votes within its family; families are weighted (trend 32%, momentum 22%,
volume 18%, structure 18%, volatility 10%) into a score in [-1, +1]. Confidence then gets
*penalised* for family disagreement, manipulation risk, and weak ADX. It is hard-capped
at 85 — a genuine >85% directional edge on BTC does not exist publicly; claiming it would
be dishonest.

## Trend-follow vs reversal
- **FOLLOW_TREND** when H4 and H1 agree and ADX confirms strength.
- **REVERSAL** when price sits at S/R against the higher-TF trend with a momentum extreme
  or a stop-run/wick flag.
- **NEUTRAL** otherwise — the tool tells you to stay flat.

## Honest limitations — read this
- Backtests flatter; live underperforms (overfitting, regime change, slippage).
- "Manipulation detection" = suspicious-pattern heuristics from public OHLCV, **not** proof.
- CVD here is a candle-body proxy; true CVD needs tick/trade data (Binance aggTrades).
- Confidence is a model score, **not** probability of profit. Always trade with a stop.

## Next steps you can bolt on
1. **Swap to MT5/Exness** — replace `fetch_klines()` with your XAUUSD bot's MT5 pull (same DataFrame shape).
2. **Telegram delivery** — reuse your gold-bot sender; push the report block on each H1 close.
3. **Open interest + long/short ratio** — add Binance futures endpoints for stronger squeeze detection.
4. **React/Tailwind/Vercel dashboard** — serve `full_report()` as JSON from a small FastAPI endpoint.
5. **Per-indicator weight tuning** — backtest hit-rate per regime, then set `WEIGHTS` from data instead of priors.
