"""
Nasdaq ANI YUKSELIS (patlama) botu - kisa vade: islem en gec ertesi gun kapanisinda kapanir

Modlar:
  python nasdaq_swing_bot.py tara     -> TR 16:00: patlama adaylari (sikisma + hacim uyanisi + zirveye yakinlik)
  python nasdaq_swing_bot.py radar    -> TR 16:15: premarket'te sert yukselen hisseler
  python nasdaq_swing_bot.py yenile   -> gun icinde: piyasayi yeniden tarar, sadece yeni adaylar + kirilim kontrolu
  python nasdaq_swing_bot.py kirilim  -> seans icinde: kirilima yakin / onayli kirilim + sanal islem

Bildirim: ntfy (NTFY_KONU ortam degiskeni / GitHub secret)
Veri: yfinance (ucretsiz, gecikmeli olabilir). Yatirim tavsiyesi degildir.
"""
import asyncio
import json
import math
import hashlib
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import yfinance as yf

# ---------------- AYARLAR ----------------
SERMAYE = float(os.environ.get("SERMAYE", "200"))      # islem basina dolar (gercek sermaye ~200 $)
KOMISYON = 1.50                                        # Midas: alista ve satista ayri ayri
FIYAT_MIN, FIYAT_MAX = 0.30, 5.00
MIN_ORT_HACIM = 150_000                                # 20 gunluk ortalama adet (16 gunluk denemeye gore 400k cok az aday birakiyordu)
MAX_ADAY = 5
MAX_ACIK = 5                                           # sanal acik islem siniri
VADE_GUN = 1                                           # ani yukselis: hedef/stop gelmezse ertesi islem gunu kapanisinda cik
ATR_MIN_YUZDE = 4.0                                    # gunluk ortalama oynaklik (ATR/fiyat) en az %4
RVOL_MIN = 1.0                                         # son gun hacmi en az 20g ortalama kadar olmali
BAYAT_GUN, BAYAT_MAX = 7, 2                             # son 7 gunde 2 kez gosterilip kirmayan aday tekrar gosterilmez
TREND_TOL = 0.93                                       # fiyat EMA21'in en fazla %7 altinda olabilir
E21_EGIM_MIN = 0.95                                    # EMA21 son 5 gunde en fazla %5 dusmus olabilir
YAKINLIK = 0.03                                        # 20g zirveye en fazla %3 uzaklik
MIN_NET_RR = 0.6                                       # komisyon (3$ gidis-donus) dusuldukten sonra min net odul/risk
RISK_ULKELER = {"China": "Cin", "Hong Kong": "Hong Kong", "Macau": "Makao", "Singapore": "Singapur", "Cayman Islands": "Cayman"}
HALT_KODLARI = {"T1": "haber bekleniyor", "T2": "haber aciklandi", "T5": "volatilite durdurması", "T6": "olağandışı hareket",
                "T12": "ek bilgi bekleniyor", "H4": "Nasdaq uygunluk eksikligi", "H9": "gecikmiş bildirim", "H10": "SEC işlem askısı",
                "H11": "düzenleyici durdurma", "LUDP": "volatilite duraklaması", "LUDS": "volatilite duraklaması", "D": "listeden çıkarma"}
TARA_GIRIS_GUN = 5                                     # sabah listesi: 5 islem gunu icinde giris ustunde kapanis olmazsa islem yok
TARA_TUTMA_GUN = 10                                    # sabah listesi: en fazla 10 islem gunu tutulur (olcum ve sanal islem ayni)
RADAR_FIYAT_MIN, RADAR_FIYAT_MAX = 0.10, 10.0           # radar fiyat bandi (swing taramasi 0,30-5$ kalir)
RADAR_MIN_GAP = 15.0                                    # premarket en az %15 yukari
RADAR_MIN_PM_HACIM = 300_000                            # premarket adet
RADAR_MIN_PM_DOLAR = 150_000                            # premarket dolar hacmi
RADAR_MIN_ORT_HACIM = 50_000                            # 5 gunluk ort. adet (radar icin daha dusuk)
RADAR_VADE_GUN = 1                                      # gap hisseleri hizli solar, ertesi gun cik
MAX_RADAR = 6
MOMENTUM_FIYAT_MIN, MOMENTUM_FIYAT_MAX = 0.30, 10.0     # gun ici momentum fiyat bandi
MOMENTUM_MIN_DEGISIM = 20.0                             # bugun onceki kapanisa gore en az %20 yukari
MOMENTUM_MIN_RVOL = 5.0                                 # gecen seans suresine gore hacim, normalin en az 5 kati
MOMENTUM_MIN_DOLAR = 300_000                            # bugun en az 300 bin $ islem gormus olmali
MAX_MOMENTUM = 6
ERKEN_DEGISIM_MIN, ERKEN_DEGISIM_MAX = 5.0, 20.0        # erken momentum: bugun %5-20 arasi yukselmis (henuz cok degil)
ERKEN_MIN_RVOL = 2.0                                    # gecen seans suresine gore hacim, normalin en az 2 kati
ERKEN_SON_HACIM_KAT = 3.0                               # son 15 dk hacmi, gunun onceki 5 dk barlarinin ortalamasinin en az 3 kati
ERKEN_ZIRVE_YAKIN = 0.03                                # fiyat gun ici zirveye en fazla %3 uzak
ERKEN_MIN_DOLAR = 200_000                               # bugun en az 200 bin $ islem
MAX_ERKEN = 6
# CANLI MOD (Alpaca ucretsiz anlik akis: IEX fiyat/hacim + haber). IEX hacmi tum piyasanin kucuk bir kismidir;
# bu yuzden hacim kendi son dakikalarina gore (kat) olculur, mutlak esik dusuktur.
CANLI_SURE_DK = 345                  # GitHub isi en fazla 6 saat; 5 saat 45 dk calisir
CANLI_DEGISIM_MIN, CANLI_DEGISIM_MAX = 3.0, 25.0
CANLI_HACIM_KAT = 5.0                # son 1 dk IEX hacmi, son 10 dk dakika ortalamasinin en az 5 kati
CANLI_MIN_DOLAR_DK = 15_000          # son 1 dk IEX dolar hacmi
CANLI_HABER_MIN = 2.0                # haber geldiginde en az %2 yukarida ise haber bildirimi
CANLI_HABER_TEPKI_DK = 10            # haberden sonra hissenin tepki vermesi icin beklenen en uzun sure
CANLI_HABER_HACIM_KAT = 3.0          # haberden sonraki dakikalarin hacmi, haberden onceki 10 dk ortalamasinin en az 3 kati
CANLI_HABER_MIN_DOLAR = 10_000       # haberden sonra en az 10 bin $ IEX islemi
CANLI_GUCLU_DOLAR_DK = 50_000        # kirilim bildirimi icin 1 dk IEX dolar hacmi (10:30'dan sonra 2 kati)
CANLI_HAZIR_UZAKLIK = 0.015          # "hazirlaniyor": fiyat gun ici zirveye en fazla %1,5 uzak
CANLI_HAZIR_HACIM_KAT = 5.0          # "hazirlaniyor": son 3 dk hacmi, onceki 10 dk ortalamasinin en az 4 kati
CANLI_HAZIR_MIN_DOLAR = 75_000       # "hazirlaniyor": son 3 dk IEX dolar hacmi
CANLI_ACILIS_PENCERE = (571, 630)    # "acilis hamlesi": 09:31-10:30 ET
CANLI_ACILIS_YUKSELIS = 3.0          # seans acilisindan/dibinden en az +%3 (onceki kapanisa bakmadan)
CANLI_ACILIS_DEGISIM_ALT = -5.0      # onceki kapanisa gore -%5 ile +%3 arasi (ustu normal kirilim kuralina kalir)
CANLI_ACILIS_HACIM_KAT = 3.0         # 1 dk hacim, son 10 dk ortalamasinin en az 3 kati
CANLI_ACILIS_DOLAR_DK = 25_000       # 1 dk IEX dolar hacmi (ilk dakikalarda IEX hacmi dusuk)
CANLI_SIKISMA_PENCERE = (585, 930)   # "yukselis basliyor": 09:45-15:30 ET
CANLI_SIKISMA_DK = 20                # fiyat en az 20 dk dar bir aralikta beklemis olmali
CANLI_SIKISMA_ARALIK = 2.5           # o aralik en fazla %2,5 genislikte
CANLI_SIKISMA_HACIM_KAT = 5.0        # cikis dakikasinin hacmi, aralik suresindeki dakika ortalamasinin 5 kati
CANLI_SIKISMA_DOLAR_DK = 25_000      # cikis dakikasinda en az 25 bin $ (IEX)
CANLI_SIKISMA_MIN_OYNAKLIK = 4.0     # hissenin son 20 gunluk medyan gun ici araligi en az %4 (REIT gibi durgun hisseler elenir)
CANLI_SIKISMA_KIRILIM = 0.3          # kapanis araligin en az %0,3 ustunde (tek kurusluk kirilim sayilmaz)
# ANI YUKSELIS (geri test 30 gun, 1 dk SIP: 09:30-10:00, %+4 bar, 10x hacim, %6 izleyen stop -> 28 islem, ort. +7,7 $/islem)
CANLI_ANI_AKTIF = True               # KAPALI: gelecege bakmayan geri test (geri_test2, 30 gun) tum giris/cikis
                                     # seceneklerinde zarar gosterdi; ilk canli gun (21 Ara) 6 sinyalin 6'si zarardaydi.
                                     # Artik acik ama SECIM_ZORLA_PASIF'te: bildirim yok, yalnizca olculur.
SECIM_ZORLA_PASIF = {"ani"}          # geri testte kanitlanmis zararli turler: gece secimi ne derse desin bildirim yok
CANLI_ANI_PENCERE = (571, 600)       # 09:31-10:00 ET
CANLI_ANI_BAR_GETIRI = 4.0           # 1 dk barin bir onceki bara gore en az %4 yukselisi
CANLI_ANI_HACIM_KAT = 10.0           # bar hacmi, onceki 30 dk'nin dakika ortalamasinin en az 10 kati
CANLI_ANI_DOLAR_DK = 3_000           # IEX dolar hacmi (IEX tum piyasanin ~%2-3'u; SIP'te ~100 bin $+)
CANLI_ANI_FIYAT = (1.0, 10.0)
CANLI_ANI_ORT_HACIM = 200_000        # son 20 gun ortalama gunluk hacim (likidite)
CANLI_MAX_BILDIRIM = 15              # bir calismada en fazla bu kadar hisse bildirilir
CANLI_SAATLIK_MAX = 5                # bir saatte en fazla bu kadar
# SANAL ISLEM (Alpaca paper hesabi): bot guclu sinyallerde otomatik alim yapar, stop/hedef emirleriyle birlikte
ALPACA_PAPER = "https://paper-api.alpaca.markets"
SANAL_POZISYON_MAX = float(os.environ.get("SANAL_POZISYON", "200"))    # bir islemde en fazla $ (gercek sermaye ~200 $)
SANAL_RISK = float(os.environ.get("SANAL_RISK", "10"))                 # islem basina stopta kaybedilecek en fazla $ (200 $ icin %5)
# Kullanici istegi (31 Ara 2026): sahte cuzdanda gunluk islem, gunluk zarar ve dusus siniri YOK. Gercek paraya gecilirse geri konmali (1, 20, 15).
SANAL_MAX_ISLEM = float("inf")       # gunde en fazla islem; ayni anda yine tek hisse (para tek), ayni hisse gunde bir kez
SANAL_GUNLUK_ZARAR = float("inf")    # gunluk zarar buna ulasirsa o gun yeni islem yok
SANAL_MAX_DUSUS = float("inf")       # cuzdan zirvesinden bu kadar % duserse yeni islem yok; yalniz elle "devam" acar
GERCEK_DUSUS_SINIRI = 15.0           # gercek parada durulacak dusus; asilinca kapanis raporu bunu soyler
CUZDAN_BASLANGIC = "2027-01-04"      # sanal cuzdan bu gun 200 $ ile basladi; onceki sanal kayitlar sayilmaz (docs/index.html ile ayni)
CUZDAN_TURLERI = {"kirilim", "acilis"}   # kanitlanmadan da sanal cuzdanda islem yapan turler; sikisma (40 denemede 2 kazanc), haber ve ani disarida
KAYMA = 0.005                        # olcumde her piyasa alis/satisinda %0,5 fiyat farki sayilir (hedef satisi limit: fark yok)
SANAL_KIRILIM_PENCERE = (570, 630)   # kirilim islemleri sadece 09:30-10:30 ET
SANAL_KIRILIM_DOLAR = 100_000        # kirilim dakikasinda en az 100 bin $ (IEX)
SANAL_KIRILIM_DEGISIM = 6.0          # ve gunluk en az +%6
SANAL_ACILIS_YUKSELIS = 4.0          # acilis hamlesinde sanal islem icin seans dibinden en az +%4
SANAL_ACILIS_DOLAR = 50_000           # ve o dakikada en az 50 bin $ (IEX)
SANAL_SIKISMA_PENCERE = (585, 900)   # sikismadan cikis islemleri 09:45-15:00 ET
SANAL_SIKISMA_DOLAR = 40_000         # cikis dakikasinda en az 40 bin $ (IEX)
SANAL_MIN_HEDEF_KAR = 5.0            # hedefte komisyon sonrasi en az 5 $ kazandirmayacak islem acilmaz (200 $ ile ~%4 hareket)
SANAL_ZAMAN_STOP_DK = 45             # alimdan 45 dk sonra fiyat girisin 0,5R ustune hic cikmadiysa islem kapatilir
SANAL_ZAMAN_STOP_R = 0.5
SANAL_BASABAS_R = 1.0                # fiyat girisin 1R ustune cikinca stop girise cekilir
SANAL_SADECE_ANI = False             # eski ayar; artik sanal islem gece seciminde "aktif" turlerle yapilir (secim.py)
SANAL_ANI_MAX = SANAL_MAX_ISLEM
SANAL_ANI_IZ = 6.0                   # cikis: en yuksek fiyatin %6 altindan izleyen stop (kazanani kostur)
MIDAS_KOMISYON = 1.5                 # Midas: alista ve satista ayri ayri
CANLI_BEKLEME_DK = 30                # ayni hisse icin iki bildirim arasi en az 30 dk
ALPACA_WS_IEX = "wss://stream.data.alpaca.markets/v2/iex"
ALPACA_WS_HABER = "wss://stream.data.alpaca.markets/v1beta1/news"
ALPACA_HABER = "https://data.alpaca.markets/v1beta1/news"
HABER_KOTU = re.compile(r"offering|dilut|registered direct|private placement|reverse (stock )?split|bankrupt|chapter 11|delist|investigat|fraud|lawsuit"
                        r"|downgrad|shelf|warrant|going concern|misses|cuts (fy|guidance)", re.I)          # para kaybettiren turden haberler (hisse satisi, bolunme, dava...)
HABER_IYI = re.compile(r"\bfda\b|approv|contract|award|agreement|partner|acqui|merger|buyout|beats|raises|record|phase|patent|order|launch|upgrad", re.I)
HABER_REKLAM = re.compile(r"\bLL[CP]\b.*(investigat|lawsuit|class action|shareholder|investor)|law (firm|offices)|class action|shareholder (alert|rights)"
                          r"|investors? (alert|deadline|who)|fiduciary dut", re.I)                       # avukatlik ilanlari haber sayilmaz
HABER_AD = {"ozel-kotu": "olumsuz haber var", "ozel-iyi": "olumlu haber var", "ozel-diger": "şirket haberi var", "liste": "yalnız toplu listede adı geçti", "yok": "haber yok"}
SIKISMA_PERSENTIL = 0.65                               # Bollinger bant genisligi son 60 gunun en dar %65'inde olmali
MIN_TEYIT = 2                                          # 9 gercek teyitten en az 2'si
RSI_ASIRI = 80                                         # RSI 80 ustu adaylar elenir
HEDEF_R = 3                                            # hedef = giris + 3 x risk (komisyon yuzunden 2R yetmiyor)
DURUM_DIR = "durum"
ADAY_DOSYA = os.path.join(DURUM_DIR, "adaylar.json")
ISLEM_DOSYA = os.path.join(DURUM_DIR, "sanal_islemler.json")
GECMIS_DOSYA = os.path.join(DURUM_DIR, "gecmis.json")
TR = ZoneInfo("Europe/Istanbul")
ET = ZoneInfo("America/New_York")
# Zamanlanmis calismalar (UTC cron -> mod). .github/workflows/main.yml ile AYNI olmali.
ZAMAN_MOD = {
    "57 12 * * 1-5": "tara",
    "13 13 * * 1-5": "radar",
    "47 14 * * 1-5": "kirilim", "3 15 * * 1-5": "kirilim", "43 15 * * 1-5": "kirilim",
    "33 16 * * 1-5": "yenile", "3 17 * * 1-5": "kirilim", "33 18 * * 1-5": "yenile",
    "27 19 * * 1-5": "kirilim", "27 20 * * 1-5": "kirilim",
    "17 15 * * 1-5": "momentum", "17 16 * * 1-5": "momentum", "47 17 * * 1-5": "momentum", "17 19 * * 1-5": "momentum",
    "17 5 * * *": "kripto",          # kripto ileriye donuk sanal test: her gun 08:17 TR (gecikmesi onemsiz)
    "37 5 * * 2-6": "yaris",         # hisse yontem yarisi (sanal): borsa gunlerinin ertesi sabahi 08:37 TR
}
# -----------------------------------------


ESKI_KONU_OZET = "6a39f0427b1ac9bc"      # eskiden kodda yazili olan konunun ozeti: kullanilirsa uyar


def konu_bul():
    """ntfy konusu yalnizca NTFY_KONU secret'indan gelir (repo herkese acik: koda konu adi yazma).
    Tam adres (https://ntfy.sh/konu) girilmisse konu kismi alinir. Gecersizse sebebi soylenir, deger yazdirilmaz."""
    k = (os.environ.get("NTFY_KONU") or "").strip().strip("\"'").strip()
    if not k:
        return "", "YOK: NTFY_KONU secret'i bos"
    bicim = "secret"
    if "ntfy.sh/" in k:
        k, bicim = k.split("ntfy.sh/", 1)[1].split("?")[0].strip("/ "), "secret (tam adresten alindi)"
    if re.fullmatch(r"[-_A-Za-z0-9]{1,64}", k):
        if hashlib.sha256(k.encode()).hexdigest()[:16] == ESKI_KONU_OZET:
            bicim += " - UYARI: bu, repo gecmisinde herkese acik olan ESKI konu; yeni bir ad sec"
        return k, bicim
    neden = [ad for ad, var in (("bosluk ya da satir sonu", re.search(r"\s", k)), ("Turkce/ozel harf", not k.isascii()),
                                ("/ isareti", "/" in k), ("64 karakterden uzun", len(k) > 64)) if var]
    return "", "GECERSIZ: " + (", ".join(neden) or "izin verilmeyen isaret") + " (yalniz harf, rakam, - ve _ olabilir)"


NTFY_KONU, KONU_KAYNAK = konu_bul()
print("ntfy konusu:", KONU_KAYNAK)


def yuv(x, ref=None):
    """1$ alti hisselerde 4, digerlerinde 2 ondalik (Nasdaq tick buyuklugu)."""
    r = x if ref is None else ref
    return round(x, 4 if r < 1 else 2)


def simdi():
    return datetime.now(TR)


def et_simdi():
    return datetime.now(ET)


def _dakika(n):
    return n.hour * 60 + n.minute


