"""KRIPTO: komisyonu dusuk piyasada basit, onceden sabitlenmis kurallar. Ayar taramasi YOK (sans eseri iyi gorunen
kurali secmemek icin). Her strateji 200 $ ile, alis ve satista %0,25 komisyon + %0,05 kayma.

Stratejiler:
  al_tut   : karsilastirma icin; baslangicta al, tut.
  donchian : gunluk; kapanis son 20 gunun en yuksegini gecerse al, son 10 gunun en dusugunun altina inerse sat.
  rsi2     : gunluk; fiyat 200 gunluk ortalamanin ustundeyken 2 gunluk RSI 10'un altina inerse al,
             kapanis 5 gunluk ortalamanin ustune cikinca sat.
  grid     : saatlik; her ayin basinda son 30 gunun en dusuk-en yuksek araligina 10 kademe kurulur. Fiyat bir kademeye
             inince o kademe kadar alinir, bir ust kademeye cikinca satilir. Ay sonunda elde kalan piyasadan satilir.

Modlar:
  kripto_test : son ~2 yil, 6 aylik dilimler halinde sonuc (gecmis test).
  kripto      : ileriye donuk sanal test. KRIPTO_BASLANGIC'tan sonraki veriye ayni kurallar uygulanir (hic gorulmemis veri).
                Her calismada bastan hesaplanir; yeni acilan/kapanan islemler bildirilir, gunde bir ozet gelir.
"""
import json
import math
import os

import numpy as np
import pandas as pd
import requests

import nasdaq_swing_bot as b

KRIPTO_SEMBOLLER = ["BTC/USD", "ETH/USD", "SOL/USD"]
KRIPTO_SERMAYE = 200.0
KRIPTO_KOMISYON = 0.0025          # alis ve satista ayri ayri (Alpaca kripto, en dusuk hacim kademesi)
KRIPTO_KAYMA = 0.0005
KRIPTO_BASLANGIC = "2026-12-22"   # ileriye donuk testin basladigi gun (UTC)
KRIPTO_DOSYA = os.path.join(b.DURUM_DIR, "kripto.json")
KRIPTO_URL = "https://data.alpaca.markets/v1beta3/crypto/us/bars"
STRATEJILER = ["al_tut", "donchian", "rsi2", "grid"]
ADLAR = {"al_tut": "Al-tut (karşılaştırma)", "donchian": "Trend (20 gün kırılım)",
         "rsi2": "Düşüşte al (RSI2)", "grid": "Grid (aralık)"}


def kripto_barlar(semboller, timeframe, start):
    """Her sembol ayri sorgulanir (cok sembollu sorguda bazi semboller eksik donebiliyor)."""
    out = {}
    for s in semboller:
        out.update(_kripto_barlar([s], timeframe, start))
    eksik = [s for s in semboller if s not in out]
    if eksik:
        print("KRIPTO veri yok:", eksik)
    return out


def _kripto_barlar(semboller, timeframe, start):
    basliklar = {"APCA-API-KEY-ID": b.ALPACA_KEY, "APCA-API-SECRET-KEY": b.ALPACA_SECRET} if b.ALPACA_KEY else {}
    ham, token = {}, None
    for _ in range(200):
        prm = {"symbols": ",".join(semboller), "timeframe": timeframe, "start": start, "limit": 10000, "sort": "asc"}
        if token:
            prm["page_token"] = token
        r = requests.get(KRIPTO_URL, params=prm, headers=basliklar, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"kripto veri HTTP {r.status_code}: {r.text[:140]}")
        j = r.json()
        for s, lst in (j.get("bars") or {}).items():
            ham.setdefault(s, []).extend(lst)
        token = j.get("next_page_token")
        if not token:
            break
    out = {}
    for s, lst in ham.items():
        df = pd.DataFrame(lst)
        df.index = pd.to_datetime(df["t"], utc=True)
        df = df.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        out[s] = df[["Open", "High", "Low", "Close", "Volume"]].sort_index()
        out[s] = out[s][~out[s].index.duplicated()]
    return out


