"""Teshis: Yahoo gunluk verisinde bugunun hacmi (bildirim gondermez)."""
import pandas as pd, yfinance as yf
pd.set_option("display.width", 200)
S = ["SKIL", "LIDR", "MB", "SEGG", "AAPL"]
d = yf.download(S, period="1mo", interval="1d", group_by="ticker", auto_adjust=True, threads=True, progress=False)
for s in S:
    print("==", s); print(d[s].tail(4).to_string())
for s in S[:3]:
    h = yf.Ticker(s).history(period="5d", interval="1d")
    print("== history", s); print(h.tail(3)[["Open", "High", "Low", "Close", "Volume"]].to_string())
    m = yf.Ticker(s).history(period="1d", interval="5m")
    print("   5m bar toplami bugun:", int(m["Volume"].sum()), "bar:", len(m))
