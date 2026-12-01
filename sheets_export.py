"""Gmail → AI → validálás → Google Sheets export, és a táblázat sorainak visszaolvasása.

Streamlit-független modul; a felület és a háttérfeldolgozás (`hatter_feldolgozas.py`) is ezt használja.

Szabályok
- Az AI-kinyerés eredménye a központi validálón (`ai_adat_validacio`) megy át: típusok, tartományok,
  mértékegység-átváltás (cm, kg). A hiányzó adat üres cella marad – semmit nem találunk ki.
- Egységtömeg: ha a levél egységtömeget ad, az kerül az E oszlopba; ha csak össztömeget, az egységtömeg
  csak ismert darabszámmal számolható (össztömeg ÷ darab), és ilyenkor ellenőrzendő. Az össztömeg soha
  nem kerül egységtömegként a táblázatba.
- Az irányítószám szöveg (a kezdő nullák megmaradnak).
- Több különböző rakománytétel: tételenként külön sor (FK-…-1, FK-…-2), nincs összevonás; több fel- vagy
  lerakóhely: a technikai lapon jelölve. Mindkét esetben az állapot „Külön feldolgozást igényel”.
- Egy Gmail-üzenet csak egyszer exportálható (a Gmail-üzenetazonosító és a belőle képzett, determinisztikus
  fuvarazonosító alapján).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, Optional

import ai_adat_validacio as av
import gmail_client as gc
import sheets_client as sc
from email_schema import Bizonyossag, FuvarIgenyAdat, KinyertMezo, RakomanyTetelAdat

ALLAPOT_KESZ = "Feldolgozható"
ALLAPOT_ELLENORZENDO = "Ellenőrzendő"
ALLAPOT_HIANYOS = "Hiányos"
ALLAPOT_KULON = "Külön feldolgozást igényel"

TETEL_OSZLOPOK = (("darab", "darabszám"), ("hossz_cm", "hosszúság"), ("szelesseg_cm", "szélesség"),
                  ("magassag_cm", "magasság"))


class ExportHiba(Exception):
    """Az exportálás nem végezhető el (az üzenet a felhasználónak szól)."""


def fuvar_azonosito(uzenet_id: str) -> str:
    """Determinisztikus, stabil kulcs a Gmail-üzenetazonosítóból (rendezés után is összeköti a két lapot)."""
    return "FK-" + hashlib.sha256(uzenet_id.encode("utf-8")).hexdigest()[:10].upper()


def _ures(m: KinyertMezo) -> bool:
    return m is None or m.ertek is None or m.bizonyossag == Bizonyossag.HIANYZIK


def _cella(m: KinyertMezo):
    return "" if _ures(m) else m.ertek


def _szoveg_cella(m: KinyertMezo) -> str:
    return "" if _ures(m) else str(m.ertek).strip()


def egysegtomeg(t: RakomanyTetelAdat) -> tuple[Optional[float], Optional[str]]:
    """(egységtömeg kg, ellenőrzendő megjegyzés). Össztömegből csak ismert darabszámmal számol."""
    ossz_megadas = t.suly_megadas.ertek == "ossz" or (_ures(t.suly_kg) and not _ures(t.ossz_suly_kg))
    if ossz_megadas:
        if _ures(t.ossz_suly_kg) or _ures(t.darab):
            return None, None
        ertek = round(float(t.ossz_suly_kg.ertek) / int(t.darab.ertek), 2)
        return ertek, (f"egységtömeg az össztömegből számolva ({t.ossz_suly_kg.ertek:g} kg ÷ {t.darab.ertek} db) – "
                       "ellenőrizze, hogy az egységek azonos tömegűek-e")
    if _ures(t.suly_kg):
        return None, None
    return float(t.suly_kg.ertek), None


@dataclass
class Export:
    fuvar_id: str
    fo_sorok: list[list] = field(default_factory=list)
    tech_sorok: list[list] = field(default_factory=list)
    allapot: str = ALLAPOT_KESZ
    hianyzo: list[str] = field(default_factory=list)
    ellenorzendo: list[str] = field(default_factory=list)
    megjegyzes: list[str] = field(default_factory=list)


def _datum_iso(fejlec: str) -> str:
    try:
        return parsedate_to_datetime(fejlec).isoformat(timespec="seconds") if fejlec else ""
    except (TypeError, ValueError, IndexError):
        return fejlec or ""


def export_osszeallitasa(adat: FuvarIgenyAdat, uzenet_id: str, beerkezes: str = "",
                         most: Optional[datetime] = None) -> Export:
    """A validált adatlapból a fő- és technikai munkalap sorai (Sheets-hívás nélkül)."""
    adat, adathibak = av.validal(adat)  # idempotens – bármely forrásból jön
    most = most or datetime.now(timezone.utc)
    fid = fuvar_azonosito(uzenet_id)
    e = Export(fid)
    tetelek = adat.tetelek or [None]
    tobb_tetel = len(tetelek) > 1
    f_db = None if _ures(adat.felrako_helyek_szama) else adat.felrako_helyek_szama.ertek
    l_db = None if _ures(adat.lerako_helyek_szama) else adat.lerako_helyek_szama.ertek
    tobb_hely = (f_db or 1) > 1 or (l_db or 1) > 1

    hely = [(adat.felrakas_irsz, "felrakó irányítószám"), (adat.felrakas_hely, "felrakó település"),
            (adat.lerakas_irsz, "lerakó irányítószám"), (adat.lerakas_hely, "lerakó település")]
    for m, cimke in hely:
        if _ures(m):
            e.hianyzo.append(cimke)
        elif m.bizonyossag == Bizonyossag.BIZONYTALAN:
            e.ellenorzendo.append(cimke + (f" ({m.megjegyzes})" if m.megjegyzes else ""))
    hely_cellak = [_szoveg_cella(m) for m, _ in hely]

    for i, t in enumerate(tetelek, start=1):
        sor_id = f"{fid}-{i}" if tobb_tetel else fid
        elotag = f"{i}. tétel: " if tobb_tetel else ""
        if t is None:
            e.hianyzo.append("rakománytétel (darabszám, méretek, tömeg)")
            e.fo_sorok.append(["", "", "", "", ""] + hely_cellak + [sor_id])
            continue
        cellak = []
        for nev, cimke in TETEL_OSZLOPOK:
            m = getattr(t, nev)
            cellak.append(_cella(m))
            if _ures(m):
                e.hianyzo.append(elotag + cimke)
            elif m.bizonyossag == Bizonyossag.BIZONYTALAN:
                e.ellenorzendo.append(elotag + cimke + (f" ({m.megjegyzes})" if m.megjegyzes else ""))
        tomeg, tomeg_megj = egysegtomeg(t)
        cellak.append("" if tomeg is None else tomeg)
        if tomeg is None:
            e.hianyzo.append(elotag + "egység tömege")
        elif tomeg_megj:
            e.ellenorzendo.append(elotag + tomeg_megj)
        elif t.suly_kg.bizonyossag == Bizonyossag.BIZONYTALAN:
            e.ellenorzendo.append(elotag + "egység tömege" + (f" ({t.suly_kg.megjegyzes})" if t.suly_kg.megjegyzes else ""))
        if t.tomeg_ellentmondas():
            e.ellenorzendo.append(elotag + "tömeg – ellentmondás: " + t.tomeg_ellentmondas())
        e.fo_sorok.append(cellak + hely_cellak + [sor_id])

    if tobb_tetel:
        e.megjegyzes.append(f"{len(tetelek)} különböző rakománytétel – tételenként külön sorban, összevonás nélkül")
    if tobb_hely:
        e.megjegyzes.append(f"{f_db or '?'} felrakó- és {l_db or '?'} lerakóhely – a táblázatban az első szerepel, "
                            "a többi a levélben")
    e.megjegyzes += [f"adathiba: {h}" for h in adathibak]

    if tobb_tetel or tobb_hely:
        e.allapot = ALLAPOT_KULON
    elif e.hianyzo:
        e.allapot = ALLAPOT_HIANYOS
    elif e.ellenorzendo or adathibak:
        e.allapot = ALLAPOT_ELLENORZENDO

    f_orszag = "" if _ures(adat.felrakas_orszagkod) else str(adat.felrakas_orszagkod.ertek).upper()[:3]
    l_orszag = "" if _ures(adat.lerakas_orszagkod) else str(adat.lerakas_orszagkod.ertek).upper()[:3]
    for sor in e.fo_sorok:
        e.tech_sorok.append([sor[9], uzenet_id, beerkezes, most.isoformat(timespec="seconds"), e.allapot,
                             "; ".join(e.hianyzo), "; ".join(e.ellenorzendo), f_orszag, l_orszag,
                             "; ".join(e.megjegyzes)])
    return e


# ---------------------------------------------------------------------------
# Exportálás (Gmail → AI → Sheets)
# ---------------------------------------------------------------------------


@dataclass
class ExportEredmeny:
    fuvar_id: str
    duplikalt: bool = False
    export: Optional[Export] = None
    potolt_tech: bool = False


def exportalt_azonositok(kliens: sc.SheetsKliens) -> tuple[set[str], set[str]]:
    """(exportált Gmail-üzenetazonosítók a technikai lapon, fuvarazonosítók a fő lapon)."""
    uzenetek = {str(s[1]) for s in kliens.tech_sorok() if len(s) > 1 and s[1]}
    fuvarok = {"-".join(str(s[9]).strip().split("-")[:2]) for s in kliens.fo_sorok() if len(s) > 9 and s[9]}
    return uzenetek, fuvarok


def level_exportalasa(gmail_token: str, uzenet_id: str, kliens: sc.SheetsKliens,
                      kinyero: Callable, most: Optional[datetime] = None,
                      lekero: Callable = None) -> ExportEredmeny:
    """Egy Gmail-üzenet exportálása. A duplikációt az AI-hívás előtt ellenőrzi (nincs felesleges költség).

    Hibák: gc.GmailHiba, ExportHiba, sc.SheetsHiba, és az AI-modul KinyerasiHiba-ja – a hívó kezeli.
    """
    fid = fuvar_azonosito(uzenet_id)
    kliens.elokeszites()
    uzenetek, fuvarok = exportalt_azonositok(kliens)
    if uzenet_id in uzenetek:
        return ExportEredmeny(fid, duplikalt=True)
    lekero = lekero or gc.level_lekerese
    level = lekero(gmail_token, uzenet_id)
    if not level.szoveg.strip():
        raise ExportHiba("A levélnek nincs feldolgozható szöveges tartalma (pl. csak melléklet).")
    eredmeny = kinyero(gc.ai_bemenet(level))  # csak a tárgy és a szöveges törzs – adatként
    export = export_osszeallitasa(eredmeny.adat, uzenet_id, _datum_iso(level.datum), most)
    if fid in fuvarok:  # a fő sor már megvan (pl. korábban félbeszakadt exportálás) → csak a technikai sor pótlása
        kliens.hozzaadas(sc.TECH_LAP, export.tech_sorok)
        return ExportEredmeny(fid, duplikalt=True, export=export, potolt_tech=True)
    kliens.hozzaadas(sc.FO_LAP, export.fo_sorok)
    kliens.hozzaadas(sc.TECH_LAP, export.tech_sorok)
    return ExportEredmeny(fid, export=export)


# ---------------------------------------------------------------------------
# Visszaolvasás a kalkulátorhoz
# ---------------------------------------------------------------------------


@dataclass
class FuvarSor:
    fuvar_id: str
    cellak: list  # A–I nyers értékei
    allapot: str = ""
    gmail_id: str = ""
    beerkezes: str = ""
    hianyzo: str = ""
    ellenorzendo: str = ""
    f_orszag_ai: str = ""
    l_orszag_ai: str = ""
    megjegyzes: str = ""

    def __getitem__(self, i):
        return self.cellak[i] if i < len(self.cellak) else ""


def sorok_osszekapcsolasa(fo: list[list], tech: list[list]) -> list[FuvarSor]:
    """A fő és a technikai lap sorainak összekapcsolása a fuvarazonosító szerint (rendezésálló)."""
    tech_szerint = {str(s[0]).strip(): s for s in tech if s and str(s[0]).strip()}
    eredmeny = []
    for s in fo:
        s = list(s) + [""] * (10 - len(s))
        if not any(str(x).strip() for x in s[:10]):
            continue
        fid = str(s[9]).strip()
        t = list(tech_szerint.get(fid, [])) + [""] * 10
        eredmeny.append(FuvarSor(fid, s[:9], allapot=str(t[4]), gmail_id=str(t[1]), beerkezes=str(t[2]),
                                 hianyzo=str(t[5]), ellenorzendo=str(t[6]), f_orszag_ai=str(t[7]).strip().upper(),
                                 l_orszag_ai=str(t[8]).strip().upper(), megjegyzes=str(t[9])))
    return eredmeny


@dataclass
class BetoltendoAdat:
    rakomany: Optional[dict]  # darab, hossz, szel, mag, suly – csak ha mind érvényes
    hianyzo: list[str]
    f_irsz: str
    f_telepules: str
    l_irsz: str
    l_telepules: str


_RAKOMANY_OSZLOPOK = (("darab", 0, "darab", "darabszám (A)"), ("hossz", 1, "hossz_cm", "hosszúság (B)"),
                      ("szel", 2, "szelesseg_cm", "szélesség (C)"), ("mag", 3, "magassag_cm", "magasság (D)"),
                      ("suly", 4, "suly_kg", "egység tömege (E)"))


def irsz_szoveg(ertek) -> str:
    """Irányítószám szövegként; ha a táblázatban mégis számként áll (pl. kézi szerkesztés), egészként írja."""
    if isinstance(ertek, float) and ertek.is_integer():
        return str(int(ertek))
    return str(ertek).strip() if ertek is not None else ""


def betoltendo(sor: FuvarSor) -> BetoltendoAdat:
    """A sor értékeinek ellenőrzése a kalkulátorhoz (a táblázatot kézzel is szerkeszthetik)."""
    rakomany, hianyzo = {}, []
    for kulcs, oszlop, szabaly_nev, cimke in _RAKOMANY_OSZLOPOK:
        szabaly = av.TETEL_SZAM_MEZOK[szabaly_nev]
        ertek, ok = av.szamma(sor[oszlop], szabaly.egesz)
        if ertek is None and ok is None:
            hianyzo.append(f"{cimke}: üres")
        elif ok or not (szabaly.minimum <= ertek <= szabaly.maximum):
            hianyzo.append(f"{cimke}: érvénytelen érték („{sor[oszlop]}”)")
        else:
            rakomany[kulcs] = ertek
    return BetoltendoAdat(
        rakomany=rakomany if not hianyzo else None, hianyzo=hianyzo,
        f_irsz=irsz_szoveg(sor[5]), f_telepules=str(sor[6]).strip(),
        l_irsz=irsz_szoveg(sor[7]), l_telepules=str(sor[8]).strip(),
    )
