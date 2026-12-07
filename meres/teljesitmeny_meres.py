"""Teljesítménymérés: Gmail → AI → validálás → Google Sheets export, fejlesztés előtt és után.

Élő Gmail-, Sheets- és AI-hozzáférés nélkül fut: a valódi programkódot hajtja végre, a hálózati
szolgáltatásokat pedig késleltetett utánzatok helyettesítik. Két dolgot mér:

1. **API-hívások száma** – pontos, a valódi kódút hívásait számolja (Gmail, Sheets, OAuth-token, AI).
2. **Időtartam** – a feltételezett hálózati késleltetésekkel (KESLELTETES) mért falióra-idő.
   A késleltetések nagyságrendi becslések, nem éles mérések; az éles időket az alkalmazás az
   exportálás után a „Mérés” táblázatban mutatja.

Futtatás:  py meres/teljesitmeny_meres.py            (előtte + utána, ha az új kód elérhető)
"""

from __future__ import annotations

import os
import statistics
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone

GYOKER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [GYOKER, os.path.join(GYOKER, "tests")]

import email_extraction as ee  # noqa: E402
import gmail_client as gc  # noqa: E402
import sheets_client as sc  # noqa: E402
import sheets_export as sx  # noqa: E402
from email_schema import FuvarIgenyAdat  # noqa: E402
from sheets_hamis import HamisSheets  # noqa: E402

# Feltételezett hálózati késleltetések (másodperc). Az AI-kinyerés a domináns tétel.
KESLELTETES = {
    "gmail_list": 0.25,     # messages.list
    "gmail_get": 0.15,      # messages.get (metadata vagy full)
    "sheets_olvas": 0.30,   # values.get / metaadat
    "sheets_ir": 0.45,      # append / batchUpdate
    "oauth_token": 0.20,    # szolgáltatásfiók-token kérése (munkamenetenként egyszer)
    "ai": 8.0,              # Claude-kinyerés (sonnet-5-5, effort medium, gondolkodással)
}
SKALA = float(os.environ.get("MERES_SKALA", "0.02"))  # gyorsított futás; az eredmény visszaskálázva


class Szamlalo:
    def __init__(self):
        self.c = Counter()
        self.zar = threading.Lock()

    def __call__(self, nev):
        with self.zar:
            self.c[nev] += 1
        time.sleep(KESLELTETES[nev] * SKALA)


def adat(i: int) -> FuvarIgenyAdat:
    b = lambda x: {"ertek": x, "bizonyossag": "biztos"}  # noqa: E731
    return FuvarIgenyAdat.from_dict({
        "felrakas_irsz": b("8000"), "felrakas_hely": b("Székesfehérvár"), "lerakas_irsz": b("1230"),
        "lerakas_hely": b("Wien"),
        "tetelek": [{"darab": b(i % 20 + 1), "hossz_cm": b(120), "szelesseg_cm": b(80), "magassag_cm": b(160),
                     "suly_kg": b(500)}]})


class KesleltetettSheets(HamisSheets):
    """A memóriabeli Sheets-utánzat hívásonkénti késleltetéssel és token-kéréssel munkamenetenként."""

    def __init__(self, szamlalo: Szamlalo, tabla: HamisSheets | None = None):
        if tabla is not None:
            self.__dict__ = tabla.__dict__  # közös adat, új „munkamenet”
        else:
            super().__init__()
        self._sz = szamlalo
        self._token = False

    def request(self, method, url, **kw):
        if not self._token:
            self._sz("oauth_token")
            self._token = True
        self._sz("sheets_olvas" if method == "GET" else "sheets_ir")
        return super().request(method, url, **kw)


def gmail_utanzat(szamlalo: Szamlalo, n_postafiok: int):
    def get(url, headers=None, params=None, timeout=None):
        utvonal = url.removeprefix(gc.API + "/")
        if utvonal == "messages":
            szamlalo("gmail_list")
            meret = int((params or {}).get("maxResults", 10))
            kezdo = int((params or {}).get("pageToken") or 0)
            ids = [f"m{i:04d}" for i in range(kezdo, min(kezdo + meret, n_postafiok))]
            valasz = {"messages": [{"id": i} for i in ids], "resultSizeEstimate": n_postafiok}
            if kezdo + meret < n_postafiok:
                valasz["nextPageToken"] = str(kezdo + meret)
            return _V(valasz)
        szamlalo("gmail_get")
        i = utvonal.removeprefix("messages/")
        n = int(i[1:])
        return _V({"id": i, "internalDate": str(1764500000000 + n * 3600_000), "snippet": "6 raklap ajánlatkérés",
                   "payload": {"headers": [{"name": "Subject", "value": f"Ajánlatkérés {n}"},
                                           {"name": "From", "value": "Ügyfél <u@example.com>"}],
                               "mimeType": "text/plain",
                               "body": {"data": "QWrDoW5sYXRrw6lyw6lzIDEyIHJha2xhcA"}}})
    return get


class _V:
    status_code = 200

    def __init__(self, adat_):
        self._a = adat_

    def json(self):
        return self._a


