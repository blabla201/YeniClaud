"""10 YILLIK HISSE SINAVI. Kurallar sonuc GORULMEDEN yazildi (31.12.2026), sonuca bakip degistirilmez.
Onceki testler 2021-06 sonrasini kullandi; 2016-2022/05 bu kurallar icin hic gorulmemis donem ("YENI"), sonrasi "ESKI".
Karar kapanista, alis ertesi acilista, 200 $'lik islem, 3 $ komisyon + yonde %0,1. Borsadan silinenler dahil.
GECME OLCUSU: iki donemde de net arti VE butun donemde aylik net t >= 2.5 (6 kural denendigi icin 2 yetmez)."""
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
import yaris as y
from geri_test10 import _al

SINIR = "2022-06-01"


def cek(sem, bas, bit, n=100):
    """Dogrudan matrise yazar: 10 yillik veriyi listede tutmak bellegi doldurur."""
    gun = [g.strftime("%Y-%m-%d") for g in pd.bdate_range(bas, bit)]
    yer, sut = {g: i for i, g in enumerate(gun)}, {s: j for j, s in enumerate(sem)}
    M = np.full((4, len(gun), len(sem)), np.nan, dtype=np.float32)
    kilit, hata = threading.Lock(), []

    def grup(liste):
        tok = None
        while True:
            prm = {"symbols": ",".join(liste), "timeframe": "1Day", "start": bas, "end": bit, "limit": 10000, "feed": "sip", "adjustment": "all"}
            if tok:
                prm["page_token"] = tok
            j = _al(prm)
            with kilit:
                for s, l in (j.get("bars") or {}).items():
                    for x in l:
                        i = yer.get(x["t"][:10])
                        if i is not None:
                            M[:, i, sut[s]] = x["o"], x["h"], x["c"], x["c"] * x["v"]
            tok = j.get("next_page_token")
            if not tok:
                return
    with ThreadPoolExecutor(6) as ex:
        for f in [ex.submit(grup, sem[i:i + n]) for i in range(0, len(sem), n)]:
            try:
                f.result()
            except Exception as e:
                hata.append(str(e)[:100])
    dolu = np.isfinite(M[2]).any(1)                       # tatiller
    print(f"VERI {int(np.isfinite(M[2]).any(0).sum())} sembol, {int(dolu.sum())} gun, hatali grup {len(hata)} {hata[:2]}")
    return [g for g, d in zip(gun, dolu) if d], M[:, dolu]


def kurallar(gun, O, H, C, D, q):
    T, N = C.shape
    df = pd.DataFrame(C)
    e = y.isaretler(gun, O, H, C, D)
    d20 = pd.DataFrame(D).rolling(20).median().shift(1).to_numpy()
    likit = (d20 >= 2e7) & np.isfinite(C) & (C >= 5)
    vol = df.pct_change(fill_method=None).rolling(60).std().to_numpy()
    aybasi = np.array([i > 0 and gun[i][:7] != gun[i - 1][:7] for i in range(T)])[:, None]
    yukselis = (df[q] > df[q].rolling(200).mean()).to_numpy()[:, None]
    yil = np.full(C.shape, np.nan)
    yil[252:] = C[231:T - 21] / C[:T - 252] - 1           # 12 ay, son ay haric
    sakin_sira = pd.DataFrame(np.where(likit & (vol < .03), yil, np.nan)).rank(axis=1, ascending=False).to_numpy()
    on = np.vstack([np.full((1, N), np.nan), C[:-1]])
    gap = likit & (vol < .03) & (O / on - 1 >= .08) & (D >= 3 * d20) & (C >= O)
    rng = np.random.default_rng(1)
    k = {"0 rastgele likit (kontrol)": (likit & aybasi & (rng.random(C.shape) < .05), 60),
         "1 guclu 50, 60 gun": (e["guclu"], 60),
         "2 guclu 50, yalniz piyasa yukselirken": (e["guclu"] & yukselis, 60),
         "3 guclu 50, 120 gun": (e["guclu"], 120),
         "4 sakin ve guclu 50 (12 ay), 60 gun": ((sakin_sira <= 50) & aybasi, 60),
         "5 sakin zirve, 60 gun": (e["zirve"], 60),
         "6 iyi haberle bosluk, sakin, 60 gun": (gap, 60)}
    for m, _ in k.values():
        m[:, q] = False
        m[:252] = False
    return k


