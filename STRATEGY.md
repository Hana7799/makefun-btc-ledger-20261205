# STRATEGY — LEDGERKEEPER

Causal cross-sectional momentum with drawdown guard for BTC Ledger
(ETH/SOL/RAY quoted in BTC, 15-minute candles, 288 steps, 0.3% fee per trade,
orders 20–100% of total holdings filling at the next candle open,
score = final BTC × (1 − worst drawdown)).

## How it decides

Every candle line updates that asset's close history and the bot's exact
integer-pBTC mirror of the ledger (BTC balance, quantities, pending orders
and their one-step expiry), so each `pct` is sized against the same total
holdings E the grader computes.

**Signal (per asset).** Volatility-normalized momentum z blending 8/16/32-candle
log-momentum (weights 0.20/0.45/0.35), scaled by 32-candle realized volatility,
with an asset prior (ETH 1.0, SOL 0.92, RAY 0.5) discounting the noisiest
asset, whose short-horizon momentum mean-reverts in the dev data. Trend
confirmation: close above EMA(32) and EMA(8) above EMA(32).

**Entry gates (all must pass).** Warmup 24 candles; z ≥ 1.05; 16-candle
momentum ≥ +0.5%; 32-candle momentum ≥ +0.8%; chase cap 16-candle momentum
≤ +3% (never buy a spike top); asset ranked top-2 cross-sectionally; breadth
≥ 2 of 3 assets in uptrend unless the leader's z ≥ 1.55. An asset unseen for
more than 2 steps is excluded from ranking and breadth — with candles
missing, its close-count horizons span more real time than the others', so
its z is not comparable and its stale trend must not count toward breadth.
When all three trend down versus BTC, the bot simply stays in BTC — the
winning position in a falling-alt window, and the reason a qualifying-trade
fallback exists (below).

**Sizing.** Strength- and volatility-scaled target weight with per-asset caps
(ETH 100%, SOL 90%, RAY 40%); the second-ranked asset is scaled by 0.45;
pyramid adds up to 45% of E while a held position keeps confirming (z ≥ 1.30).
Every buy — pyramid adds included — is sized against the BTC balance net of
pending buys, shrinking to the affordable whole percent rather than
overcommitting and silently failing to fill (which would still burn the
12-step cooldown); the 20% minimum order is respected by construction.

**Exits.** Trailing stop 2.3% below the position's peak close; trend-break
exit (z < 0.15, or negative 16-candle momentum with trend off); equity
drawdown guard (exit weak positions, z < 0.5, once equity drawdown exceeds
3.5%, because drawdown multiplies the final score); minimum hold 8 steps;
12-step cooldown after any trade in an asset — fee-aware hysteresis against
the 0.3%-each-way churn tax.

**Endgame.** No new buys after step 278. A weak position (z < 0.2) is sold
from step 286; a strong one is held into the forced final sale, which charges
the same 0.3% fee, so there is no fee saving in selling early.

**Prize eligibility.** If no trade has filled by step 245, one qualifying 20%
buy of the strongest asset is placed (last-resort repeat before step 284), so
the entry always has at least one filled trade even in an all-down window.

## Validation (dev window, exact integer simulator)

- Dev (288 steps): score **1.0302**, final BTC **1.0506**, worst drawdown
  **1.94%**, **4 filled trades**.
- Half-split (each half run standalone): first half 0.9894, second half 1.0357.
- Parameters were selected with block-bootstrap resamples of joint dev
  returns (12-step blocks, plus ±drift variants): the chosen set favours few
  trades and shallow drawdown, stays near 0.95–0.98 median in falling-alt
  resamples (mostly in BTC) and captures ≈1.15+ median in rising-alt
  resamples. It deliberately does **not** copy the dev leaderboard's
  step-index DP schedules, which are overfit to the known dev window and
  trade blind in the future final window.
- Deterministic, no network, no randomness, no hardcoded timestamps or prices;
  missing candles per asset are handled (pending orders expire unfilled,
  exactly as the rules state).

## Run it

```sh
python3 main.py < candles.ndjson
```

One JSON decision per input line on stdout, flushed immediately.
