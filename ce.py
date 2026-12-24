"""5-minute EMA5 breakout bot (long only). Data and orders: Fyers.

1) Alert : last CLOSED candle is GREEN and its High < EMA5
2) Entry : live price >= alert High + ENTRY_BUFFER, in the IMMEDIATE next candle only
3) SL    : alert candle Low
4) Target: entry + 3 x (entry - SL)          (1:3)
5) Exits : checked on every tick
6) No session / square-off limit, stop with Ctrl+C
7) Fixed quantity (ORDER_QTY)

pip install fyers-apiv3 flask flask-cors pandas
Set FYERS_CLIENT_ID and FYERS_ACCESS_TOKEN as environment variables.
"""
import os, csv, time, threading, datetime, traceback
from zoneinfo import ZoneInfo

import pandas as pd
from fyers_apiv3 import fyersModel
from fyers_apiv3.FyersWebsocket import data_ws
from flask import Flask, jsonify
from flask_cors import CORS

# ================= CONFIG =================
NAME = "CE"
SYMBOL = "MCX:CRUDEOILM27JAN7600CE"
FLASK_PORT = 5001

PAPER_TRADING = True      # True = simulated fills. False = REAL MONEY orders.
ORDER_QTY = 1             # LOTS (Fyers takes commodity quantity in lots)
LOT_SIZE = 10             # barrels per lot, used for P&L only
PRODUCT_TYPE = "MARGIN"   # "MARGIN" (carry forward) or "INTRADAY"

TF = 5                    # minutes
EMA_PERIOD = 5
MIN_CANDLES = 20
ENTRY_BUFFER = 0.05
INITIAL_CAPITAL = 100000  # dashboard only; does not change order size
REWARD = 3                # 1:3

CLIENT_ID = os.environ.get("FYERS_CLIENT_ID", "39TR1K9L0C-200")
TOKEN = os.environ.get("FYERS_ACCESS_TOKEN", "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhdWQiOlsiZDoxIiwiZDoyIiwieDowIiwieDoxIiwieDoyIl0sImF0X2hhc2giOiJnQUFBQUFCckxLanl5a3d3WVFxTFJYQkFKVFFHTWF5cFBiWW9kTUZlaTRaUm14QktBRHRYSXBmOXhhOGZVempDZGRuOXFhbGdHcEIxckxTd3JCZ3FvM3BXemE0VTVsREFYT0M1NzA4bzVBNmhxT2g0VGk3VHdPND0iLCJkaXNwbGF5X25hbWUiOiIiLCJvbXMiOiJLMSIsImhzbV9rZXkiOiJkYmI0MWVkNzQ3OWU4NjI2OGRiNzEyNDVhZjMzYTIyMzI1Y2NmOTAxMjc1ZWUxNzExMmUzOWJkNyIsImlzRGRwaUVuYWJsZWQiOiJOIiwiaXNNdGZFbmFibGVkIjoiTiIsImZ5X2lkIjoiWUMwMzM4MyIsImFwcFR5cGUiOjIwMCwiZXhwIjoxNzk4MTU4NjAwLCJpYXQiOjE3OTgwODg5NDYsImlzcyI6ImFwaS5meWVycy5pbiIsIm5iZiI6MTc5ODA4ODk0Niwic3ViIjoiYWNjZXNzX3Rva2VuIn0.ajavfipoPn3tSq16KghiWbcXVdx9kgyscZGBA2NB1q8")

IST = ZoneInfo("Asia/Kolkata")
STEP = datetime.timedelta(minutes=TF)
MODE = "PAPER" if PAPER_TRADING else "REAL"
LOG_FILE = f"trades_{NAME}_{MODE}.csv"

# ================= STATE =================
lock = threading.RLock()
candles = {}              # start time -> closed candle
current = None            # candle being built from ticks
alert = None
position = None
last_price = None
total_pnl = 0.0
last_order_id = None
halted = False            # set when an order's outcome is unknown
exit_fails = 0
next_exit_try = 0.0
fyers = None
ws = None


def now_ist():
    return datetime.datetime.now(IST).replace(tzinfo=None)


