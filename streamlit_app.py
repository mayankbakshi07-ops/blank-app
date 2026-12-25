
import streamlit as st
import pandas as pd
import yfinance as yf
import requests
import json
from pathlib import Path
from datetime import date, datetime
from zoneinfo import ZoneInfo
from ta.momentum import RSIIndicator
from ta.trend import SMAIndicator

st.set_page_config(
    page_title="AI Trader - NSE 200",
    page_icon="📈",
    layout="wide"
)

# ---------------- CONFIGURATION ----------------

st.title("📈 AI TRADER – NSE 200")
st.caption("Automated Swing Trading Research & Paper Trading")

st.sidebar.header("⚙️ Trading Control")
st.caption("Paper simulation only • Daily closing prices may be delayed or stale.")

if "capital" not in st.session_state:
    st.session_state.capital = 100000.0

if "cash" not in st.session_state:
    st.session_state.cash = st.session_state.capital

if "positions" not in st.session_state:
    st.session_state.positions = []

if "trades" not in st.session_state:
    st.session_state.trades = []

if "daily_limit" not in st.session_state:
    st.session_state.daily_limit = 1000

if "max_trades" not in st.session_state:
    st.session_state.max_trades = 5

if "investment" not in st.session_state:
    st.session_state.investment = 10000

if "risk_pct" not in st.session_state:
    st.session_state.risk_pct = 2.0


# Local persistence: survives reruns/restarts only while the host keeps this file.
STATE_FILE = Path("paper_trader_state.json")
def save_state():
    payload = {k: st.session_state[k] for k in
               ("capital", "cash", "positions", "trades", "daily_limit",
                "max_trades", "investment", "risk_pct", "auto_buy", "auto_sell", "emergency_stop")}
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(STATE_FILE)

if not st.session_state.get("_loaded", False):
    if STATE_FILE.exists():
        try:
            saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            for k, v in saved.items():
                st.session_state[k] = v
        except (OSError, ValueError):
            st.warning("Could not restore saved portfolio; current session remains usable.")
    st.session_state._loaded = True

# Safe defaults for existing portfolios; never auto-enable after an upgrade.
for key in ("auto_buy", "auto_sell", "emergency_stop"):
    if key not in st.session_state:
        st.session_state[key] = False

def toggle_control(key):
    ss = st.session_state
    if ss.emergency_stop:
        ss[key] = False
    save_state()

def emergency_halt():
    ss = st.session_state
    ss.emergency_stop = True
    ss.auto_buy = False
    ss.auto_sell = False
    save_state()

def resume_manual():
    ss = st.session_state
    ss.emergency_stop = False
    ss.auto_buy = False
    ss.auto_sell = False
    save_state()

st.sidebar.subheader("Automatic trading switches")
if st.session_state.emergency_stop:
    st.sidebar.error("EMERGENCY STOP ACTIVE — all orders paused")
    st.sidebar.button("Resume in manual mode", on_click=resume_manual)
else:
    st.sidebar.toggle("Automatic BUY", key="auto_buy", on_change=toggle_control, args=("auto_buy",))
    st.sidebar.toggle("Automatic SELL", key="auto_sell", on_change=toggle_control, args=("auto_sell",))
    st.sidebar.button("🛑 EMERGENCY STOP", on_click=emergency_halt, type="primary")

# ---------------- SETTINGS ----------------

st.sidebar.subheader("Capital & Risk")

new_investment = st.sidebar.number_input(
    "Investment per trade (₹)",
    min_value=1000,
    value=st.session_state.investment,
    step=1000
)

new_daily_limit = st.sidebar.number_input(
    "Maximum daily loss (₹)",
    min_value=100,
    value=st.session_state.daily_limit,
    step=100
)

new_max_trades = st.sidebar.number_input(
    "Maximum daily trades",
    min_value=1,
    max_value=20,
    value=st.session_state.max_trades
)

new_risk = st.sidebar.slider(
    "Risk per trade (%)",
    min_value=0.5,
    max_value=5.0,
    value=float(st.session_state.risk_pct),
    step=0.5
)

st.session_state.investment = new_investment
st.session_state.daily_limit = new_daily_limit
st.session_state.max_trades = new_max_trades
st.session_state.risk_pct = new_risk

st.sidebar.success("PAPER TRADING MODE")
if st.sidebar.button("Save settings and portfolio"):
    save_state()
    st.sidebar.success("Saved locally")
if STATE_FILE.exists():
    st.sidebar.download_button("Download portfolio backup",
        STATE_FILE.read_bytes(), "paper_trader_state.json", "application/json")
