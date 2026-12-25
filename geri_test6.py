"""GERI TEST 6: Gedik Yatirim teknik analiz egitimindeki kurallar, gunluk barlarla, gelecegi bilmeden.
Hisse: Nasdaq listesi (bugunku liste -> batan sirketler eksik, sonuclar olmasi gerekenden IYI gorunebilir),
sinyal gunu GERCEK fiyat 2-50 $, son 20 gun ortalama hacim >= 500 bin.
Sinyaller bolunme/birlesmeye gore duzeltilmis fiyatla hesaplanir; adet ve fiyat elemesi o gunku gercek fiyatla.
Ayni hissede ayni kuralin islemi surerken gelen yeni sinyal alinmaz. Kripto: 12 coin.
Sinyal gun kapanisinda; giris ERTESI GUN ACILISTA. 200 $ islem. Hisse: Midas 3 $ ve 0,40 $; kripto: %0,6 gidis-donus.

Kurallar (sunumdaki haliyle):
  HO50     : fiyat 50 gunluk ortalamayi yukari keserse al, asagi keserse sat ("ilk yorum").
  HO20_50  : 20 gunluk ortalama 50 gunlugu yukari keserse al, asagi keserse sat ("ikinci yorum").
  DIRENC   : kapanis son 60 gunun zirvesini hacim >= 1,5 x ortalama ile gecerse al (hacimsiz kirilim = boga tuzagi, alinmaz).
             Stop: kirilan seviyenin %3 alti (tuzak), en fazla 20 gun.
  BAYRAK   : son 10 gunde >= %20 yukselis (sap = X), ardindan 3-10 gun dar bant (genislik <= %10, hacim sapin altinda),
             kapanis bandin ustunde ve hacim >= 1,5 x ortalama -> al. Hedef = giris + X, stop = bant dibi, en fazla 20 gun.
  FIB      : yukselis trendinde (kapanis > 50 HO), son 40 gunun dip->tepe hareketinin %38,2-%61,8 geri cekilme bolgesinde
             yukari donus mumu (kapanis > dunku tepe) -> al. Stop = %61,8 alti (%78,6), hedef = onceki tepe, en fazla 20 gun.
"""
import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

import grafik_yorum
import nasdaq_swing_bot as b

GUN = 1010            # 5 x 180 gunluk dilim + gostergelerin isinmasi icin ~110 gun
DILIM = 5


def _sma(x, n):
    return x.rolling(n).mean()


def sinyaller(d):
    """d: gunluk OHLCV. Donus: [(kural, sinyal_idx, parametreler)]; giris sinyal gununden sonraki acilista."""
    c, h, l, v = (d[k].to_numpy(float) for k in ("Close", "High", "Low", "Volume"))
    s20 = pd.Series(c).rolling(20).mean().to_numpy()
    s50 = pd.Series(c).rolling(50).mean().to_numpy()
    hv = pd.Series(v).rolling(20).mean().shift(1).to_numpy()
    tepe60 = pd.Series(h).rolling(60).max().shift(1).to_numpy()
    out = []
    for i in range(60, len(c) - 1):
        if c[i] > s50[i] and c[i - 1] <= s50[i - 1]:
            out.append(("HO50", i, {"cikis": "ho50"}))
        if s20[i] > s50[i] and s20[i - 1] <= s50[i - 1]:
            out.append(("HO20_50", i, {"cikis": "ho2050"}))
        hacimli = v[i] >= 1.5 * hv[i]
        if c[i] > tepe60[i] and c[i - 1] <= tepe60[i - 1] and hacimli:
            out.append(("DIRENC", i, {"stop": tepe60[i] * 0.97, "gun": 20}))
        if hacimli:
            for k in range(3, 11):
                a0, a1 = i - k - 10, i - k
                if a0 < 0:
                    break
                sl, sh = l[a0:a1].min(), h[a0:a1].max()
                if sl <= 0 or (sh - sl) / sl < 0.20:
                    continue
                ust, alt = h[a1:i].max(), l[a1:i].min()
                if (ust - alt) / ust > 0.10 or v[a1:i].mean() >= v[a0:a1].mean():
                    continue
                if c[i] > ust and c[i - 1] <= ust:
                    out.append(("BAYRAK", i, {"stop": alt, "hedef_x": sh - sl, "gun": 20}))
                break
        if c[i] > s50[i] and c[i] > h[i - 1]:
            ph, pl = h[i - 40:i], l[i - 40:i]
            ti = int(np.argmax(ph))
            if 0 < ti < 39:
                di = int(np.argmin(pl[:ti + 1]))
                tp, dp = ph[ti], pl[di]
                if ti > di and tp > dp:
                    f382, f618, f786 = tp - 0.382 * (tp - dp), tp - 0.618 * (tp - dp), tp - 0.786 * (tp - dp)
                    if f618 <= l[i] <= f382 and c[i] < tp:
                        out.append(("FIB", i, {"stop": f786, "hedef": tp, "gun": 20}))
    return out


