"""Hibás / szokatlan formátumú AI-adat a felületen: nincs összeomlás, nincs önkényes alapérték,
az automatikus kalkuláció leáll – kézi beillesztéssel és Gmail-ből is (mockolt AI, Google és Gmail)."""

import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import ajanlat_folyamat as af
import distance
import email_extraction as ee
import gmail_client as gc
import gmail_oauth as go
from email_schema import FuvarIgenyAdat

APP = str(Path(__file__).resolve().parent.parent / "app.py")
KINYERES = "🔍 Fuvaradatok kinyerése"
GMAIL_KINYERES = "🔍 Fuvaradatok kinyerése a kiválasztott levélből"
SZAMITAS = "⚡ Átadás + számítás + ajánlat"

ALAP = {"felrakas_hely": {"ertek": "Székesfehérvár", "bizonyossag": "biztos"},
        "felrakas_orszagkod": {"ertek": "HU", "bizonyossag": "biztos"},
        "lerakas_hely": {"ertek": "Wien", "bizonyossag": "biztos"},
        "lerakas_orszagkod": {"ertek": "AT", "bizonyossag": "biztos"}}
JO_TETEL = {"nev": "EUR-raklap", "darab": {"ertek": 12, "bizonyossag": "biztos"},
            "hossz_cm": {"ertek": 120, "bizonyossag": "biztos"}, "szelesseg_cm": {"ertek": 80, "bizonyossag": "biztos"},
            "magassag_cm": {"ertek": 160, "bizonyossag": "biztos"}, "suly_kg": {"ertek": 600, "bizonyossag": "biztos"},
            "halmozhato": {"ertek": False, "bizonyossag": "biztos"}, "raklaptipus": {"ertek": "EUR", "bizonyossag": "biztos"}}
HIBAS = {
    **ALAP,
    # Az élő hiba: szöveg a felrakóhelyek számában → int() ValueError.
    "felrako_helyek_szama": "2 (Székesfehérvár, Tatabánya)",
    "lerako_helyek_szama": {"ertek": "kettő", "bizonyossag": "biztos"},
    "tetelek": [{"nev": "Raklap", "darab": {"ertek": "tizenkettő", "bizonyossag": "biztos"},
                 "hossz_cm": "1,2 m", "szelesseg_cm": {"ertek": "80", "bizonyossag": "biztos"},
                 "magassag_cm": {"ertek": 9999, "bizonyossag": "biztos"}, "suly_kg": "",
                 "ossz_suly_kg": "kb. 7 tonna", "halmozhato": "igen", "halmozasi_szint": "sok"}],
}
def _b(ertek):
    return {"ertek": ertek, "bizonyossag": "biztos"}


# Szabályos szerkezet, „biztos” jelölés, de a számok szövegként érkeznek → számmá alakulnak.
# (Jelölés nélküli puszta érték „bizonytalan” lesz, és megállítja az automatikát – lásd a hibás esetet.)
SZOVEGES_DE_ERVENYES = {**ALAP, "felrako_helyek_szama": _b("1"), "lerako_helyek_szama": _b("1.0"),
                        "tetelek": [{**JO_TETEL, "darab": _b("12"), "hossz_cm": _b("120"),
                                     "magassag_cm": _b("160,0")}]}


def ai_valasz(monkeypatch, nyers: dict) -> list:
    """A meglévő AI-modul útját járja be (normalizálás + validálás), csak a modellhívás mockolt."""
    hivasok = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teszt-kulcs")
    monkeypatch.setattr(ee, "ANTHROPIC_ELERHETO", True)
    monkeypatch.setattr(ee, "_hivja_a_modellt", lambda szoveg, *a: hivasok.append(szoveg) or nyers)
    ee._GYORSITOTAR.clear()
    return hivasok


@pytest.fixture(autouse=True)
def kornyezet(monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_EMBED_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "teszt-kulcs")
    monkeypatch.setattr(distance, "google_tavolsag", lambda h, v, k, **_: distance.Tavolsag(262.0, None, "google"))


