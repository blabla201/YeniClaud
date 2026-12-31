import os
import sys

import pytest

os.environ["NTFY_KONU"] = "test-konusu"          # hicbir test gercek bildirim gondermez (asagida kapatilir)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nasdaq_swing_bot as bot  # noqa: E402
import secim as secim_mod  # noqa: E402


@pytest.fixture
def b(monkeypatch, tmp_path):
    """Bot modulu: durum gecici klasorde, bildirimler listede, ag kapali."""
    def ag_yok(*a, **k):
        raise AssertionError("test aga cikmaya calisti")
    monkeypatch.setattr(bot.requests, "post", ag_yok)
    monkeypatch.setattr(bot.requests, "get", ag_yok)
    monkeypatch.setattr(bot.requests, "request", ag_yok)
    monkeypatch.setattr(bot, "DURUM_DIR", str(tmp_path))
    for ad in ("ADAY_DOSYA", "ISLEM_DOSYA", "GECMIS_DOSYA"):
        monkeypatch.setattr(bot, ad, str(tmp_path / os.path.basename(getattr(bot, ad))))
    bot.giden = []
    monkeypatch.setattr(bot, "bildir", lambda m, *a, **k: bot.giden.append(m) or True)
    return bot


@pytest.fixture
def s(b, monkeypatch, tmp_path):
    for ad in ("SECIM_DOSYA", "SONUC_DOSYA", "UYARI_DOSYA", "UYARI_SONUC_DOSYA"):
        monkeypatch.setattr(secim_mod, ad, str(tmp_path / os.path.basename(getattr(secim_mod, ad))))
    return secim_mod
