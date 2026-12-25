import os, sqlite3, json, time, math
from datetime import datetime, time as clock
from zoneinfo import ZoneInfo
import yfinance as yf
from pg_adapter import pg_connect

DB=os.getenv("PAPER_DB","paper_engine.sqlite3")
TZ=ZoneInfo("Asia/Kolkata")
WATCH=["RELIANCE.NS","TCS.NS","SBIN.NS","INFY.NS","ICICIBANK.NS","HDFCBANK.NS","LT.NS","ITC.NS","AXISBANK.NS","BHARTIARTL.NS"]
def connect():
    c=pg_connect()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS controls(id INTEGER PRIMARY KEY CHECK(id=1), buy INTEGER, sell INTEGER, halt INTEGER);
    INSERT OR IGNORE INTO controls VALUES(1,0,0,0);
    CREATE TABLE IF NOT EXISTS account(id INTEGER PRIMARY KEY CHECK(id=1), cash REAL);
    INSERT OR IGNORE INTO account VALUES(1,100000);
    CREATE TABLE IF NOT EXISTS positions(symbol TEXT PRIMARY KEY, qty INTEGER, entry REAL, stop REAL, target REAL, day TEXT);
    CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, day TEXT, side TEXT, symbol TEXT, qty INTEGER, price REAL, pnl REAL);
    CREATE TABLE IF NOT EXISTS status(id INTEGER PRIMARY KEY CHECK(id=1), last_scan TEXT, message TEXT);
    INSERT OR IGNORE INTO status VALUES(1,NULL,'Not started');
    CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), budget REAL, max_trades INTEGER, loss_limit REAL);
    INSERT OR IGNORE INTO config VALUES(1,10000,5,1000);
    """); c.commit(); return c

def quote(symbol):
    h=yf.Ticker(symbol).history(period="1mo", interval="5m", auto_adjust=True)
    if h.empty or len(h)<2: return None
    t=h.index[-1].to_pydatetime().astimezone(TZ)
    age=(datetime.now(TZ)-t).total_seconds()
    if not 0<=age<=900: return None
    price,prev=float(h.Close.iloc[-1]),float(h.Close.iloc[-2])
    if not all(math.isfinite(v) and v>0 for v in (price,prev)): return None
    return price,t,prev

def cycle():
    now=datetime.now(TZ); day=now.date().isoformat()
    c=connect()
    lock=c.execute("SELECT pg_try_advisory_lock(20261225) AS locked").fetchone()
    if not lock["locked"]:
        c.close(); return
    ctrl=c.execute("SELECT * FROM controls").fetchone()
    if ctrl["halt"] or not(ctrl["buy"] or ctrl["sell"]):
        c.execute("UPDATE status SET last_scan=?,message=? WHERE id=1",(now.isoformat(),"Paused")); c.commit(); return
    # Weekday and market hours only; exchange holidays not independently checked.
    if now.weekday()>4 or not(clock(9,15)<=now.time()<=clock(15,30)):
        return
    syms=set(WATCH)|{r["symbol"] for r in c.execute("SELECT symbol FROM positions")}
    quotes={}
    for sym in sorted(syms):
        try:
            q=quote(sym)
            if q: quotes[sym]=q
        except Exception: pass
    c.execute("BEGIN IMMEDIATE")
    ctrl=c.execute("SELECT * FROM controls").fetchone()
    cfg=c.execute("SELECT * FROM config").fetchone()
    logs=[]
    if ctrl["halt"]: c.rollback(); return
    if ctrl["sell"]:
        for p in c.execute("SELECT * FROM positions").fetchall():
            if p["symbol"] not in quotes: continue
            price=quotes[p["symbol"]][0]
            if price<=p["stop"] or price>=p["target"]:
                pnl=round((price-p["entry"])*p["qty"],2)
                c.execute("UPDATE account SET cash=cash+? WHERE id=1",(price*p["qty"],))
                c.execute("INSERT INTO trades(day,side,symbol,qty,price,pnl) VALUES(?,?,?,?,?,?)",(day,"SELL",p["symbol"],p["qty"],price,pnl))
                c.execute("DELETE FROM positions WHERE symbol=?",(p["symbol"],))
                logs.append("SELL "+p["symbol"])
    if ctrl["buy"]:
        for sym in WATCH:
            if sym not in quotes: continue
            price,t,prev=quotes[sym]
            # Momentum example: latest close above prior close by at least 0.2%.
            if price<prev*1.002: continue
            count,spent,pnl=c.execute("SELECT COALESCE(SUM(CASE WHEN side='BUY' THEN 1 ELSE 0 END),0) AS buy_count,COALESCE(SUM(CASE WHEN side='BUY' THEN qty*price ELSE 0 END),0) AS spent,COALESCE(SUM(pnl),0) AS pnl FROM trades WHERE day=?",(day,)).fetchone()
            if count>=cfg["max_trades"] or pnl<=-cfg["loss_limit"]: break
            if c.execute("SELECT 1 FROM positions WHERE symbol=?",(sym,)).fetchone(): continue
            cash=c.execute("SELECT cash FROM account WHERE id=1").fetchone()[0]
            qty=int(min(cash,max(0,cfg["budget"]-spent))//price)
            if qty<1: continue
            c.execute("UPDATE account SET cash=cash-? WHERE id=1",(qty*price,))
            c.execute("INSERT INTO positions VALUES(?,?,?,?,?,?)",(sym,qty,price,round(price*.97,2),round(price*1.06,2),day))
            c.execute("INSERT INTO trades(day,side,symbol,qty,price,pnl) VALUES(?,?,?,?,?,0)",(day,"BUY",sym,qty,price))
            logs.append("BUY "+sym)
    c.execute("UPDATE status SET last_scan=?,message=? WHERE id=1",(datetime.now(TZ).isoformat(),f"Quotes {len(quotes)}/{len(syms)}; "+(", ".join(logs) or "No orders")))
    c.commit(); c.close()

if __name__=="__main__":
    c=connect(); c.close()
    cycle()
