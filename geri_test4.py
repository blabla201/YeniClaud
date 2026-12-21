"""Kucuk hisse (micro-cap "runner") geri testi, gelecege bakmadan.

Evren: onceki kapanis 0,50-10 $ olan TUM hisseler (ortalama hacim alt siniri YOK; normalde az islem gorenler dahil).
Tetik (09:31-10:30, gunde hisse basina ilk dakika):
  - fiyat onceki kapanisa gore en az %G yukarida (acilis boslugu dahil)
  - 09:30'dan beri toplam hacim, 20 gunluk ortalama GUNLUK hacmin en az X kati
  - 09:30'dan beri dolar hacmi en az 300 bin $ (alinip satilabilir olsun)
Giris: sonraki dakikanin acilisi + %1 kayma (bu hisselerde alis-satis farki buyuk).
200 $ islem, 3 $ komisyon. Ayrica "cokus" orani: gun sonu kapanisi girisin %30 altinda olanlar.
"""
import math
import time

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
from geri_test import cikis_hesapla, gunluk_barlar
from geri_test2 import barlar, dizi

ET = b.ET
GUN = 30
SERMAYE, KOMISYON, KAYMA = 200.0, 3.0, 0.01
KURALLAR = [("G10-X2", 10, 2), ("G20-X2", 20, 2), ("G20-X5", 20, 5), ("G40-X5", 40, 5), ("G40-X20", 40, 20)]
CIKISLAR = [("iz6", "iz", (0.06,)), ("iz10", "iz", (0.10,)), ("h10/s5", "sabit", (0.10, 0.05)),
            ("h20/s10", "sabit", (0.20, 0.10)), ("kapanis", "sabit", (99.0, 0.99))]


def mod_geri_test4():
    if not b.alpaca_var():
        print("ALPACA anahtari yok")
        return
    bugun = pd.Timestamp(b.et_simdi()).normalize()
    bas = (bugun - pd.Timedelta(days=70)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    gunluk = gunluk_barlar(sorted(b.tum_abd_sembolleri()), bas, bit)
    tum_gunler = sorted({t.tz_convert(ET).strftime("%Y-%m-%d") for df in list(gunluk.values())[:300] for t in df.index})
    gunler = [g for g in tum_gunler if g < bugun.strftime("%Y-%m-%d")][-GUN:]
    uygun = {g: {} for g in gunler}
    for s, df in gunluk.items():
        if len(df) < 22:
            continue
        df = df.copy()
        df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
        ort = df["Volume"].shift(1).rolling(20).mean()
        onceki = df["Close"].shift(1)
        for g in gunler:
            if g in df.index and 0.5 <= onceki[g] <= 10 and ort[g] > 0:
                uygun[g][s] = (float(onceki[g]), float(ort[g]))
    kayit, basla = [], time.time()
    for g in gunler:
        sem = sorted(uygun[g])
        sabah = barlar(sem, g, "09:30", "10:31")
        tetik = {}
        for s, df in sabah.items():
            onceki, ort = uygun[g][s]
            dk, o, h, l, c, v = dizi(df)
            kum_v, kum_d = np.cumsum(v), np.cumsum(v * c)
            for ad, G, X in KURALLAR:
                for i in range(len(c) - 1):
                    if dk[i] < 571 or dk[i] > 630:
                        continue
                    if c[i] >= onceki * (1 + G / 100) and kum_v[i] >= X * ort and kum_d[i] >= 300_000:
                        tetik.setdefault(s, []).append((ad, int(dk[i]), c[i] / onceki - 1, kum_v[i] / ort))
                        break
        tam = barlar(sorted(tetik), g, "09:30", "16:00", grup=50) if tetik else {}
        for s, liste in tetik.items():
            if s not in tam:
                continue
            dk, o, h, l, c, v = dizi(tam[s])
            seans = np.where((dk >= 570) & (dk < 950))[0]
            if len(seans) == 0:
                continue
            son_i = seans[-1]
            for ad, t_dk, deg, kat in liste:
                yer = np.where(dk > t_dk)[0]
                if len(yer) == 0 or yer[0] > son_i:
                    continue
                j = int(yer[0])
                giris = o[j] * (1 + KAYMA)
                adet = math.floor(SERMAYE / giris)
                if adet < 1:
                    continue
                cokus = c[son_i] < giris * 0.7
                for cad, tur, prm in CIKISLAR:
                    cikis, neden = cikis_hesapla(o, h, l, c, j, giris, tur, prm, son_i)
                    kayit.append({"gun": g, "sembol": s, "kural": ad, "cikis": cad, "dk": t_dk, "giris_dk": int(dk[j]),
                                  "deg": round(deg * 100, 1), "kat": round(kat, 1), "giris": round(giris, 4),
                                  "net": round(adet * (cikis - giris) - KOMISYON, 2), "cokus": cokus})
        print(f"{g}: uygun {len(sem)}, sabah veri {len(sabah)}, tetik {len(tetik)} ({time.time() - basla:.0f} sn)")
    if not kayit:
        print("sonuc yok")
        return
    r = pd.DataFrame(kayit)
    r.to_csv("geri_test4_sonuc.csv", index=False)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", 500)
    r["donem"] = np.where(r["gun"].isin(set(gunler[-15:])), "yeni15", "eski15")
    agg = dict(islem=("net", "size"), isabet=("net", lambda x: (x > 0).mean() * 100), ort=("net", "mean"),
               medyan=("net", "median"), toplam=("net", "sum"), cokus=("cokus", lambda x: x.mean() * 100))
    print("\n==== TUM SINYALLER ====")
    print(r.groupby(["kural", "cikis"]).agg(**agg).round(2).to_string())
    print("\n==== DONEM KARSILASTIRMASI ====")
    print(r.groupby(["kural", "cikis", "donem"]).agg(**agg).round(2).unstack("donem").to_string())
    print("\n==== GUNDE ILK 3 SINYAL ====")
    ilk3 = r.sort_values("giris_dk").groupby(["kural", "cikis", "gun"]).head(3)
    print(ilk3.groupby(["kural", "cikis", "donem"]).agg(**agg).round(2).unstack("donem").to_string())
    print("\n==== ORNEK: G20-X5 / iz10 en iyi 10, en kotu 10 ====")
    x = r[(r.kural == "G20-X5") & (r.cikis == "iz10")]
    kol = ["gun", "sembol", "dk", "deg", "kat", "giris", "net", "cokus"]
    print(x.sort_values("net", ascending=False).head(10)[kol].to_string(index=False))
    print(x.sort_values("net").head(10)[kol].to_string(index=False))
    for s in ("JUNS", "BGLC", "TWG", "TROO"):
        print(s, r[(r.sembol == s) & (r.cikis == "iz10")][["gun", "kural", "dk", "deg", "giris", "net"]].to_string(index=False))
