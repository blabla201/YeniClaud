"""UZUN TUTMA DENEMESI: sakin giden guclu hisselerden 2 tane al, yaklasik 1 yil tut. Sahte 200 $, gercek fiyat, emir gondermez.

KANITLANMIS DEGIL. 10 yillik testte (geri_test16, 2017-2026, bitmemis son tur dahil) 30 planin hicbiri olcuyu gecemedi:
iki yarida da denemelerin en az %75'i artida olmaliydi. En yakini bu plan: %75 / %73, ortanca 200 -> 364 $, ayni surede QQQ 1.002 $.
30 plan icinden sonuca bakilarak secildi, yani gelecekte daha kotu cikmasi beklenir; bu yuzden yalniz sahte parayla izlenir.
  - Ay basinda (ilk islem gununun kapanisi): gunluk islem tutari >= 20 mn $, fiyat >= 5 $, 60 gunluk oynakligi < %3 olan hisselerin
    son 1 yilda (son ay haric) en guclu 50'si.
  - Para bossa listeden 2 hisse gune bagli karma ile secilir ("en iyisi" bilinemez), ertesi acilista 100'er $ alinir.
  - 250 islem gunu sonra kapanista satilir, sonraki ay basinda yeniden alinir. Alis ve satis ayri 1,5 $ + %0,1.
"""
import hashlib
import os

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
import yaris as y

DOSYA = os.path.join(b.DURUM_DIR, "plan.json")
SURUM, N, TUTMA, LISTE, OYNAKLIK = 1, 2, 250, 50, .03
TEST = {"donem": "2017-2026", "arti_ilk": 75, "arti_son": 73, "arti_tum": 75, "ortanca": 364, "kotu10": 105, "qqq": 1002, "sinir": 75, "gecti": False}


def aylik_liste(gun, C, D, q):
    """Her ay basi gunu icin aday matrisi ve 12 aylik getiri (son ay haric)."""
    T = len(gun)
    d20 = pd.DataFrame(D).rolling(20).median().shift(1).to_numpy()
    likit = (d20 >= 2e7) & np.isfinite(C) & (C >= 5)
    likit[:, q] = False
    sakin = likit & (pd.DataFrame(C).pct_change(fill_method=None).rolling(60).std().to_numpy() < OYNAKLIK)
    m12 = np.full(C.shape, np.nan)
    if T > 252:
        m12[252:] = C[231:T - 21] / C[:T - 252] - 1
    sira = pd.DataFrame(np.where(sakin, m12, np.nan)).rank(axis=1, ascending=False).to_numpy()
    aybasi = np.array([i > 0 and gun[i][:7] != gun[i - 1][:7] for i in range(T)])[:, None]
    return (sira <= LISTE) & aybasi, m12


def sec(gun, adaylar):
    return sorted(adaylar, key=lambda s: hashlib.md5(f"{gun}|{s}".encode()).hexdigest())[:N]


def deger(p, O, son, i, yer, sut):
    e, j = yer[p["giris"]], sut[p["s"]]
    return (p["tutar"] - y.KOMISYON) * son[i, j] * (1 - y.KAYMA) / (O[e, j] * (1 + y.KAYMA)) - y.KOMISYON


def yurut(d, gun, ad, O, C, D):
    """Durumu son islenen gunden gun[-1]'e ilerletir. Fiyatlar duzeltilmis; alis fiyati her seferinde alis gununden okunur."""
    yer, sut, q = {g: i for i, g in enumerate(gun)}, {s: j for j, s in enumerate(ad)}, ad.index("QQQ")
    m, m12 = aylik_liste(gun, C, D, q)
    son = pd.DataFrame(C).ffill().to_numpy()

    def liste(i):
        return {"gun": gun[i], "hisse": [{"s": ad[j], "fiyat": round(float(C[i, j]), 2), "yil": round(100 * float(m12[i, j]))} for j in np.nonzero(m[i])[0]]}
    if d.get("surum") != SURUM:
        d = {"surum": SURUM, "baslangic": gun[-1], "son_gun": gun[-1], "nakit": y.TUTAR, "bekleyen": [], "acik": [], "kapanan": [], "ilk_alis": None}
        onceki = np.nonzero(m.any(1))[0]
        d["liste"] = liste(onceki[-1]) if len(onceki) else None             # yalniz gostermek icin; alim ilk ay basinda
        d["mesaj"] = d["liste"]["gun"] if d["liste"] else None
    for i in range(next((i for i, g in enumerate(gun) if g > d["son_gun"]), len(gun)), len(gun)):
        if d["bekleyen"]:
            pay = d["nakit"] / N
            for s in d["bekleyen"]:
                j = sut.get(s)
                if j is not None and np.isfinite(O[i, j]) and O[i, j] > 0:
                    d["acik"].append({"s": s, "giris": gun[i], "tutar": round(pay, 2), "fiyat": round(float(O[i, j]), 2)})
                    d["nakit"] = round(d["nakit"] - pay, 2)
                    d["ilk_alis"] = d["ilk_alis"] or gun[i]
            d["bekleyen"] = []
        for p in d["acik"]:
            p["gun"], p["net"] = i - yer[p["giris"]] + 1, round(deger(p, O, son, i, yer, sut) - p["tutar"], 2)
        for p in [p for p in d["acik"] if p["gun"] >= TUTMA]:
            d["nakit"] = round(d["nakit"] + max(0.0, p["tutar"] + p["net"]), 2)
            d["kapanan"].append(dict(p, cikis=gun[i]))
            d["acik"].remove(p)
        if m[i].any():
            d["liste"] = liste(i)
            if not d["acik"] and d["nakit"] > 5 * N:
                d["bekleyen"] = sec(gun[i], [x["s"] for x in d["liste"]["hisse"]])
        d["son_gun"] = gun[i]
    d["deger"] = round(d["nakit"] + sum(p["tutar"] + p["net"] for p in d["acik"]), 2)
    d["qqq"] = round(y.TUTAR + y.net(O[yer[d["ilk_alis"]], q], son[-1, q]), 2) if d["ilk_alis"] in yer else d.get("qqq")
    d["test"], d["tutma"] = TEST, TUTMA
    return d


