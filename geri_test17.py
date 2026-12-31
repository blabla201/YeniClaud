"""SANAL CUZDANIN GUN ICI KURALLARI, 2 yil: hangi alis kazandiriyor, haber fark ettiriyor mu?
Sinyaller botun KENDI motoruyla (CanliTakip), IEX 1 dk barlardan, 08:00-10:31 ET. Dolum ve cikis SIP 1 dk barlardan.
Evren: Nasdaq/NYSE/AMEX hisseleri, borsadan silinenler dahil. On eleme yalniz sinyalin ZORUNLU kosullari (gunluk hareket, fiyat, tutar).
Alis: sinyalden sonraki 5 dk icinde en cok +%0,5 limitle. 200 $, 3 $ komisyon, her piyasa emrinde %0,5 fiyat farki (raporla ayni).
Haber: sinyalden ONCE, onceki kapanistan beri Alpaca/Benzinga haberleri. "ozel": en fazla 3 hisseyi anan haber; "liste": yalniz toplu haber.
Olcu (sonuc gorulmeden): iki yarida da ortalama net > 0 ve gun bazinda t >= 3 (cok hucre denendigi icin 2 yetmez)."""
import collections
import contextlib
import io
import re
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import nasdaq_swing_bot as b
import yaris as y

BAS = {"APCA-API-KEY-ID": b.ALPACA_KEY, "APCA-API-SECRET-KEY": b.ALPACA_SECRET}
HABER = "https://data.alpaca.markets/v1beta1/news"
_kilit, _son, ARA = threading.Lock(), [0.0], 0.36
KOTU = re.compile(r"offering|dilut|registered direct|private placement|reverse (stock )?split|bankrupt|chapter 11|delist|investigat|fraud|lawsuit|downgrad|shelf|warrant|going concern|misses|cuts (fy|guidance)", re.I)
IYI = re.compile(r"\bfda\b|approv|contract|award|agreement|partner|acqui|merger|buyout|beats|raises|record|phase|patent|order|launch|upgrad", re.I)


def al(url, prm):
    for _ in range(8):
        with _kilit:
            time.sleep(max(0, _son[0] + (.65 if 13 <= time.gmtime().tm_hour < 21 else ARA) - time.time()))      # seans acikken canli bota yer birak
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
        time.sleep(12)
    raise RuntimeError("istek basarisiz")


def sayfalar(sem, tf, bas, bit, feed, duz="raw"):
    tok = None
    while True:
        j = al(b.ALPACA_BARS, {"symbols": ",".join(sem), "timeframe": tf, "start": bas, "end": bit, "limit": 10000,
                               "feed": feed, "adjustment": duz, **({"page_token": tok} if tok else {})})
        yield j.get("bars") or {}
        tok = j.get("next_page_token")
        if not tok:
            return


