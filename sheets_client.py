"""Google Sheets API (v4) – a fuvarajánlat-kérések táblázatának olvasása és írása.

Streamlit-független modul. Hitelesítés: Google Cloud **szolgáltatásfiók** (service account), csak
`spreadsheets` jogosultsággal; a táblázatot a szolgáltatásfiók e-mail-címével kell megosztani
(Szerkesztő). A kulcs a Streamlit Secretsben van (`[gcp_service_account]`), a táblázat azonosítója
konfigurálható (`[sheets] spreadsheet_id`). A HTTP-munkamenet cserélhető (tesztek).

A Gmail olvasási jogosultságát ez a modul nem érinti.
"""

from __future__ import annotations

import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Mapping, Optional, Protocol

import requests

SCOPES = ("https://www.googleapis.com/auth/spreadsheets",)
API = "https://sheets.googleapis.com/v4/spreadsheets"
IDOKORLAT_S = 20

FO_LAP = "Fuvarajánlat-kérések"
TECH_LAP = "Technikai adatok"

# A fő munkalap oszlopai – A–I sorrend a specifikáció szerint, J: stabil technikai kulcs.
FO_FEJLEC = [
    "Darabszám", "Hosszúság (cm)", "Szélesség (cm)", "Magasság (cm)", "Egység tömege (kg)",
    "Felrakó irányítószám", "Felrakó település", "Lerakó irányítószám", "Lerakó település",
    "Fuvarazonosító",
]
TECH_FEJLEC = [
    "Fuvarazonosító", "Gmail-üzenetazonosító", "Beérkezés időpontja", "Exportálás időpontja",
    "Feldolgozási állapot", "Hiányzó adatok", "Ellenőrzendő adatok", "Felrakó ország (AI)",
    "Lerakó ország (AI)", "Megjegyzés",
]
VILAGOSKEK = {"red": 0.812, "green": 0.886, "blue": 0.953}
VILAGOSZOLD = {"red": 0.851, "green": 0.918, "blue": 0.827}
SZURKE = {"red": 0.906, "green": 0.906, "blue": 0.906}
SZOVEG_OSZLOPOK = (5, 7)  # F és H: irányítószám → szövegformátum (a kezdő nullák megmaradnak)


class SheetsHiba(Exception):
    """Sikertelen Sheets-hívás; az üzenet a felhasználónak szól, titkot nem tartalmaz."""


@dataclass(frozen=True)
class SheetsKonfig:
    spreadsheet_id: str
    szolgaltatasfiok: dict = field(repr=False)
    engedelyezett_cimek: tuple[str, ...] = ()

    @property
    def url(self) -> str:
        return f"https://docs.google.com/spreadsheets/d/{self.spreadsheet_id}/edit"

    @property
    def szolgaltatasfiok_cim(self) -> str:
        return str(self.szolgaltatasfiok.get("client_email", ""))


def konfig_betoltese(sheets_titkok: Optional[Mapping], szolgaltatasfiok: Optional[Mapping]) -> Optional[SheetsKonfig]:
    """`[sheets]` (spreadsheet_id, opcionálisan engedelyezett_cimek) + `[gcp_service_account]`."""
    try:
        if not sheets_titkok or not szolgaltatasfiok:
            return None
        azonosito = str(sheets_titkok.get("spreadsheet_id", "") or "").strip()
        fiok = {str(k): v for k, v in dict(szolgaltatasfiok).items()}
        if not azonosito or not fiok.get("client_email") or not fiok.get("private_key"):
            return None
        cimek = sheets_titkok.get("engedelyezett_cimek") or ()
        if isinstance(cimek, str):
            cimek = [cimek]
        return SheetsKonfig(azonosito, fiok, tuple(str(c).strip().lower() for c in cimek if str(c).strip()))
    except (AttributeError, TypeError, ValueError):
        return None


class Munkamenet(Protocol):
    def request(self, method: str, url: str, **kwargs) -> requests.Response: ...


def munkamenet(konfig: SheetsKonfig) -> Munkamenet:
    """Hitelesített HTTP-munkamenet a szolgáltatásfiókkal (a token frissítését a google-auth végzi)."""
    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
    except ImportError as exc:  # pragma: no cover - telepítési hiba
        raise SheetsHiba("A google-auth csomag nincs telepítve (requirements.txt).") from exc
    try:
        hitelesites = service_account.Credentials.from_service_account_info(konfig.szolgaltatasfiok, scopes=SCOPES)
    except (ValueError, KeyError) as exc:
        raise SheetsHiba("A szolgáltatásfiók kulcsa hibás a Streamlit Secretsben ([gcp_service_account]).") from exc
    return AuthorizedSession(hitelesites)


class _Kereskorlat(Exception):
    pass


