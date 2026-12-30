"""BASLANGICTAN YAKALAMA TESTI: hisse daha yeni kipirdarken (toplam artis <%15) hacim patlamasi + haber ise yariyor mu?
Tum Nasdaq hisseleri (0,10-10 $), on eleme YOK, gercek 1 dk SIP. Yalniz hesaplanmis ozet yazar (ham fiyat/haber metni yazmaz).
Eksik: bugun listede olmayan (silinmis) hisseler yok."""
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import nasdaq_swing_bot as b

HABER = "https://data.alpaca.markets/v1beta1/news"
BAS = {"APCA-API-KEY-ID": b.ALPACA_KEY, "APCA-API-SECRET-KEY": b.ALPACA_SECRET}
CIK = [(.05, .05, 15), (.05, .10, 30), (.08, .16, 60), (.10, .30, 720), (.10, None, 5), (.10, None, 15), (.10, None, 60), (.10, "iz", 720)]
GEC = (1, 3)
TUR = [("liste", r"stocks? moving|movers|gainers|losers|most active|why .*(shares|stock)|trading (higher|lower)|shares (are|resumed|halted)|circuit breaker|stocks that|biggest"),
       ("arz", r"offering|registered direct|warrant|private placement|priced? .*(shares|units)|at-the-market"),
       ("birlesme", r"merger|acqui|buyout|tender offer|takeover|strategic alternatives|letter of intent"),
       ("ilac", r"fda|phase|clinical|trial|patients|clearance|orphan|designation"),
       ("anlasma", r"contract|agreement|partner|collaborat|order|award|supply|deploy|selected"),
       ("bilanco", r"q[1-4]|earnings|results|revenue|eps|guidance|sales"),
       ("kripto_yz", r"bitcoin|crypto|token|blockchain|treasury|\bai\b|artificial|quantum"),
       ("borsa", r"nasdaq|compliance|delist|reverse split|split")]
_kilit, _son = threading.Lock(), [0.0]


def _al(url, prm):
    """Dakikada en cok ~110 istek: ayni anahtari kullanan canli bot sikismasin."""
    for _ in range(10):
        with _kilit:
            bekle = _son[0] + 0.55 - time.time()
            if bekle > 0:
                time.sleep(bekle)
            _son[0] = time.time()
        try:
            r = requests.get(url, params=prm, headers=BAS, timeout=40)
        except Exception:
            time.sleep(3)
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code != 429 and r.status_code < 500:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:120]}")
        time.sleep(15)
    raise RuntimeError("istek basarisiz")


