"""SECIM: her uyari turunun son gunlerdeki gercek sonucuna gore hangi turlerin bugun bildirim gonderecegine karar verir.

Fikir (Trade Ideas "Holly" gece secmesi + Bitsgap "piyasa durumuna gore bot"):
  1. Bot her gun urettigi TUM sinyalleri (bildirilsin ya da bildirilmesin) durum/canli.json'a yazar.
  2. Sabah canli calisma baslarken, sonucu henuz hesaplanmamis gecmis gunlerin sinyalleri 1 dk SIP barlariyla
     (Alpaca, ucretsiz, gecikmeli) degerlendirilir: sinyalden SONRAKI barlarla stop / hedef / 15:50 kapanisi.
     200 $ islem, Midas komisyonu (alis + satis). Gelecek bilgisi kullanilmaz.
  3. Piyasa durumu (rejim): IWM'in (kucuk hisseler) dunku kapanisi 20 gunluk ortalamanin ustunde ve ortalama
     yukseliyorsa "yukselis", altinda ve dusuyorsa "dusus", digerleri "yatay".
  4. Her tur icin son 20 islem gunu: en az SECIM_MIN_ISLEM islem, ortalama net > 0 ve iki yarisi da artida ise "aktif";
     yeterli islem yoksa "ogrenme"; aksi halde "pasif". Bugunku rejimde en az 10 islem varsa ve o rejimde zarardaysa "pasif".
  aktif   -> bildirim + sanal islem
  ogrenme -> "deneme" etiketli bildirim, sanal islem yok
  pasif   -> bildirim yok (sinyal yine kaydedilir, olculmeye devam eder)
"""
import math
import os

import pandas as pd

import nasdaq_swing_bot as b

ET = b.ET
SECIM_DOSYA = os.path.join(b.DURUM_DIR, "secim.json")
SONUC_DOSYA = os.path.join(b.DURUM_DIR, "sinyal_sonuc.json")
SECIM_GUN = 20
SECIM_MIN_ISLEM = 15
SECIM_REJIM_MIN = 10
SECIM_MIN_GUN = 5          # "aktif" icin en az 5 farkli gun (kapatmak kolay, acmak zor)
KAPANIS_DK = 950          # 15:50


def _dk(ts):
    return ts.hour * 60 + ts.minute


def sinyal_sonucu(k, df):
    """df: o gunun 1 dk barlari (ET indeksli). Donus: (net $, sonuc) ya da None (islem olusmadi)."""
    sa, dk = (int(x) for x in k["an"].split(":"))
    t0 = sa * 60 + dk
    dakikalar = df.index.hour * 60 + df.index.minute
    sonra = df[(dakikalar > t0) & (dakikalar < KAPANIS_DK)]
    if sonra.empty:
        return None
    giris, stop, hedef = float(k["giris"]), float(k["stop"]), float(k["hedef"])
    if k["tur"] == "hazir":                                  # giris ancak zirve kirilirsa
        kiran = sonra[sonra["High"] >= giris]
        if kiran.empty:
            return None
        sonra = sonra.loc[kiran.index[0]:]
    adet = max(1, math.floor(b.SERMAYE / giris))
    cikis, sonuc = float(sonra["Close"].iloc[-1]), "kapanis"
    for _, r in sonra.iterrows():
        if r["Low"] <= stop:
            cikis, sonuc = min(float(r["Open"]), stop), "stop"
            break
        if r["High"] >= hedef:
            cikis, sonuc = max(float(r["Open"]), hedef), "hedef"
            break
    return round(adet * (cikis - giris) - 2 * b.KOMISYON, 2), sonuc