def _cella(ertek) -> dict:
    """Cellaérték a Sheets API-nak: a szöveg szöveg marad (irányítószám kezdő nullával), a szám szám."""
    if ertek is None or ertek == "":
        return {}
    if isinstance(ertek, bool):
        return {"userEnteredValue": {"boolValue": ertek}}
    if isinstance(ertek, (int, float)):
        return {"userEnteredValue": {"numberValue": ertek}}
    return {"userEnteredValue": {"stringValue": str(ertek)}}


def _tartomany(lap: str, cellak: str) -> str:
    return urllib.parse.quote(f"'{lap}'!{cellak}", safe="")


UJRAPROBALAS_VARAKOZAS = (1.0, 3.0)  # 429 (kéréskorlát) esetén ennyi másodperc után próbálja újra


class SheetsKliens:
    """`elokeszitve`/`lap_idk`: a munkamenetben már ellenőrzött táblázatnál az előkészítő olvasások kimaradnak."""

    def __init__(self, spreadsheet_id: str, session: Munkamenet, elokeszitve: bool = False,
                 lap_idk: Optional[dict[str, int]] = None):
        self.spreadsheet_id = spreadsheet_id
        self.session = session
        self._elokeszitve = elokeszitve
        self.lap_idk: Optional[dict[str, int]] = dict(lap_idk) if lap_idk else None
        self.hivasok = 0  # mérés: elküldött Sheets-kérések száma

    # -- HTTP ----------------------------------------------------------------------------------
    def _hivas(self, metodus: str, utvonal: str, **kwargs) -> dict:
        """429 (kéréskorlát) esetén legfeljebb kétszer újrapróbálja – ilyenkor a kérés biztosan nem hajtódott
        végre, így írásnál sem okoz duplikációt. Más hibánál nem próbál újra (egy esetleg már végrehajtott
        írás megismétlése duplikálna); a következő exportálást a duplikációszűrés teszi biztonságossá."""
        for varakozas in (*UJRAPROBALAS_VARAKOZAS, None):
            try:
                return self._egy_hivas(metodus, utvonal, **kwargs)
            except _Kereskorlat as exc:
                if varakozas is None:
                    raise SheetsHiba("A Google Sheets API kéréskorlátja elérve – próbálja újra kicsit később.") from exc
                time.sleep(varakozas)
        raise AssertionError("nem érhető el")  # pragma: no cover

    def _egy_hivas(self, metodus: str, utvonal: str, **kwargs) -> dict:
        url = f"{API}/{self.spreadsheet_id}{utvonal}"
        self.hivasok += 1
        try:
            valasz = self.session.request(metodus, url, timeout=IDOKORLAT_S, **kwargs)
        except requests.RequestException as exc:
            raise SheetsHiba("Nem sikerült elérni a Google Sheets szolgáltatást (hálózati hiba).") from exc
        except Exception as exc:  # pl. google.auth.exceptions.RefreshError
            if type(exc).__name__ == "RefreshError":
                raise SheetsHiba("A szolgáltatásfiók hitelesítése nem sikerült – ellenőrizze a kulcsot a "
                                 "Streamlit Secretsben, és hogy a Google Sheets API engedélyezve van-e.") from exc
            raise
        if valasz.status_code == 200:
            try:
                return valasz.json() if valasz.content else {}
            except ValueError as exc:
                raise SheetsHiba("A Google Sheets érvénytelen választ adott.") from exc
        try:
            uzenet = str((valasz.json().get("error") or {}).get("message", ""))[:300]
        except (ValueError, AttributeError):
            uzenet = ""
        if valasz.status_code == 403:
            raise SheetsHiba("A Google Sheets megtagadta a hozzáférést – ossza meg a táblázatot a szolgáltatásfiók "
                             "e-mail-címével (Szerkesztő), és ellenőrizze, hogy a Google Sheets API engedélyezve van."
                             + (f" ({uzenet})" if uzenet else ""))
        if valasz.status_code == 404:
            raise SheetsHiba("A táblázat nem található – ellenőrizze a spreadsheet_id értékét a Streamlit Secretsben.")
        if valasz.status_code == 429:
            raise _Kereskorlat()
        raise SheetsHiba(f"A Google Sheets hibát adott vissza (HTTP {valasz.status_code})"
                         + (f": {uzenet}" if uzenet else "."))

    # -- Előkészítés --------------------------------------------------------------------------
    def lapok(self) -> dict[str, int]:
        adat = self._hivas("GET", "", params={"fields": "sheets.properties(sheetId,title)"})
        self.lap_idk = {s["properties"]["title"]: s["properties"]["sheetId"] for s in adat.get("sheets", [])}
        return dict(self.lap_idk)

    @property
    def elokeszitve(self) -> bool:
        return self._elokeszitve

    def ertekek(self, lap: str, cellak: str) -> list[list]:
        adat = self._hivas("GET", f"/values/{_tartomany(lap, cellak)}",
                           params={"valueRenderOption": "UNFORMATTED_VALUE"})
        return adat.get("values", [])

    def elokeszites(self) -> None:
        """A két munkalap, a fejlécek és a formázás létrehozása, ha még nincsenek meg (idempotens)."""
        if self._elokeszitve:
            return
        lapok = self.lapok()
        hianyzo = [lap for lap in (FO_LAP, TECH_LAP) if lap not in lapok]
        if hianyzo:
            self._hivas("POST", ":batchUpdate", json={"requests": [
                {"addSheet": {"properties": {"title": lap}}} for lap in hianyzo]})
            lapok = self.lapok()
        for lap, fejlec in ((FO_LAP, FO_FEJLEC), (TECH_LAP, TECH_FEJLEC)):
            if not self.ertekek(lap, "A1:J1"):
                self._hivas("PUT", f"/values/{_tartomany(lap, 'A1:J1')}", params={"valueInputOption": "RAW"},
                            json={"values": [fejlec]})
                self._hivas("POST", ":batchUpdate", json={"requests": self._formazas(lapok[lap], lap == FO_LAP)})
        self._elokeszitve = True

    @staticmethod
    def _formazas(lap_id: int, fo: bool) -> list[dict]:
        def fejlec_szin(kezdo: int, veg: int, szin: dict) -> dict:
            return {"repeatCell": {
                "range": {"sheetId": lap_id, "startRowIndex": 0, "endRowIndex": 1,
                          "startColumnIndex": kezdo, "endColumnIndex": veg},
                "cell": {"userEnteredFormat": {"backgroundColor": szin, "textFormat": {"bold": True}}},
                "fields": "userEnteredFormat(backgroundColor,textFormat)"}}

        keresek = [{"updateSheetProperties": {"properties": {"sheetId": lap_id, "gridProperties": {"frozenRowCount": 1}},
                                              "fields": "gridProperties.frozenRowCount"}}]
        if fo:
            keresek += [fejlec_szin(0, 5, VILAGOSKEK), fejlec_szin(5, 9, VILAGOSZOLD), fejlec_szin(9, 10, SZURKE)]
            keresek += [{"repeatCell": {
                "range": {"sheetId": lap_id, "startRowIndex": 1, "startColumnIndex": o, "endColumnIndex": o + 1},
                "cell": {"userEnteredFormat": {"numberFormat": {"type": "TEXT"}}},
                "fields": "userEnteredFormat.numberFormat"}} for o in SZOVEG_OSZLOPOK]
        else:
            keresek.append(fejlec_szin(0, len(TECH_FEJLEC), SZURKE))
        return keresek

    # -- Olvasás / írás ------------------------------------------------------------------------
    def fo_sorok(self) -> list[list]:
        return self.ertekek(FO_LAP, "A2:J")

    def tech_sorok(self) -> list[list]:
        return self.ertekek(TECH_LAP, "A2:J")

    def mindket_lap(self) -> tuple[list[list], list[list]]:
        """A fő és a technikai lap adatsorai egyetlen kéréssel (values:batchGet)."""
        adat = self._hivas("GET", "/values:batchGet", params={
            "ranges": [f"'{FO_LAP}'!A2:J", f"'{TECH_LAP}'!A2:J"], "valueRenderOption": "UNFORMATTED_VALUE"})
        tartomanyok = adat.get("valueRanges") or [{}, {}]
        tartomanyok += [{}] * (2 - len(tartomanyok))
        return tartomanyok[0].get("values", []), tartomanyok[1].get("values", [])

    def atomikus_hozzaadas(self, fo_sorok: list[list], tech_sorok: list[list]) -> None:
        """A fő és a technikai sorok írása EGY batchUpdate-tel: vagy mind bekerül, vagy egyik sem
        (a Sheets API a batchUpdate kéréseit atomikusan hajtja végre) – félig exportált levél nem marad."""
        if not fo_sorok and not tech_sorok:
            return
        if not self.lap_idk or FO_LAP not in self.lap_idk or TECH_LAP not in self.lap_idk:
            self.lapok()
        keresek = []
        for lap, sorok in ((FO_LAP, fo_sorok), (TECH_LAP, tech_sorok)):
            if sorok:
                keresek.append({"appendCells": {"sheetId": self.lap_idk[lap], "fields": "userEnteredValue",
                                                "rows": [{"values": [_cella(c) for c in sor]} for sor in sorok]}})
        self._hivas("POST", ":batchUpdate", json={"requests": keresek})

    def hozzaadas(self, lap: str, sorok: list[list]) -> None:
        if not sorok:
            return
        self._hivas("POST", f"/values/{_tartomany(lap, 'A1:J1')}:append",
                    params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                    json={"values": sorok})