def _ind(d):
    """Tez (Marmara Univ. 2019, BIST30) en iyi siraladigi DEMA, %R, CCI, DI ve en kotu siraladigi RSI, MFI."""
    c, h, l, v = (d[k].astype(float) for k in ("Close", "High", "Low", "Volume"))
    e = c.ewm(span=20, adjust=False).mean()
    dema = 2 * e - e.ewm(span=20, adjust=False).mean()
    wr = -100 * (h.rolling(14).max() - c) / (h.rolling(14).max() - l.rolling(14).min())
    tp = (h + l + c) / 3
    cci = (tp - tp.rolling(20).mean()) / (0.015 * tp.rolling(20).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True))
    up, dn = h.diff(), -l.diff()
    pdm = up.where((up > dn) & (up > 0), 0.0)
    mdm = dn.where((dn > up) & (dn > 0), 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    pdi = 100 * pdm.ewm(alpha=1 / 14, adjust=False).mean() / atr
    mdi = 100 * mdm.ewm(alpha=1 / 14, adjust=False).mean() / atr
    fark = c.diff()
    rsi = 100 - 100 / (1 + fark.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
                       / (-fark.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean())
    para = tp * v
    pozitif = para.where(tp > tp.shift(), 0.0).rolling(14).sum()
    negatif = para.where(tp < tp.shift(), 0.0).rolling(14).sum()
    mfi = 100 - 100 / (1 + pozitif / negatif)
    return {k: x.to_numpy() for k, x in dict(c=c, dema=dema, wr=wr, cci=cci, pdi=pdi, mdi=mdi, rsi=rsi, mfi=mfi).items()}


def sinyaller_tez(d):
    """Her indikatorun yaygin yorumu: alis sinyali -> giris; cikis sinyali ya da 30 gun (kesisimlerde 250 gun)."""
    z = _ind(d)
    c, dema, wr, cci, pdi, mdi, rsi, mfi = (z[k] for k in ("c", "dema", "wr", "cci", "pdi", "mdi", "rsi", "mfi"))
    kurallar = {
        "T_DEMA": (lambda i: c[i] > dema[i] and c[i - 1] <= dema[i - 1], c < dema, 250),
        "T_%R": (lambda i: wr[i] > -80 and wr[i - 1] <= -80, (wr < -20) & (np.roll(wr, 1) >= -20), 30),
        "T_CCI": (lambda i: cci[i] > -100 and cci[i - 1] <= -100, (cci < 100) & (np.roll(cci, 1) >= 100), 30),
        "T_DI": (lambda i: pdi[i] > mdi[i] and pdi[i - 1] <= mdi[i - 1], mdi > pdi, 250),
        "T_RSI": (lambda i: rsi[i] > 30 and rsi[i - 1] <= 30, (rsi < 70) & (np.roll(rsi, 1) >= 70), 30),
        "T_MFI": (lambda i: mfi[i] > 20 and mfi[i - 1] <= 20, (mfi < 80) & (np.roll(mfi, 1) >= 80), 30),
    }
    out = []
    for i in range(60, len(c) - 1):
        for ad, (giris, cikis, gun) in kurallar.items():
            if giris(i):
                out.append((ad, i, {"cikis_dizi": cikis, "gun": gun}))
    return out


def sinyaller_mum(d):
    """Klasik dip donus mumlari. Hepsi icin on kosul: son 10 gunde en az %5 dusus (dipte olmali).
    CEKIC: alt golge >= 2 x govde, ust golge <= govde/2 (ya da cok kucuk), govde ust ucte.
    YUTAN: dun kirmizi, bugun yesil ve bugunun govdesi dunku govdeyi tamamen sariyor.
    DOJI : govde <= gun araliginin %10'u; ONAY: ertesi gun kapanis doji tepesinin ustunde (o gun sinyal sayilir).
    SABAH_YILDIZI: 2 gun once buyuk kirmizi, dun kucuk govde (asagi bosluklu), bugun yesil ve ilk mumun ortasini geciyor.
    Islem: ertesi acilista giris, stop = formasyonun en dusugu, hedef = 2 x risk, en fazla 10 gun."""
    o, h, l, c = (d[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    out = []
    for i in range(12, len(c) - 1):
        if not c[i - 1] <= 0.95 * c[i - 11:i - 1].max():
            continue
        govde = abs(c[i] - o[i])
        aralik = h[i] - l[i]
        if aralik <= 0:
            continue
        alt_g, ust_g = min(o[i], c[i]) - l[i], h[i] - max(o[i], c[i])
        if govde > 0 and alt_g >= 2 * govde and ust_g <= max(govde * 0.5, aralik * 0.1):
            out.append(("M_CEKIC", i, {"stop": l[i], "r2": True, "gun": 10}))
        if c[i - 1] < o[i - 1] and c[i] > o[i] and o[i] <= c[i - 1] and c[i] >= o[i - 1] and govde > abs(c[i - 1] - o[i - 1]):
            out.append(("M_YUTAN", i, {"stop": min(l[i], l[i - 1]), "r2": True, "gun": 10}))
        a1 = h[i - 1] - l[i - 1]
        if a1 > 0 and abs(c[i - 1] - o[i - 1]) <= 0.1 * a1 and c[i] > h[i - 1]:
            out.append(("M_DOJI", i, {"stop": min(l[i], l[i - 1]), "r2": True, "gun": 10}))
        g2 = o[i - 2] - c[i - 2]
        if g2 > 0 and g2 >= 0.6 * (h[i - 2] - l[i - 2]) and abs(c[i - 1] - o[i - 1]) <= 0.3 * g2 \
                and max(o[i - 1], c[i - 1]) < c[i - 2] and c[i] > o[i] and c[i] > (o[i - 2] + c[i - 2]) / 2:
            out.append(("M_SABAH", i, {"stop": min(l[i - 2:i + 1]), "r2": True, "gun": 10}))
    return out


def islem(d, kural, i, p, maliyet):
    """Giris sinyal gununden sonraki acilista. maliyet(giris, cikis) -> net. Donus: (net, sinyal gunu, cikis sirasi)."""
    o, h, l, c = (d[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    s20 = pd.Series(c).rolling(20).mean().to_numpy()
    s50 = pd.Series(c).rolling(50).mean().to_numpy()
    j0 = i + 1
    giris = o[j0]
    if giris <= 0:
        return None
    stop = p.get("stop")
    hedef = p.get("hedef") or (giris + p["hedef_x"] if p.get("hedef_x") else None)
    if p.get("r2") and p.get("stop") is not None:
        hedef = giris + 2 * (giris - p["stop"])
    if (stop is not None and stop >= giris) or (hedef is not None and hedef <= giris):
        return None                                         # acilis stopun altinda ya da hedefin ustunde: islem yok
    maks = p.get("gun", 250)
    son = min(len(c) - 1, j0 + maks)
    cikis = None
    for j in range(j0, son + 1):
        if stop is not None and l[j] <= stop:
            cikis = min(o[j], stop) if j > j0 else stop
            break
        if hedef is not None and h[j] >= hedef:
            cikis = max(o[j], hedef) if j > j0 else hedef
            break
        if p.get("cikis") == "ho50" and c[j] < s50[j]:
            cikis = c[j]
            break
        if p.get("cikis") == "ho2050" and s20[j] < s50[j]:
            cikis = c[j]
            break
        if p.get("cikis_dizi") is not None and p["cikis_dizi"][j]:
            cikis = c[j]
            break
    if cikis is None:
        # sure doldu ya da islem hala acik: son kapanistan degerlenir (acik kazananlari atmak sonucu kotu gosterir)
        cikis, j = c[son], son
    return maliyet(giris, cikis), d.index[i], j


def _rapor(baslik, sonuc, dilimler):
    satir = [baslik]
    for kural in ["HO50", "HO20_50", "DIRENC", "BAYRAK", "FIB", "T_DEMA", "T_%R", "T_CCI", "T_DI", "T_RSI", "T_MFI",
                  "M_CEKIC", "M_YUTAN", "M_DOJI", "M_SABAH"]:
        for etiket, lst in sorted(sonuc.get(kural, {}).items()):
            if not lst:
                continue
            v = [x[0] for x in lst]
            parca = []
            for (a, z) in dilimler:
                w = [x[0] for x in lst if a <= x[1] < z]
                parca.append(f"{sum(w) / len(w):+.2f}" if w else "-")
            satir.append(f"{kural:8s} {etiket:6s} n={len(v):5d} isabet=%{100 * sum(x > 0 for x in v) / len(v):3.0f} "
                         f"ort={sum(v) / len(v):+6.2f}$  6 aylik dilimler(ort): " + " ".join(parca))
    return satir


def _degerlendir(d, sinyaller_, maliyet_yap, uygun=None):
    """Sinyalleri sirayla isler; ayni kuralda acik islem varken geleni atlar. Uretir: (kural, i, net listesi, gun)."""
    mesgul = {}
    for kural, i, p in sorted(sinyaller_, key=lambda x: x[1]):
        if i < mesgul.get(kural, -1) or (uygun is not None and not uygun(i)):
            continue
        r = islem(d, kural, i, p, maliyet_yap(i))
        if r:
            mesgul[kural] = r[2]
            yield kural, i, r[0], r[1]


def mod_geri_test6():
    bit = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    bas = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=GUN)).strftime("%Y-%m-%d")
    simdi = pd.Timestamp.now(tz="UTC")
    dilimler = [(simdi - pd.Timedelta(days=180 * (k + 1)), simdi - pd.Timedelta(days=180 * k)) for k in range(DILIM)][::-1]
    # --- hisse
    semb = b.nasdaq_sembolleri()
    hisse, ham, eksik = {}, {}, 0
    def indir(is_):
        k, tip = is_
        return tip, b.alpaca_barlar(semb[k:k + 200], "1Day", bas, bit, feed="sip", duzeltme=tip)
    with ThreadPoolExecutor(4) as havuz:
        for tip, (d, hata) in havuz.map(indir, [(k, t) for k in range(0, len(semb), 200) for t in ("split", "raw")]):
            if hata:
                print("veri hatasi", tip, hata)
                eksik += 1
            (hisse if tip == "split" else ham).update(d)
    print("hisse verisi:", len(hisse), "| bolunme/birlesme gecirmis:",
          sum(1 for s in hisse if s in ham and abs(ham[s]["Close"].iloc[0] / hisse[s]["Close"].iloc[0] - 1) > 0.02))
    sonuc = {}
    kullanilan = set()
    for s, d in hisse.items():
        r = ham.get(s)
        if len(d) < 120 or r is None or not r.index.equals(d.index):
            continue
        hv = _sma(r["Volume"], 20).to_numpy()
        ham_c, ham_o = r["Close"].to_numpy(float), r["Open"].to_numpy(float)

        def maliyet_yap(i):                                  # brut sonuc: adet o gunku GERCEK acilis fiyatiyla
            adet = math.floor(200 / ham_o[i + 1]) if ham_o[i + 1] > 0 else 0
            return lambda g, c_: adet * ham_o[i + 1] * (c_ / g - 1)

        for kural, i, brut, gun in _degerlendir(d, sinyaller(d) + sinyaller_tez(d) + sinyaller_mum(d), maliyet_yap,
                                                lambda i: 2 <= ham_c[i] <= 50 and hv[i] >= 500_000):
            kullanilan.add(s)
            etiketler = [("3$", 3.0), ("0.4$", 0.4)]
            if kural in ("DIRENC", "BAYRAK", "FIB", "HO20_50") or kural.startswith("M_"):   # grafik kontrolu ise yariyor mu?
                gk = b.grafik_kontrol(d.iloc[max(0, i - 80):i + 1])
                if gk:
                    etiketler.append(("3$G" + ("iyi" if gk["puan"] >= 3 else "zyf"), 3.0))
                y = grafik_yorum.yorumla(d.iloc[max(0, i - 120):i + 1])                     # sade yorum ise yariyor mu?
                if y and y["denge"]:
                    etiketler.append(("3$Y" + ("iyi" if y["denge"] > 0 else "zyf"), 3.0))
            for etiket, kom in etiketler:
                sonuc.setdefault(kural, {}).setdefault(etiket, []).append((brut - kom, gun))
    print("kosula giren hisse:", len(kullanilan))
    rapor = _rapor("HISSE (Nasdaq, 200 $/islem):", sonuc, dilimler)
    # --- kripto
    import kripto
    kr = kripto.kripto_barlar(["BTC/USD", "ETH/USD", "SOL/USD", "LTC/USD", "LINK/USD", "AVAX/USD", "DOGE/USD",
                                "XRP/USD", "BCH/USD", "UNI/USD", "AAVE/USD", "DOT/USD"], "1Day", bas)
    ksonuc = {}
    for s, d in kr.items():
        d = d[d.index < simdi.normalize()]
        for kural, _, net, gun in _degerlendir(d, sinyaller(d) + sinyaller_tez(d) + sinyaller_mum(d),
                                               lambda i: lambda g, c_: 200 / (g * 1.003) * c_ * 0.997 - 200):
            ksonuc.setdefault(kural, {}).setdefault("%0.6", []).append((net, gun))
    rapor += [""] + _rapor("KRIPTO (12 coin, 200 $/islem):", ksonuc, dilimler)
    if eksik:
        rapor.insert(0, f"⚠️ VERİ EKSİK: {eksik} veri grubu indirilemedi, sonuçlara güvenme.")
    print("\n".join(rapor))
    open("geri_test6_sonuc.txt", "w").write("\n".join(rapor))
    b.bildir("📚 GEDİK SUNUMU KURALLARI – GEÇMİŞ TEST (yaklaşık 2,5 yıl, günlük, ertesi gün açılışta giriş)\n\n"
             + "\n".join(rapor) + "\n\nYatırım tavsiyesi değildir.", "Geri test 6", "default", "books")
