"""ANI YUKSELIS geri testi v2: gelecege bakmadan (lookahead yok).

v1'deki hata: her gun icin "o gun en cok islem goren" 160 hisse secilmisti. Bu bilgi gun bitince belli olur;
canli bot sabah bunu bilemez. Bu yuzden v1 yalnizca sonradan yukseldigi belli olan hisselere bakti ve
sonucu oldugundan iyi gosterdi.

v2: her gun, YALNIZCA onceki gunlerin verisiyle uygun olan TUM hisseler (fiyat 1-10 $, 20 gunluk ortalama
hacim >= 200 bin) taranir. Once 09:00-10:01 arasi 1 dk barlar alinir, sinyal veren hisselerin tum gunu sonra.

Giris secenekleri (sinyal = 09:31-09:59 arasi 1 dk'da >= %P ve >= K kat hacim, yesil bar):
  hemen   : sinyalden sonraki dakikanin acilisi +%0,3 (canli botun bugunku davranisi)
  teyit   : sonraki 5 dk icinde fiyat sinyal barinin tepesini asarsa, o seviyeden +%0,3
  geri    : sonraki 10 dk icinde fiyat sinyal barinin ortasina (acilis-kapanis yarisi) inerse oradan (limit)
  geri_teyit: once ortaya iner, sonra (15 dk icinde) sinyal barinin kapanisini tekrar gecerse +%0,3
"""
import math
import time

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
from geri_test import cikis_hesapla, gunluk_barlar

ET = b.ET
GUN = 30
SERMAYE, KOMISYON, KAYMA = 200.0, 3.0, 0.003
KURALLAR = [("P3-K10-30k", 3.0, 10, 30_000), ("P4-K10-30k", 4.0, 10, 30_000), ("P4-K10-75k", 4.0, 10, 75_000),
            ("P6-K10-30k", 6.0, 10, 30_000)]
CIKISLAR = [("iz6", "iz", (0.06,)), ("iz4", "iz", (0.04,)), ("h7/s3.5", "sabit", (0.07, 0.035)),
            ("h5/s2.5", "sabit", (0.05, 0.025))]
GIRISLER = ["hemen", "teyit", "geri", "geri_teyit"]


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


def dizi(df):
    df = df.copy()
    df.index = df.index.tz_convert(ET)
    dk = (df.index.hour * 60 + df.index.minute).to_numpy()
    return dk, *(df[k].to_numpy(dtype=float) for k in ("Open", "High", "Low", "Close", "Volume"))


def tetik_bul(dk, o, h, l, c, v, pmin, kat_min, dolar_min):
    for i in range(1, len(c) - 1):
        if dk[i] < 571 or dk[i] >= 600:
            continue
        if not (1 <= c[i] <= 10) or c[i] <= o[i]:
            continue
        getiri = (c[i] / c[i - 1] - 1) * 100
        if getiri < pmin or c[i] * v[i] < dolar_min:
            continue
        # canli botla ayni: onceki 30 dk'nin hacim toplami / 30 (islem olmayan dakika = 0)
        ort = v[(dk >= dk[i] - 30) & (dk < dk[i])].sum() / 30
        if ort <= 0 or v[i] / ort < kat_min:
            continue
        return i, getiri, v[i] / ort
    return None


def giris_bul(tur, i, dk, o, h, l, c):
    """Donus: (giris bari indeksi, giris fiyati) ya da None."""
    n = len(c)
    if tur == "hemen":
        return (i + 1, o[i + 1] * (1 + KAYMA)) if i + 1 < n else None
    if tur == "teyit":
        for j in range(i + 1, min(n, i + 6)):
            if h[j] > h[i]:
                return j, max(o[j], h[i]) * (1 + KAYMA)
        return None
    orta = (o[i] + c[i]) / 2
    if tur == "geri":
        for j in range(i + 1, min(n, i + 11)):
            if l[j] <= orta:
                return j, min(o[j], orta)
        return None
    if tur == "geri_teyit":
        indi = False
        for j in range(i + 1, min(n, i + 16)):
            if not indi:
                indi = l[j] <= orta
                continue
            if h[j] > c[i]:
                return j, max(o[j], c[i]) * (1 + KAYMA)
        return None


