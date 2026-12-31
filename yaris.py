"""YONTEM YARISI: birkac yavas yontem, gercek fiyatlarla ama sahte parayla, QQQ'ya karsi yarisir. Emir gondermez.

Kurallar 31.12.2026'da sabitlendi; sonuca bakip degistirme (degisirse SURUM artar ve yaris bastan baslar).
  - Iki hisse yontemi: "guclu" (son 6 ayin en guclu 50 hissesi, 60 islem gunu tut) ve "guclu120" (ayni liste, 120 gun).
    "Sakin zirve" yaris baslamadan cikarildi: 10 yillik testte (geri_test12) islem basina +0,01 $.
  - Karar gunun kapanisiyla verilir, alis ertesi acilista. Stop yok.
  - Her islem 200 $; alis+satis 3 $ komisyon ve her yonde %0,1 fiyat farki dusulur.
  - Kurala uyan HER hisse ayri 200 $ ile olculur, sonuc "bir 200 $'lik islem basina" gosterilir. (Adaylardan birkacini
    secmek sonucu sansa birakiyordu: geri_test11'de ayni yontem 200 farkli secimin %46'sinda QQQ'yu gecti.)
  - Basari TEK KEZ, ilk 18 (60 gun) / 24 (120 gun) giris ayinin islemleri kapaninca olculur: ortalama arti, QQQ'dan fazla
    ve farkin Newey-West t degeri >= 3. Tutma suresi aylari astigi icin aylar birbirine benzer; duz "12 ay, t >= 2"
    kuralini ustunlugu olmayan yontem bile %16 (60 gun) / %25 (120 gun) ihtimalle geciyordu, bu kural ~%3-6'ya indirir.
"""
import os
import re

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b

DOSYA = os.path.join(b.DURUM_DIR, "yaris.json")
SURUM = 1
TUTAR, KOMISYON, KAYMA = 200.0, 1.5, 0.001
TUTMA = {"guclu": 60, "guclu120": 120}          # yontem -> tutulan islem gunu
BASARI_ISLEM, BASARI_AY, BASARI_T = 30, {"guclu": 18, "guclu120": 24}, 3.0
FON_DEGIL = re.compile(r"\b(ETF|ETN|fund|trust units|warrants?|rights?|units?|ProShares|iShares|Direxion|SPDR|2X|3X|Bull|Bear|Daily)\b", re.I)


def net(giris, cikis, tutar=TUTAR):
    return tutar * (cikis * (1 - KAYMA) / (giris * (1 + KAYMA)) - 1) - 2 * KOMISYON


def isaretler(gun, C, D):
    """Her gun kapanisinda bilinen aday listeleri (boolean matrisler)."""
    d20 = pd.DataFrame(D).rolling(20).median().shift(1).to_numpy()
    likit = (d20 >= 2e7) & np.isfinite(C) & (C >= 5)
    mom = np.full(C.shape, np.nan)
    if len(gun) > 147:
        mom[147:] = C[126:-21] / C[:-147] - 1                 # son 6 ay, en son ay haric
    sira = pd.DataFrame(np.where(likit, mom, np.nan)).rank(axis=1, ascending=False).to_numpy()
    aybasi = np.array([i > 0 and gun[i][:7] != gun[i - 1][:7] for i in range(len(gun))])[:, None]
    guclu = (sira <= 50) & aybasi
    return {k: guclu.copy() for k in TUTMA}


