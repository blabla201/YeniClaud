"""YAVAS STRATEJI TESTI: gunler/haftalar tutulan islemler 200 $ ve 3 $ komisyonla kazandiriyor mu?
Fikirler GitHub'daki acik calismalardan (ETF rotasyonu, bilanco sonrasi surukleme, momentum, RSI2). Kod kopyalanmadi.
Karar t gununun kapanisiyla, alis t+1 acilisinda. Borsadan silinen hisseler dahil. Yalniz ozet yazdirir."""
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import nasdaq_swing_bot as b

BAS = {"APCA-API-KEY-ID": b.ALPACA_KEY, "APCA-API-SECRET-KEY": b.ALPACA_SECRET}
_kilit, _son = threading.Lock(), [0.0]
KAYMA = 0.001            # likit hisse/fon: her yonde %0,1


def _al(prm):
    for _ in range(8):
        with _kilit:                                      # dakikada en cok ~110 istek: canli bot sikismasin
            time.sleep(max(0, _son[0] + 0.55 - time.time()))
            _son[0] = time.time()
        try:
            r = requests.get(b.ALPACA_BARS, params=prm, headers=BAS, timeout=40)
        except Exception:
            time.sleep(3)
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code != 429 and r.status_code < 500:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:120]}")
        time.sleep(12)
    raise RuntimeError("istek basarisiz")


def _grup(liste, bas, bit):
    ham, tok = {}, None
    while True:
        prm = {"symbols": ",".join(liste), "timeframe": "1Day", "start": bas, "end": bit, "limit": 10000,
               "feed": "sip", "adjustment": "all"}
        if tok:
            prm["page_token"] = tok
        j = _al(prm)
        for s, l in (j.get("bars") or {}).items():
            ham.setdefault(s, []).extend((x["t"][:10], x["o"], x["h"], x["c"], x["c"] * x["v"]) for x in l)
        tok = j.get("next_page_token")
        if not tok:
            return ham


def cek(semboller, bas, bit, n=100):
    ham, hata = {}, 0
    with ThreadPoolExecutor(6) as ex:
        for f in [ex.submit(_grup, semboller[i:i + n], bas, bit) for i in range(0, len(semboller), n)]:
            try:
                ham.update(f.result())
            except Exception as e:
                hata += 1
                print("GRUP HATASI", e)
    gun = sorted({x[0] for l in ham.values() for x in l})
    yer, ad = {g: i for i, g in enumerate(gun)}, sorted(ham)
    M = np.full((4, len(gun), len(ad)), np.nan, dtype=np.float32)
    for j, s in enumerate(ad):
        for x in ham.pop(s):
            M[:, yer[x[0]], j] = x[1:]
    print(f"VERI {len(ad)} sembol, {len(gun)} gun, hatali grup {hata}")
    return gun, ad, M


