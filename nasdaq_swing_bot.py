"""
Nasdaq 3 gunluk swing bot (YENI DOSYA - mevcut dosyalara dokunmaz)

Modlar:
  python nasdaq_swing_bot.py tara     -> TR 16:00: aday tarama + ozet bildirimi (aday olmasa da mesaj atar)
  python nasdaq_swing_bot.py kirilim  -> TR 18:00: kirilim oncesi uyari / onayli kirilim + sanal islem

Bildirim: ntfy (NTFY_KONU ortam degiskeni / GitHub secret)
Veri: yfinance (ucretsiz, gecikmeli olabilir). Yatirim tavsiyesi degildir.
"""
import json
import math
import os
import re
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import yfinance as yf

# ---------------- AYARLAR ----------------
SERMAYE = float(os.environ.get("SERMAYE", "100"))      # islem basina dolar
KOMISYON = 1.50                                        # Midas: alista ve satista ayri ayri
FIYAT_MIN, FIYAT_MAX = 0.30, 5.00
MIN_ORT_HACIM = 400_000                                # 20 gunluk ortalama adet
MAX_ADAY = 5
MAX_ACIK = 3                                           # sanal acik islem siniri
VADE_GUN = 3                                           # 3 islem gunu sonra cik
YAKINLIK = 0.03                                        # 20g zirveye en fazla %3 uzaklik
MIN_NET_RR = 0.6                                       # komisyon (3$ gidis-donus) dusuldukten sonra min net odul/risk
HEDEF_R = 3                                            # hedef = giris + 3 x risk (komisyon yuzunden 2R yetmiyor)
DURUM_DIR = "durum"
ADAY_DOSYA = os.path.join(DURUM_DIR, "adaylar.json")
ISLEM_DOSYA = os.path.join(DURUM_DIR, "sanal_islemler.json")
TR = ZoneInfo("Europe/Istanbul")
# -----------------------------------------


def konu_bul():
    """ntfy konusunu otomatik bulur: 1) NTFY_KONU 2) secret adlarindan 3) repodaki dosyalardan."""
    k = (os.environ.get("NTFY_KONU") or "").strip()
    if k and "BURAYA" not in k:
        return k, "ortam degiskeni"
    return "nasdaq-claud-8axkh9njyd", "gomulu"
    try:
        gizli = json.loads(os.environ.get("ALL_SECRETS") or "{}")
        for ad, deger in gizli.items():
            if re.search(r"ntfy|topic|konu|kanal|channel", ad, re.I) and deger:
                d = str(deger).strip().rstrip("/").split("/")[-1]
                if re.fullmatch(r"[A-Za-z0-9_\-]{3,}", d):
                    return d, f"secret:{ad}"
    except Exception:
        pass
    desenler = [r"ntfy\.sh/([A-Za-z0-9_\-]{6,})", r"[\"'](nasdaq-claud-[A-Za-z0-9_\-]+)[\"']"]
    uzantilar = (".py", ".yml", ".yaml", ".txt", ".md", ".json", ".toml", ".cfg", ".env")
    for desen in desenler:
        for kok, dizinler, dosyalar in os.walk("."):
            dizinler[:] = [x for x in dizinler if x not in (".git", "durum", "node_modules")]
            for f in dosyalar:
                if f == "nasdaq_swing_bot.py" or not f.endswith(uzantilar):
                    continue
                try:
                    yol = os.path.join(kok, f)
                    if os.path.getsize(yol) > 300_000:
                        continue
                    m = re.search(desen, open(yol, encoding="utf-8", errors="ignore").read())
                    if m:
                        return m.group(1), f"dosya:{yol}"
                except Exception:
                    pass
    return None, "bulunamadi"


NTFY_KONU, KONU_KAYNAK = konu_bul()
print("ntfy konusu:", KONU_KAYNAK)


def simdi():
    return datetime.now(TR)


