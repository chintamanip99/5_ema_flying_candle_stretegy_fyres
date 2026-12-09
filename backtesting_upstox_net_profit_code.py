import pandas as pd
import datetime
import math
import sys
import traceback
import os

# ================= FYERS API IMPORTS =================
from fyers_apiv3 import fyersModel

# ================= FYERS CONFIG =================
# Set credentials as environment variables (never hardcode the token):
#   export FYERS_CLIENT_ID="XXXXXXXXXX-200"
#   export FYERS_ACCESS_TOKEN="eyJ..."
FYERS_CLIENT_ID = "39TR1K9L0C-200"
FYERS_ACCESS_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJhdWQiOlsiZDoxIiwiZDoyIiwieDowIiwieDoxIiwieDoyIl0sImF0X2hhc2giOiJnQUFBQUFCckdOaFpJWkZPY2FKemYydUpxeHZlMGdibHBMdllOVTJqekJWaFRmejByQjNhOENmX095LUdCMUMxLXJvVkNDMGNiRjBxY25RdTZUQ3kwMFNDcEhDNnNST01LenBRVC1YbjdyNzVjWGxvYUplOHlBbz0iLCJkaXNwbGF5X25hbWUiOiIiLCJvbXMiOiJLMSIsImhzbV9rZXkiOiIwNjI1NTQ0Y2ZhOTdmM2M5OWY5MTJjODJkZGQwMWE3YzlmZmUwOThlY2JjZTNhYmY5YmFmNGYyOCIsImlzRGRwaUVuYWJsZWQiOiJOIiwiaXNNdGZFbmFibGVkIjoiTiIsImZ5X2lkIjoiWUMwMzM4MyIsImFwcFR5cGUiOjIwMCwiZXhwIjoxNzk2ODYyNjAwLCJpYXQiOjE3OTY3OTAzNjEsImlzcyI6ImFwaS5meWVycy5pbiIsIm5iZiI6MTc5Njc5MDM2MSwic3ViIjoiYWNjZXNzX3Rva2VuIn0.Hepp8FnmVONMCWw3df9bXJhWZS4h41ArhCQ6cBTa_tI"


# ================= INSTRUMENT CONFIGURATION =================
INSTRUMENT_KEY = "NSE:NIFTY26D1525750CE"  # CHANGE THIS TO YOUR DESIRED INSTRUMENT

# ================= TRADING CONFIG =================
INITIAL_CAPITAL = 100000       # Fixed 1 lakh capital for each trade
BASE_LOT_SIZE = 65
MAX_CAPITAL_UTILIZATION = 1.0

# Risk:Reward = 1:3
RISK_PART = 1
REWARD_PART = 3
RR_LABEL = f"{RISK_PART}:{REWARD_PART}"

TIMEFRAME = "5"
HISTORICAL_CANDLES_TO_FETCH = 500

# ================= BACKTEST DATE CONFIGURATION =================
BACKTEST_DATE = "2026-12-09"

# ================= MARKET HOURS (IST) =================
MARKET_OPEN_HOUR = 9
MARKET_OPEN_MINUTE = 20
MARKET_CLOSE_HOUR = 20      # NOTE: NSE equity derivatives close at 15:30. Change if you want that.
MARKET_CLOSE_MINUTE = 0

# ================= PAPER/REAL TRADING FLAG =================
PAPER_TRADING = True

# ================= UPSTOX CHARGES CONFIG (NSE EQUITY OPTIONS) =================
# Verify against https://upstox.com/brokerage-charges/ - rates change from time to time.
APPLY_CHARGES = True

BROKERAGE_PER_ORDER = 20.0        # Flat Rs 20 per executed order (buy and sell are 2 orders)
STT_SELL_RATE = 0.15 / 100        # 0.15% of premium, SELL side only (effective 1 Apr 2026)
EXCHANGE_TXN_RATE = 0.0495 / 100  # NSE options transaction charge on premium turnover (both sides)
SEBI_RATE = 10 / 1e7              # Rs 10 per crore (both sides)
IPFT_RATE = 50 / 1e7              # NSE IPFT for options, Rs 50 per crore of premium (both sides) - verify
STAMP_DUTY_BUY_RATE = 0.003 / 100 # 0.003% on BUY side only
GST_RATE = 0.18                   # 18% on (brokerage + exchange txn + SEBI + IPFT)

# ================= CSV LOGGING SETUP =================
SESSION_START_TIME = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
RESULTS_DIR = f"long_only_logs_{SESSION_START_TIME}"
os.makedirs(RESULTS_DIR, exist_ok=True)

