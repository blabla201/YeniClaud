"""YARIS motorunun gecmiste calistirilmasi: canli yarisla birebir ayni kod (yaris.yurut), 5 yil, silinen hisseler dahil."""
import re

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
import yaris as y
from geri_test10 import cek


def mod_geri_test11():
    bit = (pd.Timestamp.now(tz=b.ET) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    evren = set()
    for d in ("active", "inactive"):
        evren |= {a["symbol"] for a in b.alpaca_paper("GET", "/v2/assets", params={"status": d, "asset_class": "us_equity"})
                  if re.fullmatch(r"[A-Z]{1,5}", a["symbol"]) and not re.fullmatch(r"[A-Z]{4}[WRUF]", a["symbol"])
                  and not y.FON_DEGIL.search(a.get("name") or "") and (d == "inactive" or a.get("exchange") in ("NASDAQ", "NYSE", "AMEX"))}
    gun, ad, (O, H, C, D) = cek(sorted(evren | {"QQQ"}), "2021-06-01", bit)
    s = np.nanmax(pd.DataFrame(D).rolling(20).median().to_numpy()[19:], axis=0) >= 2e7
    s[ad.index("QQQ")] = True
    ad = [a for a, x in zip(ad, s) if x]
    v = [m[:, s].astype(float) for m in (O, H, C, D)]
    q = ad.index("QQQ")
    for bas in (252, 257, 262, 272):                       # birkac baslangic gunu: sonuc sansa mi bagli?
        d = y.yurut({}, gun[:bas], ad, *[m[:bas] for m in v])
        d = y.yurut(d, gun, ad, *v)
        print("YARIS", gun[bas - 1], y.ozetle(d, gun, v[0], v[2], q))
        orta = gun[(bas + len(gun)) // 2]
        for k, kol in d["kol"].items():
            x = pd.DataFrame(kol["kapanan"])
            for t, p in (("ilk", x[x.giris < orta]), ("son", x[x.giris >= orta])):
                print("YARI", k, t, len(p), "net", round(p.net.mean(), 2), "ortanca", round(p.net.median(), 2), "qqq", round(p.qqq.mean(), 2), "en iyi/kotu", p.net.max(), p.net.min())
