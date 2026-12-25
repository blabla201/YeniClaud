"""GRAFIK YORUMU: gunluk mumlardan sade Turkce yorum. Yalniz bilgi verir; aday secmez, elemez, "al" demez.
(Geri test 6: buradaki kurallarin hicbiri tek basina 3 $ komisyonla kar getirmedi.)"""
import pandas as pd

import nasdaq_swing_bot as b

MUM_ADI = {"M_CEKIC": "çekiç", "M_YUTAN": "yutan boğa", "M_DOJI": "onaylı doji", "M_SABAH": "sabah yıldızı"}


def son_mum(d):
    """Son tamamlanmis mumun anlami. Dip donus formasyonlari geri_test6 ile ayni tanimdan gelir."""
    from geri_test6 import sinyaller_mum
    x = d.tail(40)
    x = pd.concat([x, x.tail(1)])                      # fonksiyon son bari islem gunu sayar; son mum da incelensin
    adlar = [MUM_ADI[k] for k, i, _ in sinyaller_mum(x) if i == len(x) - 2]
    if adlar:
        return 1, f"düşüşten sonra {' + '.join(adlar)}: alıcılar geri geliyor olabilir"
    (o1, c1), (o, h, l, c) = d[["Open", "Close"]].iloc[-2], d[["Open", "High", "Low", "Close"]].iloc[-1]
    aralik = h - l
    if aralik <= 0:
        return 0, "hareket yok"
    if c1 > o1 and c < o and o >= c1 and c <= o1:
        return -1, "yutan ayı: satıcılar dünkü yükselişi geri aldı"
    if (h - max(o, c)) / aralik >= 0.6:
        return -1, "uzun üst fitil: yukarı gitti ama satış yedi"
    if (min(o, c) - l) / aralik >= 0.6:
        return 1, "uzun alt fitil: düşüşte alıcı geldi"
    if abs(c - o) / aralik <= 0.1:
        return 0, "kararsız mum: alıcı ve satıcı dengede"
    guclu = abs(c - o) / aralik >= 0.6
    if c > o:
        return (1 if guclu else 0), "güçlü yeşil mum: alıcılar baskın" if guclu else "yeşil ama zayıf mum"
    return (-1 if guclu else 0), "güçlü kırmızı mum: satıcılar baskın" if guclu else "kırmızı ama zayıf mum"


def yorumla(df):
    """Donus: {"sonuc": metin, "satirlar": [...], "denge": -5..5} ya da None (veri yetersiz)."""
    try:
        d = df.dropna(subset=["Open", "High", "Low", "Close", "Volume"]).astype(float)
        if len(d) < 60:
            return None
        c, v = d["Close"], d["Volume"]
        fiyat = float(c.iloc[-1])
        s20, s50 = b.sma(c, 20), b.sma(c, 50)
        satir, puan = [], []

        ust20, ust50, artan = fiyat > s20.iloc[-1], fiyat > s50.iloc[-1], s50.iloc[-1] > s50.iloc[-11]
        if ust20 and ust50 and artan:
            p, t = 1, "yükseliş (20 ve 50 günlük ortalamaların üstünde)"
        elif not ust20 and not ust50:
            p, t = -1, ("zayıflıyor" if artan else "düşüş") + " (20 ve 50 günlük ortalamaların altında)"
        elif ust20 and not artan:
            p, t = 0, "toparlanma denemesi (kısa vade yukarı, uzun vade hâlâ aşağı)"
        elif not ust20 and artan:
            p, t = 0, "yükseliş içinde geri çekilme"
        else:
            p, t = 0, "yönsüz"
        puan.append(p); satir.append(f"Trend: {t}")

        r = float(b.rsi(c).iloc[-1])
        m, ms = b.macd(c)
        fark = m - ms
        gucleniyor = fark.iloc[-1] > fark.iloc[-4]
        if r >= 70:
            p, t = -1, f"çok hızlı yükselmiş, soluklanma riski var (RSI {r:.0f})"
        elif r <= 30:
            p, t = -1, f"çok zayıf, satış baskısı sürüyor (RSI {r:.0f})"
        elif fark.iloc[-1] > 0 and gucleniyor:
            p, t = 1, f"yükseliş gücü artıyor (RSI {r:.0f})"
        elif fark.iloc[-1] < 0 and not gucleniyor:
            p, t = -1, f"güç kaybediyor (RSI {r:.0f})"
        else:
            p, t = 0, f"net değil (RSI {r:.0f})"
        puan.append(p); satir.append(f"Güç: {t}")

        p, t = son_mum(d)
        puan.append(p); satir.append(f"Son mum: {t}")

        direnc, destek = float(d["High"].tail(20).max()), float(d["Low"].tail(10).min())
        temas = b.direnc_temas(d, direnc)
        yukari, asagi = (direnc / fiyat - 1) * 100, (1 - destek / fiyat) * 100
        satir.append(f"Direnç {b.f2(direnc)} $ (%{yukari:.1f} yukarıda, {temas} kez denendi) · "
                     f"destek {b.f2(destek)} $ (%{asagi:.1f} aşağıda)")

        kat = float(v.iloc[-1]) / max(float(v.iloc[-21:-1].mean()), 1)
        yon = c.diff().tail(10)
        alis, satis = float(v.tail(10)[yon > 0].sum()), float(v.tail(10)[yon < 0].sum())
        if alis > 1.2 * satis:
            p, t = 1, "yükselen günlerde daha çok işlem var"
        elif satis > 1.2 * alis:
            p, t = -1, "düşen günlerde daha çok işlem var"
        else:
            p, t = 0, "alış ve satış günleri dengeli"
        puan.append(p); satir.append(f"Hacim: normalin {kat:.1f} katı, {t}")

        denge = sum(puan)
        sonuc = ("grafik olumlu" if denge >= 3 else "hafif olumlu" if denge >= 1 else "karışık, net yön yok" if denge == 0
                 else "hafif zayıf" if denge >= -2 else "grafik zayıf")
        satir.append(f"Dikkat: {b.f2(direnc)} $ hacimle geçilmeden kırılım yok; {b.f2(destek)} $ altı görünümü bozar")
        return {"sonuc": sonuc, "satirlar": satir, "denge": denge}
    except Exception as e:
        print("grafik yorumu hatasi:", repr(e))
        return None


def metin(y):
    return f"🧠 Grafik yorumu: {y['sonuc']}\n" + "\n".join("   • " + s for s in y["satirlar"]) + "\n   (Yalnız bilgi: geçmiş testte kazananı seçmedi.)"