def bildir(mesaj, baslik="Nasdaq Bot", oncelik="default", etiket="chart_with_upwards_trend"):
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

    e9, e21, e50 = ema(c, 9), ema(c, 21), ema(c, 50)
    if not (fiyat > e9.iloc[-1] > e21.iloc[-1] > e50.iloc[-1]):
        return None, "trend_yok"
    if not (e21.iloc[-1] > e21.iloc[-6]):
        return None, "trend_yok"
    getiri20 = fiyat / float(c.iloc[-21]) - 1
    if getiri20 < 0.05:
        return None, "trend_zayif"
    if fiyat > e9.iloc[-1] * 1.08 or fiyat / float(c.iloc[-4]) - 1 > 0.25:
        return None, "cok_yukselmis"

    yuksek20 = float(df["High"].tail(20).max())
    giris = round(yuksek20 * 1.003, 2)
    if fiyat >= giris:
        return None, "zaten_kirmis"
    uzaklik = giris / fiyat - 1
    if uzaklik > YAKINLIK:
        return None, "kirilima_uzak"

    a = float(atr(df).iloc[-1])
    stop = max(float(df["Low"].tail(5).min()), giris - 2 * a)
    if (giris - stop) / giris < 0.025:
        stop = giris * 0.975
    if (giris - stop) / giris > 0.10:
        return None, "stop_uzak"
    stop = round(stop, 2)
    risk_birim = giris - stop
    hedef = round(giris + HEDEF_R * risk_birim, 2)

    adet = math.floor(SERMAYE / giris)
    if adet < 1:
        return None, "adet_yok"
    risk_net = adet * risk_birim + 2 * KOMISYON
    odul_net = adet * (hedef - giris) - 2 * KOMISYON
    if odul_net <= 0 or odul_net / risk_net < MIN_NET_RR:
        return None, "komisyon_yiyor"

    rvol = float(df["Volume"].iloc[-1]) / max(ort_hacim, 1)
    skor = getiri20 * 100 * 0.5 + (1 - uzaklik / YAKINLIK) * 20 + min(rvol, 3) * 5
    return {
        "sembol": sembol, "fiyat": round(fiyat, 2), "giris": giris, "stop": stop, "hedef": hedef,
        "adet": adet, "getiri20": round(getiri20 * 100, 1), "uzaklik": round(uzaklik * 100, 1),
        "rvol": round(rvol, 2), "net_rr": round(odul_net / risk_net, 2),
        "net_odul": round(odul_net, 2), "net_risk": round(risk_net, 2), "skor": round(skor, 1),
        "ort_hacim": int(ort_hacim), "uyari_gonderildi": False, "kirilim_gonderildi": False,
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


def toplu_gunluk(semboller, parca=300):
    """Iki asama: once 5 gunluk hafif veriyle fiyat/hacim ele, sonra sadece kalanlari 5 ay indir."""
    kalanlar = []
    for i in range(0, len(semboller), parca):
        grup = semboller[i:i + parca]
        for s, x in _ayir(_indir(grup, "5d"), grup).items():
            try:
                f = float(x["Close"].dropna().iloc[-1])
                h = float(x["Volume"].dropna().mean())
                if FIYAT_MIN <= f <= FIYAT_MAX and h >= MIN_ORT_HACIM * 0.5:
                    kalanlar.append(s)
            except Exception:
                pass
        time.sleep(1)
    print("1. asama sonrasi kalan:", len(kalanlar))
    sonuc = {}
    for i in range(0, len(kalanlar), parca):
        grup = kalanlar[i:i + parca]
        sonuc.update(_ayir(_indir(grup, "5mo"), grup))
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


FOOTER = "\nBilanco tarihini kendin kontrol et. Yatirim tavsiyesi degildir."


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
            d = yf.Ticker(t["sembol"]).history(period="15d", interval="1d", auto_adjust=True)
            d = d[d.index.strftime("%Y-%m-%d") > t["tarih"]]
            if d.empty:
                continue
            cikis, neden = None, None
            for gun, (_, r) in enumerate(d.iterrows(), start=1):
                if r["Low"] <= t["stop"]:
                    cikis, neden = t["stop"], "STOP"
                    break
                if r["High"] >= t["hedef"]:
                    cikis, neden = t["hedef"], "HEDEF"
                    break
                if gun >= VADE_GUN:
                    cikis, neden = float(r["Close"]), "SURE DOLDU"
                    break
            if cikis is None:
                continue
            kz = t["adet"] * (cikis - t["giris"]) - 2 * KOMISYON
            t.update({"durum": "kapali", "cikis": round(float(cikis), 2), "kz": round(kz, 2), "neden": neden})
            degisti = True
            bildir(f"{t['sembol']} {neden}: giris {t['giris']} -> cikis {round(float(cikis),2)} | net {kz:+.2f}$ (komisyon dahil)",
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
    toplam = sum(t["kz"] for t in kapali)
    kazanan = sum(1 for t in kapali if t["kz"] > 0)
    return f"\nSanal: {len(acik)} acik, {len(kapali)} kapali ({kazanan} kazanc), net {toplam:+.2f}$"


# ---------------- MODLAR ----------------
def mod_tara():
    islemler = pozisyonlari_yonet()
    semboller = nasdaq_sembolleri()
    veri, on_eleme = toplu_gunluk(semboller)
    if not veri:
        bildir("Veri alinamadi (Yahoo engeli veya hata olabilir). Bugun tarama yapilamadi, birazdan elle tekrar calistir." + ozet_satiri(islemler),
               "Nasdaq tarama HATA", "high", "warning")
        return
    sayac, adaylar = {}, []
    for s, df in veri.items():
        try:
            a, neden = analiz_hisse(s, df)
        except Exception:
            a, neden = None, "hata"
        if a:
            adaylar.append(a)
        else:
            sayac[neden] = sayac.get(neden, 0) + 1
    adaylar.sort(key=lambda x: x["skor"], reverse=True)
    adaylar = adaylar[:MAX_ADAY]
    for a in adaylar:
        onceki = float(veri[a["sembol"]]["Close"].iloc[-1])
        a["gap"] = premarket_gap(a["sembol"], onceki)
        a["bilanco"] = bilanco_yakin(a["sembol"])
    json_yaz(ADAY_DOSYA, {"tarih": simdi().strftime("%Y-%m-%d"), "adaylar": adaylar})

    tarih = simdi().strftime("%d.%m %H:%M")
    son_gun = max((str(df.index[-1].date()) for df in veri.values()), default="-")
    if adaylar:
        satirlar = []
        for a in adaylar:
            gap = f", gap {a['gap']:+}%" if a.get("gap") is not None else ""
            satirlar.append(f"{a['sembol']} {a['fiyat']}$ | giris>{a['giris']} stop {a['stop']} hedef {a['hedef']} | "
                            f"20g +{a['getiri20']}%, kirilima %{a['uzaklik']}{gap} | net hedef {a['net_odul']:+.1f}$ / net risk -{a['net_risk']:.1f}$"
                            + (f" | BILANCO {a['bilanco']} (riskli!)" if a.get("bilanco") else ""))
        mesaj = f"{tarih} - {len(semboller)} hisseden {len(veri)} fiyat-hacim filtresini gecti (veri gunu {son_gun}), {len(adaylar)} aday (kirilim oncesi):\n" + "\n".join(satirlar)
        mesaj += "\nKirilim 18:00 kontrolunde teyit edilir. Giris ancak kapanisla giris ustune cikarsa."
    else:
        en_cok = sorted(sayac.items(), key=lambda x: -x[1])[:4]
        mesaj = f"{tarih} - Bugun aday yok. {len(semboller)} hisseden {len(veri)} fiyat-hacim filtresini gecti (veri gunu {son_gun}).\nEleme nedenleri: " + ", ".join(f"{k}:{v}" for k, v in en_cok)
    bildir(mesaj + ozet_satiri(islemler) + FOOTER, "Nasdaq tarama")


def mod_kirilim():
    islemler = pozisyonlari_yonet()
    kayit = json_oku(ADAY_DOSYA, {"tarih": "", "adaylar": []})
    adaylar = kayit.get("adaylar", [])
    bugun = simdi().strftime("%Y-%m-%d")
    if kayit.get("tarih") != bugun or not adaylar:
        bildir("Bugun izlenecek aday yok (16:00 taramasi aday bulmadi veya calismadi)." + ozet_satiri(islemler), "Nasdaq kirilim kontrol")
        return
    acik_sayi = sum(1 for t in islemler if t.get("durum") == "acik")
    notlar = []
    for a in adaylar:
        try:
            m = yf.Ticker(a["sembol"]).history(period="1d", interval="5m", prepost=False)
            if len(m) < 3:
                notlar.append(f"{a['sembol']}: gun ici veri yok")
                continue
            son = m.iloc[-2]                       # tamamlanmis son 5 dk mum
            fiyat = float(son["Close"])
            hacim_ok = float(son["Volume"]) >= 1.5 * float(m["Volume"].median())
            gun_hacim_yuzde = int(100 * float(m["Volume"].sum()) / max(a.get("ort_hacim", 1), 1))
            fitil = float(m["High"].max()) >= a["giris"] and fiyat < a["giris"]
            if fiyat >= a["giris"] and hacim_ok:
                if not a["kirilim_gonderildi"]:
                    a["kirilim_gonderildi"] = True
                    ekstra = ""
                    if acik_sayi < MAX_ACIK and not any(t["sembol"] == a["sembol"] and t["durum"] == "acik" for t in islemler):
                        islemler.append({"sembol": a["sembol"], "tarih": bugun, "giris": round(fiyat, 2), "stop": a["stop"],
                                         "hedef": a["hedef"], "adet": a["adet"], "durum": "acik"})
                        acik_sayi += 1
                        ekstra = " Sanal islem acildi."
                    bildir(f"{a['sembol']} KIRILIM ONAYLI: {round(fiyat,2)}$ (giris {a['giris']}) hacim guclu (gunluk ortalamanin %{gun_hacim_yuzde}'i). "
                           f"Stop {a['stop']} hedef {a['hedef']}.{ekstra}", "KIRILIM", "urgent", "rocket")
            elif fitil:
                notlar.append(f"{a['sembol']}: giris {a['giris']} gecildi ama seviyenin altina geri dondu, bekle (fitil) | su an {round(fiyat,2)} | hacim gunluk ortalamanin %{gun_hacim_yuzde}'i")
            elif fiyat >= a["giris"] * 0.99 and not a["uyari_gonderildi"]:
                a["uyari_gonderildi"] = True
                bildir(f"{a['sembol']} kirilima yakin: {round(fiyat,2)}$, giris {a['giris']}. Hacimli kapanis bekle.",
                       "Kirilim yaklasiyor", "high", "warning")
            else:
                notlar.append(f"{a['sembol']}: {round(fiyat,2)}$ (giris {a['giris']})")
        except Exception as e:
            notlar.append(f"{a['sembol']}: hata {e}")
    json_yaz(ADAY_DOSYA, {"tarih": bugun, "adaylar": adaylar})
    json_yaz(ISLEM_DOSYA, islemler)
    if notlar:
        bildir("Durum:\n" + "\n".join(notlar) + ozet_satiri(islemler) + FOOTER, "Nasdaq kirilim kontrol")


if __name__ == "__main__":
    mod = sys.argv[1] if len(sys.argv) > 1 else "tara"
    if not NTFY_KONU:
        print("HATA: ntfy konusu bulunamadi. Repo secret'larina NTFY_KONU adiyla konu adini ekleyin.")
        sys.exit(1)
    if not bildir(f"Bot calisti ({mod} modu basladi). Sonuc mesaji birkac dakika icinde gelir.", "Nasdaq bot", "low", "robot"):
        print("HATA: ntfy'a mesaj gonderilemedi (konu adi veya baglanti).")
        sys.exit(1)
    try:
        mod_tara() if mod == "tara" else mod_kirilim()
    except Exception as e:
        bildir(f"Bot hata verdi: {e}", "Bot HATA", "urgent", "warning")
        raise