def candle_start(t):
    return t.replace(minute=t.minute - t.minute % TF, second=0, microsecond=0)


def say(msg):
    print(f"\n[{NAME} {now_ist():%H:%M:%S}] {msg}", flush=True)


def log_event(event, price, lots, pnl="", note=""):
    try:
        new = not os.path.exists(LOG_FILE)
        with open(LOG_FILE, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "symbol", "event", "price", "lots", "gross_pnl", "note"])
            w.writerow([f"{now_ist():%Y-%m-%d %H:%M:%S}", SYMBOL, event, price, lots, pnl, note])
    except Exception as e:
        say(f"Log not written: {e}")


# ================= HISTORY =================
def fetch_candles(days):
    today = now_ist().date()
    r = fyers.history(data={
        "symbol": SYMBOL, "resolution": str(TF), "date_format": "1",
        "range_from": str(today - datetime.timedelta(days=days)),
        "range_to": str(today), "cont_flag": "1"})
    if r.get("s") != "ok":
        say(f"History failed: {r}")
        return {}
    out = {}
    for ts, o, h, l, c, *_ in r.get("candles", []):
        t = datetime.datetime.fromtimestamp(ts, IST).replace(tzinfo=None)
        out[t] = {"time": t, "open": o, "high": h, "low": l, "close": c}
    return out


# ================= ORDERS =================
def order_status(order_id):
    r = fyers.orderbook(data={"id": order_id})
    rows = r.get("orderBook") or []
    return rows[0] if rows else None


def send_order(side, lots, price):
    """side 1=BUY, -1=SELL. Returns (filled_lots, average_price)."""
    global halted, last_order_id
    word = "BUY" if side == 1 else "SELL"
    if PAPER_TRADING:
        say(f"[PAPER] {word} {lots} lot(s) @ {price:.2f}")
        last_order_id = f"PAPER-{int(time.time() * 1000)}"
        return lots, price
    order_id = None
    try:
        r = fyers.place_order(data={
            "symbol": SYMBOL, "qty": lots, "type": 2, "side": side,
            "productType": PRODUCT_TYPE, "limitPrice": 0, "stopPrice": 0,
            "validity": "DAY", "disclosedQty": 0, "offlineOrder": False})
        say(f"{word} order response: {r}")
        if r.get("s") == "error":
            return 0, None
        order_id = last_order_id = r["id"]
        # "accepted" is not "filled": confirm with the order book
        for attempt in range(12):
            time.sleep(0.5)
            o = order_status(order_id)
            if o and o["status"] in (1, 2, 5):       # cancelled / filled / rejected
                if o["status"] != 2:
                    say(f"Order not filled: {o.get('message')}")
                return int(o.get("filledQty", 0)), o.get("tradedPrice") or price
            if attempt == 7:
                fyers.cancel_order(data={"id": order_id})
    except Exception as e:
        say(f"Order error: {e}")
    halted = True
    say(f"ORDER STATUS UNKNOWN (id={order_id}). Bot halted: check Fyers and manage it by hand.")
    log_event("UNKNOWN", price, lots, note=str(order_id))
    return 0, None


# ================= STRATEGY =================
def check_alert(ts):
    """Is the closed candle at ts an alert? Only valid while the next candle is running."""
    global alert
    if position or halted or candle_start(now_ist()) != ts + STEP:
        return
    closes = [candles[k]["close"] for k in sorted(candles) if k <= ts]
    if ts not in candles or len(closes) < MIN_CANDLES:
        return
    c = candles[ts]
    ema = pd.Series(closes).ewm(span=EMA_PERIOD, adjust=False).mean().iloc[-1]
    green, below = c["close"] > c["open"], c["high"] < ema
    say(f"Candle {ts:%H:%M} O:{c['open']} H:{c['high']} L:{c['low']} C:{c['close']} "
        f"EMA5:{ema:.2f} green={green} high<EMA={below}")
    if green and below:
        alert = dict(c, ema=float(ema))
        say(f"ALERT: buy at {c['high'] + ENTRY_BUFFER:.2f}, SL {c['low']:.2f} (next candle only)")
        # price may already be above the trigger while history was loading
        if current and current["time"] == ts + STEP:
            check_entry(last_price)