def kinyero_utanzat(szamlalo: Szamlalo):
    def kinyero(szoveg, *a, **kw):
        szamlalo("ai")
        return ee.KinyerasEredmeny(adat(len(szoveg)), mod="ai", forras="meres")
    return kinyero


MOST = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)


def elotte(n: int) -> tuple[float, Counter]:
    """A fejlesztés előtti folyamat, ahogy az app futtatta: lista (utolsó 10) + levelenként egy kattintás:
    új Sheets-munkamenet → level_exportalasa (előkészítés, duplikációs olvasás, Gmail, AI, 2 írás) →
    a lista frissítése új munkamenettel (előkészítés + 2 olvasás)."""
    sz = Szamlalo()
    get = gmail_utanzat(sz, max(n, 10))
    tabla = HamisSheets()
    sc.SheetsKliens("teszt-tabla", tabla).elokeszites()  # a táblázat már létezik
    kinyero = kinyero_utanzat(sz)
    t0 = time.perf_counter()
    gc.utolso_levelek("tok", 10, get=get)  # „Utolsó 10 e-mail lekérése”
    for i in range(n):
        uid = f"m{i:04d}"
        kliens = sc.SheetsKliens("teszt-tabla", KesleltetettSheets(sz, tabla))
        sx.level_exportalasa("tok", uid, kliens, kinyero, MOST,
                             lekero=lambda tok, u: gc.level_lekerese(tok, u, get=get))
        friss = sc.SheetsKliens("teszt-tabla", KesleltetettSheets(sz, tabla))
        friss.elokeszites()
        sx.sorok_osszekapcsolasa(friss.fo_sorok(), friss.tech_sorok())
    return (time.perf_counter() - t0) / SKALA, sz.c


def utana(n: int) -> tuple[float, Counter] | None:
    """A fejlesztés utáni folyamat, ahogy az app futtatja: keresés (azonosítók + az első oldal 50 fejléce
    párhuzamosan + a táblázat állapotindexe, munkamenetenként egy Sheets-klienssel) → a kiválasztott n levél
    kötegelt, párhuzamos exportálása → a táblázatlista frissítése (1 olvasás)."""
    if not hasattr(sx, "kotegelt_exportalas"):
        return None
    sz = Szamlalo()
    get = gmail_utanzat(sz, max(n, 50))
    tabla = HamisSheets()
    sc.SheetsKliens("teszt-tabla", tabla).elokeszites()  # a táblázat már létezik
    kinyero = kinyero_utanzat(sz)
    t0 = time.perf_counter()
    kliens = sc.SheetsKliens("teszt-tabla", KesleltetettSheets(sz, tabla))  # a munkamenet egyetlen kliense
    lista = gc.azonositok_lekerese("tok", gc.lekerdezes(None, None), get=get)
    fejek = gc.fejlecek_lekerese("tok", lista.idk[:50], get=get)
    kliens.elokeszites()
    kliens.mindket_lap()  # állapotindex a listához
    eredmeny = sx.kotegelt_exportalas("tok", lista.idk[:n], kliens, kinyero, most=MOST,
                                      lekero=lambda tok, u: gc.level_lekerese(tok, u, get=get))
    kliens.mindket_lap()  # a „Beérkezett fuvarajánlat-kérések” lista frissítése
    ido = (time.perf_counter() - t0) / SKALA
    assert len(eredmeny.sikeres) == n and not eredmeny.hibak, eredmeny.hibak
    assert len(tabla.fo()) == n and len(fejek) == 50  # pontosan n sor, duplikáció nélkül
    return ido, sz.c


def main():
    sorok = []
    for n in (1, 5, 10, 50):
        e_ido, e_c = elotte(n)
        u = utana(n)
        sorok.append((n, e_ido, e_c, u))
        print(f"n={n:>2}  előtte {e_ido:7.1f} s  {dict(e_c)}", flush=True)
        if u:
            print(f"      utána  {u[0]:7.1f} s  {dict(u[1])}", flush=True)
    print("\n| E-mailek | Előtte | Utána | Gyorsulás | Sheets-hívás (előtte → utána) | Gmail-hívás | AI-hívás |")
    print("|---|---|---|---|---|---|---|")
    for n, e_ido, e_c, u in sorok:
        sh_e = e_c["sheets_olvas"] + e_c["sheets_ir"]
        gm_e = e_c["gmail_list"] + e_c["gmail_get"]
        if u:
            u_ido, u_c = u
            sh_u = u_c["sheets_olvas"] + u_c["sheets_ir"]
            gm_u = u_c["gmail_list"] + u_c["gmail_get"]
            gyors = (1 - u_ido / e_ido) * 100
            print(f"| {n} | {e_ido:.1f} s | {u_ido:.1f} s | {gyors:.0f} % | {sh_e} → {sh_u} | {gm_e} → {gm_u} | "
                  f"{e_c['ai']} → {u_c['ai']} |")
        else:
            print(f"| {n} | {e_ido:.1f} s | – | – | {sh_e} | {gm_e} | {e_c['ai']} |")


if __name__ == "__main__":
    main()
