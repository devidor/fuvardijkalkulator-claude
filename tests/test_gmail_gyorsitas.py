"""Gyorsítás és levéllista: dátumszűrés, lapozás, kijelölés, kötegelt export, atomikus írás, duplikáció."""

import threading
from datetime import date, datetime, timedelta, timezone

import pytest

import email_extraction as ee
import gmail_client as gc
import gmail_lista as gl
import sheets_client as sc
import sheets_export as sx
from email_schema import FuvarIgenyAdat
from sheets_hamis import HamisSheets


def b(x, bizonyossag="biztos"):
    return {"ertek": x, "bizonyossag": bizonyossag}


def tetel(**kw):
    t = {"darab": b(12), "hossz_cm": b(120), "szelesseg_cm": b(80), "magassag_cm": b(160), "suly_kg": b(600)}
    t.update(kw)
    return t


def adat(*tetelek, **kw):
    nyers = {"felrakas_irsz": b("8000"), "felrakas_hely": b("Székesfehérvár"), "lerakas_irsz": b("1230"),
             "lerakas_hely": b("Wien"), "tetelek": list(tetelek) or [tetel()]}
    nyers.update(kw)
    return FuvarIgenyAdat.from_dict(nyers)


# ---------------------------------------------------------------------------
# Dátumszűrés (Europe/Budapest)
# ---------------------------------------------------------------------------

MA = date(2026, 12, 7)


@pytest.mark.parametrize("idoszak, vart", [
    (gl.IDOSZAK_MA, (MA, MA)),
    (gl.IDOSZAK_TEGNAP, (date(2026, 12, 6), date(2026, 12, 6))),
    (gl.IDOSZAK_7, (date(2026, 12, 1), MA)),
    (gl.IDOSZAK_30, (date(2026, 11, 8), MA)),
    (gl.IDOSZAK_OSSZES, (None, None)),
    (None, (date(2026, 12, 1), MA)),
])
def test_idoszak_tartomany(idoszak, vart):
    assert gl.idoszak_tartomany(idoszak, MA) == vart


def test_egyeni_tartomany_es_felcserelt_datumok():
    assert gl.idoszak_tartomany(gl.IDOSZAK_EGYENI, MA, date(2026, 12, 1), date(2026, 12, 5)) == (
        date(2026, 12, 1), date(2026, 12, 5))
    assert gl.idoszak_tartomany(gl.IDOSZAK_EGYENI, MA, date(2026, 12, 5), date(2026, 12, 1)) == (
        date(2026, 12, 1), date(2026, 12, 5))


def test_lekerdezes_magyar_ejfeltol_magyar_ejfelig():
    q = gc.lekerdezes(date(2026, 12, 7), date(2026, 12, 7))
    after, before = (int(x.split(":")[1]) for x in q.split())
    # Télen UTC+1: 2026.12.07. 00:00 helyi = 12.06. 23:00 UTC; a vége 12.07. 23:00 UTC (kizárólagos).
    assert datetime.fromtimestamp(after, timezone.utc) == datetime(2026, 12, 6, 23, 0, tzinfo=timezone.utc)
    assert datetime.fromtimestamp(before, timezone.utc) == datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc)
    nyar = gc.lekerdezes(date(2026, 7, 1), None)  # nyári időszámítás: UTC+2
    assert datetime.fromtimestamp(int(nyar.split(":")[1]), timezone.utc) == datetime(2026, 6, 30, 22, 0,
                                                                                    tzinfo=timezone.utc)
    assert gc.lekerdezes(None, None) == ""


def test_ma_budapest_szerint():
    # 2026.12.07. 23:30 UTC = 12.08. 00:30 Budapesten → a „ma” már 12.08.
    assert gl.ma_budapest(datetime(2026, 12, 7, 23, 30, tzinfo=timezone.utc)) == date(2026, 12, 8)


def test_datum_szoveg():
    ms = int(datetime(2026, 12, 7, 7, 15, tzinfo=timezone.utc).timestamp() * 1000)
    assert gc.datum_szoveg(ms) == "2026.12.07. 08:15"