def check_entry(price):
    global alert, position
    if not alert or position or halted:
        return
    if candle_start(now_ist()) != alert["time"] + STEP or price < alert["high"] + ENTRY_BUFFER:
        return
    a, alert = alert, None        # one attempt per alert
    if price <= a["low"]:
        return
    lots, fill = send_order(1, ORDER_QTY, price)
    if not lots:
        log_event("ENTRY_FAILED", price, ORDER_QTY)
        return
    sl = a["low"]
    position = {"entry": fill, "lots": lots, "sl": sl,
                "target": round(fill + REWARD * (fill - sl), 2),
                "time": f"{now_ist():%Y-%m-%d %H:%M:%S}", "exit_reason": None,
                "order_id": last_order_id, "alert_high": a["high"], "alert_low": a["low"]}
    say(f"LONG {lots} lot(s) @ {fill:.2f} | SL {sl:.2f} | Target {position['target']:.2f}")
    log_event("ENTRY", fill, lots, note=f"SL={sl} TARGET={position['target']}")


def check_exit(price):
    global position, total_pnl, exit_fails, next_exit_try, halted
    if not position or halted or time.time() < next_exit_try:
        return
    reason = position["exit_reason"]
    if not reason:
        if price <= position["sl"]:
            reason = "SL_HIT"
        elif price >= position["target"]:
            reason = "TARGET_HIT"
        else:
            return
    position["exit_reason"] = reason
    lots, fill = send_order(-1, position["lots"], price)
    if lots:
        pnl = round((fill - position["entry"]) * lots * LOT_SIZE, 2)
        total_pnl += pnl
        position["lots"] -= lots
        say(f"{reason}: sold {lots} lot(s) @ {fill:.2f} | gross P&L {pnl:+.2f} | total {total_pnl:+.2f}")
        log_event("EXIT", fill, lots, pnl, reason)
    if position["lots"] <= 0:
        position, exit_fails = None, 0
        return
    exit_fails += 1
    next_exit_try = time.time() + 3
    if exit_fails >= 5:
        halted = True
        say("EXIT FAILED 5 TIMES. Close the position in Fyers NOW. Bot halted.")


# ================= CANDLES =================
def finalize(done):
    """Replace the tick-built candle with the official one, then look for an alert."""
    ts = done["time"]
    official = None
    for _ in range(5):
        time.sleep(1)
        try:
            official = fetch_candles(0).get(ts)
        except Exception as e:
            say(f"History error: {e}")
        if official:
            break
    with lock:
        candles[ts] = official or done
        check_alert(ts)


def roll_candle():
    """Close the running candle when its time is over (called by ticks AND a clock)."""
    global current, alert
    start = candle_start(now_ist())
    if alert and start > alert["time"] + STEP:
        say("Alert expired")
        alert = None
    if current and start > current["time"]:
        done, current = current, None
        candles[done["time"]] = done
        threading.Thread(target=finalize, args=(done,), daemon=True).start()


# ================= WEBSOCKET =================
def on_message(msg):
    global current, last_price
    try:
        if not isinstance(msg, dict) or not msg.get("ltp"):
            if isinstance(msg, dict) and msg.get("s") == "error":
                say(f"Feed error: {msg}")
            return
        price = float(msg["ltp"])
        with lock:
            last_price = price
            roll_candle()
            if current is None:
                current = {"time": candle_start(now_ist()), "open": price,
                           "high": price, "low": price, "close": price}
            else:
                current["high"] = max(current["high"], price)
                current["low"] = min(current["low"], price)
                current["close"] = price
            check_exit(price)
            check_entry(price)
    except Exception:
        traceback.print_exc()


def on_open():
    ws.subscribe(symbols=[SYMBOL], data_type="SymbolUpdate")
    say(f"Subscribed to {SYMBOL}")


# ================= API (matches the React dashboard) =================
app = Flask(__name__)
CORS(app)


