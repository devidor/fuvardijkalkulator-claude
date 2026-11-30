"""Kitöltési terv (email_mapping): mi hova kerül, mit nem szabad kitölteni, mikor kell megerősítés."""

import pytest

import email_mapping as em
import freight_pricing as fp
from cargo_models import MOD_EGYEDI, MOD_SZABVANYOS, SULY_EGYSEG, SULY_OSSZES

ALAP = {"pk_tipus": "Normál", "fd_f_orszag": "HU", "fd_l_orszag": "AT", "fd_km": 0.0,
        "fd_szolg": fp.SZOLG_AUTO, "penznem": "EUR"}


def eur_tetel(**kw) -> em.TetelLap:
    alap = dict(nev="EUR-raklap", darab=6, hossz_cm=120, szelesseg_cm=80, magassag_cm=150, suly_kg=500,
                raklaptipus="EUR")
    return em.TetelLap(**{**alap, **kw})


def budapest_munchen(**kw) -> em.Adatlap:
    alap = dict(f_hely="Budapest", f_orszag="HU", l_hely="München", l_orszag="DE", tetelek=[eur_tetel()])
    return em.Adatlap(**{**alap, **kw})


def terv(lap, allapot=None, **kw) -> em.KitoltesiTerv:
    return em.kitoltesi_terv(lap, dict(ALAP, **(allapot or {})), ALAP, **kw)


def mezo(t: em.KitoltesiTerv, kulcs: str) -> em.MezoKitoltes:
    return next(m for m in t.mezok if m.cel_kulcs == kulcs)


def test_alap_lekepezes_budapest_munchen():
    t = terv(budapest_munchen())
    b = t.beallitando()
    assert b["fd_l_orszag"] == "DE" and "fd_f_orszag" not in b  # HU már be van állítva
    assert mezo(t, "fd_f_orszag").allapot == em.VALTOZATLAN
    assert b["fd_f_telepules"] == "Budapest" and b["fd_l_telepules"] == "München"
    assert b["viszonylat"] == "Budapest – München"
    assert "fd_km" not in b and "csoportok" not in b  # különlegesen kezelt mezők


def test_eur_raklap_szabvanyos_modban_egysegsullyal():
    t = terv(budapest_munchen())
    [cs] = t.csoportok
    assert cs["mod"] == MOD_SZABVANYOS and cs["tipus"] == em.RAKLAP_KOD["EUR"]
    assert (cs["darab"], cs["hossz"], cs["szel"], cs["mag"]) == (6, 120.0, 80.0, 150.0)
    assert cs["suly_mod"] == SULY_EGYSEG and cs["suly"] == 500
    assert cs["szint_opcio"] == "Nem halmozható"
    assert "forgathato" not in cs  # a levél nem mondja → alapérték marad


def test_egyedi_meret_osszes_tomeggel_es_szinttel():
    t = terv(budapest_munchen(tetelek=[em.TetelLap(
        "Doboz", 3, 200, 120, 90, 600, szint=2, raklaptipus="egyedi", suly_megadas="ossz", ossz_suly_kg=1800,
        forgathato=False)]))
    [cs] = t.csoportok
    assert cs["mod"] == MOD_EGYEDI
    assert cs["suly_mod"] == SULY_OSSZES and cs["ossz_suly"] == 1800
    assert cs["szint_opcio"] == "2 szintig halmozható" and cs["forgathato"] is False


@pytest.mark.parametrize("keres, vart", [("FTL", fp.SZOLG_FTL), ("LTL", fp.SZOLG_LTL), ("", fp.SZOLG_AUTO)])
def test_szolgaltatas(keres, vart):
    t = terv(budapest_munchen(szolgaltatas=keres), {"fd_szolg": fp.SZOLG_LTL if keres != "LTL" else fp.SZOLG_AUTO})
    assert mezo(t, "fd_szolg").uj_ertek == vart


def test_penznem_csak_kifejezett_emlitesnel():
    t = terv(budapest_munchen())
    assert mezo(t, "penznem").allapot == em.HIANYZIK and "penznem" not in t.beallitando()
    t = terv(budapest_munchen(penznem="HUF"))
    assert t.beallitando()["penznem"] == "HUF"


