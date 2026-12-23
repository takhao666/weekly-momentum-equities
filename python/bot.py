"""Live US equities paper-trading bot for predicted.gg (stdlib only).

Race: predicted-stocks-week-01, five NYSE sessions
(2026-12-23, 12-24 early close, 12-28, 12-29, 12-30), ranked by
annualized MPPM(gamma=10). Gamma 10 punishes variance hard
(roughly a 5 * sigma^2 drag), so this bot trades for steady,
low-variance compounding rather than raw upside:

* Universe: ten liquid names (index ETFs + mega-cap quality).
* Signal per name from 15-minute bars: EMA(12/48) trend gap blended
  with one-session and five-session momentum, every term divided by
  realized volatility and squashed through tanh into [-1, 1].
* Sizing: long-only weights proportional to positive signal, capped
  per name (12%) and in gross (55%, so at least 45% stays in cash as
  a variance buffer). A volatility target scales gross down when the
  median name is moving fast. The top names always hold a small base
  basket so the >=10 window-fills gate clears even in a flat week.
* Risk brakes: portfolio drawdown past 2.5% from peak halves target
  weights; past 4% flattens everything. Each position carries a
  trailing stop 4% below its tracked peak price.
* Calendar: trades only inside regular NYSE hours (14:30-21:00 UTC,
  18:00 UTC close on 2026-12-24), rebalances at most every 15
  minutes and only on drifts above 1.5% of equity (fill slippage
  makes churn expensive), and flattens before the final close on
  2026-12-30 to lock in the week's PnL.

Every race order is tagged mf1.<commit8>.<n> with a persisted,
monotonic counter, so client_order_id is idempotent across restarts.
The API key comes from the environment only and is never printed.
"""

from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

SYMBOLS = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA",
           "AMZN", "GOOGL", "META", "AVGO", "JPM"]
GROSS_CAP = 0.55
PER_NAME_CAP = 0.12
BASE_BASKET_GROSS = 0.24
BASE_BASKET_NAMES = 4
POLL_SECONDS = 900
REBALANCE_BAND = 0.015          # ignore drifts under 1.5% of equity
MIN_ORDER_USD = 400.0
ORDER_CHUNK_USD = 4000.0
DRAWDOWN_HALVE = 0.025
DRAWDOWN_FLATTEN = 0.04
TRAILING_STOP = 0.04
FLATTEN_AT = datetime(2026, 12, 30, 20, 40, tzinfo=timezone.utc)
EARLY_CLOSE_DATES = {"2026-12-24"}   # 13:00 New York = 18:00 UTC
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def http_json(url, payload=None, headers=None, timeout=30):
    body = None if payload is None else json.dumps(payload).encode()
    req = Request(url, data=body,
                  method="GET" if payload is None else "POST",
                  headers={"Accept": "application/json",
                           "Content-Type": "application/json",
                           "User-Agent": UA, **(headers or {})})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def predicted(path, key, payload=None):
    base = os.environ.get("PREDICTED_API_URL", "https://predicted.gg").rstrip("/")
    return http_json(base + path, payload,
                     {"Authorization": f"Bearer {key}"}, timeout=60)


