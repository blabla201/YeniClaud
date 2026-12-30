"""Verilen sembol/gunlerin 1 dk barlarini loga yazar (inceleme icin)."""
import pandas as pd

import nasdaq_swing_bot as b

ISTEK = [("2026-12-29", "SPRC", "08:30", "11:00"), ("2026-12-29", "SEED", "08:30", "11:00"), ("2026-12-29", "SNTI", "08:00", "11:00"),
         ("2026-12-29", "YDDL", "09:20", "12:00"), ("2026-12-30", "OBAI", "08:00", "11:00"), ("2026-12-30", "CYCU", "04:00", "19:59"),
         ("2026-12-30", "DAIC", "15:30", "19:59"), ("2026-12-30", "WHLR", "15:30", "19:59")]


def mod_geri_test9():
    for gun, s, a, z in ISTEK:
        u = lambda t: pd.Timestamp(f"{gun} {t}", tz=b.ET).tz_convert("UTC")
        son = min(u(z), pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=17))
        d, hata = b.alpaca_barlar([s], "1Min", u(a).strftime("%Y-%m-%dT%H:%M:%SZ"), son.strftime("%Y-%m-%dT%H:%M:%SZ"), feed="sip")
        x = d.get(s)
        print("VERI", gun, s, hata, 0 if x is None else len(x))
        for t, r in (x if x is not None else pd.DataFrame()).iterrows():
            print("BAR", s, gun, t.tz_convert(b.ET).strftime("%H:%M"), *(round(float(r[k]), 4) for k in ("Open", "High", "Low", "Close")), int(r["Volume"]))
