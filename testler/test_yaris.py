import numpy as np
import pandas as pd
import pytest

import yaris as y


def veri(T=420, N=30, tohum=0):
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
    for i in range(301, 421):
        adim = y.yurut(adim, *kes(v, i))
    tek = y.yurut(tek, *v)
    assert adim == tek and sum(len(k["kapanan"]) for k in tek["kol"].values()) > 3


def test_kurallar():
    v = veri()
    d = y.yurut(y.yurut({}, *kes(v, 300)), *v)
    gun, ad, O, _, C, _ = v
    for kol in d["kol"].values():
        assert len({p["s"] for p in kol["acik"]}) == len(kol["acik"])          # ayni hisse iki kez tutulmaz
        for p in kol["kapanan"]:
            e, c, j = gun.index(p["giris"]), gun.index(p["cikis"]), ad.index(p["s"])
            assert c - e + 1 == y.TUTMA and p["giris"] > d["baslangic"] and p["s"] != "QQQ"
            assert p["net"] == pytest.approx(y.net(O[e, j], C[c, j]), abs=.01)


def test_borsadan_cikan_hisse_son_fiyattan_kapanir():
    v = veri()
    d = y.yurut({}, *kes(v, 300))
    d["kol"]["zirve"]["bekleyen"] = ["SAA"]
    j = v[1].index("SAA")
    for m in v[2:]:
        m[310:, j] = np.nan
    d = y.yurut(d, *kes(v, 330))
    p = next(x for x in d["kol"]["zirve"]["kapanan"] if x["s"] == "SAA")
    assert p["neden"] == "işlem durdu" and p["net"] == pytest.approx(y.net(v[2][300, j], v[4][309, j]), abs=.01)


def test_qqq_kontrollu_yalniz_yukseliste_tutar():
    gun = [str(d.date()) for d in pd.bdate_range("2026-01-05", periods=300)]
    yuksel = np.linspace(100, 200, 300)
    n, el, alis = y.qqq_kontrollu(gun, yuksel, yuksel, gun[250])
    assert el and alis == 1 and n > 10
    n, el, alis = y.qqq_kontrollu(gun, yuksel[::-1], yuksel[::-1], gun[250])
    assert not el and alis == 0 and n == 0


def test_basari_kurali():
    v = veri()
    d = y.yurut({}, *kes(v, 300))
    def sonuc(ay, net, qqq, oynak=1):
        """Her ay 3 islem; QQQ'dan fark aydan aya +-oynak degisir."""
        d["kol"]["zirve"]["kapanan"] = [{"giris": f"{2027 + a // 12}-{a % 12 + 1:02d}-04", "net": net + oynak * (-1) ** a, "qqq": qqq} for a in range(ay) for _ in range(3)]
        return y.ozetle(d, v[0], v[2], v[4], v[1].index("QQQ"))["zirve"]["sonuc"]
    assert sonuc(11, 9, 1) == "bekliyor"                    # 33 islem var ama 12 ay dolmadi
    assert sonuc(12, 9, 1) == "gecti"
    assert sonuc(12, 9, 1, oynak=40) == "kaldi"             # QQQ'dan fazla ama aylar cok oynak: sans olabilir
    assert sonuc(12, 5, 6) == "kaldi" and sonuc(12, -1, -9) == "kaldi"


def test_veri_hatasinda_kayit_degismez(b, monkeypatch, tmp_path):
    monkeypatch.setattr(y, "DOSYA", str(tmp_path / "yaris.json"))
    monkeypatch.setattr(b, "alpaca_paper", lambda *a, **k: [{"symbol": "AAA", "exchange": "NYSE", "name": "A Co"}])
    monkeypatch.setattr(b, "alpaca_barlar", lambda *a, **k: ({}, "HTTP 500"))
    with pytest.raises(RuntimeError):
        y.mod_yaris()
    assert not (tmp_path / "yaris.json").exists()
