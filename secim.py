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
     "aktif" icin ayrica guven >= SECIM_GUVEN gerekir; gecmis testte zarar eden tur (b.GECMIS_TEST) aktif olamaz.
  aktif   -> bildirim + sanal islem (sanal cuzdan b.CUZDAN_TURLERI turlerini bu karara bakmadan dener)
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
UYARI_DOSYA = os.path.join(b.DURUM_DIR, "uyari_gecmis.json")          # radar, momentum, erken
UYARI_SONUC_DOSYA = os.path.join(b.DURUM_DIR, "uyari_sonuc.json")
KIRILIM_BEKLEYEN = {"hazir", "radar", "momentum", "erken"}           # giris ancak fiyat giris seviyesini asarsa
SECIM_GUN = 20
SECIM_MIN_ISLEM = 15
SECIM_REJIM_MIN = 10
SECIM_MIN_GUN = 5          # "aktif" icin en az 5 farkli gun (kapatmak kolay, acmak zor)
SECIM_GUVEN = 0.80        # ortalamanin gercekten arti olma olasiligi (yaklasik) en az bu kadar olmali
SONUC_SURUM = 3           # olcum kurali degisince artar; eski surumle olculen gunler yeniden hesaplanir
BILGI_TURLERI = {"tara_g_iyi", "tara_g_zayif"}     # yalniz karsilastirma: acip kapatma karari yok


def _dk(ts):
    return ts.hour * 60 + ts.minute


def net_kz(adet, giris, cikis, sonuc):
    """Komisyon + kayma dusulmus sonuc. Hedef satisi limit emirdir, kaymaz; digerleri piyasa fiyatindan kotu dolar."""
    al, sat = giris * (1 + b.KAYMA), cikis * (1 if sonuc == "hedef" else 1 - b.KAYMA)
    return round(adet * (sat - al) - 2 * b.KOMISYON, 2)


def sinyal_sonucu(k, df, kapanis=950):
    """df: o gunun 1 dk barlari (ET indeksli); kapanis: islemin kapatildigi dakika (yarim gunde 12:50). Donus: (net $, sonuc) ya da None (islem olusmadi)."""
    sa, dk = (int(x) for x in k["an"].split(":"))
    t0 = sa * 60 + dk
    dakikalar = df.index.hour * 60 + df.index.minute
    sonra = df[(dakikalar > t0) & (dakikalar < kapanis)]
    if sonra.empty:
        return None
    giris, stop, hedef = float(k["giris"]), float(k["stop"]), float(k["hedef"])
    if k["tur"] in KIRILIM_BEKLEYEN:                         # giris ancak zirve kirilirsa
        kiran = sonra[sonra["High"] >= giris]
        if kiran.empty:
            return None
        sonra = sonra.loc[kiran.index[0]:]
    giris = max(giris, float(sonra["Open"].iloc[0]))          # fiyat girisin ustunde acildiysa o fiyattan alinir
    if giris >= hedef:
        return None                                           # hedefin ustune sicradi: kovalama, islem yok
    if k["tur"] in KIRILIM_BEKLEYEN - {"hazir"} and giris > float(k["giris"]) * 1.05:
        return None                                           # girisin %5'ten fazla ustunde acildi: bot da "kovalama" der
    adet = max(1, math.floor(b.SERMAYE / giris))
    cikis, sonuc = float(sonra["Close"].iloc[-1]), "kapanis"
    for _, r in sonra.iterrows():
        if r["Low"] <= stop:
            cikis, sonuc = min(float(r["Open"]), stop), "stop"
            break
        if r["High"] >= hedef:
            cikis, sonuc = max(float(r["Open"]), hedef), "hedef"
            break
    return net_kz(adet, giris, cikis, sonuc), sonuc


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
        r = sinyal_sonucu(k, df, b.pozisyon_kapatma_dk(gun))
        if r:
            sonuc.append({"sembol": k["sembol"], "an": k["an"], "tur": k["tur"], "net": r[0], "sonuc": r[1],
                          "bildirildi": bool(k.get("bildirildi")), "surum": SONUC_SURUM})
    return sonuc


TARA_GIRIS_GUN, TARA_TUTMA_GUN = b.TARA_GIRIS_GUN, b.TARA_TUTMA_GUN      # sanal islemle ayni sayilar (tek yerden)