def fetch_closes(symbol):
    """15-minute closes for the last five sessions, oldest first."""
    doc = http_json(
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{symbol}?range=5d&interval=15m", timeout=20)
    quote = doc["chart"]["result"][0]["indicators"]["quote"][0]
    return [float(c) for c in quote["close"] if c]


def ema(values, span):
    weight = 2.0 / (span + 1)
    level = values[0]
    for value in values[1:]:
        level = value * weight + level * (1 - weight)
    return level


def score_symbol(closes):
    """Volatility-normalized momentum score in [-1, 1] plus daily vol."""
    if len(closes) < 60:
        return 0.0, 0.02
    log_rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    window = log_rets[-130:]                       # ~5 sessions of bars
    mean = sum(window) / len(window)
    variance = sum((r - mean) ** 2 for r in window) / max(1, len(window) - 1)
    daily_vol = max(math.sqrt(variance) * math.sqrt(26), 0.002)
    trend_gap = (ema(closes, 12) - ema(closes, 48)) / closes[-1]
    mom_1d = closes[-1] / closes[-27] - 1.0
    mom_5d = closes[-1] / closes[0] - 1.0
    score = (0.40 * math.tanh(trend_gap / (0.6 * daily_vol))
             + 0.35 * math.tanh(mom_1d / (1.5 * daily_vol))
             + 0.25 * math.tanh(mom_5d / (3.0 * daily_vol)))
    return score, daily_vol


def target_weights(scores, vols):
    """Base basket in the strongest names plus a signal tilt, vol-scaled."""
    ranked = sorted(scores, key=scores.get, reverse=True)
    weights = {s: BASE_BASKET_GROSS / BASE_BASKET_NAMES
               for s in ranked[:BASE_BASKET_NAMES]}
    positive = {s: max(0.0, v) for s, v in scores.items()}
    total = sum(positive.values())
    if total <= 0:
        return weights
    median_vol = sorted(vols.values())[len(vols) // 2]
    vol_scale = min(1.0, 0.030 / median_vol) if median_vol > 0 else 1.0
    tilt = max(0.0, GROSS_CAP * vol_scale - BASE_BASKET_GROSS)
    for symbol, value in positive.items():
        weights[symbol] = min(PER_NAME_CAP,
                              weights.get(symbol, 0.0) + tilt * value / total)
    return weights


def market_open(now):
    """Regular NYSE hours in UTC; the race week is all standard time."""
    if now.weekday() >= 5:
        return False
    close_minute = 18 * 60 if now.date().isoformat() in EARLY_CLOSE_DATES else 21 * 60
    minute = now.hour * 60 + now.minute
    return 14 * 60 + 30 <= minute < close_minute


class WeeklyBot:
    def __init__(self):
        self.key = os.environ["CT_API_KEY"].strip()
        self.commit8 = os.environ["RACE_COMMIT8"].strip().lower()
        if len(self.commit8) != 8 or any(c not in "0123456789abcdef"
                                         for c in self.commit8):
            raise ValueError("RACE_COMMIT8 must be 8 hex characters")
        self.state_path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
        self.state = {"seq": 0, "peak_equity": 0.0, "peaks": {}}
        if self.state_path.exists():
            self.state.update(json.loads(self.state_path.read_text()))
        self.dry_run = os.environ.get("DRY_RUN") == "1"

    def save_state(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.state_path)

    def place(self, symbol, side, notional=None, qty=None):
        self.state["seq"] += 1
        client_id = f"mf1.{self.commit8}.{self.state['seq']}"
        body = {"client_order_id": client_id, "symbol": symbol,
                "asset_class": "stock", "side": side, "type": "market",
                "time_in_force": "gtc"}
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        else:
            body["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".")
        self.save_state()   # persist the counter before sending: no reuse
        if self.dry_run:
            print("DRY", client_id, side, symbol,
                  body.get("notional") or body.get("qty"), flush=True)
            return {"order": {"status": "dry"}}
        last_error = None
        for attempt in range(3):
            try:
                out = predicted("/v1/orders", self.key, body)
                print(client_id, side, symbol,
                      body.get("notional") or body.get("qty"),
                      out.get("order", {}).get("status"), flush=True)
                return out
            except Exception as exc:   # same client id: safe to resend
                last_error = exc
                print(client_id, "retry", attempt, type(exc).__name__,
                      str(exc)[:160], flush=True)
                time.sleep(10 * (attempt + 1))
        raise RuntimeError(f"order {client_id} failed: {last_error}")

    def flatten(self, positions):
        for symbol, item in positions.items():
            qty = abs(float(item.get("qty") or item.get("quantity") or 0))
            if qty > 0:
                self.place(symbol, "sell", qty=qty)
                self.state["peaks"].pop(symbol, None)
        self.save_state()

    def step(self):
        now = datetime.now(timezone.utc)
        account = predicted("/v1/account", self.key)
        equity = float(account.get("equity") or 0)
        if equity <= 0:
            raise RuntimeError("account returned no equity")
        self.state["peak_equity"] = max(self.state["peak_equity"], equity)
        drawdown = 1 - equity / self.state["peak_equity"]
        positions = {str(p["symbol"]): p
                     for p in predicted("/v1/positions", self.key).get("items", [])}
        print(now.isoformat(), "equity", round(equity, 2),
              "drawdown", round(drawdown, 4),
              "positions", sorted(positions), flush=True)

        if now >= FLATTEN_AT:
            if positions and market_open(now):
                self.flatten(positions)
            return True
        if drawdown > DRAWDOWN_FLATTEN and positions and market_open(now):
            print("drawdown brake: flattening", flush=True)
            self.flatten(positions)
            return False
        if not market_open(now):
            print("outside NYSE hours, waiting", flush=True)
            return False

        scores, vols, prices = {}, {}, {}
        for symbol in SYMBOLS:
            try:
                closes = fetch_closes(symbol)
                scores[symbol], vols[symbol] = score_symbol(closes)
                prices[symbol] = closes[-1]
            except Exception as exc:
                print(symbol, "feed error", type(exc).__name__,
                      str(exc)[:120], flush=True)
        if not scores:
            return False
        weights = target_weights(scores, vols)
        if drawdown > DRAWDOWN_HALVE:
            weights = {s: w / 2 for s, w in weights.items()}
        print("scores", {s: round(v, 3) for s, v in scores.items()},
              "weights", {s: round(w, 3) for s, w in weights.items() if w > 0},
              flush=True)

        for symbol in SYMBOLS:
            if symbol not in prices:
                continue
            item = positions.get(symbol, {})
            qty = float(item.get("qty") or item.get("quantity") or 0)
            mark = float(item.get("mark_price")
                         or item.get("current_price") or prices[symbol])
            if qty > 0:
                peak = max(self.state["peaks"].get(symbol, prices[symbol]),
                           prices[symbol])
                self.state["peaks"][symbol] = peak
                if prices[symbol] < peak * (1 - TRAILING_STOP):
                    print(symbol, "trailing stop", flush=True)
                    self.place(symbol, "sell", qty=qty)
                    self.state["peaks"].pop(symbol, None)
                    continue
            delta = equity * weights.get(symbol, 0.0) - qty * mark
            if abs(delta) < max(MIN_ORDER_USD, equity * REBALANCE_BAND):
                continue
            if delta > 0:
                remaining = delta
                while remaining > 1:
                    chunk = min(remaining, ORDER_CHUNK_USD)
                    self.place(symbol, "buy", notional=chunk)
                    remaining -= chunk
                self.state["peaks"].setdefault(symbol, prices[symbol])
            elif qty > 0:
                sell_qty = min(qty, abs(delta) / mark)
                self.place(symbol, "sell", qty=sell_qty)
                if sell_qty >= qty * 0.999:
                    self.state["peaks"].pop(symbol, None)
        self.save_state()
        return False

    def run(self):
        while True:
            try:
                done = self.step()
            except Exception as exc:
                print("step error", type(exc).__name__, str(exc)[:300],
                      flush=True)
                done = False
            if done or os.environ.get("ONCE") == "1":
                return 0
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(WeeklyBot().run())
