1
2
3
4
5
6
7
8
9
10
11
12
13
14
15
16
17
18
19
20
21
22
23
24
25
26
27
28
29
30
31
32
33
34
35
36
37
38
39
40
41
42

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
