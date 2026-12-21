"""ORB geri testi (Zarattini, Barbon & Aziz 2024 "Stocks in Play" 5 dk acilis kirilimi), gelecege bakmadan.

Her gun yalnizca o ana kadar bilinen bilgiyle:
  - uygun hisseler: onceki kapanis 2-60 $, 14 gunluk ortalama hacim >= 1 milyon, ATR(14) >= 0,50 $
  - goreli hacim = bugunun ilk 5 dk (09:30-09:35) hacmi / son 14 gunun ilk 5 dk ortalamasi (>= 1)
  - en yuksek goreli hacimli N hisse ("stocks in play")
  - ilk 5 dk mumu yesilse: fiyat ilk 5 dk tepesini gecince al (yalnizca alis; Midas aciga satis yok)
  - stop: giris - ATR x S ; cikis: stop ya da 15:50 (veya %6 izleyen stop)
200 $ islem, 3 $ komisyon, girise %0,3 kayma. Ayni anda tek pozisyon, gunde en fazla 3 islem (sirayla).
"""
import math
import time

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
from geri_test import gunluk_barlar

ET = b.ET
GUN = 30
SERMAYE, KOMISYON, KAYMA = 200.0, 3.0, 0.003
TOPN = [5, 20]
STOPLAR = [0.10, 0.25]           # ATR carpani
CIKISLAR = ["kapanis", "iz6", "2R"]