def tara_degerlendir(bugun):
    """Sabah listesindeki (Tara) adaylar: gunluk SIP barlariyla. Donus: {gun: [sonuc, ...]} .
    Suren islemler son kapanistan degerlenir: yalniz bitenler sayilsaydi stoplar hemen, kazananlar 10 gun sonra
    gorunur ve sonuc oldugundan kotu cikardi. Ayni hissede onceki islem surerken gelen tekrar liste sayilmaz."""
    tg = b.json_oku(os.path.join(b.DURUM_DIR, "tara_gecmis.json"), {})
    gunler = [g for g in sorted(tg) if g < bugun][-40:]
    semboller = sorted({a["sembol"] for g in gunler for a in tg[g] if a.get("giris")})
    if not semboller:
        return {}
    bas = (pd.Timestamp(min(gunler)) - pd.Timedelta(days=3)).strftime("%Y-%m-%d")
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    veri, duz = {}, {}
    for i in range(0, len(semboller), 200):
        for hedef_veri, tip in ((veri, "raw"), (duz, "split")):
            d, hata = b.alpaca_barlar(semboller[i:i + 200], "1Day", bas, bit, feed="sip", duzeltme=tip)
            if hata:
                print("SECIM tara veri hatasi:", hata)
                return {}
            hedef_veri.update(d)
    sonuc, mesgul = {}, {}                                            # mesgul: sembol -> onceki islemin/beklemenin son gunu
    for g in gunler:
        for a in tg[g]:
            df = veri.get(a["sembol"])
            if df is None or not a.get("giris"):
                continue
            df = df.copy()
            df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
            if g <= mesgul.get(a["sembol"], ""):
                continue                                              # ayni hissede onceki liste hala izleniyor
            dz = duz.get(a["sembol"])
            if dz is not None and len(dz) == len(df):
                df["oran"] = df["Close"].to_numpy() / dz["Close"].to_numpy()
            else:
                df["oran"] = 1.0
            df = df[(df.index >= g) & (df.index < bugun)]            # yalnizca tamamlanmis gunler
            if df.empty:
                continue
            giris, stop, hedef = float(a["giris"]), float(a["stop"]), float(a["hedef"])
            kademe = giris + (hedef - giris) / 3
            gi = next((i for i in range(min(TARA_GIRIS_GUN, len(df))) if df["Close"].iloc[i] >= giris), None)
            if gi is None:
                mesgul[a["sembol"]] = df.index[min(TARA_GIRIS_GUN, len(df)) - 1]
                continue                                              # henuz giris yok ya da hic olmadi
            fiyat = float(df["Close"].iloc[gi])
            if fiyat > giris * 1.05 or fiyat >= hedef:
                continue                                              # giristen cok uzakta kapandi: kovalama, islem yok
            adet = max(1, math.floor(b.SERMAYE / fiyat))
            cur_stop, cikis, neden = stop, None, None
            sonraki = df.iloc[gi + 1:gi + 1 + TARA_TUTMA_GUN]
            if sonraki.empty:
                mesgul[a["sembol"]] = df.index[gi]
                continue                                              # bugun girildi: olculecek gun yok
            oran = df["oran"].iloc[:gi + 1 + TARA_TUTMA_GUN]
            if (oran / oran.iloc[0] - 1).abs().max() > 0.02:
                print("SECIM tara: bolunme/birlesme var, sayilmadi:", a["sembol"], g)
                continue                                              # seviyeler artik gecersiz
            son_gun = sonraki.index[-1]
            for son_gun, r in sonraki.iterrows():
                if r["Low"] <= cur_stop:
                    cikis, neden = min(float(r["Open"]), cur_stop), "stop"
                    break
                if r["High"] >= hedef:
                    cikis, neden = max(float(r["Open"]), hedef), "hedef"
                    break
                if r["High"] >= kademe:
                    cur_stop = max(cur_stop, fiyat)                   # 1. kademede stop girise
            if cikis is None:
                cikis = float(sonraki["Close"].iloc[-1])
                neden = "sure" if len(sonraki) == TARA_TUTMA_GUN else "acik"
            mesgul[a["sembol"]] = son_gun
            x = {"sembol": a["sembol"], "an": "kapanis", "tur": a.get("tur") or "tara", "sonuc": neden,
                 "net": net_kz(adet, fiyat, cikis, neden), "bildirildi": True}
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
    def o_sabah(g):                                           # g'nin kendi bari henuz yoksa (bu sabah) son tamamlanan gun
        once = etiket[etiket.index < g]
        return str(once.iloc[-1]) if len(once) else "bilinmiyor"
    return {g: o_sabah(g) for g in gunler}, str(etiket.iloc[-1])