def _utc(gun, saat):
    return pd.Timestamp(f"{gun} {saat}", tz=b.ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def _tur(baslik):
    k = baslik.lower()
    return next((ad for ad, d in TUR if re.search(d, k)), "diger")


def _barlar(liste, gun):
    ham, tok = {}, None
    while True:
        prm = {"symbols": ",".join(liste), "timeframe": "1Min", "start": _utc(gun, "04:00"), "end": _utc(gun, "19:59"),
               "limit": 10000, "feed": "sip", "adjustment": "raw"}
        if tok:
            prm["page_token"] = tok
        j = _al(b.ALPACA_BARS, prm)
        for s, l in (j.get("bars") or {}).items():
            ham.setdefault(s, []).extend((q["t"], q["o"], q["h"], q["l"], q["c"], q["v"]) for q in l)
        tok = j.get("next_page_token")
        if not tok:
            return ham


def _haberler(liste, gun, onceki_gun):
    c = {}
    for k in range(0, len(liste), 40):
        tok = None
        while True:
            prm = {"symbols": ",".join(liste[k:k + 40]), "start": _utc(onceki_gun, "16:00"), "end": _utc(gun, "20:00"), "limit": 50, "sort": "asc"}
            if tok:
                prm["page_token"] = tok
            j = _al(HABER, prm)
            for n in j.get("news") or []:
                t = pd.Timestamp(n["created_at"]).tz_convert(b.ET)
                dk = t.hour * 60 + t.minute - (0 if t.strftime("%Y-%m-%d") == gun else 1440)
                for s in n.get("symbols") or []:
                    c.setdefault(s, []).append((dk, _tur(n.get("headline") or ""), len(n.get("symbols") or [])))
            tok = j.get("next_page_token")
            if not tok:
                break
    return c


def _sonuc(dk, x, T, ref):
    """Her gecikme x cikis icin brut yuzde. T aninin kapanisindan sonra, ilk islem goren mumun acilisindan alinir."""
    r = []
    for g in GEC:
        m = np.nonzero(dk >= T + g)[0]
        if not len(m) or dk[m[0]] > T + g + 5:
            r.append(None)
            continue
        q, qd = x[m], dk[m]
        gi = q[0, 0]
        satir = [round(float(gi / ref - 1), 4)]
        for st, h, su in CIK:
            stp, tepe, ck = gi * (1 - st), gi, None
            for z, d in zip(q, qd):
                if d - qd[0] >= su:
                    ck = z[0]
                    break
                if z[2] <= stp:
                    ck = min(z[0], stp)
                    break
                if h == "iz":
                    tepe = max(tepe, z[1])
                    stp = max(stp, tepe * .9)
                elif h and z[1] >= gi * (1 + h):
                    ck = max(z[0], gi * (1 + h))
                    break
            satir.append(round(float((q[-1, 3] if ck is None else ck) / gi - 1), 4))
        satir.append(round(float(q[:, 1].max() / gi - 1), 4))
        r.append(satir)
    return r


def _incele(s, l, p, hv, dun):
    """Gun: 04:00-16:00, referans dunku kapanis. Kapanis sonrasi: 16:00-20:00, referans bugunku son seans fiyati."""
    t = pd.DatetimeIndex([q[0] for q in l]).tz_convert(b.ET)
    dk = (t.hour * 60 + t.minute).to_numpy()
    x = np.array([q[1:] for q in l], float)
    bu, si = _pencere(s, dk, x, p, hv, dun, 240, 959)
    sn = np.nonzero((dk >= 570) & (dk < 960))[0]
    if len(sn):
        kap = x[sn[-1], 3]
        if .1 <= kap <= 10:
            bu2, si2 = _pencere(s, dk, x, kap, hv, kap / p - 1, 961, 1199)      # 16:00 kapanis muzayedesi mumu haric
            return [q for q in (bu, bu2) if q], si + si2
    return [q for q in (bu,) if q], si


def _pencere(s, dk, x, p, hv, dun, ilk_dk, son_dk):
    ok = (dk >= ilk_dk) & (dk < son_dk)
    dk, x = dk[ok], x[ok]
    if not len(dk):
        return None, []
    e = ilk_dk - 1
    c, v = np.full(1200, np.nan), np.zeros(1200)
    c[e], c[dk], v[dk] = p, x[:, 3], x[:, 4]
    j = np.where(~np.isnan(c), np.arange(1200), e)
    j[:e] = e
    np.maximum.accumulate(j, out=j)
    f = c[j]
    cv = np.cumsum(v)
    a = np.arange(ilk_dk + 5, son_dk - 9)
    a5, v5, top = f[a] / f[a - 5] - 1, cv[a] - cv[a - 5], f[a] / p - 1
    oran = v5 / max(hv / 78, 1)
    taban = (v[a] > 0) & (oran >= 5) & (v5 * f[a] >= 25000) & (top <= .15) & (top >= .02) & (f[a] <= 10) & (f[a] >= .1)
    sin = []
    for y in (.03, .05, .08):
        k = np.nonzero(taban & (a5 >= y))[0]
        if len(k):
            T, k = int(a[k[0]]), k[0]
            sin.append([s, T, y, round(float(a5[k]), 4), round(float(min(oran[k], 1e6)), 1), round(float(v5[k] * f[T])), round(float(top[k]), 4),
                        round(float(f[T]), 4), round(float(hv)), round(float(dun), 4), round(float(cv[T - 5])), _sonuc(dk, x, T, f[T])])
    enyuk = x[:, 1].max() / p - 1
    buyuk = None
    if enyuk >= .30 and (x[:, 3] * x[:, 4]).sum() >= 1e6:
        zirve = int(dk[x[:, 1].argmax()])
        ilk = np.nonzero(x[:, 1] >= p * 1.10)[0]
        buyuk = [s, round(float(enyuk), 3), int(dk[ilk[0]]), zirve, round(float(x[-1, 3] / p - 1), 3), round(float(p), 4), round(float(hv)), round(float(dun), 4)]
    return buyuk, sin


def mod_geri_test8(gun_sayisi=120):
    simdi = pd.Timestamp.now(tz="UTC")
    bas, bit = (simdi - pd.Timedelta(days=int(gun_sayisi * 1.5) + 20)).strftime("%Y-%m-%d"), (simdi - pd.Timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z")
    semb, veri = b.nasdaq_sembolleri(), {"raw": {}, "split": {}}
    for tip in veri:
        for k in range(0, len(semb), 200):
            d, hata = b.alpaca_barlar(semb[k:k + 200], "1Day", bas, bit, feed="sip", duzeltme=tip)
            if hata:
                raise RuntimeError(hata)
            veri[tip].update(d)
    gunler = {}
    for s, r in veri["raw"].items():
        a = veri["split"].get(s)
        if a is None or not a.index.equals(r.index) or len(r) < 8:
            continue
        g, c, v = r.index.tz_convert(b.ET).strftime("%Y-%m-%d"), r["Close"].to_numpy(float), r["Volume"].to_numpy(float)
        o = c / a["Close"].to_numpy(float)
        for i in range(6, len(r)):
            if .1 <= c[i - 1] <= 10 and abs(o[i] / o[i - 6] - 1) < .02:
                gunler.setdefault(g[i], {})[s] = (c[i - 1], v[i - 5:i].mean(), c[i - 1] / c[i - 2] - 1)
    sirali = sorted(g for g in gunler if len(gunler[g]) > 200)
    sec, sinyal, buyuk, hatali, t0 = sirali[-gun_sayisi:], [], [], [], time.time()
    print("gun:", len(sec), sec[0], sec[-1], "| ort hisse:", round(np.mean([len(gunler[g]) for g in sec])), flush=True)

    def gun_isle(gun):
        try:
            h, S, B = gunler[gun], [], []
            liste = sorted(h)
            for k in range(0, len(liste), 150):
                for s, l in _barlar(liste[k:k + 150], gun).items():
                    bu, si = _incele(s, l, *h[s])
                    B += [[gun] + q for q in bu]
                    S += [[gun] + q for q in si]
            isim = sorted({q[1] for q in S} | {q[1] for q in B})
            onc = sirali[sirali.index(gun) - 1]
            hb = _haberler(isim, gun, onc) if isim else {}
            for q in S:                                   # sinyalden ONCE bilinen haberler ve sonra cikan ilk haber
                T, l = q[2], hb.get(q[1], [])
                q.append([[T - d, tu, n] for d, tu, n in l if d <= T][-4:])
                q.append(next(([d - T, tu, n] for d, tu, n in l if d > T), None))
            for q in B:
                q.append([[d, tu, n] for d, tu, n in hb.get(q[1], [])][:8])
            return gun, S, B
        except Exception as e:
            return gun, None, repr(e)[:150]
    with ThreadPoolExecutor(5) as havuz:
        for n, (gun, S, B) in enumerate(havuz.map(gun_isle, sec[::-1])):
            if S is None:
                hatali.append(gun)
                print("HATALI GUN", gun, B, flush=True)
                continue
            sinyal += S
            buyuk += B
            if n % 10 == 0:
                print(gun, "sinyal", len(sinyal), "buyuk", len(buyuk), f"{time.time() - t0:.0f} sn", flush=True)
            if time.time() - t0 > 5400:
                print("SURE SINIRI", flush=True)
                break
    json.dump({"sinyal": sinyal, "buyuk": buyuk, "hatali": hatali}, open(os.path.join(b.DURUM_DIR, "baslangic_test.json"), "w"), separators=(",", ":"))
    print("bitti: sinyal", len(sinyal), "buyuk", len(buyuk), "hatali", len(hatali))
