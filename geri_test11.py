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
    sans(gun, ad, v, q)


def sans(gun, ad, v, q, tuz=200):
    """Sonuc secim sansi mi? 1) tum adaylarin ortalamasi, 2) ayni yaris farkli rastgele secimlerle, 3) 30 islemlik basari kurali ne siklikta gecilir."""
    import hashlib
    import time
    O, H, C, D = v
    aday = y.isaretler(gun, *v)
    son = pd.DataFrame(C).ffill().to_numpy()
    bas = 252
    for k, m in aday.items():
        m[:, q] = False
        out = []
        for j in np.nonzero(m.any(0))[0]:
            bitis = -1
            for t in np.nonzero(m[:, j])[0]:
                if t < bas - 1 or t < bitis or t + y.TUTMA >= len(gun) or not (np.isfinite(O[t + 1, j]) and O[t + 1, j] > 0):
                    continue
                bitis = t + y.TUTMA
                out.append((gun[t][:7], y.net(O[t + 1, j], son[bitis, j]), y.net(O[t + 1, q], C[bitis, q])))
        x = pd.DataFrame(out, columns=["ay", "net", "qqq"])
        x["fark"] = x.net - x.qqq
        a = x.groupby("ay").fark.mean()
        orta = sorted(x.ay.unique())[x.ay.nunique() // 2]
        print(f"TUM {k} n={len(x)} net {x.net.mean():+.2f} ortanca {x.net.median():+.2f} qqq {x.qqq.mean():+.2f} fark {x.fark.mean():+.2f} "
              f"yarilar {x.fark[x.ay < orta].mean():+.2f}/{x.fark[x.ay >= orta].mean():+.2f} aylik fark {a.mean():+.2f} t={a.mean() / (a.std() / len(a) ** .5):.2f} "
              f"QQQ'yu gecen %{100 * (x.fark > 0).mean():.0f} en iyi 10 islem cikarilinca {x.net.sort_values()[:-10].mean():+.2f}")
    t0 = time.time()
    d = y.yurut({}, gun[:bas], ad, *[m[:bas] for m in v])
    d = y.yurut(d, gun, ad, *v)
    print("MOTOR", round(time.time() - t0), "sn", y.ozetle(d, gun, O, C, q))
    for k, kol in d["kol"].items():
        kap, ay = kol["kapanan"], sorted({p["giris"][:7] for p in kol["kapanan"]})
        gec = [0, 0]
        for a in range(len(ay) - 11):                          # her 12 aylik pencere canli yaris olsaydi ne derdi?
            z = [p for p in kap if ay[a] <= p["giris"][:7] <= ay[a + 11]]
            n, t = y.fark_gucu(z)
            o = np.mean([p["net"] for p in z])
            gec[0] += len(z) >= y.BASARI_ISLEM and n >= y.BASARI_AY and o > 0 and t >= y.BASARI_T
            gec[1] += 1
        print("MOTOR pencere", k, f"{gec[0]}/{gec[1]} pencerede basarili")