def yurut(durum, gun, ad, O, H, C, D):
    """durum'u son islenen gunden gun[-1]'e kadar ilerletir. Fiyatlar duzeltilmis; alis fiyati her seferinde
    alis gununun acilisindan okunur, boylece sonradan olan bolunme/temettu sonucu bozmaz."""
    if durum.get("surum") != SURUM:
        durum = {"surum": SURUM, "baslangic": gun[-1], "son_gun": None, "kol": {k: {"bekleyen": [], "acik": [], "kapanan": []} for k in TUTMA}}
        ilk = len(gun) - 1
    else:
        ilk = next((i for i, g in enumerate(gun) if g > durum["son_gun"]), len(gun))
    yer, sut = {g: i for i, g in enumerate(gun)}, {s: j for j, s in enumerate(ad)}
    son = pd.DataFrame(C).ffill().to_numpy()
    q = sut["QQQ"]
    aday = isaretler(gun, C, D)
    for k in aday:
        aday[k][:, q] = False
    for i in range(ilk, len(gun)):
        for k, kol in durum["kol"].items():
            for s in kol["bekleyen"]:                                   # dunun karari: bu sabah acilistan al
                j = sut.get(s)
                if j is not None and np.isfinite(O[i, j]) and O[i, j] > 0:
                    kol["acik"].append({"s": s, "giris": gun[i], "fiyat": round(float(O[i, j]), 2)})
            kol["bekleyen"] = []
            kalan = []
            for p in kol["acik"]:
                e, j = yer[p["giris"]], sut[p["s"]]
                p["net"] = round(net(O[e, j], son[i, j]), 2)
                p["qqq"] = round(net(O[e, q], son[i, q]), 2)
                p["gun"] = i - e + 1
                durdu = i - e >= 5 and not np.isfinite(C[i - 4:i + 1, j]).any()      # 5 gundur islem yok: borsadan cikmis olabilir
                if p["gun"] >= TUTMA[k] or durdu:
                    kol["kapanan"].append(dict(p, cikis=gun[i], neden="işlem durdu" if durdu else f"{TUTMA[k]} gün doldu"))
                else:
                    kalan.append(p)
            kol["acik"] = kalan
            elde = {p["s"] for p in kalan}
            kol["bekleyen"] = [ad[j] for j in np.nonzero(aday[k][i])[0] if ad[j] not in elde]
        durum["son_gun"] = gun[i]
    return durum


def qqq_kontrollu(gun, O, C, bas):
    """QQQ'yu ay basinda 200 gunluk ortalamanin ustundeyse tutar. Donus: (200 $'lik hesabin kazanci, elde mi, alis sayisi)."""
    o200 = pd.Series(C).rolling(200).mean().to_numpy()
    b0 = gun.index(bas)
    para, adet, el, n = TUTAR, 0.0, False, 0
    for i in range(b0 + 1, len(gun)):
        if i == b0 + 1 or gun[i][:7] != gun[i - 1][:7]:              # karar dunku kapanisla, islem bu acilista
            iste = bool(C[i - 1] > o200[i - 1])
            if iste and not el:
                adet, para, n = (para - KOMISYON) / (O[i] * (1 + KAYMA)), 0.0, n + 1
            elif el and not iste:
                para, adet = adet * O[i] * (1 - KAYMA) - KOMISYON, 0.0
            el = iste
    return round((adet * C[-1] * (1 - KAYMA) - KOMISYON if el else para) - TUTAR, 2), el, n


def fark_gucu(kapanan, tutma):
    """QQQ'dan farkin aylik ortalamalarinin Newey-West t degeri. Ayni ayin islemleri tek gozlem sayilir, tutma suresi
    boyunca ust uste binen aylarin benzerligi hesaba katilir."""
    if not kapanan:
        return 0.0
    x = pd.DataFrame(kapanan)
    a = (x["net"] - x["qqq"]).groupby(x["giris"].str[:7]).mean().to_numpy()
    e, gec = a - a.mean(), tutma // 20
    v = e @ e
    for i in range(1, min(gec, len(a) - 1) + 1):
        v += 2 * (1 - i / (gec + 1)) * (e[i:] @ e[:-i])
    return round(float(a.mean() * len(a) / v ** .5), 2) if v > 1e-9 else 0.0


def karar(kol, k):
    """Yalniz ilk BASARI_AY giris ayina bakar: her gun yeniden bakip sansli gunu beklemek kurali gevsetirdi."""
    aylar = sorted({p["giris"][:7] for p in kol["kapanan"] + kol["acik"]})
    son = aylar[min(len(aylar), BASARI_AY[k]) - 1] if aylar else ""
    z = [p for p in kol["kapanan"] if p["giris"][:7] <= son]
    t = fark_gucu(z, TUTMA[k])
    if len(aylar) <= BASARI_AY[k] or len(z) < BASARI_ISLEM or any(p["giris"][:7] <= son for p in kol["acik"]):
        return len(aylar), t, "bekliyor"
    n, q = sum(p["net"] for p in z) / len(z), sum(p["qqq"] for p in z) / len(z)
    return len(aylar), t, "gecti" if n > 0 and n > q and t >= BASARI_T else "kaldi"