def utc(gun, saat):
    return pd.Timestamp(f"{gun} {saat}", tz=b.ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def gunluk(ad, bas, bit):
    def grup(l, duz):
        ham = {}
        for s in sayfalar(l, "1Day", bas, bit, "sip", duz):
            for k, v in s.items():
                ham.setdefault(k, []).extend((x["t"][:10], x["o"], x["h"], x["l"], x["c"], x["v"]) for x in v)
        return ham
    out = {}
    with ThreadPoolExecutor(8) as ex:
        for duz in ("raw", "split"):
            is_ = [ex.submit(grup, ad[i:i + 100], duz) for i in range(0, len(ad), 100)]
            ham = {}
            for f in is_:
                ham.update(f.result())
            out[duz] = ham
    gun = sorted({x[0] for l in out["raw"].values() for x in l})
    yer, ad = {g: i for i, g in enumerate(gun)}, sorted(out["raw"])
    M = {d: np.full((5, len(gun), len(ad)), np.nan) for d in out}
    for d, ham in out.items():
        for j, s in enumerate(ad):
            for x in ham.get(s, ()):
                if x[0] in yer:
                    M[d][:, yer[x[0]], j] = x[1:]
    return gun, ad, M["raw"], M["split"]


def motor(is_):
    """Botun canli motoru: o gunun IEX barlari -> sinyaller (telefona gitmeyenler dahil)."""
    gun, g, barlar = is_
    with contextlib.redirect_stdout(io.StringIO()):
        t = b.CanliTakip(g, {}, False)
        t.baslangic = pd.Timestamp(f"{gun} 08:05", tz=b.ET)
        for s, l in barlar.items():
            for x in l:
                t.bar(dict(x, S=s))
    return gun, [k for k in t.sinyaller if k["tur"] in ("kirilim", "acilis", "sikisma", "ani")]


def cuzdana_uygun(k):
    sa, dk = map(int, k["an"].split(":"))
    dk, d = sa * 60 + dk, k["dolar"] or 0
    lim = b._fyt(k["fiyat"] * 1.005)
    ad = int(min(200 / lim, 10 / (lim - k["stop"]))) if lim > k["stop"] else 0
    if ad < 1 or k["hedef"] <= lim or ad * (k["hedef"] - lim) - 3 < b.SANAL_MIN_HEDEF_KAR:
        return False
    if k["tur"] == "kirilim":
        return b.SANAL_KIRILIM_PENCERE[0] <= dk < b.SANAL_KIRILIM_PENCERE[1] and d >= b.SANAL_KIRILIM_DOLAR and k["degisim"] >= b.SANAL_KIRILIM_DEGISIM
    if k["tur"] == "acilis":
        return d >= b.SANAL_ACILIS_DOLAR and (k["yukselis"] or 0) >= b.SANAL_ACILIS_YUKSELIS
    return False


CIKIS = {"bot": dict(hedef=2, basabas=1, zaman=1), "hedef2R": dict(hedef=2), "hedef4R": dict(hedef=4), "stop+gunsonu": {},
         "iz%6": dict(iz=.06), "iz%12": dict(iz=.12), "30dk": dict(sure=30, stopsuz=1), "gunsonu": dict(stopsuz=1)}


def cikis(m, i, giris, stop, son_dk, hedef=None, basabas=0, zaman=0, iz=0, sure=0, stopsuz=0):
    """m: (dk,o,h,l,c) satirlari; i: alis bari. Ayni barda once stop sayilir. Donus: (satis, limit mi, dk)."""
    r, st, zir = giris - stop, stop, giris
    hf = giris + hedef * r if hedef else np.inf
    t0 = m[i][0]
    for n in range(i, len(m)):
        dk, o, h, l, c = m[n]
        if dk >= son_dk:
            return m[n - 1][4] if n > i else c, False, son_dk
        if iz:
            st = max(stop if not stopsuz else 0, zir * (1 - iz)) if n > i else st
        if not stopsuz and l <= st:
            return min(o, st) if n > i else st, False, dk
        if h >= hf:
            return max(o, hf) if n > i else hf, True, dk
        zir = max(zir, h)
        if basabas and h >= giris + r:
            st = max(st, giris + .01)
        if zaman and dk - t0 >= b.SANAL_ZAMAN_STOP_DK and zir < giris + b.SANAL_ZAMAN_STOP_R * r and st < giris:
            return c, False, dk
        if sure and dk - t0 >= sure:
            return c, False, dk
    return m[-1][4], False, int(m[-1][0])


def olc(k, m, son_dk):
    """Donus: {cikis: (brut %, net $, bitis dk)} ya da None (emir dolmadi)."""
    t0 = int(k["an"][:2]) * 60 + int(k["an"][3:])
    lim, i = b._fyt(k["fiyat"] * 1.005), None
    for n, (dk, o, h, l, c) in enumerate(m):
        if t0 < dk <= t0 + 5 and l <= lim:
            i, giris = n, min(o, lim)
            break
    if i is None or giris <= k["stop"]:
        return None
    adet, o = int(200 / giris), {}
    for ad, a in CIKIS.items():
        s, limit, dk = cikis(m, i, giris, k["stop"], son_dk, **a)
        o[ad] = (100 * (s / giris - 1), adet * (s - giris) - 3 - b.KAYMA * adet * (giris + (0 if limit else s)), dk)
    return dict(giris=giris, adet=adet, bas=int(m[i][0]), **{"c": o})


def haber_sinifi(l, an):
    once = [x for x in l if x[0] < an]
    ozel = [x[1] for x in once if x[2] <= 3]
    if any(KOTU.search(t) for t in ozel):
        return "ozel-kotu"
    return "ozel-iyi" if any(IYI.search(t) for t in ozel) else "ozel-diger" if ozel else "liste" if once else "yok"


def satir(ad, l, orta):
    """l: (gun, brut %, net $)"""
    if len(l) < 25:
        return None
    n, g = np.array([x[2] for x in l]), np.array([x[0] for x in l])
    e = pd.Series(n).groupby(g).agg(["sum", "count"])
    ort = n.mean()
    t = ort * len(n) / max(1e-9, np.sqrt(((e["sum"] - ort * e["count"]) ** 2).sum()))
    a, z = n[g < orta], n[g >= orta]
    ok = len(a) > 10 and len(z) > 10 and a.mean() > 0 and z.mean() > 0 and t >= 3
    return ort, f"HUCRE {ad:44s} n={len(n):5d} brut %{np.mean([x[1] for x in l]):+6.2f} net {ort:+6.2f}$ t={t:+5.1f} kazanan %{100 * (n > 0).mean():3.0f} ilk {a.mean() if len(a) else 0:+6.2f} son {z.mean() if len(z) else 0:+6.2f} {'GECTI' if ok else ''}"


def cuzdan(l, ck, sinirsiz=True):
    """200 $, ayni anda tek hisse, sinyal sirasiyla. l: sirali kayitlar. Donus: (son para, islem, en dusuk)."""
    para, n, dip, gun, bos = 200.0, 0, 200.0, None, 0
    for x in l:
        if x["gun"] != gun:
            gun, bos, bugun = x["gun"], 0, 0
        o = x["s"]
        if para < 20 or o["bas"] < bos or (bugun and not sinirsiz):
            continue
        br, net, dk = o["c"][ck]
        tut = min(200.0, para)
        para += (net + 3) * tut / (o["adet"] * o["giris"]) - 3
        n, bugun, bos, dip = n + 1, bugun + 1, dk + 1, min(dip, para)
    return round(para, 1), n, round(dip, 1)


def mod_geri_test17(gun_sayisi=500):
    t0 = time.time()
    bit = (pd.Timestamp.now(tz=b.ET) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    bas = (pd.Timestamp(bit) - pd.Timedelta(days=int(gun_sayisi * 1.46) + 45)).strftime("%Y-%m-%d")
    evren = set()
    for d in ("active", "inactive"):
        evren |= {a["symbol"] for a in b.alpaca_paper("GET", "/v2/assets", params={"status": d, "asset_class": "us_equity"})
                  if re.fullmatch(r"[A-Z]{1,5}", a["symbol"]) and not re.fullmatch(r"[A-Z]{4}[WRUF]", a["symbol"])
                  and not y.FON_DEGIL.search(a.get("name") or "") and a.get("exchange") in ("NASDAQ", "NYSE", "AMEX")}
    gun, ad, H, A = gunluk(sorted(evren), bas, bit)
    print(f"VERI {len(ad)} sembol, {len(gun)} gun {gun[0]} {gun[-1]}, {time.time() - t0:.0f} sn")
    oran = H[3] / A[3]                                                    # o gunku ham fiyat / bolunme duzeltilmis
    onceki = np.vstack([np.full(len(ad), np.nan), pd.DataFrame(A[3]).ffill().to_numpy()[:-1]]) * oran
    hacim = pd.DataFrame(A[4]).rolling(20, min_periods=5).mean().shift(1).to_numpy() / oran
    oynak = pd.DataFrame((H[1] / H[2] - 1) * 100).rolling(20, min_periods=5).median().shift(1).to_numpy()
    with np.errstate(all="ignore"):
        aday = (H[2] <= 10.5) & (H[1] >= .3) & (H[3] * H[4] >= 1e6) & ((H[1] / onceki >= 1.03) | (H[1] / H[2] >= 1.04)) & np.isfinite(onceki)
    ilk = max(21, len(gun) - gun_sayisi)
    print("ADAY gun basina", int(aday[ilk:].sum(1).mean()))

    def cek(i):
        sem, bar = [ad[j] for j in np.nonzero(aday[i])[0]], collections.defaultdict(list)
        for a in range(0, len(sem), 400):
            for s in sayfalar(sem[a:a + 400], "1Min", utc(gun[i], "08:00"), utc(gun[i], "10:29"), "iex"):
                for k, v in s.items():
                    bar[k] += v
        bar = {k: v for k, v in bar.items() if max(x["c"] * x["v"] for x in v) >= 25_000}      # hicbir tur bunun altinda sinyal vermez (ani haric)
        yer = {s: j for j, s in enumerate(ad)}
        g = {k: {"onceki": float(onceki[i, yer[k]]), "ort_hacim": float(np.nan_to_num(hacim[i, yer[k]])),
                            "oynaklik": float(np.nan_to_num(oynak[i, yer[k]])), "bugun": None} for k in bar}
        return px.submit(motor, (gun[i], g, bar)).result()                 # barlar bellekte birikmesin
    sinyal, hata = {}, 0
    with ProcessPoolExecutor(4) as px:
        for f in [px.submit(motor, (gun[-1], {}, {})) for _ in range(8)]:     # surecler, is parcaciklari baslamadan acilsin
            f.result()
        with ThreadPoolExecutor(6) as ex:
            for f in [ex.submit(cek, i) for i in range(ilk, len(gun))]:
                try:
                    g, l = f.result()
                    sinyal[g] = l
                except Exception as e:
                    hata += 1
                    print("GUN HATASI", repr(e)[:160])
    print("SINYAL", dict(collections.Counter(k["tur"] for l in sinyal.values() for k in l)), "hatali gun", hata, f"{time.time() - t0:.0f} sn")
    try:                                                                  # motor canli kayitla ayni sinyali uretiyor mu?
        kay = requests.get("https://raw.githubusercontent.com/blabla201/YeniClaud/main/durum/canli.json", timeout=30).json()
        for g in sorted(set(kay) & set(sinyal)):
            x = {(k["sembol"], k["tur"]) for k in kay[g] if k["tur"] in ("kirilim", "acilis") and cuzdana_uygun(k)}
            z = {(k["sembol"], k["tur"]) for k in sinyal[g] if cuzdana_uygun(k)}
            print("CANLIYLA", g, "ortak", len(x & z), "yalniz canli", sorted(x - z), "yalniz test", sorted(z - x))
    except Exception as e:
        print("CANLI karsilastirma yok", repr(e))

    def ikinci(g):
        l = sinyal[g]
        sem = sorted({k["sembol"] for k in l})
        if not sem:
            return []
        bar, hab = collections.defaultdict(list), collections.defaultdict(list)
        for s in sayfalar(sem, "1Min", utc(g, "09:30"), utc(g, "15:59"), "sip"):
            for k, v in s.items():
                for x in v:
                    t = pd.Timestamp(x["t"]).tz_convert(b.ET)
                    bar[k].append((t.hour * 60 + t.minute, x["o"], x["h"], x["l"], x["c"]))
        i, tok = gun.index(g), None
        while True:
            j = al(HABER, {"symbols": ",".join(sem), "start": utc(gun[i - 1], "16:00"), "end": utc(g, "10:30"), "limit": 50, "sort": "asc",
                           **({"page_token": tok} if tok else {})})
            for n in j.get("news") or []:
                for s in n["symbols"]:
                    hab[s].append((n["created_at"], n["headline"], len(n["symbols"])))
            tok = j.get("next_page_token")
            if not tok:
                break
        out, son = [], b.pozisyon_kapatma_dk(g)
        for k in sorted(l, key=lambda k: k["an"]):
            o = olc(k, bar[k["sembol"]], son) if bar[k["sembol"]] else None
            if o is None:
                continue
            jj, fv = ad.index(k["sembol"]), {}
            for n in (1, 5, 20):                                          # gunlerce tutma: sinyal gunu kapanisi x duzeltilmis getiri, stopsuz
                if i + n < len(gun) and np.isfinite(A[3][i + n, jj]):
                    s = H[3][i, jj] * A[3][i + n, jj] / A[3][i, jj]
                    fv[f"{n}gun"] = (100 * (s / o["giris"] - 1), o["adet"] * (s - o["giris"]) - 3 - b.KAYMA * o["adet"] * (o["giris"] + s), 999)
            o["c"].update(fv)
            out.append({"gun": g, "k": k, "s": o, "h": haber_sinifi(hab[k["sembol"]], utc(g, k["an"])), "u": cuzdana_uygun(k)})
        return out
    kayit = []
    with ThreadPoolExecutor(6) as ex:
        for f in [ex.submit(ikinci, g) for g in sorted(sinyal)]:
            try:
                kayit += f.result()
            except Exception as e:
                print("GUN HATASI 2", repr(e)[:160])
    rapor(kayit, sorted(sinyal))
    print("SURE", round(time.time() - t0))


def rapor(kayit, gunler):
    orta = gunler[len(gunler) // 2]
    print("DONEM", gunler[0], orta, gunler[-1], "kayit", len(kayit), "haber", dict(collections.Counter(x["h"] for x in kayit)))
    kume = {"CUZDAN (kirilim+acilis, bot filtresi)": lambda x: x["u"], "kirilim bot filtresi": lambda x: x["u"] and x["k"]["tur"] == "kirilim",
            "acilis bot filtresi": lambda x: x["u"] and x["k"]["tur"] == "acilis", "kirilim hepsi": lambda x: x["k"]["tur"] == "kirilim",
            "acilis hepsi": lambda x: x["k"]["tur"] == "acilis", "sikisma": lambda x: x["k"]["tur"] == "sikisma", "ani": lambda x: x["k"]["tur"] == "ani"}
    for h in ("ozel-iyi", "ozel-kotu", "ozel-diger", "liste", "yok"):
        kume[f"cuzdan, haber {h}"] = lambda x, h=h: x["u"] and x["h"] == h
        kume[f"kirilim+acilis hepsi, haber {h}"] = lambda x, h=h: x["k"]["tur"] in ("kirilim", "acilis") and x["h"] == h
    for ad, f in (("degisim <10", lambda k: k["degisim"] < 10), ("degisim 10-20", lambda k: 10 <= k["degisim"] < 20), ("degisim 20+", lambda k: k["degisim"] >= 20),
                  ("fiyat <2", lambda k: k["fiyat"] < 2), ("fiyat 2-5", lambda k: 2 <= k["fiyat"] < 5), ("fiyat 5+", lambda k: k["fiyat"] >= 5),
                  ("saat 09:30-09:44", lambda k: k["an"] < "09:45"), ("saat 09:45+", lambda k: k["an"] >= "09:45"), ("dolar 250b+", lambda k: (k["dolar"] or 0) >= 250_000)):
        kume["kirilim+acilis, " + ad] = lambda x, f=f: x["k"]["tur"] in ("kirilim", "acilis") and f(x["k"])
    say = 0
    for ad, f in kume.items():
        l = [x for x in kayit if f(x)]
        for c in list(CIKIS) + ["1gun", "5gun", "20gun"]:
            r = satir(f"{ad} | {c}", [(x["gun"], *x["s"]["c"][c][:2]) for x in l if c in x["s"]["c"]], orta)
            if r:
                say += 1
                print(r[1])
    print("HUCRE SAYISI", say)
    u = [x for x in kayit if x["u"]]
    for c in CIKIS:
        for sinirsiz in (True, False):
            print("CUZDANYOL", c, "sinirsiz" if sinirsiz else "gunde 1", "| tum", cuzdan(u, c, sinirsiz), "| ilk yari", cuzdan([x for x in u if x["gun"] < orta], c, sinirsiz),
                  "| son yari", cuzdan([x for x in u if x["gun"] >= orta], c, sinirsiz))
