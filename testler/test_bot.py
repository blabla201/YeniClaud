import types
from datetime import datetime

import numpy as np
import pandas as pd
import pytest


def test_ntfy_konusu(b, monkeypatch):
    for deger, konu in (("abc-DEF_1", "abc-DEF_1"), ("https://ntfy.sh/abc123", "abc123"), ("benim kanal", ""), ("kanalım", ""), ("", "")):
        monkeypatch.setenv("NTFY_KONU", deger)
        assert b.konu_bul()[0] == konu


def test_saat_ve_yarim_gun(b):
    def t(ay, gun, sa, dk):
        return datetime(2026, ay, gun, sa, dk, tzinfo=b.ET)
    assert b.mod_gecerli_mi("radar", t(12, 14, 9, 5)) and not b.mod_gecerli_mi("radar", t(12, 14, 10, 30))
    assert not b.mod_gecerli_mi("kirilim", t(12, 19, 10, 0))          # cumartesi
    assert not b.mod_gecerli_mi("radar", t(12, 25, 9, 5))             # Noel


@pytest.mark.parametrize("vade_kural,cubuk,neden,cikis", [
    ("tara", [(2.0, 2.05, 1.9, 2.0)] * 9, None, None),                                    # 9. gun: hala acik
    ("tara", [(2.0, 2.05, 1.9, 2.02)] * 10, "SURE DOLDU", 2.02),                           # 10. gun kapanisi
    ("tara", [(2.0, 2.25, 1.9, 2.2), (2.1, 2.15, 1.95, 2.0)], "IZ SUREN STOP", 2.0),       # 1. kademe sonrasi stop giriste
    ("tara", [(1.6, 1.7, 1.5, 1.65)], "STOP", 1.6),                                        # stop altinda acilis
    ("ani", [(2.0, 2.05, 1.9, 2.02)], "SURE DOLDU", 2.02),                                 # ani yukselis: ertesi gun cik
])
def test_elde_tutma(b, monkeypatch, vade_kural, cubuk, neden, cikis):
    b.json_yaz(b.ISLEM_DOSYA, [{"sembol": "AAA", "tarih": "2026-01-02", "giris": 2.0, "stop": 1.8, "hedef": 2.6, "adet": 50,
                               "durum": "acik", "kural": vade_kural, "vade": b.TARA_TUTMA_GUN if vade_kural == "tara" else b.VADE_GUN}])
    h = pd.DataFrame(cubuk, columns=["Open", "High", "Low", "Close"], index=pd.bdate_range("2026-01-05", periods=len(cubuk), tz=b.ET))
    monkeypatch.setattr(b.yf, "Ticker", lambda s: types.SimpleNamespace(history=lambda **k: h))
    r = b.pozisyonlari_yonet()[0]
    assert (r.get("neden"), r.get("cikis")) == (neden, cikis)


def _aday(b, sembol, tur):
    return {"sembol": sembol, "tur": tur, "borsa": "Nasdaq", "fiyat": 2.0, "giris": 2.1, "kirilim": 2.09, "stop": 2.0, "hedef": 2.3, "adet": 95,
            "dolar": 1e6, "degisim": 30.0, "rvol": 8.0, "hacim": 1e6, "net_odul": 16.0, "net_risk": 12.5}


@pytest.mark.parametrize("durum,mesaj", [("pasif", 0), ("ogrenme", 0), ("aktif", 1)])
def test_momentum_olculur_ve_zarardaysa_susar(b, monkeypatch, durum, mesaj):
    monkeypatch.setattr(b, "risk_ekle", lambda l, *_: [a.update(risk_kritik=[], risk_uyari=[]) for a in l])
    monkeypatch.setattr(b, "nasdaq_durdurmalar", dict)
    monkeypatch.setattr(b, "haber_basligi", lambda s: "")
    monkeypatch.setattr(b, "aday_blogu", lambda i, a: a["sembol"])
    b.json_yaz(b.DURUM_DIR + "/secim.json", {"durum": {"momentum": durum}})
    for _ in range(2):                                                # ikinci calisma yinelenmez
        b.yeni_adaylari_bildir([_aday(b, "AAA", "momentum")], 6, 10, "M", "x", "y", "Nasdaq MOMENTUM", "rocket")
    assert len(b.giden) == mesaj
    assert all(("DENEME" in m) == (durum == "ogrenme") for m in b.giden)
    kayit = list(b.json_oku(b.DURUM_DIR + "/uyari_gecmis.json", {}).values())
    assert [[x["sembol"] for x in g] for g in kayit] == [["AAA"]] and kayit[0][0]["an"]