TRADES_CSV = os.path.join(RESULTS_DIR, "long_trades_log.csv")
ALERTS_CSV = os.path.join(RESULTS_DIR, "bullish_alerts_log.csv")
SESSION_SUMMARY_CSV = os.path.join(RESULTS_DIR, "session_summary.csv")
EQUITY_CURVE_CSV = os.path.join(RESULTS_DIR, "equity_curve.csv")

# ================= GLOBAL VARIABLES =================
total_pnl = 0
active_trade = None
all_trades = []
all_alerts = []
equity_curve = []


# ================= CHARGES CALCULATION =================
def _round_stt(x):
    """STT is rounded to the nearest rupee."""
    return math.floor(x + 0.5)


def calculate_charges(buy_price, sell_price, quantity):
    """
    Round-trip charges for one long options trade (buy then sell) on Upstox.
    Returns a dict with every component and the total.
    """
    zero = {
        'brokerage': 0.0, 'stt': 0.0, 'exchange_txn': 0.0, 'sebi': 0.0,
        'ipft': 0.0, 'gst': 0.0, 'stamp_duty': 0.0, 'total': 0.0
    }
    if not APPLY_CHARGES:
        return zero

    buy_turnover = buy_price * quantity
    sell_turnover = sell_price * quantity
    total_turnover = buy_turnover + sell_turnover

    brokerage = 2 * BROKERAGE_PER_ORDER                      # buy order + sell order
    stt = _round_stt(sell_turnover * STT_SELL_RATE)          # sell side only
    exchange_txn = total_turnover * EXCHANGE_TXN_RATE
    sebi = total_turnover * SEBI_RATE
    ipft = total_turnover * IPFT_RATE
    gst = GST_RATE * (brokerage + exchange_txn + sebi + ipft)
    stamp_duty = buy_turnover * STAMP_DUTY_BUY_RATE          # buy side only

    total = brokerage + stt + exchange_txn + sebi + ipft + gst + stamp_duty
    return {
        'brokerage': brokerage,
        'stt': stt,
        'exchange_txn': exchange_txn,
        'sebi': sebi,
        'ipft': ipft,
        'gst': gst,
        'stamp_duty': stamp_duty,
        'total': total
    }


def finalize_trade(trade, exit_price, exit_reason, exit_time):
    """Close a trade: compute gross P&L, charges and NET P&L. Returns net P&L."""
    gross_pnl = (exit_price - trade['entry_price']) * trade['shares']
    charges = calculate_charges(trade['entry_price'], exit_price, trade['shares'])
    net_pnl = gross_pnl - charges['total']

    trade['status'] = 'CLOSED'
    trade['exit_price'] = exit_price
    trade['exit_reason'] = exit_reason
    trade['exit_time'] = exit_time
    trade['gross_pnl'] = gross_pnl
    trade['charges'] = charges
    trade['pnl'] = net_pnl  # NET of all charges
    trade['return_percentage'] = (net_pnl / trade['capital_used']) * 100
    return net_pnl


# ================= TIMEZONE HELPERS =================
def convert_utc_to_ist(utc_datetime):
    if utc_datetime is None:
        return None
    return utc_datetime + datetime.timedelta(hours=5, minutes=30)


def is_within_market_hours_ist(timestamp_ist):
    if timestamp_ist is None:
        return False
    market_open = datetime.time(MARKET_OPEN_HOUR, MARKET_OPEN_MINUTE)
    market_close = datetime.time(MARKET_CLOSE_HOUR, MARKET_CLOSE_MINUTE)
    return market_open <= timestamp_ist.time() <= market_close


def filter_market_hours_only(df):
    if df is None or len(df) == 0:
        return df
    df = df.copy()
    return df[df.index.map(is_within_market_hours_ist)]


