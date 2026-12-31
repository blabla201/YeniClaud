import pandas as pd
import pytest

G = "2026-12-22"


def bar(b, *satir):
    """satir: (saat, acilis, en yuksek, en dusuk, kapanis)"""
    return pd.DataFrame([x[1:] for x in satir], columns=["Open", "High", "Low", "Close"],
                        index=pd.DatetimeIndex([f"{G} {x[0]}" for x in satir]).tz_localize(b.ET))


def sinyal(tur="radar", an="09:07"):
    return {"sembol": "AAA", "tur": tur, "an": an, "giris": 10.0, "stop": 9.5, "hedef": 11.0}


@pytest.mark.parametrize("satirlar,beklenen", [
    ([("09:30", 9.8, 9.9, 9.7, 9.8)], None),                                                      # giris hic asilmadi
    ([("09:30", 9.8, 10.1, 9.7, 10.0), ("09:31", 10.0, 11.2, 9.9, 11.0)], (16.0, "hedef")),
    ([("09:30", 9.8, 10.1, 9.7, 10.0), ("09:31", 10.0, 10.1, 9.4, 9.6)], (-14.95, "stop")),
    ([("09:30", 9.8, 10.1, 9.7, 10.0), ("15:49", 10.2, 10.3, 10.1, 10.2), ("15:55", 10.9, 11.5, 10.9, 11.4)], (-1.02, "kapanis")),
    ([("09:30", 10.6, 10.9, 10.5, 10.8)], None),                                                  # %5'ten fazla ustunde acildi
    ([("09:30", 11.5, 12.0, 11.4, 11.9)], None),                                                  # hedefin ustunde acildi
])
def test_radar_sonucu(b, s, satirlar, beklenen):
    assert s.sinyal_sonucu(sinyal(), bar(b, *satirlar)) == beklenen


def test_uyaridan_onceki_barlar_sayilmaz(b, s):
    df = bar(b, ("10:00", 10, 11.5, 9.9, 11), ("14:52", 9.7, 9.8, 9.6, 9.7))
    assert s.sinyal_sonucu(sinyal("momentum", "14:51"), df) is None


def test_karar(s):
    ist = dict(islem=20, ort=2, ilk_yari=10, son_yari=5, gun=6, guven=0.9)
    assert s.karar(ist, None) == "aktif"
    assert s.karar(dict(ist, gun=3), None) == "ogrenme"
    assert s.karar(dict(ist, islem=14, ort=-5), None) == "ogrenme"
    assert s.karar(dict(ist, ort=-1), None) == "pasif"
    assert s.karar(ist, dict(islem=10, ort=-1)) == "pasif"
    assert s.karar(dict(ist, guven=0.7), None) == "ogrenme"            # karli ama sans olabilir
    assert s.karar(ist, None, "radar") == "ogrenme"                    # gecmis testte zarar etti
    assert s.guven([3.0] * 15) == 1.0 and s.guven([-3.0] * 15) == 0.0 and s.guven([5]) == 0.0
    assert 0.5 < s.guven([30, -20] * 8) < 0.8 < s.guven([5, 3, 4, -1] * 4)


def test_secim_radari_kapatir_ve_veri_hatasinda_yazmaz(b, s, monkeypatch):
    gunler = ["2026-12-21", "2026-12-22", "2026-12-23"]
    b.json_yaz(s.UYARI_DOSYA, {g: [dict(sinyal(), sembol=f"S{i}") for i in range(6)] for g in gunler})
    monkeypatch.setattr(s, "tara_degerlendir", lambda x: {})
    monkeypatch.setattr(s, "rejimler", lambda g: ({x: "yatay" for x in g}, "yatay"))
    monkeypatch.setattr(b, "et_simdi", lambda: pd.Timestamp("2026-12-28 08:00", tz=b.ET))
    monkeypatch.setattr(b, "alpaca_barlar", lambda *a, **k: ({}, "HTTP 500"))
    assert s.secim_yap(False)["durum"] == {} and b.json_oku(s.UYARI_SONUC_DOSYA, {}) == {}

    def barlar(semboller, tf, bas, bit, **k):
        i = pd.DatetimeIndex([f"{bas[:10]} 09:30", f"{bas[:10]} 09:31"]).tz_localize(b.ET).tz_convert("UTC")
        df = pd.DataFrame({"Open": [9.8, 10], "High": [10.1, 10.1], "Low": [9.7, 9.4], "Close": [10, 9.6]}, index=i)
        return {x: df for x in semboller}, None
    monkeypatch.setattr(b, "alpaca_barlar", barlar)
    r = s.secim_yap(False)
    assert r["durum"] == {"radar": "pasif"} and r["istatistik"]["radar"]["genel"]["islem"] == 18
    assert "Radar" in s.secim_mesaji(r)