def istatistik(kayitlar):
    if not kayitlar:
        return {"islem": 0, "gun": 0}
    net = [x["net"] for x in kayitlar]
    yari = len(net) // 2
    return {"islem": len(net), "isabet": round(100 * sum(n > 0 for n in net) / len(net)), "ort": round(sum(net) / len(net), 2),
            "toplam": round(sum(net), 2), "ilk_yari": round(sum(net[:yari]), 2), "son_yari": round(sum(net[yari:]), 2),
            "gun": len({x.get("gun") for x in kayitlar}), "guven": guven(net)}


def guven(net):
    """Ortalama kazancin sifirdan buyuk olma olasiligi (normal yaklasim). Az ya da oynak sonuc dusuk guven verir."""
    n = len(net)
    if n < 2:
        return 0.0
    ort = sum(net) / n
    hata = math.sqrt(sum((x - ort) ** 2 for x in net) / (n - 1) / n)
    return round(0.5 * (1 + math.erf(ort / hata / math.sqrt(2))), 2) if hata else float(ort > 0)


def karar(ist, rejim_ist, tur=None):
    if ist["islem"] < SECIM_MIN_ISLEM:
        return "ogrenme"
    if not (ist["ort"] > 0 and ist["ilk_yari"] > 0 and ist["son_yari"] > 0):
        return "pasif"
    if rejim_ist and rejim_ist["islem"] >= SECIM_REJIM_MIN and rejim_ist["ort"] <= 0:
        return "pasif"
    if ist["gun"] < SECIM_MIN_GUN:
        return "ogrenme"                                      # karli gorunuyor ama henuz az gun: acmadan once bekle
    if ist["guven"] < SECIM_GUVEN or b.GECMIS_TEST.get(tur, {}).get("ort", 0) < 0:
        return "ogrenme"                                      # sans olabilir ya da gecmis testte zarar etti
    return "aktif"


def eksikleri_olc(kaynak_yol, sonuc_yol, bugun):
    """Kaynaktaki (gun -> sinyaller) olculmemis gecmis gunleri olcer, sonuc dosyasina yazar ve doner."""
    kaynak, sonuclar = b.json_oku(kaynak_yol, {}), b.json_oku(sonuc_yol, {})
    for gun in sorted(kaynak):
        if gun >= bugun or (gun in sonuclar and all(x.get("surum") == SONUC_SURUM for x in sonuclar[gun])):
            continue
        s = gunu_degerlendir(gun, kaynak[gun])
        if s is not None:
            sonuclar[gun] = s
            print(f"SECIM: {gun} degerlendirildi, {len(s)} islem ({os.path.basename(kaynak_yol)})")
    for eski in sorted(sonuclar)[:-60]:
        del sonuclar[eski]
    b.json_yaz(sonuc_yol, sonuclar)
    return sonuclar


def kiyas_yaz(bugun):
    """Paneldeki karsilastirma: sanal hesabin ilk gununden beri QQQ'nun acilis/kapanislari (temettu ve bolunme duzeltilmis)."""
    gunler = sorted(b.json_oku(os.path.join(b.DURUM_DIR, "sanal_alpaca.json"), {}))
    if not gunler or gunler[0] >= bugun:
        return
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    d, hata = b.alpaca_barlar(["QQQ"], "1Day", gunler[0], bit, feed="sip", duzeltme="all")
    if hata or "QQQ" not in d:
        print("KIYAS verisi yok:", hata)                     # eski dosya kalir
        return
    df = d["QQQ"]
    df.index = df.index.tz_convert(ET).strftime("%Y-%m-%d")
    df = df[df.index < bugun]                                 # yalniz tamamlanmis gunler
    if len(df):
        b.json_yaz(os.path.join(b.DURUM_DIR, "kiyas.json"),
                   {"QQQ": {g: [round(float(r["Open"]), 2), round(float(r["Close"]), 2)] for g, r in df.iterrows()}})