def test_tiltott_dijparametereket_soha_nem_tolt_ki():
    lap = budapest_munchen(szolgaltatas="FTL", penznem="EUR", potkocsi="mega", hivatkozas="AK-1", celar="900 EUR",
                           kulonleges=["ADR"], f_irsz="1011", l_irsz="80331")
    for felulir in (False, True):
        for kulcs in terv(lap, google_kulcs_van=True).beallitando(felulir):
            assert not em.tiltott(kulcs), kulcs
    assert em.tiltott("fd_eur_per_km") and em.tiltott("szazalek_x") and not em.tiltott("fd_km")


def test_felhasznaloi_ertek_megerositest_ker():
    allapot = {"fd_l_orszag": "IT", "viszonylat": "Saját szöveg"}
    t = terv(budapest_munchen(), allapot)
    assert mezo(t, "fd_l_orszag").allapot == em.MEGEROSITES
    assert "fd_l_orszag" not in t.beallitando() and t.beallitando(felulir=True)["fd_l_orszag"] == "DE"
    assert any("Felülírhatók" in u.szoveg for u in t.figyelmeztetesek)
    # Amit legutóbb az AI írt be, az nem számít kézi módosításnak.
    t2 = em.kitoltesi_terv(budapest_munchen(), dict(ALAP, fd_l_orszag="IT"), ALAP, ai_forras={"fd_l_orszag": "IT"})
    assert mezo(t2, "fd_l_orszag").allapot == em.KITOLTHETO


def test_regi_iranyitoszam_torlodik_uj_ajanlatkeresnel():
    t = terv(budapest_munchen(), {"fd_f_irsz": "8000"}, ai_forras={"fd_f_irsz": "8000"})
    assert t.beallitando()["fd_f_irsz"] == ""


def test_csere_es_hozzaadas():
    t = terv(budapest_munchen(), csoportszam=2)
    assert t.csere and "törlődik" in mezo(t, em.CSOPORTOK).megjegyzes
    t = terv(budapest_munchen(), csoportszam=2, mod=em.ATADAS_HOZZAADAS)
    assert not t.csere and "hozzáadás" in mezo(t, em.CSOPORTOK).megjegyzes


def test_hiányos_tetel_kimarad_es_ismeretlen_halmozas_figyelmeztet():
    t = terv(budapest_munchen(tetelek=[eur_tetel(suly_kg=0), eur_tetel(halmozas_ismert=False)]))
    assert t.kihagyott_tetelek == 1 and len(t.csoportok) == 1
    szovegek = " ".join(u.szoveg for u in t.figyelmeztetesek)
    assert "nem adható át" in szovegek and "halmozhatóság nem ismert" in szovegek


def test_km_lekeres_csak_kulccsal_es_ket_vegponttal():
    assert terv(budapest_munchen(), google_kulcs_van=True).km_lekeres
    assert not terv(budapest_munchen()).km_lekeres
    assert not terv(budapest_munchen(l_hely=""), google_kulcs_van=True).km_lekeres
    assert mezo(terv(budapest_munchen()), em.KM).allapot == em.HIANYZIK


def test_hutos_tobb_felrako_kulonleges_igeny_es_celar():
    t = terv(budapest_munchen(potkocsi="hűtős", felrako_db=2, kulonleges=["ADR (UN1263)"], celar="1100 EUR"))
    assert "pk_tipus" not in t.beallitando()
    szovegek = " ".join(u.szoveg for u in t.figyelmeztetesek)
    assert "Hűtős" in szovegek and "csak az első felrakó" in szovegek and "ADR (UN1263)" in szovegek
    celar = next(m for m in t.mezok if m.felirat == "Ügyfél célára")
    assert celar.allapot == em.NEM_VEHETO_AT and "tájékoztató" in celar.megjegyzes


def test_potkocsi_tipus_mega():
    assert terv(budapest_munchen(potkocsi="mega")).beallitando()["pk_tipus"] == "Mega"
