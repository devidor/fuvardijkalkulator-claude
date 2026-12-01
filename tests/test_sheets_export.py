"""Google Sheets export: sorok, mértékegységek, egység-/össztömeg, duplikáció, API-hiba, visszaolvasás."""

from datetime import datetime, timezone

import pytest

import email_extraction as ee
import gmail_client as gc
import sheets_client as sc
import sheets_export as sx
from email_schema import FuvarIgenyAdat
from sheets_hamis import HamisSheets

MOST = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


def b(ertek, bizonyossag="biztos"):
    return {"ertek": ertek, "bizonyossag": bizonyossag}


def adat(**kw) -> FuvarIgenyAdat:
    nyers = {"felrakas_irsz": b("08020"), "felrakas_hely": b("Barcelona"), "felrakas_orszagkod": b("ES"),
             "lerakas_irsz": b("1230"), "lerakas_hely": b("Wien"), "lerakas_orszagkod": b("AT"),
             "tetelek": [{"darab": b(12), "hossz_cm": b(120), "szelesseg_cm": b(80), "magassag_cm": b(160),
                          "suly_kg": b(600), "suly_megadas": b("egyseg")}]}
    nyers.update(kw)
    return FuvarIgenyAdat.from_dict(nyers)


def tetel(**kw):
    alap = {"darab": b(12), "hossz_cm": b(120), "szelesseg_cm": b(80), "magassag_cm": b(160), "suly_kg": b(600),
            "suly_megadas": b("egyseg")}
    alap.update(kw)
    return alap


def test_teljes_fuvarajanlat_egy_sorban_a_kezdo_nulla_megmarad():
    e = sx.export_osszeallitasa(adat(), "msg-1", "2026-12-01T08:00:00+01:00", MOST)
    fid = sx.fuvar_azonosito("msg-1")
    assert e.fo_sorok == [[12, 120.0, 80.0, 160.0, 600.0, "08020", "Barcelona", "1230", "Wien", fid]]
    assert isinstance(e.fo_sorok[0][5], str)  # irányítószám szövegként
    assert e.allapot == sx.ALLAPOT_KESZ and not e.hianyzo and not e.ellenorzendo
    [t] = e.tech_sorok
    assert t[:5] == [fid, "msg-1", "2026-12-01T08:00:00+01:00", "2026-12-01T09:30:00+00:00", sx.ALLAPOT_KESZ]
    assert t[7:9] == ["ES", "AT"]


def test_hianyos_ajanlatkeres_ures_cellakkal():
    e = sx.export_osszeallitasa(adat(lerakas_irsz=b(None, "hianyzik"),
                                     tetelek=[tetel(magassag_cm=b(None, "hianyzik"), suly_kg=b(None, "hianyzik"))]),
                                "m", most=MOST)
    sor = e.fo_sorok[0]
    assert sor[3] == "" and sor[4] == "" and sor[7] == ""
    assert e.allapot == sx.ALLAPOT_HIANYOS
    assert set(e.hianyzo) == {"magasság", "egység tömege", "lerakó irányítószám"}
    assert "magasság" in e.tech_sorok[0][5]


def test_hibas_numerikus_adatok_uresek_es_jelolve():
    e = sx.export_osszeallitasa(adat(tetelek=[tetel(darab=b("tizenkettő"), hossz_cm=b(-5), szelesseg_cm=b("1,200"))]),
                                "m", most=MOST)
    sor = e.fo_sorok[0]
    assert sor[:3] == ["", "", ""] and e.allapot == sx.ALLAPOT_HIANYOS
    assert any("darabszám: érvénytelen" in m for m in e.megjegyzes)
    assert any("tartományon kívül" in m for m in e.megjegyzes)
    assert any("nem egyértelmű" in m for m in e.megjegyzes)


def test_mertekegyseg_atvaltas():
    e = sx.export_osszeallitasa(adat(tetelek=[tetel(hossz_cm=b("1,2 m"), szelesseg_cm=b("800 mm"),
                                                     magassag_cm=b("1.6m"), suly_kg=b("0,6 t"))]), "m", most=MOST)
    assert e.fo_sorok[0][:5] == [12, 120.0, 80.0, 160.0, 600.0]
    assert e.allapot == sx.ALLAPOT_KESZ