def secim_yap(bildirim=True):
    """Sabah calisir: eksik gunleri degerlendirir, bugunun secimini yazar ve doner."""
    bugun = b.et_simdi().strftime("%Y-%m-%d")
    canli_sonuc = eksikleri_olc(os.path.join(b.DURUM_DIR, "canli.json"), SONUC_DOSYA, bugun)
    uyari_sonuc = eksikleri_olc(UYARI_DOSYA, UYARI_SONUC_DOSYA, bugun)
    sonuclar = {g: canli_sonuc.get(g, []) + uyari_sonuc.get(g, []) for g in set(canli_sonuc) | set(uyari_sonuc)}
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
    try:
        kiyas_yaz(bugun)
    except Exception as e:                                    # panel susu: secimi asla durdurmasin
        print("KIYAS hatasi:", repr(e))
    if bildirim:
        try:
            __import__("denetim").aylik(bugun, canli_sonuc, uyari_sonuc)
        except Exception as e:
            print("DENETIM hatasi:", repr(e))
    durum, ist_tum = {}, {}
    for tur, liste in sorted(turler.items()):
        ist = istatistik(liste)
        rist = istatistik([x for x in liste if x["rejim"] == bugun_rejim])
        if tur not in BILGI_TURLERI:
            durum[tur] = karar(ist, rist, tur)
        ist_tum[tur] = {"genel": ist, "rejim": rist}
    secim = {"tarih": bugun, "rejim": bugun_rejim, "gun_sayisi": len(gunler), "durum": durum, "istatistik": ist_tum}
    onceki = b.json_oku(SECIM_DOSYA, {}).get("durum", {})
    b.json_yaz(SECIM_DOSYA, secim)
    print("SECIM", secim)
    if bildirim:
        b.bildir_sessiz(secim_mesaji(secim) + b.FOOTER, "Nasdaq SECIM", "default", "clipboard")
        degisen = [f"{ISARET[d]} {ADLAR.get(t, t)}: {ist_tum[t]['genel']['islem']} işlem, ortalama {ist_tum[t]['genel']['ort']:+.2f} $"
                   for t, d in durum.items() if d != onceki.get(t, "ogrenme") and "aktif" in (d, onceki.get(t))
                   or t in b.TELEFON_TURLERI and d != onceki.get(t, "ogrenme")]
        if degisen:                                           # yalnizca telefona geleni degistiren kararlar
            b.bildir("🔔 Uyarı durumu değişti\n" + "\n".join(degisen) + b.FOOTER, "Nasdaq DURUM", "high", "bell")
    return secim


ADLAR = {"hazir": "Hazırlanıyor", "kirilim": "Kırılım", "sikisma": "Yükseliş başlıyor", "acilis": "Açılış hamlesi",
         "ani": "Ani yükseliş", "haber": "Haber", "tara": "Sabah listesi (Tara)", "radar": "Radar",
         "momentum": "Momentum", "erken": "Erken momentum", "yenile": "Yenileme",
         "tara_g_iyi": "Sabah listesi, grafik 3-4/4", "tara_g_zayif": "Sabah listesi, grafik 0-2/4"}
ISARET = {"aktif": "✅ aktif", "ogrenme": "🧪 deneme", "pasif": "⛔ kapalı"}
REJIM_AD = {"yukselis": "yükselen 📈", "dusus": "düşen 📉", "yatay": "yatay ↔️", "bilinmiyor": "bilinmiyor"}


def secim_mesaji(s):
    satir = [f"🌅 Günün seçimi · {s['tarih']}", f"Piyasa (küçük hisseler, IWM): {REJIM_AD.get(s['rejim'], s['rejim'])}",
             f"Son {s['gun_sayisi']} günün sinyalleri 200 $, komisyon ve alış-satış farkıyla ölçüldü:"]
    for tur, d in s["durum"].items():
        g = s["istatistik"][tur]["genel"]
        satir.append(f"{ISARET[d]} {ADLAR.get(tur, tur)}: {g['islem']} işlem, isabet %{g.get('isabet', 0)}, "
                     f"ort. {g.get('ort', 0):+.2f} $ ({g.get('gun', 0)} gün, güven %{100 * g.get('guven', 0):.0f})")
    for tur in sorted(BILGI_TURLERI & set(s["istatistik"])):
        g = s["istatistik"][tur]["genel"]
        satir.append(f"ℹ️ {ADLAR[tur]}: {g['islem']} işlem, ort. {g.get('ort', 0):+.2f} $ (yalnız karşılaştırma)")
    if not s["durum"]:
        satir.append("Henüz ölçülecek sinyal yok.")
    satir.append(f"\nAktif: bildirim + sanal işlem (en az {SECIM_MIN_ISLEM} işlem, {SECIM_MIN_GUN} gün iki dönemde de artı ve %{100 * SECIM_GUVEN:.0f} güven gerekir). "
                 f"Deneme: yeterli veri birikene kadar etiketli bildirim. "
                 "Kapalı: bildirim yok, ölçülmeye devam eder.")
    return "\n".join(satir)


def mod_secim():
    if not b.alpaca_var():
        print("ALPACA anahtari yok")
        return
    secim_yap()