def alert_json():
    if not alert:
        return None
    start = alert["time"] + STEP
    trigger = round(alert["high"] + ENTRY_BUFFER, 2)
    return {
        "time": f"{alert['time']:%Y-%m-%d %H:%M}",
        "open": alert["open"], "high": alert["high"],
        "low": alert["low"], "close": alert["close"],
        "ema_5": alert["ema"], "ema_gap": alert["ema"] - alert["high"],
        "trigger_price": trigger, "sl_price": alert["low"],
        "distance_to_trigger": None if last_price is None else trigger - last_price,
        "valid_candle_start": f"{start:%Y-%m-%d %H:%M}",
        "expires_at": f"{start + STEP:%Y-%m-%d %H:%M}",
        "status": "WATCHING_FOR_BREAKOUT",
    }


def position_json():
    if not position:
        return None
    shares = position["lots"] * LOT_SIZE
    return {
        "type": "LONG", "status": "ACTIVE", "order_id": position["order_id"],
        "entry_price": position["entry"], "sl_price": position["sl"],
        "target_price": position["target"], "shares": shares,
        "lots": position["lots"], "capital_used": position["entry"] * shares,
        "rr_ratio": f"1:{REWARD}", "entry_time": position["time"],
        "alert_high": position["alert_high"], "alert_low": position["alert_low"],
    }


@app.route("/position_status")
@app.route("/fetch_balance")
def status():
    with lock:
        a = alert_json()
        return jsonify(
            script_id=NAME, symbol=SYMBOL, mode=MODE, paper_trading=PAPER_TRADING,
            halted=halted, initial_capital=INITIAL_CAPITAL,
            balance=round(INITIAL_CAPITAL + total_pnl, 2), pnl=round(total_pnl, 2),
            last_price=last_price, position_taken=position is not None,
            position=position_json(), alert_candle=a, alert=a)


def load_pnl():
    """Keep the dashboard P&L across restarts by reading the trade log."""
    if not os.path.exists(LOG_FILE):
        return 0.0
    with open(LOG_FILE, newline="", encoding="utf-8") as f:
        return sum(float(r["gross_pnl"]) for r in csv.DictReader(f) if r["gross_pnl"])


# ================= MAIN =================
def main():
    global fyers, ws, total_pnl
    if not CLIENT_ID or not TOKEN:
        print("Set FYERS_CLIENT_ID and FYERS_ACCESS_TOKEN first.")
        return
    print(f"{NAME} | {SYMBOL} | {MODE} | {ORDER_QTY} lot(s) | RR 1:{REWARD}")
    if input("Start? (yes/no): ").strip().lower() not in ("yes", "y"):
        return
    total_pnl = load_pnl()
    os.makedirs("logs", exist_ok=True)
    fyers = fyersModel.FyersModel(client_id=CLIENT_ID, token=TOKEN,
                                  is_async=False, log_path="logs")
    start = candle_start(now_ist())
    candles.update({t: c for t, c in fetch_candles(10).items() if t < start})
    say(f"Loaded {len(candles)} closed candles")
    with lock:
        check_alert(start - STEP)

    threading.Thread(target=lambda: app.run(host="0.0.0.0", port=FLASK_PORT,
                                            use_reloader=False), daemon=True).start()
    ws = data_ws.FyersDataSocket(
        access_token=f"{CLIENT_ID}:{TOKEN}", log_path="logs", litemode=False,
        reconnect=True, on_connect=on_open, on_message=on_message,
        on_error=lambda m: say(f"WS error: {m}"),
        on_close=lambda m: say(f"WS closed: {m}"))
    ws.connect()
    try:
        while True:
            time.sleep(1)
            with lock:
                roll_candle()
            print(f"\r{now_ist():%H:%M:%S} LTP {last_price} | "
                  f"{'IN POSITION' if position else 'ALERT' if alert else 'waiting'}   ",
                  end="", flush=True)
    except KeyboardInterrupt:
        say("Stopped")
        if position:
            say(f"OPEN POSITION: {position['lots']} lot(s). The bot will NOT manage it now.")


if __name__ == "__main__":
    main()
