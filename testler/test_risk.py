import os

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
    monkeypatch.setattr(b, "CUZDAN_BASLANGIC", "2026-12-28")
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
    ({}, {"2026-12-28": 50.0, "2026-12-29": -130.0}),                          # 250 -> 120: %52 dusus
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


def test_para_doluyken_ve_ayni_gun_ikinci_kez_alinmaz(b, hesap):
    b.pozlar = [{"symbol": "ESKI"}]
    sh = b.SanalHesap()
    assert "ESKI" in sh.risk_kilidi() and sh.dene(SINYAL, AN.tz_localize(b.ET)) is None and not alimlar(b)
    assert b.SANAL_ANI_MAX == b.SANAL_MAX_ISLEM == 1


def test_kaybedilen_para_geri_gelmez(b, hesap):
    b.json_yaz(b.DURUM_DIR + "/sanal_alpaca.json", {"2026-12-28": {"net": -50.0}})
    b.json_yaz(b.DURUM_DIR + "/risk.json", {"baslangic": "2026-12-29"})
    assert b.sanal_para() == (150.0, 150.0) and b.sanal_dusus() == 0
    b.SanalHesap().dene(dict(SINYAL, tur="ani"), AN.tz_localize(b.ET))
    assert int(alimlar(b)[0]["qty"]) * float(alimlar(b)[0]["limit_price"]) <= 150


def test_cuzdan_eski_kayitlari_saymaz(b, hesap):
    b.json_yaz(b.DURUM_DIR + "/sanal_alpaca.json", {"2026-12-21": {"net": -90.0}, "2026-12-28": {"net": 5.0}})
    assert b.sanal_para() == (205.0, 205.0)


@pytest.mark.parametrize("tur,secim,alim,mesaj", [
    ("kirilim", "pasif", 1, 0), ("acilis", "ogrenme", 1, 0),        # cuzdan dener, telefona gitmez
    ("sikisma", "pasif", 0, 0), ("haber", "ogrenme", 0, 0), ("ani", "aktif", 0, 0),
    ("sikisma", "aktif", 1, 1)])                                    # kanitlanan tur: alim + bildirim
def test_cuzdan_kendi_basina_alir(b, hesap, tur, secim, alim, mesaj):
    t = b.CanliTakip({"AA": {"onceki": 4.6}}, {}, test=False)
    t.sanal, t.secim = b.SanalHesap(), {tur: secim}
    t.sinyal("AA", AN.tz_localize(b.ET), 5.0, 8.0, 6, 200000, tur, 4.8, zirve=5.0, yukselis=5.0)
    t.gonder()
    assert len(alimlar(b)) == alim and bool(t.sinyaller[0].get("sanal")) == bool(alim) and len(b.giden) == mesaj


def test_kapanista_her_gun_bir_rapor(b, hesap, monkeypatch):
    b.json_yaz(b.DURUM_DIR + "/sanal_alpaca.json", {"2026-12-21": {"net": -90.0}, "2026-12-28": {"net": -40.0, "islem": 1, "islemler": [{"net": -40.0}]}})
    sh = b.SanalHesap()
    b.kapanis_raporu(sh)
    b.kapanis_raporu(sh)
    assert len(b.giden) == 1
    for x in ("30 Ara kapanışı", "160.00 $ var", "-40.00 $", "para bekledi", "1 işlem, 0 kazandı", "%20 düştü"):
        assert x in b.giden[0], x


def test_rapor_cikmazsa_soylenir(b, hesap):
    hesap["status"] = "KAPALI"
    b.kapanis_raporu(b.SanalHesap())
    assert len(b.giden) == 1 and "hazırlanamadı" in b.giden[0]


def test_panel_ayni_baslangici_kullanir(b):
    kok = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert f"CUZDAN='{b.CUZDAN_BASLANGIC}'" in open(os.path.join(kok, "docs/index.html"), encoding="utf-8").read()


def test_rapor_nedenleri_ve_sayiyi_dogru_yazar(b, monkeypatch):
    dolum = [("AAA", "buy", 40, 5.0, "1"), ("AAA", "sell", 40, 5.5, "2"), ("ESKI", "sell", 10, 9.0, "3")]
    emir = [{"id": "1", "type": "limit", "client_order_id": "haber-AAA-1", "legs": [{"id": "2", "type": "limit"}]}, {"id": "3", "type": "market"}]

    def paper(yontem, yol, **k):
        if "activities" in yol:
            return [{"symbol": s, "side": y, "qty": q, "price": p, "order_id": i, "transaction_time": "2026-12-30T15:00:00Z"} for s, y, q, p, i in dolum]
        return emir if yol == "/v2/orders" else {"status": "ACTIVE", "equity": "1", "last_equity": "1"} if yol == "/v2/account" else []
    monkeypatch.setattr(b, "alpaca_paper", paper)
    monkeypatch.setattr(b, "et_simdi", lambda: AN.tz_localize(b.ET))
    metin = b.SanalHesap().rapor()
    k = b.json_oku(b.DURUM_DIR + "/sanal_alpaca.json", {})["2026-12-30"]
    assert k["islem"] == 1 and "Bugün 1 işlem" in metin                         # eski pozisyonun satisi yeni islem sayilmaz
    a = next(x for x in k["islemler"] if x["s"] == "AAA")
    assert (a["tur"], a["neden"], a["net"]) == ("haber", "hedef", 16.0)          # 20 - 3 komisyon - 1 (yalniz alista kayma)
    assert next(x for x in k["islemler"] if x["s"] == "ESKI")["neden"] == "önceki günden kaldı"
