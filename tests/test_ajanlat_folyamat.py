"""Automatikus feldolgozás: akadályok, párhuzamos számítás, díj csak mindkét siker után, ajánlattervezet."""

import threading

import pytest

import ajanlat_folyamat as af
import distance
import email_mapping as em
import freight_pricing as fp
from cargo_models import RakomanyCsoport
from email_samples import BUDAPEST_MUNCHEN, GYOR_HAMBURG, minta_adat
from email_schema import Bizonyossag, KinyertMezo
from packing_optimizer import optimalizal
from pricing import DijParameterek, szamol_dij
from trailer_config import Potkocsi

PK = Potkocsi()
EUR6 = [RakomanyCsoport("EUR-raklap", 120, 80, 150, 6, 500)]
ADATOK = af.AjanlatAdatok(honnan="Budapest (HU)", hova="München (DE)", hivatkozas="AK-1", kapcsolattarto="Kiss Péter",
                          felrakas_datum="2026-11-18", kulonleges=("ADR (UN1263)",))
BEALL = af.DijBeallitasok(eur_per_km=1.6)


def google(km):
    return lambda honnan, hova, kulcs, **_: distance.Tavolsag(km, None, "google")


def test_mintalevelek_akadalyai():
    assert af.automatikus_akadalyok(minta_adat(BUDAPEST_MUNCHEN)) == []
    adat = minta_adat(BUDAPEST_MUNCHEN)
    adat.tetelek[0].hossz_cm = KinyertMezo(None, Bizonyossag.HIANYZIK)
    adat.tetelek[0].suly_kg = KinyertMezo(500, Bizonyossag.BIZONYTALAN, "kb.")
    adat.lerakas_hely = KinyertMezo(None, Bizonyossag.HIANYZIK)
    adat.lerakas_irsz = KinyertMezo(None, Bizonyossag.HIANYZIK)
    akadalyok = " | ".join(af.automatikus_akadalyok(adat))
    assert "hiányzik – hosszúság" in akadalyok and "bizonytalan – tömeg" in akadalyok
    assert "lerakás helye" in akadalyok


def test_ismeretlen_halmozas_akadaly():
    adat = minta_adat(GYOR_HAMBURG)
    for t in adat.tetelek:
        t.halmozhato = KinyertMezo()
        t.halmozasi_szint = KinyertMezo()
    assert any("halmozhatóság" in a for a in af.automatikus_akadalyok(adat))


def test_adatlap_akadalyok():
    tetel = em.TetelLap("EUR", 6, 120, 80, 150, 500, halmozas_ismert=False)
    lap = em.Adatlap(f_hely="Budapest", f_orszag="HU", l_hely="", l_orszag="DE", tetelek=[tetel])
    a = af.adatlap_akadalyok(lap)
    assert "hiányzik a lerakás helye" in a and any("halmozhatóság" in x for x in a)
    lap.l_hely, tetel.halmozas_ismert = "München", True
    assert af.adatlap_akadalyok(lap) == []


def test_a_ket_szamitas_tenyleg_parhuzamosan_fut():
    """Mindkét ág egy közös sorompón vár: sorban futva holtpontra jutna (időtúllépés → hiba)."""
    sorompo = threading.Barrier(2, timeout=10)

    def pakolo(tetelek, hossz, szel, ido):
        sorompo.wait()
        return optimalizal(tetelek, hossz, szel, ido)

    def tavolsag(honnan, hova, kulcs, **_):
        sorompo.wait()
        return distance.Tavolsag(683.4, None, "google")

    e = af.parhuzamos_szamitas(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "HU Budapest", "DE München", "kulcs",
                               tavolsag, pakolo)
    assert e.terv and e.km == 683.4 and not e.terv_hiba and not e.km_hiba