def gunluk(h):
    d = h.resample("1D").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
    d = d.dropna()
    if len(d) and h.index[-1] < d.index[-1] + pd.Timedelta(hours=23):
        d = d.iloc[:-1]                                    # bugunun gunluk mumu bitmedi: sinyal icin kullanma
    return d


def _al(fiyat):
    return fiyat * (1 + KRIPTO_KAYMA) * (1 + KRIPTO_KOMISYON)        # 1 birimin maliyeti


def _sat(fiyat):
    return fiyat * (1 - KRIPTO_KAYMA) * (1 - KRIPTO_KOMISYON)        # 1 birimden eline gecen


def _islem(giris_ts, giris, cikis_ts, cikis, para):
    """para $ ile giris'te alip cikis'ta satmanin net sonucu."""
    adet = para / _al(giris)
    return {"giris_ts": str(giris_ts), "giris": round(giris, 4), "cikis_ts": str(cikis_ts) if cikis_ts is not None else None,
            "cikis": round(cikis, 4) if cikis is not None else None,
            "net": round(adet * _sat(cikis) - para, 2) if cikis is not None else None}


def _gunluk_strateji(d, bas, giris_kosul, cikis_kosul):
    """Gunluk kapanista sinyal, ayni kapanistan islem. Tum para tek pozisyonda, kazanc/kayip birikir."""
    para, acik, islemler = KRIPTO_SERMAYE, None, []
    for i in range(len(d)):
        ts = d.index[i]
        if ts < bas:
            continue
        c = float(d["Close"].iloc[i])
        if acik is None and giris_kosul(i):
            acik = (ts, c, para)
        elif acik is not None and cikis_kosul(i):
            t = _islem(acik[0], acik[1], ts, c, acik[2])
            para += t["net"]
            islemler.append(t)
            acik = None
    son = float(d["Close"].iloc[-1])
    if acik is not None:
        t = _islem(acik[0], acik[1], None, None, acik[2])
        t["anlik"] = round(acik[2] / _al(acik[1]) * _sat(son) - acik[2], 2)
        islemler.append(t)
    return islemler


def s_al_tut(h, bas):
    d = gunluk(h)
    d = d[d.index >= bas]
    if d.empty:
        return []                                          # baslangictan beri henuz tamamlanmis gun yok
    t = _islem(d.index[0], float(d["Close"].iloc[0]), None, None, KRIPTO_SERMAYE)
    t["anlik"] = round(KRIPTO_SERMAYE / _al(t["giris"]) * _sat(float(d["Close"].iloc[-1])) - KRIPTO_SERMAYE, 2)
    return [t]


def s_donchian(h, bas):
    d = gunluk(h)
    ust = d["High"].rolling(20).max().shift(1)
    alt = d["Low"].rolling(10).min().shift(1)
    c = d["Close"]
    return _gunluk_strateji(d, bas, lambda i: c.iloc[i] > ust.iloc[i], lambda i: c.iloc[i] < alt.iloc[i])