# ---------------------------------------------------------------------------
# Gmail: azonosítók (lapozva), párhuzamos fejlécek
# ---------------------------------------------------------------------------


class V:
    def __init__(self, adat_, status=200):
        self.status_code = status
        self._a = adat_

    def json(self):
        return self._a


def test_azonositok_lapozva_es_szurve():
    hivasok = []

    def get(url, headers=None, params=None, timeout=None):
        hivasok.append(dict(params))
        kezdo = int(params.get("pageToken") or 0)
        ids = [f"m{i}" for i in range(kezdo, min(kezdo + params["maxResults"], 1200))]
        v = {"messages": [{"id": i} for i in ids]}
        if kezdo + params["maxResults"] < 1200:
            v["nextPageToken"] = str(kezdo + params["maxResults"])
        return V(v)

    lista = gc.azonositok_lekerese("tok", "after:1 before:2", get=get)
    assert len(lista.idk) == 1200 and not lista.csonkolt and len(hivasok) == 3
    assert all(h["q"] == "after:1 before:2" and h["labelIds"] == "INBOX" and "messages/id" in h["fields"]
               for h in hivasok)
    assert gc.azonositok_lekerese("tok", get=get, korlat=600).csonkolt


def test_fejlecek_parhuzamosan_sorrendtartoan():
    aktiv, csucs, zar = [0], [0], threading.Lock()

    def get(url, headers=None, params=None, timeout=None):
        with zar:
            aktiv[0] += 1
            csucs[0] = max(csucs[0], aktiv[0])
        threading.Event().wait(0.02)
        with zar:
            aktiv[0] -= 1
        uid = url.rsplit("/", 1)[1]
        assert params["format"] == "metadata" and "fields" in params  # törzs nélkül
        return V({"id": uid, "internalDate": "1796630400000", "snippet": "",
                  "payload": {"headers": [{"name": "Subject", "value": f"T {uid}"}]}})

    idk = [f"x{i}" for i in range(20)]
    fejek = gc.fejlecek_lekerese("tok", idk, get=get)
    assert [f.id for f in fejek] == idk and fejek[3].targy == "T x3" and fejek[0].erkezes_ms == 1796630400000
    assert csucs[0] > 1  # ténylegesen párhuzamosan futott


# ---------------------------------------------------------------------------
# Kijelölés, állapot, lapozás
# ---------------------------------------------------------------------------


def test_allapot_es_szamok():
    index = {"a": "Feldolgozható", "b": "Hiányos", "c": "Ellenőrzendő"}
    assert [gl.allapot(i, index) for i in "abcd"] == ["Exportálva", "Hiányos", "Ellenőrzendő", "Új"]
    assert gl.allapot("a", None) == "–"
    sz = gl.szamok(list("abcde"), {"a", "e"}, index)
    assert (sz.talalat, sz.kivalasztva, sz.exportalva, sz.var) == (5, 2, 3, 2)
    assert gl.nem_exportaltak(list("abcde"), index) == {"d", "e"}


def test_tabla_szerkesztes_kijeloles_es_megnyitas():
    oldal = ["a", "b", "c"]
    v = gl.tabla_szerkesztes({0: {"Kiválasztás": True}, 2: {"Megnyitás": True}}, oldal, {"x"}, None)
    assert v.kijelolt == {"x", "a"} and v.megnyitott == "c" and v.valtozott
    v = gl.tabla_szerkesztes({0: {"Kiválasztás": False}, 2: {"Megnyitás": False}}, oldal, {"a", "x"}, "c")
    assert v.kijelolt == {"x"} and v.megnyitott is None
    assert gl.tabla_szerkesztes({9: {"Kiválasztás": True}}, oldal, set(), None).kijelolt == set()


def test_lapozas():
    idk = [str(i) for i in range(120)]
    assert gl.oldalak_szama(120) == 3 and gl.oldalak_szama(0) == 1
    assert gl.oldal_idk(idk, 2) == idk[100:]


# ---------------------------------------------------------------------------
# Google Sheets: egyetlen olvasás, atomikus írás, újrapróbálás
# ---------------------------------------------------------------------------