st.sidebar.caption("Local storage may be reset on Streamlit Cloud. Download backups regularly.")

# ---------------- NSE 200 STOCK LIST ----------------

@st.cache_data(ttl=86400)
def get_stocks():
    url = (
        "https://www.niftyindices.com/"
        "IndexConstituent/ind_nifty200list.csv"
    )

    headers = {
        "User-Agent": "Mozilla/5.0"
    }

    try:
        response = requests.get(
            url, headers=headers, timeout=15
        )
        response.raise_for_status()

        df = pd.read_csv(
            pd.io.common.BytesIO(response.content)
        )

        return sorted(
            df["Symbol"].dropna().astype(str).unique()
        ), True

    except Exception:
        return [
            "RELIANCE", "HDFCBANK", "ICICIBANK",
            "INFY", "TCS", "SBIN", "ITC",
            "LT", "AXISBANK", "BHARTIARTL"
        ], False


stocks, full_universe = get_stocks()

if not full_universe:
    st.warning(
        "NSE 200 list could not be downloaded. "
        "Using a small fallback watchlist instead."
    )

# ---------------- MARKET DATA ----------------

@st.cache_data(ttl=300)
def get_stock_data(symbol):
    try:
        ticker = symbol + ".NS"

        data = yf.download(
            ticker,
            period="2y",
            interval="1d",
            progress=False,
            auto_adjust=True
        )

        if data.empty:
            return None

        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)

        data = data.dropna(subset=["Close"])

        if len(data) < 60:
            return None

        close = data["Close"]

        data["SMA20"] = SMAIndicator(
            close, window=20
        ).sma_indicator()

        data["SMA50"] = SMAIndicator(
            close, window=50
        ).sma_indicator()

        data["RSI"] = RSIIndicator(
            close, window=14
        ).rsi()

        return data.dropna()

    except Exception:
        return None


def get_signal(data):
    latest = data.iloc[-1]

    price = float(latest["Close"])
    sma20 = float(latest["SMA20"])
    sma50 = float(latest["SMA50"])
    rsi = float(latest["RSI"])

    if price > sma20 > sma50 and 45 <= rsi <= 68:
        signal = "BUY"
    elif price < sma20 and rsi < 45:
        signal = "SELL"
    else:
        signal = "HOLD"

    stop_loss = price * 0.97
    target = price * 1.06

    return {
        "Price": round(price, 2),
        "RSI": round(rsi, 2),
        "SMA20": round(sma20, 2),
        "SMA50": round(sma50, 2),
        "Signal": signal,
        "Stop Loss": round(stop_loss, 2),
        "Target": round(target, 2)
    }


# ---------------- DAILY RISK CONTROL ----------------

def todays_trades():
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    return [
        t for t in st.session_state.trades
        if t["Date"] == str(today)
    ]


def today_ist():
    return str(datetime.now(ZoneInfo("Asia/Kolkata")).date())

def daily_spent():
    ss = st.session_state
    today = today_ist()
    return sum(p["Entry"] * p["Quantity"] for p in ss.positions if p["Date"] == today) + sum(t["Buy Price"] * t["Quantity"] for t in ss.trades if t.get("Buy Date", t["Date"]) == today)

def daily_entries():
    ss = st.session_state
    today = today_ist()
    return sum(p["Date"] == today for p in ss.positions) + sum(t.get("Buy Date", t["Date"]) == today for t in ss.trades)

def todays_profit():
    return sum(
        t["Profit/Loss"]
        for t in todays_trades()
    )


# ---------------- PORTFOLIO CALCULATIONS ----------------

def portfolio_value():
    total = st.session_state.cash

    for position in st.session_state.positions:
        data = get_stock_data(position["Stock"])

        if data is not None:
            price = float(data["Close"].iloc[-1])
        else:
            price = position["Entry"]

        total += price * position["Quantity"]

    return total



# Advanced paper-only controls
ss=st.session_state
for k,v in {"trailing_enabled":False,"trail_pct":3.0,"score_min":75,"market_gate":False,"research_rows":[],"market_snapshot":None}.items():
    if k not in ss: ss[k]=v
st.sidebar.subheader("Advanced paper controls")
st.sidebar.toggle("Trailing stop",key="trailing_enabled")
st.sidebar.slider("Trailing distance (%)",1.0,10.0,3.0,0.5,key="trail_pct")
st.sidebar.slider("Minimum research score",0,100,75,5,key="score_min")
st.sidebar.toggle("Require bullish NIFTY for Auto BUY",key="market_gate")
st.sidebar.caption("Advanced controls reset after a session restart.")

