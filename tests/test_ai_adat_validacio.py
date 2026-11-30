"""Központi adatvalidálás: típuskonverzió, tartományok, hiányzó/üres/szöveges/érvénytelen értékek."""

import random

import pytest

import ai_adat_validacio as av
from email_samples import MINTAK, minta_adat
from email_schema import Bizonyossag, FuvarIgenyAdat, KinyertMezo


@pytest.mark.parametrize("bemenet, egesz, vart", [
    (6, True, 6), ("6", True, 6), ("2.0", True, 2), (2.0, True, 2), (" 1 200 ", True, 1200),
    ("120", False, 120.0), ("12,5", False, 12.5), ("1.200,5", False, 1200.5), ("1 200,5", False, 1200.5),
    (None, False, None), ("", False, None), ("   ", True, None),
])
def test_szamma_ervenyes_es_hianyzo(bemenet, egesz, vart):
    ertek, hiba = av.szamma(bemenet, egesz)
    assert ertek == vart and hiba is None
    if vart is not None:
        assert isinstance(ertek, int if egesz else float)


@pytest.mark.parametrize("bemenet, egesz", [
    ("2 (Győr, Pápa)", True), ("kettő", True), ("1,2 m", False), ("120 cm", False), ("kb. 10", True),
    (True, True), (False, False), (1.5, True), ("nan", False), (float("inf"), False), ([], False), ({}, True),
    ("1,200", False), ("1.200", True),  # nem egyértelmű elválasztó – nem találgatunk
])
def test_szamma_ervenytelen(bemenet, egesz):
    ertek, hiba = av.szamma(bemenet, egesz)
    assert ertek is None and hiba


def mezo(ertek, b=Bizonyossag.BIZTOS):
    return KinyertMezo(ertek, b, "")


def test_felrakohelyek_szama_az_eredeti_hiba():
    """Élő hiba: int("2 (Székesfehérvár, Tatabánya)") → ValueError az app.py-ban."""
    adat = FuvarIgenyAdat.from_dict({"felrako_helyek_szama": "2 (Székesfehérvár, Tatabánya)",
                                     "lerako_helyek_szama": {"ertek": "1", "bizonyossag": "biztos"}})
    v, hibak = av.validal(adat)
    assert v.felrako_helyek_szama.ertek is None and v.felrako_helyek_szama.bizonyossag == Bizonyossag.HIANYZIK
    assert "érvénytelen" in v.felrako_helyek_szama.megjegyzes
    assert v.lerako_helyek_szama.ertek == 1 and isinstance(v.lerako_helyek_szama.ertek, int)
    assert any(h.startswith("felrakóhelyek száma: érvénytelen érték") for h in hibak)


def test_tartomanyon_kivuli_ertekek_hianyzova_valnak():
    adat = FuvarIgenyAdat.from_dict({
        "felrako_helyek_szama": 0, "lerako_helyek_szama": 25,
        "tetelek": [{"darab": -3, "hossz_cm": 3000, "szelesseg_cm": 0, "magassag_cm": 120, "suly_kg": 60000,
                     "halmozasi_szint": 50}],
    })
    v, hibak = av.validal(adat)
    t = v.tetelek[0]
    for m in (v.felrako_helyek_szama, v.lerako_helyek_szama, t.darab, t.hossz_cm, t.szelesseg_cm, t.suly_kg,
              t.halmozasi_szint):
        assert m.ertek is None and m.bizonyossag == Bizonyossag.HIANYZIK
    assert t.magassag_cm.ertek == 120.0
    assert len(hibak) == 7 and all("tartományon kívül" in h for h in hibak)


def test_logikai_felsorolt_es_szoveges_mezok():
    adat = FuvarIgenyAdat.from_dict({
        "penznem": "USD", "szolgaltatas": "ftl", "felrakas_hely": {"ertek": ["Győr"], "bizonyossag": "biztos"},
        "kulonleges_igenyek": "ADR",
        "tetelek": [{"halmozhato": "igen", "forgathato": "talán", "raklaptipus": "eur"}],
    })
    v, hibak = av.validal(adat)
    assert v.penznem.ertek is None and v.szolgaltatas.ertek == "FTL"
    assert v.felrakas_hely.ertek is None  # lista szöveg helyett
    assert v.kulonleges_igenyek == ["ADR"]
    t = v.tetelek[0]
    assert t.halmozhato.ertek is True and t.forgathato.ertek is None and t.raklaptipus.ertek == "EUR"
    szoveg = " ".join(hibak)
    assert "pénznem" in szoveg and "forgathatóság" in szoveg


def test_ervenyes_mintak_valtozatlanok():
    for m in MINTAK.values():
        eredeti = minta_adat(m)
        v, hibak = av.validal(eredeti)
        assert hibak == [], m.cim
        for a, b in zip(eredeti.tetelek, v.tetelek):
            assert (a.darab.ertek, a.hossz_cm.ertek, a.suly_kg.ertek) == (b.darab.ertek, b.hossz_cm.ertek, b.suly_kg.ertek)


def test_idempotens():
    adat = FuvarIgenyAdat.from_dict({"felrako_helyek_szama": "2", "tetelek": [{"darab": "6", "hossz_cm": "120"}]})
    egyszer, _ = av.validal(adat)
    ketszer, hibak = av.validal(egyszer)
    assert egyszer == ketszer and hibak == []


def test_veletlen_szemet_bemenetre_sem_dob_kivetelt():
    rnd = random.Random(42)
    szemet = [None, "", "abc", "12", "1,2 m", -1, 0, 1e9, True, [], {}, {"ertek": "x"}, [1, 2], "nan", 3.7]
    mezok = ["felrako_helyek_szama", "lerako_helyek_szama", "penznem", "felrakas_hely", "szolgaltatas"]
    tetel_mezok = ["darab", "hossz_cm", "szelesseg_cm", "magassag_cm", "suly_kg", "ossz_suly_kg", "halmozasi_szint",
                   "halmozhato", "forgathato", "raklaptipus", "suly_megadas", "nev"]
    for _ in range(300):
        nyers = {m: rnd.choice(szemet) for m in mezok}
        nyers["tetelek"] = [{m: rnd.choice(szemet) for m in tetel_mezok} for _ in range(rnd.randint(0, 3))]
        v, _ = av.validal(FuvarIgenyAdat.from_dict(nyers))
        for t in v.tetelek:
            for nev in av.TETEL_SZAM_MEZOK:
                e = getattr(t, nev).ertek
                assert e is None or (isinstance(e, (int, float)) and not isinstance(e, bool))
        for nev in av.FUVAR_SZAM_MEZOK:
            e = getattr(v, nev).ertek
            assert e is None or (isinstance(e, int) and 1 <= e <= 20)
