"""Fetch weekly adjusted closes from Yahoo Finance for the hedge comparison (7 Dec 2026, exploratory).
Run on a machine that can reach query1.finance.yahoo.com:  python scripts/fetch_hedge_prices.py
Writes data/trading/hedges_2026-12-07/yahoo_hedges_weekly_adjclose.csv (bar_date = Yahoo weekly bar date, one column per
ticker, adjusted close) and a log of tickers that returned nothing. Standard library only."""
import json, os, time, urllib.request, urllib.parse, datetime as dt
TICKERS = [
    # Japan: broad indices and index ETFs
    "^N225", "1321.T", "1306.T", "1348.T", "1305.T", "1311.T", "1591.T", "1593.T", "1308.T", "2516.T", "1563.T", "1312.T",
    "NIY=F", "NKD=F", "EWJ", "DXJ", "HEWJ", "SCJ", "JPXN",
    # Japan: TOPIX-17 sector ETFs (NEXT FUNDS 1617-1633)
    "1617.T", "1618.T", "1619.T", "1620.T", "1621.T", "1622.T", "1623.T", "1624.T", "1625.T", "1626.T", "1627.T", "1628.T",
    "1629.T", "1630.T", "1631.T", "1632.T", "1633.T",
    # Korea
    "^KS11", "^KS200", "^KQ11", "069500.KS", "229200.KS", "232080.KQ", "139240.KS", "139230.KS", "EWY",
    # India
    "^NSEI", "^CRSLDX", "^NSEMDCP50", "NIFTY_MIDCAP_100.NS", "^CNXSC", "^CNX100", "^CNXINFRA", "^CNXMETAL", "^CNXAUTO",
    "^CNXENERGY", "^CNXIT", "NIFTYBEES.NS", "JUNIORBEES.NS", "MID150BEES.NS", "INFRABEES.NS", "INDA", "SMIN",
    # Regional / global, copper, FX
    "AAXJ", "EEM", "ACWI", "VPL", "EPP", "URTH", "VEA", "HG=F", "COPX", "JPY=X", "KRW=X", "INR=X",
]
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "data", "trading", "hedges_2026-12-07"); os.makedirs(OUT, exist_ok=True)
p1 = int(dt.datetime(2012, 1, 1).timestamp()); p2 = int(time.time())
data, missing = {}, []
for tk in TICKERS:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(tk)}?period1={p1}&period2={p2}&interval=1wk&events=div%2Csplit"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        j = json.load(urllib.request.urlopen(req, timeout=30))["chart"]["result"][0]
        ts = j["timestamp"]; ind = j["indicators"]
        px = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0]["close"]
        tz = j["meta"].get("gmtoffset", 0)
        s = {dt.datetime.utcfromtimestamp(t + tz).date().isoformat(): v for t, v in zip(ts, px) if v is not None}
        if len(s) < 20: raise ValueError("too few bars")
        data[tk] = s; print(f"ok   {tk:22s} {len(s)} bars from {min(s)}")
    except Exception as e:
        missing.append(f"{tk}\t{e}"); print(f"FAIL {tk:22s} {e}")
    time.sleep(0.4)
dates = sorted({d for s in data.values() for d in s})
with open(os.path.join(OUT, "yahoo_hedges_weekly_adjclose.csv"), "w") as f:
    f.write("bar_date," + ",".join(data) + "\n")
    for d in dates: f.write(d + "," + ",".join("" if s.get(d) is None else repr(s[d]) for s in data.values()) + "\n")
open(os.path.join(OUT, "yahoo_hedges_missing.txt"), "w").write("\n".join(missing) + "\n")
print(f"saved {len(data)} tickers, {len(dates)} weeks; {len(missing)} missing")
