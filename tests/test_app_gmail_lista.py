"""Az AI e-mail-feldolgozás levéllistája a felületen (AppTest; Gmail, AI és Sheets mockolva)."""

import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import email_extraction as ee
import gmail_client as gc
import gmail_lista as gl
import gmail_oauth as go
import sheets_client as sc
import sheets_export as sx
from email_schema import FuvarIgenyAdat
from sheets_hamis import HamisSheets

APP = str(Path(__file__).resolve().parent.parent / "app.py")
KERESES = "🔎 Levelek keresése"
IDK = [f"m{i:02d}" for i in range(60)]  # 60 találat → 2 oldal (50 + 10)


def b(x):
    return {"ertek": x, "bizonyossag": "biztos"}


ADAT = {"felrakas_irsz": b("8000"), "felrakas_hely": b("Székesfehérvár"), "lerakas_irsz": b("1230"),
        "lerakas_hely": b("Wien"), "tetelek": [{"darab": b(12), "hossz_cm": b(120), "szelesseg_cm": b(80),
                                                  "magassag_cm": b(160), "suly_kg": b(600)}]}


@pytest.fixture
def k(monkeypatch):
    allapot = {"tabla": HamisSheets(), "q": [], "fejlec_kerések": [], "teljes": [], "ai": []}
    kliens = sc.SheetsKliens("teszt-tabla", allapot["tabla"])
    kliens.elokeszites()
    kliens.atomikus_hozzaadas([[1, 1, 1, 1, 1, "", "", "", "", sx.fuvar_azonosito("m00")]],
                              [[sx.fuvar_azonosito("m00"), "m00", "", "", "Feldolgozható"]])  # m00 már exportált
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(go.FuggoKeresTar, "felhasznal", lambda self, state, most=None: "ellenorzo")
    monkeypatch.setattr(go, "kod_csere", lambda *a, **kw: go.Token("AT", time.time() + 3600, "RT"))
    monkeypatch.setattr(gc, "profil_cim", lambda token, **_: "fuvar@example.com")

    def azonositok(token, q="", **_):
        allapot["q"].append(q)
        return gc.AzonositoLista(list(IDK))

    def fejlecek(token, idk, **_):
        allapot["fejlec_kerések"].append(list(idk))
        return [gc.LevelFej(i, "Finian Logistics <ajanlat@example.com>", f"Fuvarajánlat-kérés {i}", "", "", 6,
                            ["ajánlatkérés", "raklap"], erkezes_ms=1796630400000 - int(i[1:]) * 3600_000)
                for i in idk]

    def teljes(token, uid, **_):
        allapot["teljes"].append(uid)
        return gc.Level(uid, "Finian Logistics", f"Fuvarajánlat-kérés {uid}", "Mon, 07 Dec 2026 08:15:00 +0100",
                        f"Teljes levéltörzs {uid}")

    def kinyero(szoveg, *a, **kw):
        allapot["ai"].append(szoveg)
        return ee.KinyerasEredmeny(FuvarIgenyAdat.from_dict(ADAT), mod="ai")

    monkeypatch.setattr(gc, "azonositok_lekerese", azonositok)
    monkeypatch.setattr(gc, "fejlecek_lekerese", fejlecek)
    monkeypatch.setattr(gc, "level_lekerese", teljes)
    monkeypatch.setattr(ee, "fuvarigeny_kinyerese", kinyero)
    monkeypatch.setattr(sc, "munkamenet", lambda konfig: allapot["tabla"])
    return allapot


def futtat(at):
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def kattint(at, felirat):
    at.button[[x.label for x in at.button].index(felirat)].click()
    return futtat(at)


def indit(idoszak=None):
    at = AppTest.from_file(APP, default_timeout=90)
    at.secrets["gmail"] = {"client_id": "k", "client_secret": "t", "redirect_uri": "https://x.example/"}
    at.secrets["sheets"] = {"spreadsheet_id": "teszt-tabla"}
    at.secrets["gcp_service_account"] = {"client_email": "fuvar@projekt.iam.gserviceaccount.com",
                                         "private_key": "-----BEGIN PRIVATE KEY-----teszt"}
    at.query_params.update({"code": "kod", "state": "jo"})
    at = futtat(at)
    at.query_params.clear()
    if idoszak:
        at.session_state["gmail_idoszak"] = idoszak
        at = futtat(at)
    return at