def research_score(d):
    x=d.iloc[-1]; price=float(x["Close"])
    vol=d["Volume"].tail(21); avg=vol.iloc[:-1].mean()
    checks={"Close above SMA20":price>float(x["SMA20"]),
            "SMA20 above SMA50":float(x["SMA20"])>float(x["SMA50"]),
            "RSI 45–68":45<=float(x["RSI"])<=68,
            "Volume above prior 20-bar mean":bool(pd.notna(avg) and avg>0 and float(vol.iloc[-1])>avg),
            "Positive 20-bar return":len(d)>20 and price>float(d["Close"].iloc[-21])}
    return sum(checks.values())*20,checks

@st.cache_data(ttl=300)
def nifty_data():
    try:
        d=yf.download("^NSEI",period="6mo",interval="1d",progress=False,auto_adjust=True)
        if isinstance(d.columns,pd.MultiIndex): d.columns=d.columns.get_level_values(0)
        d=d.dropna(subset=["Close"])
        if len(d)<50:return None
        close=float(d["Close"].iloc[-1]); mean=float(d["Close"].tail(50).mean())
        return {"close":close,"mean":mean,"bullish":close>mean,"date":str(d.index[-1].date())}
    except Exception:return None

def exit_reason(p,q):
    if q["Price"]<=p["Stop Loss"]:return "Stop loss"
    if q["Price"]>=p["Target"]:return "Target"
    if q["Signal"]=="SELL":return "Weak trend"
    return "Hold"

def trail_position(p,price):
    old=float(p["Stop Loss"])
    if st.session_state.trailing_enabled and price>p["Entry"]:
        p["Stop Loss"]=round(max(old,price*(1-st.session_state.trail_pct/100)),2)
    return p["Stop Loss"]>old

# ---------------- DASHBOARD ----------------

tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8, tab9 = st.tabs([
    "🏠 Dashboard",
    "🔍 Stock Scanner",
    "💼 Portfolio",
    "📊 Trade History", "🤖 Auto Paper", "🟢 BUY Opportunities", "🏆 Top 5 & Market", "🔴 SELL Opportunities", "📈 Performance & Settings"
])

with tab1:

    st.subheader("Trading Dashboard")
    if st.session_state.emergency_stop:
        st.error("STOPPED — no manual or automatic orders permitted.")
    else:
        st.info(f"Auto BUY: {'ON' if st.session_state.auto_buy else 'OFF'} | Auto SELL: {'ON' if st.session_state.auto_sell else 'OFF'}")

    value = portfolio_value()
    profit = value - st.session_state.capital

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Starting Capital",
        f"₹{st.session_state.capital:,.0f}"
    )

    col2.metric(
        "Portfolio Value",
        f"₹{value:,.2f}"
    )

    col3.metric(
        "Total Profit/Loss",
        f"₹{profit:,.2f}",
        delta=f"{profit:,.2f}"
    )

    col4.metric(
        "Available Cash",
        f"₹{st.session_state.cash:,.2f}"
    )

    open_cost = sum(p["Entry"]*p["Quantity"] for p in st.session_state.positions)
    st.caption(f"Cash = starting capital + realised P/L − open cost. Open cost: ₹{open_cost:,.2f}. Cash is not portfolio value.")
    st.divider()

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Daily Loss Limit",
        f"₹{st.session_state.daily_limit:,}"
    )

    col2.metric(
        "Today's Realised P/L",
        f"₹{todays_profit():,.2f}"
    )

    col3.metric(
        "Trades Today",
        len(todays_trades())
    )

    st.info(
        "Strategy: Swing Trading | "
        "Universe: NSE 200 | "
        "Mode: Virtual Trading"
    )

    st.caption(
        "Signals are indicator-based research signals, "
        "not guaranteed predictions."
    )

