"""Háttérfeldolgozás: egy kör, idempotencia, hibatűrés – Streamlit és hálózat nélkül."""

import pytest

import email_extraction as ee
import gmail_client as gc
import hatter_feldolgozas as hf
import sheets_client as sc
from email_schema import FuvarIgenyAdat
from sheets_hamis import HamisSheets


def b(x):
    return {"ertek": x, "bizonyossag": "biztos"}


ADAT = {"felrakas_irsz": b("8000"), "felrakas_hely": b("Székesfehérvár"), "lerakas_irsz": b("1230"),
        "lerakas_hely": b("Wien"), "tetelek": [{"darab": b(12), "hossz_cm": b(120), "szelesseg_cm": b(80),
                                                  "magassag_cm": b(160), "suly_kg": b(600)}]}


def lista(token, db):
    return [gc.LevelFej("f1", "", "Ajánlatkérés", "", "", 9, ["ajánlatkérés", "raklap"]),
            gc.LevelFej("h1", "", "Hírlevél", "", "", 0, []),
            gc.LevelFej("f2", "", "Fwd: HU-8000 – AT-1230", "", "", 6, ["viszonylat (ország-irányítószám)"])]


def lekero(token, i):
    return gc.Level(i, "", "Tárgy", "", f"törzs {i}")


def test_egy_kor_exportal_es_ismetlesnel_nem_duplikal():
    tabla, hivasok = HamisSheets(), []

    def kinyero(szoveg):
        hivasok.append(szoveg)
        return ee.KinyerasEredmeny(FuvarIgenyAdat.from_dict(ADAT), "ai")

    kliens = sc.SheetsKliens("teszt-tabla", tabla)
    o = hf.feldolgozasi_kor("tok", kliens, kinyero, lista=lista, lekero=lekero)
    assert len(o.exportalt) == 2 and o.nem_fuvarkeres == 1 and not o.hibak
    assert len(tabla.fo()) == 2 and len(hivasok) == 2
    o2 = hf.feldolgozasi_kor("tok", sc.SheetsKliens("teszt-tabla", tabla), kinyero, lista=lista, lekero=lekero)
    assert o2.exportalt == [] and o2.duplikalt == 2 and len(hivasok) == 2 and len(tabla.fo()) == 2


def test_egy_level_hibaja_nem_allitja_le_a_tobbit():
    def kinyero(szoveg):
        if szoveg.endswith("f1"):
            raise ee.KinyerasiHiba("Az AI-szolgáltatás túlterhelt.")
        return ee.KinyerasEredmeny(FuvarIgenyAdat.from_dict(ADAT), "ai")

    o = hf.feldolgozasi_kor("tok", sc.SheetsKliens("teszt-tabla", HamisSheets()), kinyero, lista=lista, lekero=lekero)
    assert len(o.exportalt) == 1 and len(o.hibak) == 1 and "túlterhelt" in o.hibak[0] and "törzs" not in o.hibak[0]


def test_gmail_hitelesitesi_hiba_megallitja_a_kort():
    def hibas(token, i):
        raise gc.GmailHiba("lejárt", ujrahitelesites=True)
    with pytest.raises(gc.GmailHiba):
        hf.feldolgozasi_kor("tok", sc.SheetsKliens("teszt-tabla", HamisSheets()), lista=lista, lekero=hibas)


def test_hianyzo_kornyezeti_valtozo(monkeypatch):
    for nev in ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN"):
        monkeypatch.delenv(nev, raising=False)
    with pytest.raises(SystemExit, match="GMAIL_CLIENT_ID"):
        hf.kornyezetbol_futtatas()
