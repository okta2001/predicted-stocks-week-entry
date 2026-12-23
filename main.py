"""Nuell Week Momentum — gated momentum basket for predicted-stocks-week-01.

Sandbox mode (default, no network, no secrets): copy PREDICTED.json from
the repository root to /output/PREDICTED.json, byte for byte.

Live mode (`python3 main.py --live <phase>`, entrant's own machine):
trade a concentrated, volatility-scaled US equity basket on predicted.gg
paper markets across the five NYSE sessions of the race week
(23, 24, 28, 29, 30 Dec 2026). Scoring is annualized MPPM(gamma=10)
over the five daily splits, so the design buys steady drift with small
daily variance and holds the basket for the whole week instead of
churning daily (each round trip pays spread/fees and adds variance).

Strategy (chosen by split-half backtest, see backtest.py):
  - Universe: 30 liquid large caps across sectors (BRK-B excluded: the
    venue refused it as unknown_symbol in the previous race).
  - Rank by 40-day momentum per unit 20-day volatility, take the top 6
    with momentum above -2%, inverse-volatility weights.
  - Gross exposure 0.90 of equity, gated by the index trend: when SPY
    closes below its 50-day moving average, gross scales by 0.35.
    The gate was the single biggest MPPM improvement in testing and
    stayed positive in both halves at 1bp and 2bp per side.
  - Entry in the premarket with extended-hours limit orders priced a
    few bps through the last close (approximating a previous-close
    entry, which is what the backtest simulates); a topup phase after
    the open fills any remainder with market orders.
  - Guard phases before later sessions are idempotent catch-ups: they
    only buy the shortfall to the current target (e.g. if the gate
    improves midweek or an earlier phase was missed), never sell.
  - Exit flattens everything shortly before the final close so the
    scored equity is realized cash.
  - One venue-rejected symbol is skipped and logged; it never aborts
    the rest of the basket. Volume-cap refusals shrink and retry.
  - Every race order is tagged mf1.<commit8>.<n>.

Environment (live only, never committed):
  CT_API_KEY     predicted.gg agent key
  RACE_COMMIT8   first 8 hex chars of the submitted commit
  SEQ_START      order counter start (persisted by the launcher)
  DRY_RUN=1      print orders instead of sending them
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

UNIVERSE = [
    "SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META",
    "JPM", "XOM", "UNH", "V", "MA", "COST", "HD", "PG", "JNJ",
    "WMT", "AVGO", "NFLX", "AMD", "CRM", "ORCL", "BAC", "CVX",
    "PEP", "ABBV", "MRK", "ACN", "LLY",
]
TOP_N = 6
MOM_WINDOW = 40
MOM_FLOOR = -0.02
GROSS = 0.90
GATE_MA = 50
GATE_FACTOR = 0.35
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def sandbox_copy() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    if not (bot_dir / "PREDICTED.json").exists():
        bot_dir = Path(__file__).resolve().parent
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(bot_dir / "PREDICTED.json", out_dir / "PREDICTED.json")
    except OSError as exc:
        print(f"PREDICTED.json copy failed: {exc}", file=sys.stderr)
        return 1
    return 0


def fetch_json(url: str, headers: dict | None = None,
               payload: dict | None = None, method: str | None = None):
    # curl subprocess: urllib hits IncompleteRead on chunked responses
    # through some egress proxies; curl handles them reliably.
    cmd = ["curl", "-sS", "--max-time", "30", "-w", "\n%{http_code}"]
    for name, value in (headers or {}).items():
        cmd += ["-H", f"{name}: {value}"]
    verb = method or ("GET" if payload is None else "POST")
    if verb != "GET":
        cmd += ["-X", verb]
    if payload is not None:
        cmd += ["-d", json.dumps(payload)]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    body, _, code = out.stdout.rpartition("\n")
    if out.returncode != 0 or not code.strip().isdigit() or int(code) >= 400:
        raise RuntimeError(f"HTTP {code.strip()} {url}: {(body or out.stderr)[:300]}")
    return json.loads(body)


def api(path: str, key: str, payload: dict | None = None,
        method: str | None = None):
    return fetch_json(API + path,
                      {"Authorization": f"Bearer {key}",
                       "Content-Type": "application/json",
                       "Accept": "application/json"},
                      payload=payload, method=method)


def yahoo_closes(symbol: str, rng: str = "6mo") -> list[float]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?range={rng}&interval=1d")
    doc = fetch_json(url, {"User-Agent": "Mozilla/5.0"})
    res = doc["chart"]["result"][0]
    closes = res["indicators"]["quote"][0]["close"]
    return [float(c) for c in closes if c]


def gate_factor() -> float:
    """0.35 when SPY last close is below its 50-day average, else 1.0."""
    try:
        closes = yahoo_closes("SPY")
        ma = sum(closes[-GATE_MA:]) / GATE_MA
        factor = 1.0 if closes[-1] >= ma else GATE_FACTOR
        print(f"gate: SPY {closes[-1]:.2f} vs {GATE_MA}dMA {ma:.2f} "
              f"-> factor {factor}", flush=True)
        return factor
    except Exception as exc:
        print(f"gate check failed ({exc}); using factor {GATE_FACTOR}",
              flush=True)
        return GATE_FACTOR


def score_universe() -> list[tuple[str, float, float]]:
    """(symbol, weight, last_close): top 6 by 40d momentum per 20d vol."""
    rows = []
    for sym in UNIVERSE:
        try:
            closes = yahoo_closes(sym)
        except Exception as exc:
            print(f"skip {sym}: {exc}", file=sys.stderr)
            continue
        if len(closes) < MOM_WINDOW + 2:
            continue
        mom = closes[-1] / closes[-MOM_WINDOW - 1] - 1.0
        rets = [math.log(closes[i] / closes[i - 1])
                for i in range(len(closes) - 20, len(closes))]
        vol = math.sqrt(sum(r * r for r in rets) / len(rets)) or 0.01
        rows.append((sym, mom, vol, closes[-1]))
    rows.sort(key=lambda r: r[1] / r[2], reverse=True)
    picked = [r for r in rows[:TOP_N] if r[1] > MOM_FLOOR]
    inv = {r[0]: 1.0 / r[2] for r in picked}
    total = sum(inv.values()) or 1.0
    return [(r[0], inv[r[0]] / total, r[3]) for r in picked]


class Trader:
    def __init__(self) -> None:
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        self.dry = os.environ.get("DRY_RUN") == "1"
        self.seq = int(os.environ.get("SEQ_START", "0"))

    def order(self, symbol: str, side: str, notional: float | None = None,
              qty: float | None = None, limit: float | None = None) -> dict:
        self.seq += 1
        body: dict = {"client_order_id": f"mf1.{self.commit8}.{self.seq}",
                      "symbol": symbol, "asset_class": "stock",
                      "side": side, "time_in_force": "day"}
        if limit is not None:
            body.update(type="limit", limit_price=f"{limit:.2f}",
                        extended_hours=True)
        else:
            body["type"] = "market"
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        if qty is not None:
            body["qty"] = f"{qty:.6f}"
        print(datetime.now(timezone.utc).isoformat(), body, flush=True)
        if self.dry:
            return {}
        # Venue caps an order at 10% of last-minute volume (volume_cap
        # with max_qty in the refusal): shrink and retry, per symbol.
        for attempt in range(4):
            try:
                resp = api("/v1/orders", self.key, body)
                break
            except RuntimeError as exc:
                m = re.search(r'"max_qty":\s*"?([0-9.]+)', str(exc))
                if "volume_cap" not in str(exc) or not m or attempt == 3:
                    raise
                if "qty" in body:
                    body["qty"] = f"{float(m.group(1)) * 0.9:.6f}"
                elif "notional" in body:
                    body["notional"] = f"{float(body['notional']) / 2:.2f}"
                print("volume cap retry", body, flush=True)
        print(json.dumps(resp)[:500], flush=True)
        return resp

    def equity(self) -> float:
        if self.dry:
            return 100000.0
        return float(api("/v1/account", self.key).get("equity") or 100000)

    def positions(self) -> list[dict]:
        if self.dry:
            return []
        doc = api("/v1/positions", self.key)
        return doc.get("items", doc if isinstance(doc, list) else [])


def live(phase: str) -> int:
    t = Trader()
    if phase == "exit":
        # Two passes: a transient refusal on the first pass gets one
        # retry while the session is still open; positions are re-read
        # so filled sells are not repeated.
        for attempt in range(2):
            remaining = [p for p in t.positions()
                         if abs(float(p.get("qty") or 0)) > 0]
            if not remaining:
                break
            for pos in remaining:
                qty = float(pos.get("qty") or 0)
                try:
                    if qty > 0:
                        t.order(pos["symbol"], "sell", qty=qty)
                    elif qty < 0:
                        t.order(pos["symbol"], "buy", qty=-qty)
                except Exception as exc:
                    print(f"exit attempt {attempt} skip "
                          f"{pos['symbol']}: {exc}", flush=True)
                time.sleep(1)
            time.sleep(5)
        print("SEQ_END", t.seq, flush=True)
        return 0
    equity = t.equity()
    gross = GROSS * gate_factor()
    basket = score_universe()
    print("phase", phase, "basket",
          [(s, round(w, 4), round(c, 2)) for s, w, c in basket],
          "equity", equity, "gross", round(gross, 4), flush=True)
    held = {p["symbol"]: float(p.get("qty") or 0) for p in t.positions()}
    for sym, weight, last_close in basket:
        target = equity * gross * weight
        have = held.get(sym, 0.0) * last_close
        delta = target - have
        if delta < 200:  # already at target (or dust): skip, idempotent
            continue
        try:
            if phase in ("entry", "guard"):
                # Premarket phases: extended-hours limit through the last
                # close (market orders can be refused session_closed
                # before the open; a limit through the close fills at
                # the open auction if not before).
                qty = delta / (last_close * 1.004)
                t.order(sym, "buy", qty=qty, limit=last_close * 1.004)
            else:  # topup at or after the open: market
                t.order(sym, "buy", notional=delta)
        except Exception as exc:  # unknown_symbol etc: skip, keep basket
            print(f"skip {sym}: {exc}", flush=True)
        time.sleep(2)
    print("SEQ_END", t.seq, flush=True)
    return 0


if __name__ == "__main__":
    if "--live" in sys.argv:
        i = sys.argv.index("--live")
        phase = sys.argv[i + 1] if len(sys.argv) > i + 1 else "entry"
        raise SystemExit(live(phase))
    raise SystemExit(sandbox_copy())
