"""Gmail API – csak olvasás: utolsó levelek, egy levél szövege, fuvarajánlat-kérések felismerése.

Streamlit-független modul. Kizárólag GET kéréseket küld a Gmail API-nak (`gmail.readonly`):
levelet nem küld, nem módosít, nem töröl, címkét sem állít. A HTTP-hívást végző függvény
paraméterként cserélhető (tesztek).

A levelek tartalma adat: a modul nem értelmezi utasításként, és az AI-modulnak csak a kiválasztott
levél tárgyát és szöveges törzsét adja tovább (`ai_bemenet`), fejléceket, címzetteket, mellékleteket nem.
"""

from __future__ import annotations

import base64
import html
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from html.parser import HTMLParser
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import requests

API = "https://gmail.googleapis.com/gmail/v1/users/me"
IDOKORLAT_S = 20
LEVELEK_SZAMA = 10
PARHUZAMOS_LEKERES = 8  # egyszerre futó Gmail-kérések (a kvóta 250 egység/s; egy get 5 egység)
MAX_AI_HOSSZ = 8000  # az AI-modul is ennyit dolgoz fel (email_extraction.MAX_LEVEL_HOSSZ)
FELISMERESI_KUSZOB = 4
MIN_JELEK = 2  # legalább ennyi különböző jel kell (pl. egy hírlevél „szállítás” szava kevés)

Get = Callable[..., requests.Response]


class GmailHiba(Exception):
    """Sikertelen Gmail-hívás. `ujrahitelesites`: a token érvénytelen, újra kell csatlakoztatni."""

    def __init__(self, uzenet: str, ujrahitelesites: bool = False):
        super().__init__(uzenet)
        self.ujrahitelesites = ujrahitelesites


@dataclass
class LevelFej:
    id: str
    felado: str
    targy: str
    datum: str
    kivonat: str
    pontszam: int = 0
    indokok: list[str] = field(default_factory=list)
    erkezes_ms: int = 0  # a Gmail internalDate-je (a beérkezés időpontja, ms)

    @property
    def fuvar_keres(self) -> bool:
        # Az országkódos viszonylat (pl. „SK-934 01 Levice – PT-2950 Palmela”) önmagában is erős jel:
        # a továbbított ajánlatkérések tárgyában gyakran csak ez szerepel.
        if VISZONYLAT_JEL in self.indokok:
            return True
        return self.pontszam >= FELISMERESI_KUSZOB and len(self.indokok) >= MIN_JELEK


@dataclass
class Level:
    id: str
    felado: str
    targy: str
    datum: str
    szoveg: str
    mellekletek: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def _get(get: Get, utvonal: str, token: str, params: Optional[dict] = None) -> dict:
    try:
        valasz = get(f"{API}/{utvonal}", headers={"Authorization": f"Bearer {token}"}, params=params or {},
                     timeout=IDOKORLAT_S)
    except requests.RequestException as exc:
        raise GmailHiba("Nem sikerült elérni a Gmail szolgáltatást (hálózati hiba).") from exc
    if valasz.status_code == 401:
        raise GmailHiba("A Gmail-kapcsolat lejárt vagy visszavonták – csatlakoztassa újra a fiókot.", True)
    if valasz.status_code == 403:
        raise GmailHiba("A Gmail megtagadta a hozzáférést (hiányzó olvasási jogosultság vagy kikapcsolt Gmail API).",
                        True)
    if valasz.status_code == 404:
        raise GmailHiba("A levél nem található (időközben törölhették).")
    if valasz.status_code == 429:
        raise GmailHiba("A Gmail API kéréskorlátja elérve – próbálja újra kicsit később.")
    if valasz.status_code != 200:
        raise GmailHiba(f"A Gmail API hibát adott vissza ({valasz.status_code}).")
    try:
        return valasz.json()
    except ValueError as exc:
        raise GmailHiba("A Gmail API érvénytelen választ adott.") from exc