LISTA_METRIKAK = ("Találatok", "Kiválasztva", "Exportálva", "Feldolgozásra vár")


def metrikak(at) -> dict:
    return {m.label: m.value for m in at.metric if m.label in LISTA_METRIKAK}


def test_szures_mai_levelekre_a_gmail_lekerdezesben(k):
    at = kattint(indit(gl.IDOSZAK_MA), KERESES)
    ma = gl.ma_budapest()
    assert k["q"] == [gc.lekerdezes(ma, ma)]


def test_egyeni_datumtartomany(k):
    at = indit(gl.IDOSZAK_EGYENI)
    at.date_input(key="gmail_tol").set_value(date(2026, 12, 1))
    at.date_input(key="gmail_ig").set_value(date(2026, 12, 5))
    at = kattint(futtat(at), KERESES)
    assert k["q"] == [gc.lekerdezes(date(2026, 12, 1), date(2026, 12, 5))]


def test_osszes_level_szures_nelkul(k):
    kattint(indit(gl.IDOSZAK_OSSZES), KERESES)
    assert k["q"] == [""]


def test_szamlalok_es_kijelolo_gombok(k):
    at = kattint(indit(), KERESES)
    assert metrikak(at) == {"Találatok": "60", "Kiválasztva": "0", "Exportálva": "1", "Feldolgozásra vár": "59"}
    at = kattint(at, "Összes kijelölése")
    assert len(at.session_state["gmail_kijelolt"]) == 60 and metrikak(at)["Kiválasztva"] == "60"
    at = kattint(at, "Még nem exportáltak kijelölése")
    assert "m00" not in at.session_state["gmail_kijelolt"] and metrikak(at)["Kiválasztva"] == "59"
    at = kattint(at, "Kijelölés törlése")
    assert metrikak(at)["Kiválasztva"] == "0"


def test_lapozas_csak_a_lathato_oldal_fejleceit_tolti_le(k):
    at = kattint(indit(), KERESES)
    assert k["fejlec_kerések"] == [IDK[:50]]
    at = kattint(at, "Következő ▶")
    assert k["fejlec_kerések"] == [IDK[:50], IDK[50:]]
    at = kattint(at, "◀ Előző")
    assert len(k["fejlec_kerések"]) == 2  # a már letöltött oldal a munkamenetből jön
    assert not k["teljes"]  # a levelek törzse a listához nem töltődik le


def test_teljes_level_megtekintese(k):
    at = kattint(indit(), KERESES)
    at.session_state["gmail_megnyitott"] = "m03"  # a „Megnyitás” jelölőnégyzet megfelelője
    at = futtat(futtat(at))
    assert any(c.value == "Teljes levéltörzs m03" for c in at.code)
    assert k["teljes"] == ["m03"]  # egyszer töltődik le, a munkamenetben gyorsítótárazva


def test_csoportos_export_5_level_egy_kattintassal(k):
    at = kattint(indit(), KERESES)
    at.session_state["gmail_kijelolt"] = {"m00", "m01", "m02", "m03", "m04", "m05"}
    at = futtat(at)
    gomb = at.button(key="gmail_export_gomb")
    assert gomb.label == "📤 Kiválasztott levelek exportálása (6)"
    gomb.click()
    at = futtat(at)
    tabla = k["tabla"]
    assert len(tabla.fo()) == 6  # 1 korábbi + 5 új, duplikáció nélkül
    assert len(k["ai"]) == 5  # a már exportált m00 nem ment AI-ra
    e = at.session_state["gmail_export_eredmeny"]
    assert len(e["sikeres"]) == 5 and e["duplikalt"] == 1 and not e["hibak"]
    assert at.session_state["gmail_kijelolt"] == set()  # a feldolgozott levelek kijelölése megszűnt
    assert metrikak(at)["Exportálva"] == "6"
    s = " ".join(m.value for m in at.markdown)
    assert "Exportálva: 5 levél, 5 táblázatsor." in s and "1 levél már szerepelt" in s