def s_rsi2(h, bas):
    d = gunluk(h)
    c = d["Close"]
    fark = c.diff()
    kazanc = fark.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean()
    kayip = (-fark.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean()
    rsi = 100 - 100 / (1 + kazanc / kayip.replace(0, np.nan))
    sma200, sma5 = c.rolling(200).mean(), c.rolling(5).mean()
    return _gunluk_strateji(d, bas, lambda i: c.iloc[i] > sma200.iloc[i] and rsi.iloc[i] < 10,
                            lambda i: c.iloc[i] > sma5.iloc[i])


def s_grid(h, bas, kademe=10):
    """Ay basinda kurulan, sadece dususte alan grid. Her kademe para/kademe $. Ay sonunda kalan mal satilir."""
    para, islemler = KRIPTO_SERMAYE, []
    h = h[h.index >= bas - pd.Timedelta(days=31)]
    aylar = sorted({(ts.year, ts.month) for ts in h.index if ts >= bas})
    son = float(h["Close"].iloc[-1])
    for (y, m) in aylar:
        ay_bas = max(pd.Timestamp(year=y, month=m, day=1, tz="UTC"), bas)
        ay_bit = pd.Timestamp(year=y, month=m, day=1, tz="UTC") + pd.offsets.MonthBegin(1)
        gecmis = h[(h.index >= ay_bas - pd.Timedelta(days=30)) & (h.index < ay_bas)]
        ay = h[(h.index >= ay_bas) & (h.index < ay_bit)]
        if len(gecmis) < 24 * 20 or ay.empty:
            continue
        lo, hi = float(gecmis["Low"].min()), float(gecmis["High"].max())
        seviye = list(np.geomspace(lo, hi, kademe + 1))
        dilim = para / kademe
        tutulan = {}                                       # kademe -> (ts, fiyat)
        for ts, r in ay.iterrows():
            for i in sorted(list(tutulan)):                # once sat (onceki barlarda alinmislar)
                if r["High"] >= seviye[i + 1]:
                    g = tutulan.pop(i)
                    t = _islem(g[0], g[1], ts, max(float(r["Open"]), seviye[i + 1]), dilim)
                    para += t["net"]
                    islemler.append(t)
            for i in range(kademe):
                if i not in tutulan and r["Low"] <= seviye[i] < r["Open"]:
                    tutulan[i] = (ts, seviye[i])
        bitti = ay_bit <= h.index[-1]
        for i, g in tutulan.items():
            if bitti:
                t = _islem(g[0], g[1], ay.index[-1], float(ay["Close"].iloc[-1]), dilim)
                para += t["net"]
            else:
                t = _islem(g[0], g[1], None, None, dilim)
                t["anlik"] = round(dilim / _al(g[1]) * _sat(son) - dilim, 2)
            islemler.append(t)
    return islemler


FONK = {"al_tut": s_al_tut, "donchian": s_donchian, "rsi2": s_rsi2, "grid": s_grid}


def ozet(islemler):
    kapali = [t for t in islemler if t["net"] is not None]
    acik = sum(t.get("anlik", 0) for t in islemler if t["net"] is None)
    net = sum(t["net"] for t in kapali)
    return {"islem": len(kapali), "isabet": round(100 * sum(t["net"] > 0 for t in kapali) / len(kapali)) if kapali else 0,
            "net": round(net, 2), "acik": round(acik, 2), "toplam": round(net + acik, 2)}


def mod_kripto_test():
    bas_veri = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=930)).strftime("%Y-%m-%d")
    veri = kripto_barlar(KRIPTO_SEMBOLLER, "1Hour", bas_veri)
    simdi = pd.Timestamp.now(tz="UTC").normalize()
    dilimler = [(simdi - pd.Timedelta(days=180 * (k + 1)), simdi - pd.Timedelta(days=180 * k)) for k in range(4)][::-1]
    sonuc, satirlar = {}, []
    for st in STRATEJILER:
        for s in KRIPTO_SEMBOLLER:
            h = veri.get(s)
            if h is None:
                continue
            for (d0, d1) in dilimler:
                parca = h[h.index < d1]
                o = ozet(FONK[st](parca, d0))
                sonuc.setdefault(st, {}).setdefault(s, []).append(dict(o, bas=str(d0.date()), bit=str(d1.date())))
        toplamlar = [sum(x["toplam"] for s in sonuc[st] for x in sonuc[st][s] if x["bas"] == str(d0.date()))
                     for (d0, _) in dilimler]
        satirlar.append(f"{ADLAR[st]}: " + " | ".join(f"{t:+.0f}$" for t in toplamlar)
                        + f"  (toplam {sum(toplamlar):+.0f}$, {len(KRIPTO_SEMBOLLER)} coin × 200$)")
    print(json.dumps(sonuc, indent=1))
    b.json_yaz(os.path.join(b.DURUM_DIR, "kripto_test.json"), {"dilimler": [[str(a.date()), str(c.date())] for a, c in dilimler],
                                                              "sonuc": sonuc})
    b.bildir("🪙 KRİPTO GEÇMİŞ TEST (BTC, ETH, SOL; her biri 200 $, komisyon %0,25+kayma dahil)\n"
             "6 aylık dilimler, eskiden yeniye:\n" + "\n".join(satirlar)
             + "\n\nKurallar önceden sabit, ayar taraması yok. Yatırım tavsiyesi değildir.", "Kripto test", "default", "coin")