def test_teljes_folyamat_es_dij_egyezik_a_meglevo_fuggvenyekkel():
    e = af.folyamat(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "HU Budapest", "DE München", "HU", "DE", "kulcs",
                    BEALL, ADATOK, tavolsag_fv=google(683.4))
    assert e.sikeres
    ldm = e.resz.terv.elszamolas.elszamolasi_ldm
    km_e = fp.szamol_km_dij("HU", "DE", km=683.4, eur_per_km=1.6, ldm=ldm)
    vart = szamol_dij(DijParameterek(ldm=ldm, dij_per_ldm=0, szazalek=15, kulso_alapdij=km_e.alapdij))
    assert e.dij.ajanlott_ar == pytest.approx(vart.ajanlott_ar)
    assert [allapot for _, allapot, _ in e.lepesek] == [af.OK] * 4
    szoveg = e.ajanlat
    assert "Tárgy: Fuvarajánlat – AK-1" in szoveg and "Tisztelt Kiss Péter!" in szoveg
    assert "Budapest (HU) → München (DE) (683 km)" in szoveg
    assert f"{vart.ajanlott_ar:,.2f}".replace(",", " ").replace(".", ",") in szoveg
    assert "ADR (UN1263)" in szoveg and "egyeztetendők" in szoveg
    assert "érvényes" not in szoveg  # érvényességi időt nem talál ki


def test_tavolsag_nelkul_nincs_dij():
    e = af.folyamat(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "a", "b", "HU", "DE", None, BEALL, ADATOK)
    assert e.resz.terv and e.resz.km is None and "Google Maps-kulcs" in e.resz.km_hiba
    assert e.dij is None and not e.ajanlat and not e.sikeres
    assert [x[1] for x in e.lepesek] == [af.OK, af.HIBA, af.KIMARADT, af.KIMARADT]


def test_ismert_km_eseten_nincs_google_hivas():
    e = af.folyamat(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "a", "b", "HU", "DE", "kulcs", BEALL, ADATOK,
                    tavolsag_fv=lambda *a, **kw: pytest.fail("nem hívható"), ismert_km=500)
    assert e.sikeres and e.resz.km == 500 and "Fuvardíj fül" in e.resz.km_forras


def test_rakomanyhiba_es_tavolsaghiba_kulon_jelentve():
    def hibas(*a, **kw):
        raise distance.TavolsagHiba("A Google nem talált útvonalat.")
    e = af.folyamat([], PK, af.ElszamolasiKonfig(), 1.0, "a", "b", "HU", "DE", "kulcs", BEALL, ADATOK,
                    tavolsag_fv=hibas)
    assert e.resz.terv_hiba and e.resz.km_hiba == "A Google nem talált útvonalat." and e.dij is None


def test_dijhiba_tiltott_viszonylat():
    e = af.folyamat(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "a", "b", "HU", "RU", "kulcs", BEALL, ADATOK,
                    tavolsag_fv=google(1000))
    assert e.dij is None and "szankciók" in e.dij_hiba and e.lepesek[2][1] == af.HIBA


def test_huf_arfolyam_es_ldm_alapu_dij():
    huf = af.folyamat(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "a", "b", "HU", "DE", "k",
                      af.DijBeallitasok(eur_per_km=1.6, penznem="HUF", arfolyam=400), ADATOK, tavolsag_fv=google(683))
    eur = af.folyamat(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "a", "b", "HU", "DE", "k", BEALL, ADATOK,
                      tavolsag_fv=google(683))
    assert huf.dij.ajanlott_ar == pytest.approx(eur.dij.ajanlott_ar * 400) and "Ft" in huf.ajanlat
    ldm = af.folyamat(EUR6, PK, af.ElszamolasiKonfig(), 1.0, "a", "b", "HU", "DE", "k",
                      af.DijBeallitasok(km_alapu=False, dij_per_ldm=450, szazalek=0), ADATOK, tavolsag_fv=google(683))
    assert ldm.dij.ajanlott_ar == pytest.approx(ldm.resz.terv.elszamolas.elszamolasi_ldm * 450)