def fonlar(bit):
    ad = "SPY QQQ IWM EFA EEM GLD TLT XLK XLF XLE XLV XLI XLP XLY XLU".split()
    gun, ad, (O, H, C, D) = cek(ad, "2016-01-01", bit)
    df = pd.DataFrame(C, index=gun, columns=ad).ffill()
    oo = pd.DataFrame(O, index=gun, columns=ad)
    ay = [i for i in range(1, len(gun)) if gun[i][:7] != gun[i - 1][:7]]          # ayin ilk islem gunu
    ceyrek = [i for i in ay if gun[i][5:7] in ("01", "04", "07", "10")]
    rsi_u = df.diff().clip(lower=0).ewm(alpha=.5).mean()
    rsi_d = (-df.diff().clip(upper=0)).ewm(alpha=.5).mean()
    rsi2, o200, o5 = 100 - 100 / (1 + rsi_u / rsi_d), df.rolling(200).mean(), df.rolling(5).mean()

    def al_tut(s):
        return lambda i, el: s

    def trend(s):
        return lambda i, el: (s if df[s].iloc[i - 1] > o200[s].iloc[i - 1] else None) if i in tak else el

    def mom(liste, g):
        def f(i, el):
            if i not in tak:
                return el
            r = (df[liste].iloc[i - 1] / df[liste].iloc[i - 1 - g] - 1)
            return r.idxmax() if r.max() > 0 else None
        return f

    def rsi(s):
        def f(i, el):
            if el:
                return None if df[s].iloc[i - 1] > o5[s].iloc[i - 1] else el
            return s if rsi2[s].iloc[i - 1] < 10 and df[s].iloc[i - 1] > o200[s].iloc[i - 1] else None
        return f

    def kos(ad_, f, sermaye, kom=1.5):
        def tek(b0, b1):
            nakit, adet, el, n, eg = sermaye, 0.0, None, 0, []
            for i in range(b0, b1):
                yeni = f(i, el)
                if yeni != el:
                    if el:
                        nakit += adet * oo[el].iloc[i] * (1 - KAYMA) - kom
                    if yeni:
                        n += 1
                        adet, nakit = (nakit - kom) / (oo[yeni].iloc[i] * (1 + KAYMA)), 0.0
                    el = yeni
                eg.append(adet * df[el].iloc[i] if el else nakit)
            e = np.array(eg)
            yil = (b1 - b0) / 252
            return (100 * ((e[-1] / sermaye) ** (1 / yil) - 1), 100 * (e / np.maximum.accumulate(e) - 1).min(), n / yil, e[-1])
        T = len(gun)
        y, i1, i2 = tek(253, T), tek(253, (253 + T) // 2), tek((253 + T) // 2, T)
        print(f"FON {ad_:34s} {sermaye:>5.0f}$ yillik %{y[0]:+6.1f} (yarilar {i1[0]:+.1f}/{i2[0]:+.1f}) en buyuk dusus %{y[1]:.0f} islem/yil {y[2]:.1f} son {y[3]:.0f}$")
    sek = [x for x in ad if x.startswith("XL")]
    print("FON donem", gun[253], gun[-1])
    for ser in (200.0, 1000.0):
        for tak_ad, tk in (("aylik", set(ay)), ("3 aylik", set(ceyrek))):
            tak = tk
            tak.add(253)
            for liste_ad, l in (("tum fonlar", ad), ("sektorler", sek), ("SPY-QQQ-GLD-TLT", ["SPY", "QQQ", "GLD", "TLT"])):
                for g in (63, 126, 252):
                    kos(f"{tak_ad} en guclu {liste_ad} {g}g", mom(l, g), ser)
            for s in ("SPY", "QQQ"):
                kos(f"{tak_ad} {s} 200g ustunde", trend(s), ser)
        for s in ("SPY", "QQQ"):
            kos(f"RSI2 dip alimi {s}", rsi(s), ser)
            kos(f"al ve tut {s}", al_tut(s), ser)


def hisseler(bit):
    ad = set()
    for d in ("active", "inactive"):
        l = b.alpaca_paper("GET", "/v2/assets", params={"status": d, "asset_class": "us_equity"})
        s = {a["symbol"] for a in l if re.fullmatch(r"[A-Z]{1,5}", a["symbol"]) and not re.fullmatch(r"[A-Z]{4}[WRUF]", a["symbol"])
             and not re.search(r"\b(ETF|ETN|fund|trust units|warrants?|rights?|units?|ProShares|iShares|Direxion|SPDR|2X|3X|Bull|Bear|Daily)\b", a.get("name") or "", re.I)
             and (d == "inactive" or a.get("exchange") in ("NASDAQ", "NYSE", "AMEX"))}
        print("EVREN", d, len(s))
        ad |= s
    gun, ad, (O, H, C, D) = cek(sorted(ad | {"SPY"}), "2021-06-01", bit)
    T, N = C.shape
    spy = ad.index("SPY")
    df = pd.DataFrame(C)
    d20 = pd.DataFrame(D).rolling(20).median().shift(1).to_numpy()
    o200 = df.rolling(200).mean().to_numpy()
    zirve = pd.DataFrame(H).rolling(250).max().shift(1).to_numpy()
    u = df.diff().clip(lower=0).ewm(alpha=.5).mean()
    dd = (-df.diff().clip(upper=0)).ewm(alpha=.5).mean()
    rsi2 = (100 - 100 / (1 + u / dd)).to_numpy()
    on = np.vstack([np.full((1, N), np.nan), C[:-1]])
    likit = (d20 >= 2e7) & np.isfinite(C) & (C >= 5)
    likit[:, spy] = False
    likit[:252] = False
    mom = np.full_like(C, np.nan)
    mom[147:] = C[126:T - 21] / C[:T - 147] - 1                        # 6 ay, son ay haric
    sira = pd.DataFrame(np.where(likit, mom, np.nan)).rank(axis=1, ascending=False).to_numpy()
    vol = pd.DataFrame(C).pct_change(fill_method=None).rolling(60).std().to_numpy()
    aybasi = np.array([i + 1 < T and gun[i + 1][:7] != gun[i][:7] for i in range(T)])[:, None]
    sakin = likit & (vol < .03)
    rng = np.random.default_rng(1)
    gap = likit & (O / on - 1 >= .08) & (D >= 3 * d20) & (C >= O)
    S = {"kontrol: rastgele likit": likit & (rng.random(C.shape) < .01),
         "kontrol: rastgele sakin (oynaklik<%3)": sakin & (rng.random(C.shape) < .01),
         "haberle %8+ bosluk, 3x hacim": gap,
         "bosluk + hacim, sakin hissede": gap & sakin,
         "52 hafta zirvesi kirilimi 2x hacim": likit & (C > zirve) & (D >= 2 * d20),
         "zirve kirilimi, sakin hissede": sakin & (C > zirve) & (D >= 2 * d20),
         "6 ay momentum ilk 10 (ay sonu)": likit & (sira <= 10) & aybasi,
         "6 ay momentum ilk 50 (ay sonu)": likit & (sira <= 50) & aybasi,
         "RSI2<10, 200g ustunde, sakin": sakin & (rsi2 < 10) & (C > o200),
         "5 gunde -%15, 200g ustunde": likit & (C / np.vstack([np.full((5, N), np.nan), C[:-5]]) <= .85) & (C > o200)}
    dolu = df.ffill().to_numpy()
    print("HISSE donem", gun[252], gun[-1], "gunluk likit ortalama", int(likit[252:].sum(1).mean()))
    for k, m in S.items():
        for tut in (5, 20, 60):
            out = []
            for j in np.nonzero(m.any(0))[0]:
                son = -1
                for t in np.nonzero(m[:, j])[0]:
                    if t <= son or t + 1 + tut >= T or not np.isfinite(O[t + 1, j]) or O[t + 1, j] <= 0:
                        continue
                    son = t + tut
                    r = dolu[t + tut, j] * (1 - KAYMA) / (O[t + 1, j] * (1 + KAYMA)) - 1
                    out.append((t, r, r - (C[t + tut, spy] / O[t + 1, spy] - 1)))
            if len(out) < 30:
                print(f"HISSE {k:40s} {tut:2d}g n={len(out)} az")
                continue
            x = pd.DataFrame(out, columns=["t", "r", "f"])
            x["net"] = 200 * x.r - 3
            x["ay"] = [gun[t][:7] for t in x.t]
            a = x.groupby("ay")[["net", "f"]].mean()
            orta = (252 + T) // 2
            z = lambda q: q.mean() / (q.std() / len(q) ** .5)
            print(f"HISSE {k:40s} {tut:2d}g n={len(x):6d} net {x.net.mean():+6.2f}$ ortanca {x.net.median():+6.2f}$ kazanan %{100 * (x.net > 0).mean():.0f} "
                  f"yarilar {x.net[x.t < orta].mean():+.2f}/{x.net[x.t >= orta].mean():+.2f} aylik ort {a.net.mean():+.2f} t={z(a.net):.1f} "
                  f"SPY'dan fark {200 * x.f.mean():+.2f}$ t={z(a.f):.1f} en kotu %5 {x.net.quantile(.05):+.0f}$")


def mod_geri_test10():
    bit = (pd.Timestamp.now(tz=b.ET) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    for f in (fonlar, hisseler):
        t = time.time()
        f(bit)
        print("SURE", f.__name__, round(time.time() - t))
