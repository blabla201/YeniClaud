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
    for ad, sinir in (("SANAL_MAX_ISLEM", 1), ("SANAL_ANI_MAX", 1), ("SANAL_GUNLUK_ZARAR", 20.0), ("SANAL_MAX_DUSUS", 15.0)):
        monkeypatch.setattr(b, ad, sinir)                                      # gercek para sinirlari: konunca calismali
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


def test_para_doluyken_ve_ayni_gun_ikinci_kez_alinmaz(b, hesap):
    b.pozlar = [{"symbol": "ESKI"}]
    sh = b.SanalHesap()
    assert "ESKI" in sh.risk_kilidi() and sh.dene(SINYAL, AN.tz_localize(b.ET)) is None and not alimlar(b)


def test_sahte_cuzdanda_gunluk_sinir_yok(b, hesap, monkeypatch):
    """Zarar ve onceki islemler alimi durdurmaz; ikinci alim cuzdanda KALAN parayla yapilir."""
    for ad in ("SANAL_MAX_ISLEM", "SANAL_GUNLUK_ZARAR", "SANAL_MAX_DUSUS"):
        monkeypatch.setattr(b, ad, float("inf"))
    hesap["equity"] = "940"                                                    # bugun 60 $ zarar
    asil, eski = b.alpaca_paper, {"symbol": "ZZZ", "side": "buy", "order_class": "bracket", "filled_qty": "40", "status": "filled"}
    monkeypatch.setattr(b, "alpaca_paper", lambda y, yol, **k: [eski] if (y, yol) == ("GET", "/v2/orders") and k["params"]["status"] == "all" else asil(y, yol, **k))
    sh = b.SanalHesap()
    assert sh.kalan_para() == pytest.approx(200 - 60 - 3 - 2)
    assert sh.dene(dict(SINYAL, stop=4.95, hedef=5.6), AN.tz_localize(b.ET))
    e = alimlar(b)[0]
    assert 125 < int(e["qty"]) * float(e["limit_price"]) <= 135
    assert sh.dene(dict(SINYAL, sembol="ZZZ"), AN.tz_localize(b.ET)) is None   # ayni hisse gunde bir kez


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
    monkeypatch.setattr(b, "SANAL_MAX_DUSUS", float("inf"))
    monkeypatch.setattr(__import__("plan"), "DOSYA", b.DURUM_DIR + "/plan.json")
    b.json_yaz(b.DURUM_DIR + "/sanal_alpaca.json", {"2026-12-21": {"net": -90.0}, "2026-12-28": {"net": -40.0, "islem": 1, "islemler": [{"net": -40.0}]}})
    sh = b.SanalHesap()
    b.kapanis_raporu(sh)
    b.kapanis_raporu(sh)
    assert len(b.giden) == 1
    for x in ("30 Ara kapanışı", "160.00 $ var", "-40.00 $", "para bekledi", "1 işlem, 0 kazandı", "%20 düştü", "-4.54 $ getirdi", "UZUN TUTMA", "Hisse yok"):
        assert x in b.giden[0], x


def test_rapor_cikmazsa_soylenir(b, hesap):
    hesap["status"] = "KAPALI"
    b.kapanis_raporu(b.SanalHesap())
    assert len(b.giden) == 1 and "hazırlanamadı" in b.giden[0]


def test_panel_ayni_sayilari_kullanir(b):
    kok, t = os.path.dirname(os.path.dirname(os.path.abspath(__file__))), b.CUZDAN_TEST
    panel = open(os.path.join(kok, "docs/index.html"), encoding="utf-8").read()
    assert f"CUZDAN='{b.CUZDAN_BASLANGIC}'" in panel
    assert panel.count(f"{t['islem']} işlem, %{t['isabet']} kazandı, işlem başına −{abs(t['ort']):.2f} $".replace(".", ",")) == 2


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


def test_haber_siniflari(b):
    f = lambda *l: b.haber_sinifi(list(l), "2026-12-30T15:00:00Z")[0]
    iyi, kotu = ("2026-12-30T13:00:00Z", "Acme Wins Navy Contract", 1), ("2026-12-30T13:10:00Z", "Acme Announces $5M Registered Direct Offering", 1)
    assert f(iyi) == "ozel-iyi" and f(iyi, kotu) == "ozel-kotu" and f() == "yok"
    assert f(("2026-12-30T13:00:00Z", "Halper Sadeh LLC Investigates Acme for Potential Breaches of Fiduciary Duties", 1)) == "yok"      # avukat ilani
    assert f(("2026-12-30T13:00:00Z", "12 Stocks Moving In Wednesday's Session", 12)) == "liste"
    assert f(("2026-12-30T16:00:00Z", "Acme Wins Navy Contract", 1)) == "yok"          # sinyalden sonra cikan haber sayilmaz


def test_haber_taramasi_onceki_kapanistan_baslar_ve_sayfalari_gezer(b, monkeypatch):
    istek = []

    class R:
        def __init__(self, j): self.j = j
        def raise_for_status(self): pass
        def json(self): return self.j

    def al(url, params, **k):
        istek.append(dict(params))
        return R({"news": [{"created_at": "x", "headline": f"h{len(istek)}", "symbols": ["AAA", "BBB"]}], "next_page_token": "t" if len(istek) < 3 else None})
    monkeypatch.setattr(b.requests, "get", al)
    monkeypatch.setattr(b, "kapanis_dk", lambda g=None: {"2026-12-24": 780}.get(g.strftime("%Y-%m-%d"), 0))      # yarim gun, sonra tatil
    h = b.haberleri_tara(pd.Timestamp("2026-12-28 08:00", tz=b.ET))
    assert istek[0]["start"] == "2026-12-24T18:00:00Z" and [x[1] for x in h["AAA"]] == ["h1", "h2", "h3"] and h["BBB"][0][2] == 2


def test_alinan_hissenin_haberi_raporda(b, hesap, monkeypatch):
    t = b.CanliTakip({"AA": {"onceki": 4.6}}, {}, test=False)
    t.sanal, t.haber_gecmis = b.SanalHesap(), {"AA": [("2026-12-30T13:00:00Z", "AA Wins Navy Contract", 1)]}
    t.sinyal("AA", AN.tz_localize(b.ET), 5.0, 8.0, 6, 200000, "kirilim", 4.8, zirve=5.0)
    assert t.sinyaller[0]["haber_sinif"] == "ozel-iyi"
    asil = b.alpaca_paper
    monkeypatch.setattr(b, "alpaca_paper", lambda y, yol, **k: [{"symbol": "AA", "side": s, "qty": 10, "price": 5, "order_id": s, "transaction_time": "2026-12-30T15:00:00Z"}
                                                                for s in ("buy", "sell")] if "activities" in yol else asil(y, yol, **k))
    assert "AA Wins Navy Contract" in t.sanal.rapor()