def kliens_(tabla=None):
    tabla = tabla or HamisSheets()
    k = sc.SheetsKliens("teszt-tabla", tabla)
    k.elokeszites()
    return k, tabla


def test_mindket_lap_egy_hivassal():
    k, tabla = kliens_()
    k.atomikus_hozzaadas([[1, 2, 3, 4, 5, "0800", "A", "1", "B", "FK-1"]], [["FK-1", "m1"]])
    n = len(tabla.hivasok)
    fo, tech = k.mindket_lap()
    assert len(tabla.hivasok) == n + 1 and fo[0][5] == "0800" and tech[0][1] == "m1"


def test_atomikus_iras_hiba_eseten_semmi_nem_kerul_be():
    k, tabla = kliens_()
    k.lap_idk = {sc.FO_LAP: k.lap_idk[sc.FO_LAP], sc.TECH_LAP: 999}  # a technikai lap közben eltűnt
    with pytest.raises(sc.SheetsHiba):
        k.atomikus_hozzaadas([[1, 2, 3, 4, 5, "", "", "", "", "FK-1"]], [["FK-1", "m1"]])
    assert tabla.fo() == [] and tabla.tech() == []


def test_kereskorlat_eseten_ujraproba(monkeypatch):
    monkeypatch.setattr(sc, "UJRAPROBALAS_VARAKOZAS", (0, 0))
    k, tabla = kliens_()
    eredeti = tabla.request
    hibak = [429]

    def request(method, url, **kw):
        if hibak:
            hibak.pop()
            return type("R", (), {"status_code": 429, "content": b"", "json": lambda self: {}})()
        return eredeti(method, url, **kw)
    tabla.request = request
    k.atomikus_hozzaadas([[1, 2, 3, 4, 5, "", "", "", "", "FK-1"]], [["FK-1", "m1"]])
    assert len(tabla.fo()) == 1  # egyszer íródott be, a 429 után

    tabla.request = lambda *a, **kw: type("R", (), {"status_code": 429, "content": b"", "json": lambda s: {}})()
    with pytest.raises(sc.SheetsHiba, match="kéréskorlát"):
        k.mindket_lap()


# ---------------------------------------------------------------------------
# Kötegelt export
# ---------------------------------------------------------------------------


def lekero(token, uid):
    return gc.Level(uid, "Ügyfél", f"Ajánlatkérés {uid}", "Mon, 07 Dec 2026 08:15:00 +0100", f"törzs {uid}")


def kinyero_(hivasok, adatok=None, hibas=()):
    zar = threading.Lock()

    def kinyero(szoveg):
        uid = szoveg.rsplit(" ", 1)[-1]
        with zar:
            hivasok.append(uid)
        if uid in hibas:
            raise ee.KinyerasiHiba("Az AI-szolgáltatás túlterhelt.")
        return ee.KinyerasEredmeny((adatok or {}).get(uid) or adat(tetel(darab=b(len(hivasok)))), "ai")
    return kinyero


@pytest.mark.parametrize("n", [1, 5, 10, 50])
def test_kotegelt_export_pontos_sorszam_duplikacio_nelkul(n):
    k, tabla = kliens_()
    hivasok = []
    idk = [f"m{i}" for i in range(n)]
    e = sx.kotegelt_exportalas("tok", idk, k, kinyero_(hivasok), lekero)
    assert len(e.sikeres) == n and not e.hibak and len(tabla.fo()) == n and len(tabla.tech()) == n
    assert sorted(s[1] for s in tabla.tech()) == sorted(idk)
    assert {s[9] for s in tabla.fo()} == {sx.fuvar_azonosito(i) for i in idk}
    # Ismételt exportálás: semmi új sor, AI-hívás sem.
    e2 = sx.kotegelt_exportalas("tok", idk, k, kinyero_(hivasok), lekero)
    assert len(e2.duplikalt) == n and not e2.sikeres and len(hivasok) == n and len(tabla.fo()) == n
    # Sheets-hívások: 1 index-olvasás + levelenként 1 atomikus írás (előkészítés nélkül, mert már kész).
    assert e2.hivasok["Google Sheets"] - e.hivasok["Google Sheets"] == 1