def profil_cim(token: str, get: Get = requests.get) -> str:
    """A csatlakoztatott postafiók e-mail-címe."""
    return str(_get(get, "profile", token).get("emailAddress", ""))


def _fejlec(fejlecek: list[dict], nev: str) -> str:
    for f in fejlecek or []:
        if str(f.get("name", "")).lower() == nev.lower():
            return str(f.get("value", ""))
    return ""


def _fej_letrehozasa(adat: dict, alap_id: str) -> LevelFej:
    fejlecek = (adat.get("payload") or {}).get("headers") or []
    try:
        erkezes_ms = int(adat.get("internalDate") or 0)
    except (TypeError, ValueError):
        erkezes_ms = 0
    fej = LevelFej(
        id=str(adat.get("id", alap_id)),
        felado=_fejlec(fejlecek, "From"),
        targy=_fejlec(fejlecek, "Subject"),
        datum=_fejlec(fejlecek, "Date"),
        kivonat=html.unescape(str(adat.get("snippet", ""))),
        erkezes_ms=erkezes_ms,
    )
    fej.pontszam, fej.indokok = fuvar_keres_pontszam(fej.targy, fej.kivonat)
    return fej


def fejlec_lekerese(token: str, level_id: str, get: Get = requests.get) -> LevelFej:
    """Egy levél fejléce (feladó, tárgy, dátum, kivonat) – a törzs letöltése nélkül."""
    adat = _get(get, f"messages/{level_id}", token,
                {"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"],
                 "fields": "id,internalDate,snippet,payload/headers"})
    return _fej_letrehozasa(adat, level_id)


def fejlecek_lekerese(token: str, level_idk: list[str], get: Get = requests.get,
                      max_parhuzamos: int = PARHUZAMOS_LEKERES) -> list[LevelFej]:
    """Több levél fejléce párhuzamosan (a sorrend megmarad). Csak olvasás; egymástól független kérések."""
    if not level_idk:
        return []
    with ThreadPoolExecutor(max_workers=min(max_parhuzamos, len(level_idk)), thread_name_prefix="gmail") as vegrehajto:
        return list(vegrehajto.map(lambda i: fejlec_lekerese(token, i, get), level_idk))


def utolso_levelek(token: str, db: int = LEVELEK_SZAMA, get: Get = requests.get) -> list[LevelFej]:
    """A beérkezett levelek közül a legutóbbi `db` darab (fejléc + kivonat), felismerési pontszámmal."""
    lista = _get(get, "messages", token, {"maxResults": db, "labelIds": "INBOX"})
    idk = [str(e["id"]) for e in (lista.get("messages") or [])[:db]]
    return fejlecek_lekerese(token, idk, get)


# ---------------------------------------------------------------------------
# Szűrt, lapozott lista (dátumszűrés már a Gmail-lekérdezésben, magyar időzóna szerint)
# ---------------------------------------------------------------------------

BUDAPEST = ZoneInfo("Europe/Budapest")
AZONOSITO_OLDALMERET = 500  # messages.list maximuma – csak azonosítók, ezért olcsó
MAX_AZONOSITO = 5000  # biztonsági korlát egy szűrés találataira


def lekerdezes(tol: Optional[date] = None, ig: Optional[date] = None) -> str:
    """Gmail-keresőkifejezés dátumtartományra (mindkét határ a nap egésze, Europe/Budapest szerint).

    Az `after:`/`before:` epoch másodpercet kap, így a nap határa pontosan a magyar éjfél.
    """
    reszek = []
    if tol:
        reszek.append(f"after:{int(datetime.combine(tol, time.min, BUDAPEST).timestamp())}")
    if ig:
        reszek.append(f"before:{int(datetime.combine(ig + timedelta(days=1), time.min, BUDAPEST).timestamp())}")
    return " ".join(reszek)


