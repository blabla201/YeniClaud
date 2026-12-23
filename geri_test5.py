"""GERI TEST 5: "Hazirlaniyor" (ve karsilastirma icin "Kirilim") uyarilarinda stop genisligi.
durum/canli.json'daki gercek sinyaller; 1 dk SIP barlari; gunluk ATR(14) sinyal gununden ONCEKI gunlerle.
Stop = giris - m x ATR, hedef = giris + R x (giris - stop) ya da 15:50 kapanisi. Komisyon 3 $ (Midas) ve 0,40 $.
Giris mumunda stop yalnizca kapanis stopun altindaysa sayilir (kirilimdan once olusan dipler sayilmaz)."""
import math

import pandas as pd

import nasdaq_swing_bot as b

ET = b.ET
STOP_KAT = ["orijinal", 0.25, 0.5, 0.75, 1.0]
HEDEF_R = [1.0, 1.5, 2.0, "kapanis"]
KOMISYONLAR = [3.0, 0.4]


def _sim(k, df, atr, m, R, kom, kapanis=950):
    sa, dk = (int(x) for x in k["an"].split(":"))
    t0 = sa * 60 + dk
    dak = df.index.hour * 60 + df.index.minute
    sonra = df[(dak > t0) & (dak < kapanis)]
    giris = float(k["giris"])
    kiran = sonra[sonra["High"] >= giris] if k["tur"] == "hazir" else sonra
    if kiran.empty:
        return None
    sonra = sonra.loc[kiran.index[0]:]
    ac = float(sonra["Open"].iloc[0])
    giris = max(giris, ac) if k["tur"] == "hazir" else ac       # hazir: zirvenin ustunde acildiysa o fiyattan alinir
    stop = float(k["stop"]) if m == "orijinal" else giris - m * atr
    if stop >= giris:
        return None
    hedef = None if R == "kapanis" else giris + R * (giris - stop)
    adet = max(1, math.floor(b.SERMAYE / giris))
    cikis = float(sonra["Close"].iloc[-1])
    for j, (_, r) in enumerate(sonra.iterrows()):
        if (r["Close"] if j == 0 else r["Low"]) <= stop:
            cikis = min(float(r["Open"]), stop) if j else float(r["Close"])
            break
        if hedef and r["High"] >= hedef:
            cikis = max(float(r["Open"]), hedef) if j else hedef
            break
    return adet * (cikis - giris) - kom


def mod_geri_test5():
    canli = b.json_oku(b.os.path.join(b.DURUM_DIR, "canli.json"), {})
    sonuc = {}
    for gun in sorted(canli):
        if gun >= b.et_simdi().strftime("%Y-%m-%d"):
            continue                                          # bugun bitmedi: ucretsiz SIP verisi yok
        ilk, gor = [], set()
        for k in sorted(canli[gun], key=lambda x: x["an"]):
            if k.get("tur") in ("hazir", "kirilim") and k.get("giris") and (k["sembol"], k["tur"]) not in gor:
                gor.add((k["sembol"], k["tur"]))
                ilk.append(k)
        semb = sorted({k["sembol"] for k in ilk})
        if not semb:
            continue
        bas = pd.Timestamp(f"{gun} 09:30", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
        bit = pd.Timestamp(f"{gun} 16:00", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
        gbas = (pd.Timestamp(gun) - pd.Timedelta(days=40)).strftime("%Y-%m-%d")
        dak, gnl = {}, {}
        for i in range(0, len(semb), 50):
            d, h = b.alpaca_barlar(semb[i:i + 50], "1Min", bas, bit, feed="sip")
            d2, h2 = b.alpaca_barlar(semb[i:i + 50], "1Day", gbas, gun, feed="sip")
            if h or h2:
                print("veri hatasi", gun, h, h2)
                continue
            dak.update(d)
            gnl.update(d2)
        for k in ilk:
            df, g = dak.get(k["sembol"]), gnl.get(k["sembol"])
            if df is None or g is None or len(g) < 15:
                continue
            df = df.copy()
            df.index = df.index.tz_convert(ET)
            g = g[g.index.tz_convert(ET).strftime("%Y-%m-%d") < gun]
            tr = pd.concat([g["High"] - g["Low"], (g["High"] - g["Close"].shift()).abs(),
                            (g["Low"] - g["Close"].shift()).abs()], axis=1).max(axis=1)
            atr = float(tr.iloc[-14:].mean())
            for m in STOP_KAT:
                for R in HEDEF_R:
                    for kom in KOMISYONLAR:
                        r = _sim(k, df, atr, m, R, kom, b.pozisyon_kapatma_dk(gun))
                        if r is not None:
                            sonuc.setdefault((k["tur"], m, R, kom), []).append((gun, r))
    satir = []
    for (tur, m, R, kom), lst in sorted(sonuc.items(), key=lambda x: (x[0][0], x[0][3], str(x[0][1]), str(x[0][2]))):
        v = [x[1] for x in lst]
        gunler = sorted({x[0] for x in lst})
        gun_top = {g: sum(x[1] for x in lst if x[0] == g) for g in gunler}
        s = (f"{tur:8s} kom={kom:<4} stop={str(m):9s} hedef={str(R):8s} n={len(v):3d} isabet=%{100*sum(x>0 for x in v)/len(v):3.0f} "
             f"ort={sum(v)/len(v):+6.2f} top={sum(v):+8.2f} gunler=" + " ".join(f"{gun_top[g]:+.0f}" for g in gunler))
        print(s)
        satir.append(s)
    open("geri_test5_sonuc.txt", "w").write("\n".join(satir))
    en_iyi = sorted([s for s in satir if s.startswith("hazir") and "kom=3.0" in s],
                    key=lambda s: -float(s.split("ort=")[1].split()[0]))[:5]
    b.bildir("🔬 HAZIRLANIYOR stop testi (Midas 3 $ komisyon, en iyi 5):\n" + "\n".join(en_iyi), "Geri test 5", "default", "microscope")
