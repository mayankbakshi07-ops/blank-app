
import streamlit as st
import pandas as pd
import yfinance as yf
import requests
import json
from pathlib import Path
from datetime import date, datetime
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
    st.session_state.cash = 100000.0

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
                "max_trades", "investment", "risk_pct")}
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
            period="6mo",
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
    today = date.today()
    return [
        t for t in st.session_state.trades
        if t["Date"] == str(today)
    ]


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


# ---------------- DASHBOARD ----------------

tab1, tab2, tab3, tab4 = st.tabs([
    "🏠 Dashboard",
    "🔍 Stock Scanner",
    "💼 Portfolio",
    "📊 Trade History"
])

with tab1:

    st.subheader("Trading Dashboard")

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

        if st.button("🟢 Execute Virtual BUY"):

            daily_pnl = todays_profit()

            if daily_pnl <= -st.session_state.daily_limit:
                st.error("Daily loss limit reached.")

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

                if cost > st.session_state.investment:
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
                        "Date": str(date.today())
                    })

                    save_state()
                    st.success(
                        f"Virtual BUY completed: {quote['Stock']}"
                    )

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

        stock_to_sell = st.selectbox(
            "Choose position to close",
            [p["Stock"] for p in st.session_state.positions]
        )

        if st.button("🔴 Close Virtual Position"):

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
                    "Date": str(date.today()),
                    "Stock": stock_to_sell,
                    "Buy Price": position["Entry"],
                    "Sell Price": sell_price,
                    "Quantity": position["Quantity"],
                    "Profit/Loss": round(pnl, 2)
                })

                st.session_state.positions.remove(position)
                save_state()

                st.success(
                    f"Position closed. P/L: ₹{pnl:,.2f}"
                )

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

# ---------------- FOOTER ----------------

st.divider()

st.caption(
    "AI Trader NSE 200 | Paper Trading Edition | "
    "No real-money orders are placed."
)
