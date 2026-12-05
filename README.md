# makefun-btc-ledger-20261205

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Hana7799/makefun-btc-ledger-20261205/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Hana7799/makefun-btc-ledger-20261205/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

**LEDGERKEEPER — causal cross-sectional momentum, 3 assets, 9 entry gates,
3 exit rules, drawdown-guarded, fee-aware: built for the unseen final window,
not the dev leaderboard.**

Methodology headline: every parameter chosen on dev + block-bootstrap
resamples with drift variants and half-split checks; no step-index schedule,
no hardcoded timestamps or prices — the dev top bots are DP schedules overfit
to the known window and trade blind in the final.

| Integrity strip | Dev window (288 steps) |
|---|---|
| Score = final × (1 − worst DD) | **1.0302** |
| Final BTC | **1.0506** |
| Worst drawdown | **1.94%** |
| Filled trades | **4** |
| Half-split scores | 0.9894 / 1.0357 |
| Deterministic | yes — no randomness, no network |

Systems: volatility-normalized 8/16/32-candle momentum z · EMA(8/32) trend
confirmation · cross-sectional top-2 ranking · breadth gate (≥2 of 3 up) ·
stale-signal exclusion (>2 steps unseen) · chase cap · per-asset caps
ETH 100 / SOL 90 / RAY 40 · pyramid adds · pending-aware buy sizing ·
2.3% trailing stop · 3.5% equity drawdown guard · 12-step cooldown ·
qualifying-trade fallback · exact integer-pBTC ledger mirror.
Full detail in [STRATEGY.md](STRATEGY.md).

## Run it

```sh
python3 main.py < candles.ndjson
```

---

<sub>Entered on [make.fun](https://make.fun/) — BTC Ledger: Trade 3 Assets, Keep the Most BTC.</sub>