def nw_t(a, gec):
    """Tutma suresi aylari astigi icin aylar birbirine benzer: Newey-West t degeri."""
    a = np.asarray(a, float)
    e = a - a.mean()
    v = e @ e
    for l in range(1, min(gec, len(a) - 1) + 1):
        v += 2 * (1 - l / (gec + 1)) * (e[l:] @ e[:-l])
    return a.mean() / (v ** .5 / len(a)) if v > 0 else 0.0


def olc(gun, O, C, son, m, tut, q):
    out = []
    for j in np.nonzero(m.any(0))[0]:
        bitis = -1
        for t in np.nonzero(m[:, j])[0]:
            if t < bitis or t + tut >= len(gun) or not (np.isfinite(O[t + 1, j]) and O[t + 1, j] > 0):
                continue
            bitis = t + tut
            out.append((t, y.net(O[t + 1, j], son[bitis, j]), y.net(O[t + 1, q], son[bitis, q])))
    x = pd.DataFrame(out, columns=["t", "net", "qqq"])
    x["ay"] = [gun[t][:7] for t in x.t]
    return x


def hesap(x, tut, T, bas, rng, tekrar=2000):
    """Gercek kullanim: 200 $, ayni anda TEK hisse, gunun adaylarindan rastgele biri; para bitince (<20 $) durur."""
    gunler, grup = np.sort(x.t.unique()), {t: g.net.to_numpy() / 200 for t, g in x.groupby("t")}
    sonlar = []
    for _ in range(tekrar):
        para, i = 200.0, bas
        while para > 20:
            p = np.searchsorted(gunler, i)
            if p == len(gunler):
                break
            t = gunler[p]
            r = rng.choice(grup[t]) + 3 / 200               # komisyon oransal degil: geri ekleyip sabit dus
            para = para * (1 + r) - 3
            i = t + tut
        sonlar.append(para)
    return np.array(sonlar)


def rapor(gun, v, q):
    O, H, C, D = v
    son = pd.DataFrame(C).ffill().to_numpy()
    rng = np.random.default_rng(7)
    print("DONEM", gun[252], gun[-1], "QQQ 200 $ ->", round(200 + y.net(O[253, q], son[-1, q])))
    for ad, (m, tut) in kurallar(gun, O, H, C, D, q).items():
        x = olc(gun, O, C, son, m, tut, q)
        if len(x) < 60:
            print("SINAV", ad, "az islem", len(x))
            continue
        a, gec = x.groupby("ay")[["net", "qqq"]].mean(), tut // 21
        yeni, eski = x[x.ay < SINIR[:7]], x[x.ay >= SINIR[:7]]
        t = nw_t(a.net, gec)
        ok = yeni.net.mean() > 0 and eski.net.mean() > 0 and t >= 2.5
        print(f"SINAV {ad:40s} n={len(x):5d} net {x.net.mean():+6.2f} (YENI {yeni.net.mean():+.2f} n={len(yeni)}, ESKI {eski.net.mean():+.2f}) ortanca {x.net.median():+.2f} "
              f"kazanan %{100 * (x.net > 0).mean():.0f} aylik t={t:.2f} | QQQ {x.qqq.mean():+.2f}, fark t={nw_t(a.net - a.qqq, gec):.2f} "
              f"(YENI fark {(yeni.net - yeni.qqq).mean():+.2f}) | en iyi %1 cikinca {x.net[x.net < x.net.quantile(.99)].mean():+.2f} | {'GECTI' if ok else 'KALDI'}")
        yil = x.groupby(x.ay.str[:4]).net.mean()
        print("   YIL", " ".join(f"{i}:{n:+.0f}" for i, n in yil.items()))
        s = hesap(x, tut, len(gun), 252, rng)
        print(f"   HESAP 200 $ tek hisse, {len(s)} deneme: ortanca {np.median(s):.0f} $, %10 {np.percentile(s, 10):.0f} $, %90 {np.percentile(s, 90):.0f} $, 200 $ ustunde biten %{100 * (s > 200).mean():.0f}")


def mod_geri_test12():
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
    print("LIKIT", len(ad), "yil basina likit hisse", {gun[i][:4]: int(((v[3][i] >= 2e7)).sum()) for i in range(252, len(gun), 252)}, "SURE", round(time.time() - t0))
    rapor(gun, v, ad.index("QQQ"))
    print("SURE toplam", round(time.time() - t0))
