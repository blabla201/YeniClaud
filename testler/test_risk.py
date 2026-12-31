import pandas as pd
import pytest

AN = pd.Timestamp("2026-12-30 10:00")
SINYAL = {"sembol": "AAA", "tur": "haber", "fiyat": 5.0, "stop": 4.7, "hedef": 6.0, "dolar": 1e6, "degisim": 9}


@pytest.fixture
def hesap(b, monkeypatch):
    """Sahte Alpaca: verilen hesap degerleriyle cevap verir, istekleri listeler."""
    h = {"status": "ACTIVE", "equity": "1000", "last_equity": "1000"}
    b.istek, b.pozlar = [], []

    def paper(yontem, yol, **kw):
        b.istek.append((yontem, yol, kw.get("json")))
        return h if yol == "/v2/account" else b.pozlar if yol == "/v2/positions" else [] if yontem == "GET" else {"id": "1"}
    monkeypatch.setattr(b, "alpaca_paper", paper)
    monkeypatch.setattr(b, "et_simdi", lambda: AN.tz_localize(b.ET))
    monkeypatch.setattr(b.time, "sleep", lambda s: None)
    return h


def alimlar(b):
    return [j for y, yol, j in b.istek if y == "POST" and yol == "/v2/orders"]


def test_alim_risk_sinirinda(b, hesap):
    assert b.SanalHesap().dene(SINYAL, AN.tz_localize(b.ET))
    e = alimlar(b)[0]
    risk = int(e["qty"]) * (float(e["limit_price"]) - float(e["stop_loss"]["stop_price"]))
    assert 0 < risk <= 10 and int(e["qty"]) * float(e["limit_price"]) <= 200


@pytest.mark.parametrize("tur", ["haber", "ani"])
@pytest.mark.parametrize("degisen,gecmis", [
    ({"equity": "979"}, {}),                                                   # gunluk zarar 21 $
    ({"trade_suspended_by_user": True}, {}),                                   # acil durdurma
    ({}, {"2026-12-28": 50.0, "2026-12-29": -40.0}),                           # 250 -> 210: %16 dusus
])
def test_kilit_her_turu_durdurur(b, hesap, tur, degisen, gecmis):
    hesap.update(degisen)
    b.json_yaz(b.DURUM_DIR + "/sanal_alpaca.json", {g: {"net": n} for g, n in gecmis.items()})
    assert b.SanalHesap().dene(dict(SINYAL, tur=tur), AN.tz_localize(b.ET)) is None and not alimlar(b)


def test_hesap_okunamazsa_alim_yok(b, hesap, monkeypatch):
    sh = b.SanalHesap()
    del hesap["equity"]
    with pytest.raises(KeyError):
        sh.dene(SINYAL, AN.tz_localize(b.ET))
    assert not alimlar(b)


def test_devam_dususu_sifirlar(b, hesap):
    b.json_yaz(b.DURUM_DIR + "/sanal_alpaca.json", {"2026-12-28": {"net": 50.0}, "2026-12-29": {"net": -40.0}})
    assert b.sanal_dusus() == pytest.approx(16) and b.sanal_dusus(-20) == pytest.approx(24)
    b.mod_devam()
    assert b.sanal_dusus() == 0 and ("PATCH", "/v2/account/configurations", {"suspend_trade": False}) in b.istek


def test_acil_durdur_acik_pozisyon_varken_kilitlemez(b, hesap):
    b.pozlar = [{"symbol": "AAA"}]
    b.mod_acil_durdur()
    assert not any(y == "PATCH" for y, *_ in b.istek) and "KONMADI" in b.giden[-1]
    b.pozlar = []
    b.mod_acil_durdur()
    assert b.istek[-1] == ("PATCH", "/v2/account/configurations", {"suspend_trade": True})