def test_tobbtetelesbol_megfelelo_szamu_sor_es_hianyos_ures_cella():
    k, tabla = kliens_()
    adatok = {"m1": adat(tetel(), tetel(darab=b(3), hossz_cm=b(200)), tetel(magassag_cm=b("", "hianyzik"))),
              "m2": adat(tetel(szelesseg_cm=b("", "hianyzik"), suly_kg=b("", "hianyzik")))}
    e = sx.kotegelt_exportalas("tok", ["m1", "m2"], k, kinyero_([], adatok), lekero)
    assert e.sorok == 4 and len(tabla.fo()) == 4
    fid = sx.fuvar_azonosito("m1")
    m1 = sorted((s for s in tabla.fo() if s[9].startswith(fid)), key=lambda s: s[9])
    assert [s[9] for s in m1] == [f"{fid}-1", f"{fid}-2", f"{fid}-3"] and m1[2][3] == ""
    m2 = next(s for s in tabla.fo() if s[9] == sx.fuvar_azonosito("m2"))
    assert m2[2] == "" and m2[4] == ""  # hiányzó méret és tömeg: üres, nem kitalált


def test_reszleges_hiba_utan_ujraprobalas_duplikacio_nelkul():
    k, tabla = kliens_()
    hivasok = []
    e = sx.kotegelt_exportalas("tok", ["m1", "m2", "m3"], k, kinyero_(hivasok, hibas={"m2"}), lekero)
    assert len(e.sikeres) == 2 and [h[0] for h in e.hibak] == ["m2"] and len(tabla.fo()) == 2
    e2 = sx.kotegelt_exportalas("tok", ["m1", "m2", "m3"], k, kinyero_(hivasok), lekero)
    assert len(e2.sikeres) == 1 and sorted(e2.duplikalt) == ["m1", "m3"] and len(tabla.fo()) == 3
    assert sorted(hivasok) == ["m1", "m2", "m2", "m3"]  # a sikeresek nem mentek újra AI-ra


def test_feldolgozas_valoban_parhuzamos():
    k, _ = kliens_()
    sorompo = threading.Barrier(4, timeout=5)

    def lassu_lekero(token, uid):
        sorompo.wait()  # csak akkor jut tovább, ha 4 levél egyszerre fut
        return lekero(token, uid)
    e = sx.kotegelt_exportalas("tok", [f"m{i}" for i in range(4)], k, kinyero_([]), lassu_lekero, max_parhuzamos=4)
    assert len(e.sikeres) == 4 and not e.hibak


def test_sheets_irasi_hiba_leallit_es_nem_hagy_felig_irt_levelet():
    k, tabla = kliens_()
    k.lap_idk = {sc.FO_LAP: k.lap_idk[sc.FO_LAP], sc.TECH_LAP: 999}
    e = sx.kotegelt_exportalas("tok", ["m1", "m2"], k, kinyero_([]), lekero, max_parhuzamos=1)
    assert not e.sikeres and len(e.hibak) == 2 and tabla.fo() == [] and tabla.tech() == []


def test_lejart_gmail_engedely_megallitja_a_koteget():
    k, tabla = kliens_()

    def hibas(token, uid):
        raise gc.GmailHiba("lejárt", ujrahitelesites=True)
    e = sx.kotegelt_exportalas("tok", ["m1", "m2", "m3"], k, kinyero_([]), hibas, max_parhuzamos=1)
    assert e.ujrahitelesites and not e.sikeres and tabla.fo() == []


def test_visszajelzes_a_fo_szalon_es_vegallapot():
    k, _ = kliens_()
    fo_szal = threading.get_ident()
    jelzesek = []

    def jelez(kesz, osszes, szoveg):
        assert threading.get_ident() == fo_szal
        jelzesek.append((kesz, osszes, szoveg))
    sx.kotegelt_exportalas("tok", ["m1", "m2", "m3"], k, kinyero_([]), lekero, visszajelzes=jelez)
    assert jelzesek[-1][:2] == (3, 3) and any("AI-adatkinyerés" in j[2] for j in jelzesek)
    assert any("duplikációk ellenőrzése" in j[2] for j in jelzesek)