@pytest.mark.parametrize("kw, vart_e, ellenorzendo, hianyzo", [
    ({"suly_megadas": b("ossz"), "ossz_suly_kg": b(7200), "suly_kg": b(600)}, 600.0, True, False),
    ({"suly_megadas": b("ossz"), "ossz_suly_kg": b("7,2 t"), "suly_kg": b(None, "hianyzik")}, 600.0, True, False),
    ({"suly_megadas": b("ossz"), "ossz_suly_kg": b(7200), "darab": b(None, "hianyzik"),
      "suly_kg": b(None, "hianyzik")}, "", False, True),
    ({"suly_megadas": b("egyseg"), "suly_kg": b(600), "ossz_suly_kg": b(7200)}, 600.0, False, False),
    ({"suly_kg": b(None, "hianyzik"), "ossz_suly_kg": b(None, "hianyzik")}, "", False, True),
])
def test_egysegtomeg_es_ossztomeg_megkulonboztetese(kw, vart_e, ellenorzendo, hianyzo):
    e = sx.export_osszeallitasa(adat(tetelek=[tetel(**kw)]), "m", most=MOST)
    assert e.fo_sorok[0][4] == vart_e
    assert any("össztömegből" in x for x in e.ellenorzendo) is ellenorzendo
    assert ("egység tömege" in e.hianyzo) is hianyzo
    assert 7200 not in e.fo_sorok[0][:5]  # az össztömeg sosem kerül egységtömegként a táblázatba


def test_bizonytalan_adat_ellenorzendo():
    e = sx.export_osszeallitasa(adat(felrakas_hely=b("Barcelona", "bizonytalan"),
                                     tetelek=[tetel(magassag_cm=b(160, "bizonytalan"))]), "m", most=MOST)
    assert e.allapot == sx.ALLAPOT_ELLENORZENDO and len(e.ellenorzendo) == 2


def test_tobb_tetel_es_tobb_hely_kulon_feldolgozas_osszevonas_nelkul():
    e = sx.export_osszeallitasa(adat(tetelek=[tetel(), tetel(darab=b(3), hossz_cm=b(200))],
                                     felrako_helyek_szama=b(2)), "m", most=MOST)
    fid = sx.fuvar_azonosito("m")
    assert [s[9] for s in e.fo_sorok] == [f"{fid}-1", f"{fid}-2"]
    assert e.fo_sorok[1][:2] == [3, 200.0]
    assert e.allapot == sx.ALLAPOT_KULON and len(e.tech_sorok) == 2
    assert "2 különböző rakománytétel" in e.tech_sorok[0][9] and "2 felrakó" in e.tech_sorok[0][9]


# ---------------------------------------------------------------------------
# Sheets-kliens + exportálás (memóriabeli táblázattal)
# ---------------------------------------------------------------------------


def kinyero_valasz(nyers_adat: FuvarIgenyAdat, hivasok: list):
    def kinyero(szoveg):
        hivasok.append(szoveg)
        return ee.KinyerasEredmeny(nyers_adat, mod="ai", forras="teszt")
    return kinyero


def lekero(token, uzenet_id):
    return gc.Level(uzenet_id, "Ügyfél <u@example.com>", "Ajánlatkérés", "Tue, 01 Dec 2026 08:00:00 +0100",
                    "12 raklap Barcelona – Wien")


def test_elokeszites_lapok_fejlecek_es_szinek():
    hamis = HamisSheets()
    kliens = sc.SheetsKliens("teszt-tabla", hamis)
    kliens.elokeszites()
    assert hamis.lapok[sc.FO_LAP][0] == sc.FO_FEJLEC and hamis.lapok[sc.TECH_LAP][0] == sc.TECH_FEJLEC
    szinek = [(f["repeatCell"]["range"]["startColumnIndex"], f["repeatCell"]["range"]["endColumnIndex"],
               f["repeatCell"]["cell"]["userEnteredFormat"].get("backgroundColor"))
              for f in hamis.formazasok if "repeatCell" in f]
    assert (0, 5, sc.VILAGOSKEK) in szinek and (5, 9, sc.VILAGOSZOLD) in szinek
    szoveg = [f for f in hamis.formazasok if "repeatCell" in f
              and f["repeatCell"]["cell"]["userEnteredFormat"].get("numberFormat", {}).get("type") == "TEXT"]
    assert sorted(f["repeatCell"]["range"]["startColumnIndex"] for f in szoveg) == [5, 7]
    n = len(hamis.hivasok)
    kliens.elokeszites()
    assert len(hamis.hivasok) == n  # idempotens


