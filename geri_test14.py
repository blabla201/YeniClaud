"""200 $ ILE NASIL ALINMALI? Kurallar sonuc GORULMEDEN yazildi (31.12.2026).
Gercek kullanim taklidi: 200 $ N hisseye bolunur, H islem gunu tutulur, satilir, o gunku listeden yeniden alinir. Her alis ve satis 1,5 $ + %0,1.
Listeden secim rastgele (en iyisini bilmek mumkun degil), baslangic gunu rastgele, 1000 deneme. QQQ ayni gunlerde alinip tutulur.
Butun hucreler yazdirilir. KARAR: iki yarida da ortanca > 200 $ VE denemelerin en az %75'i 200 $ ustunde olan en sade hucre."""
import re
import time

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
import yaris as y
from geri_test12 import cek


def listeler(gun, C, D, q):
    T = len(gun)
    d20 = pd.DataFrame(D).rolling(20).median().shift(1).to_numpy()
    likit = (d20 >= 2e7) & np.isfinite(C) & (C >= 5)
    likit[:, q] = False
    vol = pd.DataFrame(C).pct_change(fill_method=None).rolling(60).std().to_numpy()
    aybasi = np.array([i > 0 and gun[i][:7] != gun[i - 1][:7] for i in range(T)])[:, None]
    m6, m12 = np.full(C.shape, np.nan), np.full(C.shape, np.nan)
    m6[147:] = C[126:T - 21] / C[:T - 147] - 1
    m12[252:] = C[231:T - 21] / C[:T - 252] - 1
    sira = lambda x, k: pd.DataFrame(np.where(k, x, np.nan)).rank(axis=1, ascending=False).to_numpy()
    buyuk = sira(d20, likit) <= 100                        # gunluk islem hacmi en buyuk 100 hisse
    return {"rastgele likit": likit & aybasi, "guclu 50 (6 ay)": (sira(m6, likit) <= 50) & aybasi,
            "sakin+guclu 50 (12 ay)": (sira(m12, likit & (vol < .03)) <= 50) & aybasi,
            "buyuk 100 rastgele": buyuk & aybasi, "buyuk 100 icinde en guclu 20 (12 ay)": (sira(m12, buyuk) <= 20) & aybasi}


def getiri(m, O, son, H, bas, bit):
    """Her karar gunu icin adaylarin H gunluk brut carpanlari."""
    g = {}
    for t in np.nonzero(m.any(1))[0]:
        if t < bas or t + H >= bit:
            continue
        a, s = O[t + 1], son[t + H]
        ok = m[t] & np.isfinite(a) & (a > 0) & np.isfinite(s)
        if ok.sum() >= 4:
            g[t] = (s[ok] * (1 - y.KAYMA)) / (a[ok] * (1 + y.KAYMA))
    return g


def hesap(g, N, H, bas, O, son, q, rng, tekrar=1000):
    gunler, sonuc = np.array(sorted(g)), []
    for _ in range(tekrar):
        para, i, ilk, bitis = 200.0, bas + rng.integers(0, H), None, None
        while True:
            p = np.searchsorted(gunler, i)
            if p == len(gunler):
                break
            t = gunler[p]
            ilk, bitis, i = ilk if ilk is not None else t, t + H, t + H
            if para > 5 * N:                                # bundan azi ile islem anlamsiz
                r = rng.choice(g[t], N, replace=False)
                para = max(0.0, float(((para / N - y.KOMISYON) * r - y.KOMISYON).sum()))
        if ilk is not None:
            sonuc.append((para, 200 + y.net(O[ilk + 1, q], son[bitis, q])))
    return np.array(sonuc)


def rapor(gun, ad, v):
    O, _, C, D = v
    q, T = ad.index("QQQ"), len(gun)
    son, orta = pd.DataFrame(C).ffill().to_numpy(), (252 + len(gun)) // 2
    print("DONEM", gun[252], gun[orta], gun[-1])
    for k, m in listeler(gun, C, D, q).items():
        for H in (120, 250):
            parca = {"tum": getiri(m, O, son, H, 252, T), "ilk": getiri(m, O, son, H, 252, orta), "son": getiri(m, O, son, H, orta, T)}
            for N in (1, 2, 4):
                s = []
                for ad_, bas in (("tum", 252), ("ilk", 252), ("son", orta)):
                    x = hesap(parca[ad_], N, H, bas, O, son, q, np.random.default_rng(N * 100 + H))
                    s.append(f"{ad_}: ortanca {np.median(x[:, 0]):5.0f}$ (%10 {np.percentile(x[:, 0], 10):4.0f}, %90 {np.percentile(x[:, 0], 90):5.0f}) arti %{100 * (x[:, 0] > 200).mean():3.0f} QQQ {np.median(x[:, 1]):5.0f}$ gecen %{100 * (x[:, 0] > x[:, 1]).mean():3.0f}")
                print(f"PLAN {k:38s} N={N} H={H} | " + " | ".join(s))


def mod_geri_test14():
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
    # fon denetimi: buyuk 100'e fon/ETF karisti mi?
    son_l = listeler(gun, v[2], v[3], ad.index("QQQ"))["buyuk 100 icinde en guclu 20 (12 ay)"]
    for t in np.nonzero(son_l.any(1))[0][[0, len(np.nonzero(son_l.any(1))[0]) // 2, -1]]:
        print("ORNEK", gun[t], [ad[j] for j in np.nonzero(son_l[t])[0]])
    rapor(gun, ad, v)
    print("SURE", round(time.time() - t0))
