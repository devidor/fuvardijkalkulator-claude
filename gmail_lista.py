"""Az AI e-mail-feldolgozás levéllistájának logikája – Streamlit-független, tesztelhető.

Dátumszűrés (magyar időzóna), feldolgozási állapotok és a kijelölés kezelése. A Gmail-hívásokat a
`gmail_client`, a táblázatot a `sheets_export` végzi; ez a modul csak a felület döntéseit tartalmazza.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from gmail_client import BUDAPEST

IDOSZAK_MA = "Ma"
IDOSZAK_TEGNAP = "Tegnap"
IDOSZAK_7 = "Utolsó 7 nap"
IDOSZAK_30 = "Utolsó 30 nap"
IDOSZAK_OSSZES = "Összes levél"
IDOSZAK_EGYENI = "Egyéni"
IDOSZAKOK = (IDOSZAK_MA, IDOSZAK_TEGNAP, IDOSZAK_7, IDOSZAK_30, IDOSZAK_OSSZES, IDOSZAK_EGYENI)
ALAP_IDOSZAK = IDOSZAK_7

OLDALMERET = 50  # ennyi levél fejléce töltődik le egyszerre (a törzs csak megnyitáskor / exportáláskor)

ALLAPOT_UJ = "Új"
ALLAPOT_EXPORTALVA = "Exportálva"


def ma_budapest(most: Optional[datetime] = None) -> date:
    return (most or datetime.now(BUDAPEST)).astimezone(BUDAPEST).date()


def idoszak_tartomany(idoszak: Optional[str], ma: date, egyeni_tol: Optional[date] = None,
                      egyeni_ig: Optional[date] = None) -> tuple[Optional[date], Optional[date]]:
    """(kezdő nap, befejező nap), mindkettő a nap egészét jelenti; (None, None) = összes levél."""
    if idoszak == IDOSZAK_MA:
        return ma, ma
    if idoszak == IDOSZAK_TEGNAP:
        return ma - timedelta(days=1), ma - timedelta(days=1)
    if idoszak == IDOSZAK_30:
        return ma - timedelta(days=29), ma
    if idoszak == IDOSZAK_OSSZES:
        return None, None
    if idoszak == IDOSZAK_EGYENI:
        tol, ig = egyeni_tol, egyeni_ig
        if tol and ig and tol > ig:
            tol, ig = ig, tol
        return tol, ig
    return ma - timedelta(days=6), ma  # alapértelmezés: utolsó 7 nap (a mai nappal együtt)


def tartomany_cimke(tol: Optional[date], ig: Optional[date]) -> str:
    if not tol and not ig:
        return "összes levél"
    f = lambda d: d.strftime("%Y.%m.%d.") if d else "…"  # noqa: E731
    return f(tol) if tol == ig else f"{f(tol)} – {f(ig)}"


def allapot(gmail_id: str, index: Optional[dict[str, str]]) -> str:
    """A levél feldolgozási állapota a táblázat technikai lapja alapján."""
    if index is None:
        return "–"  # a táblázat nincs beállítva / nem olvasható
    if gmail_id not in index:
        return ALLAPOT_UJ
    tabla_allapot = index[gmail_id]
    return ALLAPOT_EXPORTALVA if tabla_allapot in ("", "Feldolgozható") else tabla_allapot


@dataclass
class Szamok:
    talalat: int
    kivalasztva: int
    exportalva: int
    var: int


def szamok(idk: list[str], kijelolt: set[str], index: Optional[dict[str, str]]) -> Szamok:
    exportalva = sum(1 for i in idk if index and i in index)
    return Szamok(len(idk), len(kijelolt), exportalva, len(idk) - exportalva)


def nem_exportaltak(idk: list[str], index: Optional[dict[str, str]]) -> set[str]:
    return {i for i in idk if not index or i not in index}


def oldal_idk(idk: list[str], oldal: int, meret: int = OLDALMERET) -> list[str]:
    return idk[oldal * meret:(oldal + 1) * meret]


def oldalak_szama(osszes: int, meret: int = OLDALMERET) -> int:
    return max(1, -(-osszes // meret))


@dataclass
class TablaValtozas:
    kijelolt: set[str]
    megnyitott: Optional[str]
    valtozott: bool = False
    megnyitott_ujra: bool = field(default=False)


def tabla_szerkesztes(szerkesztett_sorok: dict, oldal_azonositok: list[str], kijelolt: set[str],
                      megnyitott: Optional[str]) -> TablaValtozas:
    """A táblázat (st.data_editor) módosításainak alkalmazása: „Kiválasztás” és „Megnyitás” oszlop."""
    uj = set(kijelolt)
    uj_megnyitott = megnyitott
    for sor, valtozas in (szerkesztett_sorok or {}).items():
        try:
            uid = oldal_azonositok[int(sor)]
        except (IndexError, ValueError):
            continue
        if "Kiválasztás" in valtozas:
            (uj.add(uid) if valtozas["Kiválasztás"] else uj.discard(uid))
        if "Megnyitás" in valtozas:
            if valtozas["Megnyitás"]:
                uj_megnyitott = uid
            elif uj_megnyitott == uid:
                uj_megnyitott = None
    return TablaValtozas(uj, uj_megnyitott, valtozott=(uj != kijelolt or uj_megnyitott != megnyitott))
