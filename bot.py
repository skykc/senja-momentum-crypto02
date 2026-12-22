#!/usr/bin/env python3
"""Senja Momentum — live paper bot for predicted-crypto-race-02.

Objective is not maximum return. The race ranks annualized MPPM at
gamma=10, which punishes variance and drawdown far harder than it
rewards a lucky spike, and only a score above cash par (zero) is paid.
So this bot trades small, only with the trend, and would rather sit in
cash than force a trade:

- Universe: BTC-USD, ETH-USD, SOL-USD (crypto class only).
- Signal: 15-minute Coinbase candles. Long only when the fast EMA is
  above the slow EMA, the trailing four hours are positive, and price
  is pressing the prior range high (a breakout, not a bounce).
- Size: about 6% of equity per position, at most two positions, so a
  full stop-out costs roughly a tenth of a percent of equity. The
  drawdown budget for the whole race is 1.5%; entries halt and open
  positions flatten if equity falls 1.2% below its peak.
- Exits: take profit near +55 bps, hard stop near -180 bps, a trailing
  exit once a trade is up 35 bps, and a six-hour time stop.
- Activity: the hard gate needs at least 10 window fills. The bot aims
  for 10-14 fills total (about five to seven round trips), tags every
  order mf1.<commit8>.<n>, and only relaxes its entry bar late in the
  window if the fill count is still short, with smaller size.
- Clock discipline (all UTC): no new entries in the last two hours
  before the 21:15Z close, everything flattened by 20:30Z, well before
  both the UTC day split and the deadline.

The bot is a one-shot tick: each invocation reads account, positions
and fills, acts at most once per symbol, persists its state, and
exits. A scheduler runs it every few minutes. Every HTTP call has a
timeout and bounded retries; a 429 stops the tick immediately.

Secrets come from the environment only: PREDICTED_API_KEY, or
PREDICTED_SECRET_FILE pointing at a JSON file holding "api_key".
RACE_COMMIT8 carries the first eight hex chars of the submitted
commit. Nothing secret is ever written to the repo or the log.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API_BASE = os.environ.get("PREDICTED_API_URL", "https://predicted.gg")
FEED_BASE = "https://api.exchange.coinbase.com"
SYMBOLS = ["BTC-USD", "ETH-USD", "SOL-USD"]
CLOSE_Z = datetime(2026, 12, 22, 21, 15, tzinfo=timezone.utc)
NO_ENTRY_Z = datetime(2026, 12, 22, 19, 15, tzinfo=timezone.utc)
FLATTEN_Z = datetime(2026, 12, 22, 20, 30, tzinfo=timezone.utc)
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.environ.get("SENJA_STATE", os.path.join(HERE, "senja-state.json"))
LOG_PATH = os.environ.get("SENJA_LOG", os.path.join(HERE, "senja-log.jsonl"))

SIZE_FRAC = 0.06          # notional per position, fraction of equity
FORCED_SIZE_FRAC = 0.04   # smaller when filling the activity gate late
MAX_POSITIONS = 2
TAKE_PROFIT_BPS = 55.0
STOP_BPS = -180.0
TRAIL_ARM_BPS = 35.0
TRAIL_GIVEBACK_BPS = 30.0
MAX_HOLD_SEC = 6 * 3600
COOLDOWN_SEC = 30 * 60
DD_HALT_FRAC = 0.012      # flatten + halt 1.2% below peak equity
TARGET_FILLS = 14
MIN_FILLS = 10


def log(event, **fields):
    row = {"ts": datetime.now(timezone.utc).isoformat(), "event": event}
    row.update(fields)
    line = json.dumps(row)
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def api_key():
    key = os.environ.get("PREDICTED_API_KEY") or os.environ.get("CT_API_KEY")
    if key:
        return key
    path = os.environ.get("PREDICTED_SECRET_FILE")
    if path:
        with open(path) as fh:
            return json.load(fh)["api_key"]
    raise SystemExit("set PREDICTED_API_KEY or PREDICTED_SECRET_FILE")


KEY = None


def http_json(url, method="GET", body=None, auth=False):
    """One JSON call with timeout and bounded retry. 429 is a hard stop."""
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", "senja-momentum/1.0")
        if auth:
            req.add_header("Authorization", "Bearer " + KEY)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = {"raw": raw[:200].decode("utf-8", "replace")}
            if err.code == 429:
                log("rate_limited", url=url)
                raise SystemExit("429 from provider; stopping tick")
            if err.code < 500:
                return err.code, payload
            last = (err.code, payload)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            last = (0, {"error": type(err).__name__})
        time.sleep(2 * (attempt + 1))
    return last


def api(method, path, body=None):
    return http_json(API_BASE + path, method=method, body=body, auth=True)


def load_state():
    try:
        with open(STATE_PATH) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"counter": 0, "peak_equity": 0.0, "trades": {}, "cooldown": {}}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh, indent=2)
    os.replace(tmp, STATE_PATH)


def ema(values, span):
    k = 2.0 / (span + 1.0)
    out = values[0]
    for value in values[1:]:
        out = value * k + out * (1.0 - k)
    return out


def signal(symbol):
    """Trend read from 15-minute candles, oldest first after sorting."""
    status, rows = http_json(
        f"{FEED_BASE}/products/{symbol}/candles?granularity=900")
    if status != 200 or not isinstance(rows, list) or len(rows) < 40:
        return None
    rows = sorted(rows, key=lambda r: r[0])[-64:]
    closes = [float(r[4]) for r in rows]
    highs = [float(r[2]) for r in rows]
    price = closes[-1]
    fast = ema(closes, 12)
    slow = ema(closes, 36)
    ret_4h = price / closes[-17] - 1.0
    prior_high = max(highs[-13:-1])
    score = (fast / slow - 1.0) * 10000.0 + ret_4h * 10000.0
    strict = fast > slow and ret_4h > 0.0012 and price >= prior_high * 0.995
    mild = fast > slow * 0.999 and ret_4h > -0.002
    return {"symbol": symbol, "price": price, "fast": fast, "slow": slow,
            "ret_4h": ret_4h, "score": score, "strict": strict,
            "mild": mild}


def place(state, commit8, side, symbol, qty=None, notional=None, why=""):
    """Send one tagged market order. Counter is saved before sending so
    a crash can never reuse a client_order_id."""
    state["counter"] += 1
    save_state(state)
    tag = f"mf1.{commit8}.{state['counter']}"
    body = {"client_order_id": tag, "symbol": symbol,
            "asset_class": "crypto", "side": side, "type": "market",
            "time_in_force": "day", "extended_hours": False}
    if qty is not None:
        body["qty"] = format(qty, ".8f").rstrip("0").rstrip(".")
    else:
        body["notional"] = format(notional, ".2f")
    status, payload = api("POST", "/v1/orders", body)
    order = payload.get("order", {}) if isinstance(payload, dict) else {}
    log("order", tag=tag, side=side, symbol=symbol, why=why,
        http=status, order_status=order.get("status"),
        order_id=order.get("id"))
    return status, order


def tick():
    global KEY
    KEY = api_key()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if len(commit8) != 8:
        raise SystemExit("RACE_COMMIT8 must be the 8-char submitted commit")
    state = load_state()
    now = datetime.now(timezone.utc)

    status, account = api("GET", "/v1/account")
    if status != 200:
        log("account_failed", http=status)
        return 1
    equity = float(account.get("equity", 0))
    state["peak_equity"] = max(state.get("peak_equity", 0.0), equity)

    status, pos_payload = api("GET", "/v1/positions")
    positions = {}
    if status == 200:
        for item in pos_payload.get("items", []):
            if float(item.get("qty", 0)) != 0:
                positions[item["symbol"]] = item

    status, fill_payload = api("GET", "/v1/fills?limit=100")
    fills = len(fill_payload.get("items", [])) if status == 200 else -1

    signals = {}
    for symbol in SYMBOLS:
        read = signal(symbol)
        if read:
            signals[symbol] = read
    log("tick", equity=equity, fills=fills,
        positions=sorted(positions),
        scores={s: round(r["score"], 1) for s, r in signals.items()})

    dd_halt = equity < state["peak_equity"] * (1.0 - DD_HALT_FRAC)
    flatten = now >= FLATTEN_Z or dd_halt

    # --- exits first -------------------------------------------------
    for symbol, pos in list(positions.items()):
        qty = float(pos["qty"])
        if qty <= 0:
            continue
        avg_cost = float(pos.get("avg_cost") or 0)
        mark = float(pos.get("mark_price") or
                     signals.get(symbol, {}).get("price") or avg_cost)
        pnl_bps = (mark / avg_cost - 1.0) * 10000.0 if avg_cost else 0.0
        trade = state["trades"].setdefault(
            symbol, {"peak_bps": pnl_bps, "opened": now.timestamp()})
        trade["peak_bps"] = max(trade.get("peak_bps", pnl_bps), pnl_bps)
        held = now.timestamp() - trade.get("opened", now.timestamp())
        forced_trade = trade.get("forced", False)
        tp = 30.0 if forced_trade else TAKE_PROFIT_BPS
        stop = -90.0 if forced_trade else STOP_BPS
        max_hold = 2700 if forced_trade else MAX_HOLD_SEC
        reason = None
        if flatten:
            reason = "flatten_dd" if dd_halt else "flatten_clock"
        elif pnl_bps >= tp:
            reason = "take_profit"
        elif pnl_bps <= stop:
            reason = "stop"
        elif (trade["peak_bps"] >= TRAIL_ARM_BPS
              and pnl_bps <= trade["peak_bps"] - TRAIL_GIVEBACK_BPS):
            reason = "trailing"
        elif held >= max_hold:
            reason = "time_stop"
        if reason:
            code, order = place(state, commit8, "sell", symbol,
                                qty=qty, why=reason)
            if code in (200, 202):
                state["trades"].pop(symbol, None)
                state["cooldown"][symbol] = now.timestamp() + COOLDOWN_SEC
                positions.pop(symbol, None)
            log("exit", symbol=symbol, reason=reason,
                pnl_bps=round(pnl_bps, 1))

    # --- entries -----------------------------------------------------
    if flatten or now >= NO_ENTRY_Z or now >= CLOSE_Z:
        save_state(state)
        log("no_entry", flatten=flatten, dd_halt=dd_halt)
        return 0
    if fills >= TARGET_FILLS:
        save_state(state)
        log("fills_target_reached", fills=fills)
        return 0
    # Protect a positive score: once the gate is met and equity is
    # ahead, only a strict breakout before mid-window may add risk.
    protect = fills >= MIN_FILLS and equity > 100150.0
    hours_left = (CLOSE_Z - now).total_seconds() / 3600.0
    late_short = fills < MIN_FILLS and hours_left < 7.0
    very_late_short = fills < MIN_FILLS and hours_left < 4.5

    ranked = sorted(signals.values(), key=lambda r: -r["score"])
    for read in ranked:
        if len(positions) >= MAX_POSITIONS:
            break
        symbol = read["symbol"]
        if symbol in positions:
            continue
        if now.timestamp() < state["cooldown"].get(symbol, 0) \
                and not very_late_short:
            continue
        forced = False
        if read["strict"] and not (protect and hours_left < 9.0):
            pass  # full-conviction trend entry
        elif late_short and read["mild"] and not protect:
            forced = True
        elif very_late_short and symbol == ranked[0]["symbol"]:
            forced = True  # best available tape; gate fill, small size
        else:
            continue
        frac = FORCED_SIZE_FRAC if forced else SIZE_FRAC
        if dd_halt:
            frac = 0.02
        notional = round(equity * frac, 2)
        code, order = place(state, commit8, "buy", symbol,
                            notional=notional,
                            why="forced_fill" if forced else "trend")
        if code in (200, 202):
            state["trades"][symbol] = {
                "peak_bps": 0.0, "opened": now.timestamp(),
                "forced": forced, "entry_price": read["price"]}
            positions[symbol] = {"symbol": symbol}
            fills += 1
        if forced:
            break  # one gate-filling trade at a time
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(tick())
