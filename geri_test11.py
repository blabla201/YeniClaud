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
    y.isaretler = lambda *a: {k: m.copy() for k, m in aday.items()}
    sonuc, grup, t0 = {}, {}, time.time()
    for z in range(tuz):
        y._karma = lambda g, s, z=z: hashlib.md5(f"{z}|{g}{s}".encode()).hexdigest()
        d = y.yurut({}, gun[:bas], ad, *[m[:bas] for m in v]) if z == 0 else {"surum": y.SURUM, "baslangic": gun[bas - 1], "son_gun": gun[bas - 1],
                                                                             "kol": {k: {"bekleyen": [], "acik": [], "kapanan": []} for k in y.GUNLUK_YENI}}
        d = y.yurut(d, gun, ad, *v)
        for k, kol in d["kol"].items():
            n, qq = np.array([p["net"] for p in kol["kapanan"]]), np.array([p["qqq"] for p in kol["kapanan"]])
            sonuc.setdefault(k, []).append((n.mean(), qq.mean()))
            for i in range(0, len(n) - 29, 30):
                a, c = n[i:i + 30].mean(), qq[i:i + 30].mean()
                grup.setdefault(k, []).append(a > 0 and a > c)
    print("SURE sans", round(time.time() - t0))
    for k, l in sonuc.items():
        a = np.array(l)
        f = a[:, 0] - a[:, 1]
        print(f"SANS {k} {tuz} secim: net ort {a[:, 0].mean():+.2f} (%5 {np.percentile(a[:, 0], 5):+.2f}, %95 {np.percentile(a[:, 0], 95):+.2f}) "
              f"QQQ'dan fark ort {f.mean():+.2f} (%5 {np.percentile(f, 5):+.2f}, %95 {np.percentile(f, 95):+.2f}) QQQ'yu gecen secim %{100 * (f > 0).mean():.0f}; "
              f"30 islemlik gruplarda 'basarili' cikma %{100 * np.mean(grup[k]):.0f}")
