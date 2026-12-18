"""ANI YUKSELIS geri testi: son gunlerin 1 dk SIP barlarinda (Alpaca ucretsiz, 15 dk gecikmeli gecmis veri)
"yukselisin ilk dakikasi" kurallarini dener. 200 $'lik islem ve 3 $ Midas komisyonuyla sonucu olcer.

Kurallar (her hisse-gun icin ilk tetik):
  - 1 dk barin getirisi bir onceki kapanisa gore en az X% (yesil mum)
  - bar hacmi, onceki 30 dakikanin dakika ortalamasinin en az K kati
  - barin dolar hacmi en az D $
  - fiyat 1-10 $, saat 09:31-15:00 ET
Giris: sinyalden sonraki dakikanin acilisi + %0,3 kayma. Cikis senaryolari asagida.
"""
import math
import time

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b

ET = b.ET
GUN = 30                     # kac islem gunu (eski 15 = dogrulama donemi, yeni 15 = ilk test donemi)
GUN_BASINA_HISSE = 160       # her gun en "hareketli" kac hisse incelenir
SERMAYE, KOMISYON = 200.0, 3.0
KAYMA = 0.003

KURALLAR = [  # (ad, en az bar getirisi %, hacim kati, en az dolar)
    ("P2-K5", 2.0, 5, 30_000),
    ("P3-K5", 3.0, 5, 30_000),
    ("P3-K10", 3.0, 10, 50_000),
    ("P4-K10", 4.0, 10, 50_000),
    ("P5-K10", 5.0, 10, 75_000),
]
CIKISLAR = [  # (ad, tur, parametreler)
    ("hedef7/stop3.5", "sabit", (0.07, 0.035)),
    ("hedef10/stop5", "sabit", (0.10, 0.05)),
    ("iz4", "iz", (0.04,)),                 # ilk stop -%4, sonra en yuksegin %4 altindan izleyen stop
    ("iz6", "iz", (0.06,)),
]


def _istek_bekle():
    time.sleep(0.35)          # ucretsiz plan: dakikada 200 istek


def gunluk_barlar(semboller, bas, bit):
    sonuc = {}
    for i in range(0, len(semboller), 200):
        grup = semboller[i:i + 200]
        d, hata = b.alpaca_barlar(grup, "1Day", bas, bit, feed="sip")
        if hata:
            print("gunluk hata:", hata)
        sonuc.update(d)
        _istek_bekle()
    return sonuc


