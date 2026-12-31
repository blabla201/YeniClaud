import json

import numpy as np
import pandas as pd
import pytest

import plan as p
import yaris as y


def veri(T=900, N=130, tohum=1):
    r = np.random.default_rng(tohum)
    gun = [str(d.date()) for d in pd.bdate_range("2026-01-05", periods=T)]
    ad = sorted([f"S{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(N - 1)] + ["QQQ"])
    C = 50 * np.exp(np.cumsum(r.normal(.0005, .015, (T, N)), 0))
    O = np.vstack([C[:1], C[:-1]]) * (1 + r.normal(0, .002, (T, N)))
    return gun, ad, O, C, np.exp(r.normal(18.5, .7, (T, N)))


def kes(v, i):
    return (v[0][:i], v[1]) + tuple(m[:i] for m in v[2:])


def test_her_gun_ve_toplu_calisma_ayni():
    """Gelecege bakilmiyor; bot birkac gun calismasa da sonuc degismiyor."""
    v = veri(T=590, N=30)
    tek, adim = p.yurut({}, *kes(v, 300)), p.yurut({}, *kes(v, 300))
    for i in range(301, 591):
        adim = p.yurut(adim, *kes(v, i))
    assert adim == p.yurut(tek, *v) and len(adim["kapanan"]) == 2 and len(adim["acik"]) == 2


def test_kurallar_ve_para_hesabi():
    v = veri()
    d = p.yurut(p.yurut({}, *kes(v, 300)), *v)
    gun, ad, O, C, _ = v
    para = 200.0
    for tur in (d["kapanan"][:2], d["kapanan"][2:]):
        assert len({x["s"] for x in tur}) == 2 and all(x["tutar"] == pytest.approx(para / 2, abs=.01) for x in tur)
        e, c = gun.index(tur[0]["giris"]), gun.index(tur[0]["cikis"])
        assert c - e + 1 == p.TUTMA and gun[e - 1][:7] != gun[e - 2][:7]                  # karar ayin ilk gunu, alis ertesi gun
        kalan = 0
        for x in tur:
            j = ad.index(x["s"])
            kalan += (para / 2 - 1.5) * C[c, j] * .999 / (O[e, j] * 1.001) - 1.5
        para = kalan
    assert d["nakit"] == pytest.approx(0, abs=.05)
    assert sum(x["tutar"] for x in d["acik"]) == pytest.approx(para, abs=.1)
    assert d["deger"] == pytest.approx(sum(x["tutar"] + x["net"] for x in d["acik"]), abs=.1)


def test_liste_sakin_likit_ve_guclu():
    gun, ad, O, C, D = veri()
    C, D = C.copy(), D.copy()
    C[:, 7] *= np.where(np.arange(len(gun)) % 2, 1.1, 1)   # cok oynak
    D[:, 9] *= 1e-3                                        # likit degil
    m, m12 = p.aylik_liste(gun, C, D, ad.index("QQQ"))
    assert not m[:252].any() and not m[:, [7, 9, ad.index("QQQ")]].any()
    t = np.nonzero(m.any(1))[0][3]
    aday = [j for j in range(len(ad)) if j not in (7, 9, ad.index("QQQ"))]
    assert m[t].sum() == p.LISTE and m12[t, m[t]].min() >= np.sort(m12[t, aday])[-p.LISTE - 2]


def test_ilk_calismada_alim_ve_mesaj_yok(b, monkeypatch, tmp_path):
    monkeypatch.setattr(p, "DOSYA", str(tmp_path / "plan.json"))
    v = veri()
    p.isle(*kes(v, 300))
    d = b.json_oku(p.DOSYA, {})
    assert not b.giden and not d["acik"] and not d["bekleyen"] and d["deger"] == 200 and len(d["liste"]["hisse"]) == p.LISTE


def test_mesajlar_bir_kez_gider(b, monkeypatch, tmp_path):
    monkeypatch.setattr(p, "DOSYA", str(tmp_path / "plan.json"))
    v = veri(T=620, N=30)
    for i in range(300, 620):
        p.isle(*kes(v, i))
        p.isle(*kes(v, i))                                 # ayni gun ikinci calisma mesaj atmaz
    liste, satis = [x for x in b.giden if "LİSTESİ" in x], [x for x in b.giden if "SATIŞ GÜNÜ" in x]
    aylar = {g[:7] for g in v[0][300:619]} - {v[0][299][:7]}
    assert len(liste) == len(aylar) and len(satis) == 1
    assert "sıradaki açılışta alıyor" in liste[0] and "(100 $)" in liste[0] and "elindekini tutuyor" in liste[1]
    assert p.elde()


def test_hisse_durursa_son_fiyatla_devam(b):
    v = veri()
    d = p.yurut(p.yurut({}, *kes(v, 300)), *kes(v, 330))
    j = v[1].index(d["acik"][0]["s"])
    for m in v[2:]:
        m[340:, j] = np.nan
    d = p.yurut(d, *kes(v, 400))
    assert np.isfinite(d["deger"]) and len(d["acik"]) == 2


def test_plan_bozulursa_yaris_yine_kaydedilir(b, monkeypatch, tmp_path):
    monkeypatch.setattr(y, "DOSYA", str(tmp_path / "yaris.json"))
    gun, ad, O, C, D = veri(T=300)
    monkeypatch.setattr(b, "alpaca_paper", lambda *a, **k: [])
    monkeypatch.setattr(y, "_cek", lambda *a: {})
    monkeypatch.setattr(y, "matris", lambda x: (gun, ad, O, np.maximum(O, C), C, D))
    monkeypatch.setattr(p, "isle", lambda *a: 1 / 0)
    with pytest.raises(RuntimeError, match="plan"):
        y.mod_yaris()
    assert (tmp_path / "yaris.json").exists()


def test_kapanis_raporu_sabahki_kesin_hesapla_ayni(b, monkeypatch):
    """Aksam son fiyatla yazilan deger, ertesi sabah gunluk veriden hesaplananla (kurus yuvarlamasi disinda) ayni."""
    monkeypatch.setattr(p, "DOSYA", b.DURUM_DIR + "/plan.json")
    v = veri(T=360, N=30)
    d = p.yurut({}, *kes(v, 300))
    b.json_yaz(p.DOSYA, d)
    assert "Hisse yok" in p.kapanis_satirlari()[0]
    d = p.yurut(d, *kes(v, 350))
    sabah = p.yurut(json.loads(json.dumps(d)), *kes(v, 351))
    b.json_yaz(p.DOSYA, d)
    fiyat = {s: float(v[3][350, v[1].index(s)]) for s in p.elde()}
    monkeypatch.setattr(p, "son_fiyatlar", lambda s: fiyat)
    l = p.kapanis_satirlari()
    assert abs(float(l[0].split()[1]) - sabah["deger"]) < .1 and len(l) == 3 and f"({sabah['acik'][0]['gun']}. gün" in l[1]
    monkeypatch.setattr(p, "son_fiyatlar", lambda s: {x: f / 10 for x, f in fiyat.items()})          # bolunme gibi gorunen fiyat: dunku deger kalir
    assert abs(float(p.kapanis_satirlari()[0].split()[1]) - d["deger"]) < .1
    b.json_yaz(p.DOSYA, dict(d, acik=[], bekleyen=["AAA", "BBB"]))
    assert "AAA, BBB" in p.kapanis_satirlari()[0]
