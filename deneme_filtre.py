"""Filtre denemesi: farkli filtre profilleriyle son GUN islem gununde kac aday cikardi
ve ertesi gunlerde nasil sonuclandi. Bildirim gondermez, sadece kayda yazar."""
import math, sys, time
import nasdaq_swing_bot as B

GUN = 15
PROFILLER = {
    "mevcut": {},
    "orta":   {"TREND_TOL": 0.97, "E21_EGIM_MIN": 0.98, "SIKISMA_PERSENTIL": 0.50, "RVOL_MIN": 1.2,
               "MIN_ORT_HACIM": 250_000, "ATR_MIN_YUZDE": 5.0},
    "sadece_sikisma_gevsek": {"SIKISMA_PERSENTIL": 0.65},
    "sadece_hacim_gevsek": {"RVOL_MIN": 1.0},
    "sadece_trend_gevsek": {"TREND_TOL": 0.93, "E21_EGIM_MIN": 0.95},
    "gevsek": {"TREND_TOL": 0.93, "E21_EGIM_MIN": 0.95, "SIKISMA_PERSENTIL": 0.65, "RVOL_MIN": 1.0,
               "MIN_ORT_HACIM": 150_000, "ATR_MIN_YUZDE": 4.0, "MIN_TEYIT": 2},
    "gevsek_rr": {"TREND_TOL": 0.93, "E21_EGIM_MIN": 0.95, "SIKISMA_PERSENTIL": 0.65, "RVOL_MIN": 1.0,
                  "MIN_ORT_HACIM": 150_000, "ATR_MIN_YUZDE": 4.0, "MIN_TEYIT": 2, "MIN_NET_RR": 0.3, "YAKINLIK": 0.06},
}
VARSAYILAN = {k: getattr(B, k) for p in PROFILLER.values() for k in p}


def islem(df, i, a):
    """Bot gibi: ertesi gun (j) giris asilirsa alinir; j+1 gunu stop/hedef/kapanis ile cikilir."""
    j = i + 1
    if j + 1 >= len(df):
        return None
    d1, d2 = df.iloc[j], df.iloc[j + 1]
    if float(d1["High"]) < a["giris"]:
        return {"kirdi": False}
    giris = max(float(d1["Open"]), a["giris"])
    if float(d2["Low"]) <= a["stop"]:
        cikis = min(float(d2["Open"]), a["stop"])
    elif float(d2["High"]) >= a["hedef"]:
        cikis = max(float(d2["Open"]), a["hedef"])
    else:
        cikis = float(d2["Close"])
    adet = max(1, math.floor(B.SERMAYE / giris))
    return {"kirdi": True, "kz": adet * (cikis - giris) - 2 * B.KOMISYON}


def main():
    B.MIN_ORT_HACIM = min(p.get("MIN_ORT_HACIM", B.MIN_ORT_HACIM) for p in PROFILLER.values())
    veri, _ = B.toplu_gunluk(B.nasdaq_sembolleri())
    veri = {s: B.tamamlanmis_gunler(x).dropna(subset=["Open", "High", "Low", "Close", "Volume"]) for s, x in veri.items()}
    print("indirilen hisse:", len(veri))
    for ad, ayar in PROFILLER.items():
        for k, v in VARSAYILAN.items():
            setattr(B, k, ayar.get(k, v))
        t0 = time.time()
        gunluk, kir, kz, adaylar_son, neden = [], 0, [], [], {}
        for geri in range(GUN + 1, -1, -1):          # geri=0: en son gun (sonucu henuz belli degil)
            say = 0
            for s, df in veri.items():
                i = len(df) - 1 - geri
                if i < 60:
                    continue
                try:
                    a, _n = B.analiz_hisse(s, df.iloc[:i + 1])
                except Exception:
                    a, _n = None, "hata"
                if not a:
                    neden[_n] = neden.get(_n, 0) + 1
                    continue
                say += 1
                if geri == 0:
                    adaylar_son.append(s)
                    continue
                r = islem(df, i, a)
                if r and r["kirdi"]:
                    kir += 1
                    kz.append(r["kz"])
            if geri > 0:
                gunluk.append(say)
        n = len(kz)
        kazanc = sum(1 for x in kz if x > 0)
        print(f"\n=== PROFIL {ad} ({time.time() - t0:.0f} sn) ===")
        print(f"gun basina aday: ort {sum(gunluk) / max(len(gunluk), 1):.1f}, gunler {gunluk}")
        print(f"toplam aday {sum(gunluk)}, kirilim gerceklesen {kir}")
        if n:
            print(f"islem {n}: kazanan {kazanc} (%{100 * kazanc / n:.0f}), ort net {sum(kz) / n:+.2f}$, toplam net {sum(kz):+.2f}$")
        print("elenme:", ", ".join(f"{k} {v}" for k, v in sorted(neden.items(), key=lambda x: -x[1])))
        print("bugunun adaylari:", ", ".join(adaylar_son) or "-")


if __name__ == "__main__":
    main()
