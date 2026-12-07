"""Gmail → Google Sheets export és táblázatból betöltés a felületen (AppTest; Gmail, AI, Sheets, Google Maps mockolva)."""

import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import country_detect as cd
import distance
import email_extraction as ee
import gmail_client as gc
import gmail_oauth as go
import sheets_client as sc
from email_schema import FuvarIgenyAdat
from sheets_hamis import HamisSheets

APP = str(Path(__file__).resolve().parent.parent / "app.py")
KERESES = "🔎 Levelek keresése"
BETOLTES = "⬇️ Betöltés a kalkulátorba"
MEGEROSITES = "✅ Megerősítés és számítás"
FRISSITES = "🔄 Táblázat frissítése"


def b(ertek, bizonyossag="biztos"):
    return {"ertek": ertek, "bizonyossag": bizonyossag}


def fuvar(f_irsz, f_hely, l_irsz, l_hely, darab=12, hossz=120, suly=600, f_o="HU", l_o="AT", **tetel_kw):
    t = {"darab": b(darab), "hossz_cm": b(hossz), "szelesseg_cm": b(80), "magassag_cm": b(160), "suly_kg": b(suly),
         "suly_megadas": b("egyseg")}
    t.update(tetel_kw)
    return {"felrakas_irsz": b(f_irsz), "felrakas_hely": b(f_hely), "felrakas_orszagkod": b(f_o),
            "lerakas_irsz": b(l_irsz), "lerakas_hely": b(l_hely), "lerakas_orszagkod": b(l_o), "tetelek": [t]}


LEVELEK = {
    "m1": ("Ajánlatkérés Székesfehérvár – Wien", fuvar("8000", "Székesfehérvár", "1230", "Wien")),
    "m2": ("Ajánlatkérés Győr – Wien", fuvar("9024", "Győr", "1230", "Wien", darab=4, hossz=200, suly=350)),
    "m3": ("Hiányos ajánlatkérés", fuvar("8000", "Székesfehérvár", "1230", "Wien",
                                         magassag_cm=b(None, "hianyzik"), suly_kg=b(None, "hianyzik"))),
    "m4": ("Kétes ország", fuvar("1234", "Teszthely", "1230", "Wien", f_o="")),
}
JELOLTEK = {
    "8000": [cd.Jelolt("HU", "Magyarország", "Székesfehérvár", "8000")],
    "9024": [cd.Jelolt("HU", "Magyarország", "Győr", "9024")],
    "1230": [cd.Jelolt("AT", "Ausztria", "Wien", "1230"), cd.Jelolt("HU", "Magyarország", "Budapest", "1230")],
    "1234": [cd.Jelolt("HU", "Magyarország", "Budapest", "1234"), cd.Jelolt("AT", "Ausztria", "Mödling", "1234")],
}


@pytest.fixture
def kornyezet(monkeypatch):
    allapot = {"tabla": HamisSheets(), "ai": []}
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_EMBED_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "teszt-kulcs")
    monkeypatch.setattr(distance, "google_tavolsag", lambda h, v, k, **_: distance.Tavolsag(262.0, None, "google"))
    monkeypatch.setattr(cd, "orszag_felismerese", lambda irsz, kulcs, elonyben=None, **_: JELOLTEK.get(irsz, []))
    monkeypatch.setattr(go.FuggoKeresTar, "felhasznal", lambda self, state, most=None: "ellenorzo")
    monkeypatch.setattr(go, "kod_csere", lambda *a, **kw: go.Token("AT", time.time() + 3600, "RT"))
    monkeypatch.setattr(gc, "profil_cim", lambda token, **_: "fuvar@example.com")
    monkeypatch.setattr(gc, "azonositok_lekerese", lambda token, q="", **_: gc.AzonositoLista(list(LEVELEK)))
    monkeypatch.setattr(gc, "fejlecek_lekerese", lambda token, idk, **_: [
        gc.LevelFej(i, "Ügyfél <u@example.com>", LEVELEK[i][0], "", "", 6, ["ajánlatkérés", "raklap"],
                    erkezes_ms=1796630400000) for i in idk])
    monkeypatch.setattr(gc, "level_lekerese", lambda token, i, **_: gc.Level(
        i, "Ügyfél <u@example.com>", LEVELEK[i][0], "Tue, 01 Dec 2026 08:00:00 +0100", f"levéltörzs {i}"))

    def kinyero(szoveg, *a, **kw):
        allapot["ai"].append(szoveg)
        i = szoveg.rsplit(" ", 1)[-1]
        return ee.KinyerasEredmeny(FuvarIgenyAdat.from_dict(LEVELEK[i][1]), mod="ai", forras="teszt")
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