def fetch_historical_data():
    if INSTRUMENT_KEY is None:
        print("❌ Instrument key not set")
        return None
    try:
        fyers = fyersModel.FyersModel(
            client_id=FYERS_CLIENT_ID,
            token=FYERS_ACCESS_TOKEN,
            is_async=False,
            log_path="./logs"
        )
        data = {
            "symbol": INSTRUMENT_KEY,
            "resolution": TIMEFRAME,
            "date_format": "1",
            "range_from": BACKTEST_DATE,
            "range_to": BACKTEST_DATE,
            "cont_flag": "5"
        }
        print(f"📡 Fetching {TIMEFRAME}-minute data for {INSTRUMENT_KEY}")
        print(f"   Date range: {BACKTEST_DATE} to {BACKTEST_DATE} (SINGLE DAY)")
        response = fyers.history(data=data)

        if response.get('s') == 'ok':
            candles = response.get('candles', [])
            if not candles:
                print(f"❌ No data found for {BACKTEST_DATE}")
                return None
            df = pd.DataFrame(candles, columns=['timestamp', 'Open', 'High', 'Low', 'Close', 'Volume'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='s')
            df['timestamp'] = df['timestamp'].apply(convert_utc_to_ist)
            df.set_index('timestamp', inplace=True)
            numeric_columns = ['Open', 'High', 'Low', 'Close', 'Volume']
            df[numeric_columns] = df[numeric_columns].astype(float)
            df.sort_index(inplace=True)
            print(f"✅ Fetched {len(df)} candles (UTC → IST)")
            df = filter_market_hours_only(df)
            if df is None or len(df) == 0:
                print(f"❌ No market hours data available")
                return None
            print(f"   Market hours candles: {len(df)}")
            print(f"   First: {df.index[0].strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"   Last : {df.index[-1].strftime('%Y-%m-%d %H:%M:%S')}")
            return df
        else:
            print(f"❌ API error: {response}")
            return None
    except Exception as e:
        print(f"❌ Error fetching data: {e}")
        traceback.print_exc()
        return None


def calculate_lots_from_capital(entry_price):
    capital_per_lot = entry_price * BASE_LOT_SIZE
    if capital_per_lot > 0:
        max_lots = math.floor(INITIAL_CAPITAL / capital_per_lot)
        if max_lots == 0 and INITIAL_CAPITAL >= capital_per_lot:
            max_lots = 1
        return max_lots
    return 0


def place_real_order(order_data):
    try:
        fyers = fyersModel.FyersModel(
            client_id=FYERS_CLIENT_ID,
            token=FYERS_ACCESS_TOKEN,
            is_async=False,
            log_path="./logs"
        )
        side_str = "BUY" if order_data['side'] == 1 else "SELL"
        order = {
            "symbol": order_data['symbol'],
            "qty": order_data['quantity'],
            "type": "LIMIT",
            "side": side_str,
            "productType": "INTRADAY",
            "limitPrice": order_data['price'],
            "stopPrice": 0,
            "validity": "DAY",
            "disclosedQty": 0,
            "offlineOrder": False
        }
        print(f"📝 Placing REAL order: {order}")
        response = fyers.place_order(order)
        if response.get('s') == 'ok':
            print(f"✅ REAL ORDER PLACED: {side_str} {order_data['quantity']} @ ₹{order_data['price']}")
            print(f"   Order ID: {response.get('id', 'N/A')}")
            return response.get('id')
        else:
            print(f"❌ REAL ORDER FAILED: {response}")
            return None
    except Exception as e:
        print(f"❌ Error placing real order: {e}")
        traceback.print_exc()
        return None


# ================= CSV HELPERS =================
def save_alert_to_csv(alert_data):
    try:
        df_alerts = pd.DataFrame([alert_data])
        if os.path.exists(ALERTS_CSV):
            df_existing = pd.read_csv(ALERTS_CSV)
            df_combined = pd.concat([df_existing, df_alerts], ignore_index=True)
            df_combined.to_csv(ALERTS_CSV, index=False)
        else:
            df_alerts.to_csv(ALERTS_CSV, index=False)
    except Exception as e:
        print(f"⚠️ Failed to save alert: {e}")


def rewrite_alerts_csv():
    """Rewrite the whole alerts file (avoids duplicate rows when an alert converts to a trade)."""
    try:
        pd.DataFrame(all_alerts).to_csv(ALERTS_CSV, index=False)
    except Exception as e:
        print(f"⚠️ Failed to rewrite alerts: {e}")


def save_trade_to_csv(trade_data):
    try:
        df_trades = pd.DataFrame([trade_data])
        if os.path.exists(TRADES_CSV):
            df_existing = pd.read_csv(TRADES_CSV)
            df_combined = pd.concat([df_existing, df_trades], ignore_index=True)
            df_combined.to_csv(TRADES_CSV, index=False)
        else:
            df_trades.to_csv(TRADES_CSV, index=False)
    except Exception as e:
        print(f"⚠️ Failed to save trade: {e}")


def save_equity_curve():
    try:
        pd.DataFrame(equity_curve).to_csv(EQUITY_CURVE_CSV, index=False)
        print(f"💾 Equity curve saved: {EQUITY_CURVE_CSV}")
    except Exception as e:
        print(f"⚠️ Failed to save equity curve: {e}")


def save_session_summary():
    global total_pnl, all_trades, all_alerts
    closed_trades = [t for t in all_trades if t.get('status') == 'CLOSED']
    total_trades = len(closed_trades)
    winning_trades = len([t for t in closed_trades if t.get('PnL', 0) > 0])
    losing_trades = len([t for t in closed_trades if t.get('PnL', 0) < 0])
    total_net_pnl = sum([t.get('PnL', 0) for t in closed_trades])
    total_gross_pnl = sum([t.get('Gross_PnL', 0) for t in closed_trades])
    total_charges = sum([t.get('Total_Charges', 0) for t in closed_trades])
    win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
    avg_pnl = total_net_pnl / total_trades if total_trades > 0 else 0
    gross_profit = sum([t.get('PnL', 0) for t in closed_trades if t.get('PnL', 0) > 0])
    gross_loss = abs(sum([t.get('PnL', 0) for t in closed_trades if t.get('PnL', 0) < 0]))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0

    summary_data = {
        'Strategy': 'LONG_ONLY - BULLISH PATTERN',
        'Backtest_Date': BACKTEST_DATE,
        'Session_Start_Time': SESSION_START_TIME,
        'Session_End_Time': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        'Trading_Mode': 'PAPER_TRADING' if PAPER_TRADING else 'REAL_TRADING',
        'Market_Hours': f'{MARKET_OPEN_HOUR}:{MARKET_OPEN_MINUTE:02d} to {MARKET_CLOSE_HOUR}:{MARKET_CLOSE_MINUTE:02d} IST',
        'Instrument_Symbol': INSTRUMENT_KEY,
        'Lot_Size': BASE_LOT_SIZE,
        'Risk_Reward_Ratio': RR_LABEL,
        'Initial_Capital_Per_Trade': INITIAL_CAPITAL,
        'Charges_Applied': APPLY_CHARGES,
        'Gross_PnL_Before_Charges': round(total_gross_pnl, 2),
        'Total_Charges': round(total_charges, 2),
        'Total_PnL': round(total_net_pnl, 2),  # NET of charges
        'Closed_Trades': total_trades,
        'Winning_Trades': winning_trades,
        'Losing_Trades': losing_trades,
        'Win_Rate_Percentage': win_rate,
        'Average_PnL_Per_Trade': avg_pnl,
        'Gross_Profit': gross_profit,
        'Gross_Loss': gross_loss,
        'Profit_Factor': profit_factor,
        'Total_Bullish_Alerts': len(all_alerts),
        'Alerts_To_Trades': len([a for a in all_alerts if a.get('Converted_To_Trade', False)]),
        'Timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    }
    try:
        pd.DataFrame([summary_data]).to_csv(SESSION_SUMMARY_CSV, index=False)
        print(f"\n💾 Session summary saved: {SESSION_SUMMARY_CSV}")
    except Exception as e:
        print(f"⚠️ Failed to save session summary: {e}")


# ================= BULLISH PATTERN DETECTION =================
def check_bullish_pattern(candle, ema_5, index, timestamp):
    """
    STEP 1: Alert candle = GREEN candle with HIGH strictly BELOW EMA5.
    Its LOW becomes the SL.
    """
    if not is_within_market_hours_ist(timestamp):
        return None

    is_green = candle['close'] > candle['open']

    if is_green and candle['high'] < ema_5:
        alert_data = {
            'Alert_Index': index,
            'Alert_Time': timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            'Alert_Type': 'BULLISH',
            'Open': round(candle['open'], 2),
            'High': round(candle['high'], 2),
            'Low': round(candle['low'], 2),
            'Close': round(candle['close'], 2),
            'EMA_5': round(ema_5, 2),
            'Distance_Below_EMA': round(ema_5 - candle['high'], 2),
            'Converted_To_Trade': False,
            'Timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        all_alerts.append(alert_data)
        save_alert_to_csv(alert_data)

        print(f"\n🟢 BULLISH ALERT at {timestamp.strftime('%H:%M:%S')}")
        print(f"   Green Candle: O={candle['open']:.2f} H={candle['high']:.2f} "
              f"L={candle['low']:.2f} C={candle['close']:.2f}")
        print(f"   EMA5: {ema_5:.2f} | Distance below: {ema_5 - candle['high']:.2f}")
        print(f"   ⚑ SL (alert low) = ₹{candle['low']:.2f}")

        return {
            'type': 'BULLISH',
            'index': index,
            'timestamp': timestamp,
            'open': candle['open'],
            'high': candle['high'],
            'low': candle['low'],
            'close': candle['close'],
            'ema_5': ema_5
        }
    return None


def execute_long_trade(alert_candle, current_candle, trade_index):
    """
    STEP 2: Enter LONG on breakout of alert candle's HIGH (next candle only).
    SL = alert candle LOW
    Target = Entry + (Entry − SL) × REWARD_PART / RISK_PART
    """
    if not is_within_market_hours_ist(current_candle['timestamp']):
        return None

    entry_price = alert_candle['high'] + 0.05          # breakout buffer
    sl_price = alert_candle['low']                     # SL = alert candle LOW
    risk_points = abs(entry_price - sl_price)

    reward_points = risk_points * REWARD_PART / RISK_PART
    target_price = entry_price + reward_points

    print(f"   [CHECK] Alert candle LOW (SL) = ₹{alert_candle['low']:.2f} | "
          f"Entry = ₹{entry_price:.2f} | Risk = ₹{risk_points:.2f} | "
          f"Target = ₹{target_price:.2f}")

    lot_size = calculate_lots_from_capital(entry_price)
    if lot_size < 1:
        print(f"   ⚠️ Cannot take trade. Need ₹{entry_price * BASE_LOT_SIZE:,.2f} per lot")
        return None

    shares_to_trade = lot_size * BASE_LOT_SIZE
    capital_required = entry_price * shares_to_trade

    # Estimated charges for the planned SL and Target outcomes
    est_sl = calculate_charges(entry_price, sl_price, shares_to_trade)['total']
    est_tgt = calculate_charges(entry_price, target_price, shares_to_trade)['total']

    print(f"\n💰 POSITION SIZING (₹{INITIAL_CAPITAL:,.2f} capital):")
    print(f"   Alert Candle High: ₹{alert_candle['high']:.2f}")
    print(f"   Entry (Breakout): ₹{entry_price:.2f}")
    print(f"   Stop Loss (Alert Low): ₹{sl_price:.2f}")
    print(f"   Target: ₹{target_price:.2f}")
    print(f"   Lots: {lot_size} | Shares: {shares_to_trade}")
    print(f"   Capital Required: ₹{capital_required:,.2f}")
    print(f"   Est. charges if SL hit: ₹{est_sl:,.2f} | if Target hit: ₹{est_tgt:,.2f}")

    order_id = None
    if not PAPER_TRADING:
        order_id = place_real_order({
            'symbol': INSTRUMENT_KEY,
            'quantity': shares_to_trade,
            'side': 1,
            'price': entry_price
        })
        if not order_id:
            return None

    trade = {
        'trade_id': trade_index,
        'type': 'LONG',
        'entry_price': entry_price,
        'sl_price': sl_price,
        'target_price': target_price,
        'lot_size': lot_size,
        'shares': shares_to_trade,
        'capital_used': capital_required,
        'entry_time': current_candle['timestamp'],
        'risk_points': risk_points,
        'reward_points': reward_points,
        'status': 'ACTIVE',
        'alert_candle_time': alert_candle['timestamp'],
        'alert_candle_high': alert_candle['high'],
        'alert_candle_low': alert_candle['low'],
        'order_id': order_id,
        'instrument_symbol': INSTRUMENT_KEY
    }

    print(f"\n🚨 LONG ENTERED at {current_candle['timestamp'].strftime('%H:%M:%S')}")
    print(f"   Entry: ₹{entry_price:.2f}")
    print(f"   SL   : ₹{sl_price:.2f} (-{risk_points/entry_price*100:.2f}%)")
    print(f"   Target: ₹{target_price:.2f} (+{(target_price-entry_price)/entry_price*100:.2f}%)")
    print(f"   R:R = {RR_LABEL}")
    return trade


def check_exit_conditions(trade, current_candle):
    """Returns (closed?, NET pnl after charges)."""
    if not is_within_market_hours_ist(current_candle['timestamp']):
        return False, 0

    exit_price = None
    exit_reason = None

    # NOTE: if one candle touches both, TARGET is checked first (optimistic).
    if current_candle['high'] >= trade['target_price']:
        exit_price = trade['target_price']
        exit_reason = 'TARGET_HIT'
    elif current_candle['low'] <= trade['sl_price']:
        exit_price = trade['sl_price']
        exit_reason = 'SL_HIT'

    if exit_price is not None:
        if not PAPER_TRADING and trade.get('order_id'):
            try:
                fyers = fyersModel.FyersModel(
                    client_id=FYERS_CLIENT_ID,
                    token=FYERS_ACCESS_TOKEN,
                    is_async=False,
                    log_path="./logs"
                )
                exit_order = {
                    "symbol": INSTRUMENT_KEY,
                    "qty": trade['shares'],
                    "type": "LIMIT",
                    "side": "SELL",
                    "productType": "INTRADAY",
                    "limitPrice": exit_price,
                    "stopPrice": 0,
                    "validity": "DAY",
                    "disclosedQty": 0,
                    "offlineOrder": False
                }
                response = fyers.place_order(exit_order)
                if response.get('s') == 'ok':
                    print(f"✅ REAL EXIT ORDER PLACED: SELL @ ₹{exit_price}")
                else:
                    print(f"⚠️ REAL EXIT ORDER FAILED: {response}")
            except Exception as e:
                print(f"⚠️ Error placing exit order: {e}")

        net_pnl = finalize_trade(trade, exit_price, exit_reason, current_candle['timestamp'])
        return True, net_pnl

    return False, 0


def build_trade_row(active_trade):
    """Build a CSV/log row with SL, Target and full charges breakdown."""
    ch = active_trade['charges']
    return {
        'Trade_ID': active_trade['trade_id'],
        'Trade_Type': active_trade['type'],
        'Entry_Time': active_trade['entry_time'].strftime('%Y-%m-%d %H:%M:%S'),
        'Entry_Price': round(active_trade['entry_price'], 2),
        'Stop_Loss': round(active_trade['sl_price'], 2),
        'Target_Price': round(active_trade['target_price'], 2),
        'Exit_Time': active_trade['exit_time'].strftime('%Y-%m-%d %H:%M:%S'),
        'Exit_Price': round(active_trade['exit_price'], 2),
        'Gross_PnL': round(active_trade['gross_pnl'], 2),
        'Brokerage': round(ch['brokerage'], 2),
        'STT': round(ch['stt'], 2),
        'Exchange_Txn_Charges': round(ch['exchange_txn'], 2),
        'SEBI_Charges': round(ch['sebi'], 2),
        'IPFT_Charges': round(ch['ipft'], 2),
        'GST': round(ch['gst'], 2),
        'Stamp_Duty': round(ch['stamp_duty'], 2),
        'Total_Charges': round(ch['total'], 2),
        'PnL': round(active_trade['pnl'], 2),  # NET P&L
        'Return_Percentage': round(active_trade['return_percentage'], 4),
        'Exit_Reason': active_trade['exit_reason'],
        'Lots': active_trade['lot_size'],
        'Shares': active_trade['shares'],
        'Risk_Points': round(active_trade['risk_points'], 2),
        'Reward_Points': round(active_trade['reward_points'], 2),
        'Alert_Candle_Time': active_trade['alert_candle_time'].strftime('%Y-%m-%d %H:%M:%S'),
        'Alert_Candle_High': round(active_trade['alert_candle_high'], 2),
        'Alert_Candle_Low': round(active_trade['alert_candle_low'], 2),
        'status': 'CLOSED'
    }


def print_trade_closed(active_trade, header):
    ch = active_trade['charges']
    print(f"\n📊 TRADE #{active_trade['trade_id']} CLOSED - {header}")
    print(f"   Entry: ₹{active_trade['entry_price']:.2f} | "
          f"SL: ₹{active_trade['sl_price']:.2f} | "
          f"Target: ₹{active_trade['target_price']:.2f} | "
          f"Exit: ₹{active_trade['exit_price']:.2f}")
    print(f"   Gross P&L: ₹{active_trade['gross_pnl']:+,.2f}")
    print(f"   Charges  : ₹{ch['total']:,.2f}  "
          f"(Brokerage {ch['brokerage']:.2f} | STT {ch['stt']:.2f} | "
          f"Exch {ch['exchange_txn']:.2f} | SEBI {ch['sebi']:.2f} | "
          f"IPFT {ch['ipft']:.2f} | GST {ch['gst']:.2f} | Stamp {ch['stamp_duty']:.2f})")
    print(f"   Net P&L  : ₹{active_trade['pnl']:+,.2f} ({active_trade['return_percentage']:+.2f}%)")


# ================= MAIN BACKTEST =================
def run_backtest():
    global total_pnl, active_trade, all_trades, equity_curve, all_alerts

    print("\n" + "=" * 80)
    print("📊 LONG ONLY BACKTEST - BULLISH PATTERN STRATEGY (WITH UPSTOX CHARGES)")
    print("=" * 80)
    print(f"📅 BACKTEST DATE: {BACKTEST_DATE}")
    print(f"🔧 INSTRUMENT: {INSTRUMENT_KEY}")
    print(f"⏰ Market Hours: {MARKET_OPEN_HOUR}:{MARKET_OPEN_MINUTE:02d} to "
          f"{MARKET_CLOSE_HOUR}:{MARKET_CLOSE_MINUTE:02d} IST")
    print(f"🔵 {'PAPER TRADING' if PAPER_TRADING else 'REAL TRADING'} MODE")
    print(f"🎯 Risk:Reward = {RR_LABEL}")
    print(f"🧾 Charges applied: {APPLY_CHARGES}")
    print("=" * 80)

    print(f"\n📡 Fetching data for {BACKTEST_DATE}...")
    df = fetch_historical_data()
    if df is None or len(df) < 10:
        print(f"❌ Insufficient data for {BACKTEST_DATE}")
        return

    print(f"\n📈 Analyzing {len(df)} candles...")
    df['EMA_5'] = df['Close'].ewm(span=5, adjust=False).mean()

    total_pnl = 0
    active_trade = None
    all_trades = []
    all_alerts = []
    equity_curve = []
    trade_counter = 0
    pending_alert = None
    running_pnl = 0  # NET of charges

    for i in range(len(df)):
        current_time = df.index[i]
        current_candle = {
            'index': i,
            'timestamp': current_time,
            'open': df.iloc[i]['Open'],
            'high': df.iloc[i]['High'],
            'low': df.iloc[i]['Low'],
            'close': df.iloc[i]['Close'],
        }
        ema_5 = df.iloc[i]['EMA_5']

        # -------- EXIT CHECK --------
        if active_trade is not None and active_trade['status'] == 'ACTIVE':
            should_close, net_pnl = check_exit_conditions(active_trade, current_candle)
            if should_close:
                running_pnl += net_pnl
                total_pnl = running_pnl
                trade_data = build_trade_row(active_trade)
                all_trades.append(trade_data)
                save_trade_to_csv(trade_data)

                print_trade_closed(active_trade, active_trade['exit_reason'])
                print(f"   Running Net Total: ₹{running_pnl:+,.2f}")

                active_trade = None
                pending_alert = None

        # -------- STEP 1: DETECT ALERT CANDLE --------
        if active_trade is None and pending_alert is None:
            bullish_alert = check_bullish_pattern(current_candle, ema_5, i, current_time)
            if bullish_alert:
                pending_alert = bullish_alert

        # -------- STEP 2: BREAKOUT MUST HAPPEN ON IMMEDIATE NEXT CANDLE --------
        if pending_alert is not None and active_trade is None:
            if i == pending_alert['index'] + 1:
                if current_candle['high'] > pending_alert['high']:
                    trade_counter += 1
                    new_trade = execute_long_trade(pending_alert, current_candle, trade_counter)
                    if new_trade:
                        for alert in all_alerts:
                            if alert['Alert_Time'] == pending_alert['timestamp'].strftime('%Y-%m-%d %H:%M:%S'):
                                alert['Converted_To_Trade'] = True
                                break
                        rewrite_alerts_csv()
                        active_trade = new_trade
                    pending_alert = None
                else:
                    pending_alert = None  # no breakout on next candle → discard
            elif i > pending_alert['index'] + 1:
                pending_alert = None

        # -------- EQUITY CURVE --------
        if i % 10 == 0 or i == len(df) - 1:
            equity_curve.append({
                'Candle_Index': i,
                'Timestamp': current_time.strftime('%Y-%m-%d %H:%M:%S'),
                'Running_PnL': running_pnl,
                'Active_Trade': active_trade['trade_id'] if active_trade else 'None'
            })

        if (i + 1) % 50 == 0:
            print(f"   Progress: {i+1}/{len(df)} | Net P&L: ₹{running_pnl:+,.2f}")

    # -------- FORCE CLOSE at end of day --------
    if active_trade is not None and active_trade['status'] == 'ACTIVE':
        print(f"\n⚠️ Market close — closing LONG at last price")
        last_close = df.iloc[-1]['Close']
        net_pnl = finalize_trade(active_trade, last_close, 'MARKET_CLOSE', df.index[-1])
        running_pnl += net_pnl
        total_pnl = running_pnl

        trade_data = build_trade_row(active_trade)
        all_trades.append(trade_data)
        save_trade_to_csv(trade_data)
        print_trade_closed(active_trade, "MARKET CLOSE")

    # -------- RESULTS TABLE --------
    print("\n" + "=" * 130)
    print(f"📊 LONG ONLY BACKTEST RESULTS — {BACKTEST_DATE}")
    print("=" * 130)
    print(f"💰 Capital per Trade: ₹{INITIAL_CAPITAL:,.2f}")

    if all_trades:
        trades_df = pd.DataFrame(all_trades)
        total_gross = trades_df['Gross_PnL'].sum()
        total_charges = trades_df['Total_Charges'].sum()
        total_net = trades_df['PnL'].sum()

        print(f"📈 Gross P&L (before charges): ₹{total_gross:+,.2f}")
        print(f"🧾 Total Charges             : ₹{total_charges:,.2f}")
        print(f"✅ NET P&L (after charges)   : ₹{total_net:+,.2f}")

        print("\n📋 ALL LONG TRADES (with SL, Target & Charges)")
        print("=" * 130)
        display_cols = [
            'Trade_ID', 'Entry_Time', 'Entry_Price', 'Stop_Loss', 'Target_Price',
            'Exit_Time', 'Exit_Price', 'Gross_PnL', 'Total_Charges', 'PnL',
            'Return_Percentage', 'Exit_Reason'
        ]
        display_df = trades_df[display_cols].copy()
        for col in ['Entry_Price', 'Stop_Loss', 'Target_Price', 'Exit_Price']:
            display_df[col] = display_df[col].map(lambda x: f"{x:.2f}")
        display_df['Gross_PnL'] = display_df['Gross_PnL'].map(lambda x: f"{x:+,.2f}")
        display_df['Total_Charges'] = display_df['Total_Charges'].map(lambda x: f"{x:,.2f}")
        display_df['PnL'] = display_df['PnL'].map(lambda x: f"{x:+,.2f}")
        display_df['Return_Percentage'] = display_df['Return_Percentage'].map(lambda x: f"{x:+.2f}%")
        display_df = display_df.rename(columns={'PnL': 'Net_PnL'})
        print(display_df.to_string(index=False))

        print("\n🧾 CHARGES BREAKDOWN (all trades):")
        print(f"   Brokerage     : ₹{trades_df['Brokerage'].sum():,.2f}")
        print(f"   STT           : ₹{trades_df['STT'].sum():,.2f}")
        print(f"   Exchange Txn  : ₹{trades_df['Exchange_Txn_Charges'].sum():,.2f}")
        print(f"   SEBI          : ₹{trades_df['SEBI_Charges'].sum():,.2f}")
        print(f"   IPFT          : ₹{trades_df['IPFT_Charges'].sum():,.2f}")
        print(f"   GST           : ₹{trades_df['GST'].sum():,.2f}")
        print(f"   Stamp Duty    : ₹{trades_df['Stamp_Duty'].sum():,.2f}")
        print(f"   TOTAL         : ₹{total_charges:,.2f}")

        total_trades = len(all_trades)
        winning_trades = len([t for t in all_trades if t['PnL'] > 0])
        losing_trades = len([t for t in all_trades if t['PnL'] < 0])
        win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
        avg_return = sum([t['Return_Percentage'] for t in all_trades]) / total_trades

        print(f"\n📊 STATISTICS (net of charges):")
        print(f"   Total Trades: {total_trades}")
        print(f"   Winning: {winning_trades}")
        print(f"   Losing : {losing_trades}")
        print(f"   Win Rate: {win_rate:.1f}%")
        print(f"   Avg Return: {avg_return:+.2f}%")
    else:
        print(f"📈 Total P&L: ₹{running_pnl:+,.2f} (no trades taken)")

    print(f"\n📊 ALERT STATISTICS:")
    print(f"   Total Alerts: {len(all_alerts)}")
    print(f"   Alerts → Trades: {len([a for a in all_alerts if a.get('Converted_To_Trade', False)])}")

    save_equity_curve()
    save_session_summary()

    print(f"\n💾 Logs saved to: {RESULTS_DIR}")
    print(f"   📄 Trades: {TRADES_CSV}")
    print(f"   📄 Alerts: {ALERTS_CSV}")
    print(f"   📄 Summary: {SESSION_SUMMARY_CSV}")
    return df


# ================= MAIN =================
if __name__ == "__main__":
    print("=" * 80)
    print("🚀 LONG ONLY TRADING SYSTEM - BULLISH PATTERN STRATEGY")
    print("=" * 80)
    print(f"📅 Backtesting: {BACKTEST_DATE}")
    print(f"🔧 Instrument: {INSTRUMENT_KEY}")
    print(f"⏰ Market Hours: {MARKET_OPEN_HOUR}:{MARKET_OPEN_MINUTE:02d} to "
          f"{MARKET_CLOSE_HOUR}:{MARKET_CLOSE_MINUTE:02d} IST")
    print(f"🔵 {'PAPER TRADING' if PAPER_TRADING else 'REAL TRADING'} MODE")
    print("=" * 80)
    print("\n🟢 BULLISH PATTERN RULES (LONG ONLY):")
    print("   1. Alert Candle: GREEN candle with HIGH < EMA5")
    print("   2. Entry: IMMEDIATE NEXT candle breaks alert candle HIGH")
    print("   3. Entry Price: Alert HIGH + 0.05 buffer")
    print("   4. Stop Loss: Alert candle LOW")
    print(f"   5. Target: Entry + ((Entry − SL) × {REWARD_PART}/{RISK_PART})  [{RR_LABEL} R:R]")
    print("=" * 80)

    if not FYERS_CLIENT_ID or not FYERS_ACCESS_TOKEN:
        print("❌ FYERS_CLIENT_ID / FYERS_ACCESS_TOKEN not set.\n"
              "   Run: export FYERS_CLIENT_ID='your_client_id'\n"
              "        export FYERS_ACCESS_TOKEN='your_new_token'")
        sys.exit(1)

    run_backtest()

    print("\n" + "=" * 80)
    print("✅ LONG ONLY BACKTEST COMPLETED")
    print("=" * 80)