with tab2:

    st.subheader("NSE 200 Stock Scanner")

    selected_stocks = st.multiselect(
        "Choose stocks to scan",
        stocks,
        default=stocks[:10]
    )

    if st.button("🔍 Scan Selected Stocks"):
        results = []

        progress = st.progress(0)

        for i, symbol in enumerate(selected_stocks):
            data = get_stock_data(symbol)

            if data is not None:
                result = get_signal(data)
                result["Stock"] = symbol
                results.append(result)

            progress.progress(
                (i + 1) / max(len(selected_stocks), 1)
            )

        if results:
            result_df = pd.DataFrame(results)

            st.dataframe(
                result_df[
                    [
                        "Stock", "Price", "RSI",
                        "Signal", "Stop Loss", "Target"
                    ]
                ],
                use_container_width=True,
                hide_index=True
            )

            buys = result_df[
                result_df["Signal"] == "BUY"
            ]

            st.subheader("Potential BUY Opportunities")
            st.dataframe(
                buys,
                use_container_width=True,
                hide_index=True
            )

            st.session_state.scan_results = results
            st.caption("Signals use daily historical candles; not live executable quotes.")

        else:
            st.warning("No market data received.")

    st.divider()

    st.subheader("Paper Trade Entry")

    stock = st.selectbox(
        "Select stock",
        stocks,
        key="trade_stock"
    )

    if st.button("Get Latest Stock Price"):
        data = get_stock_data(stock)

        if data is not None:
            signal = get_signal(data)
            st.session_state.latest_quote = {
                "Stock": stock,
                **signal
            }
        else:
            st.error("Unable to fetch stock data.")

    if "latest_quote" in st.session_state and st.session_state.latest_quote["Stock"] == stock:
        quote = st.session_state.latest_quote

        st.write(
            f"**{quote['Stock']}** | "
            f"Price: ₹{quote['Price']} | "
            f"Signal: {quote['Signal']}"
        )

        quantity = st.number_input(
            "Quantity",
            min_value=1,
            value=1
        )

        if st.button("🟢 Execute Virtual BUY", disabled=st.session_state.emergency_stop):

            daily_pnl = todays_profit()

            if st.session_state.emergency_stop:
                st.error("Emergency stop active.")
            elif daily_pnl <= -st.session_state.daily_limit:
                st.error("Daily loss limit reached.")

            elif daily_entries() >= st.session_state.max_trades:
                st.error("Daily entry limit reached.")
            elif len(todays_trades()) >= st.session_state.max_trades:
                st.error("Daily trade limit reached.")

            elif any(
                p["Stock"] == quote["Stock"]
                for p in st.session_state.positions
            ):
                st.error("This stock is already in your portfolio.")

            else:
                price = quote["Price"]
                cost = price * quantity

                max_risk_amount = (
                    st.session_state.investment *
                    st.session_state.risk_pct / 100
                )

                stop = max(
                    price * 0.97,
                    price - max_risk_amount / quantity
                )

                target = price * 1.06

                if cost + daily_spent() > st.session_state.investment:
                    st.error("Daily investment budget exceeded.")
                elif cost > st.session_state.investment:
                    st.error("Trade exceeds investment per trade.")

                elif cost > st.session_state.cash:
                    st.error("Insufficient virtual cash.")

                else:
                    st.session_state.cash -= cost

                    st.session_state.positions.append({
                        "Stock": quote["Stock"],
                        "Entry": price,
                        "Quantity": quantity,
                        "Stop Loss": round(stop, 2),
                        "Target": round(target, 2),
                        "Date": str(datetime.now(ZoneInfo("Asia/Kolkata")).date())
                    })

                    save_state()
                    st.success(f"Virtual BUY completed: {quote['Stock']}")
                    st.rerun()

with tab3:

    st.subheader("My Portfolio")

    if st.session_state.positions:

        rows = []

        for p in st.session_state.positions:
            data = get_stock_data(p["Stock"])

            current = (
                float(data["Close"].iloc[-1])
                if data is not None
                else p["Entry"]
            )

            pnl = (
                current - p["Entry"]
            ) * p["Quantity"]

            rows.append({
                "Stock": p["Stock"],
                "Entry": p["Entry"],
                "Current": round(current, 2),
                "Quantity": p["Quantity"],
                "Stop Loss": p["Stop Loss"],
                "Target": p["Target"],
                "P/L": round(pnl, 2)
            })

        st.dataframe(
            pd.DataFrame(rows),
            use_container_width=True,
            hide_index=True
        )

        if st.button("Update paper trailing stops",disabled=st.session_state.emergency_stop):
            count=0
            for pos in st.session_state.positions:
                d=get_stock_data(pos["Stock"])
                if d is not None and str(d.index[-1].date())==today_ist():
                    count+=int(trail_position(pos,get_signal(d)["Price"]))
            save_state()
            st.success(f"{count} stops raised; effective on subsequent exit checks.")
            st.rerun()
        stock_to_sell = st.selectbox(
            "Choose position to close",
            [p["Stock"] for p in st.session_state.positions]
        )

        if st.button("🔴 Close Virtual Position", disabled=st.session_state.emergency_stop):

            position = next(
                p for p in st.session_state.positions
                if p["Stock"] == stock_to_sell
            )

            data = get_stock_data(stock_to_sell)

            if data is not None:
                sell_price = float(data["Close"].iloc[-1])

                pnl = (
                    sell_price - position["Entry"]
                ) * position["Quantity"]

                st.session_state.cash += (
                    sell_price * position["Quantity"]
                )

                st.session_state.trades.append({
                    "Date": str(datetime.now(ZoneInfo("Asia/Kolkata")).date()),
                    "Stock": stock_to_sell,
                    "Buy Price": position["Entry"],
                    "Buy Date": position["Date"],
                    "Sell Price": sell_price,
                    "Quantity": position["Quantity"],
                    "Profit/Loss": round(pnl, 2)
                })

                st.session_state.positions.remove(position)
                save_state()

                st.success(f"Position closed. P/L: ₹{pnl:,.2f}")
                st.rerun()

            else:
                st.error("Unable to fetch selling price.")

    else:
        st.info("No open positions yet.")