def szoveg(at):
    return " ".join(m.value for m in at.markdown) + " " + " ".join(c.value for c in at.caption)


def indit(sheets=True, engedelyezett=None):
    at = AppTest.from_file(APP, default_timeout=90)
    at.secrets["gmail"] = {"client_id": "k", "client_secret": "t", "redirect_uri": "https://x.example/"}
    if sheets:
        at.secrets["sheets"] = {"spreadsheet_id": "teszt-tabla", **({"engedelyezett_cimek": engedelyezett}
                                                                       if engedelyezett else {})}
        at.secrets["gcp_service_account"] = {"client_email": "fuvar@projekt.iam.gserviceaccount.com",
                                             "private_key": "-----BEGIN PRIVATE KEY-----teszt"}
    at.query_params.update({"code": "kod", "state": "jo"})
    at = futtat(at)
    at.query_params.clear()
    return kattint(at, KERESES)


def exportal(at, *uzenet_idk):
    """Kijelölés (a táblázat jelölőnégyzeteinek megfelelője) és a kiválasztott levelek exportálása."""
    at.session_state["gmail_kijelolt"] = set(uzenet_idk)
    at = futtat(at)
    at.button(key="gmail_export_gomb").click()
    return futtat(at)


def test_sikeres_export_nem_tolti_ki_a_kalkulatort(kornyezet):
    at = indit()
    csoportok = list(at.session_state["csoport_idk"])
    at = exportal(at, "m1")
    tabla = kornyezet["tabla"]
    assert len(tabla.fo()) == 1 and tabla.fo()[0][:9] == [12, 120.0, 80.0, 160.0, 600.0, "8000", "Székesfehérvár",
                                                         "1230", "Wien"]
    assert tabla.tech()[0][1] == "m1" and tabla.tech()[0][4] == "Feldolgozható"
    assert kornyezet["ai"] == ["Tárgy: Ajánlatkérés Székesfehérvár – Wien\n\nlevéltörzs m1"]
    s = szoveg(at)
    assert "Exportálva: 1 levél, 1 táblázatsor." in s
    # Az AI-adatok nem kerültek a kalkulátor űrlapjaiba.
    ss = at.session_state
    assert ss["csoport_idk"] == csoportok
    assert "fd_f_irsz" not in ss or not ss["fd_f_irsz"]
    assert "ai_eredmeny" not in ss
    # A lista frissült.
    assert len(ss["sheets_fuvarok"]) == 1 and at.selectbox(key="sheets_valasztott").value.startswith("FK-")


def test_duplikalt_email_nem_exportalodik_ujra(kornyezet):
    at = exportal(exportal(indit(), "m1"), "m1")
    assert len(kornyezet["tabla"].fo()) == 1 and len(kornyezet["ai"]) == 1
    assert "már szerepelt a táblázatban" in szoveg(at)


def test_hianyos_export(kornyezet):
    at = exportal(indit(), "m3")
    sor = kornyezet["tabla"].fo()[0]
    assert sor[3] == "" and sor[4] == "" and kornyezet["tabla"].tech()[0][4] == "Hiányos"
    eredmeny = at.session_state["gmail_export_eredmeny"]["sikeres"][0]
    assert eredmeny[1] == "Hiányos" and eredmeny[4] == "magasság; egység tömege"


def test_sheets_api_hiba_uzenet_nem_osszeomlas(kornyezet):
    at = indit()
    kornyezet["tabla"].hiba = 403  # a keresés után válik elérhetetlenné a táblázat
    at = exportal(at, "m1")
    assert "Az exportálás nem indult el" in szoveg(at) and "ossza meg" in szoveg(at)
    assert "gmail_token" in at.session_state


def test_beallitas_nelkul_az_export_tiltva(kornyezet):
    at = indit(sheets=False)
    gomb = at.button(key="gmail_export_gomb")
    assert gomb.disabled and "Google Sheets-integráció nincs beállítva" in szoveg(at)


def test_nem_engedelyezett_fiok_nem_latja_a_tablazatot(kornyezet):
    at = indit(engedelyezett=["masik@example.com"])
    assert FRISSITES not in [x.label for x in at.button]
    assert "engedélyezett Gmail-fiókot" in szoveg(at)


def betolt(at, fid=None):
    if fid:
        at.selectbox(key="sheets_valasztott").set_value(fid)
        at = futtat(at)
    return kattint(at, BETOLTES)


