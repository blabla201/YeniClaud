"""geri_test14'un DUZELTMESI: orada donem sonunda bitmemis son tur sayilmiyordu. Burada son tur donemin son gunundeki fiyatla degerlenir.
Kurallar, hucreler ve gecme olcusu (iki yarida da ortanca > 200 ve artida >= %75) ayni; yeni ayar yok."""
import numpy as np
import pandas as pd

import yaris as y
import geri_test14 as g


def getiri(m, O, son, H, bas, bit):
    c = {}
    for t in np.nonzero(m.any(1))[0]:
        if t < bas or t + 1 > bit:
            continue
        a, s = O[t + 1], son[min(t + H, bit)]
        ok = m[t] & np.isfinite(a) & (a > 0) & np.isfinite(s)
        if ok.sum() >= 4:
            c[t] = (s[ok] * (1 - y.KAYMA)) / (a[ok] * (1 + y.KAYMA))
    return c


def hesap(c, N, H, bas, bit, O, son, q, rng, tekrar=1000):
    gunler, out = np.array(sorted(c)), []
    for _ in range(tekrar):
        para, i, ilk = 200.0, bas + rng.integers(0, 250), None      # butun planlar ayni baslangic araligi
        while True:
            p = np.searchsorted(gunler, i)
            if p == len(gunler):
                break
            t = gunler[p]
            ilk, i = t if ilk is None else ilk, t + H
            if para > 5 * N:
                r = rng.choice(c[t], N, replace=False)
                para = max(0.0, float(((para / N - y.KOMISYON) * r - y.KOMISYON).sum()))
        out.append((para, 200 + y.net(O[ilk + 1, q], son[bit, q])))
    return np.array(out)


def rapor(gun, ad, v):
    O, _, C, D = v
    q, T = ad.index("QQQ"), len(gun)
    son, orta = pd.DataFrame(C).ffill().to_numpy(), (252 + T) // 2
    L = g.listeler(gun, C, D, q)
    print("DONEM", gun[252], gun[orta], gun[-1])
    for k, m in L.items():
        for H in (120, 250):
            for N in (1, 2, 4):
                s, ok = [], True
                for ad_, bas, bit in (("tum", 252, T - 1), ("ilk", 252, orta), ("son", orta, T - 1)):
                    x = hesap(getiri(m, O, son, H, bas, bit), N, H, bas, bit, O, son, q, np.random.default_rng(N * 100 + H))
                    arti = 100 * (x[:, 0] > 200).mean()
                    ok &= ad_ == "tum" or (np.median(x[:, 0]) > 200 and arti >= 75)
                    s.append(f"{ad_}: ortanca {np.median(x[:, 0]):5.0f}$ (%10 {np.percentile(x[:, 0], 10):4.0f}, %90 {np.percentile(x[:, 0], 90):5.0f}) arti %{arti:3.0f} QQQ {np.median(x[:, 1]):5.0f}$ gecen %{100 * (x[:, 0] > x[:, 1]).mean():3.0f}")
                print(f"PLAN2 {k:38s} N={N} H={H} {'GECTI' if ok else 'KALDI'} | " + " | ".join(s))
    m = L["buyuk 100 icinde en guclu 20 (12 ay)"]
    for t in np.nonzero(m.any(1))[0]:
        if t < T - 260 or t + 1 >= T:
            continue
        r = 100 * (son[-1, m[t]] / O[t + 1, m[t]] - 1)
        e = np.argsort(r)
        ad_l = [ad[j] for j in np.nonzero(m[t])[0]]
        b100 = L["buyuk 100 rastgele"][t]
        print(f"SONTUR {gun[t]} liste ort {np.nanmean(r):+.0f}% ortanca {np.nanmedian(r):+.0f}% | buyuk 100 ort {100 * np.nanmean(son[-1, b100] / O[t + 1, b100] - 1):+.0f}% | QQQ {100 * (son[-1, q] / O[t + 1, q] - 1):+.0f}% | en kotu {[(ad_l[i], round(float(r[i]))) for i in e[:3]]} en iyi {[(ad_l[i], round(float(r[i]))) for i in e[-3:]]}")


def mod_geri_test16():
    g.rapor = rapor
    g.mod_geri_test14()