def test_exportalas_es_duplikacio():
    hamis, hivasok = HamisSheets(), []
    kliens = sc.SheetsKliens("teszt-tabla", hamis)
    e1 = sx.level_exportalasa("tok", "msg-1", kliens, kinyero_valasz(adat(), hivasok), MOST, lekero)
    assert not e1.duplikalt and len(hamis.fo()) == 1 and len(hamis.tech()) == 1
    assert hivasok == ["Tárgy: Ajánlatkérés\n\n12 raklap Barcelona – Wien"]
    assert hamis.tech()[0][2] == "2026-12-01T08:00:00+01:00"
    # Ugyanaz az üzenet újra: nincs AI-hívás, nincs új sor.
    e2 = sx.level_exportalasa("tok", "msg-1", sc.SheetsKliens("teszt-tabla", hamis), kinyero_valasz(adat(), hivasok),
                              MOST, lekero)
    assert e2.duplikalt and len(hivasok) == 1 and len(hamis.fo()) == 1
    # Másik üzenet: új sor.
    sx.level_exportalasa("tok", "msg-2", kliens, kinyero_valasz(adat(), hivasok), MOST, lekero)
    assert len(hamis.fo()) == 2


def test_felbeszakadt_exportalas_technikai_sor_potlasa():
    hamis = HamisSheets()
    kliens = sc.SheetsKliens("teszt-tabla", hamis)
    kliens.elokeszites()
    fid = sx.fuvar_azonosito("msg-9")
    hamis.lapok[sc.FO_LAP].append([1, 1, 1, 1, 1, "", "", "", "", fid])  # fő sor megvan, technikai nincs
    e = sx.level_exportalasa("tok", "msg-9", kliens, kinyero_valasz(adat(), []), MOST, lekero)
    assert e.duplikalt and e.potolt_tech and len(hamis.fo()) == 1 and hamis.tech()[0][1] == "msg-9"


@pytest.mark.parametrize("status, minta", [(403, "ossza meg"), (404, "spreadsheet_id"), (429, "kéréskorlát"),
                                           (500, "HTTP 500")])
def test_sheets_api_hiba(status, minta):
    hamis = HamisSheets()
    hamis.hiba = status
    with pytest.raises(sc.SheetsHiba, match=minta):
        sx.level_exportalasa("tok", "m", sc.SheetsKliens("teszt-tabla", hamis), kinyero_valasz(adat(), []), MOST, lekero)


def test_halozati_hiba():
    import requests

    class Hibas:
        def request(self, *a, **kw):
            raise requests.ConnectionError("le")
    with pytest.raises(sc.SheetsHiba, match="hálózati"):
        sc.SheetsKliens("x", Hibas()).lapok()


def test_rendezesallo_osszekapcsolas_es_betoltes():
    hamis, kliens = HamisSheets(), None
    kliens = sc.SheetsKliens("teszt-tabla", hamis)
    sx.level_exportalasa("tok", "a", kliens, kinyero_valasz(adat(), []), MOST, lekero)
    sx.level_exportalasa("tok", "b", kliens, kinyero_valasz(adat(tetelek=[tetel(darab=b(3))]), []), MOST, lekero)
    fo = list(reversed(hamis.fo()))  # a felhasználó átrendezte a fő lapot
    sorok = sx.sorok_osszekapcsolasa(fo, hamis.tech())
    assert [s.gmail_id for s in sorok] == ["b", "a"] and sorok[0][0] == 3
    adatok = sx.betoltendo(sorok[0])
    assert adatok.rakomany == {"darab": 3, "hossz": 120.0, "szel": 80.0, "mag": 160.0, "suly": 600.0}
    assert (adatok.f_irsz, adatok.f_telepules, adatok.l_irsz) == ("08020", "Barcelona", "1230")


def test_kezzel_szerkesztett_hibas_sor_betoltese():
    sor = sx.FuvarSor("FK-1", ["12", "abc", "", 80, 0, 8000.0, "Székesfehérvár", "1230", "Wien"])
    b_ = sx.betoltendo(sor)
    assert b_.rakomany is None
    assert any("hosszúság (B): érvénytelen" in h for h in b_.hianyzo)
    assert any("szélesség (C): üres" in h for h in b_.hianyzo)
    assert any("egység tömege (E): érvénytelen" in h for h in b_.hianyzo)
    assert b_.f_irsz == "8000"


def test_konfig_betoltese():
    fiok = {"client_email": "fuvar@projekt.iam.gserviceaccount.com", "private_key": "-----BEGIN…"}
    assert sc.konfig_betoltese(None, fiok) is None
    assert sc.konfig_betoltese({"spreadsheet_id": ""}, fiok) is None
    assert sc.konfig_betoltese({"spreadsheet_id": "abc"}, {"client_email": "x"}) is None
    k = sc.konfig_betoltese({"spreadsheet_id": "abc", "engedelyezett_cimek": ["Fuvar@Example.com"]}, fiok)
    assert k.url == "https://docs.google.com/spreadsheets/d/abc/edit" and k.engedelyezett_cimek == ("fuvar@example.com",)
    assert "BEGIN" not in repr(k)
