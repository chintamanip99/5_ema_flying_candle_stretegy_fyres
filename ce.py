import os
import re
import sys
import csv
import gzip
import json
import time
import datetime
import traceback
import threading
from collections import deque
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from fyers_apiv3.FyersWebsocket import data_ws
from fyers_apiv3 import fyersModel
from flask import Flask, jsonify
from flask_cors import CORS, cross_origin


app = Flask(__name__)
CORS(app)

UPSTOX_SANDBOX = True            # True = Upstox sandbox, False = LIVE Upstox account
# ================= CONFIG =================
# Credentials come from environment variables ONLY (never hardcode them):
#   export FYERS_CLIENT_ID="XXXX-100"
#   export FYERS_ACCESS_TOKEN="..."          (live data feed + history)
#   export UPSTOX_SANDBOX_TOKEN="..."        (sandbox orders)
#   export UPSTOX_ACCESS_TOKEN="..."         (real orders only)
# Windows CMD: set NAME=value      PowerShell: $env:NAME="value"
FYERS_CLIENT_ID = "39TR1K9L0C-200"
FYERS_ACCESS_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhdWQiOlsiZDoxIiwiZDoyIiwieDowIiwieDoxIiwieDoyIl0sImF0X2hhc2giOiJnQUFBQUFCckxLanl5a3d3WVFxTFJYQkFKVFFHTWF5cFBiWW9kTUZlaTRaUm14QktBRHRYSXBmOXhhOGZVempDZGRuOXFhbGdHcEIxckxTd3JCZ3FvM3BXemE0VTVsREFYT0M1NzA4bzVBNmhxT2g0VGk3VHdPND0iLCJkaXNwbGF5X25hbWUiOiIiLCJvbXMiOiJLMSIsImhzbV9rZXkiOiJkYmI0MWVkNzQ3OWU4NjI2OGRiNzEyNDVhZjMzYTIyMzI1Y2NmOTAxMjc1ZWUxNzExMmUzOWJkNyIsImlzRGRwaUVuYWJsZWQiOiJOIiwiaXNNdGZFbmFibGVkIjoiTiIsImZ5X2lkIjoiWUMwMzM4MyIsImFwcFR5cGUiOjIwMCwiZXhwIjoxNzk4MTU4NjAwLCJpYXQiOjE3OTgwODg5NDYsImlzcyI6ImFwaS5meWVycy5pbiIsIm5iZiI6MTc5ODA4ODk0Niwic3ViIjoiYWNjZXNzX3Rva2VuIn0.ajavfipoPn3tSq16KghiWbcXVdx9kgyscZGBA2NB1q8"
UPSTOX_ACCESS_TOKEN = os.environ.get(
    "UPSTOX_SANDBOX_TOKEN" if UPSTOX_SANDBOX else "UPSTOX_ACCESS_TOKEN", "eyJ0eXAiOiJKV1QiLCJrZXlfaWQiOiJza192MS4wIiwiYWxnIjoiSFMyNTYifQ.eyJzdWIiOiIzMjc3NTkiLCJqdGkiOiI2YjIwZDg2OWNjOGUyOTYxY2MzY2I0NDkiLCJpc011bHRpQ2xpZW50IjpmYWxzZSwiaXNQbHVzUGxhbiI6dHJ1ZSwiaWF0IjoxNzk3MzE0NjY1LCJpc3MiOiJ1ZGFwaS1nYXRld2F5LXNlcnZpY2UiLCJleHAiOjE3OTk4Nzc2MDB9.UXzj3tRZEschNLs9GknvUB-oZyqFJj3xNoQTvzDt4qc")



PAPER_TRADING = False            # True = no API call at all; False = send to Upstox

# ---------- Upstox order settings ----------
UPSTOX_ORDER_URL = ("https://api-sandbox.upstox.com/v3/order/place" if UPSTOX_SANDBOX
                    else "https://api-hft.upstox.com/v3/order/place")
# MCX keys must be set by hand (auto-resolve only handles NSE symbols).
UPSTOX_INSTRUMENT_KEY = "MCX_FO|586237"   # must be the same contract as INSTRUMENT_KEY
UPSTOX_INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"

MODE = "PAPER" if PAPER_TRADING else ("SANDBOX" if UPSTOX_SANDBOX else "REAL")

# ---------- THIS script vs the OTHER script (the only lines that differ) ----------
SCRIPT_ID = "CE"                 # name of this script
SCRIPT_PRIORITY = 1              # lower number wins if both break out at the same instant
INSTRUMENT_KEY = "MCX:CRUDEOILM27JAN7600CE"   # Fyers symbol (used for data feed)
FLASK_HOST = "0.0.0.0"           # use "127.0.0.1" if nothing outside this machine needs the API
FLASK_PORT = 5001

PEER_ID = "PE"                   # name of the other script
PEER_URL = "http://127.0.0.1:5002"   # where the other script's API runs
# ----------------------------------------------------------------------------------

PEER_TIMEOUT = 1.0               # seconds to wait for the other script's reply
PEER_CLAIM_WAIT = 2.0            # max seconds to settle a simultaneous-entry tie
PEER_POLL_INTERVAL = 0.1
ALLOW_ENTRY_IF_PEER_DOWN = False # False = SAFE: if the other script can't be reached, do NOT enter

