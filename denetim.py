"""AYLIK KARAR DENETIMI: her ayin ilk is gunu, gecen ayin olculmus kararlarini inceler (secim.py cagirir).

Emir gondermez, hicbir ayari degistirmez; yalniz ne kazandirdi, ne kaybettirdi, hangi hata tekrarlandi onu yazar.
Bir bulgu icin en az 20 karar ve 5 gun gerekir. "Kazandiriyor" demek icin ayrica gunluk ortalamalarla %90 guven:
bir ayda onlarca kirilima bakildiginda bir tanesi sansla arti cikar.
"""
import os

import nasdaq_swing_bot as b

DOSYA = os.path.join(b.DURUM_DIR, "denetim.json")
MIN_KARAR, MIN_GUN, GUVEN = 20, 5, 0.90
SAATLER = [("Açılış öncesi", 0, 570), ("09:30-10:00", 570, 600), ("10:00-11:00", 600, 660), ("11:00-12:00", 660, 720),
           ("12:00-14:00", 720, 840), ("14:00-16:00", 840, 1440)]          # ABD saati
AYLAR = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()


def ay_adi(ay):
    return f"{AYLAR[int(ay[5:]) - 1]} {ay[:4]}"


def onceki_ay(bugun):
    y, a = int(bugun[:4]), int(bugun[5:7])
    return f"{y - (a == 1)}-{(a - 2) % 12 + 1:02d}"


def olc(l):
    """l: [{gun, net, sonuc}]. guven gunluk ortalamalardan: ayni gunun kararlari birbirine benzer."""
    from secim import guven
    if not l:
        return {"islem": 0, "gun": 0}
    gunler = {}
    for x in l:
        gunler.setdefault(x["gun"], []).append(x["net"])
    gun_ort = [sum(n) / len(n) for n in gunler.values()]
    n = len(l)
    return {"islem": n, "gun": len(gunler), "arti_gun": sum(o > 0 for o in gun_ort), "ort": round(sum(x["net"] for x in l) / n, 2),
            "toplam": round(sum(x["net"] for x in l), 2), "kazanan": round(100 * sum(x["net"] > 0 for x in l) / n),
            "stop": round(100 * sum(x["sonuc"] == "stop" for x in l) / n), "hedef": round(100 * sum(x["sonuc"] == "hedef" for x in l) / n),
            "guven": guven(gun_ort)}


def yeterli(o):
    return o["islem"] >= MIN_KARAR and o["gun"] >= MIN_GUN


def basabas(l):
    """Ortalama kazanc ve kayip bu buyuklukteyken sifir cizgisi icin gereken kazanan orani (%)."""
    k, z = [x["net"] for x in l if x["net"] > 0], [-x["net"] for x in l if x["net"] <= 0]
    if not k or not z:
        return None
    k, z = sum(k) / len(k), sum(z) / len(z)
    return round(100 * z / (k + z))