def test_betoltes_rakomany_es_fuvardij_mod_majd_szamitas(kornyezet):
    at = betolt(exportal(indit(), "m1"))
    ss = at.session_state
    # Rakomány mód: A–E a meglévő csoportmezőkbe.
    [gid] = ss["csoport_idk"]
    assert (ss[f"darab_{gid}"], ss[f"hossz_{gid}"], ss[f"szel_{gid}"], ss[f"mag_{gid}"], ss[f"suly_{gid}"]) == (
        12, 120.0, 80.0, 160.0, 600.0)
    assert ss[f"suly_mod_{gid}"] == "Egy egység tömege"
    # Fuvardíj mód: F–I + ország a meglévő felismeréssel (település alapján egyértelmű).
    assert (ss["fd_f_irsz"], ss["fd_f_telepules"], ss["fd_l_irsz"], ss["fd_l_telepules"]) == (
        "8000", "Székesfehérvár", "1230", "Wien")
    assert (ss["fd_f_orszag"], ss["fd_l_orszag"]) == ("HU", "AT")
    assert at.number_input(key="fd_eur_per_km").value > 0  # a díjtábla-javaslat betöltődött
    # Halmozhatóság / forgathatóság nincs a táblázatban → megerősítés kell, számítás még nincs.
    assert "ai_folyamat" not in ss and MEGEROSITES in [x.label for x in at.button]
    at = kattint(at, MEGEROSITES)
    assert "Kérjük, erősítse meg: halmozhatóság, forgathatóság" in szoveg(at)
    at.selectbox(key="sheets_halmozas").set_value("Nem halmozható")
    at.radio(key="sheets_forgathato").set_value("nem")
    at = kattint(futtat(at), MEGEROSITES)
    ss = at.session_state
    assert ss[f"forgathato_{gid}"] is False and ss[f"szint_opcio_{gid}"] == "Nem halmozható"
    e = ss["ai_folyamat"]
    assert e.sikeres and at.number_input(key="fd_km").value == 262
    assert at.text_area(key="ai_ajanlat_szoveg").value.startswith("Tárgy: Fuvarajánlat – FK-")
    assert "Eredmény-összefoglaló" in szoveg(at)


def test_nem_egyertelmu_orszag_megerositest_ker(kornyezet):
    at = exportal(indit(), "m4")
    fid = at.session_state["sheets_fuvarok"][0].fuvar_id
    at = betolt(at, fid)
    ss = at.session_state
    assert ss["sheets_betoltes"]["orszag"]["f"]["kod"] is None and ss["fd_l_orszag"] == "AT"
    assert at.selectbox(key="sheets_f_orszag").value is None  # nincs AI-előválasztás → nem feltételezzük
    at.selectbox(key="sheets_halmozas").set_value("2 szintig halmozható")
    at.radio(key="sheets_forgathato").set_value("igen")
    at = kattint(futtat(at), MEGEROSITES)
    assert "felrakó ország" in szoveg(at) and "ai_folyamat" not in at.session_state
    at.selectbox(key="sheets_f_orszag").set_value("HU")
    at = kattint(futtat(at), MEGEROSITES)
    assert at.session_state["fd_f_orszag"] == "HU" and at.session_state["ai_folyamat"].sikeres


def test_valtas_ket_fuvarajanlat_kozott(kornyezet):
    at = exportal(exportal(indit(), "m1"), "m2")
    fuvarok = {f.gmail_id: f.fuvar_id for f in at.session_state["sheets_fuvarok"]}
    at = betolt(at, fuvarok["m1"])
    [gid1] = at.session_state["csoport_idk"]
    assert at.session_state[f"darab_{gid1}"] == 12
    at = betolt(at, fuvarok["m2"])
    ss = at.session_state
    [gid2] = ss["csoport_idk"]
    assert gid2 != gid1 and (ss[f"darab_{gid2}"], ss[f"hossz_{gid2}"], ss[f"suly_{gid2}"]) == (4, 200.0, 350.0)
    assert ss["fd_f_telepules"] == "Győr" and ss["sheets_betoltes"]["fid"] == fuvarok["m2"]


def test_hianyos_sor_betoltese_nem_valtoztat_rakomanyt(kornyezet):
    at = exportal(indit(), "m3")
    csoportok = list(at.session_state["csoport_idk"])
    at = betolt(at)
    assert at.session_state["csoport_idk"] == csoportok
    assert "A rakomány nem tölthető be" in szoveg(at) and at.session_state["fd_f_irsz"] == "8000"


def test_kezi_szerkesztes_a_tablazatban_frissites_utan_latszik(kornyezet):
    at = exportal(indit(), "m1")
    kornyezet["tabla"].lapok[sc.FO_LAP][1][0] = 20  # valaki átírta a darabszámot a táblázatban
    at = betolt(at)
    [gid] = at.session_state["csoport_idk"]
    assert at.session_state[f"darab_{gid}"] == 20  # közvetlenül a táblázatból olvas, nincs új AI-hívás
    assert len(kornyezet["ai"]) == 1
