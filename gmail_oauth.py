"""Gmail OAuth 2.0 – szerveroldali engedélyezési kód folyamat (authorization code + PKCE).

Streamlit-független modul: a HTTP-hívást végző függvény paraméterként cserélhető (tesztek).

Biztonsági elvek
- Kizárólag a `gmail.readonly` jogosultságot kéri, és a tokencserénél ellenőrzi, hogy a Google
  nem adott-e ennél bővebb (pl. küldési/módosítási) jogot – ha igen, a tokent visszavonja.
- A `state` egyszer használatos, 10 percig érvényes véletlen érték; a hozzá tartozó PKCE-ellenőrző
  (code_verifier) csak a szerver memóriájában van, a böngészőbe sosem kerül. Ismeretlen, lejárt vagy
  már felhasznált `state` esetén a visszairányítás elutasításra kerül (CSRF-védelem).
- A tokenek nem kerülnek lemezre, gyorsítótárba vagy naplóba: az alkalmazás csak az adott
  felhasználói munkamenet (Streamlit session) memóriájában tartja őket. A `Token` és az `OAuthKonfig`
  `repr`-je nem tartalmazza a titkos értékeket.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional

import requests

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
IDOKORLAT_S = 15
STATE_ERVENYES_S = 600
LEJARAT_TURES_S = 60  # ennyivel a tényleges lejárat előtt már lejártnak tekintjük

# Bármelyik ilyen jogosultság megjelenése a tokenben azt jelenti, hogy nem csak olvasási jogot kaptunk.
_IRASI_JOGOK = (
    "https://mail.google.com/",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.insert",
    "https://www.googleapis.com/auth/gmail.labels",
    "https://www.googleapis.com/auth/gmail.settings.basic",
    "https://www.googleapis.com/auth/gmail.settings.sharing",
)

Post = Callable[..., requests.Response]


class OAuthHiba(Exception):
    """Sikertelen hitelesítés; az üzenet a felhasználónak szól, titkot nem tartalmaz."""


@dataclass(frozen=True)
class OAuthKonfig:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str


def konfig_betoltese(gmail_titkok: Optional[Mapping]) -> Optional[OAuthKonfig]:
    """A Streamlit Secrets `[gmail]` szakaszából; hiányos beállításnál None."""
    if not gmail_titkok:
        return None
    try:
        adatok = {k: str(gmail_titkok.get(k, "") or "").strip() for k in ("client_id", "client_secret", "redirect_uri")}
    except AttributeError:
        return None
    if not all(adatok.values()):
        return None
    return OAuthKonfig(**adatok)


@dataclass(frozen=True)
class Token:
    access_token: str = field(repr=False)
    lejarat: float  # epoch másodperc
    refresh_token: Optional[str] = field(default=None, repr=False)
    scope: str = SCOPE

    def lejart(self, most: Optional[float] = None) -> bool:
        return (most if most is not None else time.time()) >= self.lejarat - LEJARAT_TURES_S


# ---------------------------------------------------------------------------
# state + PKCE
# ---------------------------------------------------------------------------


def _pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


class FuggoKeresTar:
    """Az elindított, még vissza nem tért hitelesítések (state → PKCE-ellenőrző).

    Folyamatszintű (minden munkamenet közös), de csak egyszer használatos véletlen kulcsokat és
    ellenőrzőket tárol – tokent vagy felhasználói adatot nem. Szálbiztos.
    """

    def __init__(self, ervenyes_s: float = STATE_ERVENYES_S, max_db: int = 1000):
        self._tar: dict[str, tuple[str, float]] = {}
        self._zar = threading.Lock()
        self._ervenyes_s = ervenyes_s
        self._max_db = max_db

    def _takarit(self, most: float) -> None:
        for kulcs in [k for k, (_, t) in self._tar.items() if most - t > self._ervenyes_s]:
            del self._tar[kulcs]
        while len(self._tar) >= self._max_db:  # túlterhelés ellen: a legrégebbi esik ki
            del self._tar[min(self._tar, key=lambda k: self._tar[k][1])]

    def uj(self, most: Optional[float] = None) -> tuple[str, str]:
        most = time.time() if most is None else most
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        with self._zar:
            self._takarit(most)
            self._tar[state] = (verifier, most)
        return state, verifier

    def felhasznal(self, state: str, most: Optional[float] = None) -> str:
        """A state ellenőrzése és egyszeri felhasználása; a PKCE-ellenőrzőt adja vissza."""
        most = time.time() if most is None else most
        with self._zar:
            bejegyzes = self._tar.pop(state or "", None)
        if bejegyzes is None:
            raise OAuthHiba("Érvénytelen vagy már felhasznált hitelesítési kérés (state). Indítsa újra a csatlakoztatást.")
        verifier, letrehozva = bejegyzes
        if most - letrehozva > self._ervenyes_s:
            raise OAuthHiba("A hitelesítési kérés lejárt. Indítsa újra a csatlakoztatást.")
        return verifier


def engedelyezesi_url(konfig: OAuthKonfig, state: str, verifier: str) -> str:
    parameterek = {
        "client_id": konfig.client_id,
        "redirect_uri": konfig.redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "state": state,
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "access_type": "offline",  # frissítő token a lejárat kezeléséhez
        "include_granted_scopes": "false",
        "prompt": "select_account consent",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(parameterek)}"


# ---------------------------------------------------------------------------
# Token-végpontok
# ---------------------------------------------------------------------------


def _token_valasz(valasz: requests.Response, regi_refresh: Optional[str], most: float) -> Token:
    try:
        adat = valasz.json()
    except ValueError:
        adat = {}
    if valasz.status_code != 200 or "access_token" not in adat:
        hiba = adat.get("error") if isinstance(adat, dict) else None
        if hiba == "invalid_grant":
            raise OAuthHiba("A Google-engedély érvénytelen vagy visszavonták – csatlakoztassa újra a Gmail-fiókot.")
        if hiba in ("invalid_client", "unauthorized_client"):
            raise OAuthHiba("A Gmail OAuth-kliens beállítása hibás (client_id / client_secret / redirect_uri).")
        raise OAuthHiba(f"A Google tokenszolgáltatása hibát adott ({valasz.status_code}{', ' + hiba if hiba else ''}).")
    scope = str(adat.get("scope", SCOPE))
    jogok = set(scope.split())
    if SCOPE not in jogok and "https://mail.google.com/" not in jogok:
        raise OAuthHiba("A Gmail olvasási engedélye nem lett megadva. A csatlakoztatáskor fogadja el a "
                        "„Gmail-üzenetek megtekintése” jogosultságot.")
    token = Token(
        access_token=str(adat["access_token"]),
        lejarat=most + float(adat.get("expires_in", 3600)),
        refresh_token=adat.get("refresh_token") or regi_refresh,
        scope=scope,
    )
    if jogok & set(_IRASI_JOGOK):
        visszavonas(token)
        raise OAuthHiba("A Google az olvasásinál bővebb Gmail-jogosultságot adott – a tokent biztonsági okból "
                        "visszavontuk. Ellenőrizze az OAuth-kliens beállítását.")
    return token


def _post(post: Post, url: str, adat: dict) -> requests.Response:
    try:
        return post(url, data=adat, timeout=IDOKORLAT_S)
    except requests.RequestException as exc:
        raise OAuthHiba("Nem sikerült elérni a Google hitelesítési szolgáltatását (hálózati hiba).") from exc


def kod_csere(konfig: OAuthKonfig, kod: str, verifier: str, post: Post = requests.post,
              most: Optional[float] = None) -> Token:
    """A visszairányításkor kapott engedélyezési kód cseréje tokenre (szerveroldalon, titkos klienskulccsal)."""
    if not kod:
        raise OAuthHiba("Hiányzik az engedélyezési kód.")
    valasz = _post(post, TOKEN_URL, {
        "grant_type": "authorization_code", "code": kod, "code_verifier": verifier,
        "client_id": konfig.client_id, "client_secret": konfig.client_secret, "redirect_uri": konfig.redirect_uri,
    })
    return _token_valasz(valasz, None, time.time() if most is None else most)


def frissites(konfig: OAuthKonfig, token: Token, post: Post = requests.post, most: Optional[float] = None) -> Token:
    """Lejárt hozzáférési token megújítása a frissítő tokennel. Ha nincs vagy érvénytelen: OAuthHiba."""
    if not token.refresh_token:
        raise OAuthHiba("A Gmail-kapcsolat lejárt – csatlakoztassa újra a fiókot.")
    valasz = _post(post, TOKEN_URL, {
        "grant_type": "refresh_token", "refresh_token": token.refresh_token,
        "client_id": konfig.client_id, "client_secret": konfig.client_secret,
    })
    return _token_valasz(valasz, token.refresh_token, time.time() if most is None else most)


def visszavonas(token: Token, post: Post = requests.post) -> bool:
    """A Google-engedély visszavonása leválasztáskor (legjobb szándékkal; hiba esetén False)."""
    try:
        valasz = post(REVOKE_URL, data={"token": token.refresh_token or token.access_token}, timeout=IDOKORLAT_S)
    except requests.RequestException:
        return False
    return valasz.status_code == 200


def visszateresi_hiba(hibakod: str) -> str:
    """A Google `error` visszatérési paraméterének felhasználóbarát szövege."""
    if hibakod == "access_denied":
        return "A Gmail-hozzáférést elutasította, vagy a fiók nem szerepel az OAuth-alkalmazás tesztfelhasználói között."
    return f"A Google hitelesítés nem sikerült ({hibakod})."
