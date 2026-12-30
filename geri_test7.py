"""RADAR GECMIS TESTI: yaklasik 1 yil, Nasdaq, gercek 1 dk SIP barlari (04:00-16:00 ET).
Ham veriyi durum/radar_test.npz + radar_test_gun.json olarak yazar; kurallar yerelde denenir (deneme dali icin).
On eleme gelecege bakmaz mi? Gun ici en yuksek >= onceki kapanisin %15 ustu sarti kullanilir: radar girisi zaten her zaman
bu seviyenin ustundedir, yani elenen gunlerde zaten islem olusamaz. (Bu sart yalnizca indirme kisitlamak icindir.)
Eksik: bugun listede olmayan (silinmis) hisseler yok; gercek sonuc biraz daha kotu olabilir."""
import json
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b

GUN = 370
SORULAN = ["DFLI", "SGLY", "WNW", "CYCU", "OBAI", "AKAN", "IVA"]


def _utc(gun, saat):
    return pd.Timestamp(f"{gun} {saat}", tz=b.ET).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def mod_geri_test7():
    simdi = pd.Timestamp.now(tz="UTC")
    bit, bas = (simdi - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ"), (simdi - pd.Timedelta(days=GUN)).strftime("%Y-%m-%d")
    semb = b.nasdaq_sembolleri()
    veri, eksik = {"raw": {}, "split": {}}, 0

    def indir(is_):
        k, tip = is_
        return tip, b.alpaca_barlar(semb[k:k + 200], "1Day", bas, bit, feed="sip", duzeltme=tip)
    with ThreadPoolExecutor(4) as h:
        for tip, (d, hata) in h.map(indir, [(k, t) for k in range(0, len(semb), 200) for t in veri]):
            if hata:
                eksik += 1
                print("gunluk veri hatasi", hata)
            veri[tip].update(d)
    print("hisse:", len(veri["raw"]), flush=True)
    bugun = simdi.tz_convert(b.ET).strftime("%Y-%m-%d")
    gunler = {}
    for s, r in veri["raw"].items():
        a = veri["split"].get(s)
        if a is None or not a.index.equals(r.index) or len(r) < 8:
            continue
        g = r.index.tz_convert(b.ET).strftime("%Y-%m-%d")
        c, yuk, v = r["Close"].to_numpy(float), r["High"].to_numpy(float), r["Volume"].to_numpy(float)
        oran = c / a["Close"].to_numpy(float)
        for i in range(5, len(r)):
            if abs(oran[i] / oran[i - 1] - 1) > 0.02:             # o gun bolunme/birlesme: onceki kapanis karsilastirilamaz
                continue
            if not (b.RADAR_FIYAT_MIN <= c[i - 1] <= b.RADAR_FIYAT_MAX):
                continue
            hv = v[i - 5:i].mean()
            if (yuk[i] >= 1.15 * c[i - 1] and hv >= 20_000) or (g[i] == bugun and s in SORULAN):
                gunler.setdefault(g[i], {})[s] = (c[i - 1], hv)
    print("gun:", len(gunler), "hisse-gun:", sum(len(x) for x in gunler.values()), flush=True)

    def gunu_al(gun):
        liste, cikti = sorted(gunler[gun]), []
        son = min(pd.Timestamp(_utc(gun, "16:00")), simdi - pd.Timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for k in range(0, len(liste), 40):
            d, hata = b.alpaca_barlar(liste[k:k + 40], "1Min", _utc(gun, "04:00"), son, feed="sip")
            if hata:
                return gun, None
            for s, x in d.items():
                t = x.index.tz_convert(b.ET)
                dk = (t.hour * 60 + t.minute).to_numpy()
                m = x[dk < 600]                                     # 10:00'a kadar en az bir kez %10 yukari ve 100 bin $ islem
                if m.empty or ((m["High"].max() < 1.10 * gunler[gun][s][0] or (m["Close"] * m["Volume"]).sum() < 100_000) and s not in SORULAN):
                    continue
                cikti.append((s, *gunler[gun][s], dk.astype(np.int16), x.to_numpy(np.float32)))
        return gun, cikti
    parca, meta, bos = [], [], 0
    with ThreadPoolExecutor(4) as h:
        for n, (gun, c) in enumerate(h.map(gunu_al, sorted(gunler))):
            if c is None:
                bos += 1
                continue
            for s, onceki, hv, dk, x in c:
                meta.append([gun, s, float(onceki), float(hv), len(dk)])
                parca.append((dk, x))
            if n % 25 == 0:
                print(gun, len(meta), flush=True)
    print("kayit:", len(meta), "| indirilemeyen gun:", bos, "| eksik gunluk grup:", eksik, flush=True)
    np.savez_compressed(os.path.join(b.DURUM_DIR, "radar_test.npz"), dk=np.concatenate([p[0] for p in parca]), x=np.concatenate([p[1] for p in parca]))
    json.dump(meta, open(os.path.join(b.DURUM_DIR, "radar_test_gun.json"), "w"))
    print("boyut MB:", round(os.path.getsize(os.path.join(b.DURUM_DIR, "radar_test.npz")) / 1e6, 1))
