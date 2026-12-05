#!/usr/bin/env python3
"""LEDGERKEEPER: causal cross-sectional momentum bot for BTC Ledger (btc-ledger/v1).

Reads one JSON candle line per asset (ETH, SOL, RAY quoted in BTC, 15-minute
candles) on stdin and answers exactly one JSON decision per line:
{"action":"hold"} or {"action":"buy"/"sell","pct":N} with whole N in 20..100
(percent of total holdings E). Orders fill at the asset's next candle open
with a 0.3% fee; an order whose asset has no candle at the next step, or one
decided on the last step, does not fill. Score = final BTC x (1 - worst
drawdown), so the strategy is built around drawdown control as much as return.

Design (pure causal, no hardcoded timestamps/prices, deterministic):
- Per-asset signal: volatility-normalized momentum z over 8/16/32-candle
  horizons, EMA(8) vs EMA(32) trend confirmation, asset prior that discounts
  the noisiest asset (RAY) whose short-horizon momentum mean-reverts.
- Cross-sectional gates: only the top-2 ranked assets may be bought, and at
  least 2 of 3 assets must be in an uptrend (breadth), unless the leader's
  signal is overwhelming. An asset unseen for more than 2 steps is excluded
  from ranking and breadth: with candles missing, its close-count horizons
  span more real time than the others', so its z is not comparable. When all
  three trend down versus BTC the bot stays in BTC, which is the winning
  position in a falling-alt window.
- Entry quality gates: z >= 1.05, 16-candle momentum >= 0.5%, 32-candle
  momentum >= 0.8%, and a chase cap (16-candle momentum <= 3%) so spikes are
  not bought at their top. Warmup 24 candles.
- Sizing: strength- and volatility-scaled target weight (ETH cap 100%,
  SOL 90%, RAY 40%), second-ranked asset scaled by 0.45, pyramid adds of up
  to 45% of E when a held position keeps confirming. Minimum order 20% of E
  is respected by construction; every buy (pyramid adds included) is sized
  against the BTC balance net of pending buys, shrinking to the affordable
  whole percent rather than overcommitting and silently failing to fill.
- Exits: trailing stop 2.3% below the position's peak close, trend-break
  exit (z < 0.15 or negative 16-candle momentum with trend off), an equity
  drawdown guard (exit weak positions once equity drawdown exceeds 3.5%),
  minimum hold 8 steps, 12-step cooldown after any trade in an asset.
- Endgame: no new buys after step 278; a weak position (z < 0.2) is sold at
  step 286+, a strong one is held into the forced final sale (same 0.3% fee).
- Prize eligibility: if no trade has filled by step 245, a single qualifying
  20% buy of the strongest asset is placed (with a last-resort repeat before
  step 284), so the entry always has at least one filled trade.
- The bot mirrors the ledger exactly in integer pBTC: it tracks the BTC
  balance, quantities, pending orders and their expiry, so every pct it
  sends is computed against the same total holdings E the grader uses.

Validation: parameters were chosen on the dev window plus block-bootstrap
resamples of joint dev returns (including drifted up/down variants) and
half-split checks, favouring few trades, shallow drawdown and robustness in
the unseen final window over the dev leaderboard's overfit schedule bots.
"""
import json
import math
import statistics
import sys

ASSETS = ["ETH", "SOL", "RAY"]
PRIOR = {"ETH": 1.0, "SOL": 0.92, "RAY": 0.5}
CAP = {"ETH": 1.0, "SOL": 0.9, "RAY": 0.4}
WARMUP = 24
ENTRY_Z = 1.05
ENTRY_MOM16 = 0.005
ENTRY_MOM32 = 0.008
CHASE_CAP = 0.03
EXIT_Z = 0.15
EXIT_MOM = 0.002
TRAIL = 0.023
DD_GUARD = 0.035
MIN_HOLD = 8
COOLDOWN = 12
TOP_N = 2
MIN_BREADTH = 2
STALE_STEPS = 2
BASE_W = 0.6
Z_SCALE = 0.8
SECOND_FRAC = 0.45
VOL_REF = 0.0035
VOL_POW = 0.8
NO_BUY_AFTER = 278
QUALIFY_STEP = 245
END_Z = 0.2
FEE_NUM, FEE_DEN = 9970, 10000
SCALE = 10 ** 12


