"""Intelligens fuvar- és rakománykalkulátor – Streamlit alkalmazás.

Indítás:  streamlit run app.py
"""

from __future__ import annotations

import functools
import html
import logging
import os
import time
from dataclasses import astuple
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import ai_adat_validacio as av
import ajanlat_folyamat as af
import distance as tav
import email_extraction as ee
import email_mapping as em
import country_detect as cd
import freight_pricing as fp
import gmail_client as gc
import gmail_lista as gl
import gmail_oauth as go
import postal_lookup as irszk
import rate_tables as rt
import sheets_client as sc
import sheets_export as sx
from billing_config import ALAP_KEREKITES, ALAP_KG_PER_LDM, KEREKITESI_SZABALYOK, ElszamolasiKonfig
from cargo_models import (
    MOD_EGYEDI, MOD_SZABVANYOS, MODOK, RAKLAP_TIPUSOK, SULY_EGYSEG, SULY_OSSZES, SZINT_FORDITOTT, SZINT_OPCIOK,
    RakomanyCsoport, Uzenet, validal_csoport,
)
from email_samples import MINTAK
from email_schema import Bizonyossag, FuvarIgenyAdat, hianyzo_es_bizonytalan_mezok
from ldm_tracking import ALLAPOTOK, VISSZAIGAZOLT_ALLAPOTOK, LdmKovetes, elemzes
from load_plan_export import TervFejlec, elhelyezes_sorok, rakodasi_terv_html
from load_planner import RakodasiTerv, tervez
from packing_optimizer import PakolasEredmeny, Tetel, ellenoriz_elhelyezest, optimalizal
from pricing import DijEredmeny, DijParameterek, szamol_dij
from trailer_config import (
    ALAP_TEHERBIRAS_KG, ALAP_TIPUS, EGYEDI_TIPUS, POTKOCSI_TIPUSOK, Potkocsi, validal_potkocsi,
)
from visualization import rakodasi_svg, szin
from visualization_3d import rakodasi_3d_abra

st.set_page_config(
    page_title="Fuvar- és rakománykalkulátor",
    page_icon="🚚",
    layout="wide",
    initial_sidebar_state="auto",
)

# ---------------------------------------------------------------------------
# Állandók
# ---------------------------------------------------------------------------

AI_UTMUTATO = (
    "Illessze be a fuvarigényt tartalmazó e-mail szövegét. A rendszer a Rakomány fülön elvárt "
    "sorrendben (darabszám, hosszúság, szélesség, magasság, tömeg, halmozhatóság) próbálja "
    "kinyerni az adatokat. Amit a levél nem mond ki egyértelműen, azt a program **nem találja ki** "
    "– hiányzóként vagy bizonytalanként jelzi, és Önre bízza a kiegészítést."
)
AI_TETEL_MEZOK = (("darab", "Darabszám"), ("hossz_cm", "Hosszúság (cm)"), ("szelesseg_cm", "Szélesség (cm)"),
                  ("magassag_cm", "Magasság (cm)"), ("suly_kg", "Tömeg/db (kg)"))
NINCS_MEGADVA = "– nincs megadva –"
AI_SZOLG = {"": NINCS_MEGADVA, "FTL": "FTL – komplett rakomány", "LTL": "LTL – részrakomány"}
AI_PENZNEM = {"": NINCS_MEGADVA, "EUR": "EUR", "HUF": "HUF"}
AI_POTKOCSI = {"": NINCS_MEGADVA, "normál": "Normál", "semi-mega": "Semi-mega", "mega": "Mega",
               "hűtős": "Hűtős (nincs a kalkulátorban)"}
AI_RAKLAP = {"egyedi": "Egyedi méret", "EUR": "EUR-raklap (120 × 80)", "ipari": "Ipari raklap (120 × 100)",
             "fél": "Félraklap (80 × 60)"}
AI_FORGATHATO = {"": "nem ismert", "igen": "igen", "nem": "nem"}
AI_SULY_MOD = {"egyseg": "Egy egység tömege", "ossz": "Teljes tömeg"}

LDM_ALAP_ELSZAMOLASI = "Elszámolási LDM (tervezett)"
LDM_ALAP_VISSZAIGAZOLT = "Fuvarozó által visszaigazolt LDM"
LDM_ALAP_FIZIKAI = "Fizikai LDM"
LDM_ALAP_ELMELETI = "Elméleti LDM"
LDM_ALAP_KEZI = "Kézi megadás"

ARAZAS_HASZONKULCS = "Haszonkulcs (beszerzési költségre vetítve)"
ARAZAS_ARRES = "Árrés (eladási árra vetítve)"
ARAZAS_FIX = "Fix összeg (kézi megadás)"
ARAZAS_MOD = {ARAZAS_HASZONKULCS: "haszonkulcs", ARAZAS_ARRES: "arres", ARAZAS_FIX: "fix"}

DIJALAP_KM = "Km-alapú (FTL / LTL díjtábla)"
DIJALAP_LDM = "LDM-alapú (díj / LDM)"
ORSZAG_KODOK = sorted(rt.ORSZAGOK)
SZOLG_CIMKE = fp.SZOLG_CIMKE

CSOPORT_ALAP = {
    "nev": "Rakomány",
    "mod": MOD_SZABVANYOS,
    "tipus": "EUR-raklap (120 × 80 cm)",
    "hossz": 120.0,
    "szel": 80.0,
    "mag": 120.0,
    "darab": 1,
    "suly_mod": SULY_EGYSEG,
    "suly": 300.0,
    "ossz_suly": 300.0,
    "szint_opcio": "Nem halmozható",
    "szint_egyedi": 5,
    "raterheles_ismert": False,
    "raterheles": 0.0,
    "forgathato": True,
    "valtakozo": False,
}

EUR = "EUR-raklap (120 × 80 cm)"
PELDAK = {
    "A példa – 4 raklap 140 × 100 cm, 2000 kg": [dict(
        nev="Raklap 140×100", mod=MOD_EGYEDI, hossz=140.0, szel=100.0, mag=200.0, darab=4,
        suly_mod=SULY_OSSZES, ossz_suly=2000.0)],
    "B példa – 7 raklap 70 × 100 cm, 2450 kg": [dict(
        nev="Raklap 70×100", mod=MOD_EGYEDI, hossz=70.0, szel=100.0, mag=120.0, darab=7,
        suly_mod=SULY_OSSZES, ossz_suly=2450.0)],
    "1. díjpélda – 5 EUR-raklap, 3000 kg": [dict(
        nev="EUR-raklap", tipus=EUR, mag=220.0, darab=5, suly_mod=SULY_OSSZES, ossz_suly=3000.0)],
    "2. díjpélda – 5 EUR-raklap, 7000 kg": [dict(
        nev="EUR-raklap", tipus=EUR, mag=220.0, darab=5, suly_mod=SULY_OSSZES, ossz_suly=7000.0)],
    "Vegyes halmozás – 8 + 4 EUR-raklap": [
        dict(nev="EUR-raklap, halmozható", tipus=EUR, darab=8, mag=120.0, suly=350.0,
             szint_opcio="2 szintig halmozható", raterheles_ismert=True, raterheles=800.0),
        dict(nev="EUR-raklap, nem halmozható", tipus=EUR, darab=4, mag=180.0, suly=600.0),
    ],
}

# ---------------------------------------------------------------------------
# Megjelenés
# ---------------------------------------------------------------------------

