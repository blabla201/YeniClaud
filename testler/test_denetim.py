import os

import pytest

import denetim as d


@pytest.fixture
def dn(b, monkeypatch, tmp_path):
    monkeypatch.setattr(d, "DOSYA", str(tmp_path / "denetim.json"))
    return d


def kararlar(ay="2026-12", gun=6, adet=5, net=-5.0, tur="kirilim", an="10:15"):
    return {f"{ay}-{g + 1:02d}": [{"sembol": f"S{i}", "an": an, "tur": tur, "net": net + (i == 0) * 12, "sonuc": "hedef" if i == 0 else "stop"}
                                  for i in range(adet)] for g in range(gun)}


def test_onceki_ay():
    assert [d.onceki_ay(x) for x in ("2027-01-04", "2027-02-01", "2026-12-31")] == ["2026-12", "2027-01", "2026-11"]


def test_ayda_bir_kez_mesaj_atar(dn, b):
    r = dn.aylik("2027-01-04", kararlar(), {})
    assert r["genel"]["islem"] == 30 and r["genel"]["ort"] == -2.6 and r["genel"]["arti_gun"] == 0 and r["basabas"] == 42
    assert len(b.giden) == 1 and "Aralık 2026" in b.giden[0] and "hiçbiri artıda değil" in b.giden[0] and "Kırılım" in b.giden[0]
    assert dn.aylik("2027-01-05", kararlar(), {}) is None and len(b.giden) == 1
    assert list(b.json_oku(dn.DOSYA, {})) == ["2026-12"]


def test_baska_ayin_kararlari_karismaz(dn, b):
    r = dn.aylik("2027-01-04", {**kararlar(), **kararlar("2026-11", net=50), **kararlar("2027-01", gun=1, net=50)}, {})
    assert r["genel"]["islem"] == 30


def test_olculmemis_gun_varsa_bekler(dn, b):
    b.json_yaz(os.path.join(b.DURUM_DIR, "canli.json"), {"2026-12-31": [{}]})
    assert dn.aylik("2027-01-04", kararlar(), {}) is None and not b.giden
    assert dn.aylik("2027-01-11", kararlar(), {})                       # veri hic gelmezse sonsuza dek beklemez


def test_az_veriden_sonuc_cikarmaz(dn, b):
    r = dn.aylik("2027-01-04", kararlar(gun=2), {"2026-12-01": [{"sembol": "A", "an": "09:07", "tur": "radar", "net": 25, "sonuc": "hedef"}]})
    assert len(r["bulgu"]) == 1 and r["bulgu"][0].startswith("Az veri") and "(az veri)" in b.giden[0]


def test_sansla_arti_gorunen_tur_kazandirdi_sayilmaz(dn):
    gun = lambda netler: [{"gun": f"2026-12-{i + 1:02d}", "an": "10:15", "tur": "ani", "net": n, "sonuc": "kapanis"} for i, n in enumerate(netler) for _ in range(5)]
    assert not any("kazandırdı" in x for x in d.denetle(gun([60, -20, -20, -20, 5, 5]), [], [])["bulgu"])
    assert any("Ani yükseliş kazandırdı" in x for x in d.denetle(gun([6, 5, 7, 4, 5, 6]), [], [])["bulgu"])


def test_iki_aydir_zarar_eden_tur_tekrarlanan_hata(dn, b):
    dn.aylik("2027-01-04", kararlar(), {})
    r = dn.aylik("2027-02-01", kararlar("2027-01", net=-7), {})
    assert any(x.startswith("Tekrarlanan hata") and "Kırılım" in x for x in r["bulgu"]) and any("-2.00 $ fark" in x for x in r["bulgu"])


def test_denetim_hatasi_secimi_durdurmaz(s, b, monkeypatch):
    monkeypatch.setattr(s, "tara_degerlendir", lambda x: {})
    monkeypatch.setattr(d, "aylik", lambda *a, **k: 1 / 0)
    assert s.secim_yap()["durum"] == {}