def gunu_degerlendir(gun, sinyaller):
    ilk, gorulen = [], set()
    for k in sorted(sinyaller, key=lambda x: x["an"]):
        anahtar = (k["sembol"], k["tur"])
        if anahtar in gorulen or not k.get("giris") or not k.get("stop") or not k.get("hedef"):
            continue
        gorulen.add(anahtar)
        ilk.append(k)
    semboller = sorted({k["sembol"] for k in ilk})
    bas = pd.Timestamp(f"{gun} 09:30", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    bit = pd.Timestamp(f"{gun} 16:00", tz=ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    barlar = {}
    for i in range(0, len(semboller), 50):
        d, hata = b.alpaca_barlar(semboller[i:i + 50], "1Min", bas, bit, feed="sip")
        if hata:
            print("SECIM bar hatasi:", gun, hata)
            return None                                       # eksik veriyle yanlis sonuc yazma; sonra tekrar denenir
        barlar.update(d)
    sonuc = []
    for k in ilk:
        df = barlar.get(k["sembol"])
        if df is None or df.empty:
            continue
        df = df.copy()
        df.index = df.index.tz_convert(ET)
        r = sinyal_sonucu(k, df)
        if r:
            sonuc.append({"sembol": k["sembol"], "an": k["an"], "tur": k["tur"], "net": r[0], "sonuc": r[1],
                          "bildirildi": bool(k.get("bildirildi"))})
    return sonuc


TARA_GIRIS_GUN = 5        # sabah listesi: 5 islem gunu icinde giris seviyesinin ustunde kapanis olmazsa islem yok
TARA_TUTMA_GUN = 10       # en fazla 10 islem gunu tutulur, sonra kapanistan cikilir


def tara_degerlendir(bugun):
    """Sabah listesindeki (Tara) adaylar: gunluk SIP barlariyla. Donus: {gun: [sonuc, ...]} (yalnizca bitmis islemler)."""
    tg = b.json_oku(os.path.join(b.DURUM_DIR, "tara_gecmis.json"), {})
    gunler = [g for g in sorted(tg) if g < bugun][-40:]
    semboller = sorted({a["sembol"] for g in gunler for a in tg[g] if a.get("giris")})
    if not semboller:
        return {}
    bas = (pd.Timestamp(min(gunler)) - pd.Timedelta(days=3)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    veri = {}
    for i in range(0, len(semboller), 200):
        d, hata = b.alpaca_barlar(semboller[i:i + 200], "1Day", bas, bit, feed="sip")
        if hata:
            print("SECIM tara veri hatasi:", hata)
            return {}
        veri.update(d)
    sonuc = {}
    for g in gunler:
        for a in tg[g]:
            df = veri.get(a["sembol"])
            if df is None or not a.get("giris"):
                continue
            df = df.copy()
            df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
            df = df[(df.index >= g) & (df.index < bugun)]            # yalnizca tamamlanmis gunler
            giris, stop, hedef = float(a["giris"]), float(a["stop"]), float(a["hedef"])
            kademe = giris + (hedef - giris) / 3
            gi = next((i for i in range(min(TARA_GIRIS_GUN, len(df))) if df["Close"].iloc[i] >= giris), None)
            if gi is None:
                continue                                              # henuz giris yok ya da hic olmadi
            fiyat = float(df["Close"].iloc[gi])
            if fiyat > giris * 1.05 or fiyat >= hedef:
                continue                                              # giristen cok uzakta kapandi: kovalama, islem yok
            adet = max(1, math.floor(b.SERMAYE / fiyat))
            cur_stop, cikis, neden = stop, None, None
            sonraki = df.iloc[gi + 1:gi + 1 + TARA_TUTMA_GUN]
            for _, r in sonraki.iterrows():
                if r["Low"] <= cur_stop:
                    cikis, neden = min(float(r["Open"]), cur_stop), "stop"
                    break
                if r["High"] >= hedef:
                    cikis, neden = max(float(r["Open"]), hedef), "hedef"
                    break
                if r["High"] >= kademe:
                    cur_stop = max(cur_stop, fiyat)                   # 1. kademede stop girise
            if cikis is None:
                if len(sonraki) < TARA_TUTMA_GUN:
                    continue                                          # islem suruyor: bitince sayilir
                cikis, neden = float(sonraki["Close"].iloc[-1]), "sure"
            x = {"sembol": a["sembol"], "an": "kapanis", "tur": "tara", "sonuc": neden,
                 "net": round(adet * (cikis - fiyat) - 2 * b.KOMISYON, 2), "bildirildi": True}
            sonuc.setdefault(g, []).append(x)
            if a.get("grafik") is not None:                   # grafik kontrolu ise yariyor mu? ayri olculur (yalniz bilgi)
                sonuc[g].append(dict(x, tur="tara_g_iyi" if a["grafik"] >= 3 else "tara_g_zayif"))
    return sonuc


def rejimler(gunler):
    """Her gun icin o sabah bilinen piyasa durumu (onceki gunun kapanisiyla). Ayrica yarin icin rejim."""
    bas = (pd.Timestamp(min(gunler)) - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    d, hata = b.alpaca_barlar(["IWM"], "1Day", bas, bit, feed="sip")
    if hata or "IWM" not in d:
        print("SECIM rejim verisi yok:", hata)
        return {}, "bilinmiyor"
    df = d["IWM"].copy()
    df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
    sma = df["Close"].rolling(20).mean()
    etiket = pd.Series("yatay", index=df.index)
    etiket[(df["Close"] > sma) & (sma > sma.shift(5))] = "yukselis"
    etiket[(df["Close"] < sma) & (sma < sma.shift(5))] = "dusus"
    etiket[sma.isna()] = "bilinmiyor"
    onceki = etiket.shift(1)                                  # o sabah bilinen = dunku kapanisa gore
    return {g: onceki.get(g, "bilinmiyor") for g in gunler}, str(etiket.iloc[-1])


def istatistik(kayitlar):
    if not kayitlar:
        return {"islem": 0, "gun": 0}
    net = [x["net"] for x in kayitlar]
    yari = len(net) // 2
    return {"islem": len(net), "isabet": round(100 * sum(n > 0 for n in net) / len(net)), "ort": round(sum(net) / len(net), 2),
            "toplam": round(sum(net), 2), "ilk_yari": round(sum(net[:yari]), 2), "son_yari": round(sum(net[yari:]), 2),
            "gun": len({x.get("gun") for x in kayitlar})}


def karar(ist, rejim_ist):
    if ist["islem"] < SECIM_MIN_ISLEM:
        return "ogrenme"
    if not (ist["ort"] > 0 and ist["ilk_yari"] > 0 and ist["son_yari"] > 0):
        return "pasif"
    if rejim_ist and rejim_ist["islem"] >= SECIM_REJIM_MIN and rejim_ist["ort"] <= 0:
        return "pasif"
    if ist["gun"] < SECIM_MIN_GUN:
        return "ogrenme"                                      # karli gorunuyor ama henuz az gun: acmadan once bekle
    return "aktif"


def secim_yap(bildirim=True):
    """Sabah calisir: eksik gunleri degerlendirir, bugunun secimini yazar ve doner."""
    bugun = b.et_simdi().strftime("%Y-%m-%d")
    canli = b.json_oku(os.path.join(b.DURUM_DIR, "canli.json"), {})
    sonuclar = b.json_oku(SONUC_DOSYA, {})
    for gun in sorted(canli):
        if gun >= bugun or gun in sonuclar:
            continue
        s = gunu_degerlendir(gun, canli[gun])
        if s is not None:
            sonuclar[gun] = s
            print(f"SECIM: {gun} degerlendirildi, {len(s)} islem")
    for eski in sorted(sonuclar)[:-60]:
        del sonuclar[eski]
    b.json_yaz(SONUC_DOSYA, sonuclar)
    gunler = sorted(sonuclar)[-SECIM_GUN:]
    try:
        tara = tara_degerlendir(bugun)
    except Exception as e:
        print("SECIM tara hatasi:", repr(e))
        tara = {}
    rejim_gun, bugun_rejim = rejimler(gunler + [bugun]) if gunler else ({}, "bilinmiyor")
    bugun_rejim = rejim_gun.get(bugun, bugun_rejim)
    turler = {}
    for g in gunler:
        for x in sonuclar[g]:
            turler.setdefault(x["tur"], []).append(dict(x, gun=g, rejim=rejim_gun.get(g, "bilinmiyor")))
    if tara:
        tara_rejim, _ = rejimler(sorted(tara))
        for g in sorted(tara):
            for x in tara[g]:
                turler.setdefault(x["tur"], []).append(dict(x, gun=g, rejim=tara_rejim.get(g, "bilinmiyor")))
    durum, ist_tum = {}, {}
    for tur, liste in sorted(turler.items()):
        ist = istatistik(liste)
        rist = istatistik([x for x in liste if x["rejim"] == bugun_rejim])
        durum[tur] = karar(ist, rist)
        ist_tum[tur] = {"genel": ist, "rejim": rist}
    secim = {"tarih": bugun, "rejim": bugun_rejim, "gun_sayisi": len(gunler), "durum": durum, "istatistik": ist_tum}
    b.json_yaz(SECIM_DOSYA, secim)
    print("SECIM", secim)
    if bildirim:
        b.bildir(secim_mesaji(secim) + b.FOOTER, "Nasdaq SECIM", "default", "clipboard")
    return secim


ADLAR = {"hazir": "Hazırlanıyor", "kirilim": "Kırılım", "sikisma": "Yükseliş başlıyor", "acilis": "Açılış hamlesi",
         "ani": "Ani yükseliş", "haber": "Haber", "tara": "Sabah listesi (Tara)",
         "tara_g_iyi": "Sabah listesi, grafik 3-4/4", "tara_g_zayif": "Sabah listesi, grafik 0-2/4"}
ISARET = {"aktif": "✅ aktif", "ogrenme": "🧪 deneme", "pasif": "⛔ kapalı"}
REJIM_AD = {"yukselis": "yükselen 📈", "dusus": "düşen 📉", "yatay": "yatay ↔️", "bilinmiyor": "bilinmiyor"}


def secim_mesaji(s):
    satir = [f"🌅 Günün seçimi · {s['tarih']}", f"Piyasa (küçük hisseler, IWM): {REJIM_AD.get(s['rejim'], s['rejim'])}",
             f"Son {s['gun_sayisi']} günün sinyalleri 200 $ ve komisyonla ölçüldü:"]
    for tur, d in s["durum"].items():
        g = s["istatistik"][tur]["genel"]
        satir.append(f"{ISARET[d]} {ADLAR.get(tur, tur)}: {g['islem']} işlem, isabet %{g.get('isabet', 0)}, "
                     f"ort. {g.get('ort', 0):+.2f} $ ({g.get('gun', 0)} gün)")
    if not s["durum"]:
        satir.append("Henüz ölçülecek sinyal yok.")
    satir.append(f"\nAktif: bildirim + sanal işlem (en az {SECIM_MIN_ISLEM} işlem, {SECIM_MIN_GUN} gün ve iki dönemde de artı gerekir). "
                 f"Deneme: yeterli veri birikene kadar etiketli bildirim. "
                 "Kapalı: bildirim yok, ölçülmeye devam eder.")
    return "\n".join(satir)


def mod_secim():
    if not b.alpaca_var():
        print("ALPACA anahtari yok")
        return
    secim_yap()
