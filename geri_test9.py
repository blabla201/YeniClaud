"""Verilen sembol/gunlerin 1 dk barlarini loga yazar (inceleme icin)."""
import pandas as pd

import nasdaq_swing_bot as b

ISTEK = [(g, s, "16:00", "19:59") for g in ("2026-12-23", "2026-12-28", "2026-12-29") for s in ("DAIC", "WHLR")] + [("2026-12-30", "CYCU", "16:00", "19:59")]


def mod_geri_test9():
    for gun, s, a, z in ISTEK:
        u = lambda t: pd.Timestamp(f"{gun} {t}", tz=b.ET).tz_convert("UTC")
        son = min(u(z), pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=17))
        d, hata = b.alpaca_barlar([s], "1Min", u(a).strftime("%Y-%m-%dT%H:%M:%SZ"), son.strftime("%Y-%m-%dT%H:%M:%SZ"), feed="sip")
        x = d.get(s)
        print("VERI", gun, s, hata, 0 if x is None else len(x))
        for t, r in (x if x is not None else pd.DataFrame()).iterrows():
            print("BAR", s, gun, t.tz_convert(b.ET).strftime("%H:%M"), *(round(float(r[k]), 4) for k in ("Open", "High", "Low", "Close")), int(r["Volume"]))