# Alpaca takvimi alinamazsa kullanilan yedek (NYSE/Nasdaq resmi takvimi)
TATILLER = {"2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
            "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
YARIM_GUNLER = {"2026-11-27", "2026-12-24", "2027-11-26"}          # 13:00 ET kapanis
_TAKVIM = {}                          # gun -> kapanis dakikasi (0 = borsa kapali)


def _takvim_yukle(gun):
    """Gunun ayini Alpaca takviminden okur. Olmazsa yedek listelerle o gunu belirler."""
    d = datetime.strptime(gun, "%Y-%m-%d")
    bas = d.replace(day=1)
    bit = (bas + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    try:
        if not alpaca_var():
            raise RuntimeError("Alpaca anahtari yok")
        acik = {x["date"]: int(x["close"][:2]) * 60 + int(x["close"][-2:])
                for x in alpaca_paper("GET", "/v2/calendar", params={"start": f"{bas:%Y-%m-%d}", "end": f"{bit:%Y-%m-%d}"})}
        if not acik:
            raise RuntimeError("takvim bos")
        for i in range((bit - bas).days + 1):
            g = f"{bas + timedelta(days=i):%Y-%m-%d}"
            _TAKVIM[g] = acik.get(g, 0)
    except Exception as e:
        print("borsa takvimi alinamadi, yedek liste kullaniliyor:", e)
        _TAKVIM[gun] = 0 if d.weekday() >= 5 or gun in TATILLER else 780 if gun in YARIM_GUNLER else 960


def kapanis_dk(gun=None):
    """O gun borsanin kapanis dakikasi (ET): normal 960, yarim gun 780, tatil/hafta sonu 0."""
    gun = gun or et_simdi()
    if not isinstance(gun, str):
        gun = gun.strftime("%Y-%m-%d")
    if gun not in _TAKVIM:
        _takvim_yukle(gun)
    return _TAKVIM[gun]


def pozisyon_kapatma_dk(gun=None):
    """Gun ici islemlerin kapatildigi dakika: borsa kapanisindan 10 dk once (normal gun 15:50, yarim gun 12:50)."""
    return kapanis_dk(gun) - 10


def seans_acik(n=None):
    """ABD normal seansi (09:30'dan o gunun kapanisina kadar). Tatil ve yarim gunler dahil."""
    n = n or et_simdi()
    return 570 <= _dakika(n) < kapanis_dk(n)


def premarket_mi(n=None):
    n = n or et_simdi()
    return kapanis_dk(n) > 0 and 240 <= _dakika(n) < 570


def mod_gecerli_mi(mod, n=None):
    """GitHub zamanlamasi saatlerce gecikebiliyor. Mod, su anki ABD saatine uygun mu?"""
    n = n or et_simdi()
    if mod == "radar":
        return premarket_mi(n)
    if mod == "canli":
        return premarket_mi(n) or seans_acik(n)
    if mod in ("kirilim", "yenile", "momentum", "erken"):
        return seans_acik(n)
    if mod == "tara":
        return _dakika(n) < kapanis_dk(n)
    return True


def bugune_ait(m):
    """Gun ici barlardan sadece bugunun (ET) barlarini birakir. Seans oncesi Yahoo dunun barlarini dondurur."""
    if m is None or len(m) == 0:
        return m
    idx = m.index.tz_convert(ET) if m.index.tz is not None else m.index
    return m[idx.strftime("%Y-%m-%d") == et_simdi().strftime("%Y-%m-%d")]


def tamamlanmis_gunler(df):
    """Seans bitmeden calisildiysa bugunun yarim gunluk mumunu atar (hacim/kapanis yaniltir)."""
    n = et_simdi()
    if _dakika(n) < kapanis_dk(n):
        return df[df.index.strftime("%Y-%m-%d") < n.strftime("%Y-%m-%d")]
    return df


NTFY_SINIR = 3800   # ntfy 4096 bayttan uzun mesaji metin yerine "attachment.txt" dosyasi olarak gonderir


def mesaji_bol(mesaj, sinir=NTFY_SINIR):
    """Uzun mesaji paragraf sinirlarindan, her parca sinirin altinda kalacak sekilde boler."""
    if len(mesaj.encode("utf-8")) <= sinir:
        return [mesaj]
    parcalar, simdiki = [], ""
    for p in mesaj.split("\n\n"):
        while len(p.encode("utf-8")) > sinir:                 # tek paragraf bile uzunsa satir satir kes
            kes = p[:sinir // 4].rfind("\n")
            kes = kes if kes > 0 else sinir // 4
            parcalar.append(p[:kes]); p = p[kes:].lstrip("\n")
        aday = p if not simdiki else simdiki + "\n\n" + p
        if len(aday.encode("utf-8")) > sinir:
            parcalar.append(simdiki); simdiki = p
        else:
            simdiki = aday
    if simdiki:
        parcalar.append(simdiki)
    return [x for x in parcalar if x.strip()]


# Kullanici istegi (29 Ara 2026): telefona yalnizca radar gelsin. Diger turler olculur, panelde gorunur; gece secimi
# "aktif" (kari kanitlandi) derse kendiliginden acilir. Hata mesajlari her zaman gider.
TELEFON_TURLERI = {"radar"}
SESSIZ_BASLIKLAR = {"Nasdaq SECIM", "Nasdaq tarama", "Kripto özet", "Kripto sanal"}


def telefona_gider(tur, durum):
    return durum == "aktif" or (durum == "ogrenme" and tur in TELEFON_TURLERI)


def elle_calisma():
    """Kullanici isi elle baslattiysa sonucu her zaman gorur."""
    return os.environ.get("OLAY") == "workflow_dispatch" and (os.environ.get("KAYNAK") or "").strip().lower() != "cron"


def bildir_sessiz(mesaj, baslik, *a, acik=False):
    """Rutin mesaj: tur kanitlanmadiysa (acik=False) ve calisma elle degilse yalnizca kayda yazilir."""
    if baslik in SESSIZ_BASLIKLAR and not acik and not elle_calisma():
        print(f"[SESSIZ, telefona gonderilmedi] {baslik}: {mesaj}")
        return True
    return bildir(mesaj, baslik, *a)


def bildir(mesaj, baslik="Nasdaq Bot", oncelik="default", etiket="chart_with_upwards_trend"):
    parcalar = mesaji_bol(mesaj)
    if len(parcalar) > 1:
        sonuc = True
        for i, p in enumerate(parcalar, 1):
            sonuc = _bildir_tek(p, f"{baslik} ({i}/{len(parcalar)})", oncelik, etiket) and sonuc
            time.sleep(1)
        return sonuc
    return _bildir_tek(mesaj, baslik, oncelik, etiket)


def _bildir_tek(mesaj, baslik, oncelik, etiket):
    print(f"[BILDIRIM] {baslik}: {mesaj}")
    if not NTFY_KONU:
        print("UYARI: ntfy konusu bulunamadi, bildirim gonderilmedi.")
        return False
    try:
        r = requests.post(
            f"https://ntfy.sh/{NTFY_KONU}",
            data=mesaj.encode("utf-8"),
            headers={"Title": baslik, "Priority": oncelik, "Tags": etiket},  # basliklar ASCII olmali
            timeout=15,
        )
        print("ntfy yanit kodu:", r.status_code)
        return r.status_code == 200
    except Exception as e:
        print("ntfy hatasi:", e)
        return False


def json_oku(yol, varsayilan):
    try:
        with open(yol, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return varsayilan


def json_yaz(yol, veri):
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=2)


# ---------------- ANALIZ (saf fonksiyonlar) ----------------
def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def atr(df, n=14):
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()



def sma(s, n):
    return s.rolling(n).mean()


def rsi(c, n=14):
    """Wilder RSI (PDF: 30 alti asiri satim, 70 ustu asiri alim)."""
    d = c.diff()
    ort_yuk = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    ort_dus = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = ort_yuk / ort_dus.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def macd(c):
    """MACD = EMA12 - EMA26, sinyal = MACD'nin 9 gunluk ortalamasi."""
    m = ema(c, 12) - ema(c, 26)
    return m, ema(m, 9)


def bollinger(c, n=20):
    orta = sma(c, n)
    sd = c.rolling(n).std()
    return orta, orta + 2 * sd, orta - 2 * sd


def direnc_temas(df, seviye, gun=40, tol=0.015):
    """PDF: direnc ne kadar cok test edilip kirilmadiysa o kadar guclu. Seviyeye %1,5 yaklasip geri donen gun sayisi."""
    x = df.tail(gun)
    return int(((x["High"] >= seviye * (1 - tol)) & (x["High"] <= seviye * 1.001)).sum())


def fib_destek(df, fiyat, gun=40):
    """Son dalganin (dip -> tepe) %38,2 / %50 / %61,8 geri cekilme seviyelerinden fiyatin altindaki en yakini."""
    x = df.tail(gun)
    try:
        i_hi, i_lo = int(np.argmax(x["High"].values)), int(np.argmin(x["Low"].values))
        if i_lo >= i_hi:
            return None
        hi, lo = float(x["High"].iloc[i_hi]), float(x["Low"].iloc[i_lo])
        seviyeler = {r: hi - (hi - lo) * r for r in (0.382, 0.5, 0.618)}
        alt = {r: v for r, v in seviyeler.items() if v < fiyat}
        if not alt:
            return None
        r = max(alt, key=lambda k: alt[k])
        return {"oran": r, "fiyat": alt[r]}
    except Exception:
        return None


def formasyon_bul(df):
    """PDF formasyonlari (yukselis yonlu): yukselen ucgen, boga bayragi, ikili dip.
    Dondurur: (ad, hedef) veya (None, None). Hedef = formasyon yuksekligi (H) kirilim seviyesine eklenir."""
    try:
        h, l, c = df["High"].values, df["Low"].values, df["Close"].values
        fiyat = float(c[-1])
        # a) Yukselen ucgen: duz direnc (en az 2 temas) + yukselen dipler
        n = 30
        hh, ll = h[-n:], l[-n:]
        tepe = float(hh.max())
        temas_idx = [i for i in range(n) if hh[i] >= tepe * 0.98]
        if len(temas_idx) >= 2 and temas_idx[-1] - temas_idx[0] >= 3 and fiyat >= tepe * 0.94:
            egim = np.polyfit(np.arange(n), ll, 1)[0] / fiyat
            tepe_egim = abs(np.polyfit(np.arange(n), hh, 1)[0]) / fiyat
            if egim > 0.002 and tepe_egim < 0.0015 and (tepe - float(ll.min())) / tepe <= 0.30:
                return "yükselen üçgen", tepe + (tepe - float(ll.min()))
        # b) Boga bayragi: sert direk (>=%20) + kisa, sig, hafif dusen konsolidasyon
        for k in range(5, 11):
            bas, son = -(k + 10), -k
            direk = c[son] / c[bas] - 1
            if direk < 0.20:
                continue
            bh, bl = h[-k:], l[-k:]
            if bh.max() <= c[son] * 1.04 and bl.min() >= c[bas] + (c[son] - c[bas]) * 0.5 \
                    and np.polyfit(np.arange(k), c[-k:], 1)[0] <= 0.003 * fiyat:
                return "boğa bayrağı", float(bh.max()) + float(c[son] - c[bas])
        # c) Ikili dip: iki benzer dip + aradaki tepe (boyun cizgisi) yakin
        x_l, x_h = l[-40:], h[-40:]
        i1 = int(np.argmin(x_l[:20])); i2 = 20 + int(np.argmin(x_l[20:]))
        l1, l2 = float(x_l[i1]), float(x_l[i2])
        if abs(l1 - l2) / l1 <= 0.04 and i2 - i1 >= 7:
            boyun = float(x_h[i1:i2 + 1].max())
            if boyun >= max(l1, l2) * 1.08 and boyun * 0.95 <= fiyat <= boyun * 1.01:
                return "ikili dip", boyun + (boyun - min(l1, l2))
    except Exception:
        pass
    return None, None


def analiz_hisse(sembol, df):
    """(aday_dict, None) veya (None, elenme_nedeni) dondurur."""
    df = df.dropna(subset=["Open", "High", "Low", "Close", "Volume"])
    if len(df) < 60:
        return None, "veri_az"
    c = df["Close"]
    fiyat = float(c.iloc[-1])
    if not (FIYAT_MIN <= fiyat <= FIYAT_MAX):
        return None, "fiyat_disi"
    ort_hacim = float(df["Volume"].tail(20).mean())
    if ort_hacim < MIN_ORT_HACIM:
        return None, "hacim_dusuk"

    # PATLAMA KURULUMU: sikisma (dar bant) + hacim uyanisi + zirveye yakinlik. Siki trend sarti aranmaz.
    e9, e21, e50 = ema(c, 9), ema(c, 21), ema(c, 50)
    if not (fiyat > e21.iloc[-1] * TREND_TOL and e21.iloc[-1] >= e21.iloc[-6] * E21_EGIM_MIN):
        return None, "trend_yok"
    getiri20 = fiyat / float(c.iloc[-21]) - 1
    if getiri20 < -0.10:
        return None, "trend_zayif"
    if fiyat > e9.iloc[-1] * 1.12 or fiyat / float(c.iloc[-4]) - 1 > 0.30:
        return None, "cok_yukselmis"
    rsi_son = float(rsi(c).iloc[-1])
    if rsi_son > RSI_ASIRI:
        return None, "rsi_asiri"

    atr_pct = float(atr(df).iloc[-1]) / fiyat * 100
    if atr_pct < ATR_MIN_YUZDE:
        return None, "hareketsiz"
    bo_, bu_, bl_ = bollinger(c)
    bw = ((bu_ - bl_) / bo_).dropna().tail(60)
    bw_pers = float((bw <= bw.iloc[-1]).mean())         # 0'a yakin = bant cok dar
    if bw_pers > SIKISMA_PERSENTIL:
        return None, "sikisma_yok"
    rvol = float(df["Volume"].iloc[-1]) / max(ort_hacim, 1)
    if rvol < RVOL_MIN:
        return None, "hacim_ilgisiz"

    limit = min(max(YAKINLIK, 0.8 * atr_pct / 100), 0.10)   # oynak hisse icin kirilim mesafesi ~1 gunluk hareket kadar olabilir
    yuksek20 = float(df["High"].tail(20).max())
    giris = yuv(yuksek20 * 1.003)
    if fiyat >= giris:
        return None, "zaten_kirmis"
    uzaklik = giris / fiyat - 1
    if uzaklik > limit:
        return None, "kirilima_uzak"

    # PDF teyitleri (RSI, MACD, Bollinger, ortalama kesisimi, hacim, ana trend)
    m_, ms_ = macd(c)
    bo, bu, _bl = bollinger(c)
    d1 = c.diff().tail(10)
    v10 = df["Volume"].tail(10)
    yuk_hacim, dus_hacim = float(v10[d1 > 0].sum()), float(v10[d1 < 0].sum())
    sma200 = sma(c, 200).iloc[-1] if len(c) >= 200 else np.nan
    teyit_kosullari = [
        ("MACD sinyal üstü", m_.iloc[-1] > ms_.iloc[-1]),
        ("MACD sıfır üstü", m_.iloc[-1] > 0),
        (f"RSI {rsi_son:.0f}", 45 <= rsi_son <= 70),
        ("5/22 ort. yukarı", sma(c, 5).iloc[-1] > sma(c, 22).iloc[-1]),
        ("yükselişte hacim fazla", yuk_hacim > dus_hacim),
        ("Bollinger orta bant üstü", bo.iloc[-1] < fiyat <= bu.iloc[-1]),
        ("200g ort. üstü", (not np.isnan(sma200)) and fiyat > sma200),
        ("kapanış günün üst yarısında", (float(df["High"].iloc[-1]) > float(df["Low"].iloc[-1]))
         and (fiyat - float(df["Low"].iloc[-1])) / (float(df["High"].iloc[-1]) - float(df["Low"].iloc[-1])) >= 0.5),
        ("önceki günlerde hacim kurumuş", float(df["Volume"].iloc[-6:-1].mean()) < ort_hacim),
    ]
    teyit = [ad for ad, ok in teyit_kosullari if bool(ok)]
    if len(teyit) < MIN_TEYIT:
        return None, "teyit_az"
    temas = direnc_temas(df, yuksek20)
    form_ad, form_hedef = formasyon_bul(df)
    fib = fib_destek(df, fiyat)

    a = float(atr(df).iloc[-1])
    stop = max(float(df["Low"].tail(5).min()), giris - 2 * a)
    if (giris - stop) / giris < 0.025:
        stop = giris * 0.975
    if (giris - stop) / giris > min(max(0.10, 1.5 * atr_pct / 100), 0.18):
        return None, "stop_uzak"
    stop = yuv(stop, giris)
    risk_birim = giris - stop
    hedef = yuv(giris + HEDEF_R * risk_birim, giris)
    olculu = yuv(min(giris + (yuksek20 - float(df["Low"].tail(20).min())), giris * 1.6), giris)    # 20 gunluk aralik kadar ek hareket (tavan: +%60)

    adet = math.floor(SERMAYE / giris)
    if adet < 1:
        return None, "adet_yok"
    risk_net = adet * risk_birim + 2 * KOMISYON
    odul_net = adet * (hedef - giris) - 2 * KOMISYON
    if odul_net <= 0 or odul_net / risk_net < MIN_NET_RR:
        return None, "komisyon_yiyor"
    if risk_net > SERMAYE * 0.20:
        return None, "risk_yuksek"

    # PATLAMA PUANI: ne kadar siki sikismis, hacim ne kadar uyanmis, kirilima ne kadar yakin, ne kadar oynak
    skor = ((1 - bw_pers) * 30 + min(rvol, 5) * 6 + (1 - uzaklik / limit) * 20 + min(atr_pct, 15) * 1.0
            + len(teyit) * 2 + min(temas, 4) * 2 + (8 if form_ad else 0))
    return {
        "sembol": sembol, "fiyat": yuv(fiyat), "giris": giris, "stop": stop, "hedef": hedef,
        "adet": adet, "getiri20": round(getiri20 * 100, 1), "uzaklik": round(uzaklik * 100, 1),
        "rvol": round(rvol, 2), "atr_pct": round(atr_pct, 1), "net_rr": round(odul_net / risk_net, 2),
        "net_odul": round(odul_net, 2), "net_risk": round(risk_net, 2), "skor": round(skor, 1),
        "ort_hacim": int(ort_hacim), "uyari_gonderildi": False, "kirilim_gonderildi": False,
        "olculu_hedef": olculu, "kirilim": yuv(yuksek20, giris), "rsi": round(rsi_son), "teyit": teyit, "teyit_toplam": len(teyit_kosullari), "sikisma": round(bw_pers * 100), "direnc_temas": temas,
        "formasyon": form_ad, "formasyon_hedef": (yuv(form_hedef, giris) if form_hedef else None),
        "fib_destek": ({"oran": fib["oran"], "fiyat": yuv(fib["fiyat"], giris)} if fib else None),
    }, None


# ---------------- VERI ----------------
def nasdaq_sembolleri():
    url = "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt"
    txt = requests.get(url, timeout=30).text.splitlines()
    semboller = []
    for satir in txt[1:]:
        p = satir.split("|")
        if len(p) < 8 or satir.startswith("File Creation"):
            continue
        s, test, etf = p[0], p[3], p[6]
        if test == "Y" or etf == "Y":
            continue
        if s.isalpha() and 1 <= len(s) <= 5:
            semboller.append(s)
    return semboller


def _indir(grup, period):
    for deneme in range(2):
        try:
            return yf.download(grup, period=period, interval="1d", group_by="ticker",
                               auto_adjust=True, threads=True, progress=False)
        except Exception as e:
            print("indirme hatasi:", e)
            time.sleep(5)
    return None


def _ayir(d, grup):
    cikti = {}
    if d is None or len(d) == 0:
        return cikti
    for s in grup:
        try:
            x = d[s] if isinstance(d.columns, pd.MultiIndex) else d
            x = x.dropna(how="all")
            if not x.empty:
                cikti[s] = x
        except Exception:
            pass
    return cikti


def hafif_veri(semboller, parca=300):
    """Tum semboller icin 5 gunluk hafif gunluk veri."""
    sonuc = {}
    for i in range(0, len(semboller), parca):
        grup = semboller[i:i + parca]
        sonuc.update(_ayir(_indir(grup, "5d"), grup))
        time.sleep(1)
    return sonuc


def toplu_gunluk(semboller, parca=300, hafif=None):
    """Iki asama: once 5 gunluk hafif veriyle fiyat/hacim ele, sonra sadece kalanlari 1 yil indir (SMA200 icin)."""
    hafif = hafif if hafif is not None else hafif_veri(semboller, parca)
    kalanlar = []
    for s, x in hafif.items():
        try:
            f = float(x["Close"].dropna().iloc[-1])
            h = float(x["Volume"].dropna().mean())
            if FIYAT_MIN <= f <= FIYAT_MAX and h >= MIN_ORT_HACIM * 0.5:
                kalanlar.append(s)
        except Exception:
            pass
    print("1. asama sonrasi kalan:", len(kalanlar))
    sonuc = {}
    for i in range(0, len(kalanlar), parca):
        grup = kalanlar[i:i + parca]
        sonuc.update(_ayir(_indir(grup, "1y"), grup))
        time.sleep(1)
    return sonuc, len(kalanlar)


def premarket_gap(sembol, onceki_kapanis):
    try:
        m = yf.Ticker(sembol).history(period="1d", interval="5m", prepost=True)
        if m.empty:
            return None
        return round((float(m["Close"].iloc[-1]) / onceki_kapanis - 1) * 100, 1)
    except Exception:
        return None


ALPACA_KEY = os.environ.get("ALPACA_KEY", "").strip()
ALPACA_SECRET = os.environ.get("ALPACA_SECRET", "").strip()
ALPACA_BARS = "https://data.alpaca.markets/v2/stocks/bars"


def alpaca_var():
    return bool(ALPACA_KEY and ALPACA_SECRET)


def alpaca_barlar(semboller, timeframe, start, end, feed="sip", duzeltme="raw"):
    """Cok sembollu bar sorgusu. Dondurur: ({sembol: DataFrame}, hata_mesaji_veya_None).
    duzeltme="split": hisse bolunme/birlesmelerine gore duzeltilmis fiyat ve hacim (gunler arasi karsilastirma icin sart)."""
    basliklar = {"APCA-API-KEY-ID": ALPACA_KEY, "APCA-API-SECRET-KEY": ALPACA_SECRET}
    ham, token = {}, None
    for _ in range(40):
        prm = {"symbols": ",".join(semboller), "timeframe": timeframe, "start": start, "end": end,
               "limit": 10000, "feed": feed, "adjustment": duzeltme}
        if token:
            prm["page_token"] = token
        try:
            for deneme in range(8):
                r = requests.get(ALPACA_BARS, params=prm, headers=basliklar, timeout=30)
                if r.status_code != 429:                  # 429: dakikada 200 istek siniri; bekleyip ayni sayfayi tekrar iste
                    break
                time.sleep(10)
        except Exception as e:
            return {}, f"baglanti hatasi: {e}"
        if r.status_code != 200:
            return {}, f"HTTP {r.status_code}: {r.text[:140]}"
        j = r.json()
        for sym, lst in (j.get("bars") or {}).items():
            ham.setdefault(sym, []).extend(lst)
        token = j.get("next_page_token")
        if not token:
            break
    else:
        print(f"UYARI: bar sorgusu sayfa sinirina takildi, veri eksik ({len(semboller)} sembol, {timeframe})")
    cikti = {}
    for sym, lst in ham.items():
        df = pd.DataFrame(lst)
        df.index = pd.to_datetime(df["t"], utc=True)
        df = df.rename(columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"})
        cikti[sym] = df[["Open", "High", "Low", "Close", "Volume"]]
    return cikti, None


def alpaca_premarket(liste, onceki, bugun_et):
    """Bugunun (04:00 ET'den, 15 dk gecikmeli SIP) olcumleri. Dondurur: (olcumler, hata, son_bar_saati_ET)."""
    et, utc = ZoneInfo("America/New_York"), ZoneInfo("UTC")
    bas = datetime.strptime(bugun_et, "%Y-%m-%d").replace(hour=4, tzinfo=et).astimezone(utc)
    bit = datetime.now(utc) - timedelta(minutes=16)
    if bit <= bas:
        return {}, "premarket penceresi henuz acilmadi (04:16 ET oncesi)", None
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    barlar, hata = alpaca_barlar(liste, "5Min", bas.strftime(fmt), bit.strftime(fmt), feed="sip")
    if hata:
        return {}, hata, None
    sonuc, son = {}, None
    for sym, x in barlar.items():
        try:
            if sym not in onceki or x.empty:
                continue
            fiyat = float(x["Close"].iloc[-1])
            hacim = float(x["Volume"].sum())
            sonuc[sym] = {"fiyat": fiyat, "hacim": hacim, "dolar": fiyat * hacim,
                          "yuksek": float(x["High"].max()), "dusuk": float(x["Low"].min()),
                          "gap": (fiyat / onceki[sym] - 1) * 100}
            t = x.index[-1].astimezone(et)
            son = t if son is None or t > son else son
        except Exception:
            pass
    return sonuc, None, (son.strftime("%H:%M") if son is not None else None)


def alpaca_gunici(sembol):
    """Yahoo gun ici veri vermezse yedek: IEX gercek zamanli 5 dk barlar (hacim IEX'e aittir, goreli bakilir)."""
    try:
        et, utc = ZoneInfo("America/New_York"), ZoneInfo("UTC")
        bugun = datetime.now(et).replace(hour=9, minute=30, second=0, microsecond=0)
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        d, hata = alpaca_barlar([sembol], "5Min", bugun.astimezone(utc).strftime(fmt),
                                datetime.now(utc).strftime(fmt), feed="iex")
        return d.get(sembol)
    except Exception:
        return None


def nasdaq_durdurmalar():
    """Nasdaq Trader islem durdurma RSS'i. Dondurur: {sembol: {"kod": ..., "devam": bool}} (okunamazsa bos)."""
    try:
        xml = requests.get("https://www.nasdaqtrader.com/rss.aspx?feed=tradehalts", timeout=15).text
    except Exception as e:
        print("durdurma listesi alinamadi:", e)
        return {}
    cikti = {}
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
        sym = re.search(r"IssueSymbol>\s*([^<\s]+)\s*<", item)
        kod = re.search(r"ReasonCode>\s*([^<\s]*)\s*<", item)
        res = re.search(r"ResumptionTradeTime>\s*([^<\s]*)\s*<", item)
        if sym:
            cikti[sym.group(1).strip().upper()] = {"kod": (kod.group(1) if kod else "?"),
                                                   "devam": not (res and res.group(1).strip())}
    return cikti


def risk_bayraklari(sembol, fiyat, durdurmalar):
    """Nasdaq/SEC kurallarindan turetilen risk bayraklari. Dondurur: (kritik_liste, uyari_liste)."""
    kritik, uyari = [], []
    d = durdurmalar.get(sembol.upper())
    if d:
        aciklama = HALT_KODLARI.get(d["kod"], d["kod"])
        if d["devam"]:
            kritik.append(f"şu an işlem durdurulmuş ({d['kod']}: {aciklama})")
        else:
            uyari.append(f"bugün işlem durdurma yaşadı ({d['kod']}: {aciklama})")
    try:
        t = yf.Ticker(sembol)
        info = t.info or {}
    except Exception:
        t, info = None, {}
    if not info.get("country") and not info.get("marketCap"):
        uyari.append("şirket bilgisi alınamadı (Yahoo): float/piyasa değeri/ülke kontrolü yapılamadı")
    ulke = info.get("country")
    if ulke in RISK_ULKELER:
        uyari.append(f"{RISK_ULKELER[ulke]} merkezli (SEC/Nasdaq manipülasyon taramasının odağı)")
    fl = info.get("floatShares")
    if isinstance(fl, (int, float)) and 0 < fl < 5_000_000:
        uyari.append(f"çok düşük float (~{fl/1e6:.1f}M adet): ani sıçrama ve işlem durdurma riski")
    mc = info.get("marketCap")
    if isinstance(mc, (int, float)) and mc > 0:
        if mc < 5_000_000:
            kritik.append(f"piyasa değeri ~{mc/1e6:.1f}M$ (5M$ altı: Nasdaq silme eşiği; Yahoo verisi, doğrula)")
        elif mc < 25_000_000:
            uyari.append(f"çok küçük piyasa değeri ~{mc/1e6:.0f}M$")
    try:
        if t is not None:
            sp = t.splits
            for tarih, oran in sp.items():
                gun = (pd.Timestamp.now(tz=tarih.tz) - tarih).days if getattr(tarih, "tz", None) else (pd.Timestamp.now() - tarih).days
                if 0 < oran < 1 and gun <= 365:
                    uyari.append(f"{gun} gün önce 1:{round(1/oran)} reverse split (Nasdaq: sonrasında tolerans yok)")
    except Exception:
        pass
    if fiyat is not None and fiyat < 1:
        uyari.append("1 $ altı (Nasdaq minimum teklif şartı: silinme/reverse split riski)")
    return kritik, uyari


def risk_ekle(adaylar, durdurmalar):
    for a in adaylar:
        a["risk_kritik"], a["risk_uyari"] = risk_bayraklari(a["sembol"], a.get("fiyat"), durdurmalar)
        time.sleep(0.3)


def risk_satiri(a):
    l = risk_listesi(a)
    return ("\n" + "\n".join(l)) if l else ""


def bayat_mi(sembol, bugun_str, gecmis):
    sinir = (datetime.strptime(bugun_str, "%Y-%m-%d") - timedelta(days=BAYAT_GUN)).strftime("%Y-%m-%d")
    onceki = [d for d in gecmis.get(sembol, []) if sinir <= d < bugun_str]
    return len(onceki) >= BAYAT_MAX


def net_hesap(giris, stop, hedef):
    adet = math.floor(SERMAYE / giris)
    if adet < 1:
        return 0, 0.0, 0.0
    net_risk = adet * (giris - stop) + 2 * KOMISYON
    net_odul = adet * (hedef - giris) - 2 * KOMISYON
    return adet, net_odul, net_risk


def haber_sinifi(haberler, an=None):
    """haberler: [(zaman, baslik, haberdeki hisse sayisi)]. Yalniz "an"dan onceki haberlere bakar. Donus: (sinif, baslik).
    En fazla 3 hisseyi anan haber sirkete ozeldir; "bugun yukselen 12 hisse" gibi listeler sebep sayilmaz."""
    once = [x for x in haberler if (an is None or x[0] < an) and not HABER_REKLAM.search(x[1])]
    ozel = [x[1] for x in once if x[2] <= 3]
    for sinif, kalip in (("ozel-kotu", HABER_KOTU), ("ozel-iyi", HABER_IYI)):
        bulunan = [t for t in ozel if kalip.search(t)]
        if bulunan:
            return sinif, bulunan[-1]
    return ("ozel-diger", ozel[-1]) if ozel else ("liste", once[-1][1]) if once else ("yok", "")


def haberleri_tara(n=None):
    """Onceki kapanistan bu yana cikan BUTUN piyasa haberleri (Alpaca/Benzinga): {sembol: [(zaman, baslik, hisse sayisi)]}."""
    n = n or et_simdi()
    gun = next((n - timedelta(days=i) for i in range(1, 8) if kapanis_dk(n - timedelta(days=i))), n - timedelta(days=1))
    bas = gun.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=kapanis_dk(gun) or 960)
    prm, sonuc, sayi = {"start": bas.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": 50, "sort": "asc"}, {}, 0
    for _ in range(80):
        r = requests.get(ALPACA_HABER, params=prm, headers={"APCA-API-KEY-ID": ALPACA_KEY, "APCA-API-SECRET-KEY": ALPACA_SECRET}, timeout=30)
        r.raise_for_status()
        j = r.json()
        for h in j.get("news") or []:
            sayi += 1
            for s in h.get("symbols") or []:
                sonuc.setdefault(s, []).append((h["created_at"], h.get("headline") or "", len(h["symbols"])))
        if not j.get("next_page_token"):
            break
        prm["page_token"] = j["next_page_token"]
    print(f"HABER TARAMASI: {bas:%d.%m %H:%M} ET'den beri {sayi} haber, {len(sonuc)} hisse")
    return sonuc


def haber_basligi(sembol):
    try:
        for n in (yf.Ticker(sembol).news or [])[:3]:
            c = n.get("content") if isinstance(n, dict) else None
            t = (c or n).get("title") if isinstance(c or n, dict) else None
            if t:
                return str(t)[:110]
    except Exception:
        pass
    return None


def premarket_olc(grup, onceki_kapanis, bugun_et):
    """5 dk premarket+seans verisinden bugunun premarket olcumlerini cikarir."""
    sonuc = {}
    d = None
    for deneme in range(2):
        try:
            d = yf.download(grup, period="2d", interval="5m", prepost=True, group_by="ticker",
                            auto_adjust=True, threads=True, progress=False)
            break
        except Exception as e:
            print("premarket indirme hatasi:", e)
            time.sleep(5)
    if d is None or len(d) == 0:
        return sonuc
    for s in grup:
        try:
            x = d[s] if isinstance(d.columns, pd.MultiIndex) else d
            x = x.dropna(subset=["Close"])
            if x.empty:
                continue
            idx = x.index.tz_convert("America/New_York") if x.index.tz is not None else x.index
            x = x[idx.strftime("%Y-%m-%d") == bugun_et]
            if x.empty:
                continue
            fiyat = float(x["Close"].iloc[-1])
            hacim = float(x["Volume"].sum())
            sonuc[s] = {
                "fiyat": fiyat, "hacim": hacim, "dolar": fiyat * hacim,
                "yuksek": float(x["High"].max()), "dusuk": float(x["Low"].min()),
                "gap": (fiyat / onceki_kapanis[s] - 1) * 100,
            }
        except Exception:
            pass
    return sonuc


def aylik_degisim(sembol):
    try:
        h = yf.Ticker(sembol).history(period="2mo", interval="1d", auto_adjust=True)
        c = h["Close"].dropna()
        if len(c) >= 20:
            return round((float(c.iloc[-2]) / float(c.iloc[-21 if len(c) > 21 else 0]) - 1) * 100)
    except Exception:
        pass
    return None


def uyari_kaydet(adaylar, an=None):
    """Radar / momentum / erken uyarilari: gece secimi (secim.py) sonucunu olcsun diye saatiyle saklanir."""
    if not adaylar:
        return
    n = et_simdi()
    yol, gun = os.path.join(DURUM_DIR, "uyari_gecmis.json"), n.strftime("%Y-%m-%d")
    g = json_oku(yol, {})
    liste = g.setdefault(gun, [])
    bilinen = {(x["sembol"], x["tur"]) for x in liste}
    for a in adaylar:
        if (a["sembol"], a["tur"]) not in bilinen:
            liste.append(dict({k: a[k] for k in ("sembol", "tur", "giris", "stop", "hedef")}, an=an or n.strftime("%H:%M")))
    for eski in sorted(g)[:-60]:
        del g[eski]
    json_yaz(yol, g)


def tur_durumu(tur):
    """Gece seciminin bu uyari turu icin karari ve son istatistigi: ("aktif" | "ogrenme" | "pasif", {...})."""
    s = json_oku(os.path.join(DURUM_DIR, "secim.json"), {})
    return (s.get("durum") or {}).get(tur, "ogrenme"), ((s.get("istatistik") or {}).get(tur) or {}).get("genel") or {}


def kapali_notu(ist):
    return (f"Bu uyarı şu an KAPALI: son {ist.get('islem', 0)} işlemde isabet %{ist.get('isabet', 0)}, ortalama "
            f"{ist.get('ort', 0):+.2f} $ ({SERMAYE:.0f} $, komisyon ve alış-satış farkıyla). Ölçülmeye devam ediyor; sonuçlar düzelirse kendiliğinden açılır.")


DENEME_NOTU = "🧪 DENEME: bu uyarının başarısı henüz ölçülüyor, kanıtlanmadı.\n"
# Geçmiş testte zarar eden türler: canlı sonuç iyi görünse de "aktif" olamaz (geri_test7, 2026 yılı, komisyon + %0,5 kayma)
GECMIS_TEST = {"radar": {"islem": 248, "isabet": 30, "ort": -7.00},
               # geri_test17: 2025-2026, botun kendi motoru ve cikislari, 200 $; masrafsiz ortalama hepsinde ~%0
               "kirilim": {"islem": 1899, "isabet": 17, "ort": -4.91}, "acilis": {"islem": 1705, "isabet": 15, "ort": -4.86},
               "sikisma": {"islem": 1108, "isabet": 15, "ort": -4.93}, "ani": {"islem": 719, "isabet": 24, "ort": -4.49}}
CUZDAN_TEST = {"islem": 745, "isabet": 19, "ort": -4.54}      # ayni test, yalniz cuzdanin alacagi sinyaller (docs/index.html ile ayni)


def gecmis_notu(tur):
    g = GECMIS_TEST.get(tur)
    return (f"⚠️ 1 yıllık testte bu plan ZARAR ETTİRDİ: {g['islem']} işlem, %{g['isabet']} kârlı, ortalama {g['ort']:+.2f} $. "
            "Yalnız izle, alma.\n") if g else ""


def mod_radar():
    """Premarket'te %15+ yukari giden, hacimli, 0,30-5$ hisseleri bulur (diger botlarin gosterdigi gap hisseleri)."""
    semboller = nasdaq_sembolleri()
    hafif = hafif_veri(semboller)
    bugun_et = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    onceki, ort_hacim = {}, {}
    for s, x in hafif.items():
        try:
            gun = x[x.index.strftime("%Y-%m-%d") < bugun_et].dropna(subset=["Close"])
            if gun.empty:
                continue
            f = float(gun["Close"].iloc[-1])
            h = float(gun["Volume"].mean())
            if RADAR_FIYAT_MIN <= f <= RADAR_FIYAT_MAX and h >= RADAR_MIN_ORT_HACIM:
                onceki[s] = f
                ort_hacim[s] = h
        except Exception:
            pass
    olcumler = {}
    liste = list(onceki)
    kaynak, kaynak_not, son_bar = "Yahoo", "", None
    if alpaca_var():
        hatalar = []
        for i in range(0, len(liste), 100):
            res, hata, sb = alpaca_premarket(liste[i:i + 100], onceki, bugun_et)
            olcumler.update(res)
            if hata:
                hatalar.append(hata)
                if "HTTP 4" in hata:      # anahtar/abonelik hatasi, tekrar denemenin anlami yok
                    break
            if sb and (son_bar is None or sb > son_bar):
                son_bar = sb
            time.sleep(0.4)
        if olcumler:
            kaynak = "Alpaca SIP (15 dk gecikmeli)"
            kaynak_not = f", en son bar {son_bar} ET" if son_bar else ""
        else:
            kaynak_not = " | Alpaca sonuc vermedi: " + (hatalar[0] if hatalar else "bar donmedi") + " -> Yahoo yedegi denendi"
    else:
        kaynak_not = " | ALPACA_KEY/ALPACA_SECRET bulunamadi -> Yahoo"
    if not olcumler:
        for i in range(0, len(liste), 150):
            olcumler.update(premarket_olc(liste[i:i + 150], onceki, bugun_et))
            time.sleep(1)
        kaynak = "Yahoo"
    adaylar = []
    for s, o in olcumler.items():
        if not (RADAR_FIYAT_MIN <= o["fiyat"] <= RADAR_FIYAT_MAX):
            continue
        if o["gap"] < RADAR_MIN_GAP or o["hacim"] < RADAR_MIN_PM_HACIM or o["dolar"] < RADAR_MIN_PM_DOLAR:
            continue
        if o["fiyat"] < o["yuksek"] * 0.90:      # zirveden %10'dan fazla geri vermis, zayif
            continue
        giris = yuv(o["yuksek"] * 1.005)
        stop = yuv(max(o["dusuk"], giris * 0.92), giris)
        hedef = yuv(giris + 2 * (giris - stop), giris)
        adet, net_odul, net_risk = net_hesap(giris, stop, hedef)
        if adet < 1 or net_odul <= 0 or net_odul / net_risk < 0.8:
            continue
        adaylar.append({
            "sembol": s, "tur": "radar", "fiyat": yuv(o["fiyat"]), "giris": giris, "kirilim": yuv(o["yuksek"], giris), "stop": stop, "hedef": hedef,
            "adet": adet, "gap": round(o["gap"], 1), "pm_hacim": int(o["hacim"]), "pm_dolar": int(o["dolar"]),
            "xhacim": round(o["hacim"] / max(ort_hacim[s], 1), 1), "net_odul": round(net_odul, 2),
            "net_risk": round(net_risk, 2), "ort_hacim": int(ort_hacim[s]),
            "uyari_gonderildi": False, "kirilim_gonderildi": False,
        })
    adaylar.sort(key=lambda x: (x["pm_dolar"], x["gap"]), reverse=True)
    adaylar = adaylar[:MAX_RADAR * 2]
    risk_ekle(adaylar, nasdaq_durdurmalar())
    adaylar.sort(key=lambda x: (len(x["risk_kritik"]) > 0, -x["pm_dolar"]))
    adaylar = adaylar[:MAX_RADAR]
    for a in adaylar:
        a["ay"] = aylik_degisim(a["sembol"])
        a["haber"] = haber_basligi(a["sembol"])

    bugun = simdi().strftime("%Y-%m-%d")
    kayit = json_oku(ADAY_DOSYA, {"tarih": "", "adaylar": []})
    mevcut = [a for a in kayit.get("adaylar", []) if a.get("tur") != "radar"] if kayit.get("tarih") == bugun else []
    json_yaz(ADAY_DOSYA, {"tarih": bugun, "adaylar": mevcut + adaylar})
    uyari_kaydet(adaylar)

    tarih = tr_zaman()
    durum, ist = tur_durumu("radar")
    if adaylar and durum == "pasif":
        mesaj = f"🔥 RADAR · {tarih}\n{len(adaylar)} hisse bulundu ama gösterilmiyor. {kapali_notu(ist)}"
    elif adaylar:
        mesaj = ((DENEME_NOTU if durum == "ogrenme" else "") + gecmis_notu("radar") + f"🔥 RADAR · {tarih}\nPremarket'te hareketli {len(adaylar)} hisse ({len(olcumler)} hisse ölçüldü)\n\n"
                 + "\n\n━━━━━━━━━━\n".join(aday_blogu(i, a) for i, a in enumerate(adaylar))
                 + f"\n\n⚠️ Bunlar çoğunlukla mikro-kap ve haberle şişmiş hisselerdir, açılıştan sonra geri verebilir. "
                   f"Ölçüm kuralı: seansta giriş seviyesi aşılırsa alınmış, gün sonunda satılmış sayılır.")
    else:
        mesaj = (f"🔥 RADAR · {tarih}\nŞu an kriterlere uyan hisse yok ({len(olcumler)} hisse ölçüldü).\n"
                 f"Kriter: premarket %{RADAR_MIN_GAP:.0f}+ yükseliş, {RADAR_MIN_PM_HACIM:,}+ adet hacim, fiyat {RADAR_FIYAT_MIN}–{RADAR_FIYAT_MAX} $.")
    if not olcumler:
        mesaj += "\n⚠️ Premarket verisi gelmedi (seans henüz açılmamış veya veri sorunu)."
    mesaj += f"\n\n🔌 Veri: {kaynak}{kaynak_not}"
    bildir(mesaj + FOOTER, "Nasdaq RADAR", "high", "fire")


def tum_abd_sembolleri():
    """Nasdaq + NYSE + NYSE American hisseleri (ETF, test, varant, hak, unit ve imtiyazli haric)."""
    haric = re.compile(r"warrant|right|\bunit|preferred|depositary|notes due", re.I)
    kaynaklar = [("nasdaqlisted.txt", 0, 1, None, 3, 6, None),
                 ("otherlisted.txt", 0, 1, 2, 6, 4, {"N": "NYSE", "A": "NYSE American"})]
    cikti = {}
    for dosya, i_s, i_ad, i_borsa, i_test, i_etf, borsalar in kaynaklar:
        try:
            satirlar = requests.get(f"https://www.nasdaqtrader.com/dynamic/symdir/{dosya}", timeout=30).text.splitlines()
        except Exception as e:
            print("sembol listesi alinamadi:", dosya, e)
            continue
        for satir in satirlar[1:]:
            p = satir.split("|")
            if len(p) < 7 or satir.startswith("File Creation"):
                continue
            s = p[i_s]
            if p[i_test] == "Y" or p[i_etf] == "Y" or not (s.isalpha() and 1 <= len(s) <= 5) or haric.search(p[i_ad]):
                continue
            if borsalar is None:
                cikti[s] = "Nasdaq"
            elif p[i_borsa] in borsalar:
                cikti[s] = borsalar[p[i_borsa]]
    return cikti


def momentum_olc(semboller, bugun_et, gecen_dk):
    """Gunluk barlardan bugunun degisim, hacim ve zirve olcumleri. Bugunun mumu seans icinde kismidir."""
    pay = min(max(gecen_dk / 390, 0.08), 1.0)          # beklenen hacim payi (ilk dakikalarda asiri buyumesin)
    sonuc = {}
    for i in range(0, len(semboller), 300):
        grup = semboller[i:i + 300]
        for s, x in _ayir(_indir(grup, "1mo"), grup).items():
            try:
                x = x.dropna(subset=["Close"])
                tarih = x.index.strftime("%Y-%m-%d")
                bugun, once = x[tarih == bugun_et], x[tarih < bugun_et]
                if bugun.empty or len(once) < 5:
                    continue
                b = bugun.iloc[-1]
                onceki = float(once["Close"].iloc[-1])
                ort = float(once["Volume"].tail(20).mean())
                fiyat, hacim, zirve = float(b["Close"]), float(b["Volume"]), float(b["High"])
                if onceki <= 0 or ort <= 0 or fiyat <= 0:
                    continue
                sonuc[s] = {"fiyat": fiyat, "acilis": float(b["Open"]), "zirve": zirve, "dip": float(b["Low"]),
                            "hacim": hacim, "dolar": fiyat * hacim, "ort_hacim": ort,
                            "degisim": (fiyat / onceki - 1) * 100, "rvol": hacim / (ort * pay)}
            except Exception:
                pass
        time.sleep(1)
    return sonuc


def momentum_secim(olcumler, borsalar):
    adaylar = []
    for s, o in olcumler.items():
        if not (MOMENTUM_FIYAT_MIN <= o["fiyat"] <= MOMENTUM_FIYAT_MAX):
            continue
        if o["degisim"] < MOMENTUM_MIN_DEGISIM or o["rvol"] < MOMENTUM_MIN_RVOL or o["dolar"] < MOMENTUM_MIN_DOLAR:
            continue
        giris = yuv(o["zirve"] * 1.005)                     # gun ici zirvenin kirilmasi
        stop = yuv(max(o["dip"], giris * 0.90), giris)
        hedef = yuv(giris + 2 * (giris - stop), giris)
        adet, net_odul, net_risk = net_hesap(giris, stop, hedef)
        if adet < 1 or net_odul <= 0:
            continue
        adaylar.append({
            "sembol": s, "tur": "momentum", "borsa": borsalar.get(s, "?"), "fiyat": yuv(o["fiyat"]),
            "giris": giris, "kirilim": yuv(o["zirve"], giris), "stop": stop, "hedef": hedef, "adet": adet,
            "degisim": round(o["degisim"], 1), "zirve": yuv(o["zirve"]),
            "zirveden": round((1 - o["fiyat"] / o["zirve"]) * 100, 1), "rvol": round(o["rvol"], 1),
            "dolar": int(o["dolar"]), "ort_hacim": int(o["ort_hacim"]),
            "net_odul": round(net_odul, 2), "net_risk": round(net_risk, 2),
            "uyari_gonderildi": False, "kirilim_gonderildi": False,
        })
    adaylar.sort(key=lambda x: x["dolar"], reverse=True)
    return adaylar


def mod_momentum():
    """Seans icinde sert yukselen, hacmi patlamis hisseler (Nasdaq + NYSE). Sadece yeni bulunanlari bildirir."""
    n = et_simdi()
    bugun_et = n.strftime("%Y-%m-%d")
    gecen_dk = max(_dakika(n) - 570, 0)
    borsalar = tum_abd_sembolleri()
    olcumler = momentum_olc(list(borsalar), bugun_et, gecen_dk)
    print(f"momentum: {len(borsalar)} sembol, {len(olcumler)} olcum")
    adaylar = momentum_secim(olcumler, borsalar)
    yeni_adaylari_bildir(adaylar, MAX_MOMENTUM, len(olcumler), "🚀 MOMENTUM", "Seansta sert yükselen",
                         "⚠️ Bu hisseler zaten sert yükseldi; çoğu zirveden hızla geri verir. Giriş sadece gün içi zirve "
                         "hacimle kırılırsa; kovalama. Kırılım kontrolü bu hisseleri de izler.",
                         "Nasdaq MOMENTUM", "rocket")


def yeni_adaylari_bildir(adaylar, en_fazla, olculen, baslik, aciklama, uyari, ntfy_baslik, etiket):
    """Bugun daha once bildirilmemis adaylari risk kontrolunden gecirip bildirir ve kirilim takibine ekler."""
    bugun = simdi().strftime("%Y-%m-%d")
    kayit = json_oku(ADAY_DOSYA, {"tarih": "", "adaylar": []})
    mevcut = kayit.get("adaylar", []) if kayit.get("tarih") == bugun else []
    bilinen = {a["sembol"] for a in mevcut}
    tum_yeni = [a for a in adaylar if a["sembol"] not in bilinen]
    yeni = tum_yeni[:en_fazla * 2]
    if not yeni:
        print("yeni hisse yok, bildirim gonderilmedi")
        return
    risk_ekle(yeni, nasdaq_durdurmalar())
    yeni.sort(key=lambda x: (len(x["risk_kritik"]) > 0, -x["dolar"]))
    disarida = [a["sembol"] + (" 🚨" if a["risk_kritik"] else "") for a in yeni[en_fazla:]]
    disarida += [a["sembol"] for a in tum_yeni[en_fazla * 2:]]
    yeni = yeni[:en_fazla]
    for a in yeni:
        a["haber"] = haber_basligi(a["sembol"])
    json_yaz(ADAY_DOSYA, {"tarih": bugun, "adaylar": mevcut + yeni})
    uyari_kaydet(yeni)
    durum, _ = tur_durumu(yeni[0]["tur"])
    if not telefona_gider(yeni[0]["tur"], durum) and not elle_calisma():
        print(f"{ntfy_baslik}: tur kapali, bildirim gonderilmedi, olculmeye devam ediyor")
        return
    mesaj = ((DENEME_NOTU if durum == "ogrenme" else "") + f"{baslik} · {tr_zaman()}\n{aciklama} {len(yeni)} yeni hisse ({olculen} hisse ölçüldü)\n\n"
             + "\n\n━━━━━━━━━━\n".join(aday_blogu(i, a) for i, a in enumerate(yeni)) + "\n\n" + uyari)
    if disarida:
        mesaj += "\n\n➕ Kriterlere uyan diğerleri (🚨 = kritik risk): " + ", ".join(disarida[:15])
    bildir(mesaj + FOOTER, ntfy_baslik, "high", etiket)


# ---------------- ERKEN MOMENTUM ----------------
def gunluk_ozet(semboller, bugun_et):
    """Onceki gunun kapanisi/zirvesi, 20 gunluk ortalama hacim (bugun haric) ve bugunun (kismi) gunluk mumu."""
    sonuc = {}
    for i in range(0, len(semboller), 300):
        grup = semboller[i:i + 300]
        for s, x in _ayir(_indir(grup, "1mo"), grup).items():
            try:
                x = x.dropna(subset=["Close"])
                t = x.index.strftime("%Y-%m-%d")
                once, bug = x[t < bugun_et], x[t == bugun_et]
                if len(once) < 5:
                    continue
                sonuc[s] = {"onceki": float(once["Close"].iloc[-1]), "onceki_yuksek": float(once["High"].iloc[-1]),
                            "ort_hacim": float(once["Volume"].tail(20).mean()),
                            "oynaklik": float(((once["High"] / once["Low"] - 1) * 100).tail(20).median()),
                            "bugun": (bug.iloc[-1] if len(bug) else None)}
            except Exception:
                pass
        time.sleep(1)
    return sonuc


def gun_ici_barlar(semboller, bugun_et):
    """Bugunun 5 dk barlari (premarket dahil), ET saatiyle."""
    sonuc = {}
    for i in range(0, len(semboller), 150):
        grup, d = semboller[i:i + 150], None
        for deneme in range(2):
            try:
                d = yf.download(grup, period="1d", interval="5m", prepost=True, group_by="ticker",
                                auto_adjust=True, threads=True, progress=False)
                break
            except Exception as e:
                print("5 dk indirme hatasi:", e)
                time.sleep(5)
        for s, x in _ayir(d, grup).items():
            try:
                x = x.dropna(subset=["Close"])
                x.index = x.index.tz_convert(ET) if x.index.tz is not None else x.index.tz_localize(ET)
                x = x[x.index.strftime("%Y-%m-%d") == bugun_et]
                if len(x):
                    sonuc[s] = x
            except Exception:
                pass
        time.sleep(1)
    return sonuc


def erken_degerlendir(x, g, an, neden=False):
    """Hareketin basini arar. x: bugunun 5 dk barlari, g: gunluk ozet, an: degerlendirme ani (ET).
    Sadece 'an'dan once kapanmis barlar kullanilir (sinamada gelecege bakmaz). Uyarsa olcumler, yoksa None
    (neden=True ise uymayan kuralin adi)."""
    red = (lambda m: m) if neden else (lambda m: None)
    x = x[x.index + pd.Timedelta(minutes=5) <= an]
    acilis = an.replace(hour=9, minute=30, second=0, microsecond=0)
    pm, sn = x[x.index < acilis], x[x.index >= acilis]
    if len(sn) < 4:
        return red("seans bari az")
    fiyat, onceki = float(sn["Close"].iloc[-1]), g["onceki"]
    degisim = (fiyat / onceki - 1) * 100
    if not (ERKEN_DEGISIM_MIN <= degisim <= ERKEN_DEGISIM_MAX) or not (MOMENTUM_FIYAT_MIN <= fiyat <= MOMENTUM_FIYAT_MAX):
        return red("degisim/fiyat bandi")
    gecen = (an - acilis).total_seconds() / 60
    hacim = float(sn["Volume"].sum())
    dolar = float((sn["Close"] * sn["Volume"]).sum())
    rvol = hacim / max(g["ort_hacim"] * min(max(gecen / 390, 0.08), 1.0), 1)
    if rvol < ERKEN_MIN_RVOL or dolar < ERKEN_MIN_DOLAR:
        return red("hacim (rvol/dolar)")
    son3, onceki_bar = sn.tail(3), sn.iloc[:-3]
    ort_bar = float(onceki_bar["Volume"].mean())
    if ort_bar <= 0 or float(son3["Volume"].mean()) < ERKEN_SON_HACIM_KAT * ort_bar:
        return red("son 15 dk hacim patlamasi yok")
    if fiyat <= float(sn["Close"].iloc[-4]):          # son 15 dakikada yukselmemis
        return red("son 15 dk yukselmemis")
    zirve = float(sn["High"].max())
    if fiyat < zirve * (1 - ERKEN_ZIRVE_YAKIN):
        return red("zirveden uzak")
    pm_zirve = float(pm["High"].max()) if len(pm) else 0.0
    seviye = max(g["onceki_yuksek"], pm_zirve)
    if fiyat <= seviye:
        return red("dunku/premarket zirve gecilmedi")
    return {"fiyat": fiyat, "degisim": degisim, "rvol": rvol, "dolar": dolar, "zirve": zirve,
            "son15": (fiyat / float(sn["Close"].iloc[-4]) - 1) * 100,
            "son_hacim_kat": float(son3["Volume"].mean()) / ort_bar,
            "seviye": seviye, "seviye_ad": "premarket zirvesi" if pm_zirve > g["onceki_yuksek"] else "dünkü zirve",
            "dip6": float(sn["Low"].tail(6).min()), "ort_hacim": g["ort_hacim"]}


def erken_aday(s, o, borsa):
    giris = yuv(max(o["zirve"], o["fiyat"]) * 1.003, o["fiyat"])
    stop = yuv(max(o["dip6"], giris * 0.93), giris)
    hedef = yuv(giris + 2 * (giris - stop), giris)
    adet, net_odul, net_risk = net_hesap(giris, stop, hedef)
    if adet < 1 or net_odul <= 0:
        return None
    return {"sembol": s, "tur": "erken", "borsa": borsa, "fiyat": yuv(o["fiyat"]), "giris": giris,
            "kirilim": yuv(o["zirve"], giris), "stop": stop, "hedef": hedef, "adet": adet,
            "degisim": round(o["degisim"], 1), "son15": round(o["son15"], 1), "rvol": round(o["rvol"], 1),
            "son_hacim_kat": round(o["son_hacim_kat"], 1), "seviye": yuv(o["seviye"], giris), "seviye_ad": o["seviye_ad"],
            "zirve": yuv(o["zirve"]), "dolar": int(o["dolar"]), "ort_hacim": int(o["ort_hacim"]),
            "net_odul": round(net_odul, 2), "net_risk": round(net_risk, 2),
            "uyari_gonderildi": False, "kirilim_gonderildi": False}


def erken_on_eleme(gunluk, esik=None):
    """Bugun gun icinde en az %5 yukseligi gormus, fiyat bandindaki hisseler (5 dk veri sadece bunlar icin indirilir)."""
    esik = ERKEN_DEGISIM_MIN if esik is None else esik
    liste = []
    for s, g in gunluk.items():
        b = g["bugun"]
        if b is None:
            continue
        try:
            if float(b["High"]) >= g["onceki"] * (1 + esik / 100) and MOMENTUM_FIYAT_MIN <= float(b["Close"]) <= MOMENTUM_FIYAT_MAX * 1.3:
                liste.append((float(b["Close"]) * float(b["Volume"]), s))
        except Exception:
            pass
    return [s for _, s in sorted(liste, reverse=True)]


def mod_erken():
    """Yukselmeye yeni baslayan hisseler: bugun %5-20, son 15 dk hacim patlamasi, zirvede, dunku/premarket zirveyi geciyor."""
    n = et_simdi()
    bugun_et = n.strftime("%Y-%m-%d")
    borsalar = tum_abd_sembolleri()
    gunluk = gunluk_ozet(list(borsalar), bugun_et)
    aday_liste = erken_on_eleme(gunluk)[:400]
    barlar = gun_ici_barlar(aday_liste, bugun_et)
    print(f"erken: {len(borsalar)} sembol, {len(gunluk)} gunluk, {len(aday_liste)} on eleme, {len(barlar)} gun ici")
    adaylar = []
    for s, x in barlar.items():
        o = erken_degerlendir(x, gunluk[s], n)
        a = erken_aday(s, o, borsalar.get(s, "?")) if o else None
        if a:
            adaylar.append(a)
    adaylar.sort(key=lambda a: a["dolar"], reverse=True)
    yeni_adaylari_bildir(adaylar, MAX_ERKEN, len(gunluk), "🌱 ERKEN MOMENTUM", "Yükselmeye yeni başlayan",
                         "⚠️ Hareketin başı yakalanmaya çalışıldı; erken sinyallerin bir kısmı birkaç dakikada söner. "
                         "Giriş sadece gün içi zirve hacimle kırılırsa; stop olmadan girme.",
                         "Nasdaq ERKEN", "seedling")


def mod_erken_sina():
    """Bugunun verisiyle sinama: seans boyunca her 5 dakikada erken kurallarini uygular (sadece o ana kadarki
    barlarla), her hissenin ilk sinyalinden sonra ne oldugunu yazar. Bildirim gondermez."""
    n = et_simdi()
    bugun_et = n.strftime("%Y-%m-%d")
    borsalar = tum_abd_sembolleri()
    gunluk = gunluk_ozet(list(borsalar), bugun_et)
    aday_liste = erken_on_eleme(gunluk)
    barlar = gun_ici_barlar(aday_liste[:600], bugun_et)
    print(f"SINA: {len(gunluk)} hisse, gun icinde %{ERKEN_DEGISIM_MIN:.0f}+ goren {len(aday_liste)}, 5 dk verisi {len(barlar)}")
    acilis = n.replace(hour=9, minute=50, second=0, microsecond=0)
    anlar = []
    t = acilis
    while t <= n - pd.Timedelta(minutes=30):
        anlar.append(t)
        t += pd.Timedelta(minutes=5)
    sinyaller = []
    for s, x in barlar.items():
        for an in anlar:
            o = erken_degerlendir(x, gunluk[s], an)
            if not o:
                continue
            a = erken_aday(s, o, borsalar.get(s, "?"))
            if not a:
                break
            sonra = x[(x.index >= an) & (x.index < an.replace(hour=16, minute=0))]
            if sonra.empty:
                break
            giris = float(sonra["Open"].iloc[0])           # sinyalden sonraki barin acilisi
            sonuc, cikis = "acik", float(sonra["Close"].iloc[-1])
            for _, r in sonra.iterrows():
                if float(r["Low"]) <= a["stop"]:
                    sonuc, cikis = "stop", min(float(r["Open"]), a["stop"]); break
                if float(r["High"]) >= a["hedef"]:
                    sonuc, cikis = "hedef", max(float(r["Open"]), a["hedef"]); break
            adet = max(1, math.floor(SERMAYE / giris))
            sinyaller.append({"s": s, "an": an.strftime("%H:%M"), "degisim": o["degisim"], "giris": giris,
                              "max": (float(sonra["High"].max()) / giris - 1) * 100,
                              "min": (float(sonra["Low"].min()) / giris - 1) * 100,
                              "son": (float(sonra["Close"].iloc[-1]) / giris - 1) * 100,
                              "sonuc": sonuc, "kz": adet * (cikis - giris) - 2 * KOMISYON})
            break
    # gun icinde %20+ yapanlar: %5'i ilk gectikleri anda hangi kural engelledi?
    for s_, x in barlar.items():
        sn = x[x.index >= n.replace(hour=9, minute=30, second=0, microsecond=0)]
        on = gunluk[s_]["onceki"]
        if sn.empty or float(sn["High"].max()) < on * 1.2 or s_ in {r["s"] for r in sinyaller}:
            continue
        ust5 = sn[sn["High"] >= on * 1.05]
        t5 = ust5.index[0] + pd.Timedelta(minutes=5)
        nedenler = []
        for an in [t5 + pd.Timedelta(minutes=5 * k) for k in range(0, 7)]:
            nedenler.append(str(erken_degerlendir(x, gunluk[s_], an, neden=True)))
        zirve_an = sn["High"].idxmax().strftime("%H:%M")
        print(f"KACAN {s_:<6} gun ici en yuksek {(float(sn['High'].max()) / on - 1) * 100:+.0f}% ({zirve_an}), "
              f"%5'i {ust5.index[0].strftime('%H:%M')}'de gecti; sonraki 30 dk engel: {' | '.join(dict.fromkeys(nedenler))}")
    sinyaller.sort(key=lambda r: r["an"])
    print(f"SINA: {anlar[0].strftime('%H:%M') if anlar else '-'}-{anlar[-1].strftime('%H:%M') if anlar else '-'} ET arasi, "
          f"{len(sinyaller)} hisse sinyal verdi")
    for r in sinyaller:
        print(f"SINA {r['an']} {r['s']:<6} sinyalde {r['degisim']:+5.1f}%  giris {f2(r['giris'])}  sonra en yuksek {r['max']:+6.1f}%"
              f"  en dusuk {r['min']:+6.1f}%  simdi {r['son']:+6.1f}%  plan: {r['sonuc']:<5} {r['kz']:+6.2f}$")
    if sinyaller:
        k = len(sinyaller)
        print(f"SINA OZET: +%5 ve ustu goren {sum(r['max'] >= 5 for r in sinyaller)}/{k}, "
              f"+%10 ve ustu {sum(r['max'] >= 10 for r in sinyaller)}/{k}, simdi giristen yukarida {sum(r['son'] > 0 for r in sinyaller)}/{k}, "
              f"plan: hedef {sum(r['sonuc'] == 'hedef' for r in sinyaller)}, stop {sum(r['sonuc'] == 'stop' for r in sinyaller)}, "
              f"acik {sum(r['sonuc'] == 'acik' for r in sinyaller)}, toplam {sum(r['kz'] for r in sinyaller):+.2f}$")



# ---------------- CANLI MOD ----------------
def alpaca_paper(yontem, yol, **kw):
    h = {"APCA-API-KEY-ID": ALPACA_KEY, "APCA-API-SECRET-KEY": ALPACA_SECRET}
    r = requests.request(yontem, ALPACA_PAPER + yol, headers=h, timeout=20, **kw)
    if r.status_code >= 300:
        raise RuntimeError(f"Alpaca {yontem} {yol}: {r.status_code} {r.text[:200]}")
    return r.json() if r.text.strip() else {}


def _fyt(x):
    return round(x, 2) if x >= 1 else round(x, 4)


def sanal_dusus(bugun_kz=0.0):
    """Sanal sonuclarin (komisyonlu) 200 $'lik hesaba gore zirveden dususu, %. "devam" denince zirve o gunden yeniden sayilir."""
    para, zirve = sanal_para()
    return 100 * (1 - (para + min(bugun_kz, 0)) / zirve)


def sanal_para():
    """200 $ ile baslayan sanal hesabin bugunku parasi ve gordugu en yuksek deger (onceki gunlerin net sonuclariyla)."""
    bas = json_oku(os.path.join(DURUM_DIR, "risk.json"), {}).get("baslangic", "")
    bugun = et_simdi().strftime("%Y-%m-%d")
    para = zirve = SANAL_POZISYON_MAX
    for g, v in sorted(json_oku(os.path.join(DURUM_DIR, "sanal_alpaca.json"), {}).items()):
        if CUZDAN_BASLANGIC <= g < bugun:
            para += v["net"]
            zirve = max(zirve, para) if g >= bas else para     # "devam" zirveyi sifirlar, kaybedilen parayi geri getirmez
    return para, zirve


def mod_acil_durdur():
    """Acil durdurma (yalniz sanal hesap): emirleri iptal eder, pozisyonlari kapatir, hesabi yeni emre kapatir."""
    alpaca_paper("DELETE", "/v2/orders")
    kapandi = SanalHesap().hepsini_kapat() if alpaca_paper("GET", "/v2/positions") else True
    if kapandi:                                     # acik pozisyon varken kilitlenirse satis da yapilamaz
        alpaca_paper("PATCH", "/v2/account/configurations", json={"suspend_trade": True})
    bildir("🛑 ACİL DURDURMA\n" + ("Sanal hesapta açık işlem yok, yeni alım kapatıldı. Açmak için 'devam' işini başlat."
           if kapandi else "⚠️ Pozisyonlar kapanmadı (borsa kapalı olabilir), kilit KONMADI. Seans açılınca yeniden dene."),
           "Nasdaq RISK", "high", "octagonal_sign")


def mod_devam():
    """Acil durdurmayi ve dusus kilidini kaldirir; dusus bundan sonra bugunden baslayarak sayilir."""
    alpaca_paper("PATCH", "/v2/account/configurations", json={"suspend_trade": False})
    json_yaz(os.path.join(DURUM_DIR, "risk.json"), {"baslangic": et_simdi().strftime("%Y-%m-%d")})
    bildir("▶️ DEVAM\nSanal alım yeniden açık. Düşüş sınırı bugünden itibaren sayılıyor.", "Nasdaq RISK", "default", "arrow_forward")


class SanalHesap:
    """Sanal cuzdan (Alpaca paper): ayni anda tek hisse, stop ve hedef emirleriyle; satinca siradaki sinyale gecer.
    15:50'de hepsini kapatir, kapanista rapor yazar."""

    def __init__(self):
        self.aktif, self.kapatildi = False, False
        self.zirveler = {}            # pozisyon basina gorulen en yuksek fiyat (zaman stopu icin)
        self.eski_kapatildi = False
        self.eski_kz = {}             # onceki gunden kalip bugun kapatilan pozisyonlarin kar/zarari
        try:
            hesap = alpaca_paper("GET", "/v2/account")
            self.aktif = hesap.get("status") == "ACTIVE"
            print(f"SANAL hesap: {hesap.get('status')}, varlik {hesap.get('equity')} $")
        except Exception as e:
            print("SANAL hesap acilamadi:", e)

    def bugunku_alimlar(self):
        bas = et_simdi().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        emirler = alpaca_paper("GET", "/v2/orders", params={"status": "all", "after": bas, "limit": 500})
        return [e for e in emirler if e.get("side") == "buy"
                and (e.get("order_class") == "bracket" or str(e.get("client_order_id", "")).startswith("ani-"))]

    def ani_al(self, k, an):
        """Ani yukselis: 200 $'lik limit alim; dolunca bakim() %6 izleyen stop koyar."""
        alimlar = [e for e in self.bugunku_alimlar() if e.get("status") not in ("canceled", "expired", "rejected")]
        if len(alimlar) >= SANAL_ANI_MAX:
            print("SANAL: ani yukselis gunluk siniri dolu")
            return None
        if any(e["symbol"] == k["sembol"] for e in alimlar):
            return None
        bugun_sem = {e["symbol"] for e in alimlar}
        acik_poz = [p for p in alpaca_paper("GET", "/v2/positions") if p["symbol"] in bugun_sem]   # onceki gunden kalan sayilmaz
        if acik_poz or any(e.get("status") in ("new", "accepted", "partially_filled") for e in alimlar):
            print("SANAL: acik pozisyon/emir var, ayni anda tek islem")
            return None
        limit = _fyt(k["fiyat"] * 1.005)
        adet = int(min(SANAL_POZISYON_MAX, self.kalan_para()) // limit)
        if adet < 1:
            return None
        emir = alpaca_paper("POST", "/v2/orders", json={
            "symbol": k["sembol"], "qty": str(adet), "side": "buy", "type": "limit", "limit_price": str(limit),
            "time_in_force": "day", "client_order_id": f"ani-{k['sembol']}-{an.strftime('%H%M%S')}-{int(time.time()) % 100000}"})
        print("SANAL ANI ALIM", k["sembol"], adet, limit, emir.get("id"))
        return (f"🧪 Sanal hesapta alım emri: {adet} adet, en fazla {f2(limit)} $ (≈{adet * limit:,.0f} $), "
                f"dolunca %{SANAL_ANI_IZ:.0f} izleyen stop konacak")

    def izleyen_stop_koy(self):
        """Dolmus ani yukselis alimlarina (henuz satis emri yoksa) %6 izleyen stop satis emri koyar."""
        try:
            pozlar = alpaca_paper("GET", "/v2/positions")
            if not pozlar:
                return
            acik = alpaca_paper("GET", "/v2/orders", params={"status": "open", "limit": 200, "nested": "false"})
            satisi_olan = {e["symbol"] for e in acik if e.get("side") == "sell"}
            ani = {e["symbol"] for e in self.bugunku_alimlar() if str(e.get("client_order_id", "")).startswith("ani-")}
            for p in pozlar:
                sem = p["symbol"]
                if sem in ani and sem not in satisi_olan:
                    alpaca_paper("POST", "/v2/orders", json={
                        "symbol": sem, "qty": str(abs(int(float(p["qty"])))), "side": "sell", "type": "trailing_stop",
                        "trail_percent": str(SANAL_ANI_IZ), "time_in_force": "day"})
                    print("SANAL: izleyen stop konuldu", sem, p["qty"], f"%{SANAL_ANI_IZ}")
        except Exception as ex:
            print("izleyen stop hatasi:", repr(ex))

    def gun_kz(self):
        h = alpaca_paper("GET", "/v2/account")
        return float(h["equity"]) - float(h["last_equity"])

    def kalan_para(self):
        """Cuzdanda su an kullanilabilecek para: onceki gunler + bugun biten islemler (Midas komisyonu ve fiyat farki dusulmus)."""
        para, biten = sanal_para()[0], sum(float(e.get("filled_qty") or 0) > 0 for e in self.bugunku_alimlar())
        return para + (self.gun_kz() - biten * 2 * (MIDAS_KOMISYON + KAYMA * para) if biten else 0)

    def risk_kilidi(self):
        """Her alimdan once bakilir; hicbir sinyal bunu asamaz. Donus: engel nedeni ya da None.
        Hesap okunamazsa istisna cikar ve alim yapilmaz (supheliyse islem yok)."""
        h = alpaca_paper("GET", "/v2/account")
        if h.get("status") != "ACTIVE" or any(h.get(x) for x in ("trade_suspended_by_user", "trading_blocked", "account_blocked")):
            return "acil durdurma acik ya da hesap kapali"
        bugun = float(h["equity"]) - float(h["last_equity"])
        if bugun <= -SANAL_GUNLUK_ZARAR:
            return f"gunluk zarar siniri ({bugun:.2f} $)"
        dusus = sanal_dusus(bugun)
        if dusus >= SANAL_MAX_DUSUS:
            return f"zirveden %{dusus:.0f} dusus (sinir %{SANAL_MAX_DUSUS:.0f})"
        dolu = [p["symbol"] for p in alpaca_paper("GET", "/v2/positions")] + \
               [e["symbol"] for e in alpaca_paper("GET", "/v2/orders", params={"status": "open", "limit": 200}) if e.get("side") == "buy"]
        if dolu:
            return f"para dolu, elde/emirde: {', '.join(dolu)}"
        return None

    def dene(self, k, an):
        """Sinyal kurallara uyarsa bracket alim emri verir; bildirime eklenecek satiri dondurur."""
        dk = _dakika(an)
        kilit = self.risk_kilidi()
        if kilit:
            print("SANAL: RISK KILIDI,", kilit)
            return None
        if k["tur"] == "ani":
            return self.ani_al(k, an)
        if SANAL_SADECE_ANI or dk >= pozisyon_kapatma_dk(an) - 20:      # kapanisa cok az kaldi (yarim gun dahil)
            return None
        if k["tur"] == "kirilim":
            if not (SANAL_KIRILIM_PENCERE[0] <= dk < SANAL_KIRILIM_PENCERE[1]
                    and (k["dolar"] or 0) >= SANAL_KIRILIM_DOLAR and k["degisim"] >= SANAL_KIRILIM_DEGISIM):
                return None
        elif k["tur"] == "sikisma":
            if not (SANAL_SIKISMA_PENCERE[0] <= dk < SANAL_SIKISMA_PENCERE[1] and (k["dolar"] or 0) >= SANAL_SIKISMA_DOLAR):
                return None
        elif k["tur"] == "acilis":
            if not ((k["dolar"] or 0) >= SANAL_ACILIS_DOLAR and (k.get("yukselis") or 0) >= SANAL_ACILIS_YUKSELIS):
                return None
        elif k["tur"] == "haber":
            if not (570 <= dk):
                return None
        else:
            return None
        alimlar = self.bugunku_alimlar()
        if len(alimlar) >= SANAL_MAX_ISLEM:
            print("SANAL: gunluk islem siniri dolu")
            return None
        if any(e["symbol"] == k["sembol"] for e in alimlar):
            return None
        limit = _fyt(k["fiyat"] * 1.005)                   # en fazla %0,5 kaydirma
        stop, hedef = _fyt(k["stop"]), _fyt(k["hedef"])
        risk = limit - stop
        if risk <= 0 or hedef <= limit:
            return None
        adet = int(min(SANAL_POZISYON_MAX / limit, self.kalan_para() / limit, SANAL_RISK / risk))
        if adet < 1:
            return None
        hedef_kar = adet * (hedef - limit) - 2 * MIDAS_KOMISYON
        if hedef_kar < SANAL_MIN_HEDEF_KAR:
            print(f"SANAL: {k['sembol']} hedefte sadece {hedef_kar:.0f} $ kazandirir, islem acilmadi")
            return None
        emir = alpaca_paper("POST", "/v2/orders", json={
            "symbol": k["sembol"], "qty": str(adet), "side": "buy", "type": "limit", "limit_price": str(limit),
            "time_in_force": "day", "order_class": "bracket",
            "client_order_id": f"{k['tur']}-{k['sembol']}-{an.strftime('%H%M%S')}-{int(time.time()) % 100000}",
            "take_profit": {"limit_price": str(hedef)}, "stop_loss": {"stop_price": str(stop)}})
        print("SANAL ALIM", k["sembol"], adet, limit, stop, hedef, emir.get("id"))
        yol, gun = os.path.join(DURUM_DIR, "cuzdan_haber.json"), an.strftime("%Y-%m-%d")
        h = json_oku(yol, {})
        json_yaz(yol, {gun: {**h.get(gun, {}), k["sembol"]: [k.get("haber_sinif") or "yok", (k.get("haber") or "")[:140]]}})   # kapanis raporu icin
        return (f"🧪 Sanal hesapta alım emri: {adet} adet, en fazla {f2(limit)} $ (≈{adet * limit:,.0f} $), "
                f"stop {f2(stop)}, hedef {f2(hedef)} · risk ≈{adet * risk:.0f} $ · hedefte net ≈+{hedef_kar:.0f} $")

    def bakim(self, simdi_an):
        """5 dk icinde dolmayan alim emirlerini iptal eder; 15:50'de her seyi kapatir."""
        if not self.aktif:
            return
        if _dakika(simdi_an) >= pozisyon_kapatma_dk(simdi_an):
            if not self.kapatildi:
                self.hepsini_kapat()
            return
        if _dakika(simdi_an) >= 570 and not self.eski_kapatildi:
            self.eski_pozisyonlari_kapat()
        self.izleyen_stop_koy()
        self.basabas()
        self.zaman_stopu()
        for e in alpaca_paper("GET", "/v2/orders", params={"status": "open", "limit": 200}):
            ani = str(e.get("client_order_id", "")).startswith("ani-")
            if e.get("side") == "buy" and (e.get("order_class") == "bracket" or ani) and float(e.get("filled_qty") or 0) == 0:
                yas = (pd.Timestamp.now(tz="UTC") - pd.Timestamp(e["created_at"])).total_seconds()
                if yas > (120 if ani else 300):
                    alpaca_paper("DELETE", f"/v2/orders/{e['id']}")
                    print("SANAL: dolmayan alim emri iptal", e["symbol"])

    def hepsini_kapat(self, deneme=5):
        """Gun sonu: emirleri iptal edip pozisyonlari kapatir ve GERCEKTEN kapandigini dogrular.
        (18 Ara: iptal edilen bracket bacaklari beklenirken kapatma emri gecmedi, pozisyonlar acik kaldi.)"""
        for i in range(deneme):
            try:
                alpaca_paper("DELETE", "/v2/positions", params={"cancel_orders": "true"})
            except Exception as ex:
                print("SANAL: kapatma hatasi:", repr(ex))
            time.sleep(6)
            kalan = [p["symbol"] for p in alpaca_paper("GET", "/v2/positions")]
            if not kalan:
                self.kapatildi = True
                print(f"SANAL: gun sonu, tum pozisyonlar kapandi ({i + 1}. deneme)")
                return True
            print(f"SANAL: {i + 1}. denemede hala acik: {kalan}")
        return False

    def eski_pozisyonlari_kapat(self):
        """Onceki gunlerden kalan (bugun alinmamis) pozisyonlari seans acilinca kapatir."""
        self.eski_kapatildi = True
        try:
            bugun = {e["symbol"] for e in self.bugunku_alimlar()}
            for p in alpaca_paper("GET", "/v2/positions"):
                if p["symbol"] not in bugun:
                    self.eski_kz[p["symbol"]] = float(p.get("unrealized_intraday_pl") or 0)   # onceki kapanistan beri (onceki gun raporu kapanis degeriyle yazildi)
                    json_yaz(os.path.join(DURUM_DIR, "eski_kz.json"), {"tarih": et_simdi().strftime("%Y-%m-%d"), "kz": self.eski_kz})
                    alpaca_paper("DELETE", f"/v2/positions/{p['symbol']}", params={"cancel_orders": "true"})
                    print("SANAL: onceki gunden kalan pozisyon kapatildi", p["symbol"], p["qty"])
        except Exception as ex:
            print("SANAL: eski pozisyon kapatma hatasi:", repr(ex))

    def basabas(self):
        """Fiyat girisin 1R ustune ciktiysa stop girisin 1 kurus ustune cekilir: kazanan islem zarara donmez."""
        try:
            fiyatlar = {p["symbol"]: (float(p["avg_entry_price"]), float(p["current_price"]))
                        for p in alpaca_paper("GET", "/v2/positions")}
            if not fiyatlar:
                return
            emirler, gorulen = [], set()
            for nested in ("true", "false"):            # bacaklar bazen ust emrin icinde, bazen ayri listelenir
                for e in alpaca_paper("GET", "/v2/orders", params={"status": "open", "limit": 200, "nested": nested}):
                    for b in [e] + (e.get("legs") or []):
                        if b.get("id") not in gorulen:
                            gorulen.add(b.get("id")); emirler.append(b)
            for b in emirler:
                if (b.get("symbol") not in fiyatlar or b.get("type") != "stop" or b.get("side") != "sell"
                        or not b.get("stop_price")):
                    continue
                giris, son = fiyatlar[b["symbol"]]
                stop = float(b["stop_price"])
                yeni = _fyt(giris + 0.01)
                if stop < giris and son >= giris + SANAL_BASABAS_R * (giris - stop):
                    alpaca_paper("PATCH", f"/v2/orders/{b['id']}", json={"stop_price": str(yeni)})
                    print("SANAL: basabas stop", b["symbol"], stop, "->", yeni)
        except Exception as ex:
            print("basabas hatasi:", repr(ex))

    def zaman_stopu(self):
        """Hareket etmeyen islemden cik: alimdan SANAL_ZAMAN_STOP_DK dk sonra fiyat girisin 0,5R ustune hic
        cikmadiysa pozisyon (ve bekleyen hedef/stop emirleri) kapatilir; para olu hissede beklemez."""
        try:
            pozlar = {p["symbol"]: float(p["current_price"]) for p in alpaca_paper("GET", "/v2/positions")}
            if not pozlar:
                return
            bas = et_simdi().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
            simdi_utc = pd.Timestamp.now(tz="UTC")
            for e in alpaca_paper("GET", "/v2/orders", params={"status": "all", "after": bas, "limit": 500, "nested": "true"}):
                sem = e.get("symbol")
                if (sem not in pozlar or e.get("side") != "buy" or e.get("order_class") != "bracket"
                        or e.get("status") != "filled" or not e.get("filled_at")):
                    continue
                giris = float(e["filled_avg_price"])
                stoplar = [float(b["stop_price"]) for b in e.get("legs") or [] if b.get("type") == "stop" and b.get("stop_price")]
                if not stoplar or stoplar[0] >= giris:            # stop girise cekilmis: islem korunuyor, dokunma
                    continue
                r = giris - stoplar[0]
                yas_dk = (simdi_utc - pd.Timestamp(e["filled_at"])).total_seconds() / 60
                en_yuksek = self.zirveler.get(sem, giris)
                en_yuksek = max(en_yuksek, pozlar[sem])
                self.zirveler[sem] = en_yuksek
                if yas_dk >= SANAL_ZAMAN_STOP_DK and en_yuksek < giris + SANAL_ZAMAN_STOP_R * r:
                    alpaca_paper("DELETE", f"/v2/positions/{sem}", params={"cancel_orders": "true"})
                    print(f"SANAL: zaman stopu {sem}: {yas_dk:.0f} dk, en yuksek {en_yuksek} < {giris + SANAL_ZAMAN_STOP_R * r:.2f}")
        except Exception as ex:
            print("zaman stopu hatasi:", repr(ex))

    def emir_bilgisi(self):
        """Bugunun emirleri (bracket bacaklari dahil): id -> emir. Alinamazsa bos: rapor yine yazilir."""
        bas, cikti = et_simdi().replace(hour=0, minute=0, second=0, microsecond=0).isoformat(), {}
        try:
            for e in alpaca_paper("GET", "/v2/orders", params={"status": "all", "after": bas, "limit": 500, "nested": "true"}):
                for x in [e] + (e.get("legs") or []):
                    cikti[x["id"]] = x
        except Exception as ex:
            print("SANAL: emir bilgisi alinamadi:", repr(ex))
        return cikti

    @staticmethod
    def satis_nedeni(e, an):
        tip = e.get("type")
        if tip != "market":
            return {"limit": "hedef", "stop": "stop", "trailing_stop": "izleyen stop"}.get(tip, "bilinmiyor")
        t = pd.Timestamp(an).tz_convert(ET)
        return "gün sonu" if _dakika(t) >= pozisyon_kapatma_dk(t) else "hareketsiz kaldı"

    def rapor(self):
        """Bugunun dolan islemlerinden sembol basina kar/zarar, Midas komisyonu dusulmus. Durum dosyasina ekler."""
        tarih = et_simdi().strftime("%Y-%m-%d")
        dolumlar = alpaca_paper("GET", "/v2/account/activities/FILL", params={"date": tarih})
        sem, emirler = {}, self.emir_bilgisi()
        for d in dolumlar:
            x = sem.setdefault(d["symbol"], {"al": 0.0, "sat": 0.0, "al_adet": 0.0, "sat_adet": 0.0, "emir": set(), "kayan": 0.0})
            e = emirler.get(d.get("order_id"), {})
            if e.get("type") != "limit" or d["side"] == "buy":     # hedef satisi limit emirdir, kaymaz
                x["kayan"] += float(d["qty"]) * float(d["price"])
            if d["side"] == "buy":
                x["tur"] = str(e.get("client_order_id") or "").split("-")[0]
            else:
                x["neden"] = self.satis_nedeni(e, d.get("transaction_time"))
            tutar = float(d["qty"]) * float(d["price"])
            if d["side"] == "buy":
                x["al"] += tutar; x["al_adet"] += float(d["qty"])
            else:
                x["sat"] += tutar; x["sat_adet"] += float(d["qty"])
            x["emir"].add(d.get("order_id"))
        try:
            anlik = {p["symbol"]: float(p["current_price"]) for p in alpaca_paper("GET", "/v2/positions")}
        except Exception:
            anlik = {}
        satirlar, brut, komisyon, kayma, islemler = [], 0.0, 0.0, 0.0, []
        eski = dict(getattr(self, "eski_kz", {}))
        kayitli = json_oku(os.path.join(DURUM_DIR, "eski_kz.json"), {})
        if kayitli.get("tarih") == tarih:                # sabah calismasi kapatti, rapor ogle calismasinda yaziliyor
            eski.update(kayitli.get("kz", {}))
        for s, x in sem.items():
            if x["al_adet"] == 0:                        # bugun alinmamis, sadece satilmis: onceki gunden kalan pozisyon
                kz = eski.get(s, 0.0)                    # satis tutari kar degildir; yalnizca onceki kapanistan beri degisim
                kom, kay = MIDAS_KOMISYON, KAYMA * x["kayan"]
                brut += kz; komisyon += kom; kayma += kay
                islemler.append({"s": s, "tur": "eski", "adet": round(x["sat_adet"]), "neden": "önceki günden kaldı", "net": round(kz - kom - kay, 2)})
                satirlar.append(f"{s}: önceki günden kalan pozisyon kapatıldı, dünkü kapanışa göre {kz:+.2f} $, komisyon −{kom:.2f} $"
                                + ("" if s in eski else " (tutar bulunamadı, 0 sayıldı)"))
                continue
            kalan = x["al_adet"] - x["sat_adet"]
            acik = ""
            if abs(kalan) > 1e-6:                      # kapanmamis pozisyon: anlik fiyatla degerle (alis tutarini zarar sayma)
                fiyat = anlik.get(s)
                if fiyat is not None:
                    x["sat"] += kalan * fiyat
                    acik = f" (AÇIK KALDI, {f2(fiyat)} $ ile değerlendi)"
                else:
                    acik = " (AÇIK KALDI, fiyat alınamadı)"
            kz = x["sat"] - x["al"]
            kom, kay = MIDAS_KOMISYON * len(x["emir"]), KAYMA * x["kayan"]
            brut += kz; komisyon += kom; kayma += kay
            tur, neden = x.get("tur", ""), "açık kaldı" if acik else x.get("neden", "")
            islemler.append({"s": s, "tur": tur, "adet": round(x["al_adet"]), "al": round(x["al"] / x["al_adet"], 4),
                             "sat": round(x["sat"] / x["al_adet"], 4), "neden": neden, "net": round(kz - kom - kay, 2)})
            satirlar.append(f"{s}: {x['al_adet']:.0f} adet, {neden}, brüt {kz:+.2f} $, komisyon −{kom:.2f} $, fiyat farkı −{kay:.2f} $ → net {kz - kom - kay:+.2f} ${acik}")
        net, alinan = brut - komisyon - kayma, sum(x["al_adet"] > 0 for x in sem.values())
        try:
            satirlar.append(f"(Kontrol: Alpaca hesabının bugünkü gerçek değişimi {self.gun_kz():+.2f} $, komisyonsuz)")
        except Exception:
            pass
        print("SANAL ayrinti:", *satirlar, sep="\n  ")
        haber = json_oku(os.path.join(DURUM_DIR, "cuzdan_haber.json"), {}).get(tarih, {})
        for x in islemler:
            if x["s"] in haber:
                x["haber"] = haber[x["s"]]
        yol = os.path.join(DURUM_DIR, "sanal_alpaca.json")
        kayit = json_oku(yol, {})
        kayit[tarih] = {"islem": alinan, "brut": round(brut, 2), "komisyon": round(komisyon, 2), "kayma": round(kayma, 2),
                        "net": round(net, 2), "islemler": islemler}
        json_yaz(yol, kayit)
        return self.rapor_metni(kayit, tarih)

    def rapor_metni(self, kayit, tarih):
        """Kapanis mesaji: cuzdanda ne var, bugun ne alindi ve satildi, simdiye kadar kac islem kazandi."""
        cuzdan = {g: v for g, v in kayit.items() if g >= CUZDAN_BASLANGIC}
        bugun, hepsi = kayit[tarih], [x for v in cuzdan.values() for x in v.get("islemler", [])]
        para, gun = SANAL_POZISYON_MAX + sum(v["net"] for v in cuzdan.values()), pd.Timestamp(tarih)
        dusus = sanal_dusus(sum(v["net"] for g, v in cuzdan.items() if g == tarih))
        satir = [f"👛 SANAL CÜZDAN · {gun.day} {AYLAR[gun.month - 1]} kapanışı", "", "1) GÜNLÜK AL-SAT",
                 f"Cüzdanda {para:.2f} $ var (başlangıç {SANAL_POZISYON_MAX:.0f} $, toplam {para - SANAL_POZISYON_MAX:+.2f} $)."]
        if bugun["islemler"]:
            satir.append(f"Bugün {bugun['islem']} işlem, net {bugun['net']:+.2f} $")
            for x in bugun["islemler"]:
                yol = f"{f2(x['al'])} $ → {f2(x['sat'])} $, " if x.get("al") else ""
                satir.append(f"• {x['s']}: {x['adet']} adet, {yol}{x['neden']}. Net {x['net']:+.2f} $")
                if x.get("haber"):
                    satir.append("  📰 " + (x["haber"][1] or "Alırken haber yoktu."))
        elif dusus >= SANAL_MAX_DUSUS:
            satir.append(f"Bugün işlem yok. Cüzdan %{dusus:.0f} düştüğü için alım durdu.")
        elif alpaca_paper("GET", "/v2/account").get("trade_suspended_by_user"):
            satir.append("Bugün işlem yok. Acil durdurma açık.")
        elif self.bugunku_alimlar():
            satir.append("Bugün işlem yok. Alım emri verildi ama fiyat kaçtığı için dolmadı.")
        else:
            satir.append("Bugün işlem yok. Kurala uyan hisse çıkmadı, para bekledi.")
        satir += [f"Şimdiye kadar {len(hepsi)} işlem, {sum(x['net'] > 0 for x in hepsi)} kazandı."]
        if GERCEK_DUSUS_SINIRI <= dusus < SANAL_MAX_DUSUS:
            satir.append(f"⚠️ Cüzdan en yüksek değerinden %{dusus:.0f} düştü. Gerçek parada burada dururduk.")
        satir.append(f"Bu kural 2 yıllık testte işlem başına {CUZDAN_TEST['ort']:+.2f} $ getirdi: yalnız izle, kopyalama.")
        try:
            satir += ["", "2) UZUN TUTMA (yaklaşık 1 yıl)"] + __import__("plan").kapanis_satirlari()
        except Exception as e:                             # al-sat raporu yine gitsin
            print("uzun tutma satiri hatasi:", repr(e))
            satir.append("Bugünkü değer hesaplanamadı.")
        return "\n".join(satir) + "\n\nMasraflar düşüldü. Gerçek para değil, yatırım tavsiyesi değildir."


def kapanis_raporu(sh):
    """Her islem gunu kapanisinda bir mesaj. Rapor cikmazsa da bunu soyler; gun icinde ikinci kez gonderilmez."""
    tarih, yol = et_simdi().strftime("%Y-%m-%d"), os.path.join(DURUM_DIR, "cuzdan_rapor.json")
    if json_oku(yol, {}).get("tarih") == tarih:
        return
    try:
        if not sh.aktif:
            raise RuntimeError("sanal hesaba ulasilamadi")
        sh.bakim(pd.Timestamp(et_simdi()))
        time.sleep(5)
        metin = sh.rapor()
        json_yaz(yol, {"tarih": tarih})
    except Exception as e:
        print("sanal rapor hatasi:", repr(e))
        metin = "👛 SANAL CÜZDAN\nBugünün raporu hazırlanamadı: Alpaca hesabına ulaşılamadı. Yarın kapanışta yeniden denenecek."
    bildir(metin, "Sanal Cüzdan", "default", "purse")


class CanliTakip:
    """Akistan gelen 1 dk barlari ve haberleri degerlendirir, bildirimleri toplar."""

    def __init__(self, gunluk, borsalar, test):
        self.g, self.borsalar, self.test = gunluk, borsalar, test
        self.barlar = {}          # sembol -> [(dk, o, h, l, c, v)]
        self.hod = {}
        for s, x in gunluk.items():
            b = x.get("bugun")
            try:
                self.hod[s] = float(b["High"]) if b is not None else 0.0
            except Exception:
                self.hod[s] = 0.0
        self.son_bildirim, self.haberler, self.bekleyen, self.sinyaller = {}, {}, [], []
        self.haber_bekleyen = {}
        self.haber_gecmis = {}        # onceki kapanistan beri cikan haberler (haberleri_tara + canli akis)
        self.gonderilen = []          # bildirilen sinyallerin zamanlari (gunluk/saatlik sinir)
        self.sanal = None
        self.secim = None             # gece secimi: tur -> aktif / ogrenme / pasif (secim.py)
        self.kayit = []               # tum barlar: ileride kurallari gercek akista sinamak icin
        self.sayac = {"bar": 0, "haber": 0}
        self.baslangic = et_simdi()

    def bar(self, m):
        s = m.get("S")
        self.sayac["bar"] += 1
        g = self.g.get(s)
        if not g:
            return
        t = pd.Timestamp(m["t"]).tz_convert(ET)
        o, h, l, c, v = (float(m[k]) for k in ("o", "h", "l", "c", "v"))
        liste = self.barlar.setdefault(s, [])
        onceki_hod = self.hod.get(s, 0.0)
        gecmis = [b for b in liste if 0 < (t - b[0]).total_seconds() <= 600]
        liste.append((t, o, h, l, c, v))
        self.kayit.append((t.strftime("%H:%M"), s, o, h, l, c, int(v)))
        if len(liste) > 400:
            del liste[:100]
        self.hod[s] = max(onceki_hod, h)
        degisim = (c / g["onceki"] - 1) * 100
        # 00) ANI YUKSELIS: seansin ilk yarim saatinde tek dakikada %4+ sicrama ve 10 kat hacim (hareketin ilk dakikasi)
        if CANLI_ANI_AKTIF and CANLI_ANI_PENCERE[0] <= _dakika(t) < CANLI_ANI_PENCERE[1] and self.ani_yukselis(s, t, o, c, v, degisim, liste):
            return
        # 0a) YUKSELIS BASLIYOR: hisse uzun sure dar aralikta bekledikten sonra hacimle araligin ustune cikti.
        # Hareketin ilk dakikasidir; stop araligin altina konur (dar stop = ayni riskle daha buyuk pozisyon).
        if CANLI_SIKISMA_PENCERE[0] <= _dakika(t) < CANLI_SIKISMA_PENCERE[1] and self.sikisma_cikisi(s, t, o, c, v, degisim, liste):
            return
        # 0) ACILIS HAMLESI: seansin ilk saatinde yukselisi acilisa/gun dibine gore olcer. Gune dususle (gap down)
        # baslayan hisse onceki kapanisi gecene kadar beklenmez; geciken uyari boylece onlenir.
        if CANLI_ACILIS_PENCERE[0] <= _dakika(t) < CANLI_ACILIS_PENCERE[1] and self.acilis_hamlesi(s, t, o, c, v, degisim, liste, gecmis):
            return
        if (t - self.baslangic).total_seconds() < 600 or len(gecmis) < 2:
            return                                    # en az 10 dk gozlem
        if not (MOMENTUM_FIYAT_MIN <= c <= MOMENTUM_FIYAT_MAX and CANLI_DEGISIM_MIN <= degisim <= CANLI_DEGISIM_MAX):
            return
        dk_ort = sum(b[5] for b in gecmis) / 10
        kat = v / max(dk_ort, 1)
        if self.test and kat >= CANLI_HACIM_KAT / 2:
            print(f"YAKIN {t.strftime('%H:%M')} {s} {degisim:+.1f}% kat {kat:.1f} dolar {c * v:,.0f} "
                  f"yesil {c > o} zirve_kirdi {c > onceki_hod} (zirve {onceki_hod})")
        dip = min([b[3] for b in liste[-6:]])
        # 1) KIRILIM: zirve hacimle kirildi
        guclu = CANLI_GUCLU_DOLAR_DK * (1 if _dakika(t) < 630 else 2)
        if kat >= CANLI_HACIM_KAT and c * v >= guclu and c > o and c > onceki_hod:
            self.sinyal(s, t, c, degisim, kat, c * v, "kirilim", dip, zirve=onceki_hod)
            return
        # 2) HAZIRLANIYOR: zirveye yakin, hacim son 3 dakikada artiyor, fiyat yukseliyor (kirilimdan once uyari)
        son3 = [b for b in liste if 0 <= (t - b[0]).total_seconds() < 180]
        once3 = [b for b in liste if 180 <= (t - b[0]).total_seconds() <= 240]
        taban = sum(b[5] for b in liste if 180 <= (t - b[0]).total_seconds() < 780) / 10   # 3-13 dk onceki dakika ortalamasi
        h3 = sum(b[5] for b in son3)
        d3 = sum(b[4] * b[5] for b in son3)
        yeterli_gecmis = liste[0][0] <= t - pd.Timedelta(minutes=13)      # taban icin en az 13 dk veri
        if (yeterli_gecmis and degisim >= 4 and onceki_hod > 0 and onceki_hod * (1 - CANLI_HAZIR_UZAKLIK) <= c <= onceki_hod
                and h3 >= CANLI_HAZIR_HACIM_KAT * 3 * max(taban, 1) and d3 >= CANLI_HAZIR_MIN_DOLAR
                and (not once3 or c > once3[-1][4])):
            self.sinyal(s, t, c, degisim, h3 / 3 / max(taban, 1), d3, "hazir", dip, zirve=onceki_hod)

    def ani_yukselis(self, s, t, o, c, v, degisim, liste):
        g = self.g.get(s, {})
        if not (CANLI_ANI_FIYAT[0] <= c <= CANLI_ANI_FIYAT[1] and c > o and (g.get("ort_hacim") or 0) >= CANLI_ANI_ORT_HACIM):
            return False
        onceki = [b for b in liste[:-1] if 0 < (t - b[0]).total_seconds() <= 180]      # en fazla 3 dk onceki bar
        if not onceki:
            return False
        getiri = (c / onceki[-1][4] - 1) * 100
        if getiri < CANLI_ANI_BAR_GETIRI or c * v < CANLI_ANI_DOLAR_DK:
            return False
        ort = sum(b[5] for b in liste[:-1] if 0 < (t - b[0]).total_seconds() <= 1800) / 30   # eksik dakika = 0 hacim
        kat = v / max(ort, 1)
        if kat < CANLI_ANI_HACIM_KAT:
            return False
        stop = c * (1 - SANAL_ANI_IZ / 100)
        self.sinyal(s, t, c, degisim, kat, c * v, "ani", stop, zirve=None, yukselis=getiri, stop_fiyat=stop)
        return True

    def sikisma_cikisi(self, s, t, o, c, v, degisim, liste):
        """Son CANLI_SIKISMA_DK dakika dar aralik (<= %2,5), bu bar hacimle araligin ustunde kapandi."""
        if self.g.get(s, {}).get("oynaklik", 0) < CANLI_SIKISMA_MIN_OYNAKLIK:
            return False                     # her gun az oynayan hissede dar aralik normaldir, hedefe gitmez
        pencere = [b for b in liste[:-1] if 0 < (t - b[0]).total_seconds() <= CANLI_SIKISMA_DK * 60]
        if len(pencere) < CANLI_SIKISMA_DK * 0.6:                 # bekleme suresinde yeterince islem olmali
            return False
        if pencere[0][0] > t - pd.Timedelta(minutes=CANLI_SIKISMA_DK - 2):
            return False
        ust, alt = max(b[2] for b in pencere), min(b[3] for b in pencere)
        aralik = (ust / alt - 1) * 100
        if not (MOMENTUM_FIYAT_MIN <= c <= MOMENTUM_FIYAT_MAX and aralik <= CANLI_SIKISMA_ARALIK
                and CANLI_ACILIS_DEGISIM_ALT <= degisim <= CANLI_DEGISIM_MAX):
            return False
        ort = sum(b[5] for b in pencere) / CANLI_SIKISMA_DK
        kat = v / max(ort, 1)
        if not (c > o and c >= ust * (1 + CANLI_SIKISMA_KIRILIM / 100) and c * v >= CANLI_SIKISMA_DOLAR_DK and kat >= CANLI_SIKISMA_HACIM_KAT):
            return False
        self.sinyal(s, t, c, degisim, kat, c * v, "sikisma", alt, zirve=ust, yukselis=aralik, stop_fiyat=alt * 0.998)
        return True

    def acilis_hamlesi(self, s, t, o, c, v, degisim, liste, gecmis):
        """09:31-10:30: fiyat seans acilisindan/dibinden en az +%3, hacimle seans zirvesini kiriyorsa uyari verir."""
        acilis_an = t.normalize() + pd.Timedelta(hours=9, minutes=30)
        seans = [b for b in liste if b[0] >= acilis_an]
        if len(seans) < 2:                                       # bu bar disinda en az 1 seans bari
            return False
        once = seans[:-1]
        taban = min(once[0][1], min(b[3] for b in seans))       # acilis fiyati ya da gun dibi (hangisi dusukse)
        seans_zirve = max(b[2] for b in once)
        yukselis = (c / taban - 1) * 100
        if not (MOMENTUM_FIYAT_MIN <= c <= MOMENTUM_FIYAT_MAX and yukselis >= CANLI_ACILIS_YUKSELIS
                and CANLI_ACILIS_DEGISIM_ALT <= degisim < CANLI_DEGISIM_MIN):   # +%3 ustu zaten kirilim kuralinda

            return False
        ort = sum(b[5] for b in gecmis) / 10 if gecmis else 0
        kat = v / max(ort, 1)
        if not (c > o and c > seans_zirve and c * v >= CANLI_ACILIS_DOLAR_DK and kat >= CANLI_ACILIS_HACIM_KAT):
            return False
        dip = min(b[3] for b in seans)
        self.sinyal(s, t, c, degisim, kat, c * v, "acilis", dip, zirve=seans_zirve, yukselis=yukselis)
        return True

    def haber(self, m):
        """Haberi hemen bildirmez: haberdeki kisaltma baska bir ulkenin sirketine ait olabilir (orn. Londra).
        Hisse ABD'de habere gercekten tepki verirse (hacim + fiyat) bildirir; tepkiyi haber_kontrol izler."""
        self.sayac["haber"] += 1
        for s in m.get("symbols") or []:
            self.haber_gecmis.setdefault(s, []).append((m.get("created_at") or pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
                                                        (m.get("headline") or "").strip(), len(m["symbols"])))
        semboller = [s for s in (m.get("symbols") or []) if s in self.g]
        if not semboller:
            return
        baslik = (m.get("headline") or "").strip()
        an = pd.Timestamp(et_simdi())
        for s in semboller:
            self.haberler[s] = baslik
            self.haber_bekleyen[s] = {"an": an, "baslik": baslik, "fiyat": self.son_fiyat(s, an)}
            print(f"HABER {an.strftime('%H:%M')} {s}: {baslik[:90]}")

    def son_fiyat(self, s, an):
        onceki = [b for b in self.barlar.get(s, []) if b[0] < an]
        return onceki[-1][4] if onceki else None

    def haber_tepkisi(self, s, k, simdi_an):
        """Haberden sonra hisse tepki verdi mi? (gerekce, fiyat, degisim) ya da (None, ...)"""
        g, barlar = self.g[s], self.barlar.get(s, [])
        t0 = k["an"].floor("min")
        once = [b for b in barlar if 0 < (t0 - b[0]).total_seconds() <= 600]
        sonra = [b for b in barlar if b[0] >= t0]
        if not sonra:
            return "haberden sonra ABD'de islem yok", None, None
        c = sonra[-1][4]
        degisim = (c / g["onceki"] - 1) * 100
        dk = max(1.0, (simdi_an - t0).total_seconds() / 60)
        hacim_sonra = sum(b[5] for b in sonra)
        dolar_sonra = sum(b[4] * b[5] for b in sonra)
        dk_ort = sum(b[5] for b in once) / 10
        kat = hacim_sonra / dk / max(dk_ort, 1)
        ref = k["fiyat"] or (once[-1][4] if once else sonra[0][1])
        if not (MOMENTUM_FIYAT_MIN <= c <= MOMENTUM_FIYAT_MAX and CANLI_HABER_MIN <= degisim <= CANLI_DEGISIM_MAX):
            return f"fiyat/degisim uygun degil ({degisim:+.1f}%)", c, degisim
        if dolar_sonra < CANLI_HABER_MIN_DOLAR:
            return f"haberden sonra islem az ({dolar_sonra:,.0f} $)", c, degisim
        if once and kat < CANLI_HABER_HACIM_KAT:
            return f"hacim artmadi ({kat:.1f}x)", c, degisim
        if c < ref * 1.01:
            return f"fiyat yukselmedi ({ref} -> {c})", c, degisim
        return None, c, degisim

    def haber_kontrol(self, simdi_an=None):
        simdi_an = pd.Timestamp(simdi_an or et_simdi())
        for s, k in list(self.haber_bekleyen.items()):
            gecen = (simdi_an - k["an"]).total_seconds() / 60
            if gecen < 2:
                continue                                   # tepkiye en az 2 dk ver
            neden, c, degisim = self.haber_tepkisi(s, k, simdi_an)
            if neden is None:
                del self.haber_bekleyen[s]
                dip = min([b[3] for b in self.barlar[s] if b[0] >= k["an"].floor("min")])
                self.sinyal(s, simdi_an, c, degisim, None, None, "haber", dip)
            elif gecen >= CANLI_HABER_TEPKI_DK:
                del self.haber_bekleyen[s]
                print(f"HABER ELENDI {s}: {neden} | {k['baslik'][:70]}")

    def sinyal(self, s, an, fiyat, degisim, kat, dolar, tur, dip, zirve=None, yukselis=None, stop_fiyat=None):
        anahtar = (s, tur if tur in ("hazir", "acilis", "sikisma", "ani") else "diger")
        son = self.son_bildirim.get(anahtar)
        bekleme = 24 * 60 if tur in ("hazir", "acilis", "sikisma", "ani") else CANLI_BEKLEME_DK   # "hazirlaniyor"/"acilis" gunde bir kez
        if son is not None and (an - son).total_seconds() < bekleme * 60:
            return
        self.son_bildirim[anahtar] = an
        if tur == "hazir":
            giris = yuv(max(zirve or fiyat, fiyat) * 1.003, fiyat)        # zirve kirilirsa giris
        else:
            giris = yuv(fiyat * 1.003, fiyat)
        if stop_fiyat:                                                     # dar stop: en az %1,5, en fazla %7
            stop = yuv(max(min(stop_fiyat, giris * 0.985), giris * 0.93), giris)
        else:
            stop = yuv(max(min(dip, giris * 0.97), giris * 0.93), giris)
        hedef = yuv(giris + 2 * (giris - stop), giris)
        saatlik = [x for x in self.gonderilen if (an - x).total_seconds() < 3600]
        secim = "pasif" if tur in SECIM_ZORLA_PASIF else (self.secim or {}).get(tur, "ogrenme")
        if not telefona_gider(tur, secim):
            gonder = False                                 # olculmeye devam eder (durum/canli.json), bildirilmez
        else:
            gonder = (tur == "ani" and secim == "aktif") or (len(self.gonderilen) < CANLI_MAX_BILDIRIM
                                                            and len(saatlik) < CANLI_SAATLIK_MAX)
        haber_sinif, haber = haber_sinifi(self.haber_gecmis.get(s, []))
        k = {"sembol": s, "an": an.strftime("%H:%M"), "tur": tur, "fiyat": fiyat, "degisim": round(degisim, 1),
             "kat": round(kat, 1) if kat else None, "dolar": int(dolar) if dolar else None, "giris": giris,
             "stop": stop, "hedef": hedef, "zirve": yuv(zirve) if zirve else None, "haber": self.haberler.get(s, "") or haber, "haber_sinif": haber_sinif,
             "borsa": self.borsalar.get(s, "?"), "bildirildi": gonder,
             "yukselis": round(yukselis, 1) if yukselis is not None else None, "secim": secim}
        if self.sanal and self.sanal.aktif and (secim == "aktif" or tur in CUZDAN_TURLERI):
            try:
                k["sanal"] = self.sanal.dene(k, an)
            except Exception as e:
                print("sanal islem hatasi:", repr(e))
        if k.get("sanal") and not gonder and secim == "aktif":     # kanitlanmamis turde alim kapanis raporunda yazar, telefona ayrica gitmez
            gonder = k["bildirildi"] = True
        print("SINYAL", k)
        self.sinyaller.append(k)
        if gonder:
            self.gonderilen.append(an)
            self.bekleyen.append(k)

    def gonder(self):
        if not self.bekleyen:
            return
        bloklar = []
        for k in self.bekleyen[:6]:
            if k["tur"] == "haber":
                ust = f"📰 {k['sembol']} · {k['an']} ET · habere hacimle tepki verdi, {pct(k['degisim'], 1)}"
            elif k["tur"] == "hazir":
                uzak = (k["zirve"] / k["fiyat"] - 1) * 100 if k.get("zirve") else 0
                ust = (f"👀 {k['sembol']} · {k['an']} ET · HAZIRLANIYOR: zirveye %{uzak:.1f} kaldı, son 3 dk hacim "
                       f"{k['kat']}x, bugün {pct(k['degisim'], 1)}\n⏳ Zirve {f2(k['zirve'])} $ hacimle kırılırsa giriş")
            elif k["tur"] == "ani":
                ust = (f"🚀🚀 {k['sembol']} · {k['an']} ET · ANİ YÜKSELİŞ: 1 dakikada {pct(k['yukselis'], 1)}, hacim {k['kat']}x · "
                       f"bugün {pct(k['degisim'], 1)}\n📉 Çıkış: en yüksek fiyatın %{SANAL_ANI_IZ:.0f} altından izleyen stop")
            elif k["tur"] == "sikisma":
                ust = (f"🟢 {k['sembol']} · {k['an']} ET · YÜKSELİŞ BAŞLIYOR: {CANLI_SIKISMA_DK} dk %{k['yukselis']:.1f} "
                       f"aralıkta bekledi, hacimle yukarı çıktı · 1 dk hacim {k['kat']}x · bugün {pct(k['degisim'], 1)}")
            elif k["tur"] == "acilis":
                ust = (f"🚀 {k['sembol']} · {k['an']} ET · AÇILIŞ HAMLESİ: seans dibinden {pct(k['yukselis'], 1)}, "
                       f"önceki kapanışa göre {pct(k['degisim'], 1)} · 1 dk hacim {k['kat']}x")
            else:
                ust = (f"⚡ {k['sembol']} · {k['an']} ET · gün içi zirveyi kırdı, {pct(k['degisim'], 1)} · "
                       f"1 dk hacim {k['kat']}x")
            if k.get("secim") == "ogrenme":
                ust = "🧪 DENEME (bu uyarı türü henüz kanıtlanmadı) · " + ust
            sat = [ust, f"💲 {f2(k['fiyat'])} $ · 🎯 giriş {f2(k['giris'])} · 🛑 stop {f2(k['stop'])} · ✅ hedef {f2(k['hedef'])}"]
            if k["haber"]:
                sat.append(f"🗞 {k['haber'][:140]}")
            if k.get("sanal"):
                sat.append(k["sanal"])
            bloklar.append("\n".join(sat))
        kalan = CANLI_MAX_BILDIRIM - len(self.gonderilen)
        mesaj = ("🔴 CANLI · " + tr_zaman() + f" (bugün kalan bildirim: {kalan})\n\n" + "\n\n".join(bloklar) +
                 "\n\n⚠️ Anlık sinyal; kovalama, stop olmadan girme. Fiyat IEX (Alpaca ücretsiz) verisidir.")
        self.bekleyen = []
        if self.test:
            print("[TEST, bildirim gonderilmedi]\n" + mesaj)
        else:
            bildir(mesaj + FOOTER, "Nasdaq CANLI", "high", "red_circle")

    def ozet(self):
        """Her sinyalden sonra (akistaki barlarla) ne oldu?"""
        satirlar, toplam = [], 0.0
        for k in [x for x in self.sinyaller if x.get("bildirildi", True)]:
            an = pd.Timestamp(f"{self.baslangic.strftime('%Y-%m-%d')} {k['an']}", tz=ET)
            sonra = [b for b in self.barlar.get(k["sembol"], []) if b[0] > an]
            if k["tur"] == "hazir":                   # giris ancak zirve kirilirsa
                kiran = [i for i, b in enumerate(sonra) if b[2] >= k["giris"]]
                if not kiran:
                    satirlar.append(f"{k['an']} {k['sembol']} (hazir): zirveyi kirmadi, islem yok")
                    continue
                sonra = sonra[kiran[0]:]
            if not sonra:
                satirlar.append(f"{k['an']} {k['sembol']}: sonrasinda bar yok")
                continue
            giris = max(k["giris"], sonra[0][1])       # fiyat girisin ustunde acildiysa o fiyattan alinir
            if giris >= k["hedef"]:
                satirlar.append(f"{k['an']} {k['sembol']}: fiyat hedefin ustune sicradi, islem yok")
                continue
            en_y, en_d, son = max(b[2] for b in sonra), min(b[3] for b in sonra), sonra[-1][4]
            sonuc, cikis = "acik", son
            for b in sonra:
                if b[3] <= k["stop"]:
                    sonuc, cikis = "stop", min(b[1], k["stop"]); break
                if b[2] >= k["hedef"]:
                    sonuc, cikis = "hedef", max(b[1], k["hedef"]); break
            adet = max(1, math.floor(SERMAYE / giris))
            kz = adet * (cikis - giris) - 2 * KOMISYON
            toplam += kz
            satirlar.append(f"{k['an']} {k['sembol']} ({k['tur']}): en yuksek {pct((en_y / giris - 1) * 100, 1)}, "
                            f"en dusuk {pct((en_d / giris - 1) * 100, 1)}, {sonuc} {kz:+.2f}$")
        return satirlar, toplam


def mod_sanal_kontrol():
    """Alpaca sanal hesabini kontrol eder (islem yapmaz): hesap durumu, bugunku emirler, acik pozisyonlar."""
    h = alpaca_paper("GET", "/v2/account")
    print("HESAP", {k: h.get(k) for k in ("status", "equity", "last_equity", "buying_power", "trade_suspended_by_user", "trading_blocked")})
    sh = SanalHesap()
    print("RISK KILIDI:", sh.risk_kilidi() or "yok, alim acik")
    print("BUGUNKU ALIMLAR", [(e["symbol"], e["status"]) for e in sh.bugunku_alimlar()])
    print("POZISYONLAR", [(p["symbol"], p["qty"], p["unrealized_pl"]) for p in alpaca_paper("GET", "/v2/positions")])
    alan = ("symbol", "side", "qty", "type", "order_class", "limit_price", "stop_price", "status", "filled_qty",
            "filled_avg_price", "created_at", "filled_at", "extended_hours")
    bas = et_simdi().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    for e in alpaca_paper("GET", "/v2/orders", params={"status": "all", "after": bas, "limit": 500, "nested": "true"}):
        print("EMIR", {k: e.get(k) for k in alan})
        for b in e.get("legs") or []:
            print("   BACAK", {k: b.get(k) for k in alan})
    for p in alpaca_paper("GET", "/v2/positions"):
        print("POZISYON", {k: p.get(k) for k in ("symbol", "qty", "avg_entry_price", "current_price", "lastday_price",
                                                 "market_value", "cost_basis", "unrealized_pl", "exchange")})
    for d in alpaca_paper("GET", "/v2/account/activities/FILL", params={"date": et_simdi().strftime("%Y-%m-%d")}):
        print("DOLUM", {k: d.get(k) for k in ("symbol", "side", "qty", "price", "transaction_time", "order_id")})
    print("SAAT", alpaca_paper("GET", "/v2/clock"))


def canli_barlari_yaz(takip):
    """Akistaki tum 1 dk barlari GitHub'a 'artifact' olarak yuklenecek dosyaya yazar (kural sinamak icin)."""
    import gzip
    try:
        with gzip.open("canli_barlar.csv.gz", "wt", encoding="utf-8") as f:
            f.write("dk,sembol,o,h,l,c,v\n")
            for r in takip.kayit:
                f.write(",".join(str(x) for x in r) + "\n")
        with open("canli_sinyaller.json", "w", encoding="utf-8") as f:
            json.dump({"onceki": {s: g["onceki"] for s, g in takip.g.items()}, "sinyaller": takip.sinyaller}, f)
    except Exception as e:
        print("bar kaydi hatasi:", e)


async def _canli_akis(url, abonelik, isleyici, takip, bitis):
    import websockets
    bekle = 2
    while et_simdi() < bitis:
        try:
            async with websockets.connect(url, max_size=2 ** 24, ping_interval=20) as ws:
                await ws.send(json.dumps({"action": "auth", "key": ALPACA_KEY, "secret": ALPACA_SECRET}))
                await ws.send(json.dumps({"action": "subscribe", **abonelik}))
                bekle = 2
                while et_simdi() < bitis:
                    try:
                        ham = await asyncio.wait_for(ws.recv(), timeout=30)
                    except asyncio.TimeoutError:
                        continue
                    for m in json.loads(ham):
                        tip = m.get("T")
                        if tip in ("success", "subscription", "error"):
                            print(url.rsplit("/", 1)[-1], "->", m)
                            if tip == "error":
                                raise RuntimeError(m)
                        elif tip in isleyici:
                            try:
                                isleyici[tip](m)
                            except Exception as e:
                                print("isleme hatasi:", e, m)
        except Exception as e:
            print("akis koptu:", url, e, f"({bekle} sn sonra tekrar)")
            await asyncio.sleep(bekle)
            bekle = min(bekle * 2, 60)


async def _canli_gonderici(takip, bitis):
    son_durum = son_bakim = et_simdi()
    while et_simdi() < bitis:
        await asyncio.sleep(5)
        try:
            takip.haber_kontrol()
            takip.gonder()
            if takip.sanal and takip.sanal.aktif and (et_simdi() - son_bakim).total_seconds() >= 60:
                son_bakim = et_simdi()
                takip.sanal.bakim(pd.Timestamp(son_bakim))
        except Exception as e:                       # tek bir hata canli takibi durdurmasin
            print("canli kontrol hatasi:", repr(e))
        if (et_simdi() - son_durum).total_seconds() >= 600:
            son_durum = et_simdi()
            canli_barlari_yaz(takip)
            print(f"DURUM {son_durum.strftime('%H:%M')} ET: {takip.sayac['bar']} bar, {takip.sayac['haber']} haber, "
                  f"{len(takip.sinyaller)} sinyal")


def mod_canli(test=False):
    """Alpaca anlik akisini (IEX 1 dk barlar + haberler) dinler; gun ici zirve kirilimi + hacim patlamasi ya da
    yukselisle gelen haberde aninda bildirir. test=True: 30 dk calisir, bildirim atmaz."""
    if not alpaca_var():
        bildir("🔴 CANLI mod çalışmadı: ALPACA_KEY / ALPACA_SECRET bulunamadı." + FOOTER, "Nasdaq CANLI", "default", "warning")
        return
    n = et_simdi()
    borsalar = tum_abd_sembolleri()
    gunluk = gunluk_ozet(list(borsalar), n.strftime("%Y-%m-%d"))
    simdi_et = et_simdi()                             # sure veri indirildikten sonra baslar
    if test:
        bitis = simdi_et + pd.Timedelta(minutes=30)
    else:
        bitis = min(n + pd.Timedelta(minutes=CANLI_SURE_DK), n.replace(hour=0, minute=0, second=0, microsecond=0)
                    + pd.Timedelta(minutes=kapanis_dk(n) or 960))
    takip = CanliTakip(gunluk, borsalar, test)
    try:
        import secim as secim_mod
        s = json_oku(secim_mod.SECIM_DOSYA, {})
        if not test and s.get("tarih") != n.strftime("%Y-%m-%d"):
            s = secim_mod.secim_yap()                 # gunun ilk canli calismasi: gecmis sinyalleri olc, secimi yap
            durumu_kaydet()                           # hemen yaz: radar/yenileme ayni gunun secimini kullanir, panel guncellenir
        takip.secim = s.get("durum") if s.get("tarih") == n.strftime("%Y-%m-%d") else None
        print("SECIM durumu:", takip.secim)
    except Exception as e:
        print("secim hatasi:", repr(e))
    if not test:
        takip.sanal = SanalHesap()
    if test:
        takip.baslangic -= pd.Timedelta(minutes=10)   # testte 10 dk gozlem beklemesin (kat hesabi eksik veriyle)
    try:
        takip.haber_gecmis = haberleri_tara()
    except Exception as e:                            # haber gelmezse bot yine calisir, akistaki haberleri duyar
        print("haber taramasi hatasi:", repr(e))
    print(f"CANLI: {len(gunluk)} hisse izleniyor, bitis {bitis.strftime('%H:%M')} ET")

    async def ana():
        await asyncio.gather(
            _canli_akis(ALPACA_WS_IEX, {"bars": ["*"]}, {"b": takip.bar}, takip, bitis),
            _canli_akis(ALPACA_WS_HABER, {"news": ["*"]}, {"n": takip.haber}, takip, bitis),
            _canli_gonderici(takip, bitis))
    asyncio.run(ana())
    takip.gonder()
    canli_barlari_yaz(takip)
    if takip.sanal and _dakika(et_simdi()) >= pozisyon_kapatma_dk():
        kapanis_raporu(takip.sanal)
    satirlar, toplam = takip.ozet()
    print(f"CANLI BITTI: {takip.sayac['bar']} bar, {takip.sayac['haber']} haber, {len(takip.sinyaller)} sinyal, toplam {toplam:+.2f}$")
    for x in satirlar:
        print("  ", x)
    tarih = n.strftime("%Y-%m-%d")
    kayit = json_oku(os.path.join(DURUM_DIR, "canli.json"), {})
    kayit[tarih] = kayit.get(tarih, []) + takip.sinyaller
    for eski in sorted(kayit)[:-60]:                   # gece secimi son 20 gunu olcer; payli tut
        del kayit[eski]
    if not test:
        json_yaz(os.path.join(DURUM_DIR, "canli.json"), kayit)
        if satirlar and takip.gonderilen:
            bildir(f"🔴 CANLI özet · {tr_zaman()}\n{len(takip.gonderilen)} bildirim ({len(takip.sinyaller)} sinyalden), {SERMAYE:.0f} $'lık işlemlerle toplam {toplam:+.2f} $\n\n"
                   + "\n".join(satirlar[:20]) + FOOTER, "Nasdaq CANLI ozet", "low", "bar_chart")


AYLAR = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
RAKAM = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣"]
ELEME_ADLARI = {"trend_yok": "trend yok", "trend_zayif": "20 günde yükseliş zayıf", "cok_yukselmis": "zaten çok yükselmiş",
                "hareketsiz": "hareketsiz (oynaklık düşük)", "hacim_ilgisiz": "hacim ilgisi yok", "zaten_kirmis": "zaten kırmış",
                "kirilima_uzak": "kırılıma uzak", "stop_uzak": "stop çok uzak", "komisyon_yiyor": "komisyon kârı yiyor",
                "risk_yuksek": "risk çok yüksek", "bayat_tekrar": "tekrar eden aday", "veri_az": "veri az",
                "dow_dip_yok": "dipler yükselmiyor (Dow)", "sikisma_yok": "bant sıkışması yok", "rsi_asiri": "RSI aşırı alımda", "teyit_az": "indikatör teyidi yetersiz",
                "fiyat_disi": "fiyat aralığı dışı", "hacim_dusuk": "hacim düşük", "adet_yok": "1 adet alınamıyor", "hata": "hata"}
FOOTER = "\n\n⚠️ Bilançoyu ve haberi kendin kontrol et. Yatırım tavsiyesi değildir."


def tr_zaman():
    n = simdi()
    return f"{n.day} {AYLAR[n.month - 1]} {n.strftime('%H:%M')}"


def f2(x):
    """Fiyat yazimi: 1$ ustu 2, alti 4 ondalik (gereksiz sifirsiz, en az 2)."""
    try:
        x = float(x)
    except Exception:
        return str(x)
    if x >= 1:
        return f"{x:.2f}"
    t = f"{x:.4f}".rstrip("0")
    d = t.split(".")[1] if "." in t else ""
    return t + "0" * max(0, 2 - len(d))


def pct(x, d=0):
    return f"{'+' if x >= 0 else '−'}%{abs(x):.{d}f}"


def risk_listesi(a):
    return [f"🚨 {r}" for r in a.get("risk_kritik", [])] + [f"⚠️ {r}" for r in a.get("risk_uyari", [])]


def kademe_satirlari(a):
    """Her satirda tek bilgi: kademeler, hedef ve tahmini son cikis."""
    g, st, hedef, adet = a["giris"], a["stop"], a["hedef"], a.get("adet", 1)
    r = g - st
    if r <= 0:
        return []
    def kz(p):
        return adet * (p - g) - 2 * KOMISYON
    sat = []
    no = 0
    for k in (1, 2):
        p = yuv(g + k * r, g)
        if p < hedef:
            no += 1
            sat.append(f"🪜 {no}. kademe: {f2(p)} $ ({kz(p):+.1f} $)")
    sat.append(f"✅ Hedef: {f2(hedef)} $ ({kz(hedef):+.1f} $)")
    tahmin = a.get("formasyon_hedef") or a.get("olculu_hedef")
    son_cikis = tahmin if (tahmin and tahmin > hedef) else hedef
    sat.append(f"🏁 Tahmini son çıkış: {f2(son_cikis)} $")
    if no:
        sat.append(f"🔒 1. kademede stop: {f2(g)} $ (girişe çek)")
    return sat


def aday_blogu(no, a):
    radar = a.get("tur") == "radar"
    kirilim = a.get("kirilim") or a["giris"]
    sat = [f"{RAKAM[no]} {a['sembol']}",
           f"💲 Fiyat: {f2(a['fiyat'])} $",
           f"⚡ Kırılım: {f2(kirilim)} $",
           f"🎯 Giriş: {f2(a['giris'])} $ üstü kapanış",
           f"📏 Girişe uzaklık: %{(a['giris'] / a['fiyat'] - 1) * 100:.1f}",
           f"🛑 Stop: {f2(a['stop'])} $"]
    sat += kademe_satirlari(a)
    sat += [f"📦 Adet: {a['adet']}",
            f"💰 Hedefte kazanç: +{a['net_odul']:.1f} $",
            f"💸 Stopta kayıp: −{a['net_risk']:.1f} $"]
    if a.get("tur") == "erken":
        sat.append(f"🌱 Bugün: {pct(a['degisim'])} · son 15 dk: {pct(a['son15'], 1)} ({a['borsa']})")
        sat.append(f"🔊 Son 15 dk hacmi: günün önceki ortalamasının {a['son_hacim_kat']} katı")
        sat.append(f"📊 Günlük hacim: normalin {a['rvol']} katı · {a['dolar'] / 1e6:.1f}M $")
        sat.append(f"⚡ Geçtiği seviye: {a['seviye_ad']} {f2(a['seviye'])} $")
        if a.get("haber"):
            sat.append(f"📰 Haber: {a['haber']}")
    elif a.get("tur") == "momentum":
        sat.append(f"🚀 Bugün: {pct(a['degisim'])} ({a['borsa']})")
        sat.append(f"🔝 Gün içi zirve: {f2(a['zirve'])} $ (zirveden {pct(-a['zirveden'], 1)})")
        sat.append(f"🔊 Hacim: normalin {a['rvol']} katı · {a['dolar'] / 1e6:.1f}M $")
        if a.get("haber"):
            sat.append(f"📰 Haber: {a['haber']}")
    elif radar:
        sat.append(f"🔥 Premarket: {pct(a['gap'])}")
        sat.append(f"🔊 Premarket hacim: {a['pm_hacim']:,} adet ({a['xhacim']}x)")
        if a.get("ay") is not None:
            sat.append(f"📅 Son 1 ay: {pct(a['ay'])}")
        if a.get("haber"):
            sat.append(f"📰 Haber: {a['haber']}")
    else:
        if a.get("sikisma") is not None:
            sat.append(f"🔋 Sıkışma: %{a['sikisma']} (düşük = daha sıkı)")
        if a.get("rvol") is not None:
            sat.append(f"🔊 Hacim: ortalamanın {a['rvol']} katı")
        sat.append(f"🌊 Günlük oynaklık: %{a.get('atr_pct', '?')}")
        sat.append(f"📈 20 gün: {pct(a['getiri20'])}")
        g = a.get("gap")
        if g is not None and abs(g) >= 1:
            sat.append(f"🌅 Premarket: {pct(g, 1)}")
        if a.get("teyit"):
            sat.append(f"✔️ Teyit: {len(a['teyit'])}/{a.get('teyit_toplam', 7)}")
        if a.get("formasyon"):
            sat.append(f"🔷 Formasyon: {a['formasyon']}")
        if a.get("direnc_temas", 0) >= 2:
            sat.append(f"🧱 Direnç testi: {a['direnc_temas']} kez")
        fb = a.get("fib_destek")
        if fb:
            sat.append(f"📐 Fibonacci destek: {f2(fb['fiyat'])} $")
        gk = a.get("grafik")
        if gk:
            sat.append(f"🧭 Grafik kontrolü: {gk['puan']}/4 · " + " · ".join(gk["detay"]))
        if a.get("yorum"):
            sat.append(a["yorum"])
    if a.get("bilanco"):
        sat.append(f"📅 Bilanço: {a['bilanco']} (riskli)")
    return "\n".join(sat + risk_listesi(a))


def grafik_kontrol(df):
    """Tezdeki 4 indikatorle grafik kontrolu (gunluk, son tamamlanmis gun). Her biri yukselis lehine mi?
    DEMA(20): kapanis ustunde · Williams %R(14): -20 altinda (asiri alimda degil) · CCI(20): 0 ile 200 arasi ·
    DI(14): +DI > -DI. Donus: {"puan": 0-4, "detay": [...]} ya da None."""
    try:
        if df is None or len(df) < 40:
            return None
        c, h, l = (df[k].astype(float) for k in ("Close", "High", "Low"))
        e = c.ewm(span=20, adjust=False).mean()
        dema = 2 * e - e.ewm(span=20, adjust=False).mean()
        wr = -100 * (h.rolling(14).max() - c) / (h.rolling(14).max() - l.rolling(14).min())
        tp = (h + l + c) / 3
        sapma = tp.rolling(20).apply(lambda x: abs(x - x.mean()).mean(), raw=True)
        cci = (tp - tp.rolling(20).mean()) / (0.015 * sapma)
        up, dn = h.diff(), -l.diff()
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
        pdi = 100 * up.where((up > dn) & (up > 0), 0.0).ewm(alpha=1 / 14, adjust=False).mean() / atr
        mdi = 100 * dn.where((dn > up) & (dn > 0), 0.0).ewm(alpha=1 / 14, adjust=False).mean() / atr
        k = [("DEMA", c.iloc[-1] > dema.iloc[-1], "fiyat üstünde" if c.iloc[-1] > dema.iloc[-1] else "fiyat altında"),
             ("%R", wr.iloc[-1] < -20, f"{wr.iloc[-1]:.0f}" + (" aşırı alım" if wr.iloc[-1] >= -20 else "")),
             ("CCI", 0 < cci.iloc[-1] < 200, f"{cci.iloc[-1]:.0f}"),
             ("DI", pdi.iloc[-1] > mdi.iloc[-1], "+DI üstte" if pdi.iloc[-1] > mdi.iloc[-1] else "−DI üstte")]
        return {"puan": sum(bool(x[1]) for x in k), "detay": [f"{'✅' if x[1] else '❌'}{x[0]} {x[2]}" for x in k]}
    except Exception as e:
        print("grafik kontrol hatasi:", e)
        return None


def grafik_yorum_metni(df):
    """Adayin grafiginin sade yorumu (grafik_yorum.py); yalniz tamamlanmis gunlerle. Hata olursa mesaj yine gider."""
    try:
        import grafik_yorum
        y = grafik_yorum.yorumla(tamamlanmis_gunler(df))
        return grafik_yorum.metin(y) if y else None
    except Exception as e:
        print("grafik yorumu hatasi:", repr(e))
        return None


def bilanco_yakin(sembol, gun=7):
    """Onumuzdeki `gun` icinde bilanco varsa tarihini dondurur, yoksa None."""
    try:
        cal = yf.Ticker(sembol).calendar
        tarihler = cal.get("Earnings Date") if isinstance(cal, dict) else None
        for t in (tarihler or []):
            fark = (pd.Timestamp(t).date() - simdi().date()).days
            if -1 <= fark <= gun:
                return str(pd.Timestamp(t).date())
    except Exception:
        pass
    return None


# ---------------- SANAL ISLEMLER ----------------
def pozisyonlari_yonet():
    islemler = json_oku(ISLEM_DOSYA, [])
    degisti = False
    for t in islemler:
        if t.get("durum") != "acik":
            continue
        try:
            d = yf.Ticker(t["sembol"]).history(period="2mo", interval="1d", auto_adjust=True)
            d = d[d.index.strftime("%Y-%m-%d") > t["tarih"]]
            if d.empty:
                continue
            cikis, neden = None, None
            stop_ilk = t.setdefault("stop_ilk", t["stop"])
            stop_cur = stop_ilk                       # her calismada bastan hesaplanir (iz suren stop)
            bugun_et, n_et = et_simdi().date(), et_simdi()
            for gun, (ts, r) in enumerate(d.iterrows(), start=1):
                acilis = float(r["Open"])
                if r["Low"] <= stop_cur:      # acilis stopun altinda (gap) ise stoptan degil acilistan cikilir
                    cikis, neden = min(acilis, stop_cur), ("STOP" if stop_cur <= stop_ilk else "IZ SUREN STOP")
                    break
                if r["High"] >= t["hedef"]:
                    cikis, neden = max(acilis, t["hedef"]), "HEDEF"
                    break
                tamam = ts.date() < bugun_et or _dakika(n_et) >= kapanis_dk(n_et)
                if not tamam:                 # bugunun mumu henuz kapanmadi: sure/iz suren stop icin bekle
                    break
                if gun >= t.get("vade", VADE_GUN):
                    cikis, neden = float(r["Close"]), "SURE DOLDU"
                    break
                if t.get("kural") == "tara":  # secim.py olcumuyle ayni: 1. kademede stop girise, baska iz suren stop yok
                    if r["High"] >= t["giris"] + (t["hedef"] - t["giris"]) / 3:
                        stop_cur = max(stop_cur, t["giris"])
                    continue
                # PDF: kardaysak, gunun en dusugunun altini ertesi gun icin stop yap
                yeni_stop = yuv(float(r["Low"]), t["giris"])
                if r["Close"] > t["giris"] and stop_cur < yeni_stop < r["Close"]:
                    stop_cur = yeni_stop
            if cikis is None and stop_cur > t["stop"]:
                t["stop"] = stop_cur
                degisti = True
                bildir(f"{t['sembol']}: iz süren stop {f2(stop_cur)} $ seviyesine yükseldi (giriş {f2(t['giris'])} $). Stopunu buna çek.",
                       "Iz suren stop", "default", "arrow_up")
            if cikis is None:
                continue
            kz = t["adet"] * (cikis - t["giris"]) - 2 * KOMISYON
            t.update({"durum": "kapali", "cikis": yuv(float(cikis), t["giris"]), "kz": round(kz, 2), "neden": neden})
            degisti = True
            bildir(f"{t['sembol']} {neden}: giris {f2(t['giris'])} -> cikis {f2(cikis)} | net {kz:+.2f}$ (komisyon dahil)",
                   "Sanal islem kapandi", "high", "white_check_mark" if kz > 0 else "x")
        except Exception as e:
            print("pozisyon hatasi", t.get("sembol"), e)
    if degisti:
        json_yaz(ISLEM_DOSYA, islemler)
    return islemler


def ozet_satiri(islemler):
    kapali = [t for t in islemler if t.get("durum") == "kapali"]
    acik = [t for t in islemler if t.get("durum") == "acik"]
    if not kapali and not acik:
        return ""
    def grup(t):
        return t.get("tur", "swing") + (" (KRİTİK risk)" if t.get("kritik") else "")
    toplam = sum(t["kz"] for t in kapali)
    satirlar = [f"\n\n🧪 Sanal işlemler: {len(acik)} açık, {len(kapali)} kapalı · net {toplam:+.2f} $"]
    for ad in sorted({grup(t) for t in kapali}):
        g = [t for t in kapali if grup(t) == ad]
        satirlar.append(f"   • {ad}: {len(g)} işlem, {sum(1 for t in g if t['kz'] > 0)} kazanç, net {sum(t['kz'] for t in g):+.2f} $")
    return "\n".join(satirlar)


# ---------------- TEKRAR TARAMA YARDIMCILARI ----------------
YAKIN_NEDENLER = {"hacim_ilgisiz": "hacim henüz uyanmadı", "kirilima_uzak": "kırılıma uzak", "sikisma_yok": "sıkışma henüz yok"}


def analiz_tum(veri):
    """Tum hisseleri analiz eder. Dondurur: (adaylar, elenme_sayaci, izleme_listesi)."""
    adaylar, sayac, yakin = [], {}, []
    for s, df in veri.items():
        try:
            a, neden = analiz_hisse(s, df)
        except Exception:
            a, neden = None, "hata"
        if a:
            adaylar.append(a)
            continue
        sayac[neden] = sayac.get(neden, 0) + 1
        if neden in YAKIN_NEDENLER:      # trend/oynaklik tamam, sadece hacim ya da kirilim mesafesi eksik
            try:
                c = df["Close"].dropna()
                yakin.append({"sembol": s, "fiyat": float(c.iloc[-1]),
                              "getiri20": (float(c.iloc[-1]) / float(c.iloc[-21]) - 1) * 100,
                              "neden": YAKIN_NEDENLER[neden]})
            except Exception:
                pass
    yakin.sort(key=lambda x: x["getiri20"], reverse=True)
    return adaylar, sayac, yakin[:5]


def izleme_satiri(yakin):
    if not yakin:
        return ""
    return ("\n\n👁 İzleme listesi (trend iyi, bir şart eksik):\n"
            + "\n".join(f"• {y['sembol']} {f2(y['fiyat'])} $ · 20 günde {pct(y['getiri20'])} · {y['neden']}" for y in yakin))


def adaylari_birlestir(mevcut, yeni):
    """Ayni gun icinde tekrar tarama: mevcut adaylar ve bildirim bayraklari korunur, yeniler eklenir."""
    sonuc = list(mevcut)
    var = {a["sembol"] for a in sonuc}
    for a in yeni:
        if a["sembol"] not in var:
            sonuc.append(a)
            var.add(a["sembol"])
    return sonuc


# ---------------- MODLAR ----------------
def mod_tara():
    islemler = pozisyonlari_yonet()
    semboller = nasdaq_sembolleri()
    veri, on_eleme = toplu_gunluk(semboller)
    veri = {s: x for s, x in ((s, tamamlanmis_gunler(x)) for s, x in veri.items()) if len(x)}
    if not veri:
        bildir("Veri alinamadi (Yahoo engeli veya hata olabilir). Bugun tarama yapilamadi, birazdan elle tekrar calistir." + ozet_satiri(islemler),
               "Nasdaq tarama HATA", "high", "warning")
        return
    adaylar, sayac, yakin = analiz_tum(veri)
    adaylar.sort(key=lambda x: x["skor"], reverse=True)
    gecmis = json_oku(GECMIS_DOSYA, {})
    bugun_str = simdi().strftime("%Y-%m-%d")
    taze = [a for a in adaylar if not bayat_mi(a["sembol"], bugun_str, gecmis)]
    if len(taze) < len(adaylar):
        sayac["bayat_tekrar"] = len(adaylar) - len(taze)
    adaylar = taze[:MAX_ADAY * 2]
    risk_ekle(adaylar, nasdaq_durdurmalar())
    adaylar.sort(key=lambda x: (len(x["risk_kritik"]) > 0, -x["skor"] + 3 * len(x["risk_uyari"])))
    adaylar = adaylar[:MAX_ADAY]
    for a in adaylar:
        gun = gecmis.setdefault(a["sembol"], [])
        if bugun_str not in gun:
            gun.append(bugun_str)
    sinir14 = (simdi() - timedelta(days=14)).strftime("%Y-%m-%d")
    gecmis = {k: [d for d in v if d >= sinir14] for k, v in gecmis.items() if any(d >= sinir14 for d in v)}
    json_yaz(GECMIS_DOSYA, gecmis)
    for a in adaylar:
        onceki = float(veri[a["sembol"]]["Close"].iloc[-1])
        a["gap"] = premarket_gap(a["sembol"], onceki)
        a["bilanco"] = bilanco_yakin(a["sembol"])
        a["grafik"] = grafik_kontrol(veri[a["sembol"]])
        a["yorum"] = grafik_yorum_metni(veri[a["sembol"]])
        a["seri"] = [round(float(x), 4) for x in veri[a["sembol"]]["Close"].dropna().tail(40)]     # panel grafigi (docs/)
    kayit = json_oku(ADAY_DOSYA, {"tarih": "", "adaylar": []})
    mevcut = kayit.get("adaylar", []) if kayit.get("tarih") == bugun_str else []
    json_yaz(ADAY_DOSYA, {"tarih": bugun_str, "adaylar": adaylari_birlestir(mevcut, adaylar)})
    tg = json_oku(os.path.join(DURUM_DIR, "tara_gecmis.json"), {})     # gece secimi bu listeyi de olcer (secim.py)
    tg[bugun_str] = [dict({k: a.get(k) for k in ("sembol", "giris", "stop", "hedef", "adet", "skor")},
                          grafik=(a.get("grafik") or {}).get("puan")) for a in adaylar] \
        + [x for x in tg.get(bugun_str, []) if x.get("tur") == "yenile"]
    for eski in sorted(tg)[:-60]:
        del tg[eski]
    json_yaz(os.path.join(DURUM_DIR, "tara_gecmis.json"), tg)
    sec = json_oku(os.path.join(DURUM_DIR, "secim.json"), {})
    tara_durum = (sec.get("durum") or {}).get("tara", "ogrenme")
    tara_ist = ((sec.get("istatistik") or {}).get("tara") or {}).get("genel") or {}
    if adaylar and tara_durum == "pasif":
        bildir_sessiz(f"📊 TARAMA · {tr_zaman()}\n{len(adaylar)} aday bulundu ama sabah listesi şu an KAPALI: son "
               f"{tara_ist.get('islem', 0)} işlemde isabet %{tara_ist.get('isabet', 0)}, ortalama {tara_ist.get('ort', 0):+.2f} $ "
               f"(200 $ ve komisyonla). Adaylar ölçülmeye devam ediyor; sonuçlar düzelirse liste kendiliğinden açılır."
               + FOOTER, "Nasdaq tarama")
        return

    tarih = tr_zaman()
    son_gun = max((str(df.index[-1].date()) for df in veri.values()), default="-")
    if adaylar:
        mesaj = (("🧪 DENEME: sabah listesinin başarısı henüz ölçülüyor, kanıtlanmadı.\n" if tara_durum == "ogrenme" else "")
                 + f"📊 TARAMA · {tarih}\n{len(semboller)} hisse tarandı → {len(veri)} filtreyi geçti → {len(adaylar)} aday\n(veri günü {son_gun})\n\n"
                 + "\n\n━━━━━━━━━━\n".join(aday_blogu(i, a) for i, a in enumerate(adaylar))
                 + "\n\nℹ️ Ölçüm kuralı: " + str(TARA_GIRIS_GUN) + " işlem günü içinde günlük kapanış "
                   "girişin üstünde (en fazla %5) olursa alınmış sayılır, en çok " + str(TARA_TUTMA_GUN) + " işlem günü tutulur.")
    else:
        en_cok = sorted(sayac.items(), key=lambda x: -x[1])[:5]
        mesaj = (f"📊 TARAMA · {tarih}\nBugün aday yok.\n{len(semboller)} hisse tarandı → {len(veri)} filtreyi geçti (veri günü {son_gun}).\n\n"
                 "En çok elenme nedenleri:\n" + "\n".join(f"• {ELEME_ADLARI.get(k, k)}: {v}" for k, v in en_cok)
                 + izleme_satiri(yakin))
    bildir_sessiz(mesaj + ozet_satiri(islemler) + FOOTER, "Nasdaq tarama", acik=telefona_gider("tara", tara_durum) and bool(adaylar))


def mod_yenile():
    """Gun icinde istenildigi kadar calistirilabilir: piyasayi bastan tarar, bugun daha once gosterilmemis
    yeni adaylari ekler (mevcutlar ve bayraklari korunur), sonra TUM adaylarda kirilim kontrolu yapar."""
    bugun_str = simdi().strftime("%Y-%m-%d")
    kayit = json_oku(ADAY_DOSYA, {"tarih": "", "adaylar": []})
    mevcut = kayit.get("adaylar", []) if kayit.get("tarih") == bugun_str else []
    bilinen = {a["sembol"] for a in mevcut}
    islemler = json_oku(ISLEM_DOSYA, [])
    semboller = nasdaq_sembolleri()
    veri, _ = toplu_gunluk(semboller)
    if not veri:
        bildir("Veri alinamadi (Yahoo engeli veya hata olabilir). Yenileme yapilamadi." + ozet_satiri(islemler),
               "Nasdaq yenileme HATA", "high", "warning")
        return
    adaylar, sayac, yakin = analiz_tum(veri)
    adaylar.sort(key=lambda x: x["skor"], reverse=True)
    gecmis = json_oku(GECMIS_DOSYA, {})
    yeni = [a for a in adaylar if a["sembol"] not in bilinen and not bayat_mi(a["sembol"], bugun_str, gecmis)]
    yeni = yeni[:MAX_ADAY * 2]
    risk_ekle(yeni, nasdaq_durdurmalar())
    yeni.sort(key=lambda x: (len(x["risk_kritik"]) > 0, -x["skor"] + 3 * len(x["risk_uyari"])))
    yeni = yeni[:MAX_ADAY]
    for a in yeni:
        gun = gecmis.setdefault(a["sembol"], [])
        if bugun_str not in gun:
            gun.append(bugun_str)
        onceki = float(veri[a["sembol"]]["Close"].iloc[-1])
        a["gap"] = premarket_gap(a["sembol"], onceki)
        a["bilanco"] = bilanco_yakin(a["sembol"])
        a["grafik"] = grafik_kontrol(tamamlanmis_gunler(veri[a["sembol"]]))
        a["yorum"] = grafik_yorum_metni(veri[a["sembol"]])
        a["seri"] = [round(float(x), 4) for x in veri[a["sembol"]]["Close"].dropna().tail(40)]     # panel grafigi (docs/)
    sinir14 = (simdi() - timedelta(days=14)).strftime("%Y-%m-%d")
    gecmis = {k: [d for d in v if d >= sinir14] for k, v in gecmis.items() if any(d >= sinir14 for d in v)}
    json_yaz(GECMIS_DOSYA, gecmis)
    birlesik = adaylari_birlestir(mevcut, yeni)
    json_yaz(ADAY_DOSYA, {"tarih": bugun_str, "adaylar": birlesik})
    tg_yol = os.path.join(DURUM_DIR, "tara_gecmis.json")
    tg = json_oku(tg_yol, {})
    tg.setdefault(bugun_str, []).extend(dict({k: a.get(k) for k in ("sembol", "giris", "stop", "hedef", "adet", "skor")}, tur="yenile")
                                        for a in yeni)
    json_yaz(tg_yol, tg)
    durum, ist = tur_durumu("yenile")

    tarih = tr_zaman()
    baslik = (f"🔄 YENİLEME · {tarih}\n{len(semboller)} hisse tarandı → {len(veri)} filtreyi geçti → "
              f"{len(yeni)} yeni aday ({len(bilinen)} aday zaten izleniyor)")
    if yeni and durum == "pasif":
        mesaj = baslik + "\n" + kapali_notu(ist)
    elif yeni:
        mesaj = ((DENEME_NOTU if durum == "ogrenme" else "") + baslik + "\n\n" + "\n\n━━━━━━━━━━\n".join(aday_blogu(i, a) for i, a in enumerate(yeni))
                 + "\n\nℹ️ Alım sinyali, kırılım kontrolünde hacimle onaylanırsa geçerlidir.")
    else:
        en_cok = sorted(sayac.items(), key=lambda x: -x[1])[:5]
        mesaj = (baslik + "\nŞu an yeni aday yok.\n\nEn çok elenme nedenleri:\n"
                 + "\n".join(f"• {ELEME_ADLARI.get(k, k)}: {v}" for k, v in en_cok)
                 + izleme_satiri(yakin) + ozet_satiri(islemler))
    bildir(mesaj + FOOTER, "Nasdaq yenileme")
    if birlesik:
        mod_kirilim()       # izlenen tum adaylarda kirilim kontrolu (kendi bildirimini gonderir)


def mod_kirilim():
    islemler = pozisyonlari_yonet()
    kayit = json_oku(ADAY_DOSYA, {"tarih": "", "adaylar": []})
    adaylar = kayit.get("adaylar", [])
    bugun = simdi().strftime("%Y-%m-%d")
    if kayit.get("tarih") != bugun or not adaylar:
        bildir("👀 KIRILIM KONTROLÜ · " + tr_zaman() + "\nBugün izlenecek aday yok (sabah taraması aday bulmadı veya çalışmadı)." + ozet_satiri(islemler), "Nasdaq kirilim kontrol")
        return
    acik_sayi = sum(1 for t in islemler if t.get("durum") == "acik")
    notlar = []
    durd = nasdaq_durdurmalar()
    for a in adaylar:
        try:
            dd = durd.get(a["sembol"].upper())
            if dd and dd["devam"]:
                notlar.append(f"📌 {a['sembol']}\n🚨 Durum: işlem durdurulmuş ({HALT_KODLARI.get(dd['kod'], dd['kod'])})")
                continue
            m = bugune_ait(yf.Ticker(a["sembol"]).history(period="1d", interval="5m", prepost=False))
            if len(m) < 4 and alpaca_var():
                m2 = bugune_ait(alpaca_gunici(a["sembol"]))
                if m2 is not None and len(m2) >= 4:
                    m = m2
            if len(m) < 4:
                notlar.append(f"📌 {a['sembol']}\n⚪ Durum: gün içi veri yok")
                continue
            son = m.iloc[-2]                       # tamamlanmis son 5 dk mum
            fiyat = float(son["Close"])
            hacim_ok = float(son["Volume"]) >= 1.5 * float(m["Volume"].median())
            gun_hacim_yuzde = int(100 * float(m["Volume"].sum()) / max(a.get("ort_hacim", 1), 1))
            fitil = float(m["High"].max()) >= a["giris"] and fiyat < a["giris"]
            uc_bar = bool((m["Close"].iloc[-4:-1] >= a["giris"]).all())      # PDF: ust uste 3 tamamlanmis 5 dk kapanis
            fark = (fiyat / a["giris"] - 1) * 100
            if fiyat >= a["giris"] and hacim_ok and uc_bar and fark <= 5:
                if not a["kirilim_gonderildi"]:
                    a["kirilim_gonderildi"] = True
                    ekstra = ""
                    if acik_sayi < MAX_ACIK and not any(t["sembol"] == a["sembol"] and t["durum"] == "acik" for t in islemler):
                        islemler.append({"sembol": a["sembol"], "tarih": bugun, "giris": yuv(fiyat), "stop": a["stop"],
                                         "hedef": a["hedef"], "adet": a["adet"], "durum": "acik",
                                         "vade": {"radar": RADAR_VADE_GUN, None: TARA_TUTMA_GUN}.get(a.get("tur"), VADE_GUN),
                                         "kural": "tara" if a.get("tur") is None else "ani",
                                         "tur": a.get("tur", "swing"), "kritik": bool(a.get("risk_kritik"))})
                        acik_sayi += 1
                        ekstra = "\n🧪 Sanal işlem: açıldı" + (" (KRİTİK risk)" if a.get("risk_kritik") else "")
                    bildir("\n".join([f"🚀 KIRILIM ONAYLI: {a['sembol']}",
                                      f"💲 Fiyat: {f2(fiyat)} $",
                                      f"⚡ Kırılım: {f2(a.get('kirilim') or a['giris'])} $",
                                      f"🎯 Giriş: {f2(a['giris'])} $",
                                      f"🔊 Günlük hacim: ortalamanın %{gun_hacim_yuzde}'i",
                                      f"🛑 Stop: {f2(a['stop'])} $"] + kademe_satirlari(a))
                           + ekstra + risk_satiri(a), "KIRILIM", "urgent", "rocket")
            elif fiyat >= a["giris"]:
                if fark > 5:
                    durum = "🏃 Durum: girişin çok üstünde, kovalama"
                elif not hacim_ok:
                    durum = "🟡 Durum: giriş aşıldı, hacim zayıf, bekle"
                else:
                    durum = "🟡 Durum: giriş aşıldı, 3 mum teyidi bekleniyor"
                notlar.append("\n".join([f"📌 {a['sembol']}", f"💲 Fiyat: {f2(fiyat)} $",
                                          f"🎯 Giriş: {f2(a['giris'])} $", f"📏 Girişin üstünde: %{fark:.1f}", durum]))
            elif fitil:
                notlar.append("\n".join([f"📌 {a['sembol']}", f"💲 Fiyat: {f2(fiyat)} $",
                                          f"🎯 Giriş: {f2(a['giris'])} $", "🔻 Durum: fitil kırılımı, seviyenin altına döndü"]))
            elif fiyat >= a["giris"] * 0.99 and not a["uyari_gonderildi"]:
                a["uyari_gonderildi"] = True
                bildir("\n".join([f"⏳ KIRILIMA YAKIN: {a['sembol']}",
                                  f"💲 Fiyat: {f2(fiyat)} $",
                                  f"🎯 Giriş: {f2(a['giris'])} $",
                                  f"🛑 Stop: {f2(a['stop'])} $",
                                  "👉 Hacimli kapanış bekle"]),
                       "Kirilim yaklasiyor", "high", "warning")
            else:
                notlar.append("\n".join([f"📌 {a['sembol']}", f"💲 Fiyat: {f2(fiyat)} $",
                                          f"🎯 Giriş: {f2(a['giris'])} $", f"📏 Girişe uzaklık: %{(a['giris'] / fiyat - 1) * 100:.1f}"]))
        except Exception as e:
            notlar.append(f"📌 {a['sembol']}\n❌ Hata: {e}")
    json_yaz(ADAY_DOSYA, {"tarih": bugun, "adaylar": adaylar})
    json_yaz(ISLEM_DOSYA, islemler)
    if notlar:
        bildir("👀 KIRILIM KONTROLÜ · " + tr_zaman() + "\n\n" + "\n━━━━━━━━━━\n".join(notlar) + ozet_satiri(islemler) + FOOTER, "Nasdaq kirilim kontrol")


def durumu_kaydet():
    """durum/ klasorunu depoya yazar. Baska bir commit araya girerse (fetch first hatasi) rebase edip tekrar dener."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    dal = os.environ.get("GITHUB_REF_NAME") or "main"
    def git(*a):
        return subprocess.run(["git", *a], capture_output=True, text=True)
    git("config", "user.name", "bot")
    git("config", "user.email", "bot@users.noreply.github.com")
    git("add", "durum/")
    if git("diff", "--cached", "--quiet").returncode == 0:
        print("durum degismedi, kaydedilecek bir sey yok")
        return
    git("commit", "-m", "durum")
    son = None
    for deneme in range(5):
        git("pull", "--rebase", "-X", "theirs", "origin", dal)
        son = git("push", "origin", f"HEAD:{dal}")
        if son.returncode == 0:
            print("durum kaydedildi")
            return
        time.sleep(3 + 3 * deneme)
    print("UYARI: durum kaydedilemedi:", (son.stderr if son else "")[-300:])


MODLAR = {
    "tara": mod_tara, "kirilim": mod_kirilim, "radar": mod_radar, "yenile": mod_yenile, "momentum": mod_momentum,
    "erken": mod_erken, "erken_sina": mod_erken_sina,
    "canli": mod_canli, "canli_test": lambda: mod_canli(test=True),
    "sanal_kontrol": mod_sanal_kontrol,
    "acil_durdur": mod_acil_durdur,
    "devam": mod_devam,
    "secim": lambda: __import__("secim").mod_secim(),
    "geri_test": lambda: __import__("geri_test").mod_geri_test(),
    "geri_test2": lambda: __import__("geri_test2").mod_geri_test2(),
    "geri_test5": lambda: __import__("geri_test5").mod_geri_test5(),
    "geri_test6": lambda: __import__("geri_test6").mod_geri_test6(),
    "yaris": lambda: __import__("yaris").mod_yaris(),
    "kripto": lambda: __import__("kripto").mod_kripto(),
    "kripto_test": lambda: __import__("kripto").mod_kripto_test(),
}


if __name__ == "__main__":
    if len(sys.argv) > 1:
        mod = sys.argv[1]
    elif os.environ.get("OLAY") == "workflow_dispatch":
        mod = (os.environ.get("GIRDI") or "").strip() or "tara"
    else:
        mod = ZAMAN_MOD.get(os.environ.get("ZAMAN", ""), "kirilim")
    if not NTFY_KONU:
        print("HATA: ntfy konusu kullanilamiyor:", KONU_KAYNAK)
        sys.exit(1)
    # cron-job.org gibi dis zamanlayicidan gelen cagri (kaynak=cron) zamanlanmis calisma gibi islenir:
    # saat kontrolu yapilir, "Bot calisti" mesaji atilmaz, tara yenile'ye cevrilmez.
    dis_zamanlayici = (os.environ.get("KAYNAK") or "").strip().lower() == "cron"
    elle = (os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" or os.environ.get("OLAY") == "workflow_dispatch") \
        and not dis_zamanlayici
    if not elle and not mod_gecerli_mi(mod):
        n = et_simdi()
        print(f"Zamanlama gecikti: {mod} modu ET {n:%a %H:%M} saatinde anlamsiz, atlandi.")
        plan = "dış zamanlayıcı" if dis_zamanlayici else f"{os.environ.get('ZAMAN', '')} UTC"
        print(f"(bildirim gonderilmedi; plan: {plan})")
        sys.exit(0)
    if mod == "tara" and elle and json_oku(ADAY_DOSYA, {}).get("tarih") == simdi().strftime("%Y-%m-%d"):
        mod = "yenile"      # bugun zaten taranmis: elle calistirma = piyasayi yeniden tara, sadece yenileri goster
        print("Bugun tarama yapilmis -> yenile modu")
    if mod not in MODLAR:       # eskiden kirilim taramasina dusup bildirim atiyordu
        print(f"HATA: bilinmeyen mod: {mod}")
        sys.exit(1)
    if elle:   # sadece elle calistirmada "basladi" mesaji
        if not bildir(f"Bot calisti ({mod} modu basladi). Sonuc mesaji birkac dakika icinde gelir.", "Nasdaq bot", "low", "robot"):
            print("HATA: ntfy'a mesaj gonderilemedi (konu adi veya baglanti).")
            sys.exit(1)
    try:
        MODLAR[mod]()
    except Exception as e:
        bildir(f"Bot hata verdi: {e}", "Bot HATA", "urgent", "warning")
        raise
    finally:
        durumu_kaydet()