@dataclass
class AzonositoLista:
    idk: list[str]
    csonkolt: bool = False  # több találat volt, mint MAX_AZONOSITO


def azonositok_lekerese(token: str, q: str = "", get: Get = requests.get,
                        korlat: int = MAX_AZONOSITO) -> AzonositoLista:
    """A szűrésnek megfelelő összes beérkezett levél azonosítója (újabbak elöl), fejléc és törzs nélkül."""
    idk: list[str] = []
    oldal_token = None
    while True:
        params = {"labelIds": "INBOX", "maxResults": AZONOSITO_OLDALMERET, "fields": "messages/id,nextPageToken"}
        if q:
            params["q"] = q
        if oldal_token:
            params["pageToken"] = oldal_token
        valasz = _get(get, "messages", token, params)
        idk += [str(m["id"]) for m in valasz.get("messages") or []]
        oldal_token = valasz.get("nextPageToken")
        if not oldal_token:
            return AzonositoLista(idk[:korlat])
        if len(idk) >= korlat:
            return AzonositoLista(idk[:korlat], csonkolt=True)


def datum_szoveg(erkezes_ms: int) -> str:
    """„2026.12.07. 08:15” – magyar időzóna szerint."""
    if not erkezes_ms:
        return ""
    return datetime.fromtimestamp(erkezes_ms / 1000, BUDAPEST).strftime("%Y.%m.%d. %H:%M")


def level_lekerese(token: str, level_id: str, get: Get = requests.get) -> Level:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", level_id or ""):
        raise GmailHiba("Érvénytelen levélazonosító.")
    adat = _get(get, f"messages/{level_id}", token, {"format": "full"})
    payload = adat.get("payload") or {}
    fejlecek = payload.get("headers") or []
    mellekletek: list[str] = []
    return Level(
        id=str(adat.get("id", level_id)),
        felado=_fejlec(fejlecek, "From"),
        targy=_fejlec(fejlecek, "Subject"),
        datum=_fejlec(fejlecek, "Date"),
        szoveg=torzs_szovege(payload, mellekletek),
        mellekletek=mellekletek,
    )


# ---------------------------------------------------------------------------
# Levéltörzs
# ---------------------------------------------------------------------------


def _b64(adat: str) -> str:
    try:
        nyers = base64.urlsafe_b64decode(adat + "=" * (-len(adat) % 4))
    except (ValueError, TypeError):
        return ""
    return nyers.decode("utf-8", errors="replace")


class _HtmlSzoveg(HTMLParser):
    _BLOKK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.reszek: list[str] = []
        self._kihagy = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._kihagy += 1
        elif tag in self._BLOKK:
            self.reszek.append("\n")
        elif tag in ("td", "th"):
            self.reszek.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self._kihagy:
            self._kihagy -= 1
        elif tag in self._BLOKK:
            self.reszek.append("\n")

    def handle_data(self, data):
        if not self._kihagy:
            self.reszek.append(data)


def html_szovegge(forras: str) -> str:
    p = _HtmlSzoveg()
    p.feed(forras)
    p.close()
    szoveg = "".join(p.reszek)
    szoveg = re.sub(r"[ \t\xa0]+", " ", szoveg)
    return re.sub(r"\n\s*\n+", "\n\n", szoveg).strip()


def torzs_szovege(payload: dict, mellekletek: Optional[list[str]] = None) -> str:
    """A levél olvasható szövege: text/plain előnyben, különben a HTML-rész szövege.

    A mellékleteket nem tölti le és nem dolgozza fel, csak a nevüket gyűjti (tájékoztatásul).
    """
    sima: list[str] = []
    htmlek: list[str] = []

    def bejar(resz: dict) -> None:
        mime = str(resz.get("mimeType", "")).lower()
        fajlnev = resz.get("filename") or ""
        torzs = resz.get("body") or {}
        if fajlnev or torzs.get("attachmentId"):
            if mellekletek is not None and fajlnev:
                mellekletek.append(fajlnev)
            return
        if mime == "text/plain" and torzs.get("data"):
            sima.append(_b64(torzs["data"]))
        elif mime == "text/html" and torzs.get("data"):
            htmlek.append(_b64(torzs["data"]))
        for al in resz.get("parts") or []:
            bejar(al)

    bejar(payload or {})
    if any(s.strip() for s in sima):
        szoveg = "\n\n".join(s for s in sima if s.strip())
    else:
        szoveg = "\n\n".join(html_szovegge(h) for h in htmlek)
    return szoveg.replace("\r\n", "\n").strip()


