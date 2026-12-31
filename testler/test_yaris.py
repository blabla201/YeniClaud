import numpy as np
import pandas as pd
import pytest

import yaris as y


def veri(T=520, N=30, tohum=0):
    r = np.random.default_rng(tohum)
    gun = [str(d.date()) for d in pd.bdate_range("2026-01-05", periods=T)]
    ad = sorted([f"S{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(N - 1)] + ["QQQ"])
    C = 50 * np.exp(np.cumsum(r.normal(.0005, .012, (T, N)), 0))
    O = np.vstack([C[:1], C[:-1]]) * (1 + r.normal(0, .002, (T, N)))
    return gun, ad, O, np.maximum(O, C) * 1.001, C, np.exp(r.normal(18.5, .7, (T, N)))


def kes(v, i):
    return (v[0][:i], v[1]) + tuple(m[:i] for m in v[2:])


def test_net_komisyon_ve_kayma():
    assert y.net(100, 100) == pytest.approx(-3.4, abs=.01) and y.net(100, 110) == pytest.approx(16.56, abs=.01)


def test_gunluk_ve_toplu_yurutme_ayni_sonucu_verir():
    """Bot birkac gun calismasa da, her gun calissa da sonuc ayni; yani gelecege bakilmiyor."""
    v = veri()
    tek = y.yurut({}, *kes(v, 300))
    adim = y.yurut({}, *kes(v, 300))
    for i in range(301, 521):
        adim = y.yurut(adim, *kes(v, i))
    tek = y.yurut(tek, *v)
    assert adim == tek and sum(len(k["kapanan"]) for k in tek["kol"].values()) > 3


def test_kurallar():
    v = veri()
    d = y.yurut(y.yurut({}, *kes(v, 300)), *v)
    gun, ad, O, _, C, _ = v
    for k, kol in d["kol"].items():
        assert kol["kapanan"] and len({p["s"] for p in kol["acik"]}) == len(kol["acik"])          # ayni hisse iki kez tutulmaz
        for p in kol["kapanan"]:
            e, c, j = gun.index(p["giris"]), gun.index(p["cikis"]), ad.index(p["s"])
            assert c - e + 1 == y.TUTMA[k] and p["neden"] == f"{y.TUTMA[k]} gün doldu" and p["giris"] > d["baslangic"] and p["s"] != "QQQ"
            assert p["net"] == pytest.approx(y.net(O[e, j], C[c, j]), abs=.01)


def test_borsadan_cikan_hisse_son_fiyattan_kapanir():
    v = veri()
    d = y.yurut({}, *kes(v, 300))
    d["kol"]["guclu"]["bekleyen"] = ["SAA"]
    j = v[1].index("SAA")
    for m in v[2:]:
        m[310:, j] = np.nan
    d = y.yurut(d, *kes(v, 330))
    p = next(x for x in d["kol"]["guclu"]["kapanan"] if x["s"] == "SAA")
    assert p["neden"] == "işlem durdu" and p["net"] == pytest.approx(y.net(v[2][300, j], v[4][309, j]), abs=.01)


def test_qqq_kontrollu_yalniz_yukseliste_tutar():
    gun = [str(d.date()) for d in pd.bdate_range("2026-01-05", periods=300)]
    yuksel = np.linspace(100, 200, 300)
    n, el, alis = y.qqq_kontrollu(gun, yuksel, yuksel, gun[250])
    assert el and alis == 1 and n > 10
    n, el, alis = y.qqq_kontrollu(gun, yuksel[::-1], yuksel[::-1], gun[250])
    assert not el and alis == 0 and n == 0


def kol(ay, net, qqq, oynak=1.0, acik=()):
    """Her ay 3 islem; QQQ'dan fark aydan aya +-oynak degisir. acik: hala elde olan giris aylari."""
    g = lambda a: f"{2027 + a // 12}-{a % 12 + 1:02d}-04"
    return {"kapanan": [{"giris": g(a), "net": net + oynak * (-1) ** a, "qqq": qqq} for a in range(ay) if a not in acik for _ in range(3)],
            "acik": [{"giris": g(a)} for a in acik]}


@pytest.mark.parametrize("k,ay", [("guclu", 18), ("guclu120", 24)])
def test_basari_kurali(k, ay):
    sonuc = lambda *a, **kw: y.karar(kol(*a, **kw), k)[2]
    assert y.karar({"kapanan": [], "acik": []}, k) == (0, 0.0, "bekliyor")
    assert sonuc(ay, 9, 1) == "bekliyor"                                # son giris ayi henuz bitmemis olabilir
    assert sonuc(ay + 1, 9, 1) == "gecti"
    assert sonuc(ay + 1, 9, 1, acik=(ay - 1,)) == "bekliyor"           # olculen aydan hala elde olan var
    assert sonuc(ay + 1, 5, 6) == "kaldi" and sonuc(ay + 1, -1, -9) == "kaldi"
    z = kol(ay + 12, 5, 6)                                             # sonradan gelen sansli aylar karari degistirmez
    for p in z["kapanan"][3 * ay:]:
        p["net"] = 500
    assert y.karar(z, k)[2] == "kaldi"


def test_ustunlugu_olmayan_yontem_sansla_zor_gecer():
    """Ust uste binen (birbirine benzer) aylarla: gercek ustunluk sifirken gecme ihtimali kucuk olmali."""
    r = np.random.default_rng(5)
    for k, kat in (("guclu", 3), ("guclu120", 6)):
        n, gec = y.BASARI_AY[k] + 1, 0
        for _ in range(400):
            x = r.normal(0, 1, n + kat)
            z = kol(n, 0, 0, 0)
            for i, p in enumerate(z["kapanan"]):
                p["net"] = x[i // 3:i // 3 + kat].sum()
            gec += y.karar(z, k)[2] == "gecti"
        assert gec / 400 < .09


def test_veri_hatasinda_kayit_degismez(b, monkeypatch, tmp_path):
    monkeypatch.setattr(y, "DOSYA", str(tmp_path / "yaris.json"))
    monkeypatch.setattr(b, "alpaca_paper", lambda *a, **k: [{"symbol": "AAA", "exchange": "NYSE", "name": "A Co"}])
    monkeypatch.setattr(b, "alpaca_barlar", lambda *a, **k: ({}, "HTTP 500"))
    with pytest.raises(RuntimeError):
        y.mod_yaris()
    assert not (tmp_path / "yaris.json").exists()