def denetle(canli, uyari, sanal, onceki=None):
    """canli / uyari: olculmus kararlar (gun alaniyla). sanal: sanal hesabin o aydaki islemleri [net]. onceki: gecen ayin denetimi."""
    from secim import ADLAR
    dk = lambda an: int(an[:2]) * 60 + int(an[3:5])
    r = {"genel": olc(canli), "basabas": basabas(canli), "sanal": {"islem": len(sanal), "net": round(sum(sanal), 2)},
         "tur": {t: olc([x for x in canli + uyari if x["tur"] == t]) for t in sorted({x["tur"] for x in canli + uyari})},
         "saat": {ad: olc([x for x in canli if bas <= dk(x["an"]) < bit]) for ad, bas, bit in SAATLER}}
    g, bulgu = r["genel"], []
    if not yeterli(g):
        bulgu.append(f"Az veri: {g['islem']} karar, {g['gun']} gün. Sonuç çıkarmak için erken.")
    else:
        if g["ort"] <= 0:
            bulgu.append(f"Gün içi sinyaller zarar ettirdi: {g['gun']} günün " + (f"{g['arti_gun']} tanesi artıda." if g["arti_gun"] else "hiçbiri artıda değil."))
        if g["hedef"] < 15:
            bulgu.append(f"Hedefe ulaşan karar az: %{g['hedef']}. Stop olan: %{g['stop']}.")
        saat = {k: o for k, o in r["saat"].items() if yeterli(o)}
        if len(saat) > 1 and all(o["ort"] <= 0 for o in saat.values()):
            bulgu.append("Hiçbir saat dilimi kazandırmadı.")
    tur = {k: o for k, o in r["tur"].items() if yeterli(o)}
    for t, o in tur.items():
        if o["ort"] > 0 and o["guven"] >= GUVEN:
            bulgu.append(f"{ADLAR.get(t, t)} kazandırdı (ort. {o['ort']:+.2f} $). Tek ay yetmez, izlemeye devam.")
    kotu = min(tur, key=lambda t: tur[t]["ort"], default=None)
    if kotu and tur[kotu]["ort"] < 0:
        bulgu.append(f"En kötüsü {ADLAR.get(kotu, kotu)}: {tur[kotu]['islem']} karar, %{tur[kotu]['kazanan']} kazandı, ort. {tur[kotu]['ort']:+.2f} $.")
    if onceki:
        eski = onceki.get("tur", {})
        tekrar = [ADLAR.get(t, t) for t, o in tur.items() if o["ort"] < 0 and t in eski and yeterli(eski[t]) and eski[t]["ort"] < 0]
        if tekrar:
            bulgu.append("Tekrarlanan hata, iki aydır zararda: " + ", ".join(tekrar) + ".")
        if yeterli(g) and yeterli(onceki.get("genel", {"islem": 0, "gun": 0})):
            bulgu.append(f"Geçen aya göre karar başına {g['ort'] - onceki['genel']['ort']:+.2f} $ fark.")
    r["bulgu"] = bulgu
    return r


def mesaj(ay, r):
    g, radar = r["genel"], r["tur"].get("radar")
    s = [f"🧾 AYLIK KARAR DENETİMİ · {ay_adi(ay)}", ""]
    if g["islem"]:
        bb = f" (başa baş için %{r['basabas']} gerekirdi)" if r["basabas"] is not None else ""
        s.append(f"Gün içi: {g['islem']} karar, {g['gun']} gün. %{g['kazanan']} kazandı{bb}, ort. {g['ort']:+.2f} $")
    if radar:
        s.append(f"Radar: {radar['islem']} karar, %{radar['kazanan']} kazandı, ort. {radar['ort']:+.2f} $" + ("" if yeterli(radar) else " (az veri)"))
    s.append(f"Sanal hesap: {r['sanal']['islem']} işlem, {r['sanal']['net']:+.2f} $" if r["sanal"]["islem"] else "Sanal hesap: işlem yok")
    return "\n".join(s + [""] + [f"• {x}" for x in r["bulgu"]] + ["", "200 $'lık işlem, masraf düşülmüş. Gerçek para değil."])


def aylik(bugun, canli_sonuc, uyari_sonuc, bildirim=True):
    """Gecen ay henuz denetlenmediyse denetler, yazar ve tek mesaj atar. Olculemeyen gun varsa ayin 10'una kadar bekler."""
    ay, d = onceki_ay(bugun), b.json_oku(DOSYA, {})
    if ay in d:
        return None
    sec = lambda s: [dict(x, gun=g) for g in sorted(s) if g[:7] == ay for x in s[g]]
    canli, uyari = sec(canli_sonuc), sec(uyari_sonuc)
    kaynak = b.json_oku(os.path.join(b.DURUM_DIR, "canli.json"), {})
    eksik = [g for g in kaynak if g[:7] == ay and g not in canli_sonuc]
    if not canli + uyari or eksik and int(bugun[8:]) < 10:
        print("DENETIM bekliyor:", ay, "karar", len(canli) + len(uyari), "olculmemis gun", eksik)
        return None
    hesap = b.json_oku(os.path.join(b.DURUM_DIR, "sanal_alpaca.json"), {})
    sanal = [i["net"] for g, x in hesap.items() if g[:7] == ay for i in x.get("islemler", [])]
    r = denetle(canli, uyari, sanal, d.get(onceki_ay(ay + "-01")))
    d[ay] = r
    b.json_yaz(DOSYA, d)                                      # once yaz: mesaj iki kez gitmesin
    print("DENETIM", ay, r["genel"], r["bulgu"])
    if bildirim:
        b.bildir(mesaj(ay, r) + b.FOOTER, "Nasdaq DENETIM", "default", "receipt")
    return r
