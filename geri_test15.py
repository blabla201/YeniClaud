"""plan.py'nin KENDISI 10 yillik gercek veride: geri_test14'teki 'buyuk 100 icinde en guclu 20, N=2, H=250' ile ayni sonucu vermeli
(ortanca ~371 $, %10 ~101, arti ~%74). Fark yalniz hangi 2 hissenin secildigi (tuz) ve baslangic gunudur."""
import hashlib
import time

import numpy as np
import pandas as pd

import nasdaq_swing_bot as b
import plan as p
import geri_test14 as g


def denetle(gun, ad, v, tekrar=300):
    t0 = time.time()
    O, _, C, D = v
    liste, son = p.aylik_liste(gun, C, D, ad.index("QQQ")), pd.DataFrame(C).ffill().to_numpy()
    p.aylik_liste = lambda *a: liste
    p.pd.DataFrame = lambda x: type("F", (), {"ffill": lambda s: type("G", (), {"to_numpy": lambda s: son})()})()      # hiz: ayni ffill yeniden hesaplanmasin
    rng, out = np.random.default_rng(3), []
    for z in range(tekrar):
        p.sec = lambda gn, a, z=z: sorted(a, key=lambda s: hashlib.md5(f"{z}|{gn}|{s}".encode()).hexdigest())[:p.N]
        i = 252 + int(rng.integers(0, 250))
        d = {"surum": 1, "baslangic": gun[i], "son_gun": gun[i], "nakit": 200.0, "bekleyen": [], "acik": [], "kapanan": [], "ilk_alis": None, "liste": None, "mesaj": None}
        d = p.yurut(d, gun, ad, O, C, D)
        tur = len(d["kapanan"]) // p.N
        out.append((d["nakit"] + sum(x["tutar"] for x in d["acik"]), d["deger"], d["qqq"], tur))       # ilk sayi: yalniz tamamlanan turlar
    a = np.array(out)
    print(f"PLANMOTOR n={tekrar} tamamlanan turlar: ortanca {np.median(a[:, 0]):.0f}$ %10 {np.percentile(a[:, 0], 10):.0f} %90 {np.percentile(a[:, 0], 90):.0f} arti %{100 * (a[:, 0] > 200).mean():.0f} | "
          f"bugunku deger ortanca {np.median(a[:, 1]):.0f}$ QQQ {np.median(a[:, 2]):.0f}$ | tur {np.median(a[:, 3]):.0f} SURE {time.time() - t0:.0f}")


def mod_geri_test15():
    g.rapor = denetle
    g.mod_geri_test14()