KRIPTO_PAPER_STRATEJI = "rsi2"     # Alpaca paper hesapta gercek (sanal parali) emirle izlenen strateji


def paper_emir(s, taraf):
    """Alpaca paper: alis 200 $ notional piyasa emri; satis pozisyonu kapatir. Donus: kisa aciklama."""
    if not b.ALPACA_KEY:
        return "paper anahtari yok"
    try:
        if taraf == "al":
            o = b.alpaca_paper("POST", "/v2/orders", json={"symbol": s, "notional": str(int(KRIPTO_SERMAYE)), "side": "buy",
                                                         "type": "market", "time_in_force": "gtc",
                                                         "client_order_id": f"kr-{s.replace('/', '')}-{pd.Timestamp.now(tz='UTC'):%Y%m%d%H%M}"})
            return f"paper alış emri gönderildi ({o.get('status', '?')})"
        b.alpaca_paper("DELETE", "/v2/positions/" + s.replace("/", ""))
        return "paper pozisyon kapatıldı"
    except Exception as e:
        return f"paper emir hatası: {str(e)[:120]}"


def mod_kripto():
    bas = pd.Timestamp(KRIPTO_BASLANGIC, tz="UTC")
    veri = kripto_barlar(KRIPTO_SEMBOLLER, "1Hour", (bas - pd.Timedelta(days=320)).strftime("%Y-%m-%d"))
    kayit = b.json_oku(KRIPTO_DOSYA, {})
    gorulen = set(kayit.get("gorulen", []))
    yeni, durum = [], {}
    for st in STRATEJILER:
        for s in KRIPTO_SEMBOLLER:
            h = veri.get(s)
            if h is None or h.index[-1] < bas:
                continue
            isl = FONK[st](h, bas)
            durum.setdefault(st, {})[s] = ozet(isl)
            if st == "al_tut":
                continue
            for t in isl:
                for anahtar, metin in ((f"{st}|{s}|{t['giris_ts']}|al", f"🟢 {ADLAR[st]} · {s} ALIŞ {t['giris']}"),
                                       (f"{st}|{s}|{t['giris_ts']}|sat", f"🔴 {ADLAR[st]} · {s} SATIŞ {t['cikis']} → net {t['net']:+.2f} $"
                                        if t["net"] is not None else None)):
                    if metin and anahtar not in gorulen:
                        gorulen.add(anahtar)
                        taze = pd.Timestamp.now(tz="UTC") - pd.Timestamp(t["cikis_ts"] if anahtar.endswith("sat") else t["giris_ts"]) \
                            < pd.Timedelta(days=2)
                        if st == KRIPTO_PAPER_STRATEJI and taze:
                            metin += " · " + paper_emir(s, "sat" if anahtar.endswith("sat") else "al")
                        if st != "grid":                    # grid cok islem yapar; sadece gunluk ozette
                            yeni.append(metin)
    bugun = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    if yeni:
        b.bildir("🧪 KRİPTO SANAL İŞLEM\n" + "\n".join(yeni) + "\n\n(Sanal, gerçek para yok.)", "Kripto sanal", "default", "coin")
    if kayit.get("ozet_gun") != bugun:
        satir = []
        for st in STRATEJILER:
            x = durum.get(st, {})
            top = sum(v["toplam"] for v in x.values())
            isl = sum(v["islem"] for v in x.values())
            satir.append(f"{ADLAR[st]}: {top:+.2f} $ ({isl} kapanan işlem)")
        b.bildir(f"🪙 KRİPTO İLERİYE DÖNÜK TEST · {KRIPTO_BASLANGIC}'den beri\n(BTC, ETH, SOL; her strateji coin başına 200 $)\n"
                 + "\n".join(satir) + "\n\nSanal sonuç, komisyon dahil. Yatırım tavsiyesi değildir.", "Kripto özet", "low", "coin")
        kayit["ozet_gun"] = bugun
    kayit.update({"gorulen": sorted(gorulen), "durum": durum, "guncelleme": str(pd.Timestamp.now(tz="UTC"))})
    b.json_yaz(KRIPTO_DOSYA, kayit)