def dakikalik(semboller, gun):
    bas = pd.Timestamp(f"{gun} 09:00", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    bit = pd.Timestamp(f"{gun} 16:00", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    sonuc = {}
    for i in range(0, len(semboller), 50):
        d, hata = b.alpaca_barlar(semboller[i:i + 50], "1Min", bas, bit, feed="sip")
        if hata:
            print("dakika hata:", gun, hata)
        sonuc.update(d)
        _istek_bekle()
    return sonuc


def cikis_hesapla(o, h, l, c, i0, giris, tur, prm, son_i):
    """i0: giris bari. Donus: (cikis fiyati, neden)."""
    if tur == "sabit":
        hedef, stop = giris * (1 + prm[0]), giris * (1 - prm[1])
        for i in range(i0, son_i + 1):
            if l[i] <= stop:
                return min(o[i], stop) if i > i0 else stop, "stop"
            if h[i] >= hedef:
                return max(o[i], hedef) if i > i0 else hedef, "hedef"
        return c[son_i], "kapanis"
    iz = prm[0]
    tepe, stop = giris, giris * (1 - iz)
    for i in range(i0, son_i + 1):
        if l[i] <= stop:
            return (min(o[i], stop) if i > i0 else stop), "iz-stop"
        tepe = max(tepe, h[i])
        stop = max(stop, tepe * (1 - iz))
    return c[son_i], "kapanis"


def mod_geri_test():
    if not b.alpaca_var():
        print("ALPACA anahtari yok")
        return
    bugun = pd.Timestamp(b.et_simdi()).normalize()
    bas = (bugun - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")  # ucretsiz plan: son 15 dk SIP yok
    semboller = sorted(b.tum_abd_sembolleri())
    print("sembol:", len(semboller))
    gunluk = gunluk_barlar(semboller, bas, bit)
    print("gunluk veri:", len(gunluk))
    # Islem gunleri (bugun haric, tamamlanmis gunler)
    tum_gunler = sorted({t.tz_convert(ET).strftime("%Y-%m-%d") for df in list(gunluk.values())[:300] for t in df.index})
    tum_gunler = [g for g in tum_gunler if g < bugun.strftime("%Y-%m-%d")]
    gunler = tum_gunler[-GUN:]
    print("test gunleri:", gunler)

    secim = {g: [] for g in gunler}
    for s, df in gunluk.items():
        if len(df) < 25:
            continue
        df = df.copy()
        df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
        df["ort_hacim"] = df["Volume"].shift(1).rolling(20).mean()
        df["onceki"] = df["Close"].shift(1)
        for g in gunler:
            if g not in df.index:
                continue
            r = df.loc[g]
            if not (1 <= r["onceki"] <= 10) or not r["ort_hacim"] or r["ort_hacim"] < 200_000:
                continue
            rv = r["Volume"] / r["ort_hacim"]
            secim[g].append((rv, s, float(r["onceki"]), float(r["High"]) / float(r["onceki"]) - 1))
    sonuclar = []   # her tetik + cikis senaryosu
    gun_ozet = []
    for g in gunler:
        aday = sorted(secim[g], reverse=True)[:GUN_BASINA_HISSE]
        sem = [a[1] for a in aday]
        onceki = {a[1]: a[2] for a in aday}
        gun_max = {a[1]: a[3] for a in aday}
        barlar = dakikalik(sem, g)
        sicrayan = sum(1 for a in aday if a[3] >= 0.15)
        gun_ozet.append((g, len(aday), len(barlar), sicrayan))
        for s, df in barlar.items():
            df = df.copy()
            df.index = df.index.tz_convert(ET)
            dk = (df.index.hour * 60 + df.index.minute).to_numpy()
            o, h, l, c, v = (df[k].to_numpy(dtype=float) for k in ("Open", "High", "Low", "Close", "Volume"))
            if len(c) < 60:
                continue
            seans = np.where((dk >= 570) & (dk < 956))[0]
            if len(seans) == 0:
                continue
            son_i = seans[-1]
            for ad, pmin, kat_min, dolar_min in KURALLAR:
                for i in range(1, len(c) - 1):
                    if dk[i] < 571 or dk[i] > 900:
                        continue
                    if not (1 <= c[i] <= 10) or c[i] <= o[i]:
                        continue
                    getiri = (c[i] / c[i - 1] - 1) * 100
                    if getiri < pmin or c[i] * v[i] < dolar_min:
                        continue
                    pencere = v[max(0, i - 30):i]
                    ort = pencere.mean() if len(pencere) else 0
                    if ort <= 0 or v[i] / ort < kat_min:
                        continue
                    giris = o[i + 1] * (1 + KAYMA)
                    adet = math.floor(SERMAYE / giris)
                    if adet < 1:
                        break
                    gun_deg = (c[i] / onceki[s] - 1) * 100
                    for cad, tur, prm in CIKISLAR:
                        cikis, neden = cikis_hesapla(o, h, l, c, i + 1, giris, tur, prm, son_i)
                        net = adet * (cikis - giris) - KOMISYON
                        sonuclar.append({"gun": g, "sembol": s, "saat": f"{dk[i] // 60:02d}:{dk[i] % 60:02d}", "dk": int(dk[i]),
                                         "kural": ad, "cikis": cad, "giris": round(giris, 4), "cikis_f": round(cikis, 4),
                                         "neden": neden, "net": round(net, 2), "gun_deg": round(gun_deg, 1),
                                         "gun_max": round(gun_max[s] * 100, 1), "bar_getiri": round(getiri, 1),
                                         "kat": round(v[i] / ort, 1)})
                    break           # hisse-gun basina ilk tetik
        print(f"{g}: {len(aday)} aday, {len(barlar)} dakikalik veri, gunu %15+ ziplayan {sicrayan}")
    if not sonuclar:
        print("sonuc yok")
        return
    r = pd.DataFrame(sonuclar)
    yeni_gunler = set(gunler[-15:])
    r["donem"] = np.where(r["gun"].isin(yeni_gunler), "yeni15", "eski15")
    print("\n==== DONEM KARSILASTIRMASI (eski15 = daha once hic bakilmamis donem) ====")
    for pencere_ad, alt in (("tum sinyaller 09:30-10:00", r[r.dk < 600]), ("gunde tek islem, tum gun", None)):
        if alt is None:
            alt = r.sort_values("dk").groupby(["kural", "cikis", "gun"]).head(1)
        oz = alt.groupby(["kural", "cikis", "donem"]).agg(islem=("net", "size"), isabet=("net", lambda x: (x > 0).mean() * 100),
                                                          ort_net=("net", "mean"), toplam=("net", "sum")).round(2)
        print(f"-- {pencere_ad} --")
        print(oz.unstack("donem").to_string())
    r.to_csv("geri_test_sonuc.csv", index=False)
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    print("\n==== OZET (200 $ islem, 3 $ komisyon, giris sinyalden sonraki dakika +%0,3) ====")
    oz = r.groupby(["kural", "cikis"]).agg(islem=("net", "size"), gunluk=("net", lambda x: len(x) / len(gunler)),
                                           isabet=("net", lambda x: (x > 0).mean() * 100),
                                           ort_net=("net", "mean"), medyan=("net", "median"),
                                           yedi_ustu=("net", lambda x: (x >= 7).mean() * 100),
                                           toplam=("net", "sum")).round(2)
    print(oz.to_string())
    print("\n==== Sadece 09:30-10:00 sinyalleri ====")
    erken = r[r.dk < 600]
    oz2 = erken.groupby(["kural", "cikis"]).agg(islem=("net", "size"), isabet=("net", lambda x: (x > 0).mean() * 100),
                                                ort_net=("net", "mean"), yedi_ustu=("net", lambda x: (x >= 7).mean() * 100),
                                                toplam=("net", "sum")).round(2)
    print(oz2.to_string())
    print("\n==== GUNDE TEK ISLEM (gunun ilk sinyali, 200 $ sermaye gercegi) ====")
    for pencere_ad, alt in (("tum gun", r), ("09:30-10:00", erken)):
        ilk = alt.sort_values("dk").groupby(["kural", "cikis", "gun"]).head(1)
        oz3 = ilk.groupby(["kural", "cikis"]).agg(islem_gunu=("net", "size"), isabet=("net", lambda x: (x > 0).mean() * 100),
                                                  ort_net=("net", "mean"), toplam=("net", "sum"),
                                                  en_kotu=("net", "min"), en_iyi=("net", "max")).round(2)
        print(f"-- {pencere_ad} --")
        print(oz3.to_string())
    print("\n==== Saat dilimine gore (kural P3-K10, cikis iz4) ====")
    x = r[(r.kural == "P3-K10") & (r.cikis == "iz4")].copy()
    x["dilim"] = pd.cut(x["dk"], [570, 600, 630, 720, 840, 901], labels=["09:30-10", "10-10:30", "10:30-12", "12-14", "14-15"])
    print(x.groupby("dilim", observed=False)["net"].agg(["size", "mean", lambda s: (s > 0).mean() * 100, "sum"]).round(2).to_string())
    print("\n==== Gunluk degisime gore (sinyal anindaki, P3-K10 / iz4) ====")
    x["deg"] = pd.cut(x["gun_deg"], [-50, 0, 5, 10, 20, 1000], labels=["<0", "0-5", "5-10", "10-20", "20+"])
    print(x.groupby("deg", observed=False)["net"].agg(["size", "mean", lambda s: (s > 0).mean() * 100, "sum"]).round(2).to_string())
    print("\n==== En iyi 15 ve en kotu 10 islem (P3-K10 / iz4) ====")
    kol = ["gun", "sembol", "saat", "bar_getiri", "kat", "gun_deg", "gun_max", "giris", "cikis_f", "neden", "net"]
    print(x.sort_values("net", ascending=False).head(15)[kol].to_string(index=False))
    print(x.sort_values("net").head(10)[kol].to_string(index=False))
    print("\n==== Gunluk ozet ====")
    for g in gun_ozet:
        print(*g)