with tab4:

    st.subheader("Completed Trades")

    if st.session_state.trades:

        history = pd.DataFrame(
            st.session_state.trades
        )

        st.download_button("Download trade history", history.to_csv(index=False),
                           "paper_trades.csv", "text/csv")
        st.dataframe(
            history,
            use_container_width=True,
            hide_index=True
        )

        st.metric(
            "Realised Profit/Loss",
            f"₹{history['Profit/Loss'].sum():,.2f}"
        )

    else:
        st.info("No completed trades yet.")


with tab5:
    st.subheader("Automatic paper trading — single cycle")
    ss = st.session_state
    st.info("Daily closing prices only; no broker orders or background execution. Run one cycle after the current day's candle is available.")
    if ss.emergency_stop:
        st.error("Emergency stop active. Resume in manual mode to enable orders.")
    elif not ss.auto_buy and not ss.auto_sell:
        st.info("Manual only: use the Stock Scanner to buy and Portfolio to sell.")
    else:
        st.write(f"Automatic BUY: {'ON' if ss.auto_buy else 'OFF'} | Automatic SELL: {'ON' if ss.auto_sell else 'OFF'}")
    symbols = st.multiselect("Auto watchlist", stocks, default=stocks[:10], key="auto_watch")
    if st.button("Run automatic paper cycle", disabled=ss.emergency_stop or not (ss.auto_buy or ss.auto_sell)):
        today = today_ist()
        log = []
        if ss.auto_sell:
            for p in list(ss.positions):
                d = get_stock_data(p["Stock"])
                if d is None or str(d.index[-1].date()) != today:
                    log.append(f"{p['Stock']}: exit skipped (missing/stale candle)")
                    continue
                q = get_signal(d)
                price = q["Price"]
                if exit_reason(p,q)!="Hold":
                    pnl = round((price-p["Entry"])*p["Quantity"], 2)
                    ss.cash = round(ss.cash + price*p["Quantity"], 2)
                    ss.trades.append({"Date": today, "Buy Date": p["Date"], "Stock": p["Stock"], "Buy Price": p["Entry"], "Sell Price": price, "Quantity": p["Quantity"], "Profit/Loss": pnl})
                    ss.positions.remove(p)
                    log.append(f"{p['Stock']}: paper SELL, P/L ₹{pnl:.2f}")
                elif trail_position(p,price):
                    log.append(f"{p['Stock']}: trailing stop raised to ₹{p['Stop Loss']:.2f}; next cycle.")
        else:
            log.append("Automatic SELL disabled.")
        if ss.auto_buy:
            market=nifty_data() if ss.market_gate else None
            if ss.market_gate and (not market or not market["bullish"] or market["date"]!=today):
                log.append("Auto BUY paused: current bullish NIFTY trend not confirmed.")
                symbols=[]
            for symbol in symbols:
                if todays_profit() <= -ss.daily_limit or daily_entries() >= ss.max_trades:
                    log.append("Daily realised-loss or entry limit reached; no new buys.")
                    break
                if any(p["Stock"] == symbol for p in ss.positions):
                    continue
                d = get_stock_data(symbol)
                if d is None or str(d.index[-1].date()) != today:
                    log.append(f"{symbol}: skipped (missing/stale candle)")
                    continue
                q = get_signal(d)
                if q["Signal"] != "BUY":
                    continue
                price = q["Price"]
                qty = int(min(max(0, ss.investment-daily_spent()), ss.cash) // price)
                if qty < 1:
                    log.append(f"{symbol}: insufficient daily budget or cash")
                    continue
                cost = round(price*qty, 2)
                if cost > ss.cash:
                    continue
                stop = max(price*.97, price-(ss.investment*ss.risk_pct/100)/qty)
                ss.cash = round(ss.cash-cost, 2)
                ss.positions.append({"Stock": symbol, "Entry": price, "Quantity": qty, "Stop Loss": round(stop, 2), "Target": round(price*1.06, 2), "Date": today})
                log.append(f"{symbol}: paper BUY {qty} @ ₹{price:.2f}")
        else:
            log.append("Automatic BUY disabled.")
        save_state()
        ss.auto_log = log
        st.rerun()
    for event in ss.get("auto_log", []):
        st.write(event)
    st.metric("Available virtual cash", f"₹{ss.cash:,.2f}")


# ---------------- BUY OPPORTUNITIES / HISTORICAL RESEARCH ----------------
def buy_condition(row):
    return (float(row["Close"]) > float(row["SMA20"]) > float(row["SMA50"])
            and 45 <= float(row["RSI"]) <= 68)

def historical_buy_stats(data, lookback=252, horizon=20):
    """Next-close entry; subsequent bars only; no overlapping test trades."""
    frame = data.iloc[:-1].copy()  # omit newest candle, which may still be forming
    start = max(0, len(frame) - lookback - horizon - 1)
    last_signal = len(frame) - horizon - 2
    outcomes, unresolved = [], 0
    i = start
    while i <= last_signal:
        if not buy_condition(frame.iloc[i]):
            i += 1
            continue
        entry_i = i + 1
        entry = float(frame.iloc[entry_i]["Close"])
        target, stop = entry * 1.06, entry * 0.97
        outcome = None
        end_i = entry_i + horizon
        for j in range(entry_i + 1, end_i + 1):
            bar = frame.iloc[j]
            # If both levels are touched, conservatively count stop first.
            if float(bar["Low"]) <= stop:
                outcome = 0
                end_i = j
                break
            if float(bar["High"]) >= target:
                outcome = 1
                end_i = j
                break
        if outcome is None:
            unresolved += 1
        else:
            outcomes.append(outcome)
        i = end_i + 1
    return {"wins": sum(outcomes), "resolved": len(outcomes),
            "unresolved": unresolved}

with tab6:
    st.subheader("🟢 BUY Opportunities")
    st.caption("Paper-trading research • Historical daily candles, not live quotes or guaranteed forecasts.")
    ss = st.session_state
    if "buy_research" not in ss:
        ss.buy_research = []
    if "buy_research_config" not in ss:
        ss.buy_research_config = None
    c1, c2, c3 = st.columns(3)
    with c1:
        min_prob = st.slider("Minimum historical target-hit rate (%)", 0, 100, 70, 5, key="buy_prob_filter")
    with c2:
        min_sample = st.number_input("Minimum resolved historical trades", 5, 100, 20, key="buy_min_sample")
    with c3:
        top_n = st.number_input("Maximum stocks displayed", 1, 50, 10, key="buy_top_n")
    buy_symbols = st.multiselect("Watchlist for BUY research", stocks,
                                default=stocks[:10], key="buy_research_symbols")
    if st.button("🔍 Find BUY Opportunities", key="run_buy_research"):
        rows, failures = [], []
        progress = st.progress(0)
        for n, symbol in enumerate(buy_symbols):
            data = get_stock_data(symbol)
            if data is None or len(data) < 280:
                failures.append(symbol)
            else:
                latest = data.iloc[-1]
                if buy_condition(latest):
                    q = get_signal(data)
                    stats = historical_buy_stats(data)
                    wins, count = stats["wins"], stats["resolved"]
                    rate = wins / count if count else None
                    budget = min(float(ss.investment), max(0.0, float(ss.cash)))
                    qty = int(budget // q["Price"])
                    cost = qty * q["Price"]
                    gain = round(qty * (q["Target"] - q["Price"]), 2)
                    loss = round(qty * (q["Price"] - q["Stop Loss"]), 2)
                    ev = round(rate * gain - (1-rate) * loss, 2) if rate is not None else None
                    rows.append({"Stock": symbol, "Price": q["Price"], "Target": q["Target"],
                                 "Stop": q["Stop Loss"], "Rate": rate, "Wins": wins,
                                 "Count": count, "Unresolved": stats["unresolved"],
                                 "Qty": qty, "Cost": round(cost,2), "Gain": gain,
                                 "Loss": loss, "EV": ev, "Date": str(data.index[-1].date())})
            progress.progress((n+1)/max(1,len(buy_symbols)))
        ss.buy_research = rows
        ss.buy_research_config = {"symbols": list(buy_symbols), "failures": failures,
                                  "at": datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y %H:%M IST")}
    config = ss.buy_research_config
    if config:
        st.caption(f"Last scan: {config['at']} • {len(config['symbols'])} selected • {len(config['failures'])} unavailable/insufficient history")
        if config["failures"]:
            with st.expander("Symbols not evaluated"):
                st.write(", ".join(config["failures"]))
        eligible = [r for r in ss.buy_research if r["Rate"] is not None
                    and r["Count"] >= min_sample and r["Rate"]*100 >= min_prob and r["Qty"] > 0]
        eligible.sort(key=lambda r: r["EV"], reverse=True)
        st.write(f"Current BUY signals found: **{len(ss.buy_research)}** | Matching filters: **{len(eligible)}**")
        if not eligible:
            st.info("No stocks match the current filters. Try a broader watchlist or inspect the excluded signals below.")
        for r in eligible[:int(top_n)]:
            with st.container(border=True):
                st.markdown(f"### 🟢 {r['Stock']}  ·  BUY")
                a,b,c = st.columns(3)
                a.metric("Last close", f"₹{r['Price']:,.2f}")
                b.metric("Historical target-hit rate", f"{r['Rate']:.1%}")
                c.metric("Expected gross value*", f"₹{r['EV']:,.2f}")
                d,e,f = st.columns(3)
                d.metric("Target (+6%)", f"₹{r['Target']:,.2f}")
                e.metric("Stop loss (−3%)", f"₹{r['Stop']:,.2f}")
                f.metric("Potential target profit", f"₹{r['Gain']:,.2f}")
                st.write(f"Paper quantity: **{r['Qty']}** | Capital: ₹{r['Cost']:,.2f} | Stop loss amount: ₹{r['Loss']:,.2f}")
                st.caption(f"Historical target hits: {r['Wins']}/{r['Count']} resolved | {r['Unresolved']} unresolved excluded | Candle: {r['Date']}")
        excluded = [r for r in ss.buy_research if r not in eligible]
        if excluded:
            with st.expander("Other BUY signals — insufficient sample or below filter"):
                st.dataframe(pd.DataFrame([{"Stock":r["Stock"],"Target-hit rate (%)":round(r["Rate"]*100,1) if r["Rate"] is not None else None,"Resolved":r["Count"],"Unresolved":r["Unresolved"]} for r in excluded]),hide_index=True,use_container_width=True)
    else:
        st.info("Select stocks and tap Find BUY Opportunities to scan.")
    st.caption("*Research estimate only: historical target hits ÷ resolved non-overlapping signals from up to 252 eligible signal bars; entry at next daily close, then up to 20 daily bars to hit target or stop. If both hit in one bar, stop wins. Unresolved trades are excluded, which can bias the rate. Expected gross value = hit rate × target gain − remaining rate × stop loss; excludes fees, taxes, slippage and gaps. Current signal uses the latest available daily close and may be delayed or incomplete. Historical adjusted prices and close-based hypothetical entries are not executable quotes. No orders are placed from this tab.")


with tab7:
    st.subheader("🏆 Today's Top 5 & Market Mood")
    st.caption("Daily-candle research; ranking is not a live recommendation.")
    watch=st.multiselect("Ranking watchlist",stocks,default=stocks[:10],key="rank_watch")
    if st.button("Rank stocks and check market"):
        rows=[]; failures=[]
        bar=st.progress(0)
        for i,sym in enumerate(watch):
            d=get_stock_data(sym)
            if d is None: failures.append(sym)
            else:
                q=get_signal(d); score,reasons=research_score(d)
                rows.append({"Stock":sym,"Score":score,"Signal":q["Signal"],"Price":q["Price"],"Target":q["Target"],"Stop":q["Stop Loss"],"Date":str(d.index[-1].date()),"Reasons":reasons})
            bar.progress((i+1)/max(1,len(watch)))
        st.session_state.research_rows=rows
        st.session_state.market_snapshot=nifty_data()
        st.session_state.research_failures=failures
    m=st.session_state.market_snapshot
    if m:
        st.metric("NIFTY 50 last close",f"₹{m['close']:,.2f}",f"{m['close']-m['mean']:+,.2f} vs 50-bar mean")
        st.write("Bullish trend" if m["bullish"] else "Non-bullish trend")
        st.caption(f"Candle: {m['date']}. This is a trend proxy, not breadth or volatility.")
    else: st.info("Run ranking to load market data, or NIFTY data is unavailable.")
    ranked=sorted([r for r in st.session_state.research_rows if r["Score"]>=st.session_state.score_min],key=lambda r:(r["Score"],r["Stock"]),reverse=True)
    if ranked:
        st.dataframe(pd.DataFrame([{k:v for k,v in r.items() if k!="Reasons"} for r in ranked[:5]]),hide_index=True,use_container_width=True)
        for r in ranked[:5]:
            with st.expander(f"{r['Stock']} — {r['Score']}/100 | {r['Signal']}"):
                for name,passed in r["Reasons"].items(): st.write(f"{'✓' if passed else '○'} {name}: {20 if passed else 0}/20")
                st.write(f"Reference ₹{r['Price']:.2f} · Target ₹{r['Target']:.2f} · Stop ₹{r['Stop']:.2f}")
                st.caption("20 daily bars is a research horizon, not a predicted holding period.")
    else: st.info("No ranked stocks yet, or none meets the score filter.")
    if st.session_state.get("research_failures"): st.caption("Unavailable: "+", ".join(st.session_state.research_failures))

with tab8:
    st.subheader("🔴 SELL Opportunities — paper holdings")
    if not st.session_state.positions: st.info("No open positions.")
    for p in st.session_state.positions:
        d=get_stock_data(p["Stock"])
        if d is None:
            st.warning(f"{p['Stock']}: no price available.")
            continue
        q=get_signal(d); pnl=(q["Price"]-p["Entry"])*p["Quantity"]
        with st.container(border=True):
            st.markdown(f"### {p['Stock']} — {exit_reason(p,q)}")
            a,b,c=st.columns(3)
            a.metric("Last close",f"₹{q['Price']:,.2f}")
            b.metric("Unrealised gross P/L",f"₹{pnl:,.2f}")
            c.metric("Stop",f"₹{p['Stop Loss']:,.2f}")
            st.write(f"Target ₹{p['Target']:,.2f} | Trend {q['Signal']} | Candle {d.index[-1].date()}")
            st.caption("Alert only; exit through Portfolio or Auto Paper.")

with tab9:
    st.subheader("📈 Paper Performance & Strategy")
    st.write("BUY: Close > SMA20 > SMA50 and RSI 45–68. SELL: Close < SMA20 and RSI <45.")
    st.write("Score: five equal 20-point factors. Target +6%; initial stop −3%. Trailing stops only rise and apply on later exit checks.")
    st.caption("Score filter applies to research ranking, not automatic orders. Auto Paper remains a manually triggered single cycle.")
    trades=st.session_state.trades
    if not trades: st.info("Complete paper trades to see performance.")
    else:
        h=pd.DataFrame(trades).copy()
        h["Date"]=pd.to_datetime(h["Date"]); h=h.sort_values("Date",kind="stable")
        pnl=pd.to_numeric(h["Profit/Loss"])
        equity=pd.concat([pd.Series([float(st.session_state.capital)]),float(st.session_state.capital)+pnl.cumsum().reset_index(drop=True)])
        draw=equity/equity.cummax()-1
        a,b,c,d=st.columns(4)
        a.metric("Gross realised P/L",f"₹{pnl.sum():,.2f}")
        b.metric("Win rate",f"{(pnl>0).mean():.1%}")
        c.metric("Closed trades",len(h))
        d.metric("Exit-to-exit drawdown",f"{draw.min():.1%}")
        a,b,c=st.columns(3)
        a.metric("Winners",(pnl>0).sum())
        b.metric("Losers",(pnl<0).sum())
        c.metric("Average trade",f"₹{pnl.mean():,.2f}")
        st.line_chart(h.set_index("Date")["Profit/Loss"].cumsum(),y_label="Cumulative gross P/L (₹)")
        monthly=h.assign(Month=h["Date"].dt.strftime("%Y-%m")).groupby("Month")["Profit/Loss"].sum()
        st.bar_chart(monthly,y_label="Monthly gross P/L (₹)")
        by_stock=h.groupby("Stock")["Profit/Loss"].sum().sort_values(ascending=False)
        st.write("Best / worst aggregate stock:",by_stock.index[0],"/",by_stock.index[-1])
        st.dataframe(by_stock.rename("Gross P/L").reset_index(),hide_index=True,use_container_width=True)
        st.caption("Excludes fees, taxes, slippage and intratrade drawdown. No NIFTY benchmark or strategy comparison implemented.")

# ---------------- FOOTER ----------------

st.divider()

st.caption(
    "AI Trader NSE 200 | Paper Trading Edition | "
    "No real-money orders are placed."
)