def mod_geri_test2():
    if not b.alpaca_var():
        print("ALPACA anahtari yok")
        return
    bugun = pd.Timestamp(b.et_simdi()).normalize()
    bas = (bugun - pd.Timedelta(days=70)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    semboller = sorted(b.tum_abd_sembolleri())
    gunluk = gunluk_barlar(semboller, bas, bit)
    print("sembol:", len(semboller), "gunluk veri:", len(gunluk))
    tum_gunler = sorted({t.tz_convert(ET).strftime("%Y-%m-%d") for df in list(gunluk.values())[:300] for t in df.index})
    gunler = [g for g in tum_gunler if g < bugun.strftime("%Y-%m-%d")][-GUN:]
    # Uygunluk: yalnizca ONCEKI gunlerin verisi
    uygun = {g: [] for g in gunler}
    for s, df in gunluk.items():
        if len(df) < 25:
            continue
        df = df.copy()
        df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
        ort = df["Volume"].shift(1).rolling(20).mean()
        onceki = df["Close"].shift(1)
        for g in gunler:
            if g in df.index and 1 <= onceki[g] <= 10 and ort[g] >= 200_000:
                uygun[g].append(s)
    sonuc = []
    basla = time.time()
    for g in gunler:
        sem = uygun[g]
        sabah = barlar(sem, g, "09:00", "10:01")
        tetikler = {}
        for s, df in sabah.items():
            dk, o, h, l, c, v = dizi(df)
            for ad, p, k, d in KURALLAR:
                t = tetik_bul(dk, o, h, l, c, v, p, k, d)
                if t:
                    tetikler.setdefault(s, []).append((ad, dk[t[0]], t[1], t[2]))
        tam = barlar(sorted(tetikler), g, "09:00", "16:00", grup=50) if tetikler else {}
        for s, liste in tetikler.items():
            if s not in tam:
                continue
            dk, o, h, l, c, v = dizi(tam[s])
            seans = np.where((dk >= 570) & (dk < 950))[0]          # canli bot 15:50'de kapatir
            if len(seans) == 0:
                continue
            son_i = seans[-1]
            for ad, t_dk, getiri, kat in liste:
                yer = np.where(dk == t_dk)[0]
                if len(yer) == 0:
                    continue
                i = int(yer[0])
                for gt in GIRISLER:
                    gr = giris_bul(gt, i, dk, o, h, l, c)
                    if not gr or gr[0] > son_i:
                        continue
                    j, giris = gr
                    adet = math.floor(SERMAYE / giris)
                    if adet < 1:
                        continue
                    for cad, tur, prm in CIKISLAR:
                        cikis, neden = cikis_hesapla(o, h, l, c, j, giris, tur, prm, son_i)
                        sonuc.append({"gun": g, "sembol": s, "kural": ad, "giris_t": gt, "cikis": cad,
                                      "saat": f"{t_dk // 60:02d}:{t_dk % 60:02d}", "dk": int(t_dk),
                                      "giris_dk": int(dk[j]), "net": round(adet * (cikis - giris) - KOMISYON, 2),
                                      "neden": neden, "getiri": round(getiri, 1), "kat": round(kat, 1)})
        print(f"{g}: uygun {len(sem)}, sabah veri {len(sabah)}, tetik {len(tetikler)}  ({time.time() - basla:.0f} sn)")
    if not sonuc:
        print("sonuc yok")
        return
    r = pd.DataFrame(sonuc)
    r.to_csv("geri_test2_sonuc.csv", index=False)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", 500)
    yari = set(gunler[-15:])
    r["donem"] = np.where(r["gun"].isin(yari), "yeni15", "eski15")
    agg = dict(islem=("net", "size"), isabet=("net", lambda x: (x > 0).mean() * 100), ort=("net", "mean"),
               toplam=("net", "sum"))
    print("\n==== TUM SINYALLER (09:31-10:00, lookahead yok) ====")
    print(r.groupby(["kural", "giris_t", "cikis"]).agg(**agg).round(2).to_string())
    print("\n==== DONEM KARSILASTIRMASI ====")
    print(r.groupby(["kural", "giris_t", "cikis", "donem"]).agg(**agg).round(2).unstack("donem").to_string())
    print("\n==== GUNDE EN FAZLA 3 ISLEM, AYNI ANDA TEK (canli kurala yakin: ilk 3 giris) ====")
    ilk3 = r.sort_values("giris_dk").groupby(["kural", "giris_t", "cikis", "gun"]).head(3)
    print(ilk3.groupby(["kural", "giris_t", "cikis"]).agg(**agg).round(2).to_string())
    gunluk_t = ilk3.groupby(["kural", "giris_t", "cikis", "gun"])["net"].sum()
    print("\n==== Gunluk toplamlarin dagilimi (ilk 3) ====")
    print(gunluk_t.groupby(["kural", "giris_t", "cikis"]).agg(["mean", "min", "max", lambda x: (x > 0).mean() * 100]).round(2).to_string())