def test_grafik_yorumu(b):
    import grafik_yorum as g
    r = np.random.default_rng(1)
    for _ in range(40):
        c = np.abs(2 + np.cumsum(r.normal(0, .04, 260))) + .5
        d = pd.DataFrame({"Open": c * .99, "High": c * 1.04, "Low": c * .95, "Close": c, "Volume": r.integers(5e5, 2e6, 260)},
                         index=pd.bdate_range("2025-12-01", periods=260))
        m = g.metin(g.yorumla(d))
        assert " nan" not in m and "Yalnız bilgi" in m


def test_secim_canli_baslamadan_kaydedilir(b, s, monkeypatch):
    """Secim gun sonunu beklemeden depoya yazilir; radar ayni gunun kararini gorur."""
    sira = []
    monkeypatch.setattr(b, "alpaca_var", lambda: True)
    monkeypatch.setattr(b, "tum_abd_sembolleri", dict)
    monkeypatch.setattr(b, "gunluk_ozet", lambda *a: {})
    monkeypatch.setattr(b, "SanalHesap", lambda: types.SimpleNamespace(aktif=False))
    monkeypatch.setattr(s, "secim_yap", lambda: sira.append("secim") or {})
    monkeypatch.setattr(b, "durumu_kaydet", lambda: sira.append("kaydet"))

    def dur(is_):
        is_.close()
        sira.append("akis")
        raise RuntimeError("dur")
    monkeypatch.setattr(b.asyncio, "run", dur)
    with pytest.raises(RuntimeError, match="dur"):
        b.mod_canli()
    assert sira == ["secim", "kaydet", "akis"]


def test_telefona_yalniz_radar_ve_kanitlanan_gider(b, monkeypatch):
    assert b.telefona_gider("radar", "ogrenme") and b.telefona_gider("tara", "aktif")
    assert not any(b.telefona_gider(t, "ogrenme") for t in ("tara", "acilis", "haber", "momentum"))
    assert not b.telefona_gider("radar", "pasif")
    monkeypatch.setenv("OLAY", "workflow_dispatch")
    monkeypatch.setenv("KAYNAK", "cron")
    for baslik in b.SESSIZ_BASLIKLAR:
        b.bildir_sessiz("x", baslik)
    assert b.giden == []
    b.bildir_sessiz("kanıtlandı", "Nasdaq tarama", acik=True)
    monkeypatch.setenv("KAYNAK", "elle")
    b.bildir_sessiz("elle", "Nasdaq tarama")
    assert b.giden == ["kanıtlandı", "elle"]


@pytest.mark.parametrize("secim,gider", [("ogrenme", False), ("pasif", False), ("aktif", True)])
def test_canli_uyari_yalniz_kanitlaninca_gider(b, secim, gider):
    t = b.CanliTakip({"AA": {"onceki": 5.0, "ort_hacim": 800000, "bugun": {"High": 5.2}}}, {}, test=True)
    t.secim = {"acilis": secim}
    t.sinyal("AA", pd.Timestamp("2026-12-17 10:00", tz=b.ET), 5.0, 3.0, 6, 50000, "acilis", 4.9, zirve=5.0, yukselis=2.0)
    assert len(t.sinyaller) == 1 and t.sinyaller[0]["bildirildi"] is gider      # her durumda olculur


def test_bilinmeyen_mod_bildirim_atmadan_durur():
    """Yanlis yazilan mod eskiden kirilim taramasini calistirip telefona mesaj atiyordu."""
    import os, subprocess, sys
    kok = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "nasdaq_swing_bot.py", "olmayan_mod"], cwd=kok, capture_output=True, text=True,
                       env=dict(os.environ, NTFY_KONU="deneme-konusu", KAYNAK="cron"), timeout=60)
    assert r.returncode == 1 and "bilinmeyen mod: olmayan_mod" in r.stdout and "BILDIRIM" not in r.stdout


def test_zamanlanan_modlarin_hepsi_tanimli(b):
    assert set(b.ZAMAN_MOD.values()) | {"canli", "tara", "radar", "secim", "yaris", "kripto"} <= set(b.MODLAR)