st.markdown(
    """
<style>
.block-container {padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1300px;}
.app-fejlec {
  background: linear-gradient(135deg, #0B2545 0%, #13315C 55%, #1E88E5 100%);
  color: #fff; border-radius: 16px; padding: 1.1rem 1.4rem; margin-bottom: 1rem;
  box-shadow: 0 4px 14px rgba(11,37,69,.18);
}
.app-fejlec h1 {color: #fff; font-size: 1.65rem; margin: 0; padding: 0; line-height: 1.25;}
.app-fejlec p {color: #CFE3F7; margin: .35rem 0 0 0; font-size: .95rem;}
.kartya-racs {display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: .75rem; margin: .4rem 0 1rem;}
.kartya {
  background: #fff; border-radius: 14px; padding: .8rem 1rem; border-left: 6px solid #1E88E5;
  box-shadow: 0 1px 5px rgba(11,37,69,.09);
}
.kartya.zold {border-left-color: #2E7D32; background: #F1F8F2;}
.kartya.narancs {border-left-color: #F57C00; background: #FFF6EC;}
.kartya.sotet {border-left-color: #0B2545;}
.kartya .cimke {font-size: .76rem; color: #4A6380; text-transform: uppercase; letter-spacing: .03em; font-weight: 600;}
.kartya .ertek {font-size: 1.45rem; font-weight: 700; color: #0B2545; line-height: 1.3; margin-top: .15rem;}
.kartya.zold .ertek {color: #2E7D32;}
.kartya.narancs .ertek {color: #E65100;}
.kartya .al {font-size: .8rem; color: #5C7590; margin-top: .1rem;}
.uzenet {border-radius: 10px; padding: .55rem .85rem; margin: .35rem 0; font-size: .92rem; line-height: 1.4;}
.uzenet.hiba {background: #FDECEA; border-left: 5px solid #C62828; color: #7F1D1D;}
.uzenet.figyelmeztetes {background: #FFF3E0; border-left: 5px solid #F57C00; color: #7A3E00;}
.uzenet.info {background: #E3F2FD; border-left: 5px solid #1E88E5; color: #0B2545;}
.uzenet.ok {background: #E8F5E9; border-left: 5px solid #2E7D32; color: #1B5E20;}
.csik {display: flex; flex-wrap: wrap; gap: .5rem; margin-bottom: .8rem;}
.csik span {
  background: #E3EEF9; color: #0B2545; border-radius: 999px; padding: .3rem .8rem;
  font-size: .88rem; font-weight: 600;
}
.csik span.zold {background: #E8F5E9; color: #1B5E20;}
.csik span.narancs {background: #FFF3E0; color: #7A3E00;}
.csik span.piros {background: #FDECEA; color: #7F1D1D;}
.mini {font-size: .88rem; color: #13315C; background: #F4F8FC; border-radius: 10px; padding: .5rem .8rem; margin-top: .3rem;}
.abra-keret {background: #fff; border: 1px solid #D5E3F2; border-radius: 12px; padding: .6rem; margin: .3rem 0 .6rem;}
.jelmagyarazat {display: flex; flex-wrap: wrap; gap: .8rem; font-size: .85rem; margin-top: .4rem;}
.jelmagyarazat i {display: inline-block; width: .9rem; height: .9rem; border-radius: 3px; margin-right: .3rem; vertical-align: -2px;}
.panel-cim {font-size: 1.15rem; font-weight: 700; color: #0B2545; margin: .2rem 0 .3rem;}
.jelveny {display: inline-block; border-radius: 999px; padding: .15rem .65rem; font-size: .8rem; font-weight: 700;}
.jelveny.zold {background: #E8F5E9; color: #1B5E20;} .jelveny.narancs {background: #FFF3E0; color: #7A3E00;}
.jelveny.piros {background: #FDECEA; color: #7F1D1D;}
.ai-mezo {display: flex; flex-wrap: wrap; align-items: center; gap: .3rem .4rem; margin: .15rem 0 .1rem; font-size: .82rem; color: #13315C; font-weight: 600; line-height: 1.3;}
.ai-mezo .jelveny {font-size: .68rem; padding: .1rem .5rem; white-space: nowrap;}
.ai-tetel-cim {font-weight: 700; color: #0B2545; margin: .3rem 0 .1rem;}
div[data-testid="stTabs"] button p {font-size: 1rem; font-weight: 600;}
@media (max-width: 640px) {
  .app-fejlec h1 {font-size: 1.3rem;}
  .kartya .ertek {font-size: 1.2rem;}
  .kartya-racs {grid-template-columns: repeat(2, minmax(0, 1fr));}
}
</style>
""",
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Hibatűrés: egy hibás AI-adat ne döntse le az alkalmazást
# ---------------------------------------------------------------------------

NAPLO = logging.getLogger("fuvar_kalkulator")
VARATLAN_HIBA = "ai_varatlan_hiba"


def hibaturo(fuggveny):
    """Gomb-visszahívásokhoz: váratlan kivételnél naplóz (adattartalom nélkül), és magyar nyelvű
    üzenetet mutat a teljes Streamlit-hibaoldal helyett."""
    @functools.wraps(fuggveny)
    def burkolo(*args, **kwargs):
        try:
            return fuggveny(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 – szándékosan minden hibát elkapunk
            NAPLO.exception("Váratlan hiba: %s", fuggveny.__name__)
            st.session_state[VARATLAN_HIBA] = (
                f"Váratlan hiba történt a feldolgozás közben ({type(exc).__name__}). Az automatikus "
                "kitöltés és számítás leállt; az alkalmazás tovább használható. Ellenőrizze az adatlapot, "
                "és a hibás vagy hiányzó adatokat adja meg kézzel.")
    return burkolo


# ---------------------------------------------------------------------------
# Formázás
# ---------------------------------------------------------------------------


def szam(x: float, tizedes: int = 2) -> str:
    """Magyar számformátum: szóköz ezres elválasztó, tizedesvessző."""
    return f"{x:,.{tizedes}f}".replace(",", " ").replace(".", ",")


def penz(x: float, penznem: str) -> str:
    return f"{szam(x, 0 if penznem == 'HUF' else 2)} {'Ft' if penznem == 'HUF' else '€'}"


def kartya(cimke: str, ertek: str, al: str = "", stilus: str = "") -> str:
    al_html = f'<div class="al">{al}</div>' if al else ""
    return (
        f'<div class="kartya {stilus}"><div class="cimke">{cimke}</div>'
        f'<div class="ertek">{ertek}</div>{al_html}</div>'
    )


def uzenet_html(u: Uzenet, elotag: str = "") -> str:
    ikon = {"hiba": "⛔", "figyelmeztetes": "⚠️", "info": "ℹ️", "ok": "✅"}[u.szint]
    return f'<div class="uzenet {u.szint}">{ikon} {html.escape(elotag)}{html.escape(u.szoveg)}</div>'


def uzenetek_megjelenitese(uzenetek: list[Uzenet]) -> None:
    if uzenetek:
        st.markdown("".join(uzenet_html(u) for u in uzenetek), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Munkamenet-állapot
# ---------------------------------------------------------------------------


def k(nev: str, gid: int) -> str:
    return f"{nev}_{gid}"


def csoport_hozzaad(**ertekek) -> None:
    gid = st.session_state.kovetkezo_id
    st.session_state.kovetkezo_id += 1
    adatok = {**CSOPORT_ALAP, "nev": f"Rakomány {len(st.session_state.csoport_idk) + 1}", **ertekek}
    meret = RAKLAP_TIPUSOK.get(adatok["tipus"]) if adatok["mod"] == MOD_SZABVANYOS else None
    if meret and "hossz" not in ertekek:
        adatok["hossz"], adatok["szel"] = meret
    for nev, ertek in adatok.items():
        st.session_state[k(nev, gid)] = ertek
    st.session_state.csoport_idk.append(gid)


def csoport_torol(gid: int) -> None:
    st.session_state.csoport_idk.remove(gid)
    for nev in CSOPORT_ALAP:
        st.session_state.pop(k(nev, gid), None)


def tipus_valtozott(gid: int) -> None:
    meret = RAKLAP_TIPUSOK.get(st.session_state[k("tipus", gid)])
    if meret:
        st.session_state[k("hossz", gid)], st.session_state[k("szel", gid)] = meret


def mod_valtozott(gid: int) -> None:
    if st.session_state[k("mod", gid)] == MOD_SZABVANYOS:
        st.session_state.setdefault(k("tipus", gid), CSOPORT_ALAP["tipus"])
        tipus_valtozott(gid)


def pelda_betoltese() -> None:
    nev = st.session_state.get("pelda")
    if nev not in PELDAK:
        return
    for gid in list(st.session_state.csoport_idk):
        csoport_torol(gid)
    for adatok in PELDAK[nev]:
        csoport_hozzaad(**adatok)


def bizonyossag_jelveny(bizonyossag: Bizonyossag) -> str:
    stilus = {"biztos": "zold", "bizonytalan": "narancs", "hianyzik": "piros"}[bizonyossag.value]
    cimke = {"biztos": "felismert", "bizonytalan": "bizonytalan", "hianyzik": "hiányzik"}[bizonyossag.value]
    return f'<span class="jelveny {stilus}">{cimke}</span>'


def ai_mezo_cim(cimke: str, mezo) -> None:
    """Mezőfelirat az AI-kinyerés megbízhatósági jelvényével."""
    st.markdown(f'<div class="ai-mezo">{html.escape(cimke)} {bizonyossag_jelveny(mezo.bizonyossag)}</div>',
                unsafe_allow_html=True)


def ai_t_kulcs(idx: int, mezo: str) -> str:
    return f"ai_t_{idx}_{mezo}"


def ai_halmozas_megadva(idx: int) -> None:
    """A halmozhatóságot a felhasználó kézzel beállította – nem kell rá figyelmeztetni."""
    st.session_state[ai_t_kulcs(idx, "halmozas_ismert")] = True


AI_FUVAR_KULCSOK = ("f_hely", "f_orszag", "f_irsz", "f_cim", "f_datum", "l_hely", "l_orszag", "l_irsz", "l_cim",
                    "l_datum", "arunev", "jarmu", "megbizo", "kapcs_nev", "kapcs_email", "kapcs_tel", "hivatkozas",
                    "hatarido", "szolg", "penznem", "potkocsi", "kulonleges", "f_db", "l_db", "celar")
AI_TETEL_EXTRA = ("nev", "halmozhato", "szint", "raklap", "suly_mod", "ossz_suly", "forgathato", "halmozas_ismert")


def ai_eredmeny_betoltese(eredmeny: "ee.KinyerasEredmeny") -> "ee.KinyerasEredmeny":
    """Az AI (vagy minta) kinyerési eredményét szerkeszthető mezőkbe tölti.

    Előbb a központi validáló (`ai_adat_validacio`) típushelyessé teszi az adatokat; az érvénytelen
    vagy hiányzó számértékek üres mezőként jelennek meg (nem kapnak 1-es vagy más alapértéket).
    A korábbi tételsorok mezőit törli, hogy ne maradjon vissza érvénytelen adat egy
    rövidebb új eredmény esetén. A validált eredményt adja vissza.
    """
    adat, uj_hibak = av.validal(eredmeny.adat)  # idempotens – bármely forrásból érkezik az eredmény
    adathibak = list(getattr(eredmeny, "adathibak", None) or []) + uj_hibak
    eredmeny = ee.KinyerasEredmeny(adat, eredmeny.mod, eredmeny.forras, adathibak)
    ss_ = st.session_state
    ss_["ai_adathibak"] = adathibak
    for mezo in AI_FUVAR_KULCSOK:
        ss_.pop(f"ai_{mezo}", None)

    def szoveg(m) -> str:
        return str(m.ertek).strip() if m.ismert else ""

    ss_["ai_f_hely"] = szoveg(adat.felrakas_hely)
    ss_["ai_f_orszag"] = rt.normalizal_orszagkod(adat.felrakas_orszagkod.ertek) or ""
    ss_["ai_f_irsz"] = szoveg(adat.felrakas_irsz)
    ss_["ai_f_cim"] = szoveg(adat.felrakas_cim)
    ss_["ai_f_datum"] = szoveg(adat.felrakas_datum)
    ss_["ai_l_hely"] = szoveg(adat.lerakas_hely)
    ss_["ai_l_orszag"] = rt.normalizal_orszagkod(adat.lerakas_orszagkod.ertek) or ""
    ss_["ai_l_irsz"] = szoveg(adat.lerakas_irsz)
    ss_["ai_l_cim"] = szoveg(adat.lerakas_cim)
    ss_["ai_l_datum"] = szoveg(adat.lerakas_datum)
    ss_["ai_arunev"] = szoveg(adat.rakomany_megnevezese)
    ss_["ai_jarmu"] = szoveg(adat.jarmuigeny)
    ss_["ai_megbizo"] = szoveg(adat.megbizo_ceg)
    ss_["ai_kapcs_nev"] = szoveg(adat.kapcsolattarto_nev)
    ss_["ai_kapcs_email"] = szoveg(adat.kapcsolattarto_email)
    ss_["ai_kapcs_tel"] = szoveg(adat.kapcsolattarto_telefon)
    ss_["ai_hivatkozas"] = szoveg(adat.hivatkozasi_szam)
    ss_["ai_hatarido"] = szoveg(adat.valaszadasi_hatarido)
    szolg = szoveg(adat.szolgaltatas).upper()
    ss_["ai_szolg"] = szolg if szolg in AI_SZOLG else ""
    penznem = szoveg(adat.penznem).upper()
    ss_["ai_penznem"] = penznem if penznem in AI_PENZNEM else ""
    potkocsi = szoveg(adat.potkocsi_tipus).lower()
    ss_["ai_potkocsi"] = potkocsi if potkocsi in AI_POTKOCSI else ""
    ss_["ai_kulonleges"] = "; ".join(adat.kulonleges_igenyek)
    # Validált egész szám (1–20) vagy None (nem ismert) – nincs önkényes 1-es alapérték.
    ss_["ai_f_db"] = adat.felrako_helyek_szama.ertek if adat.felrako_helyek_szama.ismert else None
    ss_["ai_l_db"] = adat.lerako_helyek_szama.ertek if adat.lerako_helyek_szama.ismert else None
    ss_["ai_celar"] = szoveg(adat.ugyfel_celar)

    for i in range(len(ss_.get("ai_tetel_indexek", []))):
        for mezo in [m for m, _ in AI_TETEL_MEZOK] + list(AI_TETEL_EXTRA):
            ss_.pop(ai_t_kulcs(i, mezo), None)

    indexek = list(range(len(adat.tetelek)))
    for i in indexek:
        tetel = adat.tetelek[i]
        ss_[ai_t_kulcs(i, "nev")] = tetel.nev.ertek or f"AI tétel {i + 1}"
        # A validált számok típushelyesek; ami hiányzik vagy érvénytelen, az üres mező (None) marad.
        ss_[ai_t_kulcs(i, "darab")] = tetel.darab.ertek if tetel.darab.ismert else None
        for mezo in ("hossz_cm", "szelesseg_cm", "magassag_cm", "suly_kg"):
            m = getattr(tetel, mezo)
            ss_[ai_t_kulcs(i, mezo)] = float(m.ertek) if m.ismert else None
        ossz = tetel.ossz_suly_kg.ismert and tetel.suly_megadas.ertek == "ossz"
        ss_[ai_t_kulcs(i, "suly_mod")] = "ossz" if ossz else "egyseg"
        if tetel.ossz_suly_kg.ismert:
            ss_[ai_t_kulcs(i, "ossz_suly")] = float(tetel.ossz_suly_kg.ertek)
        elif tetel.suly_kg.ismert and tetel.darab.ismert:
            ss_[ai_t_kulcs(i, "ossz_suly")] = float(tetel.suly_kg.ertek) * tetel.darab.ertek
        else:
            ss_[ai_t_kulcs(i, "ossz_suly")] = None
        raklap = str(tetel.raklaptipus.ertek or "").strip()
        ss_[ai_t_kulcs(i, "raklap")] = raklap if raklap in AI_RAKLAP else "egyedi"
        ss_[ai_t_kulcs(i, "forgathato")] = ("igen" if tetel.forgathato.ertek else "nem") if tetel.forgathato.ismert else ""
        if tetel.halmozasi_szint.ismert:
            szint = tetel.halmozasi_szint.ertek  # validált egész, 1–20
        else:
            szint = 1  # nem halmozható, vagy ismeretlen – utóbbit a „halmozas_ismert” jelzi és megállítja
        # Ismert, ha a szint adott, vagy a levél kifejezetten „nem halmozható”-t mond. „Halmozható”, de
        # szint nélkül: nem ismert (nem tekintjük önkényesen 1 szintnek).
        ss_[ai_t_kulcs(i, "halmozas_ismert")] = tetel.halmozasi_szint.ismert or (
            tetel.halmozhato.ismert and tetel.halmozhato.ertek is False)
        ss_[ai_t_kulcs(i, "halmozhato")] = szint > 1
        ss_[ai_t_kulcs(i, "szint")] = szint

    ss_["ai_tetel_indexek"] = indexek
    ss_["ai_eredmeny"] = eredmeny
    for kulcs in ("ai_atadas", "ai_folyamat", "ai_folyamat_akadaly", "ai_ajanlat_szoveg"):
        ss_.pop(kulcs, None)
    return eredmeny


def ai_adatlap() -> em.Adatlap:
    """Az AI-fül szerkesztett mezőiből az átadandó adatlap."""
    ss_ = st.session_state
    tetelek = []
    for i in ss_.get("ai_tetel_indexek", []):
        darab = int(ss_.get(ai_t_kulcs(i, "darab")) or 0)
        ossz = ss_.get(ai_t_kulcs(i, "suly_mod")) == "ossz"
        ossz_suly = float(ss_.get(ai_t_kulcs(i, "ossz_suly")) or 0)
        suly = ossz_suly / darab if ossz and darab else float(ss_.get(ai_t_kulcs(i, "suly_kg")) or 0)
        tetelek.append(em.TetelLap(
            nev=str(ss_.get(ai_t_kulcs(i, "nev")) or ""),
            darab=darab,
            hossz_cm=float(ss_.get(ai_t_kulcs(i, "hossz_cm")) or 0),
            szelesseg_cm=float(ss_.get(ai_t_kulcs(i, "szelesseg_cm")) or 0),
            magassag_cm=float(ss_.get(ai_t_kulcs(i, "magassag_cm")) or 0),
            suly_kg=suly,
            szint=int(ss_.get(ai_t_kulcs(i, "szint")) or 1),
            halmozas_ismert=bool(ss_.get(ai_t_kulcs(i, "halmozas_ismert"), True)),
            raklaptipus=ss_.get(ai_t_kulcs(i, "raklap")) or "egyedi",
            suly_megadas="ossz" if ossz else "egyseg",
            ossz_suly_kg=ossz_suly if ossz else 0.0,
            forgathato={"igen": True, "nem": False}.get(ss_.get(ai_t_kulcs(i, "forgathato")) or ""),
        ))
    return em.Adatlap(
        f_hely=ss_.get("ai_f_hely", ""), f_orszag=ss_.get("ai_f_orszag", ""), f_irsz=ss_.get("ai_f_irsz", ""),
        f_datum=ss_.get("ai_f_datum", ""), l_hely=ss_.get("ai_l_hely", ""), l_orszag=ss_.get("ai_l_orszag", ""),
        l_irsz=ss_.get("ai_l_irsz", ""), l_datum=ss_.get("ai_l_datum", ""), hivatkozas=ss_.get("ai_hivatkozas", ""),
        szolgaltatas=ss_.get("ai_szolg", ""), penznem=ss_.get("ai_penznem", ""), potkocsi=ss_.get("ai_potkocsi", ""),
        felrako_db=int(ss_.get("ai_f_db") or 0), lerako_db=int(ss_.get("ai_l_db") or 0),
        kulonleges=[x.strip() for x in (ss_.get("ai_kulonleges") or "").split(";") if x.strip()],
        celar=ss_.get("ai_celar", ""), tetelek=tetelek,
    )


AI_CELMEZOK = ("pk_tipus", "fd_f_orszag", "fd_f_irsz", "fd_f_telepules", "fd_l_orszag", "fd_l_irsz",
               "fd_l_telepules", "fd_km", "fd_szolg", "penznem", "viszonylat", "hivatkozas")


def ai_kitoltesi_terv() -> em.KitoltesiTerv:
    ss_ = st.session_state
    return em.kitoltesi_terv(
        ai_adatlap(), {kulcs: ss_.get(kulcs) for kulcs in AI_CELMEZOK}, alap_allapot(),
        ss_.get("ai_forras"), ss_.get("ai_atadas_mod", em.ATADAS_CSERE), bool(tav.google_kulcs()),
        len(ss_.get("csoport_idk", [])),
    )


def atad_a_kalkulatornak(km_lekeressel: bool = True) -> None:
    """A kitöltési terv végrehajtása: Rakomány, oldalsáv, Visszaigazolás és Fuvardíj egyszerre.

    `km_lekeressel=False`: a távolságot a hívó (az automatikus feldolgozás) számolja, párhuzamosan.
    """
    ss_ = st.session_state
    terv_ = ai_kitoltesi_terv()
    felulir = bool(ss_.get("ai_felulir"))

    if terv_.csoportok:
        if terv_.csere:
            for gid in list(ss_.csoport_idk):
                csoport_torol(gid)
        for adatok in terv_.csoportok:
            csoport_hozzaad(**adatok)

    beallitas = terv_.beallitando(felulir)
    for kulcs, ertek in beallitas.items():
        ss_[kulcs] = ertek
    if "pk_tipus" in beallitas:
        potkocsi_tipus_valtozott()
    if {"fd_f_orszag", "fd_l_orszag"} & beallitas.keys():
        javaslat_frissitese()
    for elotag in ("f", "l"):
        if (ss_.get(f"fd_{elotag}_irsz") or "").strip() and not (ss_.get(f"fd_{elotag}_telepules") or "").strip():
            irsz_valtozott(elotag, orszag_rogzitett=bool(ss_.get(f"fd_{elotag}_orszag")))

    # Távolság: új viszonylatnál a régi km érvénytelen.
    ss_.fd_km = 0.0
    for kulcs in ("fd_km_forras", "fd_km_hiba"):
        ss_.pop(kulcs, None)
    honnan = tav.cim_szoveg(ss_.fd_f_orszag, ss_.get("fd_f_irsz") or "", ss_.get("fd_f_telepules") or "")
    hova = tav.cim_szoveg(ss_.fd_l_orszag, ss_.get("fd_l_irsz") or "", ss_.get("fd_l_telepules") or "")
    if terv_.km_lekeres and km_lekeressel:
        km_lekerese(honnan, hova, tav.google_kulcs())

    # Mit írt be az AI – a következő átadás ehhez méri a kézi módosítást.
    ss_["ai_forras"] = {kulcs: ss_.get(kulcs) for kulcs in AI_CELMEZOK if kulcs in beallitas or kulcs == "fd_km"}
    ss_["osszegzo_forras"] = "ai"
    ss_["sheets_betoltes"] = None
    ss_["ai_atadas"] = {
        "csoportok": len(terv_.csoportok), "kihagyott": terv_.kihagyott_tetelek, "csere": terv_.csere,
        "km_lekeres": terv_.km_lekeres, "maps_link": tav.utvonal_link(honnan, hova),
        "megerositetlen": 0 if felulir else len(terv_.megerosites_kell),
    }


def potkocsi_tipus_valtozott() -> None:
    t = POTKOCSI_TIPUSOK.get(st.session_state.pk_tipus)
    if t:
        st.session_state.pk_hossz = float(t.hossz_cm)
        st.session_state.pk_szel = float(t.szelesseg_cm)
        st.session_state.pk_mag = float(t.magassag_cm)


def javaslat_frissitese() -> None:
    """A viszonylat változásakor betölti a táblás €/km javaslatot, és törli a régi távolságforrást."""
    v = rt.viszonylat(st.session_state.fd_f_orszag, st.session_state.fd_l_orszag)
    javaslat = rt.javasolt_eur_per_km(v)
    if javaslat is not None:
        st.session_state.fd_eur_per_km = javaslat
    st.session_state.pop("fd_km_forras", None)
    st.session_state.pop("fd_km_hiba", None)


def orszag_valtozott(elotag: str | None = None) -> None:
    """Kézi országváltás: €/km javaslat, és ha van irányítószám, a település keresése a
    kiválasztott országban (a kézzel választott országot az automatika nem írja felül)."""
    javaslat_frissitese()
    if elotag and (st.session_state.get(f"fd_{elotag}_irsz") or "").strip():
        irsz_valtozott(elotag, orszag_rogzitett=True)


@st.cache_data(ttl=7 * 24 * 3600, max_entries=2000, show_spinner=False)
def telepules_gyorsitotarral(orszag: str, irsz: str, google_kulcs: str | None) -> "irszk.Talalat | None":
    return irszk.telepules_keresese(orszag, irsz, google_kulcs)


@st.cache_data(ttl=7 * 24 * 3600, max_entries=2000, show_spinner=False)
def orszag_felismerese_gyorsitotarral(irsz: str, google_kulcs: str, elonyben: str | None) -> list:
    return [astuple(j) for j in cd.orszag_felismerese(irsz, google_kulcs, elonyben)]


def hely_beallitasa(elotag: str, orszag: str, telepules: str, irsz: str) -> None:
    """Ország + település (+ formázott irányítószám) egy találatból; országváltáskor új €/km javaslat."""
    ss_ = st.session_state
    if orszag and ss_.get(f"fd_{elotag}_orszag") != orszag:
        ss_[f"fd_{elotag}_orszag"] = orszag
        javaslat_frissitese()
    ss_[f"fd_{elotag}_telepules"] = telepules
    if irsz and irsz != (ss_.get(f"fd_{elotag}_irsz") or "").strip():
        ss_[f"fd_{elotag}_irsz"] = irsz


def irsz_valtozott(elotag: str, orszag_rogzitett: bool = False) -> None:
    """Irányítószám beírásakor kitölti az országot és a települést.

    - Google-kulccsal az országot is felismeri (Google Geocoding; ország és település
      ugyanabból a találatból). „AT-1230” alakban az ország előre megadható.
    - Kulcs nélkül, vagy ha a Google nem talál, a kiválasztott országban keres (Zippopotam).
    - Több találatnál nem választ helyette: a felhasználónak kell kiválasztania.
    """
    ss_ = st.session_state
    for nev in ("telep_opciok", "telep_info", "felismeres"):
        ss_.pop(f"fd_{elotag}_{nev}", None)
    elotag_kod, irsz = cd.orszag_elotag(ss_.get(f"fd_{elotag}_irsz") or "")
    if not irsz:
        return
    if elotag_kod:
        ss_[f"fd_{elotag}_irsz"] = irsz
        if ss_.get(f"fd_{elotag}_orszag") != elotag_kod:
            ss_[f"fd_{elotag}_orszag"] = elotag_kod
            javaslat_frissitese()
        orszag_rogzitett = True
    orszag = ss_.get(f"fd_{elotag}_orszag")
    kulcs = tav.google_kulcs()
    if not kulcs and not orszag_rogzitett:
        ss_[f"fd_{elotag}_felismeres"] = (
            "Az ország automatikus felismeréséhez Google-kulcs (Geocoding API) szükséges – a település "
            "a kiválasztott országban kerül keresésre.")

    jeloltek: list[tuple] = []
    if kulcs and not orszag_rogzitett:
        try:
            jeloltek = orszag_felismerese_gyorsitotarral(irsz, kulcs, orszag)
        except cd.GeocodeHiba as exc:
            ss_[f"fd_{elotag}_felismeres"] = (
                f"Az ország automatikus felismerése nem sikerült ({exc}) – ellenőrizze, hogy a kulcson "
                "engedélyezve van-e a Geocoding API. A település a kiválasztott országban kerül keresésre.")
        if jeloltek:
            forras = "Google"
    if not jeloltek:
        talalat = telepules_gyorsitotarral(orszag, irsz, kulcs)
        if talalat:
            jeloltek = [(orszag, rt.ORSZAGOK.get(orszag, orszag), t, talalat.irsz or irsz)
                        for t in talalat.telepulesek]
            forras = "Google" if talalat.forras == "google" else "irányítószám-adatbázis"

    if not jeloltek:
        ss_[f"fd_{elotag}_telep_info"] = (
            f"A(z) {irsz} irányítószámhoz ({orszag}) nem található település – írja be kézzel.")
        return
    if len(jeloltek) == 1:
        o, nev, t, i = jeloltek[0]
        hely_beallitasa(elotag, o, t, i)
        if not ss_.get(f"fd_{elotag}_felismeres"):
            ss_[f"fd_{elotag}_felismeres"] = f"Felismerve ({forras}): {nev} ({o}) – {t}, {i}"
        return
    # Többértelmű: a régi település törlődik, a felhasználó választ.
    ss_[f"fd_{elotag}_telepules"] = ""
    ss_[f"fd_{elotag}_telep_opciok"] = jeloltek
    ss_[f"fd_{elotag}_telep_valaszto"] = None


def terkep_embed_kulcs() -> str | None:
    """A beágyazott térkép külön, webhelyre korlátozott kulcsa (GOOGLE_MAPS_EMBED_API_KEY).

    Az app.py-ban van (nem a distance.py-ban), mert a Streamlit Cloud frissítéskor nem
    tölti újra a már importált modulokat. Secrets-fájl hiányában None.
    """
    kulcs = os.environ.get("GOOGLE_MAPS_EMBED_API_KEY", "").strip()
    if kulcs:
        return kulcs
    try:
        return str(st.secrets.get("GOOGLE_MAPS_EMBED_API_KEY", "")).strip() or None
    except Exception:
        return None


def telepules_valasztva(elotag: str) -> None:
    """Többértelmű találatnál a választott jelölt országa és települése kerül a mezőkbe."""
    ss_ = st.session_state
    idx = ss_.get(f"fd_{elotag}_telep_valaszto")
    opciok = ss_.get(f"fd_{elotag}_telep_opciok") or []
    if idx is None or not 0 <= idx < len(opciok):
        return
    o, nev, t, i = opciok[idx]
    hely_beallitasa(elotag, o, t, i)
    ss_[f"fd_{elotag}_felismeres"] = f"Kiválasztva: {nev} ({o}) – {t}, {i}"


@st.cache_data(ttl=7 * 24 * 3600, max_entries=500, show_spinner=False)
def tavolsag_gyorsitotarral(honnan: str, hova: str, _kulcs: str) -> float:
    """Ugyanarra a viszonylatra ne induljon újabb (fizetős) Google-hívás. Hibát nem tárol."""
    return tav.google_tavolsag(honnan, hova, _kulcs).km


def km_lekerese(honnan: str, hova: str, kulcs: str) -> None:
    try:
        km = tavolsag_gyorsitotarral(honnan, hova, kulcs)
    except tav.TavolsagHiba as exc:
        st.session_state.fd_km_hiba = str(exc)
        return
    st.session_state.fd_km = float(round(km))
    st.session_state.fd_km_forras = f"Google Maps: {szam(km, 1)} km ({honnan} → {hova})"
    st.session_state.pop("fd_km_hiba", None)


def alaphelyzet() -> None:
    for kulcs in list(st.session_state.keys()):
        del st.session_state[kulcs]


def alap_allapot() -> dict:
    """Az alkalmazás alapértékei (az AI-átadás ezekhez méri, mit módosított kézzel a felhasználó)."""
    alap_pk = POTKOCSI_TIPUSOK[ALAP_TIPUS]
    return {
        "pk_tipus": ALAP_TIPUS, "pk_hossz": float(alap_pk.hossz_cm), "pk_szel": float(alap_pk.szelesseg_cm),
        "pk_mag": float(alap_pk.magassag_cm), "pk_teherbiras": ALAP_TEHERBIRAS_KG, "pk_szabad": False,
        "kg_per_ldm": ALAP_KG_PER_LDM, "kerekites": ALAP_KEREKITES, "idokorlat": 3.0,
        "fd_dijalap": DIJALAP_KM, "fd_f_orszag": rt.HAZAI, "fd_l_orszag": "AT", "fd_km": 0.0,
        "fd_eur_per_km": rt.javasolt_eur_per_km(rt.viszonylat(rt.HAZAI, "AT")), "fd_szolg": fp.SZOLG_AUTO,
        "fd_csoport": -1, "arfolyam": 400.0, "penznem": "EUR",
    }


def allapot_init() -> None:
    for kulcs, ertek in alap_allapot().items():
        st.session_state.setdefault(kulcs, ertek)
    for kulcs, forras in (("pk_szabad_hossz", "pk_hossz"), ("pk_szabad_szel", "pk_szel"), ("pk_szabad_mag", "pk_mag")):
        st.session_state.setdefault(kulcs, st.session_state[forras])

    if "csoport_idk" in st.session_state:
        # A feltételesen megjelenő mezők értéke elveszhet, amíg rejtve vannak.
        for gid in st.session_state.csoport_idk:
            for nev, ertek in CSOPORT_ALAP.items():
                st.session_state.setdefault(k(nev, gid), ertek)
        return
    st.session_state.csoport_idk = []
    st.session_state.kovetkezo_id = 1
    for adatok in PELDAK["Vegyes halmozás – 8 + 4 EUR-raklap"]:
        csoport_hozzaad(**adatok)


allapot_init()


@st.cache_data(show_spinner="Rakodási elrendezés optimalizálása…", max_entries=64)
def optimalizal_gyorsitotarral(
    tetelek: tuple[Tetel, ...], hossz_cm: float, szelesseg_cm: float, idokorlat_s: float,
) -> PakolasEredmeny:
    return optimalizal(list(tetelek), hossz_cm, szelesseg_cm, idokorlat_s)


def pakolo(tetelek, hossz_cm, szelesseg_cm, idokorlat_s):
    return optimalizal_gyorsitotarral(tuple(tetelek), hossz_cm, szelesseg_cm, idokorlat_s)


# ---------------------------------------------------------------------------
# Kalkulátor-állapot → számítási bemenet (a Rakomány fül és az automatikus feldolgozás közös kódja)
# ---------------------------------------------------------------------------


def csoport_allapotbol(gid: int, sorszam: int) -> RakomanyCsoport:
    """Egy rakománycsoport a session state mezőiből (validálás nélkül)."""
    s_ = st.session_state
    darab = int(s_[k("darab", gid)])
    if s_[k("suly_mod", gid)] == SULY_EGYSEG:
        suly = float(s_[k("suly", gid)])
    else:
        suly = float(s_[k("ossz_suly", gid)]) / darab
    szint = SZINT_OPCIOK[s_[k("szint_opcio", gid)]]
    if szint is None:
        szint = int(s_[k("szint_egyedi", gid)])
    raterheles = float(s_[k("raterheles", gid)]) if szint > 1 and s_[k("raterheles_ismert", gid)] else None
    szabvanyos = s_[k("mod", gid)] == MOD_SZABVANYOS
    return RakomanyCsoport(
        nev=str(s_[k("nev", gid)]).strip() or f"{sorszam}. csoport",
        hossz_cm=float(s_[k("hossz", gid)]),
        szelesseg_cm=float(s_[k("szel", gid)]),
        magassag_cm=float(s_[k("mag", gid)]),
        darab=darab,
        suly_kg=suly,
        max_szint=szint,
        forgathato=bool(s_[k("forgathato", gid)]),
        valtakozo_tajolas=bool(s_[k("valtakozo", gid)]) and szint > 1,
        raterheles_kg=raterheles,
        tipus=s_[k("tipus", gid)] if szabvanyos else "Egyedi rakomány",
        raklap_meret_cm=RAKLAP_TIPUSOK.get(s_[k("tipus", gid)]) if szabvanyos else None,
    )


def potkocsi_allapotbol() -> Potkocsi:
    s_ = st.session_state
    return Potkocsi(
        tipus=s_.pk_tipus,
        hossz_cm=float(s_.pk_hossz),
        szelesseg_cm=float(s_.pk_szel),
        magassag_cm=float(s_.pk_mag),
        teherbiras_kg=float(s_.pk_teherbiras),
        szabad_hossz_cm=float(s_.pk_szabad_hossz) if s_.pk_szabad else None,
        szabad_szelesseg_cm=float(s_.pk_szabad_szel) if s_.pk_szabad else None,
        szabad_magassag_cm=float(s_.pk_szabad_mag) if s_.pk_szabad else None,
    )


def dij_beallitasok_allapotbol() -> af.DijBeallitasok:
    """A Fuvardíj fül aktuális díjparaméterei (ugyanazok a kulcsok és alapértékek, mint a fülön)."""
    s_ = st.session_state
    p = s_.get("penznem", "EUR")
    arazas = s_.get("arazas", ARAZAS_HASZONKULCS)
    ldm_alap = {LDM_ALAP_FIZIKAI: af.LDM_FIZIKAI, LDM_ALAP_ELMELETI: af.LDM_ELMELETI}.get(
        s_.get("ldm_alap"), af.LDM_ELSZAMOLASI)
    csoport = int(s_.get("fd_csoport", -1))
    return af.DijBeallitasok(
        km_alapu=s_.get("fd_dijalap", DIJALAP_KM) == DIJALAP_KM,
        penznem=p,
        arfolyam=float(s_.get("arfolyam") or 400.0),
        eur_per_km=float(s_.get("fd_eur_per_km") or 0.0),
        szolgaltatas=s_.get("fd_szolg", fp.SZOLG_AUTO),
        ltl_csoport=None if csoport < 0 else csoport,
        alvallalkozoi_dij_eur=float(s_.get("fd_alvallalkozo") or 0.0),
        dij_per_ldm=float(s_.get(f"dij_per_ldm_{p}", 450.0 if p == "EUR" else 180000.0)),
        ldm_alap=ldm_alap,
        minimum_dij=float(s_.get(f"minimum_{p}") or 0.0),
        utdij=float(s_.get(f"utdij_{p}") or 0.0),
        uzemanyag_pct=float(s_.get("uzemanyag_pct") or 0.0),
        varakozas_ora=float(s_.get("varakozas_ora") or 0.0),
        varakozas_oradij=float(s_.get(f"varakozas_oradij_{p}") or 0.0),
        egyeb_felar=float(s_.get(f"egyeb_{p}") or 0.0),
        arazas_mod=ARAZAS_MOD.get(arazas, "haszonkulcs"),
        szazalek=float(s_.get(f"szazalek_{arazas}", 15.0)),
        fix_profit=float(s_.get(f"fix_profit_{p}") or 0.0),
    )


def hely_cimke(elotag: str) -> str:
    s_ = st.session_state
    orszag = str(s_.get(f"fd_{elotag}_orszag") or "")
    hely = (s_.get(f"fd_{elotag}_telepules") or "").strip() or (s_.get(f"fd_{elotag}_irsz") or "").strip()
    return f"{hely} ({orszag})" if hely else orszag


def szamitas_futtatasa(ismert_km: float | None = None, forras: str = "ai") -> None:
    """3–5. lépés a kalkulátor jelenlegi állapotából: párhuzamos rakomány- és távolságszámítás,
    majd díj és ajánlattervezet. A szálak csak másolt bemenetet kapnak; az eredményt itt, a fő
    folyamatban írjuk vissza a session state-be."""
    s_ = st.session_state
    pk_ = potkocsi_allapotbol()
    csoportok_ = []
    for sorszam, gid in enumerate(list(s_.csoport_idk), start=1):
        cs_ = csoport_allapotbol(gid, sorszam)
        if not validal_csoport(cs_):
            csoportok_.append(cs_)
    cfg_ = ElszamolasiKonfig(kg_per_ldm=float(s_.kg_per_ldm), kerekites=s_.kerekites)
    honnan = tav.cim_szoveg(s_.fd_f_orszag, s_.get("fd_f_irsz") or "", s_.get("fd_f_telepules") or "")
    hova = tav.cim_szoveg(s_.fd_l_orszag, s_.get("fd_l_irsz") or "", s_.get("fd_l_telepules") or "")
    if forras == "sheets":
        adatok = af.AjanlatAdatok(honnan=hely_cimke("f"), hova=hely_cimke("l"), hivatkozas=s_.get("hivatkozas") or "",
                                  potkocsi=str(s_.pk_tipus))
    else:
        kulonleges = tuple(x.strip() for x in (s_.get("ai_kulonleges") or "").split(";") if x.strip())
        adatok = af.AjanlatAdatok(
            honnan=hely_cimke("f"), hova=hely_cimke("l"),
            hivatkozas=s_.get("hivatkozas") or s_.get("ai_hivatkozas") or "",
            kapcsolattarto=s_.get("ai_kapcs_nev") or "", felrakas_datum=s_.get("ai_f_datum") or "",
            lerakas_datum=s_.get("ai_l_datum") or "", arunev=s_.get("ai_arunev") or "", potkocsi=str(s_.pk_tipus),
            kulonleges=kulonleges,
        )
    eredmeny = af.folyamat(
        csoportok_, pk_, cfg_, float(s_.idokorlat), honnan, hova, s_.fd_f_orszag, s_.fd_l_orszag,
        tav.google_kulcs(), dij_beallitasok_allapotbol(), adatok, tavolsag_fv=tav.google_tavolsag,
        ismert_km=ismert_km,
    )
    r = eredmeny.resz
    if r.km is not None:
        s_.fd_km = float(round(r.km))
        s_.fd_km_forras = r.km_forras
        s_.pop("fd_km_hiba", None)
    elif tav.google_kulcs() and r.km_hiba:
        s_.fd_km_hiba = r.km_hiba
    if isinstance(s_.get("ai_forras"), dict):
        s_["ai_forras"]["fd_km"] = s_.get("fd_km")
    s_["ai_folyamat"] = eredmeny
    s_["ai_ajanlat_szoveg"] = eredmeny.ajanlat


@hibaturo
def szamitas_es_ajanlat() -> None:
    """A jóváhagyott adatlapból: 1–2. kitöltés (Rakomány + Fuvardíj fül), majd 3–5. számítás és ajánlat."""
    s_ = st.session_state
    s_.pop("ai_folyamat", None)
    akadalyok = af.adatlap_akadalyok(ai_adatlap())
    if akadalyok:
        s_["ai_folyamat_akadaly"] = akadalyok
        return
    s_.pop("ai_folyamat_akadaly", None)
    atad_a_kalkulatornak(km_lekeressel=False)  # a távolság a párhuzamos számításban készül
    szamitas_futtatasa()


@hibaturo
def ajanlat_frissitese() -> None:
    """Újraszámolás a kalkulátor jelenlegi értékeivel (a már megadott km-rel, új Google-hívás nélkül)."""
    km = float(st.session_state.get("fd_km") or 0)
    szamitas_futtatasa(ismert_km=km if km > 0 else None, forras=st.session_state.get("osszegzo_forras", "ai"))


# ---------------------------------------------------------------------------
# Gmail-integráció (csak olvasás). A token kizárólag az adott munkamenet memóriájában van.
# ---------------------------------------------------------------------------

BEMENET_KEZI = "✍️ Kézi beillesztés"
BEMENET_GMAIL = "📬 Gmail-fiókból"
GMAIL_KULCSOK = ("gmail_token", "gmail_cim", "gmail_auth", "gmail_talalat", "gmail_kijelolt", "gmail_fejek",
                 "gmail_oldal", "gmail_megnyitott", "gmail_tartalom", "gmail_export_eredmeny")
GMAIL_FEJ_CACHE = 2000  # ennyi levélfejléc marad a munkamenetben (lapozáskor nem kell újra letölteni)


def gmail_konfig() -> go.OAuthKonfig | None:
    """A Streamlit Secrets `[gmail]` szakasza (client_id, client_secret, redirect_uri)."""
    try:
        return go.konfig_betoltese(st.secrets.get("gmail"))
    except Exception:
        return None


@st.cache_resource(show_spinner=False)
def gmail_fuggo_tar() -> go.FuggoKeresTar:
    """Folyamatszintű tár: csak az elindított hitelesítések state → PKCE-ellenőrző párjai (tokent nem tárol)."""
    return go.FuggoKeresTar()


def gmail_uzenet(szint: str, szoveg: str) -> None:
    st.session_state["gmail_uzenet"] = (szint, szoveg)


def gmail_kapcsolat_bontasa(uzenet: str | None = None, visszavon: bool = False) -> None:
    s_ = st.session_state
    token = s_.get("gmail_token")
    if visszavon and token:
        go.visszavonas(token)
    for kulcs in GMAIL_KULCSOK:
        s_.pop(kulcs, None)
    if uzenet:
        gmail_uzenet("figyelmeztetes", uzenet)


def gmail_levalasztas() -> None:
    gmail_kapcsolat_bontasa(visszavon=True)
    gmail_uzenet("info", "A Gmail-fiók leválasztva, a hozzáférést visszavontuk.")


def gmail_visszateres_kezelese() -> None:
    """A Google visszairányítása (?code=…&state=… vagy ?error=…): state-ellenőrzés és tokencsere."""
    qp = st.query_params
    if not any(p in qp for p in ("code", "state", "error")):
        return
    kod, state, hiba = qp.get("code", ""), qp.get("state", ""), qp.get("error", "")
    st.query_params.clear()  # a kód ne maradjon a címsorban / előzményekben
    s_ = st.session_state
    s_["ai_bemenet_mod"] = BEMENET_GMAIL
    if hiba:
        try:
            gmail_fuggo_tar().felhasznal(state)
        except go.OAuthHiba:
            pass
        gmail_uzenet("hiba", go.visszateresi_hiba(hiba))
        return
    konfig = gmail_konfig()
    if not konfig:
        gmail_uzenet("hiba", "A Gmail-integráció nincs beállítva a Streamlit Secretsben ([gmail] szakasz).")
        return
    try:
        verifier = gmail_fuggo_tar().felhasznal(state)
        token = go.kod_csere(konfig, kod, verifier)
    except go.OAuthHiba as exc:
        gmail_uzenet("hiba", f"A Gmail-csatlakoztatás nem sikerült: {exc}")
        return
    for kulcs in GMAIL_KULCSOK:
        s_.pop(kulcs, None)
    s_["gmail_token"] = token
    try:
        s_["gmail_cim"] = gc.profil_cim(token.access_token)
    except gc.GmailHiba:
        s_["gmail_cim"] = ""
    gmail_uzenet("ok", "Gmail-fiók csatlakoztatva (csak olvasási jogosultsággal).")


def gmail_hozzaferes() -> str | None:
    """Érvényes hozzáférési token; lejárt tokent frissít, sikertelen frissítésnél leválaszt."""
    s_ = st.session_state
    token: go.Token | None = s_.get("gmail_token")
    if not token:
        return None
    if token.lejart():
        konfig = gmail_konfig()
        if not konfig:
            gmail_kapcsolat_bontasa("A Gmail-integráció beállítása hiányzik – csatlakoztassa újra a fiókot.")
            return None
        try:
            token = go.frissites(konfig, token)
        except go.OAuthHiba as exc:
            gmail_kapcsolat_bontasa(str(exc))
            return None
        s_["gmail_token"] = token
    return token.access_token


def gmail_hiba_kezelese(exc: gc.GmailHiba) -> None:
    if exc.ujrahitelesites:
        gmail_kapcsolat_bontasa(str(exc))
    else:
        gmail_uzenet("hiba", str(exc))


def gmail_auth_url(konfig: go.OAuthKonfig) -> str:
    """Munkamenetenként egy, legfeljebb ~9 percig újrahasznált engedélyezési link (nem minden újrafutásnál új state)."""
    s_ = st.session_state
    adat = s_.get("gmail_auth")
    if not adat or time.time() - adat[1] > go.STATE_ERVENYES_S - 60:
        state, verifier = gmail_fuggo_tar().uj()
        adat = (go.engedelyezesi_url(konfig, state, verifier), time.time())
        s_["gmail_auth"] = adat
    return adat[0]


def gmail_sheets_index_frissites() -> None:
    """A táblázat állapotindexe (exportált levelek) és listája – egyetlen Sheets-olvasással."""
    konfig = sheets_konfig()
    if not konfig or not sheets_engedelyezett(konfig):
        st.session_state["sheets_index"] = None
        return
    try:
        st.session_state["sheets_fuvarok"] = sheets_fuvarok_olvasasa(sheets_kliens(konfig))
    except sc.SheetsHiba as exc:
        st.session_state["sheets_index"] = None
        gmail_uzenet("figyelmeztetes", f"A táblázat állapota nem olvasható, a levelek állapota nem látszik: {exc}")


def gmail_fejlecek_betoltese() -> None:
    """Az aktuális oldal hiányzó fejléceinek lekérése (párhuzamosan); a már letöltöttek a munkamenetben maradnak."""
    s_ = st.session_state
    talalat = s_.get("gmail_talalat")
    token = gmail_hozzaferes()
    if not talalat or not token:
        return
    cache: dict = s_.setdefault("gmail_fejek", {})
    hianyzo = [i for i in gl.oldal_idk(talalat["idk"], s_.get("gmail_oldal", 0)) if i not in cache]
    if not hianyzo:
        return
    try:
        for fej in gc.fejlecek_lekerese(token, hianyzo):
            cache[fej.id] = fej
    except gc.GmailHiba as exc:
        gmail_hiba_kezelese(exc)
    while len(cache) > GMAIL_FEJ_CACHE:
        cache.pop(next(iter(cache)))


@hibaturo
def gmail_kereses() -> None:
    """Szűrés a Gmail-lekérdezésben (dátum, magyar időzóna): a találatok azonosítói + az első oldal fejlécei."""
    s_ = st.session_state
    token = gmail_hozzaferes()
    if not token:
        return
    tol, ig = gl.idoszak_tartomany(s_.get("gmail_idoszak") or gl.ALAP_IDOSZAK, gl.ma_budapest(),
                                   s_.get("gmail_tol"), s_.get("gmail_ig"))
    try:
        lista = gc.azonositok_lekerese(token, gc.lekerdezes(tol, ig))
    except gc.GmailHiba as exc:
        gmail_hiba_kezelese(exc)
        return
    s_["gmail_talalat"] = {"idk": lista.idk, "csonkolt": lista.csonkolt, "cimke": gl.tartomany_cimke(tol, ig)}
    s_["gmail_kijelolt"] = set()
    s_["gmail_oldal"] = 0
    s_["gmail_megnyitott"] = None
    s_.pop("gmail_export_eredmeny", None)
    gmail_tabla_uj_verzio()
    gmail_sheets_index_frissites()
    gmail_fejlecek_betoltese()


def gmail_tabla_uj_verzio() -> None:
    st.session_state["gmail_tabla_verzio"] = st.session_state.get("gmail_tabla_verzio", 0) + 1


def gmail_oldal_valtas(lepes: int) -> None:
    s_ = st.session_state
    talalat = s_.get("gmail_talalat") or {"idk": []}
    s_["gmail_oldal"] = min(max(0, s_.get("gmail_oldal", 0) + lepes), gl.oldalak_szama(len(talalat["idk"])) - 1)
    gmail_tabla_uj_verzio()
    gmail_fejlecek_betoltese()


def gmail_kijeloles(mod: str) -> None:
    s_ = st.session_state
    idk = (s_.get("gmail_talalat") or {}).get("idk", [])
    if mod == "osszes":
        s_["gmail_kijelolt"] = set(idk)
    elif mod == "nem_exportalt":
        s_["gmail_kijelolt"] = gl.nem_exportaltak(idk, s_.get("sheets_index"))
    else:
        s_["gmail_kijelolt"] = set()
    gmail_tabla_uj_verzio()


def gmail_tabla_valtozott(kulcs: str) -> None:
    s_ = st.session_state
    szerk = (s_.get(kulcs) or {}).get("edited_rows") or {}
    talalat = s_.get("gmail_talalat") or {"idk": []}
    valtozas = gl.tabla_szerkesztes(szerk, gl.oldal_idk(talalat["idk"], s_.get("gmail_oldal", 0)),
                                    set(s_.get("gmail_kijelolt") or set()), s_.get("gmail_megnyitott"))
    s_["gmail_kijelolt"] = valtozas.kijelolt
    s_["gmail_megnyitott"] = valtozas.megnyitott
    gmail_tabla_uj_verzio()  # a táblázat új alapállapotból rajzolódik (a kijelölés a munkamenetben van)


def gmail_level_tartalma(uid: str) -> dict | None:
    """A megnyitott levél teljes szövege (csak megnyitáskor töltődik le; a munkamenetben gyorsítótárazva)."""
    s_ = st.session_state
    cache: dict = s_.setdefault("gmail_tartalom", {})
    if uid not in cache:
        token = gmail_hozzaferes()
        if not token:
            return None
        try:
            level = gc.level_lekerese(token, uid)
        except gc.GmailHiba as exc:
            gmail_hiba_kezelese(exc)
            return None
        cache[uid] = {"felado": level.felado, "targy": level.targy, "datum": level.datum,
                      "mellekletek": level.mellekletek, "szoveg": level.szoveg}
        while len(cache) > 20:
            cache.pop(next(iter(cache)))
    return cache[uid]


def ai_parhuzamos() -> int:
    """Egyszerre feldolgozott levelek száma (AI_PARHUZAMOS környezeti változó vagy Secrets; 1–8, alap: 3)."""
    ertek = os.environ.get("AI_PARHUZAMOS", "")
    if not ertek:
        try:
            ertek = str(st.secrets.get("AI_PARHUZAMOS", ""))
        except Exception:
            ertek = ""
    try:
        return max(1, min(8, int(ertek)))
    except ValueError:
        return sx.PARHUZAMOS_FELDOLGOZAS


@hibaturo
def gmail_koteg_export(idk: list[str]) -> None:
    """A kiválasztott levelek exportálása folyamatjelzővel; az eredmény és a mérés a munkamenetbe kerül."""
    s_ = st.session_state
    token = gmail_hozzaferes()
    konfig = sheets_konfig()
    if not token or not konfig or not sheets_engedelyezett(konfig):
        gmail_uzenet("hiba", "Az exportáláshoz csatlakoztatott (engedélyezett) Gmail-fiók és beállított "
                             "Google Sheets kell.")
        return
    kliens = sheets_kliens(konfig)
    hivas_elotte = kliens.hivasok
    folyamat = st.progress(0.0, text=f"Feldolgozás: 0/{len(idk)}")
    statusz = st.empty()

    def jelez(kesz: int, osszes: int, szoveg: str) -> None:
        arany = kesz / osszes if osszes else 1.0
        folyamat.progress(arany, text=f"Feldolgozás: {kesz}/{osszes} ({arany:.0%})")
        statusz.caption(szoveg)

    # Az API-kulcsot a fő szálon olvassuk ki (Streamlit Secrets), a párhuzamos szálak csak a kész értéket kapják.
    kinyero = functools.partial(ee.fuvarigeny_kinyerese, api_kulcs=ee.api_kulcs_elerheto())
    try:
        e = sx.kotegelt_exportalas(token, idk, kliens, kinyero, visszajelzes=jelez, max_parhuzamos=ai_parhuzamos())
    except sc.SheetsHiba as exc:
        gmail_uzenet("hiba", f"Az exportálás nem indult el: {exc}")
        return
    sikeres_idk = {ex.export.tech_sorok[0][1] for ex in e.sikeres if ex.export and ex.export.tech_sorok}
    s_["gmail_kijelolt"] = set(s_.get("gmail_kijelolt") or set()) - sikeres_idk - set(e.duplikalt)
    index = s_.get("sheets_index")
    if isinstance(index, dict):
        for ex in e.sikeres:
            for sor in ex.export.tech_sorok:
                index[sor[1]] = sor[4]
    s_["gmail_export_eredmeny"] = {
        "sikeres": [(ex.fuvar_id, ex.export.allapot, len(ex.export.fo_sorok), ex.potolt_tech,
                     "; ".join(ex.export.hianyzo + ex.export.ellenorzendo)) for ex in e.sikeres],
        "duplikalt": len(e.duplikalt), "hibak": [(sx.fuvar_azonosito(u), h) for u, h in e.hibak],
        "meres": e.meres, "sheets_hivas": kliens.hivasok - hivas_elotte, "ai_hivas": e.hivasok.get("AI", 0),
        "sorok": e.sorok, "kivalasztott": len(idk),
    }
    if e.ujrahitelesites:
        gmail_kapcsolat_bontasa("A Gmail-engedély lejárt vagy visszavonták – csatlakoztassa újra a fiókot.")
    gmail_tabla_uj_verzio()
    sheets_frissites()  # a lenti „Beérkezett fuvarajánlat-kérések” lista (1 Sheets-olvasás)


# ---------------------------------------------------------------------------
# Google Sheets – beérkezett fuvarajánlat-kérések (szolgáltatásfiók, az alkalmazás szintjén)
# ---------------------------------------------------------------------------

SHEETS_UZENET = "sheets_uzenet"


def sheets_konfig() -> sc.SheetsKonfig | None:
    try:
        return sc.konfig_betoltese(st.secrets.get("sheets"), st.secrets.get("gcp_service_account"))
    except Exception:
        return None


def sheets_engedelyezett(konfig: sc.SheetsKonfig) -> bool:
    """A táblázat üzleti adatot tartalmaz: csak csatlakoztatott (és ha meg van adva, engedélyezett) Gmail-fiókkal."""
    s_ = st.session_state
    if not s_.get("gmail_token"):
        return False
    if not konfig.engedelyezett_cimek:
        return True
    return (s_.get("gmail_cim") or "").strip().lower() in konfig.engedelyezett_cimek


def sheets_kliens(konfig: sc.SheetsKonfig) -> sc.SheetsKliens:
    """Munkamenetenként egy kliens: a szolgáltatásfiók-tokent, a már ellenőrzött munkalapokat és azok
    azonosítóit nem kéri le minden kattintásnál újra (korábban kattintásonként 2 token + 3 előkészítő olvasás)."""
    s_ = st.session_state
    kulcs = (konfig.spreadsheet_id, konfig.szolgaltatasfiok_cim)
    tarolt = s_.get("_sheets_kliens")
    if not tarolt or tarolt[0] != kulcs:
        tarolt = (kulcs, sc.SheetsKliens(konfig.spreadsheet_id, sc.munkamenet(konfig)))
        s_["_sheets_kliens"] = tarolt
    return tarolt[1]


def sheets_uzenet(szint: str, szoveg: str) -> None:
    st.session_state[SHEETS_UZENET] = (szint, szoveg)


def sheets_fuvarok_olvasasa(kliens: sc.SheetsKliens) -> list[sx.FuvarSor]:
    """A két munkalap egyetlen olvasással; közben a levéllista állapotindexe is frissül."""
    kliens.elokeszites()
    try:
        fo, tech = kliens.mindket_lap()
    except sc.SheetsHiba:
        st.session_state.pop("_sheets_kliens", None)  # pl. törölt munkalap: legközelebb újra ellenőrizzük
        raise
    st.session_state["sheets_index"] = sx.allapot_index(fo, tech)[0]
    return sx.sorok_osszekapcsolasa(fo, tech)


@hibaturo
def sheets_frissites() -> None:
    konfig = sheets_konfig()
    if not konfig or not sheets_engedelyezett(konfig):
        return
    try:
        st.session_state["sheets_fuvarok"] = sheets_fuvarok_olvasasa(sheets_kliens(konfig))
    except sc.SheetsHiba as exc:
        sheets_uzenet("hiba", f"A táblázat beolvasása nem sikerült: {exc}")


def _normal(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", (s or "").lower()) if not unicodedata.combining(c)).strip()


def orszag_dontes(irsz: str, telepules: str, ai_orszag: str) -> tuple[str | None, list[str], str]:
    """(egyértelmű országkód vagy None, jelölt országkódok, irányítószám előtag nélkül).

    „AT-1230” alakból az ország egyértelmű. Egyébként Google-kulccsal a meglévő országfelismerés
    (Geocoding) adja a jelölteket, a település nevével szűrve; ha így sem egyértelmű, vagy nincs kulcs,
    a felhasználónak kell megerősítenie (az AI-ból származó ország csak előválasztás).
    """
    kod, tiszta = cd.orszag_elotag(irsz or "")
    if kod:
        return kod, [kod], tiszta
    jeloltek: list[tuple] = []
    kulcs = tav.google_kulcs()
    if kulcs and tiszta:
        try:
            jeloltek = orszag_felismerese_gyorsitotarral(tiszta, kulcs, ai_orszag or None)
        except cd.GeocodeHiba:
            jeloltek = []
    if jeloltek and telepules:
        illeszkedo = [j for j in jeloltek if _normal(telepules) in _normal(j[2]) or _normal(j[2]) in _normal(telepules)]
        jeloltek = illeszkedo or jeloltek
    kodok = list(dict.fromkeys(j[0] for j in jeloltek))
    if len(kodok) == 1:
        return kodok[0], kodok, tiszta
    if not kodok and ai_orszag in ORSZAG_KODOK:
        kodok = [ai_orszag]
    return None, kodok, tiszta


def sheets_sor_valasztva() -> None:
    """A táblázat egy sorának kiválasztása (st.dataframe egysoros kijelölés) → betöltés."""
    s_ = st.session_state
    sorok = ((s_.get("sheets_tabla") or {}).get("selection") or {}).get("rows") or []
    fuvarok = s_.get("sheets_fuvarok") or []
    if sorok and sorok[0] < len(fuvarok) and fuvarok[sorok[0]].fuvar_id:
        s_["sheets_valasztott"] = fuvarok[sorok[0]].fuvar_id
        sheets_betoltes()


@hibaturo
def sheets_betoltes() -> None:
    """A kiválasztott fuvar adatai közvetlenül a táblázatból (új AI-hívás nélkül) a Rakomány és a Fuvardíj fülre."""
    s_ = st.session_state
    fid = s_.get("sheets_valasztott")
    konfig = sheets_konfig()
    if not fid or not konfig or not sheets_engedelyezett(konfig):
        return
    try:
        fuvarok = sheets_fuvarok_olvasasa(sheets_kliens(konfig))  # friss adat a táblázatból
    except sc.SheetsHiba as exc:
        sheets_uzenet("hiba", f"A táblázat beolvasása nem sikerült: {exc}")
        return
    s_["sheets_fuvarok"] = fuvarok
    sor = next((f for f in fuvarok if f.fuvar_id == fid), None)
    if sor is None:
        sheets_uzenet("hiba", f"A(z) {fid} fuvar már nem található a táblázatban.")
        return
    b = sx.betoltendo(sor)
    for kulcs in ("ai_folyamat", "ai_folyamat_akadaly", "ai_ajanlat_szoveg", "ai_atadas"):
        s_.pop(kulcs, None)

    # Rakomány mód: A–E → a meglévő rakománycsoport-mezők (mintha kézzel töltötték volna ki).
    gid = None
    if b.rakomany:
        for regi in list(s_.csoport_idk):
            csoport_torol(regi)
        csoport_hozzaad(nev=f"{fid}", mod=MOD_EGYEDI, darab=int(b.rakomany["darab"]),
                        hossz=float(b.rakomany["hossz"]), szel=float(b.rakomany["szel"]),
                        mag=float(b.rakomany["mag"]), suly_mod=SULY_EGYSEG, suly=float(b.rakomany["suly"]))
        gid = s_.csoport_idk[-1]

    # Fuvardíj mód: F–I → irányítószám és település; ország a meglévő felismeréssel.
    dontes = {}
    for elotag, irsz, telepules, ai_orszag in (("f", b.f_irsz, b.f_telepules, sor.f_orszag_ai),
                                                ("l", b.l_irsz, b.l_telepules, sor.l_orszag_ai)):
        for nev in ("telep_opciok", "telep_info", "felismeres"):
            s_.pop(f"fd_{elotag}_{nev}", None)
        kod, jeloltek, tiszta = orszag_dontes(irsz, telepules, ai_orszag)
        s_[f"fd_{elotag}_irsz"] = tiszta
        s_[f"fd_{elotag}_telepules"] = telepules
        if kod:
            s_[f"fd_{elotag}_orszag"] = kod
        dontes[elotag] = {"kod": kod, "jeloltek": jeloltek, "ai": ai_orszag}
    javaslat_frissitese()
    s_.fd_km = 0.0
    for kulcs in ("fd_km_forras", "fd_km_hiba"):
        s_.pop(kulcs, None)
    s_["viszonylat"] = f"{b.f_telepules or b.f_irsz} – {b.l_telepules or b.l_irsz}".strip(" –")
    s_["hivatkozas"] = fid
    s_["sheets_betoltes"] = {"fid": fid, "gid": gid, "hianyzo": b.hianyzo, "orszag": dontes,
                             "allapot": sor.allapot, "ellenorzendo": sor.ellenorzendo, "megjegyzes": sor.megjegyzes}
    for kulcs in ("sheets_halmozas", "sheets_forgathato", "sheets_f_orszag", "sheets_l_orszag"):
        s_.pop(kulcs, None)
    s_["osszegzo_forras"] = "sheets"


@hibaturo
def sheets_megerosites() -> None:
    """A táblázatban nem szereplő adatok (halmozhatóság, forgathatóság, bizonytalan ország) megerősítése,
    majd a meglévő párhuzamos rakomány- és távolságszámítás, díj és ajánlat."""
    s_ = st.session_state
    b = s_.get("sheets_betoltes")
    if not b:
        return
    hianyzik = []
    gid = b["gid"]
    if gid is not None:
        if s_.get("sheets_halmozas") not in SZINT_OPCIOK:
            hianyzik.append("halmozhatóság")
        if s_.get("sheets_forgathato") not in ("igen", "nem"):
            hianyzik.append("forgathatóság")
    for elotag, nev in (("f", "felrakó"), ("l", "lerakó")):
        if not b["orszag"][elotag]["kod"] and s_.get(f"sheets_{elotag}_orszag") not in ORSZAG_KODOK:
            hianyzik.append(f"{nev} ország")
    if hianyzik:
        sheets_uzenet("hiba", "Kérjük, erősítse meg: " + ", ".join(hianyzik) + ".")
        return
    if gid is not None and gid in s_.csoport_idk:
        s_[k("szint_opcio", gid)] = s_["sheets_halmozas"]
        s_[k("forgathato", gid)] = s_["sheets_forgathato"] == "igen"
    for elotag in ("f", "l"):
        if not b["orszag"][elotag]["kod"]:
            s_[f"fd_{elotag}_orszag"] = s_[f"sheets_{elotag}_orszag"]
            b["orszag"][elotag]["kod"] = s_[f"sheets_{elotag}_orszag"]
    javaslat_frissitese()
    b["megerositve"] = True
    honnan = tav.cim_szoveg(s_.fd_f_orszag, s_.get("fd_f_irsz") or "", s_.get("fd_f_telepules") or "")
    hova = tav.cim_szoveg(s_.fd_l_orszag, s_.get("fd_l_irsz") or "", s_.get("fd_l_telepules") or "")
    s_["ai_atadas"] = {"csoportok": 1 if gid is not None else 0, "kihagyott": 0, "csere": True,
                       "km_lekeres": bool(tav.google_kulcs()), "maps_link": tav.utvonal_link(honnan, hova),
                       "megerositetlen": 0}
    s_["osszegzo_forras"] = "sheets"
    if gid is None:
        sheets_uzenet("figyelmeztetes", "A rakományadatok hiányosak a táblázatban – a Fuvardíj fül kitöltve, "
                                        "a rakományt adja meg kézzel a 📦 Rakomány fülön.")
        return
    szamitas_futtatasa(forras="sheets")

gmail_visszateres_kezelese()


# ---------------------------------------------------------------------------
# Fejléc és oldalsáv
# ---------------------------------------------------------------------------

st.markdown(
    """
<div class="app-fejlec">
  <h1>🚚 Intelligens fuvar- és rakománykalkulátor</h1>
  <p>Elméleti, fizikai, tömegalapú és elszámolási LDM · optimalizált raklapelrendezés · rakodási terv a fuvarozónak.</p>
</div>
""",
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("🚛 Pótkocsi")
    st.selectbox(
        "Pótkocsitípus", list(POTKOCSI_TIPUSOK) + [EGYEDI_TIPUS], key="pk_tipus",
        on_change=potkocsi_tipus_valtozott,
        help="A típus kiválasztásakor a névleges belső méretek automatikusan betöltődnek.",
    )
    egyedi_pk = st.session_state.pk_tipus == EGYEDI_TIPUS
    st.number_input("Belső hossz (cm)", min_value=100.0, max_value=2500.0, step=10.0, format="%.0f",
                    key="pk_hossz", disabled=not egyedi_pk)
    st.number_input("Belső szélesség (cm)", min_value=100.0, max_value=350.0, step=1.0, format="%.0f",
                    key="pk_szel", disabled=not egyedi_pk,
                    help="Az elméleti LDM osztója (szélesség × 100) és az elhelyezés szélességi korlátja.")
    st.number_input("Belső magasság (cm)", min_value=50.0, max_value=450.0, step=5.0, format="%.0f",
                    key="pk_mag", disabled=not egyedi_pk)
    st.number_input("Hasznos teherbírás (kg)", min_value=100.0, max_value=60000.0, step=500.0, format="%.0f",
                    key="pk_teherbiras")
    st.checkbox(
        "A szabad rakodótér eltér a névlegestől", key="pk_szabad",
        help="Pl. kerékdob, rögzítősín, ajtókeret miatt. A rakodási terv a szabad méretekkel számol.",
    )
    if st.session_state.pk_szabad:
        st.number_input("Szabad hossz (cm)", min_value=1.0, max_value=2500.0, step=5.0, format="%.0f", key="pk_szabad_hossz")
        st.number_input("Szabad szélesség (cm)", min_value=1.0, max_value=350.0, step=1.0, format="%.0f", key="pk_szabad_szel")
        st.number_input("Szabad magasság (cm)", min_value=1.0, max_value=450.0, step=5.0, format="%.0f", key="pk_szabad_mag")

    with st.expander("⚖️ Elszámolási beállítások"):
        st.number_input(
            "Elszámolási index (kg / LDM)", min_value=1.0, max_value=10000.0, step=50.0, format="%.0f",
            key="kg_per_ldm",
            help="Díjszámítási tömegegyenérték: tömegalapú LDM = össztömeg ÷ index. Nem azonos a jármű terhelhetőségével.",
        )
        st.selectbox("Elszámolási LDM kerekítése", list(KEREKITESI_SZABALYOK), key="kerekites")
    with st.expander("⚙️ Optimalizálás"):
        st.slider(
            "Időkeret a pontos kereséshez (s)", min_value=1.0, max_value=15.0, step=1.0, key="idokorlat",
            help="Ha a keresés ennyi idő alatt nem zárul le, a program a legjobb talált elrendezést "
            "közelítő megoldásként jelöli.",
        )
    st.divider()
    st.button("↺ Alapértékek visszaállítása", on_click=alaphelyzet, width="stretch")
    st.caption("Az eredmények tervezési becslések, nem helyettesítik a fuvarozói visszaigazolást.")

ss = st.session_state
pk = potkocsi_allapotbol()
pk_hibak = validal_potkocsi(pk)
if pk_hibak:
    for h in pk_hibak:
        st.error(h)
    st.stop()
cfg = ElszamolasiKonfig(kg_per_ldm=float(ss.kg_per_ldm), kerekites=ss.kerekites)

osszegzo_hely = st.container()
tab_ai, tab_rakomany, tab_visszaig, tab_dij, tab_eredmeny, tab_sugo = st.tabs(
    ["🤖 AI e-mail-feldolgozás", "📦 Rakomány", "✅ Visszaigazolás", "💶 Fuvardíj", "📊 Összesítő", "ℹ️ Útmutató"]
)

# ---------------------------------------------------------------------------
# AI e-mail-feldolgozás fül
# ---------------------------------------------------------------------------

ai_osszegzo_hely = None
sheets_osszegzo_hely = None

GMAIL_UZENET_SZINT = {"ok": "ok", "info": "info", "hiba": "hiba", "figyelmeztetes": "figyelmeztetes"}


def gmail_felulet() -> None:
    """Gmail: csatlakoztatás, majd szűrt, lapozott levéllista, kijelölés és csoportos exportálás."""
    s_ = st.session_state
    uzenet = s_.pop("gmail_uzenet", None)
    if uzenet:
        st.markdown(uzenet_html(Uzenet(GMAIL_UZENET_SZINT.get(uzenet[0], "info"), uzenet[1])), unsafe_allow_html=True)
    konfig = gmail_konfig()
    if not konfig:
        st.markdown(uzenet_html(Uzenet(
            "info", "A Gmail-integráció nincs beállítva. A Streamlit Secretsben a [gmail] szakaszban adja meg a "
                    "client_id, client_secret és redirect_uri értékét.")), unsafe_allow_html=True)
        return
    if not s_.get("gmail_token"):
        st.link_button("🔗 Gmail-fiók csatlakoztatása", gmail_auth_url(konfig), type="primary")
        st.caption("A Google bejelentkezése új lapon nyílik meg; a hozzájárulás után abban a lapban folytassa. "
                   "Az alkalmazás csak olvasási jogot kér: levelet nem küld, nem módosít és nem töröl. "
                   "A kapcsolat csak ebben a böngészőmunkamenetben él – más felhasználó nem fér hozzá.")
        return

    c1, c2 = st.columns([3, 1], vertical_alignment="center")
    c1.markdown(f"Csatlakoztatott Gmail-fiók: `{s_.get('gmail_cim') or 'ismeretlen cím'}`")
    c2.button("Leválasztás", on_click=gmail_levalasztas, width="stretch")
    gmail_lista_felulet()


@st.fragment
def gmail_lista_felulet() -> None:
    """Dátumszűrés, találatok, kijelölés, levéllista, megtekintés és csoportos exportálás.

    Fragmentként fut: a kijelölés, a lapozás és a megtekintés csak ezt a részt rajzolja újra, nem az egész
    alkalmazást (rakományszámítás, díjszámítás). Az exportálás után a teljes oldal frissül.
    """
    s_ = st.session_state
    uzenet = s_.pop("gmail_uzenet", None)
    if uzenet:
        st.markdown(uzenet_html(Uzenet(GMAIL_UZENET_SZINT.get(uzenet[0], "info"), uzenet[1])), unsafe_allow_html=True)
    if not s_.get("gmail_token"):
        st.rerun()  # közben lejárt / leválasztották

    st.markdown("##### Dátumszűrés")
    s_.setdefault("gmail_idoszak", gl.ALAP_IDOSZAK)
    idoszak = st.segmented_control("Időszak", gl.IDOSZAKOK, key="gmail_idoszak", label_visibility="collapsed")
    if idoszak == gl.IDOSZAK_EGYENI:
        ma = gl.ma_budapest()
        s_.setdefault("gmail_tol", ma - timedelta(days=6))
        s_.setdefault("gmail_ig", ma)
        d1, d2 = st.columns(2)
        d1.date_input("Kezdő dátum", key="gmail_tol", format="YYYY.MM.DD", max_value=ma)
        d2.date_input("Befejező dátum", key="gmail_ig", format="YYYY.MM.DD", max_value=ma)
    st.button("🔎 Levelek keresése", on_click=gmail_kereses, type="primary")
    st.caption("A szűrés a Gmail-lekérdezésben történik (magyar idő szerint); a lista csak a fejléceket tölti le, "
               "a levél teljes szövegét megnyitáskor vagy exportáláskor.")

    talalat = s_.get("gmail_talalat")
    if not talalat:
        return
    st.divider()
    idk: list[str] = talalat["idk"]
    index = s_.get("sheets_index")
    kijelolt: set = set(s_.get("gmail_kijelolt") or set())
    sz = gl.szamok(idk, kijelolt, index)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Találatok", sz.talalat, help=f"Szűrés: {talalat['cimke']}")
    m2.metric("Kiválasztva", sz.kivalasztva)
    m3.metric("Exportálva", sz.exportalva if index is not None else "–")
    m4.metric("Feldolgozásra vár", sz.var if index is not None else "–")
    if talalat.get("csonkolt"):
        st.warning(f"A szűrésnek {gc.MAX_AZONOSITO}-nél több levél felel meg – szűkítse a dátumtartományt.")
    k1, k2, k3 = st.columns(3)
    k1.button("Összes kijelölése", on_click=gmail_kijeloles, args=("osszes",), width="stretch",
              help="Az aktuális szűrés összes találata, minden oldalon.")
    k2.button("Még nem exportáltak kijelölése", on_click=gmail_kijeloles, args=("nem_exportalt",), width="stretch",
              disabled=index is None)
    k3.button("Kijelölés törlése", on_click=gmail_kijeloles, args=("torles",), width="stretch")
    if not idk:
        st.info(f"Nincs beérkezett levél ebben az időszakban ({talalat['cimke']}).")
        return

    st.markdown("##### E-mailek listája")
    oldal = s_.get("gmail_oldal", 0)
    oldal_azonositok = gl.oldal_idk(idk, oldal)
    fejek: dict = s_.get("gmail_fejek") or {}
    megnyitott = s_.get("gmail_megnyitott")
    sorok = []
    for uid in oldal_azonositok:
        fej = fejek.get(uid)
        sorok.append({
            "Kiválasztás": uid in kijelolt,
            "Beérkezés időpontja": gc.datum_szoveg(fej.erkezes_ms) if fej else "…",
            "Feladó": fej.felado if fej else "…", "Tárgy": (fej.targy or "(nincs tárgy)") if fej else "…",
            "Feldolgozási állapot": gl.allapot(uid, index),
            "Fuvarkérés": ("✅" if fej.fuvar_keres else "–") if fej else "",
            "Megnyitás": uid == megnyitott,
        })
    kulcs = f"gmail_tabla_{s_.get('gmail_tabla_verzio', 0)}"
    st.data_editor(
        pd.DataFrame(sorok), key=kulcs, on_change=gmail_tabla_valtozott, args=(kulcs,), hide_index=True,
        width="stretch", disabled=["Beérkezés időpontja", "Feladó", "Tárgy", "Feldolgozási állapot", "Fuvarkérés"],
        column_config={
            "Kiválasztás": st.column_config.CheckboxColumn("Kiválasztás", width="small"),
            "Megnyitás": st.column_config.CheckboxColumn("👁 Megnyitás", width="small",
                                                         help="A levél teljes tartalmának megtekintése"),
            "Fuvarkérés": st.column_config.TextColumn("Fuvarkérés?", width="small",
                                                      help="Kulcsszavas felismerés – csak javaslat"),
        })
    oldalak = gl.oldalak_szama(len(idk))
    if oldalak > 1:
        l1, l2, l3 = st.columns([1, 2, 1], vertical_alignment="center")
        l1.button("◀ Előző", on_click=gmail_oldal_valtas, args=(-1,), disabled=oldal == 0, width="stretch")
        l2.caption(f"{oldal + 1}. oldal / {oldalak} · {len(oldal_azonositok)} levél ezen az oldalon")
        l3.button("Következő ▶", on_click=gmail_oldal_valtas, args=(1,), disabled=oldal >= oldalak - 1, width="stretch")

    if megnyitott:
        tartalom = gmail_level_tartalma(megnyitott)
        if tartalom:
            with st.expander(f"✉️ {tartalom['targy'] or '(nincs tárgy)'}", expanded=True):
                st.caption(f"Feladó: {tartalom['felado']} · {tartalom['datum']}")
                if tartalom["mellekletek"]:
                    st.caption("Mellékletek (nem kerülnek feldolgozásra): " + ", ".join(tartalom["mellekletek"]))
                st.code(tartalom["szoveg"] or "(nincs szöveges tartalom)", language=None, wrap_lines=True)

    st.divider()
    sheets_kesz = bool(sheets_konfig()) and index is not None
    if st.button(f"📤 Kiválasztott levelek exportálása ({len(kijelolt)})", type="primary",
                 disabled=not kijelolt or not sheets_kesz, key="gmail_export_gomb",
                 help="A kiválasztott levelekből a meglévő AI-modul kinyeri és ellenőrzi a fuvaradatokat, és a Google "
                      "Sheets-be menti őket. A már exportált levelek kimaradnak (duplikáció nélkül)."):
        gmail_koteg_export([i for i in idk if i in kijelolt] + sorted(kijelolt - set(idk)))
        st.rerun()  # a teljes oldal (a lenti táblázatlista is) frissül
    if not sheets_kesz:
        st.caption("Az exportáláshoz állítsa be (és engedélyezze) a Google Sheets-integrációt – lásd lent.")

    eredmeny = s_.get("gmail_export_eredmeny")
    if eredmeny:
        gmail_export_eredmeny_megjelenitese(eredmeny)


def gmail_export_eredmeny_megjelenitese(e: dict) -> None:
    uzenetek = []
    if e["sikeres"]:
        uzenetek.append(Uzenet("ok", f"Exportálva: {len(e['sikeres'])} levél, {e['sorok']} táblázatsor."))
    if e["duplikalt"]:
        uzenetek.append(Uzenet("info", f"{e['duplikalt']} levél már szerepelt a táblázatban – nem exportáltuk újra "
                                       "(AI-hívás sem történt)."))
    for fid, hiba in e["hibak"]:
        uzenetek.append(Uzenet("hiba", f"{fid}: {hiba} – a levél nem került a táblázatba, később újra exportálható."))
    uzenetek_megjelenitese(uzenetek)
    if e["sikeres"]:
        st.dataframe(pd.DataFrame([{"Fuvarazonosító": fid, "Állapot": allapot_, "Sorok": sorok_,
                                    "Hiányzó (üresen hagyott) / ellenőrzendő": reszlet,
                                    "Megjegyzés": "csak a technikai adat pótolva" if potolt else ""}
                                   for fid, allapot_, sorok_, potolt, reszlet in e["sikeres"]]),
                     hide_index=True, width="stretch")
    with st.expander("⏱️ Mérés – az exportálás lépései"):
        st.dataframe(pd.DataFrame(
            [{"Lépés": nev, "Idő (s)": round(mp, 2)} for nev, mp in e["meres"].items()]
            + [{"Lépés": "Google Sheets-hívások száma", "Idő (s)": e["sheets_hivas"]},
               {"Lépés": "AI-hívások száma", "Idő (s)": e["ai_hivas"]}]), hide_index=True, width="stretch")
        st.caption("A Gmail-letöltés és az AI-kinyerés ideje a párhuzamos szálak összesített ideje; az „összesen” a "
                   "valós eltelt idő.")

def sheets_felulet():
    """„Google Sheets – Beérkezett fuvarajánlat-kérések” szakasz. A számítási összefoglaló helyét adja vissza."""
    s_ = st.session_state
    st.markdown("##### Google Sheets – Beérkezett fuvarajánlat-kérések")
    uzenet = s_.pop(SHEETS_UZENET, None)
    if uzenet:
        st.markdown(uzenet_html(Uzenet(GMAIL_UZENET_SZINT.get(uzenet[0], "info"), uzenet[1])), unsafe_allow_html=True)
    konfig = sheets_konfig()
    if not konfig:
        st.markdown(uzenet_html(Uzenet(
            "info", "A Google Sheets-integráció nincs beállítva. A Streamlit Secretsben adja meg a [sheets] "
                    "spreadsheet_id és a [gcp_service_account] (szolgáltatásfiók-kulcs) értékét – lásd README.")),
            unsafe_allow_html=True)
        return None
    if not sheets_engedelyezett(konfig):
        st.caption("A táblázat megtekintéséhez és betöltéséhez csatlakoztasson egy engedélyezett Gmail-fiókot "
                   "(E-mail forrása → 📬 Gmail-fiókból).")
        return None

    c1, c2 = st.columns(2)
    c1.link_button("📄 Google Sheets megnyitása", konfig.url, width="stretch")
    c2.button("🔄 Táblázat frissítése", on_click=sheets_frissites, width="stretch")
    fuvarok: list[sx.FuvarSor] | None = s_.get("sheets_fuvarok")
    if fuvarok is None:
        st.caption("Kattintson a „Táblázat frissítése” gombra a mentett fuvarajánlat-kérések betöltéséhez.")
        return None
    if not fuvarok:
        st.info("A táblázatban még nincs fuvarajánlat-kérés. Exportáljon egy levelet a Gmail-listából.")
        return None

    st.caption("Válasszon ki egy sort a táblázatban – az adatai automatikusan betöltődnek a kalkulátorba.")
    st.dataframe(pd.DataFrame([{
        "Fuvarazonosító": f.fuvar_id or "(nincs)", "Állapot": f.allapot or "–",
        "Darab": f[0], "Hossz (cm)": f[1], "Szél. (cm)": f[2], "Mag. (cm)": f[3], "Egységtömeg (kg)": f[4],
        "Felrakó": f"{sx.irsz_szoveg(f[5])} {f[6]}".strip(), "Lerakó": f"{sx.irsz_szoveg(f[7])} {f[8]}".strip(),
        "Hiányzó / ellenőrzendő": "; ".join(x for x in (f.hianyzo, f.ellenorzendo) if x),
    } for f in fuvarok]).astype(str), hide_index=True, width="stretch", key="sheets_tabla",
        on_select=sheets_sor_valasztva, selection_mode="single-row")
    azonositok = [f.fuvar_id for f in fuvarok if f.fuvar_id]
    if azonositok:
        if s_.get("sheets_valasztott") not in azonositok:
            s_["sheets_valasztott"] = azonositok[0]
        v1, v2 = st.columns([3, 1], vertical_alignment="bottom")
        v1.selectbox("Fuvarajánlat-kérés", azonositok, key="sheets_valasztott")
        v2.button("⬇️ Betöltés a kalkulátorba", on_click=sheets_betoltes, type="primary", width="stretch")

    b = s_.get("sheets_betoltes")
    if not b:
        return None
    uzenetek = [Uzenet("ok", f"A(z) {b['fid']} adatai betöltve: "
                       + ("📦 Rakomány fül (darab, méretek, egységtömeg) és " if b["gid"] is not None else "")
                       + "💶 Fuvardíj fül (irányítószámok, települések).")]
    if b["hianyzo"]:
        uzenetek.append(Uzenet("hiba", "A rakomány nem tölthető be – " + "; ".join(b["hianyzo"])
                                       + ". Javítsa a táblázatban, vagy adja meg kézzel a 📦 Rakomány fülön."))
    if b.get("allapot") and b["allapot"] != sx.ALLAPOT_KESZ:
        uzenetek.append(Uzenet("figyelmeztetes", f"Állapot a táblázatban: {b['allapot']}"
                                                 + (f" – {b['megjegyzes']}" if b.get("megjegyzes") else "")))
    if b.get("ellenorzendo"):
        uzenetek.append(Uzenet("figyelmeztetes", f"Ellenőrzendő: {b['ellenorzendo']}"))
    uzenetek_megjelenitese(uzenetek)

    if not b.get("megerositve"):
        st.markdown("###### Megerősítés a számítás előtt")
        st.caption("A táblázatban nem szereplő adatokat a program nem feltételezi – adja meg őket.")
        m1, m2 = st.columns(2)
        if b["gid"] is not None:
            m1.selectbox("Halmozhatóság", [o for o, v in SZINT_OPCIOK.items() if v is not None], index=None,
                         key="sheets_halmozas", placeholder="Válasszon…")
            m2.radio("90°-kal elforgatható", ["igen", "nem"], index=None, key="sheets_forgathato", horizontal=True)
        for elotag, nev, oszlop in (("f", "Felrakó ország", m1), ("l", "Lerakó ország", m2)):
            d = b["orszag"][elotag]
            if d["kod"]:
                oszlop.caption(f"{nev}: {rt.orszag_cimke(d['kod'])} (az irányítószám alapján)")
            else:
                opciok = d["jeloltek"] or ORSZAG_KODOK
                if s_.get(f"sheets_{elotag}_orszag") not in opciok:
                    s_[f"sheets_{elotag}_orszag"] = d["ai"] if d["ai"] in opciok else None
                oszlop.selectbox(f"{nev} – nem egyértelmű, erősítse meg", opciok, key=f"sheets_{elotag}_orszag",
                                 format_func=rt.orszag_cimke, placeholder="Válasszon…",
                                 help="Az irányítószámból és a településből nem azonosítható egyértelműen. "
                                      "Az előválasztás (ha van) a levélből kinyert ország.")
        st.button("✅ Megerősítés és számítás", on_click=sheets_megerosites, type="primary")
    return st.container()


with tab_ai:
    st.markdown(AI_UTMUTATO)
    varatlan = st.session_state.pop(VARATLAN_HIBA, None)
    if varatlan:
        st.markdown(uzenet_html(Uzenet("hiba", varatlan)), unsafe_allow_html=True)

    kulcs_van = bool(ee.api_kulcs_elerheto())
    if not kulcs_van:
        st.markdown(uzenet_html(Uzenet(
            "info",
            "Nincs beállítva AI-kulcs (ANTHROPIC_API_KEY környezeti változó vagy Streamlit Secrets) – "
            "teszt üzemmódban csak a lenti mintalevelekkel próbálható ki a funkció.",
        )), unsafe_allow_html=True)

    forras_mod = st.radio("E-mail forrása", [BEMENET_KEZI, BEMENET_GMAIL], key="ai_bemenet_mod", horizontal=True)
    if forras_mod == BEMENET_GMAIL:
        gmail_felulet()
    else:
        m1, m2 = st.columns([3, 1], vertical_alignment="bottom")
        minta_cim = m1.selectbox("Minta levél betöltése", [""] + list(MINTAK), key="ai_minta_valasztott")
        if m2.button("Minta beillesztése", width="stretch") and minta_cim:
            st.session_state["ai_level_szoveg"] = MINTAK[minta_cim].szoveg

        st.text_area(
            "E-mail szövege", key="ai_level_szoveg", height=200,
            placeholder="Illessze be ide a fuvarigényt tartalmazó e-mail szövegét…",
        )

        if st.button("🔍 Fuvaradatok kinyerése", type="primary"):
            szoveg = st.session_state.get("ai_level_szoveg", "")
            try:
                with st.spinner("Fuvaradatok kinyerése folyamatban…"):
                    eredmeny = ee.fuvarigeny_kinyerese(szoveg)
                ai_eredmeny_betoltese(eredmeny)
            except ee.KinyerasiHiba as exc:
                st.session_state.pop("ai_eredmeny", None)
                st.error(str(exc))
            except Exception as exc:  # noqa: BLE001 – hibás adat ne döntse le az alkalmazást
                NAPLO.exception("Váratlan hiba a kézi kinyerésben")
                st.session_state.pop("ai_eredmeny", None)
                st.error(f"Váratlan hiba történt a feldolgozás közben ({type(exc).__name__}). Ellenőrizze a "
                         "levél szövegét, vagy adja meg az adatokat kézzel.")

    ai_eredmeny: ee.KinyerasEredmeny | None = st.session_state.get("ai_eredmeny")
    if ai_eredmeny:
        if ai_eredmeny.mod == "minta":
            st.markdown(uzenet_html(Uzenet(
                "info", f"Teszt üzemmód – rögzített mintaeredmény ({ai_eredmeny.forras}), nem élő AI-hívás.",
            )), unsafe_allow_html=True)
        else:
            st.markdown(uzenet_html(Uzenet("ok", f"AI-kinyerés kész ({ai_eredmeny.forras} modell).")),
                        unsafe_allow_html=True)

        adat = ai_eredmeny.adat
        st.markdown("##### Fuvarozási adatok")
        st.caption("Minden mező szerkeszthető; a jelvény az AI-kinyerés eredeti megbízhatóságát mutatja.")
        r1, r2 = st.columns(2)
        with r1:
            st.markdown(f'<div class="ai-mezo">Felrakási hely {bizonyossag_jelveny(adat.felrakas_hely.bizonyossag)}</div>', unsafe_allow_html=True)
            st.text_input("Felrakási hely", key="ai_f_hely", label_visibility="collapsed")
            o1, o2 = st.columns(2)
            o1.markdown(f'<div class="ai-mezo">Ország {bizonyossag_jelveny(adat.felrakas_orszagkod.bizonyossag)}</div>', unsafe_allow_html=True)
            o1.selectbox("Felrakási ország", [""] + ORSZAG_KODOK, key="ai_f_orszag", label_visibility="collapsed",
                         format_func=lambda kd: "–" if not kd else rt.orszag_cimke(kd))
            o2.markdown(f'<div class="ai-mezo">Irányítószám {bizonyossag_jelveny(adat.felrakas_irsz.bizonyossag)}</div>', unsafe_allow_html=True)
            o2.text_input("Felrakási irányítószám", key="ai_f_irsz", label_visibility="collapsed")
            st.markdown(f'<div class="ai-mezo">Felrakási cím {bizonyossag_jelveny(adat.felrakas_cim.bizonyossag)}</div>', unsafe_allow_html=True)
            st.text_input("Felrakási cím", key="ai_f_cim", label_visibility="collapsed")
            st.markdown(f'<div class="ai-mezo">Felrakási időpont {bizonyossag_jelveny(adat.felrakas_datum.bizonyossag)}</div>', unsafe_allow_html=True)
            st.text_input("Felrakási időpont", key="ai_f_datum", label_visibility="collapsed")
        with r2:
            st.markdown(f'<div class="ai-mezo">Lerakási hely {bizonyossag_jelveny(adat.lerakas_hely.bizonyossag)}</div>', unsafe_allow_html=True)
            st.text_input("Lerakási hely", key="ai_l_hely", label_visibility="collapsed")
            o3, o4 = st.columns(2)
            o3.markdown(f'<div class="ai-mezo">Ország {bizonyossag_jelveny(adat.lerakas_orszagkod.bizonyossag)}</div>', unsafe_allow_html=True)
            o3.selectbox("Lerakási ország", [""] + ORSZAG_KODOK, key="ai_l_orszag", label_visibility="collapsed",
                         format_func=lambda kd: "–" if not kd else rt.orszag_cimke(kd))
            o4.markdown(f'<div class="ai-mezo">Irányítószám {bizonyossag_jelveny(adat.lerakas_irsz.bizonyossag)}</div>', unsafe_allow_html=True)
            o4.text_input("Lerakási irányítószám", key="ai_l_irsz", label_visibility="collapsed")
            st.markdown(f'<div class="ai-mezo">Lerakási cím {bizonyossag_jelveny(adat.lerakas_cim.bizonyossag)}</div>', unsafe_allow_html=True)
            st.text_input("Lerakási cím", key="ai_l_cim", label_visibility="collapsed")
            st.markdown(f'<div class="ai-mezo">Lerakási időpont {bizonyossag_jelveny(adat.lerakas_datum.bizonyossag)}</div>', unsafe_allow_html=True)
            st.text_input("Lerakási időpont", key="ai_l_datum", label_visibility="collapsed")
        r3, r4 = st.columns(2)
        with r3:
            ai_mezo_cim("Rakomány megnevezése", adat.rakomany_megnevezese)
            st.text_input("Rakomány megnevezése", key="ai_arunev", label_visibility="collapsed")
        with r4:
            ai_mezo_cim("Járműigény", adat.jarmuigeny)
            st.text_input("Járműigény", key="ai_jarmu", label_visibility="collapsed")

        st.markdown("##### Ajánlatkérés és szolgáltatás")
        a1, a2 = st.columns(2)
        with a1:
            ai_mezo_cim("Megbízó", adat.megbizo_ceg)
            st.text_input("Megbízó", key="ai_megbizo", label_visibility="collapsed")
            ai_mezo_cim("Kapcsolattartó", adat.kapcsolattarto_nev)
            st.text_input("Kapcsolattartó", key="ai_kapcs_nev", label_visibility="collapsed")
            e1, e2 = st.columns(2)
            with e1:
                ai_mezo_cim("E-mail", adat.kapcsolattarto_email)
                st.text_input("Kapcsolattartó e-mail", key="ai_kapcs_email", label_visibility="collapsed")
            with e2:
                ai_mezo_cim("Telefon", adat.kapcsolattarto_telefon)
                st.text_input("Kapcsolattartó telefon", key="ai_kapcs_tel", label_visibility="collapsed")
        with a2:
            ai_mezo_cim("Hivatkozási szám", adat.hivatkozasi_szam)
            st.text_input("Hivatkozási szám", key="ai_hivatkozas", label_visibility="collapsed")
            ai_mezo_cim("Válaszadási határidő", adat.valaszadasi_hatarido)
            st.text_input("Válaszadási határidő", key="ai_hatarido", label_visibility="collapsed")
            s1, s2 = st.columns(2)
            with s1:
                ai_mezo_cim("Kért szolgáltatás", adat.szolgaltatas)
                st.selectbox("Kért szolgáltatás", list(AI_SZOLG), format_func=AI_SZOLG.get, key="ai_szolg",
                             label_visibility="collapsed")
            with s2:
                ai_mezo_cim("Pénznem", adat.penznem)
                st.selectbox("Pénznem", list(AI_PENZNEM), format_func=AI_PENZNEM.get, key="ai_penznem",
                             label_visibility="collapsed")
        b1, b2, b3 = st.columns(3)
        with b1:
            ai_mezo_cim("Pótkocsitípus", adat.potkocsi_tipus)
            st.selectbox("Pótkocsitípus", list(AI_POTKOCSI), format_func=AI_POTKOCSI.get, key="ai_potkocsi",
                         label_visibility="collapsed")
        with b2:
            ai_mezo_cim("Felrakóhelyek száma", adat.felrako_helyek_szama)
            st.number_input("Felrakóhelyek száma", min_value=1, max_value=20, step=1, key="ai_f_db",
                            label_visibility="collapsed")
        with b3:
            ai_mezo_cim("Lerakóhelyek száma", adat.lerako_helyek_szama)
            st.number_input("Lerakóhelyek száma", min_value=1, max_value=20, step=1, key="ai_l_db",
                            label_visibility="collapsed")
        k1, k2 = st.columns(2)
        with k1:
            st.markdown('<div class="ai-mezo">Különleges igények (pontosvesszővel elválasztva)</div>',
                        unsafe_allow_html=True)
            st.text_input("Különleges igények", key="ai_kulonleges", label_visibility="collapsed",
                          placeholder="pl. ADR; emelőhátfal")
        with k2:
            ai_mezo_cim("Ügyfél célára (csak tájékoztató)", adat.ugyfel_celar)
            st.text_input("Ügyfél célára", key="ai_celar", label_visibility="collapsed")

        st.markdown("##### Rakománytételek")
        st.caption("Sorrend: darabszám, hosszúság, szélesség, magasság, tömeg, halmozhatóság – mint a Rakomány fülön.")
        if not adat.tetelek:
            st.markdown(uzenet_html(Uzenet("hiba", "A levélből nem sikerült egyetlen rakománytételt sem kinyerni.")),
                        unsafe_allow_html=True)
        for i in st.session_state.get("ai_tetel_indexek", []):
            tetel = adat.tetelek[i]
            with st.container(border=True):
                st.markdown(f'<div class="ai-tetel-cim">{i + 1}. tétel</div>', unsafe_allow_html=True)
                n1, n2 = st.columns([3, 2])
                n1.text_input("Megnevezés", key=ai_t_kulcs(i, "nev"))
                with n2:
                    ai_mezo_cim("Raklaptípus", tetel.raklaptipus)
                    st.selectbox("Raklaptípus", list(AI_RAKLAP), format_func=AI_RAKLAP.get, key=ai_t_kulcs(i, "raklap"),
                                 label_visibility="collapsed")
                c = st.columns(2) + st.columns(2)
                for (mezo, cimke), oszlop in zip(AI_TETEL_MEZOK[:4], c):
                    with oszlop:
                        ai_mezo_cim(cimke, getattr(tetel, mezo))
                        if mezo == "darab":
                            st.number_input(cimke, key=ai_t_kulcs(i, mezo), min_value=1, step=1, label_visibility="collapsed")
                        else:
                            st.number_input(cimke, key=ai_t_kulcs(i, mezo), min_value=0.1, step=1.0, format="%.1f",
                                            label_visibility="collapsed")
                w1, w2 = st.columns(2)
                with w1:
                    ai_mezo_cim("Tömeg megadása", tetel.suly_megadas)
                    st.radio("Tömeg megadása", list(AI_SULY_MOD), format_func=AI_SULY_MOD.get,
                             key=ai_t_kulcs(i, "suly_mod"), horizontal=True, label_visibility="collapsed")
                with w2:
                    if st.session_state.get(ai_t_kulcs(i, "suly_mod")) == "ossz":
                        ai_mezo_cim("Teljes tömeg (kg)", tetel.ossz_suly_kg)
                        st.number_input("Teljes tömeg (kg)", key=ai_t_kulcs(i, "ossz_suly"), min_value=0.1, step=10.0,
                                        format="%.1f", label_visibility="collapsed")
                        db = st.session_state.get(ai_t_kulcs(i, "darab"))
                        ossz_suly = st.session_state.get(ai_t_kulcs(i, "ossz_suly"))
                        if db and ossz_suly:
                            st.caption(f"Egységenként: {szam(float(ossz_suly) / int(db), 1)} kg")
                    else:
                        ai_mezo_cim("Tömeg/db (kg)", tetel.suly_kg)
                        st.number_input("Tömeg/db (kg)", key=ai_t_kulcs(i, "suly_kg"), min_value=0.1, step=1.0,
                                        format="%.1f", label_visibility="collapsed")
                h1, h2, h3 = st.columns(3)
                with h1:
                    ai_mezo_cim("Halmozhatóság", tetel.halmozhato)
                    st.checkbox("Halmozható", key=ai_t_kulcs(i, "halmozhato"), on_change=ai_halmozas_megadva, args=(i,))
                with h2:
                    if st.session_state.get(ai_t_kulcs(i, "halmozhato")):
                        st.number_input("Max. egymásra rakható egység", key=ai_t_kulcs(i, "szint"), min_value=2,
                                        max_value=20, step=1)
                    else:
                        st.session_state[ai_t_kulcs(i, "szint")] = 1
                with h3:
                    ai_mezo_cim("90°-kal forgatható", tetel.forgathato)
                    st.selectbox("Forgatható", list(AI_FORGATHATO), format_func=AI_FORGATHATO.get,
                                 key=ai_t_kulcs(i, "forgathato"), label_visibility="collapsed")

        hianyzik, bizonytalan = hianyzo_es_bizonytalan_mezok(adat)
        uzenetek = [Uzenet("hiba", f"Hibás adat – {h}. A mező üresen maradt, adja meg kézzel.")
                    for h in st.session_state.get("ai_adathibak") or []]
        uzenetek += [Uzenet("hiba", f"Hiányzó adat: {h}") for h in hianyzik]
        uzenetek += [Uzenet("figyelmeztetes", f"Bizonytalan adat: {b}") for b in bizonytalan]
        uzenetek += [Uzenet("info", m) for m in adat.altalanos_megjegyzesek]
        uzenetek_megjelenitese(uzenetek)

        st.markdown("##### Kitöltési terv")
        st.caption("Átadás előtt: melyik adat melyik fül melyik mezőjébe kerül. A díjparamétereket (€/km, "
                   "LTL-szorzó, profit, pótdíjak, árfolyam) az átadás soha nem módosítja.")
        st.radio("Átadás módja", [em.ATADAS_CSERE, em.ATADAS_HOZZAADAS], key="ai_atadas_mod", horizontal=True)
        kitoltesi_terv = ai_kitoltesi_terv()
        st.dataframe(pd.DataFrame([{
            "Mező": m.felirat, "Fül": m.ful, "Jelenlegi érték": m.megjelenites[0], "Új érték": m.megjelenites[1],
            "Állapot": m.allapot, "Megjegyzés": m.megjegyzes,
        } for m in kitoltesi_terv.mezok]), hide_index=True, width="stretch")
        uzenetek_megjelenitese(kitoltesi_terv.figyelmeztetesek)
        if kitoltesi_terv.megerosites_kell:
            st.checkbox(f"Felülírhatók a kézzel módosított mezők ({len(kitoltesi_terv.megerosites_kell)} db)",
                        key="ai_felulir")

        g1, g2 = st.columns(2)
        g1.button("➕ Átadás a FuvarDíj kalkulátornak", on_click=hibaturo(atad_a_kalkulatornak), width="stretch")
        g2.button("⚡ Átadás + számítás + ajánlat", on_click=szamitas_es_ajanlat, type="primary", width="stretch",
                  help="Kitölti a Rakomány és a Fuvardíj fület, párhuzamosan kiszámolja a rakományt és a "
                       "távolságot, majd a díjat, és előkészíti a fuvarajánlatot.")
        akadalyok = st.session_state.get("ai_folyamat_akadaly")
        if akadalyok:
            uzenetek_megjelenitese(
                [Uzenet("figyelmeztetes", "Az automatikus kitöltés és számítás nem indult el – a hiányzó vagy "
                                          "bizonytalan adatokat a program nem helyettesíti. Egészítse ki vagy "
                                          "erősítse meg őket fent, majd kattintson az „Átadás + számítás + "
                                          "ajánlat” gombra.")]
                + [Uzenet("hiba", a) for a in akadalyok])
        ai_osszegzo_hely = st.container()

    st.divider()
    sheets_osszegzo_hely = sheets_felulet()

# ---------------------------------------------------------------------------
# Rakomány fül – bemenet
# ---------------------------------------------------------------------------


def csoport_urlap(gid: int, sorszam: int) -> tuple[RakomanyCsoport | None, st.delta_generator.DeltaGenerator]:
    with st.container(border=True):
        fej, torles = st.columns([4, 1], vertical_alignment="center")
        fej.markdown(f"##### {sorszam}. rakománycsoport")
        torles.button("🗑️ Törlés", key=k("torol", gid), on_click=csoport_torol, args=(gid,), width="stretch")

        c1, c2 = st.columns(2)
        c1.text_input("Megnevezés", key=k("nev", gid), max_chars=60)
        c2.radio("Megadás módja", MODOK, key=k("mod", gid), horizontal=True, on_change=mod_valtozott, args=(gid,))

        szabvany = None
        if ss[k("mod", gid)] == MOD_SZABVANYOS:
            st.selectbox(
                "Raklaptípus", list(RAKLAP_TIPUSOK), key=k("tipus", gid), on_change=tipus_valtozott, args=(gid,),
                help="A hosszúság és szélesség automatikusan kitöltődik; a tényleges rakományméret "
                "(pl. túllógás) módosítható.",
            )
            szabvany = RAKLAP_TIPUSOK.get(ss[k("tipus", gid)])

        # Sorrend: darabszám, hosszúság, szélesség, magasság, tömeg, halmozhatóság.
        m0, m1 = st.columns(2)
        m2, m3 = st.columns(2)
        m0.number_input("Darabszám", min_value=1, max_value=10000, step=1, key=k("darab", gid))
        m1.number_input("Hosszúság (cm)", min_value=1.0, max_value=2000.0, step=1.0, format="%.0f", key=k("hossz", gid))
        m2.number_input("Szélesség (cm)", min_value=1.0, max_value=500.0, step=1.0, format="%.0f", key=k("szel", gid))
        m3.number_input("Magasság (cm)", min_value=1.0, max_value=500.0, step=1.0, format="%.0f", key=k("mag", gid),
                        help="Egy rakományegység teljes magassága (raklappal együtt).")

        darab = int(ss[k("darab", gid)])
        d1, d2 = st.columns(2)
        d1.radio("Tömeg megadása", [SULY_EGYSEG, SULY_OSSZES], key=k("suly_mod", gid), horizontal=True)
        if ss[k("suly_mod", gid)] == SULY_EGYSEG:
            d2.number_input("Egy egység tömege (kg)", min_value=0.1, max_value=50000.0, step=10.0, format="%.1f",
                            key=k("suly", gid))
            suly = float(ss[k("suly", gid)])
            d2.caption(f"Össztömeg: {szam(suly * darab, 0)} kg")
        else:
            d2.number_input("A csoport teljes tömege (kg)", min_value=0.1, max_value=500000.0, step=50.0,
                            format="%.1f", key=k("ossz_suly", gid))
            suly = float(ss[k("ossz_suly", gid)]) / darab
            d2.caption(f"Egységenként: {szam(suly, 1)} kg")

        h1, h2 = st.columns(2)
        h1.selectbox("Halmozhatóság", list(SZINT_OPCIOK), key=k("szint_opcio", gid))
        szint = SZINT_OPCIOK[ss[k("szint_opcio", gid)]]
        if szint is None:
            h1.number_input("Maximális szintszám", min_value=1, max_value=20, step=1, key=k("szint_egyedi", gid))
            szint = int(ss[k("szint_egyedi", gid)])
        h2.checkbox("90°-kal elforgatható (alapterületen)", key=k("forgathato", gid))
        raterheles = None
        if szint > 1:
            h2.checkbox("Halomban eltérő tájolás megengedett", key=k("valtakozo", gid),
                        help="Felváltva 90°-kal forgatott egységek a halomban. A program kiértékeli, "
                        "de nem tekinti automatikusan biztonságosnak.")
            h2.checkbox("Alsó egység felső terhelhetősége ismert", key=k("raterheles_ismert", gid))
            if ss[k("raterheles_ismert", gid)]:
                h2.number_input("Megengedett felső terhelés (kg)", min_value=0.0, max_value=100000.0, step=50.0,
                                format="%.0f", key=k("raterheles", gid))
                raterheles = float(ss[k("raterheles", gid)])

        cs = csoport_allapotbol(gid, sorszam)
        hibak = validal_csoport(cs)
        for h in hibak:
            st.error(h)
        if szabvany and cs.tulnyulas_cm > 0:
            st.markdown(uzenet_html(Uzenet(
                "info", f"A rakomány legfeljebb {cs.tulnyulas_cm:g} cm-rel túlnyúlik a raklapon – "
                "az elhelyezés a megadott tényleges méretekkel készül.")), unsafe_allow_html=True)
        eredmeny_hely = st.container()
    return (None if hibak else cs), eredmeny_hely


terv: RakodasiTerv | None = None
terv_hiba: str | None = None
hibas_csoportok = 0

with tab_rakomany:
    p1, p2 = st.columns([3, 1], vertical_alignment="bottom")
    p1.selectbox("Példa betöltése (a jelenlegi csoportokat lecseréli)", list(PELDAK), key="pelda")
    p2.button("Betöltés", on_click=pelda_betoltese, width="stretch")

    bal, jobb = st.columns([1.1, 1], gap="large")
    with bal:
        st.markdown('<div class="panel-cim">Bemenet – rakománycsoportok</div>', unsafe_allow_html=True)
        csoportok: list[RakomanyCsoport] = []
        helyek = []
        for sorszam, gid in enumerate(list(ss.csoport_idk), start=1):
            cs, hely = csoport_urlap(gid, sorszam)
            if cs is None:
                hibas_csoportok += 1
                continue
            csoportok.append(cs)
            helyek.append(hely)
        if not ss.csoport_idk:
            st.info("Nincs rakománycsoport. Adjon hozzá legalább egyet a számításhoz.")
        st.button("➕ Új rakománycsoport hozzáadása", on_click=csoport_hozzaad, type="primary", width="stretch")

    if csoportok:
        try:
            terv = tervez(csoportok, pk, cfg, float(ss.idokorlat), pakolo=pakolo)
        except ValueError as exc:
            terv_hiba = str(exc)

    if terv:
        for hely, c in zip(helyek, terv.csoportok):
            h = c.halmozas
            with hely:
                st.markdown(
                    f'<div class="mini">📐 <b>{h.helyek}</b> alapterületi hely · elméleti <b>{szam(c.elmeleti_ldm)}</b> LDM '
                    f"(halmozás nélkül {szam(c.elmeleti_ldm_nelkul)}) · {szam(c.csoport.ossz_suly_kg, 0)} kg · "
                    f"{h.alkalmazott_szint} szint, halommagasság {szam(h.halom_magassag_cm, 0)} cm · "
                    f"halmozás: <b>{h.statusz}</b></div>",
                    unsafe_allow_html=True,
                )
                uzenetek_megjelenitese(c.uzenetek)

    with jobb:
        st.markdown('<div class="panel-cim">Eredmények</div>', unsafe_allow_html=True)
        if terv_hiba:
            st.error(terv_hiba)
        elif not terv:
            st.info("Adjon meg legalább egy érvényes rakománycsoportot.")
        else:
            p, el = terv.pakolas, terv.elszamolas
            if hibas_csoportok:
                st.markdown(uzenet_html(Uzenet(
                    "hiba", f"{hibas_csoportok} rakománycsoport hibás adatok miatt kimaradt.")), unsafe_allow_html=True)
            jelveny = (
                '<span class="jelveny zold">bizonyított optimum</span>' if p.bizonyitott
                else '<span class="jelveny narancs">közelítő megoldás</span>'
            )
            st.markdown(
                '<div class="kartya-racs">'
                + kartya("1 · Elméleti LDM", szam(terv.elmeleti_ldm), f"területalapú alsó becslés · halmozás nélkül {szam(terv.elmeleti_ldm_nelkul)}")
                + kartya("2 · Fizikai LDM", szam(el.fizikai_ldm), f"rakodási hossz {szam(p.hasznalt_hossz_cm, 0)} cm · {jelveny}",
                         "narancs" if not p.belefer else "sotet")
                + kartya("3 · Tömegalapú LDM", szam(el.tomegalapu_ldm), f"{szam(terv.ossz_suly_kg, 0)} kg ÷ {szam(el.kg_per_ldm, 0)} kg/LDM")
                + kartya("4 · Elszámolási LDM", szam(el.elszamolasi_ldm),
                         f"{'tömeg' if el.meghatarozo == 'tömeg' else 'fizikai'} alapján · ≈ {szam(el.tomegegyenertek_kg, 0)} kg", "zold")
                + kartya("5 · Rakodótér kihasználtsága", f"{szam(p.sav_kihasznaltsag_pct, 1)} %",
                         f"a felhasznált sávon belül · pótkocsi hossza: {szam(terv.hossz_kihasznaltsag_pct, 1)} %")
                + kartya("6 · Szabad rakodóterület", f"{szam(p.sav_szabad_terulet_cm2 / 10000)} m²",
                         f"a sávon belül · a sávon túl: {szam(p.maradek_rakter_cm2 / 10000)} m²")
                + "</div>",
                unsafe_allow_html=True,
            )
            st.markdown("**8 · Figyelmeztetések és ellenőrzések**")
            osszes = list(terv.uzenetek)
            for c in terv.csoportok:
                osszes += [Uzenet(u.szint, f"{c.csoport.nev}: {u.szoveg}") for u in c.uzenetek if u.szint != "info"]
            if terv.berakhato and not any(u.szint in ("hiba", "figyelmeztetes") for u in osszes):
                osszes.insert(0, Uzenet("ok", "A megadott méretek, tömeg és halmozás alapján a rakomány a tervezett "
                                              "elrendezésben elhelyezhető."))
            uzenetek_megjelenitese(osszes)

    # Rakodási terv – teljes szélességben
    if terv and terv.pakolas.elhelyezesek:
        p = terv.pakolas
        st.markdown("#### 7 · Rakodási terv (felülnézet, méretarányos)")
        st.caption(
            f"Módszer: {p.modszer} · futásidő {szam(p.futasido_s, 2)} s · alsó korlát {szam(p.also_korlat_cm, 0)} cm. "
            "x: távolság a homlokfaltól, y: a bal oldalfaltól. Zöld szaggatott keret: felhasznált rakodósáv; "
            "narancs sraffozás: szabad terület a sávon belül; „×2”: egymásra helyezett egységek."
        )
        st.markdown(f'<div class="abra-keret">{rakodasi_svg(p, pk, terv.halmok, azonosito="teljes")}</div>',
                    unsafe_allow_html=True)
        st.markdown(
            '<div class="jelmagyarazat">'
            + "".join(f'<span><i style="background:{szin(c.index)}"></i>{html.escape(c.csoport.nev)}</span>'
                      for c in terv.csoportok if c.berakhato)
            + '<span><i style="background:#FFE0B2;border:1px solid #F57C00"></i>szabad terület</span></div>',
            unsafe_allow_html=True,
        )
        st.markdown("#### Rakodási terv három dimenzióban")
        nezet_3d = st.radio("3D nézet", ["Teljes rakodótér", "Csak a felhasznált sáv"], horizontal=True,
                            key="nezet_3d", label_visibility="collapsed")
        st.caption("Forgatás: húzás egérrel/ujjal · nagyítás: görgő/csippentés · egy egységre mutatva "
                   "látszik a helye és a szintje. Az egységek közötti 1 cm-es rés csak a jobb láthatóságot szolgálja.")
        st.plotly_chart(rakodasi_3d_abra(terv, csak_sav=nezet_3d == "Csak a felhasznált sáv"),
                        width="stretch", theme=None, key="abra_3d")
        geo_hibak = ellenoriz_elhelyezest(p.elhelyezesek, max(p.hasznalt_hossz_cm, 0.0), pk.rakter_szelesseg_cm)
        uzenetek_megjelenitese(
            [Uzenet("hiba", h) for h in geo_hibak] if geo_hibak
            else [Uzenet("ok", f"Geometriai ellenőrzés: {len(p.elhelyezesek)} alapterületi hely, nincs átfedés, "
                               f"minden egység a {szam(pk.rakter_szelesseg_cm, 0)} cm széles rakodótéren belül.")]
        )
        t1, t2 = st.columns([1.4, 1])
        with t1:
            st.markdown("**Elhelyezési koordináták (cm)**")
            st.dataframe(pd.DataFrame(elhelyezes_sorok(terv)), hide_index=True, width="stretch", height=260)
        with t2:
            st.markdown("**Szabad területek a felhasznált sávon belül**")
            if p.szabad_teruletek:
                st.dataframe(pd.DataFrame([
                    {"x (cm)": s.x_cm, "y (cm)": s.y_cm, "Hossz (cm)": s.hossz_cm, "Szélesség (cm)": s.szelesseg_cm,
                     "Terület (m²)": round(s.terulet_cm2 / 10000, 3)} for s in p.szabad_teruletek
                ]), hide_index=True, width="stretch", height=260)
            else:
                st.caption("A felhasznált sáv teljesen ki van töltve.")
            st.caption("A szabad területek nem feltétlenül alkalmasak más rakomány fogadására "
                       "(alak, hozzáférhetőség, rögzítés).")

# ---------------------------------------------------------------------------
# Visszaigazolás fül – tervezett / visszaigazolt / tényleges LDM
# ---------------------------------------------------------------------------

kovetes: LdmKovetes | None = None

with tab_visszaig:
    if not terv:
        st.info("Előbb adja meg a rakományt a **Rakomány** fülön.")
    else:
        st.markdown(
            "A tervezett LDM **nem garantált**: a fuvarozó írásos visszaigazolása és a rakodás utáni "
            "visszajelzés külön adatként szerepel."
        )
        f1, f2 = st.columns(2)
        fejlec = TervFejlec(
            hivatkozas=f1.text_input("Hivatkozás / ajánlatszám", key="hivatkozas"),
            viszonylat=f2.text_input("Viszonylat (felrakás – lerakás)", key="viszonylat"),
            fuvarozo=f1.text_input("Fuvarozó", key="fuvarozo"),
            keszitette=f2.text_input("Készítette", key="keszitette"),
        )

        st.markdown("##### B · Fuvarozói visszaigazolás")
        v1, v2, v3 = st.columns(3)
        allapot = v1.selectbox("Visszaigazolás állapota", ALLAPOTOK, key="allapot")
        visszaig_ldm = None
        datum = None
        if allapot in VISSZAIGAZOLT_ALLAPOTOK:
            ss.setdefault("visszaig_ldm", round(terv.fizikai_ldm, 2))
            visszaig_ldm = v2.number_input("Visszaigazolt LDM", min_value=0.0, max_value=100.0, step=0.1,
                                           format="%.2f", key="visszaig_ldm")
            datum = v3.date_input("Visszaigazolás dátuma", value=date.today(), key="visszaig_datum",
                                  format="YYYY.MM.DD")
        hivatkozas = st.text_input("Visszaigazolás hivatkozása (e-mail tárgya, dokumentumszám)", key="visszaig_hiv")

        st.markdown("##### C · Tényleges rakodás")
        tenyleges = None
        if st.checkbox("A rakodás megtörtént, van visszajelzés", key="rakodas_kesz"):
            ss.setdefault("tenyleges_ldm", round(terv.fizikai_ldm, 2))
            r1, r2 = st.columns([1, 2])
            tenyleges = r1.number_input("Tényleges rakodási LDM", min_value=0.0, max_value=100.0, step=0.1,
                                        format="%.2f", key="tenyleges_ldm")
            r2.text_area("Eltérés indoka (ha ismert)", key="elteres_indoka", height=80)

        kovetes = LdmKovetes(
            tervezett_fizikai_ldm=terv.fizikai_ldm,
            tervezett_elszamolasi_ldm=terv.elszamolas.elszamolasi_ldm,
            allapot=allapot,
            visszaigazolt_ldm=visszaig_ldm,
            visszaigazolas_datuma=datum,
            visszaigazolas_hivatkozas=hivatkozas,
            tenyleges_ldm=tenyleges,
            elteres_indoka=ss.get("elteres_indoka", "") if tenyleges is not None else "",
        )
        ve = kovetes.visszaigazolt_elteres
        te = kovetes.tenyleges_elteres
        st.markdown(
            '<div class="kartya-racs">'
            + kartya("A · Tervezett fizikai LDM", szam(terv.fizikai_ldm),
                     f"elszámolási: {szam(terv.elszamolas.elszamolasi_ldm)} · kalkulátor")
            + kartya("B · Visszaigazolt LDM", szam(visszaig_ldm) if visszaig_ldm is not None else "–",
                     allapot + (f" · eltérés {ve:+.2f}".replace(".", ",") if ve is not None else ""),
                     "zold" if kovetes.visszaigazolt else "narancs")
            + kartya("C · Tényleges rakodási LDM", szam(tenyleges) if tenyleges is not None else "–",
                     f"eltérés {te:+.2f}".replace(".", ",") if te is not None else "rakodás után rögzítendő")
            + kartya("Díjszámítás alapja", szam(kovetes.elszamolasi_alap[0]), kovetes.elszamolasi_alap[1], "sotet")
            + "</div>",
            unsafe_allow_html=True,
        )
        uzenetek_megjelenitese(elemzes(kovetes))

        with st.expander("Alkalmazott feltételezések", expanded=False):
            st.markdown("\n".join(f"- {f}" for f in terv.feltetelezesek))

        st.markdown("##### Rakodási terv a fuvarozónak")
        st.caption("A HTML-fájl böngészőben megnyitható, nyomtatható vagy PDF-be menthető, és tartalmazza "
                   "a fuvarozói visszaigazolás mezőit.")
        idobelyeg = datetime.now().strftime("%Y%m%d_%H%M")
        x1, x2 = st.columns(2)
        x1.download_button(
            "⬇️ Rakodási terv (HTML, nyomtatható)", rakodasi_terv_html(terv, fejlec).encode("utf-8"),
            file_name=f"rakodasi_terv_{idobelyeg}.html", mime="text/html", width="stretch", type="primary",
        )
        x2.download_button(
            "⬇️ Elhelyezési koordináták (CSV)",
            pd.DataFrame(elhelyezes_sorok(terv)).to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
            file_name=f"rakodasi_koordinatak_{idobelyeg}.csv", mime="text/csv", width="stretch",
        )

# ---------------------------------------------------------------------------
# Fuvardíj fül
# ---------------------------------------------------------------------------

dij: DijEredmeny | None = None
km_eredmeny: fp.KmDijEredmeny | None = None


def viszonylat_cim(elotag: str) -> str:
    return tav.cim_szoveg(ss[f"fd_{elotag}_orszag"], ss.get(f"fd_{elotag}_irsz", ""), ss.get(f"fd_{elotag}_telepules", ""))


with tab_dij:
    st.markdown(
        uzenet_html(Uzenet(
            "info",
            "A díjszámítás becslés. A km-alapú díj a Finian-díjtáblákon alapul (FTL €/km, LTL-szorzó); "
            "az eredményt a fuvarozói ajánlattal mindig vesse össze.",
        )),
        unsafe_allow_html=True,
    )

    d1, d2 = st.columns([2, 1])
    dijalap = d1.radio("Díjszámítás alapja", [DIJALAP_KM, DIJALAP_LDM], key="fd_dijalap", horizontal=True)
    penznem = d2.radio("Pénznem", ["EUR", "HUF"], horizontal=True, key="penznem")
    egyseg = "€" if penznem == "EUR" else "Ft"
    km_mod = dijalap == DIJALAP_KM
    arfolyam = 1.0
    if km_mod and penznem == "HUF":
        arfolyam = st.number_input(
            "Árfolyam (Ft/€)", min_value=1.0, max_value=2000.0, step=1.0, format="%.2f", key="arfolyam",
            help="A díjtáblák euróban vannak; a km-alapú alapdíjat ezzel az árfolyammal váltja forintra.",
        )

    # --- LDM-alap (LDM-alapú díjnál és az LTL-szorzóhoz) -------------------------------
    l1, l2 = st.columns([2, 1])
    ldm_alap = l1.radio(
        "LDM-alap" + (" (az LTL-szorzóhoz)" if km_mod else ""),
        [LDM_ALAP_ELSZAMOLASI, LDM_ALAP_VISSZAIGAZOLT, LDM_ALAP_FIZIKAI, LDM_ALAP_ELMELETI, LDM_ALAP_KEZI],
        key="ldm_alap",
        help="Elszámolási LDM = MAX(fizikai LDM, össztömeg ÷ index) – Daniel szabálya szerint mindig a nagyobb "
        "paraméter számít. A rakodás után megadott tényleges LDM nem módosítja automatikusan a díjat.",
    )
    if ldm_alap == LDM_ALAP_KEZI:
        dij_ldm = l2.number_input(
            "Rakomány teljes LDM-értéke", min_value=0.0, max_value=100.0, step=0.1,
            value=round(terv.elszamolas.elszamolasi_ldm, 2) if terv else 0.0, format="%.2f", key="kezi_ldm",
        )
    else:
        if not terv:
            dij_ldm = 0.0
        elif ldm_alap == LDM_ALAP_VISSZAIGAZOLT:
            if kovetes and kovetes.visszaigazolt:
                dij_ldm = kovetes.visszaigazolt_ldm
            else:
                dij_ldm = terv.elszamolas.elszamolasi_ldm
                st.markdown(uzenet_html(Uzenet(
                    "figyelmeztetes", "Nincs fuvarozói visszaigazolás – a számítás a tervezett elszámolási "
                    "LDM-mel készül.")), unsafe_allow_html=True)
        elif ldm_alap == LDM_ALAP_FIZIKAI:
            dij_ldm = terv.fizikai_ldm
        elif ldm_alap == LDM_ALAP_ELMELETI:
            dij_ldm = terv.elmeleti_ldm
        else:
            dij_ldm = terv.elszamolas.elszamolasi_ldm
        l2.metric("Számítási alap", f"{szam(dij_ldm)} LDM")

    kulso_alapdij: float | None = None
    km_hiba: str | None = None
    dij_per_ldm = 0.0

    if km_mod:
        # --- Viszonylat -------------------------------------------------------------------
        st.markdown("###### Viszonylat")
        oszlopok = st.columns(2)
        for oszlop, elotag, cim in ((oszlopok[0], "f", "Felrakó"), (oszlopok[1], "l", "Lerakó")):
            with oszlop:
                st.selectbox(f"{cim} ország", ORSZAG_KODOK, key=f"fd_{elotag}_orszag",
                             format_func=rt.orszag_cimke, on_change=orszag_valtozott, args=(elotag,))
                i1, i2 = st.columns([2, 3])
                i1.text_input(f"{cim} irányítószám", key=f"fd_{elotag}_irsz", placeholder="pl. 8000",
                              on_change=irsz_valtozott, args=(elotag,),
                              help="Enter vagy kattintás után az ország és a település automatikusan "
                              "kitöltődik (az országhoz Google-kulcs kell). Az ország előre is megadható, "
                              "pl. AT-1230. Mindkét mező kézzel átírható.")
                i2.text_input(f"{cim} település", key=f"fd_{elotag}_telepules", placeholder="pl. Székesfehérvár")
                opciok = ss.get(f"fd_{elotag}_telep_opciok")
                if opciok:
                    st.markdown(uzenet_html(Uzenet(
                        "figyelmeztetes", f"Az irányítószám többértelmű ({len(opciok)} találat) – válassza ki "
                        "a megfelelő országot és települést.")), unsafe_allow_html=True)
                    st.selectbox(
                        "Találat kiválasztása", list(range(len(opciok))), index=None,
                        placeholder="Válasszon…", format_func=lambda i, o=opciok: f"{o[i][1]} ({o[i][0]}) – {o[i][2]}, {o[i][3]}",
                        key=f"fd_{elotag}_telep_valaszto", on_change=telepules_valasztva, args=(elotag,),
                    )
                if ss.get(f"fd_{elotag}_felismeres"):
                    st.caption(ss[f"fd_{elotag}_felismeres"])
                if ss.get(f"fd_{elotag}_telep_info"):
                    st.caption(ss[f"fd_{elotag}_telep_info"])

        v = rt.viszonylat(ss.fd_f_orszag, ss.fd_l_orszag)
        javaslat = rt.javasolt_eur_per_km(v)
        if v.tiltott:
            km_hiba = "BY és RU irányba a jelenlegi szankciók miatt nem biztosítunk szállítási szolgáltatást."
            st.markdown(uzenet_html(Uzenet("hiba", km_hiba)), unsafe_allow_html=True)
        elif v.egyedi:
            st.markdown(uzenet_html(Uzenet(
                "figyelmeztetes", "Egyedi díjas ország – ajánlat csak az alvállalkozói díj bekérése után adható. "
                "Adja meg lent a kapott alvállalkozói díjat; a profit arra számolódik.")), unsafe_allow_html=True)
        elif javaslat is None:
            st.markdown(uzenet_html(Uzenet(
                "figyelmeztetes", f"Erre a viszonylatra ({v.irany}) nincs táblás €/km javaslat – adja meg kézzel "
                "a km-díjat. LTL-hez válasszon szorzócsoportot.")), unsafe_allow_html=True)

        honnan, hova = viszonylat_cim("f"), viszonylat_cim("l")
        # Az útvonal megjelenítése független az ország díjszabási besorolásától.
        # --- Távolság ---------------------------------------------------------------
        st.markdown("###### Távolság")
        g_kulcs = tav.google_kulcs()
        t1, t2 = st.columns([1, 2], vertical_alignment="bottom")
        t1.number_input("Távolság (km)", min_value=0.0, max_value=10000.0, step=1.0, format="%.0f",
                        key="fd_km", help="A Google Maps lekérdezés kitölti; kézzel is átírható.")
        if g_kulcs:
            t2.button("📍 Távolság lekérése (Google Maps)", width="stretch", on_click=km_lekerese,
                      args=(honnan, hova, g_kulcs))
            if ss.get("fd_km_hiba"):
                st.error(ss.fd_km_hiba)
        else:
            t2.markdown(
                f'<div class="mini">Nincs Google Maps API-kulcs (GOOGLE_MAPS_API_KEY) – adja meg a km-t '
                f'kézzel. <a href="{html.escape(tav.utvonal_link(honnan, hova))}" target="_blank">'
                f'Útvonal megnyitása a Google Maps-ben ↗</a></div>', unsafe_allow_html=True)
        if ss.get("fd_km_forras"):
            st.caption(ss.fd_km_forras)
        # A térkép külön, webhelyre korlátozott kulcsot használ.
        # A szerveroldali Routes API kulcsot soha ne adjuk át a böngészőnek.
        embed_kulcs = terkep_embed_kulcs()
        if embed_kulcs and (ss.get("fd_f_irsz") or ss.get("fd_f_telepules")) and (ss.get("fd_l_irsz") or ss.get("fd_l_telepules")):
            components.iframe(tav.beagyazott_terkep_url(honnan, hova, embed_kulcs), height=380)
        elif not embed_kulcs:
            st.caption("A beágyazott térképhez állítsa be a GOOGLE_MAPS_EMBED_API_KEY kulcsot a Streamlit Secretsben.")

        if not v.tiltott:
            if v.egyedi:
                kulso_alapdij = st.number_input(
                    "Alvállalkozói díj (€)", min_value=0.0, step=10.0, format="%.2f", key="fd_alvallalkozo",
                ) * arfolyam
                if kulso_alapdij <= 0:
                    km_hiba = "Adja meg az alvállalkozói díjat."
            else:
                # --- Díjparaméterek ---------------------------------------------------------
                st.markdown("###### FTL / LTL díj")
                k1, k2, k3 = st.columns(3)
                k1.number_input(
                    "Km-díj (€/km)", min_value=0.0, max_value=20.0, step=0.05, format="%.2f", key="fd_eur_per_km",
                    help="Az ország és az irány szerinti javaslat betöltődik; szükség esetén átírható.",
                )
                if javaslat is not None:
                    k1.caption(f"Javaslat: {v.partner} {v.irany} – {szam(javaslat)} €/km")
                szolg = k2.radio("Szolgáltatás", list(SZOLG_CIMKE), key="fd_szolg", format_func=SZOLG_CIMKE.get)
                csoport_valasztas = k3.selectbox(
                    "LTL-szorzócsoport", [-1, 0, 1, 2, 3], key="fd_csoport",
                    format_func=lambda c: "Automatikus (ország szerint)" if c < 0 else rt.LTL_CSOPORT_CIMKE[c],
                )
                if ss.fd_km <= 0:
                    km_hiba = "Adja meg a távolságot (km), vagy kérje le a Google Maps-ből."
                else:
                    try:
                        km_eredmeny = fp.szamol_km_dij(
                            ss.fd_f_orszag, ss.fd_l_orszag, km=float(ss.fd_km), eur_per_km=float(ss.fd_eur_per_km),
                            ldm=float(dij_ldm) if dij_ldm else None, szolgaltatas=szolg,
                            csoport_felulir=None if csoport_valasztas < 0 else csoport_valasztas,
                        )
                        kulso_alapdij = km_eredmeny.alapdij * arfolyam
                    except fp.KmDijHiba as exc:
                        km_hiba = str(exc)
                if km_hiba:
                    st.markdown(uzenet_html(Uzenet("figyelmeztetes", km_hiba)), unsafe_allow_html=True)
                if km_eredmeny:
                    e = km_eredmeny
                    ltl_al = "komplett rakomány" if e.szorzo is None else (
                        f"{szam(e.dijszamitasi_ldm, 1)} ldm · {rt.LTL_CSOPORT_CIMKE[e.csoport]}")
                    st.markdown(
                        '<div class="kartya-racs">'
                        + kartya("Számítási távolság", f"{e.km_kerekitett} km", f"tényleges: {szam(e.km, 0)} km · felfelé 100-ra")
                        + kartya("FTL-díj", penz(e.ftl_dij * arfolyam, penznem), f"{e.km_kerekitett} km × {szam(e.eur_per_km)} €/km")
                        + kartya("LTL-szorzó", szam(e.szorzo, 4) if e.szorzo is not None else "–", ltl_al)
                        + kartya(f"{e.szolgaltatas}-alapdíj", penz(e.alapdij * arfolyam, penznem),
                                 "FTL-díj × szorzó" if e.szorzo is not None else "km × €/km", "sotet")
                        + "</div>",
                        unsafe_allow_html=True,
                    )
                    uzenetek_megjelenitese([Uzenet("info", m) for m in e.megjegyzesek])
    else:
        dij_per_ldm = st.number_input(
            f"Fuvardíj ({egyseg}/LDM)", min_value=0.0, step=10.0 if penznem == "EUR" else 1000.0,
            value=450.0 if penznem == "EUR" else 180000.0, format="%.2f" if penznem == "EUR" else "%.0f",
            key=f"dij_per_ldm_{penznem}",
        )

    minimum_dij = st.number_input(
        f"Minimum fuvardíj ({egyseg})", min_value=0.0, step=10.0 if penznem == "EUR" else 1000.0,
        value=0.0, format="%.2f" if penznem == "EUR" else "%.0f", key=f"minimum_{penznem}",
        help="Ha az alapdíj ennél kevesebb, a minimumdíj érvényes. 0 = nincs.",
    )

    st.markdown("###### Felárak")
    f1, f2, f3, f4, f5 = st.columns(5)
    utdij = f1.number_input(f"Útdíj ({egyseg})", min_value=0.0, step=10.0, value=0.0, key=f"utdij_{penznem}")
    uzemanyag_pct = f2.number_input(
        "Üzemanyag-pótdíj (%)", min_value=0.0, max_value=100.0, step=0.5, value=0.0, key="uzemanyag_pct",
        help="Az alapdíj százalékában.",
    )
    varakozas_ora = f3.number_input("Várakozás (óra)", min_value=0.0, max_value=240.0, step=0.5, value=0.0, key="varakozas_ora")
    varakozas_oradij = f4.number_input(
        f"Várakozási díj ({egyseg}/óra)", min_value=0.0, step=5.0, value=0.0, key=f"varakozas_oradij_{penznem}",
    )
    egyeb_felar = f5.number_input(f"Egyéb felár ({egyseg})", min_value=0.0, step=10.0, value=0.0, key=f"egyeb_{penznem}")

    st.markdown("###### Profit")
    a1, a2 = st.columns([2, 1])
    arazas = a1.radio(
        "Profit megadása", [ARAZAS_HASZONKULCS, ARAZAS_ARRES, ARAZAS_FIX], key="arazas",
        help="Haszonkulcs: ár = költség × (1 + h). Árrés: ár = költség ÷ (1 − a). Fix: ár = költség + összeg. "
        "Ugyanaz a százalék a két százalékos módszerrel eltérő árat ad!",
    )
    szazalek, fix_profit = 0.0, 0.0
    if arazas == ARAZAS_FIX:
        fix_profit = a2.number_input(f"Profit ({egyseg})", min_value=0.0, step=10.0, value=0.0, key=f"fix_profit_{penznem}")
    else:
        szazalek = a2.number_input(
            "Haszonkulcs (%)" if arazas == ARAZAS_HASZONKULCS else "Árrés (%)",
            min_value=0.0, max_value=1000.0 if arazas == ARAZAS_HASZONKULCS else 99.9,
            step=1.0, value=15.0, key=f"szazalek_{arazas}",
        )

    if not (km_mod and (km_hiba or kulso_alapdij is None)):
        try:
            dij = szamol_dij(DijParameterek(
                ldm=dij_ldm, dij_per_ldm=dij_per_ldm, penznem=penznem, minimum_dij=minimum_dij,
                utdij=utdij, uzemanyag_pct=uzemanyag_pct, varakozas_ora=varakozas_ora,
                varakozas_oradij=varakozas_oradij, egyeb_felar=egyeb_felar,
                arazas_mod=ARAZAS_MOD[arazas], szazalek=szazalek, fix_profit=fix_profit,
                kulso_alapdij=kulso_alapdij if km_mod else None,
            ))
        except ValueError as exc:
            st.error(str(exc))

    if dij:
        if dij.minimum_alkalmazva:
            alap_al = "minimumdíj alkalmazva"
        elif km_mod and km_eredmeny:
            alap_al = f"{km_eredmeny.szolgaltatas} · {km_eredmeny.km_kerekitett} km"
        elif km_mod:
            alap_al = "alvállalkozói díj"
        else:
            alap_al = f"{szam(dij.ldm)} LDM × {penz(dij_per_ldm, penznem)}"
        st.markdown(
            '<div class="kartya-racs">'
            + kartya("Alapfuvardíj", penz(dij.alapdij, penznem), alap_al)
            + kartya("Felárak összesen", penz(dij.felarak_osszesen, penznem))
            + kartya("Teljes beszerzési költség", penz(dij.beszerzesi_koltseg, penznem), "alapdíj + felárak", "sotet")
            + kartya("Profit", penz(dij.fedezet, penznem),
                     f"árrés {szam(dij.fedezeti_hanyad_pct, 1)} % · haszonkulcs {szam(dij.haszonkulcs_pct, 1)} %", "zold")
            + kartya("Total díj", penz(dij.ajanlott_ar, penznem), "ügyfélnek ajánlott ár, nettó, ÁFA nélkül", "zold")
            + "</div>",
            unsafe_allow_html=True,
        )
        bontas = pd.DataFrame(
            [
                ("Alapfuvardíj", dij.alapdij),
                (f"Üzemanyag-pótdíj ({szam(uzemanyag_pct, 1)} %)", dij.uzemanyag_potdij),
                ("Útdíj", dij.utdij),
                (f"Várakozási díj ({szam(varakozas_ora, 1)} óra)", dij.varakozasi_dij),
                ("Egyéb felár", dij.egyeb_felar),
                ("Teljes beszerzési költség", dij.beszerzesi_koltseg),
                ("Profit", dij.fedezet),
                ("Total díj (ügyfélnek ajánlott ár)", dij.ajanlott_ar),
            ],
            columns=["Tétel", "Összeg"],
        )
        bontas["Összeg"] = bontas["Összeg"].map(lambda x: penz(x, penznem))
        st.dataframe(bontas, hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def csoportok_df(terv: RakodasiTerv) -> pd.DataFrame:
    sorok = []
    for c in terv.csoportok:
        cs, h = c.csoport, c.halmozas
        sorok.append({
            "Megnevezés": cs.nev,
            "Típus": cs.tipus,
            "Hosszúság (cm)": cs.hossz_cm,
            "Szélesség (cm)": cs.szelesseg_cm,
            "Magasság (cm)": cs.magassag_cm,
            "Darabszám": cs.darab,
            "Tömeg/db (kg)": round(cs.suly_kg, 2),
            "Össztömeg (kg)": round(cs.ossz_suly_kg, 2),
            "Max. szint": h.kert_szint,
            "Alkalmazott szint": h.alkalmazott_szint,
            "Halmozás állapota": h.statusz,
            "Forgatható": "igen" if cs.forgathato else "nem",
            "Alapterületi helyek": h.helyek,
            "Elméleti LDM halmozás nélkül": round(c.elmeleti_ldm_nelkul, 3),
            "Elméleti LDM": round(c.elmeleti_ldm, 3),
            "Berakható": "igen" if c.berakhato else "nem",
            "Megjegyzések": " | ".join(u.szoveg for u in c.uzenetek),
        })
    return pd.DataFrame(sorok)


def osszesito_df(terv: RakodasiTerv, dij: DijEredmeny | None, kovetes: LdmKovetes | None,
                 km_e: fp.KmDijEredmeny | None = None) -> pd.DataFrame:
    pk, p, el = terv.potkocsi, terv.pakolas, terv.elszamolas
    sorok = [
        ("Pótkocsi", f"{pk.tipus}: {pk.hossz_cm:g} × {pk.szelesseg_cm:g} × {pk.magassag_cm:g}", "cm"),
        ("Rakodótér (tervezéshez)", f"{pk.rakter_hossz_cm:g} × {pk.rakter_szelesseg_cm:g} × {pk.rakter_magassag_cm:g}", "cm"),
        ("Hasznos teherbírás", pk.teherbiras_kg, "kg"),
        ("Teljes darabszám", terv.darab, "db"),
        ("Alapterületi helyek", terv.helyek, "db"),
        ("Rakomány teljes tömege", round(terv.ossz_suly_kg, 1), "kg"),
        ("Elméleti LDM halmozás nélkül", round(terv.elmeleti_ldm_nelkul, 3), "LDM"),
        ("Elméleti LDM", round(terv.elmeleti_ldm, 3), "LDM"),
        ("Felhasznált rakodótér-hossz", p.hasznalt_hossz_cm, "cm"),
        ("Fizikai LDM", round(el.fizikai_ldm, 3), "LDM"),
        ("Elrendezés módszere", p.modszer, ""),
        ("Tömegalapú LDM", round(el.tomegalapu_ldm, 3), "LDM"),
        ("Elszámolási index", el.kg_per_ldm, "kg/LDM"),
        ("Elszámolási LDM", round(el.elszamolasi_ldm, 3), "LDM"),
        ("Tömegegyenérték", round(el.tomegegyenertek_kg, 1), "kg"),
        ("Rakodósáv kihasználtsága", round(p.sav_kihasznaltsag_pct, 1), "%"),
        ("Szabad terület a sávon belül", round(p.sav_szabad_terulet_cm2 / 10000, 3), "m²"),
        ("Megtakarított elméleti LDM (halmozás)", round(terv.megtakaritott_ldm, 3), "LDM"),
        ("Berakható", "igen" if terv.berakhato else "nem / nem igazolható", ""),
    ]
    if kovetes:
        sorok += [
            ("Visszaigazolás állapota", kovetes.allapot, ""),
            ("Visszaigazolt LDM", kovetes.visszaigazolt_ldm if kovetes.visszaigazolt_ldm is not None else "", "LDM"),
            ("Tényleges rakodási LDM", kovetes.tenyleges_ldm if kovetes.tenyleges_ldm is not None else "", "LDM"),
        ]
    if km_e:
        v = km_e.viszonylat
        sorok += [
            ("Viszonylat", f"{v.felrako} → {v.lerako} ({v.irany})", ""),
            ("Tényleges távolság", round(km_e.km, 1), "km"),
            ("Számítási távolság", km_e.km_kerekitett, "km"),
            ("Km-díj", km_e.eur_per_km, "€/km"),
            ("FTL-díj", round(km_e.ftl_dij, 2), "EUR"),
            ("Szolgáltatás", km_e.szolgaltatas, ""),
        ]
        if km_e.szorzo is not None:
            sorok += [
                ("Díjszámítási LDM (0,1-re felkerekítve)", km_e.dijszamitasi_ldm, "LDM"),
                ("LTL-szorzócsoport", rt.LTL_CSOPORT_CIMKE[km_e.csoport], ""),
                ("LTL-szorzó", km_e.szorzo, ""),
            ]
    if dij:
        pn = dij.penznem
        sorok += [
            ("Díjszámítás LDM-alapja", round(dij.ldm, 3), "LDM"),
            ("Alapfuvardíj", round(dij.alapdij, 2), pn),
            ("Felárak összesen", round(dij.felarak_osszesen, 2), pn),
            ("Teljes beszerzési költség", round(dij.beszerzesi_koltseg, 2), pn),
            ("Ügyfélnek ajánlott ár", round(dij.ajanlott_ar, 2), pn),
            ("Várható bruttó fedezet", round(dij.fedezet, 2), pn),
            ("Fedezeti hányad (árrés)", round(dij.fedezeti_hanyad_pct, 2), "%"),
            ("Haszonkulcs", round(dij.haszonkulcs_pct, 2), "%"),
        ]
    for u in terv.uzenetek:
        sorok.append(("Figyelmeztetés", u.szoveg, ""))
    return pd.DataFrame(sorok, columns=["Mutató", "Érték", "Egység"])


def csv_bajtok(df: pd.DataFrame) -> bytes:
    # Pontosvessző + tizedesvessző + BOM: a magyar Excel közvetlenül megnyitja.
    return df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")


# ---------------------------------------------------------------------------
# Összesítő fül
# ---------------------------------------------------------------------------

with tab_eredmeny:
    if not terv:
        st.info("Nincs érvényes rakománycsoport – adjon meg adatokat a **Rakomány** fülön.")
    else:
        el = terv.elszamolas
        dij_ertek = penz(dij.ajanlott_ar, dij.penznem) if dij else "–"
        fedezet_ertek = penz(dij.fedezet, dij.penznem) if dij else "–"
        st.markdown(
            '<div class="kartya-racs">'
            + kartya("Teljes raklap-/darabszám", f"{terv.darab} db", f"{terv.helyek} alapterületi hely")
            + kartya(
                "Rakomány teljes tömege", f"{szam(terv.ossz_suly_kg, 0)} kg",
                f"{szam(terv.suly_kihasznaltsag_pct, 0)} % a teherbírásból",
                "narancs" if terv.ossz_suly_kg > pk.teherbiras_kg else "",
            )
            + kartya("Elméleti LDM halmozás nélkül", szam(terv.elmeleti_ldm_nelkul), "területalapú")
            + kartya("Elméleti LDM halmozással", szam(terv.elmeleti_ldm), "területalapú")
            + kartya("Fizikai LDM", szam(el.fizikai_ldm), f"{szam(terv.pakolas.hasznalt_hossz_cm, 0)} cm rakodási hossz",
                     "narancs" if not terv.pakolas.belefer else "sotet")
            + kartya("Elszámolási LDM", szam(el.elszamolasi_ldm), f"tömegalapú: {szam(el.tomegalapu_ldm)}", "zold")
            + kartya("Megtakarított LDM", szam(terv.megtakaritott_ldm), f"halmozással · {szam(terv.megtakaritas_pct, 1)} %", "zold")
            + kartya("Becsült fuvardíj (ajánlott ár)", dij_ertek, "becslés, nettó", "zold")
            + kartya("Várható bruttó fedezet", fedezet_ertek,
                     f"fedezeti hányad: {szam(dij.fedezeti_hanyad_pct, 1)} %" if dij else "", "zold")
            + "</div>",
            unsafe_allow_html=True,
        )

        st.markdown("#### Kihasználtság")
        k1, k2 = st.columns(2)
        with k1:
            st.progress(min(terv.hossz_kihasznaltsag_pct, 100) / 100,
                        text=f"Rakodótér hossza (fizikai): {szam(terv.hossz_kihasznaltsag_pct, 1)} %")
            st.progress(min(terv.pakolas.sav_kihasznaltsag_pct, 100) / 100,
                        text=f"Felhasznált sáv területe: {szam(terv.pakolas.sav_kihasznaltsag_pct, 1)} %")
        with k2:
            st.progress(min(terv.suly_kihasznaltsag_pct, 100) / 100,
                        text=f"Teherbírás: {szam(terv.suly_kihasznaltsag_pct, 1)} %")

        st.markdown("#### Rakománycsoportok részletesen")
        df_cs = csoportok_df(terv)
        st.dataframe(
            df_cs.drop(columns=["Megjegyzések"]), hide_index=True, width="stretch",
            column_config={
                "Elméleti LDM halmozás nélkül": st.column_config.NumberColumn(format="%.2f"),
                "Elméleti LDM": st.column_config.NumberColumn(format="%.2f"),
            },
        )

        st.markdown("#### Letöltés")
        idobelyeg = datetime.now().strftime("%Y%m%d_%H%M")
        e1, e2 = st.columns(2)
        e1.download_button(
            "⬇️ Összesítő és díjkalkuláció (CSV)", csv_bajtok(osszesito_df(terv, dij, kovetes, km_eredmeny)),
            file_name=f"fuvarkalkulacio_osszesito_{idobelyeg}.csv", mime="text/csv", width="stretch",
        )
        e2.download_button(
            "⬇️ Rakománycsoportok (CSV)", csv_bajtok(df_cs),
            file_name=f"fuvarkalkulacio_csoportok_{idobelyeg}.csv", mime="text/csv", width="stretch",
        )

# ---------------------------------------------------------------------------
# Útmutató fül
# ---------------------------------------------------------------------------

with tab_sugo:
    st.markdown(
        r"""
### Használati útmutató

0. **AI e-mail-feldolgozás** fül: illessze be az ajánlatkérő e-mailt (vagy töltsön be egy mintát), és kattintson
   a *Fuvaradatok kinyerése* gombra. Ellenőrizze és szükség szerint javítsa az adatlapot – a jelvények mutatják, mi
   felismert, bizonytalan vagy hiányzó. A *Kitöltési terv* táblázat megmutatja, melyik adat melyik fül melyik
   mezőjébe kerül. Az *Átadás* egyetlen kattintással kitölti a Rakomány fület (alapértelmezés: a korábbi rakomány
   cseréje), a pótkocsitípust, a Fuvardíj fül viszonylatát, szolgáltatását és pénznemét, valamint a Visszaigazolás
   fül viszonylatát és hivatkozását; Google Maps-kulccsal a távolságot is lekéri. Az eredmény-összefoglaló azonnal
   mutatja az LDM-et, a km-t és az ajánlott árat, vagy azt, ami még hiányzik. A díjparamétereket (€/km, szorzó,
   profit, pótdíjak, árfolyam) az átadás soha nem módosítja, és a kézzel átírt mezőket csak megerősítés után írja felül.
   **Gmail-fiókból** (*E-mail forrása* → *📬 Gmail-fiókból*): *Gmail-fiók csatlakoztatása* (új lapon, csak olvasási
   jog) → *Dátumszűrés* (ma, tegnap, 7 nap, 30 nap, összes vagy egyéni tartomány) → *Levelek keresése* → a levéllistában
   jelölje ki a leveleket (egyenként, az összeset vagy a még nem exportáltakat; a 👁 oszloppal a teljes levél
   megtekinthető) → *Kiválasztott levelek exportálása*: az AI kinyeri és ellenőrzi a kilenc fuvaradatot (darab, méretek cm-ben,
   egységtömeg kg-ban, irányítószámok, települések), és a táblázatba menti – a kalkulátor űrlapjait nem tölti ki.
   A *Google Sheets – Beérkezett fuvarajánlat-kérések* szakaszban válasszon egy sort: az adatai betöltődnek a
   Rakomány és a Fuvardíj fülre. A táblázatban nem szereplő halmozhatóságot, forgathatóságot és a nem egyértelmű
   országot erősítse meg, majd a *Megerősítés és számítás* elvégzi a rakomány- és távolságszámítást, a díjat és
   előkészíti az ajánlatot. Az alkalmazás levelet nem küld.
1. **Pótkocsi** (oldalsáv): válassza ki a típust (Normál 1360 × 245 × 270 cm, Semi-mega 285 cm, Mega 300 cm
   belmagasság). Ha a rakodótér egy része nem használható, jelölje be *„A szabad rakodótér eltér a névlegestől”*
   opciót, és adja meg a szabad méreteket.
2. **Rakomány** fül: vegyen fel rakománycsoportokat (azonos méretű egységek). Megadható a darabszám, a méret cm-ben,
   a tömeg egységenként vagy összesen, a halmozhatóság, a 90°-os forgathatóság, a halomban eltérő tájolás és az alsó
   egység megengedett felső terhelése. A *Példa betöltése* menüben a referenciapéldák is elérhetők.
3. A jobb oldali **Eredmények** panel minden módosítás után automatikusan újraszámol: elméleti, fizikai, tömegalapú
   és elszámolási LDM, kihasználtság, szabad terület, figyelmeztetések. Alatta a méretarányos rakodási terv,
   az elhelyezési koordináták és a szabad területek láthatók.
4. **Visszaigazolás** fül: töltse le a rakodási tervet (HTML) és küldje el a fuvarozónak. Rögzítse a visszaigazolás
   állapotát és a visszaigazolt LDM-et, majd a rakodás után a tényleges LDM-et és az eltérés indokát.
5. **Fuvardíj** fül: alapértelmezés a **km-alapú** díj. Adja meg a felrakó és a lerakó országát, irányítószámát,
   a távolságot (Google Maps-kulccsal automatikusan), ellenőrizze a javasolt €/km-t, majd a felárakat és a profitot.
   Az *LDM-alapú* mód a korábbi díj/LDM számítás.

### Számítási módszer

**Elméleti LDM** (területalapú alsó becslés):

$$\text{LDM}_{\text{elméleti}} = \frac{\text{darabszám} \times \text{hossz (cm)} \times \text{szélesség (cm)}}{\text{pótkocsi-szélesség (cm)} \times 100}$$

Halmozásnál a darabszám helyett az alapterületi helyek száma (⌈darab ÷ szint⌉) szerepel. Ez nem bizonyítja,
hogy a rakomány az adott hosszon fizikailag elhelyezhető.

**Fizikai LDM** = a rakodási tervben ténylegesen lefoglalt rakodótér-hossz (cm) ÷ 100. A program kétdimenziós
téglalap-elhelyezési optimalizálással keresi a legrövidebb elrendezést:

- heurisztikák (vegyes tájolású soros rakás, *skyline* elhelyezés több sorrendben) adnak egy érvényes elrendezést;
- alsó korlát: összes alapterület ÷ a ténylegesen kitölthető szélesség (pl. 70 és 100 cm-es méretekből a 245 cm-ből
  legfeljebb 240 cm tölthető ki), valamint az egymás mellé nem tehető egységek;
- pontos visszalépéses keresés a lehetséges hosszakon növekvő sorrendben – ha lefut, az eredmény a modellen belül
  **bizonyított optimum**; ha az időkeret lejár, a program **közelítő megoldásként** jelöli, és megadja az alsó korlátot.

Nincs korrekciós szorzó: a referenciapéldák (A: 4 db 140 × 100 cm → 240 cm; B: 7 db 70 × 100 cm → 210 cm)
a keresés eredményei, nem beégetett értékek.

**Tömegalapú LDM** = össztömeg ÷ elszámolási index (alapérték 1750 kg/LDM).
**Elszámolási LDM** = MAX(fizikai LDM, tömegalapú LDM), a beállított kerekítéssel. Az index díjszámítási
tömegegyenérték – nem azonos a jármű terhelhetőségével, amelyet a program külön ellenőriz.

**Halmozás**: a program ellenőrzi a halommagasságot a belmagassághoz, a legalsó egységre nehezedő tömeget a
megengedett felső terheléshez, a túlnyúlást és – ha megengedett – a felváltva forgatott halmozást (alátámasztás %,
túlnyúlás, befoglaló alapterület). Ha a teherbírási adat hiányzik, a halmozás állapota *„Nem igazolt”*.

**Tervezett, visszaigazolt és tényleges LDM**: a tervezett érték nem garantált. A fuvardíj nem módosul automatikusan
a rakodás után megadott LDM alapján; az elszámolást a visszaigazolt ajánlat és a szerződés határozza meg.

### Fuvardíj

**Km-alapú díj (Finian-díjtábla).** A távolság felfelé kerekül a következő egész 100 km-re (216 km → 300 km).

| Tétel | Képlet |
|---|---|
| FTL-díj | kerekített km × €/km |
| LTL-díj | FTL-díj × szorzó (díjszámítási ldm = elszámolási LDM 0,1-re felkerekítve, országcsoport szerint) |
| Automatikus | 12,1 ldm alatt LTL, felette FTL (a szorzó ott 1) |

Javasolt €/km (Magyarországról indexálva, export / import): AT, SK, CZ, SI, HR, RO, BG 2,0 / 2,0 ·
PL 1,5 / 2,0 · DE, IT, BE, NL, LU 1,6 / 1,8 · FR 1,8 / 1,6 · PT, ES, LT, LV, EE 1,3 / 1,3.
Egyedi díjas országok (GB, IE, CH, DK, SE, NO, FI, GR, MD, AL, BIH, SRB, MNE, UA, TR, GE, AZ, AM): csak alvállalkozói
díj alapján. BY és RU: a szankciók miatt nincs szállítás. Belföldi és harmadik országok közötti fuvarra nincs táblás
díj – a km-díjat kézzel kell megadni.

| Tétel | Képlet |
|---|---|
| Alapfuvardíj | max(km-alapú díj vagy LDM × díj/LDM, minimumdíj) |
| Üzemanyag-pótdíj | alapdíj × pótdíj % |
| Várakozási díj | órák × óradíj |
| Beszerzési költség | alapdíj + összes felár |
| Fedezet | ajánlott ár − beszerzési költség |
| Fedezeti hányad (árrés) | fedezet ÷ ajánlott ár |

*Haszonkulcs* a költségre vetít (ár = költség × (1 + h)), *árrés* az eladási árra (ár = költség ÷ (1 − a)):
25 % haszonkulcs = 20 % árrés. *Fix összeg*: ár = költség + kézzel megadott profit. **Total díj** = ajánlott ár.

### Korlátok

A program nem modellezi a tengelyterhelést, a rakományrögzítést, a rakodási sorrendet és a különböző csoportok
egymásra helyezését; egyetlen megbízó rakományát tervezi. A szabad területek nem feltétlenül alkalmasak más
rakomány fogadására.
"""
    )

# ---------------------------------------------------------------------------
# Rövid összegző csík a fülek felett
# ---------------------------------------------------------------------------

with osszegzo_hely:
    if terv:
        allapot_jel = (
            '<span class="zold">✅ Elhelyezhető</span>' if terv.berakhato
            else '<span class="piros">⛔ Nem helyezhető el / nem igazolható</span>'
        )
        dij_csik = f"<span>💶 {penz(dij.ajanlott_ar, dij.penznem)}</span>" if dij else ""
        st.markdown(
            f'<div class="csik"><span>📦 {terv.darab} db</span><span>⚖️ {szam(terv.ossz_suly_kg, 0)} kg</span>'
            f'<span>📏 fizikai {szam(terv.fizikai_ldm)} LDM</span>'
            f'<span class="zold">🧾 elszámolási {szam(terv.elszamolas.elszamolasi_ldm)} LDM</span>{dij_csik}{allapot_jel}</div>',
            unsafe_allow_html=True,
        )

# ---------------------------------------------------------------------------
# AI-fül: eredmény-összefoglaló az átadás után (a díjszámítás lefutása után töltődik ki)
# ---------------------------------------------------------------------------

atadas = ss.get("ai_atadas")
sheets_forras = ss.get("osszegzo_forras") == "sheets"
osszegzo_hely = sheets_osszegzo_hely if sheets_forras else ai_osszegzo_hely
if osszegzo_hely is not None and atadas:
    with osszegzo_hely:
        visszajelzes = []
        if atadas["csoportok"]:
            visszajelzes.append(Uzenet("ok", (
                f"{atadas['csoportok']} rakománycsoport "
                + ("került a 📦 Rakomány fülre a korábbiak helyére" if atadas["csere"] else "adódott hozzá a 📦 Rakomány fülhöz")
                + "; a viszonylat, a szolgáltatás és a pénznem a 💶 Fuvardíj, a hivatkozás a ✅ Visszaigazolás fülre került.")))
        if atadas["kihagyott"]:
            visszajelzes.append(Uzenet("hiba", f"{atadas['kihagyott']} tétel hiányzó alapadat miatt nem került át."))
        if atadas["megerositetlen"]:
            visszajelzes.append(Uzenet("figyelmeztetes", f"{atadas['megerositetlen']} kézzel módosított mező nem "
                                                         "változott, mert a felülírást nem erősítette meg."))
        uzenetek_megjelenitese(visszajelzes)

        st.markdown("##### Eredmény-összefoglaló")
        km_mod_ = ss.get("fd_dijalap") == DIJALAP_KM
        if km_eredmeny:
            szolg_ertek, szolg_al = km_eredmeny.szolgaltatas, f"{km_eredmeny.km_kerekitett} km számítási távolság"
        elif km_mod_:
            szolg_ertek = "Automatikus" if ss.get("fd_szolg") == fp.SZOLG_AUTO else ss.get("fd_szolg") or "–"
            szolg_al = "km-alapú díj"
        else:
            szolg_ertek, szolg_al = "LDM-alapú", "díj / LDM"
        st.markdown(
            '<div class="kartya-racs">'
            + kartya("Fizikai LDM", szam(terv.fizikai_ldm) if terv else "–", "rakodási terv szerint")
            + kartya("Elszámolási LDM", szam(terv.elszamolas.elszamolasi_ldm) if terv else "–",
                     "MAX(fizikai, tömegalapú)", "zold" if terv else "")
            + kartya("Elhelyezhetőség", ("igen" if terv.berakhato else "nem / nem igazolható") if terv else "–",
                     f"{terv.darab} db, {szam(terv.ossz_suly_kg, 0)} kg" if terv else "",
                     ("zold" if terv.berakhato else "narancs") if terv else "")
            + kartya("Távolság", f"{szam(ss.get('fd_km') or 0, 0)} km" if (ss.get("fd_km") or 0) > 0 else "–",
                     ss.get("fd_km_forras") or "", "" if (ss.get("fd_km") or 0) > 0 else "narancs")
            + kartya("Szolgáltatás", szolg_ertek, szolg_al)
            + kartya("Beszerzési díj", penz(dij.beszerzesi_koltseg, dij.penznem) if dij else "–", "alapdíj + felárak", "sotet")
            + kartya("Ajánlott ár", penz(dij.ajanlott_ar, dij.penznem) if dij else "–", "nettó, ÁFA nélkül",
                     "zold" if dij else "narancs")
            + "</div>",
            unsafe_allow_html=True,
        )

        hianyok: list[Uzenet] = []
        if not terv:
            hianyok.append(Uzenet("hiba", "Nincs érvényes rakomány – ellenőrizze a 📦 Rakomány fület."))
        else:
            hianyok += [u for u in terv.uzenetek if u.szint == "hiba"]
        if km_mod_ and (ss.get("fd_km") or 0) <= 0:
            if ss.get("fd_km_hiba"):
                hianyok.append(Uzenet("figyelmeztetes", f"A távolság-lekérés nem sikerült: {ss.fd_km_hiba}"))
            else:
                hianyok.append(Uzenet("figyelmeztetes", "A távolság hiányzik – adja meg a 💶 Fuvardíj fülön "
                                                        "(nincs Google Maps-kulcs, vagy hiányzik a felrakó/lerakó)."))
        if not dij:
            ok = km_hiba if km_mod_ and km_hiba else "hiányzó adat"
            hianyok.append(Uzenet("figyelmeztetes", f"A díj nem számolható: {ok}"))
        uzenetek_megjelenitese(hianyok)
        if km_mod_ and (ss.get("fd_km") or 0) <= 0 and atadas.get("maps_link"):
            st.markdown(f'<div class="mini"><a href="{html.escape(atadas["maps_link"])}" target="_blank">'
                        "Útvonal megnyitása a Google Maps-ben ↗</a></div>", unsafe_allow_html=True)

        tajekoztato = []
        if ss.get("ai_celar") and not sheets_forras:
            tajekoztato.append(Uzenet("info", f"Az ügyfél célára: {ss.ai_celar}"
                                      + (f" – a kalkulált ajánlott ár: {penz(dij.ajanlott_ar, dij.penznem)}." if dij else ".")
                                      + " Az összevetés tájékoztató, a díjat nem módosítja."))
        if (ss.get("ai_f_datum") or ss.get("ai_l_datum")) and not sheets_forras:
            tajekoztato.append(Uzenet("info", f"Felrakás: {ss.get('ai_f_datum') or '–'} · lerakás: "
                                              f"{ss.get('ai_l_datum') or '–'}"))
        uzenetek_megjelenitese(tajekoztato)

        folyamat_e: af.FolyamatEredmeny | None = ss.get("ai_folyamat")
        if folyamat_e:
            st.markdown("##### Automatikus feldolgozás")
            st.caption(f"A rakomány- és a távolságszámítás párhuzamosan futott "
                       f"({szam(folyamat_e.resz.idotartam_s, 1)} s); a díj csak mindkettő sikere után készült.")
            st.dataframe(pd.DataFrame(folyamat_e.lepesek, columns=["Lépés", "Állapot", "Részletek"]),
                         hide_index=True, width="stretch")
            elteres = bool(folyamat_e.dij and dij and (dij.penznem != folyamat_e.dij.penznem
                                                       or abs(dij.ajanlott_ar - folyamat_e.dij.ajanlott_ar) > 0.005))
            if elteres or (folyamat_e.dij and not dij):
                uzenetek_megjelenitese([Uzenet("figyelmeztetes", (
                    "A kalkulátor értékei az ajánlat elkészülte óta változtak"
                    + (f" (a 💶 Fuvardíj fül most {penz(dij.ajanlott_ar, dij.penznem)}-t mutat)" if dij else "")
                    + " – frissítse az ajánlatot."))])
            if folyamat_e.ajanlat:
                st.markdown("##### Előkészített fuvarajánlat")
                st.caption("Tervezet – az alkalmazás nem küld e-mailt. Ellenőrizze, szerkessze, majd másolja be "
                           "a válaszlevelébe.")
                st.text_area("Fuvarajánlat-tervezet", key="ai_ajanlat_szoveg", height=320,
                             label_visibility="collapsed")
                st.download_button("⬇️ Ajánlat letöltése (.txt)",
                                   data=(ss.get("ai_ajanlat_szoveg") or "").encode("utf-8"),
                                   file_name="fuvarajanlat.txt", mime="text/plain")
            st.button("🔄 Ajánlat frissítése a kalkulátor jelenlegi értékeivel", on_click=ajanlat_frissitese,
                      help="Például miután a 💶 Fuvardíj fülön megadta a távolságot vagy módosította a díjparamétereket.")