def test_sabah_listesi_ve_yenileme_ayri_olculur(b, s, monkeypatch):
    gun = pd.bdate_range("2026-12-01", periods=14, tz=b.ET)
    df = pd.DataFrame({"Open": 10.0, "High": 10.2, "Low": 9.9, "Close": 10.1}, index=gun)
    df.iloc[-3:, df.columns.get_loc("Close")] = 5.0                   # 10 gun siniri disinda: sonucu etkilememeli
    a = {"giris": 10.0, "stop": 9.0, "hedef": 13.0}
    b.json_yaz(b.DURUM_DIR + "/tara_gecmis.json", {"2026-12-01": [dict(a, sembol="AAA"), dict(a, sembol="BBB", tur="yenile")]})
    monkeypatch.setattr(b, "alpaca_barlar", lambda *x, **k: ({"AAA": df, "BBB": df}, None))
    r = s.tara_degerlendir("2026-12-28")["2026-12-01"]
    assert [(x["tur"], x["sonuc"], x["net"]) for x in r] == [("tara", "sure", -4.92), ("yenile", "sure", -4.92)]


def test_gecmiste_zarar_eden_tur_acilamaz(b, s):
    ist = {"islem": 40, "gun": 9, "ort": 3.0, "ilk_yari": 60, "son_yari": 60, "guven": .99}
    assert {t: s.karar(ist, None, t) for t in ("kirilim", "acilis", "sikisma", "ani", "radar", "momentum")} == \
        dict.fromkeys(("kirilim", "acilis", "sikisma", "ani", "radar"), "ogrenme") | {"momentum": "aktif"}


def test_durum_degisince_bir_kez_haber_verir(b, s, monkeypatch):
    monkeypatch.setattr(b, "GECMIS_TEST", {})
    kayit = [{"sembol": f"S{i}", "an": "10:00", "tur": "acilis", "net": 3.0, "surum": s.SONUC_SURUM} for i in range(3)]
    b.json_yaz(s.SONUC_DOSYA, {f"2026-12-{g}": kayit for g in (14, 15, 16, 17, 18)})
    monkeypatch.setattr(s, "tara_degerlendir", lambda x: {})
    monkeypatch.setattr(s, "rejimler", lambda g: ({x: "yatay" for x in g}, "yatay"))
    for _ in range(2):
        assert s.secim_yap()["durum"] == {"acilis": "aktif"}
    assert len(b.giden) == 1 and "Açılış hamlesi" in b.giden[0]


def test_kiyas_yalniz_biten_gunler_ve_hatada_eski_kalir(b, s, monkeypatch):
    yol = b.DURUM_DIR + "/kiyas.json"
    b.json_yaz(b.DURUM_DIR + "/sanal_alpaca.json", {"2026-12-28": {"net": 1.0}, "2026-12-29": {"net": 0}})
    i = pd.DatetimeIndex(["2026-12-28", "2026-12-29", "2026-12-30"]).tz_localize(b.ET).tz_convert("UTC")
    df = pd.DataFrame({"Open": [600.0, 606, 610], "Close": [606.0, 603, 611]}, index=i)
    monkeypatch.setattr(b, "alpaca_barlar", lambda *a, **k: ({"QQQ": df.copy()}, None))
    s.kiyas_yaz("2026-12-30")
    beklenen = {"QQQ": {"2026-12-28": [600.0, 606.0], "2026-12-29": [606.0, 603.0]}}
    assert b.json_oku(yol, {}) == beklenen
    monkeypatch.setattr(b, "alpaca_barlar", lambda *a, **k: ({}, "HTTP 500"))
    s.kiyas_yaz("2026-12-31")
    assert b.json_oku(yol, {}) == beklenen
