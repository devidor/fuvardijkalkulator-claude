"""Háttérfeldolgozás (előkészítve): új fuvarajánlat-kérések automatikus exportálása Google Sheets-be.

Streamlit nélkül fut, így később egy ütemezett Cloud Run Jobban (Cloud Scheduler), vagy Gmail
push-értesítésre (users.watch → Pub/Sub → Cloud Run) is meghívható – akkor is, ha a Streamlit-alkalmazás
nincs megnyitva. A feldolgozás idempotens: a már exportált leveleket (Gmail-üzenetazonosító alapján)
kihagyja, így többszöri vagy átfedő futás sem okoz duplikációt.

Egy futás (feldolgozási kör):
  1. a legutóbbi N beérkezett levél lekérése (csak olvasás, gmail.readonly),
  2. a fuvarajánlat-kérésnek felismert levelek kiválasztása,
  3. a még nem exportáltak feldolgozása ugyanazzal a kóddal, mint a felületen (`sheets_export.level_exportalasa`).

Parancssor (egy kör):  python -m hatter_feldolgozas
Környezeti változók (titkok – Secret Managerből, soha nem a kódban):
  GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN   – a postafiók offline engedélye
  SHEETS_SPREADSHEET_ID, GCP_SERVICE_ACCOUNT_JSON              – a táblázat és a szolgáltatásfiók
  ANTHROPIC_API_KEY                                            – az AI-kinyerés
  HATTER_LEVELEK_SZAMA (opcionális, alapértelmezés 20)
"""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

import email_extraction as ee
import gmail_client as gc
import gmail_oauth as go
import sheets_client as sc
import sheets_export as sx

NAPLO = logging.getLogger("fuvar_kalkulator.hatter")


@dataclass
class Osszesites:
    exportalt: list[str] = field(default_factory=list)  # fuvarazonosítók
    duplikalt: int = 0
    nem_fuvarkeres: int = 0
    hibak: list[str] = field(default_factory=list)  # csak hibaüzenet, levéltartalom nélkül

    def __str__(self) -> str:
        return (f"exportálva: {len(self.exportalt)}, már exportált: {self.duplikalt}, "
                f"nem fuvarkérés: {self.nem_fuvarkeres}, hiba: {len(self.hibak)}")


def feldolgozasi_kor(gmail_token: str, kliens: sc.SheetsKliens, kinyero: Callable = None, db: int = 20,
                     lista: Callable = None, lekero: Callable = None, csak_fuvarkeres: bool = True) -> Osszesites:
    """Egy feldolgozási kör. Egy levél hibája nem állítja le a többit; Gmail-hitelesítési hibánál megáll."""
    kinyero = kinyero or ee.fuvarigeny_kinyerese
    lista = lista or gc.utolso_levelek
    o = Osszesites()
    kliens.elokeszites()
    exportalt_uzenetek, _ = sx.exportalt_azonositok(kliens)
    for fej in lista(gmail_token, db):
        if csak_fuvarkeres and not fej.fuvar_keres:
            o.nem_fuvarkeres += 1
            continue
        if fej.id in exportalt_uzenetek:
            o.duplikalt += 1
            continue
        try:
            eredmeny = sx.level_exportalasa(gmail_token, fej.id, kliens, kinyero, lekero=lekero)
        except gc.GmailHiba as exc:
            if exc.ujrahitelesites:
                raise
            o.hibak.append(f"{sx.fuvar_azonosito(fej.id)}: {exc}")
            continue
        except (ee.KinyerasiHiba, sx.ExportHiba) as exc:
            o.hibak.append(f"{sx.fuvar_azonosito(fej.id)}: {exc}")
            continue
        if eredmeny.duplikalt and not eredmeny.potolt_tech:
            o.duplikalt += 1
        else:
            o.exportalt.append(eredmeny.fuvar_id)
            exportalt_uzenetek.add(fej.id)
    return o


def _kornyezet(nev: str) -> str:
    ertek = os.environ.get(nev, "").strip()
    if not ertek:
        raise SystemExit(f"Hiányzó környezeti változó: {nev}")
    return ertek


def kornyezetbol_futtatas(post=None) -> Osszesites:
    """Egy kör a környezeti változókban megadott titkokkal (Cloud Run Job / helyi próba)."""
    gmail_konfig = go.OAuthKonfig(_kornyezet("GMAIL_CLIENT_ID"), _kornyezet("GMAIL_CLIENT_SECRET"), "")
    token = go.frissites(gmail_konfig, go.Token("", 0, _kornyezet("GMAIL_REFRESH_TOKEN")),
                         **({"post": post} if post else {}))
    try:
        fiok = json.loads(_kornyezet("GCP_SERVICE_ACCOUNT_JSON"))
    except ValueError as exc:
        raise SystemExit("A GCP_SERVICE_ACCOUNT_JSON nem érvényes JSON.") from exc
    konfig = sc.konfig_betoltese({"spreadsheet_id": _kornyezet("SHEETS_SPREADSHEET_ID")}, fiok)
    if not konfig:
        raise SystemExit("Hiányos Google Sheets-beállítás (spreadsheet_id / szolgáltatásfiók).")
    kliens = sc.SheetsKliens(konfig.spreadsheet_id, sc.munkamenet(konfig))
    db = int(os.environ.get("HATTER_LEVELEK_SZAMA", "20") or 20)
    return feldolgozasi_kor(token.access_token, kliens, db=db)


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        osszesites = kornyezetbol_futtatas()
    except (go.OAuthHiba, gc.GmailHiba, sc.SheetsHiba) as exc:
        NAPLO.error("A feldolgozási kör nem futott le: %s", exc)
        return 1
    NAPLO.info("Feldolgozási kör kész – %s", osszesites)
    for hiba in osszesites.hibak:
        NAPLO.warning("%s", hiba)
    return 0


if __name__ == "__main__":
    sys.exit(main())