class LedgerKeeper:
    def __init__(self):
        self.closes = {a: [] for a in ASSETS}
        self.btc = SCALE
        self.qty = {a: 0 for a in ASSETS}
        self.pending = []  # [asset, action, amount, decided_step]
        self.first_t = None
        self.step = 0
        self.last_trade_step = {a: -99 for a in ASSETS}
        self.last_step = {a: -99 for a in ASSETS}
        self.entry_step = {a: -99 for a in ASSETS}
        self.pos_peak = {a: 0.0 for a in ASSETS}
        self.eq_peak = 1.0
        self.cooldown_until = -1
        self.made_trade = False
        self._sigcache = {}

    def equity(self):
        e = self.btc
        for a in ASSETS:
            if self.qty[a] and self.closes[a]:
                e += self.qty[a] * self.closes[a][-1] // SCALE
        return e

    def fill_pending(self, asset, open_px):
        still = []
        for a, act, amt, decided in self.pending:
            if a != asset:
                still.append([a, act, amt, decided])
                continue
            if decided != self.step - 1:
                continue  # no candle at the next step: order does not fill
            if act == "buy":
                q = (amt * FEE_NUM // FEE_DEN) * SCALE // open_px if open_px else 0
                if q > 0 and amt <= self.btc:
                    self.btc -= amt
                    self.qty[a] += q
                    self.made_trade = True
                    self.entry_step[a] = self.step
                    self.pos_peak[a] = float(open_px)
            else:
                q = min(amt, self.qty[a])
                if q > 0 and open_px:
                    self.qty[a] -= q
                    self.btc += (q * open_px // SCALE) * FEE_NUM // FEE_DEN
                    self.made_trade = True
                    if self.qty[a] == 0:
                        self.pos_peak[a] = 0.0
        self.pending = still

    def signal(self, a):
        key = (a, len(self.closes[a]))
        if key not in self._sigcache:
            self._sigcache[key] = self._signal(a)
        return self._sigcache[key]

    def _signal(self, a):
        c = self.closes[a]
        if len(c) < WARMUP:
            return None
        lc = [math.log(x) for x in c[-64:]]

        def ema(span):
            k = 2 / (span + 1)
            e = lc[0]
            for x in lc[1:]:
                e += k * (x - e)
            return e

        e_fast, e_slow = ema(8), ema(32)
        mom = {h: lc[-1] - lc[-1 - h] for h in (8, 16, 32) if len(lc) > h}
        rets = [lc[i] - lc[i - 1] for i in range(max(1, len(lc) - 32), len(lc))]
        vol = statistics.pstdev(rets) if len(rets) > 4 else 0.003
        vol = max(vol, 0.0008)
        z = PRIOR[a] * (
            0.45 * mom.get(16, 0.0) / (vol * 4)
            + 0.35 * mom.get(32, 0.0) / (vol * math.sqrt(32))
            + 0.20 * mom.get(8, 0.0) / (vol * math.sqrt(8))
        )
        return {
            "z": z,
            "trend": lc[-1] > e_slow and e_fast > e_slow,
            "mom16": mom.get(16, 0.0),
            "mom32": mom.get(32, 0.0),
            "vol": vol,
        }

    def _buy(self, asset, pct, equity):
        # Size against BTC net of pending buys: an order that overcommits
        # the balance does not fill at the next open, yet would still set
        # last_trade_step and block a retry for COOLDOWN steps. Shrink to
        # the affordable whole percent; below the 20% minimum, hold.
        pending_spend = sum(amt for _, act, amt, _ in self.pending if act == "buy")
        avail = self.btc - pending_spend
        if equity * pct // 100 > avail:
            pct = int(100 * avail / equity) if equity and avail > 0 else 0
            if pct < 20:
                return {"action": "hold"}
        spend = equity * pct // 100
        self.pending.append([asset, "buy", spend, self.step])
        self.last_trade_step[asset] = self.step
        return {"action": "buy", "pct": pct}

    def decide(self, asset, t, open_px, close_px):
        if self.first_t is None:
            self.first_t = t
        self.step = max(0, round((t - self.first_t) / 900000))
        self.fill_pending(asset, open_px)
        self.closes[asset].append(close_px)
        self.last_step[asset] = self.step
        eq = self.equity() / SCALE
        self.eq_peak = max(self.eq_peak, eq)
        dd = 1 - eq / self.eq_peak if self.eq_peak > 0 else 0.0
        if self.qty[asset]:
            self.pos_peak[asset] = max(self.pos_peak[asset], float(close_px))
        sig = self.signal(asset)
        if sig is None:
            return {"action": "hold"}
        # Ranking/breadth only over fresh signals: an asset missing for
        # more than STALE_STEPS steps has close-count horizons spanning
        # more real time than the others, so its z is not comparable and
        # its stale trend must not count toward breadth.
        sigs = {
            a: self.signal(a) if self.step - self.last_step[a] <= STALE_STEPS else None
            for a in ASSETS
        }
        ranked = sorted((a for a in ASSETS if sigs[a]), key=lambda a: -sigs[a]["z"])
        breadth = sum(1 for a in ASSETS if sigs[a] and sigs[a]["trend"] and sigs[a]["z"] > 0)
        equity = self.equity()
        pos_val = self.qty[asset] * close_px // SCALE if self.qty[asset] else 0
        weight = pos_val / equity if equity else 0.0
        step = self.step

        if self.qty[asset] > 0:
            held = step - self.entry_step[asset]
            trail = 1 - close_px / self.pos_peak[asset] if self.pos_peak[asset] else 0.0
            exit_now = (
                (trail > TRAIL and held >= 2)
                or (not sig["trend"] and sig["mom16"] < -EXIT_MOM and held >= MIN_HOLD)
                or (sig["z"] < EXIT_Z and held >= MIN_HOLD)
                or (dd > DD_GUARD and held >= 2 and sig["z"] < 0.5)
                or (step >= 286 and sig["z"] < END_Z)
            )
            if exit_now:
                pct = max(20, min(100, math.ceil(100 * weight)))
                self.pending.append([asset, "sell", self.qty[asset], step])
                self.last_trade_step[asset] = step
                self.cooldown_until = step + COOLDOWN
                return {"action": "sell", "pct": pct}
            # Pyramid: add while the position keeps confirming. The cash
            # gate and _buy both net out pending buys, so an add cannot
            # overcommit BTC already promised to another asset's order.
            pending_spend = sum(
                amt for _, act, amt, _ in self.pending if act == "buy"
            )
            if (
                step < NO_BUY_AFTER
                and sig["trend"]
                and sig["z"] > ENTRY_Z + 0.25
                and weight < CAP[asset] - 0.15
                and step - self.last_trade_step[asset] >= COOLDOWN
                and self.btc - pending_spend > 0.15 * equity
            ):
                add = min(CAP[asset] - weight, 0.45)
                pct = max(20, min(100, int(round(100 * add))))
                return self._buy(asset, pct, equity)
            return {"action": "hold"}

        if step >= NO_BUY_AFTER:
            if not self.made_trade and not self.pending and step <= 284 and ranked and asset == ranked[0]:
                if equity * 20 // 100 <= self.btc:
                    return self._buy(asset, 20, equity)
            return {"action": "hold"}
        if step < self.cooldown_until or step - self.last_trade_step[asset] < COOLDOWN:
            return {"action": "hold"}

        strong = (
            sig["trend"]
            and sig["z"] >= ENTRY_Z
            and sig["mom16"] >= ENTRY_MOM16
            and sig["mom32"] >= ENTRY_MOM32
            and sig["mom16"] <= CHASE_CAP
        )
        if not strong:
            if (
                not self.made_trade
                and not self.pending
                and step >= QUALIFY_STEP
                and ranked
                and asset == ranked[0]
                and sig["z"] > -0.5
                and equity * 20 // 100 <= self.btc
            ):
                return self._buy(asset, 20, equity)
            return {"action": "hold"}

        rank = ranked.index(asset)
        if rank >= TOP_N:
            return {"action": "hold"}
        if breadth < MIN_BREADTH and sig["z"] < ENTRY_Z + 0.5:
            return {"action": "hold"}
        strength = min(1.0, (sig["z"] - ENTRY_Z) / Z_SCALE + BASE_W)
        target = CAP[asset] * strength
        if rank == 1:
            target *= SECOND_FRAC
        target *= min(1.0, VOL_REF / sig["vol"]) ** VOL_POW
        total_w = sum(
            (self.qty[a] * self.closes[a][-1] // SCALE) / equity
            for a in ASSETS
            if self.qty[a] and self.closes[a]
        )
        target = min(target, max(0.0, 1.0 - total_w))
        if target < 0.18:
            return {"action": "hold"}
        pct = max(20, min(100, int(round(100 * target))))
        # _buy shrinks pct to what BTC net of pending buys affords.
        return self._buy(asset, pct, equity)


def main():
    bot = LedgerKeeper()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            asset = msg["asset"]
            if asset not in ASSETS:
                raise ValueError(asset)
            open_px = int(msg["open"])
            close_px = int(msg["close"])
            if open_px <= 0 or close_px <= 0:
                # Corrupt candle: hold without feeding it to decide(), so
                # the bad price never lands in closes where math.log in
                # _signal would fail on it and poison later signals.
                decision = {"action": "hold"}
            else:
                decision = bot.decide(asset, int(msg["t"]), open_px, close_px)
        except Exception:
            decision = {"action": "hold"}
        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