GENIS_SEMBOLLER = ["BTC/USD", "ETH/USD", "SOL/USD", "LTC/USD", "LINK/USD", "AVAX/USD", "DOGE/USD", "XRP/USD",
                   "BCH/USD", "UNI/USD", "AAVE/USD", "DOT/USD"]


def mod_kripto_genis():
    """Ayni sabit kurallar, daha fazla coin ve 2021'den beri yillik dilimler (gunluk barlar). Grid yok (saatlik veri gerekir,
    ilk testte zaten zararda)."""
    veri = kripto_barlar(GENIS_SEMBOLLER, "1Day", "2020-06-01")
    yillar = list(range(2021, pd.Timestamp.now(tz="UTC").year + 1))
    tablo, satir = {}, []
    for st in ["al_tut", "donchian", "rsi2"]:
        for s, h in veri.items():
            for y in yillar:
                d0 = pd.Timestamp(f"{y}-01-01", tz="UTC")
                parca = h[h.index < pd.Timestamp(f"{y + 1}-01-01", tz="UTC")]
                if parca.empty or parca.index[0] > d0 - pd.Timedelta(days=210) or parca.index[-1] < d0:
                    continue                                   # 200 gunluk ortalama icin yeterli gecmis yok
                o = ozet(FONK[st](parca, d0))
                tablo.setdefault(st, {}).setdefault(y, []).append((s, o))
        yil_top = []
        for y in yillar:
            lst = tablo.get(st, {}).get(y, [])
            if lst:
                yil_top.append(f"{y}: {sum(o['toplam'] for _, o in lst):+.0f}$ ({sum(o['toplam'] > 0 for _, o in lst)}/{len(lst)} coin artı)")
        hepsi = [o["toplam"] for y in tablo.get(st, {}) for _, o in tablo[st][y]]
        islem = [o["islem"] for y in tablo.get(st, {}) for _, o in tablo[st][y]]
        satir.append(f"{ADLAR[st]}: toplam {sum(hepsi):+.0f}$ · {sum(islem)} işlem · coin-yılların {sum(x > 0 for x in hepsi)}/{len(hepsi)}'i artı\n  "
                     + "\n  ".join(yil_top))
    for st in tablo:
        for y in tablo[st]:
            print(st, y, " ".join(f"{s}:{o['toplam']:+.0f}({o['islem']})" for s, o in tablo[st][y]))
    b.json_yaz(os.path.join(b.DURUM_DIR, "kripto_genis.json"),
               {st: {str(y): {s: o for s, o in v} for y, v in tablo[st].items()} for st in tablo})
    b.bildir(f"🪙 KRİPTO GENİŞ TEST ({len(veri)} coin, 2021'den beri, her coin-yıl 200 $, komisyon dahil)\n\n"
             + "\n\n".join(satir) + "\n\nKurallar ilk testtekiyle aynı (ayar değişmedi). Yatırım tavsiyesi değildir.",
             "Kripto geniş test", "default", "coin")