def ai_bemenet(level: Level, max_hossz: int = MAX_AI_HOSSZ) -> str:
    """Az AI-modulnak átadott tartalom: csak a tárgy és a szöveges törzs (feladó, címzettek nélkül)."""
    szoveg = f"Tárgy: {level.targy.strip()}\n\n{level.szoveg.strip()}" if level.targy.strip() else level.szoveg.strip()
    return szoveg[:max_hossz]


# ---------------------------------------------------------------------------
# Fuvarajánlat-kérés felismerése (kulcsszavas, AI-hívás nélkül)
# ---------------------------------------------------------------------------


def _ekezet_nelkul(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


# (minta, súly, felirat) – a minták ékezet nélküli kisbetűs szövegre illeszkednek.
VISZONYLAT_JEL = "viszonylat (ország-irányítószám)"
# Országkód + irányítószám (SK-934 01, AT-2320, PT-4470-640, D 80331), majd elválasztó (–, -, →, >, „/”),
# majd még egy országkódos irányítószám.
_IRSZ = r"\b[a-z]{1,2}\s?-\s?\d{2,5}(?:[ -]\d{2,4})?\b"
_VISZONYLAT = _IRSZ + r"[^\n]{0,60}?\s(?:-|–|—|->|→|>|/)\s[^\n]{0,20}?" + _IRSZ

_JELEK: tuple[tuple[str, int, str], ...] = (
    (_VISZONYLAT, 3, VISZONYLAT_JEL),
    (r"ajanlat\w*kere|arajanlat|quotation|request for quote|\brfq\b|angebot\w*|preisanfrage|anfrage", 2, "ajánlatkérés"),
    (r"fuvar\w*|szallit\w*|transport\w*|shipment|spedition|freight|haulage|fracht", 2, "fuvar/szállítás"),
    (r"raklap|paletta|pallet|palette|\bepal\b|\beur-?\s?pal", 2, "raklap"),
    (r"\bldm\b|rakomanymeter|loading met|lademeter", 2, "LDM"),
    (r"felrak\w*|lerak\w*|loading|unloading|pick-?up|delivery|beladung|entladung|abholung|zustellung", 1, "fel-/lerakás"),
    (r"\bftl\b|\bltl\b|komplett|reszrakomany|groupage|teilladung|komplettladung|full truck", 1, "FTL/LTL"),
    (r"\b\d{2,4}\s?[x×*]\s?\d{2,4}\b", 1, "méret"),
    (r"\b\d[\d .]*\s?(kg|t|tonna)\b", 1, "tömeg"),
    (r"\b(kamion|ponyvas|mega|potkocsi|truck|trailer|lkw|sattel)\w*", 1, "jármű"),
)


def fuvar_keres_pontszam(targy: str, szoveg: str) -> tuple[int, list[str]]:
    """Egyszerű, magyarázható pontozás: a tárgyban talált jel duplán számít."""
    t, s = _ekezet_nelkul(targy or ""), _ekezet_nelkul(szoveg or "")
    pont, indokok = 0, []
    for minta, suly, felirat in _JELEK:
        talalat_t, talalat_s = re.search(minta, t), re.search(minta, s)
        if talalat_t or talalat_s:
            pont += suly * (2 if talalat_t else 1)
            indokok.append(felirat)
    return pont, indokok