def mesajlar(d):
    """Gonderilecek mesajlar; ayni liste ve ayni satis icin bir kez."""
    out, tarih = [], lambda g: f"{int(g[8:])} {'Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık'.split()[int(g[5:7]) - 1]} {g[:4]}"
    if d["liste"] and d["liste"]["gun"] != d.get("mesaj"):
        d["mesaj"] = d["liste"]["gun"]
        s = [f"📋 AYIN HİSSE LİSTESİ · {tarih(d['mesaj'])}", f"Sakin giden, son 1 yılda en güçlü {len(d['liste']['hisse'])} hisse:", ", ".join(x["s"] for x in d["liste"]["hisse"]), ""]
        if d["bekleyen"]:
            bitis = (pd.Timestamp(d["mesaj"]) + pd.Timedelta(days=364)).strftime("%Y-%m-%d")
            s.append(f"🧪 Sahte hesap sıradaki açılışta alıyor: " + ", ".join(f"{x} ({d['nakit'] / N:.0f} $)" for x in d["bekleyen"]) + f". Tutma süresi yaklaşık 1 yıl ({tarih(bitis)} civarı).")
        elif d["acik"]:
            s.append("🧪 Sahte hesap elindekini tutuyor: " + ", ".join(f"{p['s']} {p['net']:+.2f} $" for p in d["acik"]))
        out.append("\n".join(s + ["", "Deneme aşamasında, sahte para. Kazandırdığı kanıtlanmadı."]))
    if d["acik"] and d["acik"][0]["gun"] == TUTMA - 1 and d.get("satis_mesaj") != d["acik"][0]["giris"]:
        d["satis_mesaj"] = d["acik"][0]["giris"]
        out.append("⏰ SATIŞ GÜNÜ\nSahte hesap sıradaki işlem gününün kapanışında satıyor: " + ", ".join(f"{p['s']} {p['net']:+.2f} $" for p in d["acik"]) + "\nYeni liste gelecek ayın başında.")
    return out


def son_fiyatlar(semboller):
    """Bugunun son IEX fiyatlari (gercek zamanli, ucretsiz)."""
    n = b.et_simdi()
    f = lambda t: t.astimezone(b.ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
    d, hata = b.alpaca_barlar(sorted(semboller), "1Min", f(n - pd.Timedelta(minutes=120)), f(n), feed="iex")
    if hata:
        raise RuntimeError(hata)
    return {s: float(x["Close"].iloc[-1]) for s, x in d.items() if len(x)}


def kapanis_satirlari():
    """Kapanis raporundaki uzun tutma bolumu. Kesin deger ertesi sabah yaris isinde hesaplanir."""
    d = b.json_oku(DOSYA, {})
    if d.get("bekleyen"):
        return [f"Bu sabah açılışta alındı: {', '.join(d['bekleyen'])}. İlk sonuç yarınki raporda."]
    if not d.get("acik"):
        return [f"Hesapta {d.get('deger', y.TUTAR):.2f} $ var. Hisse yok, alım gelecek ayın ilk günlerinde."]
    fiyat, top, satir = son_fiyatlar({p["s"] for p in d["acik"]}), d["nakit"], []
    for p in d["acik"]:
        oran = fiyat.get(p["s"], 0) * (1 - y.KAYMA) / (p["fiyat"] * (1 + y.KAYMA))
        dunku = (p["net"] + p["tutar"] + y.KOMISYON) / (p["tutar"] - y.KOMISYON)
        if not .6 < oran / dunku < 1.67:                      # fiyat yok ya da bolunme olabilir: sabahki kesin hesaba birak
            oran = dunku
        v = (p["tutar"] - y.KOMISYON) * oran - y.KOMISYON
        top += v
        satir.append(f"• {p['s']}: {v - p['tutar']:+.2f} $ ({p['gun'] + 1}. gün / {TUTMA})")
    return [f"Hesapta {top:.2f} $ var (başlangıç {y.TUTAR:.0f} $, toplam {top - y.TUTAR:+.2f} $)."] + satir


def elde():
    d = b.json_oku(DOSYA, {})
    return {p["s"] for p in d.get("acik", [])} | set(d.get("bekleyen", []))


def isle(gun, ad, O, C, D):
    d = b.json_oku(DOSYA, {})
    if d.get("surum") == SURUM and d["son_gun"] >= gun[-1]:
        print("PLAN: yeni gun yok")
        return
    d = yurut(d, gun, ad, O, C, D)
    m = mesajlar(d)
    b.json_yaz(DOSYA, d)                                      # once yaz: mesaj iki kez gitmesin
    print("PLAN", d["son_gun"], "deger", d["deger"], "qqq", d["qqq"], "acik", [(p["s"], p["net"]) for p in d["acik"]], "bekleyen", d["bekleyen"],
          "liste", d["liste"] and (d["liste"]["gun"], [x["s"] for x in d["liste"]["hisse"]]))
    for x in m:
        b.bildir(x + b.FOOTER, "Nasdaq PLAN", "default", "calendar")