def futtat(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def kattint(at: AppTest, felirat: str) -> AppTest:
    at.button[[b.label for b in at.button].index(felirat)].click()
    return futtat(at)


def szoveg(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown) + " " + " ".join(e.value for e in at.error)


def kezi(monkeypatch, nyers) -> AppTest:
    ai_valasz(monkeypatch, nyers)
    at = futtat(AppTest.from_file(APP, default_timeout=90))
    at.text_area(key="ai_level_szoveg").set_value("Fuvarigény Székesfehérvár – Wien (teszt).")
    return kattint(futtat(at), KINYERES)


# ---------------------------------------------------------------------------
# Kézi beillesztés
# ---------------------------------------------------------------------------


def test_kezi_hibas_adat_nem_omlik_ossze_es_nem_helyettesit(monkeypatch):
    at = kezi(monkeypatch, HIBAS)
    ss = at.session_state
    # Nincs önkényes 1-es / 1,0-s érték: az érvénytelen és hiányzó mezők üresek.
    assert ss["ai_f_db"] is None and ss["ai_l_db"] is None
    for mezo in ("darab", "hossz_cm", "suly_kg", "magassag_cm", "ossz_suly"):
        assert ss[f"ai_t_0_{mezo}"] is None, mezo
    assert ss["ai_t_0_szelesseg_cm"] == 80.0  # szövegként érkezett, de érvényes szám
    assert ss["ai_t_0_halmozas_ismert"] is False  # „halmozható”, de a szint ismeretlen
    s = szoveg(at)
    assert "Hibás adat – felrakóhelyek száma: érvénytelen érték" in s and "adja meg kézzel" in s
    assert "rakomány: hosszúság (cm): érvénytelen érték" in s and "tartományon kívül" in s


def test_kezi_hibas_adatnal_a_szamitas_leall(monkeypatch):
    at = kezi(monkeypatch, HIBAS)
    eredeti = list(at.session_state["csoport_idk"])
    at = kattint(at, SZAMITAS)
    ss = at.session_state
    assert ss["ai_folyamat_akadaly"] and "ai_folyamat" not in ss and ss["csoport_idk"] == eredeti
    s = szoveg(at)
    assert "nem indult el" in s and "hiányos alapadat" in s


def test_kezi_szovegkent_kapott_ervenyes_szamok_atmennek(monkeypatch):
    at = kattint(kezi(monkeypatch, SZOVEGES_DE_ERVENYES), SZAMITAS)
    ss = at.session_state
    assert ss["ai_f_db"] == 1 and isinstance(ss["ai_t_0_darab"], int) and ss["ai_t_0_hossz_cm"] == 120.0
    assert ss["ai_folyamat"].sikeres and len(ss["csoport_idk"]) == 1
    gid = ss["csoport_idk"][0]
    assert (ss[f"darab_{gid}"], ss[f"hossz_{gid}"], ss[f"mag_{gid}"]) == (12, 120.0, 160.0)


def test_kezi_valtozatlan_hiba_sem_dont_le(monkeypatch):
    """Egy nem várt kivétel a betöltésben sem okoz Streamlit-hibaoldalt."""
    ai_valasz(monkeypatch, SZOVEGES_DE_ERVENYES)
    import ai_adat_validacio as av
    monkeypatch.setattr(av, "validal", lambda adat: (_ for _ in ()).throw(RuntimeError("váratlan")))
    at = futtat(AppTest.from_file(APP, default_timeout=90))
    at.text_area(key="ai_level_szoveg").set_value("Bármi.")
    at = kattint(futtat(at), KINYERES)
    assert "Váratlan hiba" in szoveg(at) or "nem dolgozható fel" in szoveg(at)
    assert "ai_eredmeny" not in at.session_state


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------


def gmail_indit(monkeypatch, nyers) -> tuple[AppTest, list]:
    hivasok = ai_valasz(monkeypatch, nyers)
    monkeypatch.setattr(go.FuggoKeresTar, "felhasznal", lambda self, state, most=None: "ellenorzo")
    monkeypatch.setattr(go, "kod_csere", lambda *a, **kw: go.Token("AT", time.time() + 3600, "RT"))
    monkeypatch.setattr(gc, "profil_cim", lambda token, **_: "fuvar@example.com")
    monkeypatch.setattr(gc, "utolso_levelek", lambda token, db=10, **_: [
        gc.LevelFej("m1", "Ügyfél <u@example.com>", "Fwd: HU-8000 Székesfehérvár – AT-1230 Wien", "", "", 6,
                    ["viszonylat (ország-irányítószám)"])])
    monkeypatch.setattr(gc, "level_lekerese", lambda token, i, **_: gc.Level(i, "Ügyfél", "Ajánlatkérés", "",
                                                                             "12 raklap Székesfehérvár – Wien"))
    at = AppTest.from_file(APP, default_timeout=90)
    at.secrets["gmail"] = {"client_id": "k", "client_secret": "t", "redirect_uri": "https://x.example/"}
    at.query_params.update({"code": "kod", "state": "jo"})
    at = futtat(at)
    at.query_params.clear()
    return kattint(kattint(at, "📥 Utolsó 10 e-mail lekérése"), GMAIL_KINYERES), hivasok


def test_gmail_hibas_adat_megallitja_az_automatikus_kalkulaciot(monkeypatch):
    at, hivasok = gmail_indit(monkeypatch, HIBAS)
    ss = at.session_state
    assert hivasok == ["Tárgy: Ajánlatkérés\n\n12 raklap Székesfehérvár – Wien"]
    assert "gmail_token" in ss  # a Gmail-kapcsolat megmaradt
    assert ss["ai_folyamat_akadaly"] and "ai_folyamat" not in ss and "ai_atadas" not in ss
    akadalyok = " | ".join(ss["ai_folyamat_akadaly"])
    assert "hiányzik – darabszám" in akadalyok and "hiányzik – hosszúság" in akadalyok
    assert "halmozási szint" in akadalyok
    s = szoveg(at)
    assert "nem helyettesíti" in s and "Hibás adat – felrakóhelyek száma" in s


def test_gmail_szoveges_de_ervenyes_adat_automatikusan_szamol(monkeypatch):
    at, _ = gmail_indit(monkeypatch, SZOVEGES_DE_ERVENYES)
    ss = at.session_state
    assert "ai_folyamat_akadaly" not in ss
    assert ss["ai_folyamat"].sikeres and at.number_input(key="fd_km").value == 262


def test_gmail_varatlan_hiba_uzenetet_ad_nem_hibaoldalt(monkeypatch):
    monkeypatch.setattr(af, "automatikus_akadalyok", lambda adat: (_ for _ in ()).throw(RuntimeError("x")))
    at, _ = gmail_indit(monkeypatch, SZOVEGES_DE_ERVENYES)
    assert "Váratlan hiba" in szoveg(at) and "tovább használható" in szoveg(at)
    assert "gmail_token" in at.session_state and "ai_folyamat" not in at.session_state


def test_validalt_eredmeny_az_ai_modulbol_tipushelyes(monkeypatch):
    ai_valasz(monkeypatch, HIBAS)
    e = ee.fuvarigeny_kinyerese("Teszt szöveg.")
    assert isinstance(e.adat, FuvarIgenyAdat) and e.adathibak
    assert e.adat.felrako_helyek_szama.ertek is None and e.adat.tetelek[0].szelesseg_cm.ertek == 80.0