def barlar(semboller, gun, bas_hm, bit_hm, grup=100):
    bas = pd.Timestamp(f"{gun} {bas_hm}", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    bit = pd.Timestamp(f"{gun} {bit_hm}", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    sonuc = {}
    for i in range(0, len(semboller), grup):
        d, hata = b.alpaca_barlar(semboller[i:i + grup], "1Min", bas, bit, feed="sip")
        if hata:
            print("dakika hata:", gun, hata)
        sonuc.update(d)
        time.sleep(0.3)
    return sonuc


def islem(df, atr, s_kat, cikis):
    """Donus: (giris_dk, cikis_dk, net) ya da None."""
    df = df.copy()
    df.index = df.index.tz_convert(ET)
    dk = (df.index.hour * 60 + df.index.minute).to_numpy()
    o, h, l, c = (df[k].to_numpy(dtype=float) for k in ("Open", "High", "Low", "Close"))
    ilk = np.where((dk >= 570) & (dk < 575))[0]
    if len(ilk) == 0:
        return None
    ac, kap, tepe5 = o[ilk[0]], c[ilk[-1]], h[ilk].max()
    if kap <= ac:
        return None
    seans = np.where((dk >= 575) & (dk < 950))[0]
    if len(seans) == 0:
        return None
    son = seans[-1]
    giris_i = None
    for i in seans:
        if h[i] > tepe5:
            giris_i = i
            break
    if giris_i is None:
        return None
    giris = max(o[giris_i], tepe5) * (1 + KAYMA)
    adet = math.floor(SERMAYE / giris)
    if adet < 1:
        return None
    stop = giris - atr * s_kat
    risk = giris - stop
    zirve = giris
    for i in range(giris_i, son + 1):
        ilk_bar = i == giris_i
        if ilk_bar:                       # giris dakikasinda dip kirilimdan once mi sonra mi belli degil: kapanisa bak
            if c[i] <= stop:
                return int(dk[giris_i]), int(dk[i]), adet * (c[i] - giris) - KOMISYON
            zirve = max(zirve, c[i])
            continue
        if l[i] <= stop:
            fyt = stop if ilk_bar else min(o[i], stop)
            return int(dk[giris_i]), int(dk[i]), adet * (fyt - giris) - KOMISYON
        if cikis == "2R" and h[i] >= giris + 2 * risk:
            fyt = giris + 2 * risk if ilk_bar else max(o[i], giris + 2 * risk)
            return int(dk[giris_i]), int(dk[i]), adet * (fyt - giris) - KOMISYON
        zirve = max(zirve, h[i])
        if cikis == "iz6":
            stop = max(stop, zirve * 0.94)
    return int(dk[giris_i]), int(dk[son]), adet * (c[son] - giris) - KOMISYON


def mod_geri_test3():
    if not b.alpaca_var():
        print("ALPACA anahtari yok")
        return
    bugun = pd.Timestamp(b.et_simdi()).normalize()
    bas = (bugun - pd.Timedelta(days=90)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    gunluk = gunluk_barlar(sorted(b.tum_abd_sembolleri()), bas, bit)
    tum_gunler = sorted({t.tz_convert(ET).strftime("%Y-%m-%d") for df in list(gunluk.values())[:300] for t in df.index})
    tum_gunler = [g for g in tum_gunler if g < bugun.strftime("%Y-%m-%d")]
    gunler = tum_gunler[-GUN:]
    acilis_gunleri = tum_gunler[-(GUN + 14):]
    uygun, atrler = {g: [] for g in gunler}, {}
    for s, df in gunluk.items():
        if len(df) < 30:
            continue
        df = df.copy()
        df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
        onceki = df["Close"].shift(1)
        tr = pd.concat([df["High"] - df["Low"], (df["High"] - onceki).abs(), (df["Low"] - onceki).abs()], axis=1).max(axis=1)
        atr = tr.shift(1).rolling(14).mean()
        ort = df["Volume"].shift(1).rolling(14).mean()
        for g in gunler:
            if g in df.index and 2 <= onceki[g] <= 60 and ort[g] >= 1_000_000 and atr[g] >= 0.5:
                uygun[g].append(s)
                atrler[(s, g)] = float(atr[g])
    hepsi = sorted({s for g in gunler for s in uygun[g]})
    print("uygun sembol (birlesik):", len(hepsi))
    acilis = {}       # (s, gun) -> ilk 5 dk hacmi
    for g in acilis_gunleri:
        for s, df in barlar(hepsi, g, "09:30", "09:35").items():
            acilis[(s, g)] = float(df["Volume"].sum())
    print("acilis verisi:", len(acilis))
    kayit = []
    for gi, g in enumerate(gunler):
        idx = acilis_gunleri.index(g)
        gecmis = acilis_gunleri[idx - 14:idx]
        aday = []
        for s in uygun[g]:
            v = acilis.get((s, g))
            ort = np.mean([acilis.get((s, x), 0.0) for x in gecmis])
            if v and ort > 0 and v / ort >= 1:
                aday.append((v / ort, s))
        aday.sort(reverse=True)
        sec = [s for _, s in aday[:max(TOPN)]]
        tam = barlar(sec, g, "09:30", "16:00", grup=50) if sec else {}
        for sira, s in enumerate(sec):
            if s not in tam:
                continue
            for sk in STOPLAR:
                for ck in CIKISLAR:
                    r = islem(tam[s], atrler[(s, g)], sk, ck)
                    if r:
                        kayit.append({"gun": g, "sembol": s, "sira": sira, "rv": round(aday[sira][0], 1), "stop": sk,
                                      "cikis": ck, "giris_dk": r[0], "cikis_dk": r[1], "net": round(r[2], 2)})
        print(f"{g}: uygun {len(uygun[g])}, aday {len(aday)}")
    if not kayit:
        print("sonuc yok")
        return
    r = pd.DataFrame(kayit)
    r.to_csv("geri_test3_sonuc.csv", index=False)
    pd.set_option("display.width", 250)
    yari = set(gunler[-15:])
    r["donem"] = np.where(r["gun"].isin(yari), "yeni15", "eski15")
    agg = dict(islem=("net", "size"), isabet=("net", lambda x: (x > 0).mean() * 100), ort=("net", "mean"),
               toplam=("net", "sum"))
    for n in TOPN:
        x = r[r.sira < n]
        print(f"\n==== TOP{n}: tum islemler ====")
        print(x.groupby(["stop", "cikis", "donem"]).agg(**agg).round(2).unstack("donem").to_string())
        # 200 $ gercegi: ayni anda tek pozisyon, sirayla en fazla 3 islem
        secilen = []
        for (sk, ck, g), grp in x.groupby(["stop", "cikis", "gun"]):
            bos = 0
            for _, row in grp.sort_values("giris_dk").iterrows():
                if row.giris_dk >= bos and len([1 for z in secilen if z[:3] == (sk, ck, g)]) < 3:
                    secilen.append((sk, ck, g, row.net, row.donem))
                    bos = row.cikis_dk + 1
        y = pd.DataFrame(secilen, columns=["stop", "cikis", "gun", "net", "donem"])
        print(f"-- TOP{n}: tek pozisyon, gunde en fazla 3 --")
        print(y.groupby(["stop", "cikis", "donem"]).agg(**agg).round(2).unstack("donem").to_string())