def ozetle(durum, gun, O, C, q):
    ort = lambda l, a: round(sum(x[a] for x in l) / len(l), 2) if l else None
    o = {}
    for k, kol in durum["kol"].items():
        kap, acik = kol["kapanan"], kol["acik"]
        x = {"kapanan": len(kap), "acik": len(acik), "kapanan_ort": ort(kap, "net"), "kapanan_qqq": ort(kap, "qqq"),
             "acik_ort": ort(acik, "net"), "acik_qqq": ort(acik, "qqq")}
        x["ay"], x["t"], x["sonuc"] = karar(kol, k)
        o[k] = x
    bas = durum["baslangic"]
    n, el, alis = qqq_kontrollu(gun, O[:, q], C[:, q], bas)
    o["qqq_kontrollu"] = {"net": n, "elde": el, "alis": alis}
    i = gun.index(bas) + 1
    o["qqq"] = {"net": round(net(O[i, q], C[-1, q]), 2) if i < len(gun) else 0.0}
    return o


def matris(veri):
    gun = sorted({g for d in veri.values() for g in d.index})
    ad = sorted(veri)
    M = np.stack([pd.DataFrame({s: veri[s][a] for s in ad}, index=gun)[ad].to_numpy(dtype=float) for a in ("Open", "High", "Low", "Close", "Volume")])
    O, H, _, C, V = M
    return gun, ad, O, H, C, C * V


def _cek(semboller, gun_once, bugun, n):
    bas = (pd.Timestamp(bugun) - pd.Timedelta(days=gun_once)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    veri = {}
    for i in range(0, len(semboller), n):
        d, hata = b.alpaca_barlar(semboller[i:i + n], "1Day", bas, bit, feed="sip", duzeltme="all")
        if hata:
            raise RuntimeError(f"yaris verisi: {hata}")           # eksik veriyle ilerleme; ertesi calisma telafi eder
        for s, df in d.items():
            df.index = df.index.tz_convert(b.ET).strftime("%Y-%m-%d")
            df = df[df.index < bugun]                              # yalniz tamamlanmis gunler
            if len(df):
                veri[s] = df
    return veri


def mod_yaris():
    """Her islem gununun ertesi sabahi: once uzun tutma plani (plan.py), sonra yaris. Ikisi ayni fiyat verisini kullanir."""
    import plan
    bugun = b.et_simdi().strftime("%Y-%m-%d")
    durum = b.json_oku(DOSYA, {})
    evren = sorted(a["symbol"] for a in b.alpaca_paper("GET", "/v2/assets", params={"status": "active", "asset_class": "us_equity"})
                   if a.get("exchange") in ("NASDAQ", "NYSE", "AMEX") and re.fullmatch(r"[A-Z]{1,5}", a["symbol"])
                   and not re.fullmatch(r"[A-Z]{4}[WRUF]", a["symbol"]) and not FON_DEGIL.search(a.get("name") or ""))
    elde = {p["s"] for kol in durum.get("kol", {}).values() for p in kol["acik"]} | \
           {s for kol in durum.get("kol", {}).values() for s in kol["bekleyen"]} | plan.elde()
    kisa = _cek(evren, 45, bugun, 300)                             # on eleme: yalniz likit hisselerin uzun gecmisi indirilir
    likit = {s for s, d in kisa.items() if (d["Close"] * d["Volume"]).median() >= 1e7 and d["Close"].iloc[-1] >= 4}
    gun, ad, O, H, C, D = matris(_cek(sorted(likit | elde | {"QQQ"}), 440, bugun, 100))
    print(f"YARIS evren {len(evren)}, likit {len(ad)}, {len(gun)} gun, son {gun[-1]}")
    hata = None
    try:
        plan.isle(gun, ad, O, C, D)
    except Exception as e:                                         # biri bozulursa digeri yine kaydedilsin, sonra hata bildirilsin
        print("PLAN hatasi:", repr(e))
        hata = e
    if durum.get("surum") == SURUM and durum["son_gun"] >= gun[-1] and durum.get("ozet"):
        print("YARIS: yeni gun yok")
    else:
        durum = yurut(durum, gun, ad, O, H, C, D)
        durum["ozet"] = ozetle(durum, gun, O, C, ad.index("QQQ"))
        b.json_yaz(DOSYA, durum)
        print("YARIS", durum["son_gun"], durum["ozet"], {k: len(v["bekleyen"]) for k, v in durum["kol"].items()})
    if hata:
        raise RuntimeError(f"plan: {hata}")
