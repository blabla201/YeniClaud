"""Canli yarisla birebir ayni motor (yaris.yurut), 10 yil. geri_test12 ile ayni sayilari vermeli: guclu n=3078 +6,58; guclu120 n=2241 +14,36."""
import re
import time

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
import yaris as y
from geri_test12 import cek


def mod_geri_test13():
    t0 = time.time()
    bit = (pd.Timestamp.now(tz=b.ET) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    evren = set()
    for d in ("active", "inactive"):
        evren |= {a["symbol"] for a in b.alpaca_paper("GET", "/v2/assets", params={"status": d, "asset_class": "us_equity"})
                  if re.fullmatch(r"[A-Z]{1,5}", a["symbol"]) and not re.fullmatch(r"[A-Z]{4}[WRUF]", a["symbol"])
                  and not y.FON_DEGIL.search(a.get("name") or "") and (d == "inactive" or a.get("exchange") in ("NASDAQ", "NYSE", "AMEX"))}
    ad = sorted(evren | {"QQQ"})
    gun, M = cek(ad, "2016-01-04", bit)
    s = np.nanmax(np.nan_to_num(pd.DataFrame(M[3]).rolling(20).median().to_numpy()[19:]), axis=0) >= 2e7
    s[ad.index("QQQ")] = True
    ad = [a for a, k in zip(ad, s) if k]
    v = [m[:, s].astype(float) for m in M]
    del M
    denetle(gun, ad, v, t0)


def denetle(gun, ad, v, t0=0, bas=252):
    q = ad.index("QQQ")
    d = y.yurut({}, gun[:bas], ad, *[m[:bas] for m in v])
    d = y.yurut(d, gun, ad, *v)
    print("MOTOR", y.ozetle(d, gun, v[0], v[2], q), "SURE", round(time.time() - t0))
    for k, kol in d["kol"].items():
        ay, n, sonuc = sorted({p["giris"][:7] for p in kol["kapanan"]}), y.BASARI_AY[k], []
        for a in range(len(ay) - n):                      # yaris o ay baslasaydi karar ne olurdu?
            sonuc.append(y.karar({"kapanan": [p for p in kol["kapanan"] if p["giris"][:7] >= ay[a]], "acik": []}, k)[2])
        print("MOTOR pencere", k, {x: sonuc.count(x) for x in set(sonuc)}, "durdu", sum(p["neden"] == "işlem durdu" for p in kol["kapanan"]))