INITIAL_CAPITAL = 100000
CAPITAL_USE_PERCENT = 100        # % of available balance used per trade (100 = use it all)
LOT_SIZE = 10                    # CRUDEOILM: 10 barrels per lot
FREEZE_QTY = 1000                # max barrels per order (100 lots); bigger orders are split
MAX_QTY_PER_ORDER = (FREEZE_QTY // LOT_SIZE) * LOT_SIZE

# Risk:Reward = 2:3, i.e. target = entry + 1.5 x risk (set RISK_PART = 1 for 1:3)
RISK_PART = 2
REWARD_PART = 3
RR_LABEL = f"{RISK_PART}:{REWARD_PART}"

EMA_PERIOD = 5
TIMEFRAME_MINUTES = 5
MIN_CANDLES_FOR_EMA = 20
ALERT_EMA_GAP = 0.50             # alert candle HIGH must be at least this far BELOW EMA5
                                 # (so it visibly does NOT touch the EMA5 line; 0 = just strictly below)
ORDER_TYPE = "MARKET"
PRODUCT_TYPE = "MARGIN"          # "MARGIN" -> Upstox "D" (carry forward / NRML)
                                 # "INTRADAY" -> Upstox "I" (auto square-off by broker)
ENTRY_BUFFER = 0.05              # entry triggers when price >= alert_high + ENTRY_BUFFER
EXIT_RETRY_SECONDS = 3           # wait before retrying a failed exit order
OFFICIAL_CANDLE_RETRIES = 6      # tries to fetch the official closed candle
OFFICIAL_CANDLE_WAIT = 1.0       # seconds between tries

VALID_TIMEFRAMES = (1, 2, 3, 5, 10, 15, 20, 30, 60)

IST = ZoneInfo("Asia/Kolkata")

# ---------- Upstox charges, MCX options (used for Net_PnL in the trade log) ----------
BROKERAGE_PER_ORDER = 20.0       # flat per executed order
CTT_SELL_PCT = 0.05              # sell premium
EXCHANGE_TXN_PCT = 0.0418        # both sides
SEBI_PCT = 0.0001                # both sides
GST_PCT = 18.0                   # on brokerage + exchange + SEBI
STAMP_DUTY_BUY_PCT = 0.003       # buy side

# ---------- Trade log ----------
TRADE_LOG_DIR = "live_trading_results"
TRADE_LOG_FILE = os.path.join(TRADE_LOG_DIR, f"trade_log_{SCRIPT_ID}_{MODE}.csv")
TRADE_LOG_FIELDS = [
    "Trade_ID", "Script", "Mode", "Instrument", "Upstox_Instrument", "Status",
    "Alert_Time", "Alert_High", "Alert_Low",
    "Entry_Time", "Entry_Price", "Qty", "Lots", "Capital_Used",
    "SL_Price", "Target_Price", "Entry_Order_IDs",
    "Exit_Time", "Exit_Price", "Exit_Reason", "Sold_Qty", "Open_Qty", "Exit_Order_IDs",
    "Gross_PnL", "Charges", "Net_PnL", "Bot_Balance", "Updated_At",
]

# ================= STATE =================
completed_candles = deque(maxlen=500)
current_candle = None
alert_candle = None              # valid only for the immediate next candle
position = None
closed_trades = []
trade_log_rows = {}              # rows from this run, keyed by Trade_ID
current_balance = INITIAL_CAPITAL
fyers_ws = None
fyers_auth = None
last_price = None

state_lock = threading.RLock()   # protects position / balance / candles / alert
exiting = False
last_exit_attempt = 0.0

# Coordination with the other script: IDLE / CHECKING / COMMITTED
claim_state = "IDLE"
last_entry_block = None          # why the last entry was skipped
peer_realized_pnl = 0.0          # other script's realized P&L (last value it reported)


def now_ist():
    return datetime.datetime.now(IST).replace(tzinfo=None)


def candle_start(dt):
    """Floor dt to the timeframe, anchored at midnight."""
    base = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    mins = int((dt - base).total_seconds() // 60)
    return base + datetime.timedelta(minutes=(mins // TIMEFRAME_MINUTES) * TIMEFRAME_MINUTES)


# ================= CSV TRADE LOG =================
def fmt_time(value):
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def calculate_charges(buy_value, sell_value, order_count):
    """Upstox charges for MCX commodity options."""
    turnover = buy_value + sell_value
    brokerage = BROKERAGE_PER_ORDER * order_count
    exchange = turnover * EXCHANGE_TXN_PCT / 100
    sebi = turnover * SEBI_PCT / 100
    gst = (brokerage + exchange + sebi) * GST_PCT / 100
    ctt = sell_value * CTT_SELL_PCT / 100
    stamp = buy_value * STAMP_DUTY_BUY_PCT / 100
    return round(brokerage + exchange + sebi + gst + ctt + stamp, 2)


def write_trade_log():
    """Merge this run's rows into the CSV. Never raises, so logging can't stop trading."""
    try:
        os.makedirs(TRADE_LOG_DIR, exist_ok=True)
        rows = {}
        if os.path.exists(TRADE_LOG_FILE):
            with open(TRADE_LOG_FILE, newline="", encoding="utf-8-sig") as f:
                rows = {r["Trade_ID"]: r for r in csv.DictReader(f)}
        rows.update(trade_log_rows)

        temp_file = TRADE_LOG_FILE + ".tmp"
        with open(temp_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=TRADE_LOG_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows.values())
        os.replace(temp_file, TRADE_LOG_FILE)
    except Exception as e:
        print(f"\n⚠️  Trade log not updated: {e} (close the CSV if it is open in Excel)")


def log_trade(t, status, exit_time=None, exit_reason=""):
    """Add or update this trade's row (call while holding state_lock)."""
    sold = t["initial_shares"] - t["shares"]
    row = {
        "Trade_ID": t["trade_id"],
        "Script": SCRIPT_ID,
        "Mode": MODE,
        "Instrument": INSTRUMENT_KEY,
        "Upstox_Instrument": UPSTOX_INSTRUMENT_KEY,
        "Status": status,
        "Alert_Time": fmt_time(t["alert_time"]),
        "Alert_High": t["alert_high"],
        "Alert_Low": t["alert_low"],
        "Entry_Time": fmt_time(t["entry_time"]),
        "Entry_Price": round(t["entry_price"], 2),
        "Qty": t["initial_shares"],
        "Lots": t["initial_shares"] // LOT_SIZE,
        "Capital_Used": round(t["capital_used"], 2),
        "SL_Price": round(t["sl_price"], 2),
        "Target_Price": round(t["target_price"], 2),
        "Entry_Order_IDs": " | ".join(map(str, t["order_ids"])),
        "Exit_Reason": exit_reason,
        "Sold_Qty": sold,
        "Open_Qty": t["shares"],
        "Exit_Order_IDs": " | ".join(map(str, t["exit_order_ids"])),
        "Bot_Balance": round(current_balance, 2),
        "Updated_At": fmt_time(now_ist()),
    }
    if sold:
        charges = calculate_charges(t["entry_price"] * sold, t["exit_value"],
                                    len(t["order_ids"]) + len(t["exit_order_ids"]))
        row.update({
            "Exit_Time": fmt_time(exit_time),
            "Exit_Price": round(t["exit_value"] / sold, 2),   # average if split
            "Gross_PnL": round(t["realized_pnl"], 2),
            "Charges": charges,
            "Net_PnL": round(t["realized_pnl"] - charges, 2),
        })
    trade_log_rows[row["Trade_ID"]] = row
    write_trade_log()


def log_failed_entry(price, sl, target, qty):
    """Record an entry whose order was rejected (alert_candle must still be set)."""
    now = now_ist()
    trade_id = f"{SCRIPT_ID}-{now:%Y%m%d-%H%M%S}"
    trade_log_rows[trade_id] = {
        "Trade_ID": trade_id,
        "Script": SCRIPT_ID,
        "Mode": MODE,
        "Instrument": INSTRUMENT_KEY,
        "Upstox_Instrument": UPSTOX_INSTRUMENT_KEY,
        "Status": "ENTRY_FAILED",
        "Alert_Time": fmt_time(alert_candle["timestamp"]),
        "Alert_High": alert_candle["high"],
        "Alert_Low": alert_candle["low"],
        "Entry_Time": fmt_time(now),
        "Entry_Price": round(price, 2),
        "Qty": qty,
        "Lots": qty // LOT_SIZE,
        "SL_Price": round(sl, 2),
        "Target_Price": round(target, 2),
        "Bot_Balance": round(current_balance, 2),
        "Updated_At": fmt_time(now),
    }
    write_trade_log()


# ================= UPSTOX INSTRUMENT LOOKUP =================
_MONTH_CODES = {**{str(i): i for i in range(1, 10)}, "O": 10, "N": 11, "D": 12}


def resolve_upstox_key(fyers_symbol):
    """Convert a Fyers weekly option symbol like 'NSE:NIFTY26D1526000PE'
    (underlying + YY + month code + DD + strike + CE/PE) into an Upstox instrument_key."""
    m = re.match(r"^NSE:([A-Z]+)(\d{2})([1-9OND])(\d{2})(\d+)(CE|PE)$", fyers_symbol)
    if not m:
        raise ValueError(
            f"Cannot parse {fyers_symbol}; set UPSTOX_INSTRUMENT_KEY manually in the config")
    under, yy, mc, dd, strike, opt = m.groups()
    expiry = datetime.date(2000 + int(yy), _MONTH_CODES[mc], int(dd))

    print(f"🔎 Resolving Upstox instrument for {fyers_symbol} ...")
    resp = requests.get(UPSTOX_INSTRUMENTS_URL, timeout=60)
    resp.raise_for_status()
    data = json.loads(gzip.decompress(resp.content))

    for ins in data:
        if (ins.get("segment") == "NSE_FO"
                and ins.get("underlying_symbol") == under
                and ins.get("instrument_type") == opt
                and float(ins.get("strike_price", -1)) == float(strike)
                and datetime.datetime.fromtimestamp(ins["expiry"] / 1000, IST).date() == expiry):
            return ins["instrument_key"]
    raise ValueError(f"No Upstox instrument found for {fyers_symbol}")


# ================= HISTORY =================
def fetch_history(days_back):
    today = now_ist().date()
    data = {
        "symbol": INSTRUMENT_KEY,
        "resolution": str(TIMEFRAME_MINUTES),
        "date_format": "1",
        "range_from": (today - datetime.timedelta(days=days_back)).strftime("%Y-%m-%d"),
        "range_to": today.strftime("%Y-%m-%d"),
        "cont_flag": "1",
    }
    return fyers_auth.history(data=data)


def parse_candle(row):
    ts, o, h, l, c, v = row[:6]
    t = datetime.datetime.fromtimestamp(ts, IST).replace(tzinfo=None)
    return {"timestamp": t, "open": o, "high": h, "low": l, "close": c, "volume": v}


def load_history():
    """Load closed candles for EMA warm-up and seed the in-progress candle."""
    global current_candle
    if fyers_auth is None:
        print("⚠️  No Fyers auth; EMA will warm up from live candles only.")
        return
    try:
        resp = fetch_history(5)
        if resp.get("s") != "ok":
            print(f"⚠️  History fetch failed: {resp}")
            return
        this_candle = candle_start(now_ist())
        n = 0
        with state_lock:
            for row in resp.get("candles", []):
                c = parse_candle(row)
                if c["timestamp"] < this_candle:
                    completed_candles.append(c)
                    n += 1
                elif c["timestamp"] == this_candle:
                    current_candle = dict(c)
                    current_candle["volume"] = 0
                    print(f"✅ Seeded running candle {c['timestamp'].strftime('%H:%M')} "
                          f"O:{c['open']:.2f} H:{c['high']:.2f} L:{c['low']:.2f} C:{c['close']:.2f}")
        print(f"✅ Loaded {n} historical candles for EMA warm-up")
    except Exception as e:
        print(f"⚠️  History error: {e}")


def fetch_official_candle(ts):
    """Fetch the exchange's official OHLC for the candle starting at ts."""
    if fyers_auth is None:
        return None
    try:
        resp = fetch_history(0)
        if resp.get("s") != "ok":
            return None
        for row in resp.get("candles", []):
            c = parse_candle(row)
            if c["timestamp"] == ts:
                return c
    except Exception as e:
        print(f"\n⚠️  Official candle fetch error: {e}")
    return None


def finalize_candle(done):
    """Background thread after a candle closes: swap the tick-built candle
    for the official one, then check for a bullish alert."""
    official = None
    for _ in range(OFFICIAL_CANDLE_RETRIES):
        official = fetch_official_candle(done["timestamp"])
        if official:
            break
        time.sleep(OFFICIAL_CANDLE_WAIT)

    with state_lock:
        if official:
            replaced = False
            for i in range(len(completed_candles) - 1, -1, -1):
                if completed_candles[i]["timestamp"] == official["timestamp"]:
                    completed_candles[i] = official
                    replaced = True
                    break
            if not replaced:
                completed_candles.append(official)
            use = official
            print(f"\n✅ Official candle {use['timestamp'].strftime('%H:%M')} "
                  f"O:{use['open']:.2f} H:{use['high']:.2f} "
                  f"L:{use['low']:.2f} C:{use['close']:.2f}")
        else:
            use = done
            print("\n⚠️  Official candle unavailable; using tick-built candle.")

        if position is None and alert_candle is None:
            check_pattern_on_candle(use)


# ================= EMA =================
def compute_ema5():
    closes = [c["close"] for c in completed_candles]
    if len(closes) < MIN_CANDLES_FOR_EMA:
        return None
    return pd.Series(closes).ewm(span=EMA_PERIOD, adjust=False).mean().iloc[-1]


# ================= ORDER PLACEMENT (UPSTOX) =================
def place_order(symbol, qty, side, order_type="MARKET", price=0, product_type="MARGIN"):
    """Places an order on Upstox (sandbox or live), or simulates it in paper mode.
    side: 1 = BUY, -1 = SELL. Returns order id or None on failure."""
    side_str = "BUY" if side == 1 else "SELL"

    if PAPER_TRADING:
        print(f"📝 [PAPER] {side_str} {qty} @ ₹{price:.2f}")
        order_id = f"PAPER_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
        print(f"✅ [PAPER] Order ID: {order_id}")
        return order_id

    try:
        if not UPSTOX_ACCESS_TOKEN:
            print(f"❌ [{MODE}] Upstox token not set")
            return None
        if not UPSTOX_INSTRUMENT_KEY:
            print("❌ Upstox instrument key not resolved")
            return None

        # Upstox takes LOTS for commodities, but UNITS for NSE/BSE F&O
        quantity = qty // LOT_SIZE if UPSTOX_INSTRUMENT_KEY.startswith("MCX_") else qty

        order_data = {
            "quantity": quantity,
            "product": "I" if product_type == "INTRADAY" else "D",
            "validity": "DAY",
            "price": price if order_type == "LIMIT" else 0,
            "tag": SCRIPT_ID,
            "instrument_token": UPSTOX_INSTRUMENT_KEY,
            "order_type": "LIMIT" if order_type == "LIMIT" else "MARKET",
            "transaction_type": side_str,
            "disclosed_quantity": 0,
            "trigger_price": 0,
            "is_amo": False,
            "slice": False,     # this script already slices by freeze quantity
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {UPSTOX_ACCESS_TOKEN}",
        }
        print(f"📝 [{MODE}] Placing {side_str} order: {order_data}")
        r = requests.post(UPSTOX_ORDER_URL, json=order_data, headers=headers, timeout=10)
        try:
            resp = r.json()
        except ValueError:
            print(f"❌ [{MODE}] Non-JSON response ({r.status_code}): {r.text[:300]}")
            return None
        print(f"📨 [{MODE}] Upstox response: {resp}")

        if resp.get("status") == "success":
            ids = (resp.get("data") or {}).get("order_ids", [])
            if ids:
                print(f"✅ [{MODE}] Order ID: {ids[0]}")
                return ids[0]

        print(f"❌ [{MODE}] Order failed: {resp}")
        return None
    except Exception as e:
        print(f"❌ place_order exception: {e}")
        traceback.print_exc()
        return None


def split_qty(qty):
    """Split qty into slices, each <= MAX_QTY_PER_ORDER (always lot multiples)."""
    slices = []
    while qty > 0:
        q = min(qty, MAX_QTY_PER_ORDER)
        slices.append(q)
        qty -= q
    return slices


def place_order_sliced(symbol, qty, side, order_type="MARKET", price=0, product_type="MARGIN"):
    """Places qty as one or more orders. Returns (placed_qty, [order_ids])."""
    placed, ids = 0, []
    for q in split_qty(qty):
        oid = place_order(symbol, q, side, order_type, price, product_type)
        if not oid:
            print(f"❌ Slice of {q} failed ({placed}/{qty} placed so far)")
            break
        placed += q
        ids.append(oid)
    return placed, ids


def available_balance():
    """Shared balance: this script's balance + the other script's realized P&L."""
    return current_balance + peer_realized_pnl


# ================= COORDINATION WITH THE OTHER SCRIPT =================
def query_peer():
    """Ask the other script for its status. Returns dict, or None if unreachable."""
    try:
        r = requests.get(f"{PEER_URL}/peer_status", timeout=PEER_TIMEOUT)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"\n   ⚠️  Could not reach {PEER_ID} at {PEER_URL}: {e}")
        return None


def acquire_entry_claim():
    """
    Returns True only if this script may open a position right now.
    Each script sets its OWN flag first, then looks at the other's:
      - other has a position or is COMMITTED -> back off
      - both CHECKING -> lower SCRIPT_PRIORITY wins
      - other IDLE and flat -> go
    """
    global claim_state, last_entry_block, peer_realized_pnl

    claim_state = "CHECKING"
    deadline = time.time() + PEER_CLAIM_WAIT

    while True:
        peer = query_peer()

        if peer is None:
            if ALLOW_ENTRY_IF_PEER_DOWN:
                print(f"   ⚠️  {PEER_ID} unreachable — entering anyway (ALLOW_ENTRY_IF_PEER_DOWN=True)")
                break
            last_entry_block = f"{PEER_ID} unreachable (safe mode)"
            print(f"   🚫 {PEER_ID} unreachable — skipping entry (safe mode)")
            claim_state = "IDLE"
            return False

        try:
            peer_realized_pnl = float(peer.get("realized_pnl", peer_realized_pnl))
        except (TypeError, ValueError):
            pass

        if peer.get("position_taken") or peer.get("claim_state") == "COMMITTED":
            last_entry_block = f"{PEER_ID} already has a position / is entering"
            print(f"   🚫 {PEER_ID} already has a position or is entering — skipping entry")
            claim_state = "IDLE"
            return False

        if peer.get("claim_state") == "CHECKING":
            if SCRIPT_PRIORITY >= peer.get("priority", 0):
                last_entry_block = f"lost simultaneous-entry tie to {PEER_ID}"
                print(f"   🚫 Simultaneous breakout — {PEER_ID} has priority, backing off")
                claim_state = "IDLE"
                return False
            if time.time() >= deadline:
                last_entry_block = f"{PEER_ID} stuck in CHECKING (timeout)"
                print(f"   🚫 {PEER_ID} did not settle in {PEER_CLAIM_WAIT}s — skipping entry")
                claim_state = "IDLE"
                return False
            time.sleep(PEER_POLL_INTERVAL)
            continue

        break   # other script is IDLE and flat

    claim_state = "COMMITTED"
    last_entry_block = None
    return True


def release_entry_claim():
    global claim_state
    claim_state = "IDLE"


# ================= STEP 1: ALERT DETECTION (BULLISH) =================
def check_pattern_on_candle(candle):
    """BULLISH alert on the last completed candle: GREEN, and the candle must NOT
    touch the EMA5 line: its HIGH has to be at least ALERT_EMA_GAP below EMA5.
    SL = this candle's LOW."""
    global alert_candle

    if position is not None:
        return False

    ema5 = compute_ema5()
    if ema5 is None:
        return False

    gap = ema5 - candle["high"]
    touches_ema = candle["high"] >= ema5 or gap < ALERT_EMA_GAP   # touching, crossing, or too close

    if candle["close"] > candle["open"] and touches_ema:
        print(f"\n   ↪ Candle {candle['timestamp'].strftime('%H:%M')} rejected: green but "
              f"touches/too close to EMA5 (EMA5={ema5:.2f}, high={candle['high']:.2f}, "
              f"gap={gap:.2f} < {ALERT_EMA_GAP})")

    if candle["close"] > candle["open"] and not touches_ema:
        alert_candle = {
            "timestamp": candle["timestamp"],
            "open": candle["open"],
            "high": candle["high"],
            "low": candle["low"],
            "close": candle["close"],
            "ema_5": ema5,
        }
        print(f"\n\n🟢 [{SCRIPT_ID}] BULLISH ALERT CANDLE DETECTED")
        print(f"   Time: {candle['timestamp'].strftime('%Y-%m-%d %H:%M')}")
        print(f"   O={candle['open']:.2f} H={candle['high']:.2f} "
              f"L={candle['low']:.2f} C={candle['close']:.2f}")
        print(f"   EMA5={ema5:.2f} (gap to high = {gap:.2f}, required >= {ALERT_EMA_GAP})")
        print(f"   ⏰ Only the NEXT candle may break {candle['high']:.2f} "
              f"(entry on live tick >= {candle['high'] + ENTRY_BUFFER:.2f})")
        print(f"   🛑 SL = alert low {candle['low']:.2f}")
        return True
    return False


def alert_next_candle_ts():
    return alert_candle["timestamp"] + datetime.timedelta(minutes=TIMEFRAME_MINUTES)


# ================= STEP 2: ENTRY (LIVE TICK) =================
def check_entry_on_tick(price, candle_ts):
    global alert_candle, position

    if alert_candle is None or position is not None:
        return

    next_ts = alert_next_candle_ts()
    if candle_ts > next_ts:
        print("\n   ⌛ Alert expired (not the immediate next candle).")
        alert_candle = None
        return
    if candle_ts < next_ts:
        return

    trigger = alert_candle["high"] + ENTRY_BUFFER
    if price < trigger:
        return

    entry = price
    sl = alert_candle["low"]
    risk = entry - sl
    if risk <= 0:
        print("\n⚠️  Invalid risk (<=0); skipping trade.")
        alert_candle = None
        return

    reward = risk * REWARD_PART / RISK_PART
    target = entry + reward

    print(f"\n\n🎯 [{SCRIPT_ID}] BREAKOUT at {entry:.2f} — checking {PEER_ID} before entering...")
    if not acquire_entry_claim():
        print("   ⏭️  Entry skipped; alert discarded.")
        alert_candle = None
        return

    try:
        # Use the whole available balance, in whole lots
        balance = available_balance()
        budget = balance * CAPITAL_USE_PERCENT / 100
        lots = int(budget // (entry * LOT_SIZE))
        if lots < 1:
            print(f"   ⚠️  Insufficient balance: 1 lot needs ₹{entry * LOT_SIZE:,.2f}, "
                  f"budget is ₹{budget:,.2f}. Alert discarded.")
            alert_candle = None
            return

        qty = lots * LOT_SIZE
        capital_used = entry * qty
        n_orders = len(split_qty(qty))

        print(f"   Alert High: {alert_candle['high']:.2f} | Trigger: {trigger:.2f} | "
              f"Entry (live): {entry:.2f}")
        print(f"   SL: {sl:.2f} (risk {risk:.2f}) | Target: {target:.2f} ({RR_LABEL})")
        print(f"   Qty: {qty} ({lots} lots x {LOT_SIZE}) in {n_orders} order(s) | "
              f"Capital: ₹{capital_used:,.2f} of available ₹{balance:,.2f} "
              f"({capital_used / balance * 100:.1f}%)")
        print(f"   Max risk ₹{risk * qty:,.2f} | Max reward ₹{reward * qty:,.2f}")

        placed_qty, order_ids = place_order_sliced(
            INSTRUMENT_KEY, qty, 1, ORDER_TYPE, entry, PRODUCT_TYPE)
        if placed_qty == 0:
            print("❌ Entry order failed. Alert discarded.")
            log_failed_entry(entry, sl, target, qty)
            alert_candle = None
            return
        if placed_qty < qty:
            print(f"⚠️  Only {placed_qty}/{qty} placed — tracking the placed quantity.")
            qty = placed_qty
            capital_used = entry * qty

        entry_time = now_ist()
        position = {
            "trade_id": f"{SCRIPT_ID}-{entry_time:%Y%m%d-%H%M%S}",
            "type": "LONG",
            "entry_price": entry,
            "sl_price": sl,
            "target_price": target,
            "shares": qty,
            "initial_shares": qty,
            "realized_pnl": 0.0,
            "exit_value": 0.0,
            "capital_used": capital_used,
            "entry_time": entry_time,
            "entry_candle_ts": candle_ts,
            "order_id": order_ids[0],
            "order_ids": order_ids,
            "exit_order_ids": [],
            "exit_reason_pending": None,
            "paper_trading": PAPER_TRADING,
            "alert_time": alert_candle["timestamp"],
            "alert_high": alert_candle["high"],
            "alert_low": alert_candle["low"],
            "rr_ratio": RR_LABEL,
            "status": "ACTIVE",
        }
        alert_candle = None
        print("✅ LONG position created.")
        log_trade(position, "OPEN")
    finally:
        release_entry_claim()


# ================= EXIT =================
def close_position(exit_price, reason, now):
    """Sells the whole position. Any unsold remainder stays open and is retried."""
    global position, current_balance

    t = position
    print(f"\n📉 SELL {t['shares']} @ ₹{exit_price:.2f} ({reason})")
    sold, ids = place_order_sliced(
        INSTRUMENT_KEY, t["shares"], -1, ORDER_TYPE, exit_price, PRODUCT_TYPE)

    if sold > 0:
        part_pnl = (exit_price - t["entry_price"]) * sold
        current_balance += part_pnl
        t["realized_pnl"] += part_pnl
        t["exit_value"] += exit_price * sold
        t["shares"] -= sold
        t["exit_order_ids"].extend(ids)

    if t["shares"] > 0:
        t["exit_reason_pending"] = reason
        print(f"❌ Exit incomplete — {t['shares']} still open; retrying. "
              f"If this keeps failing: MANUAL INTERVENTION NEEDED.")
        status = "PARTIAL_EXIT" if t["shares"] < t["initial_shares"] else "EXIT_FAILED"
        log_trade(t, status, now, reason)
        return False

    log_trade(t, "CLOSED", now, reason)

    pnl = t["realized_pnl"]
    t.update({
        "shares": t["initial_shares"],
        "exit_price": exit_price,
        "exit_reason": reason,
        "exit_time": now,
        "PnL": pnl,
        "return_percentage": pnl / t["capital_used"] * 100,
        "exit_order_id": ",".join(map(str, t["exit_order_ids"])),
        "status": "CLOSED",
    })
    closed_trades.append(t)
    position = None

    print(f"📊 TRADE CLOSED: ₹{t['entry_price']:.2f} → ₹{exit_price:.2f} | "
          f"P&L ₹{pnl:+,.2f} ({t['return_percentage']:+.2f}%) | "
          f"Balance ₹{current_balance:,.2f}")
    return True


def check_exit_on_tick(price):
    global exiting, last_exit_attempt

    with state_lock:
        if position is None or exiting:
            return

        if last_exit_attempt and (time.time() - last_exit_attempt) < EXIT_RETRY_SECONDS:
            return

        t = position
        if t.get("exit_reason_pending"):
            reason = t["exit_reason_pending"]
        elif price >= t["target_price"]:
            reason = f"TARGET_HIT ({RR_LABEL})"
        elif price <= t["sl_price"]:
            reason = "SL_HIT (alert LOW)"
        else:
            return

        exiting = True
        try:
            ok = close_position(price, reason, now_ist())
            last_exit_attempt = 0.0 if ok else time.time()
        finally:
            exiting = False


# ================= WEBSOCKET CALLBACKS =================
def onopen():
    print("✅ WebSocket opened")
    try:
        fyers_ws.subscribe(symbols=[INSTRUMENT_KEY], data_type="SymbolUpdate")
        print("✅ Subscribed")
    except Exception as e:
        print(f"❌ Subscribe error: {e}")


def onmessage(message):
    global current_candle, alert_candle, last_price

    try:
        if isinstance(message, dict):
            if message.get("type") == "sub":
                print("✅ Subscription OK" if message.get("s") == "ok"
                      else f"❌ Subscription failed: {message.get('message')}")
                return

            ltp = message.get("ltp", 0)
            if not ltp:
                return

            price = float(ltp)
            last_price = price
            now = now_ist()
            candle_ts = candle_start(now)

            with state_lock:
                # ---------- NEW CANDLE BOUNDARY ----------
                if current_candle is None or candle_ts != current_candle["timestamp"]:
                    if current_candle is not None:
                        done = {k: current_candle[k] for k in
                                ("timestamp", "open", "high", "low", "close", "volume")}
                        completed_candles.append(done)
                        print(f"\n📊 Candle {done['timestamp'].strftime('%H:%M')} "
                              f"(ticks) O:{done['open']:.2f} H:{done['high']:.2f} "
                              f"L:{done['low']:.2f} C:{done['close']:.2f}")

                        if alert_candle is not None:
                            print("   ⌛ Alert expired (next candle finished without breakout).")
                            alert_candle = None

                        threading.Thread(
                            target=finalize_candle, args=(dict(done),), daemon=True
                        ).start()

                    current_candle = {
                        "timestamp": candle_ts, "open": price, "high": price,
                        "low": price, "close": price, "volume": 0,
                    }
                else:
                    current_candle["high"] = max(current_candle["high"], price)
                    current_candle["low"] = min(current_candle["low"], price)
                    current_candle["close"] = price
                    current_candle["volume"] += 1

                # ---------- TICK-LEVEL ENTRY ----------
                if alert_candle is not None and position is None:
                    check_entry_on_tick(price, candle_ts)

                # ---------- TICK-LEVEL EXIT ----------
                if position is not None:
                    check_exit_on_tick(price)

                # ---------- STATUS ----------
                status = f"[{SCRIPT_ID}] {now.strftime('%H:%M:%S')} Price: {price:.2f}"
                if alert_candle:
                    status += (f" | Alert H:{alert_candle['high']:.2f} "
                               f"L:{alert_candle['low']:.2f}")
                if position:
                    status += (f" | LONG @ {position['entry_price']:.2f} "
                               f"SL {position['sl_price']:.2f} TP {position['target_price']:.2f}")
                status += f" | Bal ₹{current_balance:,.0f} | [{MODE}]"
                sys.stdout.write(f"\r{status}   ")
                sys.stdout.flush()

        elif isinstance(message, str) and "pong" not in message:
            print(f"\n📨 {message}")

    except Exception as e:
        print(f"\n❌ onmessage error: {e}")
        traceback.print_exc()


def onerror(message):
    print(f"\n❌ WS Error: {message}")


def onclose(message):
    print(f"\n🔌 WS Closed: {message}")


# ================= FLASK ENDPOINTS =================
def _position_dict():
    """Serialize the open position (call while holding state_lock)."""
    if position is None:
        return None
    unrealized = None
    if last_price is not None:
        unrealized = (last_price - position["entry_price"]) * position["shares"]
    return {
        "type": position["type"],
        "entry_price": position["entry_price"],
        "sl_price": position["sl_price"],
        "target_price": position["target_price"],
        "shares": position["shares"],
        "lots": position["shares"] // LOT_SIZE,
        "capital_used": position["capital_used"],
        "entry_time": position["entry_time"].strftime("%Y-%m-%d %H:%M:%S"),
        "order_id": position["order_id"],
        "alert_high": position["alert_high"],
        "alert_low": position["alert_low"],
        "rr_ratio": position["rr_ratio"],
        "status": position["status"],
        "unrealized_pnl": unrealized,
    }


def _alert_dict():
    """Serialize the pending alert candle (call while holding state_lock)."""
    if alert_candle is None:
        return None
    next_ts = alert_next_candle_ts()
    trigger = alert_candle["high"] + ENTRY_BUFFER
    return {
        "time": alert_candle["timestamp"].strftime("%Y-%m-%d %H:%M"),
        "open": alert_candle["open"],
        "high": alert_candle["high"],
        "low": alert_candle["low"],
        "close": alert_candle["close"],
        "ema_5": alert_candle["ema_5"],
        "ema_gap": alert_candle["ema_5"] - alert_candle["high"],
        "trigger_price": trigger,
        "sl_price": alert_candle["low"],
        "valid_candle_start": next_ts.strftime("%Y-%m-%d %H:%M"),
        "expires_at": (next_ts + datetime.timedelta(minutes=TIMEFRAME_MINUTES)
                       ).strftime("%Y-%m-%d %H:%M"),
        "distance_to_trigger": (trigger - last_price) if last_price is not None else None,
        "status": ("WAITING_FOR_NEXT_CANDLE"
                   if now_ist() < next_ts else "WATCHING_FOR_BREAKOUT"),
    }


@app.route("/peer_status", methods=["GET"])
@cross_origin()
def peer_status():
    """Used by the OTHER script. Takes NO lock, so the two can never deadlock."""
    return jsonify({
        "script_id": SCRIPT_ID,
        "priority": SCRIPT_PRIORITY,
        "instrument": INSTRUMENT_KEY,
        "position_taken": position is not None,
        "claim_state": claim_state,
        "realized_pnl": current_balance - INITIAL_CAPITAL,
    })


@app.route("/fetch_balance", methods=["GET"])
@cross_origin()
def fetch_balance():
    with state_lock:
        alert = _alert_dict()
        resp = {
            "script_id": SCRIPT_ID,
            "balance": current_balance,
            "mode": MODE,
            "paper_trading": PAPER_TRADING,
            "initial_capital": INITIAL_CAPITAL,
            "pnl": current_balance - INITIAL_CAPITAL,
            "peer_realized_pnl": peer_realized_pnl,
            "available_balance": available_balance(),
            "last_price": last_price,
            "position_taken": position is not None,
            "position": _position_dict(),
            "alert_pending": alert is not None,
            "alert_candle": alert,   # new, clearer name
            "alert": alert,          # kept so existing consumers don't break
        }
    return jsonify(resp)


@app.route("/position_status", methods=["GET"])
@cross_origin()
def position_status():
    """Tells whether a position is currently taken (open) or not."""
    with state_lock:
        taken = position is not None
        resp = {
            "script_id": SCRIPT_ID,
            "position_taken": taken,
            "status": "IN_POSITION" if taken else "NO_POSITION",
            "mode": MODE,
            "paper_trading": PAPER_TRADING,
            "instrument": INSTRUMENT_KEY,
            "upstox_instrument": UPSTOX_INSTRUMENT_KEY,
            "last_price": last_price,
            "alert_pending": alert_candle is not None,
            "alert": _alert_dict(),
            "claim_state": claim_state,
            "last_entry_block": last_entry_block,
            "peer": {"id": PEER_ID, "url": PEER_URL},
            "position": _position_dict(),
            "closed_trades": len(closed_trades),
            "server_time": now_ist().strftime("%Y-%m-%d %H:%M:%S"),
        }
    return jsonify(resp)


def run_flask():
    app.run(host=FLASK_HOST, port=FLASK_PORT, threaded=True, use_reloader=False)


# ================= RESULTS =================
def display_results():
    print("\n" + "=" * 80)
    print(f"📊 RESULTS [{SCRIPT_ID}] — BULLISH ONLY")
    print("=" * 80)
    print(f"Mode: {MODE}")
    print(f"Balance: ₹{current_balance:,.2f}")
    print(f"P&L:     ₹{current_balance - INITIAL_CAPITAL:+,.2f} "
          f"({(current_balance - INITIAL_CAPITAL) / INITIAL_CAPITAL * 100:+.2f}%)")

    for i, t in enumerate(closed_trades, 1):
        print(f"  {i}. entry ₹{t['entry_price']:.2f} exit ₹{t['exit_price']:.2f} "
              f"→ ₹{t['PnL']:+,.2f} ({t['exit_reason']})")

    if position:
        print(f"⚠️  OPEN position still active: entry ₹{position['entry_price']:.2f} "
              f"SL ₹{position['sl_price']:.2f} TP ₹{position['target_price']:.2f}")
        if MODE == "REAL":
            print("⚠️  Close this position manually in your Upstox account!")

    if closed_trades:
        wins = sum(1 for t in closed_trades if t["PnL"] > 0)
        losses = sum(1 for t in closed_trades if t["PnL"] < 0)
        print(f"Trades: {len(closed_trades)} | Wins: {wins} | Losses: {losses} | "
              f"Win rate: {wins / len(closed_trades) * 100:.1f}%")
    save_results()


def save_results():
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = TRADE_LOG_DIR
    os.makedirs(out, exist_ok=True)

    with state_lock:
        write_trade_log()   # retries anything that could not be written earlier
    print(f"💾 Trade log: {TRADE_LOG_FILE}")

    summary = {
        "Script": SCRIPT_ID,
        "Mode": MODE,
        "Broker": "UPSTOX",
        "Strategy": "BULLISH_ONLY_FLYING_CANDLE",
        "Timeframe": f"{TIMEFRAME_MINUTES}m",
        "RR_Ratio": RR_LABEL,
        "Entry_Buffer": ENTRY_BUFFER,
        "Alert_EMA_Gap": ALERT_EMA_GAP,
        "Initial_Capital": INITIAL_CAPITAL,
        "Final_Balance": current_balance,
        "Total_PnL": current_balance - INITIAL_CAPITAL,
        "Closed_Trades": len(closed_trades),
        "Instrument": INSTRUMENT_KEY,
        "Upstox_Instrument": UPSTOX_INSTRUMENT_KEY,
        "Lot_Size": LOT_SIZE,
        "Capital_Use_Percent": CAPITAL_USE_PERCENT,
        "Product_Type": PRODUCT_TYPE,
        "Timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    path = os.path.join(out, f"summary_{SCRIPT_ID}_{MODE}_{ts}.csv")
    pd.DataFrame([summary]).to_csv(path, index=False)
    print(f"💾 Summary saved: {path}")


# ================= START =================
def start_live_trading():
    global fyers_ws, fyers_auth, UPSTOX_INSTRUMENT_KEY

    if not FYERS_ACCESS_TOKEN or not FYERS_CLIENT_ID:
        print("❌ FYERS_CLIENT_ID / FYERS_ACCESS_TOKEN not set (needed for live data).")
        return

    if not PAPER_TRADING and not UPSTOX_ACCESS_TOKEN:
        name = "UPSTOX_SANDBOX_TOKEN" if UPSTOX_SANDBOX else "UPSTOX_ACCESS_TOKEN"
        print(f"❌ {name} not set.")
        return

    if not PAPER_TRADING:
        try:
            if not UPSTOX_INSTRUMENT_KEY:
                UPSTOX_INSTRUMENT_KEY = resolve_upstox_key(INSTRUMENT_KEY)
            print(f"✅ Upstox instrument key: {UPSTOX_INSTRUMENT_KEY}")
        except Exception as e:
            print(f"❌ Could not resolve Upstox instrument: {e}")
            return

    write_trade_log()   # creates the CSV (headers only) if it does not exist
    print(f"📁 Trade log: {os.path.abspath(TRADE_LOG_FILE)}")

    os.makedirs("./logs", exist_ok=True)
    fyers_auth = fyersModel.FyersModel(
        client_id=FYERS_CLIENT_ID, token=FYERS_ACCESS_TOKEN,
        is_async=False, log_path="./logs",
    )

    print("\n" + "=" * 80)
    print(f"📊 FLYING CANDLE STRATEGY [{SCRIPT_ID}] — BULLISH ONLY — {MODE}")
    print("=" * 80)
    print(f"  Timeframe: {TIMEFRAME_MINUTES}-minute candles")
    print(f"  1) Alert : last CLOSED candle GREEN with High at least {ALERT_EMA_GAP} below EMA5 "
          f"(must not touch the EMA5 line)")
    print(f"  2) Entry : LIVE TICK breaks alert High (+{ENTRY_BUFFER}) during the "
          f"IMMEDIATE next candle only")
    print("  3) SL    : alert candle Low")
    print(f"  4) Target: entry + {REWARD_PART / RISK_PART:g} x (entry - SL)  [{RR_LABEL}]")
    print("  5) Exits : checked on EVERY websocket tick")
    print(f"  6) ONE position at a time across scripts: coordinating with {PEER_ID} at {PEER_URL}")
    print("  7) No session/square-off limits - stop with Ctrl+C")
    print(f"  8) Size  : {CAPITAL_USE_PERCENT}% of balance (₹{INITIAL_CAPITAL:,} start) in whole lots "
          f"of {LOT_SIZE}; split at {MAX_QTY_PER_ORDER} qty/order | Product {PRODUCT_TYPE}")
    print("  9) Data feed: Fyers | Orders: Upstox")
    print("=" * 80)

    peer = query_peer()
    if peer:
        print(f"✅ {PEER_ID} reachable (position_taken={peer.get('position_taken')}, "
              f"state={peer.get('claim_state')})")
    else:
        print(f"⚠️  {PEER_ID} not reachable yet. "
              + ("Entries will be skipped until it is running (safe mode)."
                 if not ALLOW_ENTRY_IF_PEER_DOWN else "Entries will proceed without it."))

    load_history()

    try:
        fyers_ws = data_ws.FyersDataSocket(
            access_token=f"{FYERS_CLIENT_ID}:{FYERS_ACCESS_TOKEN}",
            log_path="./logs",
            litemode=False,
            write_to_file=False,
            reconnect=True,
            on_connect=onopen,
            on_close=onclose,
            on_error=onerror,
            on_message=onmessage,
            reconnect_retry=10,
        )
        print("\n🔌 Connecting...")
        fyers_ws.connect()

        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print("\n\n⏹️  Stopped by user")
    except Exception as e:
        print(f"\n❌ WS setup failed: {e}")
        traceback.print_exc()
    finally:
        display_results()
        if fyers_ws:
            try:
                fyers_ws.close_connection()
            except Exception:
                pass


# ================= MAIN =================
if __name__ == "__main__":
    print("=" * 80)
    print(f"🚀 FLYING CANDLE [{SCRIPT_ID}] — BULLISH ONLY — {MODE}")
    print("=" * 80)
    print(f"Balance ₹{INITIAL_CAPITAL:,} ({CAPITAL_USE_PERCENT}% used per trade) | "
          f"Lot {LOT_SIZE} | R:R {RR_LABEL}")
    print(f"Instrument {INSTRUMENT_KEY} | Timeframe {TIMEFRAME_MINUTES}m | Product {PRODUCT_TYPE}")
    print(f"Peer {PEER_ID}: {PEER_URL} | Priority {SCRIPT_PRIORITY}")
    print(f"Alert rule: green candle, HIGH >= {ALERT_EMA_GAP} below EMA5 (no touching)")
    print("=" * 80)

    if TIMEFRAME_MINUTES not in VALID_TIMEFRAMES:
        print(f"❌ TIMEFRAME_MINUTES must be one of {VALID_TIMEFRAMES}")
        sys.exit(1)

    if input("\nStart? (yes/no): ").strip().lower() in ("yes", "y"):
        flask_thread = threading.Thread(target=run_flask, daemon=True)
        flask_thread.start()
        print(f"🌐 Flask running on http://{FLASK_HOST}:{FLASK_PORT}")
        print("   GET /fetch_balance   -> balance, P&L, open position, pending alert")
        print("   GET /position_status -> is a position taken or not")
        print("   GET /peer_status     -> used by the other script")
        start_live_trading()
    else:
        print("Cancelled.")
