"""Az AI által kinyert fuvarigény-adatok központi validálása és típuskonverziója.

Streamlit-független modul. Minden AI-forrásból (kézi beillesztés, Gmail, mintalevél) érkező adat
ezen megy át, mielőtt a felületre vagy a kalkulátorba kerülne.

Elvek
- A számmezők értéke számmá alakul („120”, „1 200,5”, „2.0” → szám). Ami nem értelmezhető egyértelműen
  számként (pl. „1,2 m”, „kettő”, „2 (Győr, Pápa)”), vagy kívül esik a kalkulátor megengedett tartományán,
  az **hiányzó** lesz, magyar nyelvű hibaüzenettel – a program nem helyettesíti 1-gyel vagy más értékkel.
- Mértékegységet nem vált át (az AI-modul feladata); egységgel megadott szöveget érvénytelennek tekint.
- A logikai és a felsorolt értékű mezők csak az elfogadott értékeket vehetik fel.
- A függvények soha nem dobnak kivételt hibás AI-adatra: az eredmény mindig használható adatszerkezet.

A tartományok a Rakomány fül beviteli mezőinek korlátai – így egy átadott érték sem okozhat
Streamlit-kivételt a kalkulátorban.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Optional, Union

from email_schema import Bizonyossag, FuvarIgenyAdat, KinyertMezo, RakomanyTetelAdat

Szam = Union[int, float]


@dataclass(frozen=True)
class SzamSzabaly:
    cimke: str
    egesz: bool
    minimum: float
    maximum: float
    mertekegyseg: str = ""  # "cm" (hossz) vagy "kg" (tömeg): egyértelmű egységgel megadott érték átváltható


# Fuvarozási adatok számmezői.
FUVAR_SZAM_MEZOK: dict[str, SzamSzabaly] = {
    "felrako_helyek_szama": SzamSzabaly("felrakóhelyek száma", True, 1, 20),
    "lerako_helyek_szama": SzamSzabaly("lerakóhelyek száma", True, 1, 20),
}

# Rakománytételek számmezői (a Rakomány fül korlátai szerint).
TETEL_SZAM_MEZOK: dict[str, SzamSzabaly] = {
    "darab": SzamSzabaly("darabszám", True, 1, 10000),
    "hossz_cm": SzamSzabaly("hosszúság (cm)", False, 1, 2000, "cm"),
    "szelesseg_cm": SzamSzabaly("szélesség (cm)", False, 1, 500, "cm"),
    "magassag_cm": SzamSzabaly("magasság (cm)", False, 1, 500, "cm"),
    "suly_kg": SzamSzabaly("tömeg/egység (kg)", False, 0.1, 50000, "kg"),
    "ossz_suly_kg": SzamSzabaly("teljes tömeg (kg)", False, 0.1, 500000, "kg"),
    "halmozasi_szint": SzamSzabaly("halmozási szint", True, 1, 20),
}

TETEL_LOGIKAI_MEZOK = {"halmozhato": "halmozhatóság", "forgathato": "forgathatóság"}

FUVAR_FELSOROLT_MEZOK: dict[str, tuple[str, tuple[str, ...]]] = {
    "szolgaltatas": ("kért szolgáltatás", ("FTL", "LTL")),
    "penznem": ("pénznem", ("EUR", "HUF")),
    "potkocsi_tipus": ("pótkocsitípus", ("normál", "semi-mega", "mega", "hűtős")),
}
TETEL_FELSOROLT_MEZOK: dict[str, tuple[str, tuple[str, ...]]] = {
    "raklaptipus": ("raklaptípus", ("EUR", "ipari", "fél", "egyedi")),
    "suly_megadas": ("tömeg megadása", ("egyseg", "ossz")),
}

_IGEN = {"igen", "true", "yes", "ja", "1", "halmozható", "forgatható"}
_NEM = {"nem", "false", "no", "nein", "0", "nem halmozható", "nem forgatható"}


# ---------------------------------------------------------------------------
# Alapkonverziók
# ---------------------------------------------------------------------------


def _rovid(ertek, hossz: int = 60) -> str:
    s = str(ertek).replace("\n", " ").strip()
    return s if len(s) <= hossz else s[: hossz - 1] + "…"


def szamma(ertek, egesz: bool = False) -> tuple[Optional[Szam], Optional[str]]:
    """(érték, hibaok). Hiányzó/üres bemenetnél (None, None); érvénytelennél (None, ok)."""
    if ertek is None:
        return None, None
    if isinstance(ertek, bool):
        return None, "logikai érték szám helyett"
    if isinstance(ertek, (int, float)):
        szam = float(ertek)
    elif isinstance(ertek, str):
        s = ertek.strip().replace("\xa0", " ").replace(" ", " ")
        if not s:
            return None, None
        s = s.replace(" ", "")
        if re.fullmatch(r"[+-]?\d{1,3}[.,]\d{3}", s):  # 1,200 / 1.200: 1,2 vagy 1200? – nem találgatunk
            return None, "nem egyértelmű tizedes- vagy ezreselválasztó"
        if re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+(,\d+)?", s):  # 1.200,5 → ezres pont, tizedesvessző
            s = s.replace(".", "").replace(",", ".")
        elif s.count(",") == 1 and "." not in s:
            s = s.replace(",", ".")
        if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", s):
            return None, "nem szám"
        szam = float(s)
    else:
        return None, "nem szám"
    if math.isnan(szam) or math.isinf(szam):
        return None, "nem véges szám"
    if egesz:
        if szam != int(szam):
            return None, "nem egész szám"
        return int(szam), None
    return szam, None


# Egyértelmű mértékegységek és szorzójuk a célegységre (cm, illetve kg).
MERTEKEGYSEGEK: dict[str, dict[str, float]] = {
    "cm": {"mm": 0.1, "cm": 1.0, "dm": 10.0, "m": 100.0, "méter": 100.0, "meter": 100.0},
    "kg": {"g": 0.001, "dkg": 0.01, "kg": 1.0, "t": 1000.0, "to": 1000.0, "tonna": 1000.0, "ton": 1000.0},
}
_EGYSEGES = re.compile(r"^\s*([+-]?[\d\s\xa0.,]+?)\s*([a-zA-ZéÉ]+)\.?\s*$")


def mertekegyseg_atvaltas(ertek, cel: str) -> tuple[Optional[float], Optional[str]]:
    """„1,2 m” → (120.0, „1,2 m → 120 cm”). Csak egyértelmű, ismert egységet vált át; más esetben (None, None)."""
    if not isinstance(ertek, str) or cel not in MERTEKEGYSEGEK:
        return None, None
    m = _EGYSEGES.match(ertek)
    if not m:
        return None, None
    szorzo = MERTEKEGYSEGEK[cel].get(m.group(2).lower())
    if szorzo is None:
        return None, None
    szam, ok = szamma(m.group(1))
    if ok or szam is None:
        return None, None
    eredmeny = round(szam * szorzo, 4)
    return eredmeny, f"átváltva: {ertek.strip()} → {eredmeny:g} {cel}"


def logikaiva(ertek) -> tuple[Optional[bool], Optional[str]]:
    if ertek is None or (isinstance(ertek, str) and not ertek.strip()):
        return None, None
    if isinstance(ertek, bool):
        return ertek, None
    if isinstance(ertek, (int, float)) and ertek in (0, 1):
        return bool(ertek), None
    s = str(ertek).strip().lower()
    if s in _IGEN:
        return True, None
    if s in _NEM:
        return False, None
    return None, "nem igen/nem érték"


# ---------------------------------------------------------------------------
# Mezőszintű validálás
# ---------------------------------------------------------------------------


def _hibas(eredeti, ok: str) -> KinyertMezo:
    return KinyertMezo(None, Bizonyossag.HIANYZIK, f"érvénytelen érték: „{_rovid(eredeti)}” ({ok}) – adja meg kézzel")


def szam_mezo(mezo: KinyertMezo, szabaly: SzamSzabaly) -> tuple[KinyertMezo, Optional[str]]:
    if not isinstance(mezo, KinyertMezo):
        mezo = KinyertMezo.from_dict(mezo)
    if mezo.ertek is None or mezo.bizonyossag == Bizonyossag.HIANYZIK:
        return KinyertMezo(None, Bizonyossag.HIANYZIK, mezo.megjegyzes), None
    ertek, ok = szamma(mezo.ertek, szabaly.egesz)
    megjegyzes = mezo.megjegyzes
    if ok and szabaly.mertekegyseg:
        atvaltott, leiras = mertekegyseg_atvaltas(mezo.ertek, szabaly.mertekegyseg)
        if atvaltott is not None:
            ertek, ok = atvaltott, None
            megjegyzes = "; ".join(x for x in (mezo.megjegyzes, leiras) if x)
    if ok is None and ertek is None:  # üres szöveg
        return KinyertMezo(None, Bizonyossag.HIANYZIK, mezo.megjegyzes), None
    if ok is None and not (szabaly.minimum <= ertek <= szabaly.maximum):
        ok = f"a megengedett tartományon kívül: {szabaly.minimum:g}–{szabaly.maximum:g}"
    if ok:
        return _hibas(mezo.ertek, ok), f"{szabaly.cimke}: érvénytelen érték („{_rovid(mezo.ertek)}”, {ok})"
    return KinyertMezo(ertek, mezo.bizonyossag, megjegyzes), None


def logikai_mezo(mezo: KinyertMezo, cimke: str) -> tuple[KinyertMezo, Optional[str]]:
    if not isinstance(mezo, KinyertMezo):
        mezo = KinyertMezo.from_dict(mezo)
    if mezo.ertek is None or mezo.bizonyossag == Bizonyossag.HIANYZIK:
        return KinyertMezo(None, Bizonyossag.HIANYZIK, mezo.megjegyzes), None
    ertek, ok = logikaiva(mezo.ertek)
    if ok:
        return _hibas(mezo.ertek, ok), f"{cimke}: érvénytelen érték („{_rovid(mezo.ertek)}”, {ok})"
    if ertek is None:
        return KinyertMezo(None, Bizonyossag.HIANYZIK, mezo.megjegyzes), None
    return KinyertMezo(ertek, mezo.bizonyossag, mezo.megjegyzes), None


def felsorolt_mezo(mezo: KinyertMezo, cimke: str, ertekek: tuple[str, ...]) -> tuple[KinyertMezo, Optional[str]]:
    if not isinstance(mezo, KinyertMezo):
        mezo = KinyertMezo.from_dict(mezo)
    if mezo.ertek is None or mezo.bizonyossag == Bizonyossag.HIANYZIK or not str(mezo.ertek).strip():
        return KinyertMezo(None, Bizonyossag.HIANYZIK, mezo.megjegyzes), None
    s = str(mezo.ertek).strip()
    if _JELOLES.search(s):
        return _hibas(mezo.ertek, "formázási jelölést tartalmaz"), f"{cimke}: érvénytelen érték (formázási jelölés)"
    talalat = next((e for e in ertekek if e.lower() == s.lower()), None)
    if talalat is None:
        ok = "nem elfogadott érték"
        return _hibas(mezo.ertek, ok), f"{cimke}: érvénytelen érték („{_rovid(mezo.ertek)}”, elfogadott: {', '.join(ertekek)})"
    return KinyertMezo(talalat, mezo.bizonyossag, mezo.megjegyzes), None


_JELOLES = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>")


def szoveg_mezo(mezo: KinyertMezo) -> KinyertMezo:
    if not isinstance(mezo, KinyertMezo):
        mezo = KinyertMezo.from_dict(mezo)
    if mezo.ertek is None or mezo.bizonyossag == Bizonyossag.HIANYZIK:
        return KinyertMezo(None, Bizonyossag.HIANYZIK, mezo.megjegyzes)
    if isinstance(mezo.ertek, (dict, list, tuple)):
        return _hibas(mezo.ertek, "összetett érték szöveg helyett")
    if _JELOLES.search(str(mezo.ertek)):  # pl. kiszivárgott „<parameter …>” – soha nem kerülhet adatként tovább
        return _hibas(mezo.ertek, "formázási jelölést tartalmaz")
    s = str(mezo.ertek).strip()
    if not s:
        return KinyertMezo(None, Bizonyossag.HIANYZIK, mezo.megjegyzes)
    return KinyertMezo(s, mezo.bizonyossag, mezo.megjegyzes)


# ---------------------------------------------------------------------------
# Teljes adatlap
# ---------------------------------------------------------------------------


def _szoveglista(lista) -> list[str]:
    if lista is None:
        return []
    if not isinstance(lista, (list, tuple)):
        lista = [lista]
    return [str(x).strip() for x in lista if x is not None and str(x).strip()]


def validal_tetel(tetel: RakomanyTetelAdat, elotag: str) -> tuple[RakomanyTetelAdat, list[str]]:
    hibak: list[str] = []
    valtozas = {}
    for nev, szabaly in TETEL_SZAM_MEZOK.items():
        valtozas[nev], hiba = szam_mezo(getattr(tetel, nev), szabaly)
        if hiba:
            hibak.append(f"{elotag}: {hiba}")
    for nev, cimke in TETEL_LOGIKAI_MEZOK.items():
        valtozas[nev], hiba = logikai_mezo(getattr(tetel, nev), cimke)
        if hiba:
            hibak.append(f"{elotag}: {hiba}")
    for nev, (cimke, ertekek) in TETEL_FELSOROLT_MEZOK.items():
        valtozas[nev], hiba = felsorolt_mezo(getattr(tetel, nev), cimke, ertekek)
        if hiba:
            hibak.append(f"{elotag}: {hiba}")
    valtozas["nev"] = szoveg_mezo(tetel.nev)
    return replace(tetel, **valtozas), hibak


def validal(adat: FuvarIgenyAdat) -> tuple[FuvarIgenyAdat, list[str]]:
    """Validált, típushelyes másolat + a talált adathibák magyar nyelvű listája. Kivételt nem dob."""
    hibak: list[str] = []
    valtozas = {}
    for nev, szabaly in FUVAR_SZAM_MEZOK.items():
        valtozas[nev], hiba = szam_mezo(getattr(adat, nev), szabaly)
        if hiba:
            hibak.append(hiba)
    for nev, (cimke, ertekek) in FUVAR_FELSOROLT_MEZOK.items():
        valtozas[nev], hiba = felsorolt_mezo(getattr(adat, nev), cimke, ertekek)
        if hiba:
            hibak.append(hiba)
    kezelt = set(FUVAR_SZAM_MEZOK) | set(FUVAR_FELSOROLT_MEZOK)
    for nev, ertek in vars(adat).items():
        if nev not in kezelt and isinstance(ertek, KinyertMezo):
            valtozas[nev] = szoveg_mezo(ertek)

    tetelek = []
    nyers_tetelek = adat.tetelek if isinstance(adat.tetelek, list) else []
    for i, t in enumerate(nyers_tetelek, start=1):
        elotag = f"{i}. tétel" if len(nyers_tetelek) > 1 else "rakomány"
        if not isinstance(t, RakomanyTetelAdat):
            hibak.append(f"{elotag}: a tétel adatai nem értelmezhetők, kimaradt")
            continue
        uj, t_hibak = validal_tetel(t, elotag)
        tetelek.append(uj)
        hibak += t_hibak
    valtozas["tetelek"] = tetelek
    valtozas["kulonleges_igenyek"] = _szoveglista(adat.kulonleges_igenyek)
    valtozas["altalanos_megjegyzesek"] = _szoveglista(adat.altalanos_megjegyzesek)
    return replace(adat, **valtozas), hibak
