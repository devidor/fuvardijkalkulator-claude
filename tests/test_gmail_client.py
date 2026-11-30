"""Gmail-olvasó: csak GET, hibakezelés, levéltörzs, fuvarkérés-felismerés – hálózat nélkül."""

import base64

import pytest
import requests

import gmail_client as gc


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("ascii").rstrip("=")


class Valasz:
    def __init__(self, status: int, adat=None):
        self.status_code = status
        self._adat = adat if adat is not None else {}

    def json(self):
        return self._adat


class HamisGmail:
    """Csak a `get` hívható – ha a kód bármi mást (küldés, törlés) próbálna, nincs rá végpont."""

    def __init__(self, uzenetek: dict):
        self.uzenetek = uzenetek
        self.hivasok = []

    def __call__(self, url, headers=None, params=None, timeout=None):
        self.hivasok.append((url, headers, params))
        assert headers == {"Authorization": "Bearer TOKEN"}
        utvonal = url.removeprefix(gc.API + "/")
        if utvonal == "profile":
            return Valasz(200, {"emailAddress": "fuvar@example.com"})
        if utvonal == "messages":
            return Valasz(200, {"messages": [{"id": i} for i in self.uzenetek]})
        return Valasz(200, self.uzenetek[utvonal.removeprefix("messages/")])


def fej(targy, felado="Ügyfél <u@example.com>"):
    return [{"name": "Subject", "value": targy}, {"name": "From", "value": felado},
            {"name": "Date", "value": "Mon, 30 Nov 2026 10:00:00 +0100"}]


UZENETEK = {
    "a1": {"id": "a1", "snippet": "Kérünk árajánlatot 6 EUR raklap 120x80x150, 500 kg/db, felrakás Budapest",
           "payload": {"headers": fej("Ajánlatkérés – fuvar Budapest–München")}},
    "b2": {"id": "b2", "snippet": "Heti akciók &amp; ingyenes szállítás minden rendelésre!",
           "payload": {"headers": fej("Hírlevél", "Webshop <hir@example.com>")}},
}


def test_profil_es_utolso_levelek_felismeressel():
    get = HamisGmail(UZENETEK)
    assert gc.profil_cim("TOKEN", get=get) == "fuvar@example.com"
    levelek = gc.utolso_levelek("TOKEN", 10, get=get)
    assert [lv.id for lv in levelek] == ["a1", "b2"]
    assert levelek[0].fuvar_keres and "raklap" in levelek[0].indokok
    assert not levelek[1].fuvar_keres  # egy „szállítás” szó kevés
    assert levelek[1].kivonat.startswith("Heti akciók & ingyenes")
    lista_params = get.hivasok[1][2]
    assert lista_params == {"maxResults": 10, "labelIds": "INBOX"}


@pytest.mark.parametrize("status, ujra, minta", [
    (401, True, "újra"), (403, True, "megtagadta"), (404, False, "nem található"),
    (429, False, "kéréskorlát"), (500, False, "500"),
])
def test_api_hibak(status, ujra, minta):
    with pytest.raises(gc.GmailHiba, match=minta) as e:
        gc.profil_cim("TOKEN", get=lambda *a, **kw: Valasz(status))
    assert e.value.ujrahitelesites is ujra


def test_halozati_hiba():
    def hibas(*a, **kw):
        raise requests.ConnectionError("le")
    with pytest.raises(gc.GmailHiba, match="hálózati"):
        gc.utolso_levelek("TOKEN", get=hibas)


def test_ervenytelen_level_azonosito_nem_megy_ki():
    with pytest.raises(gc.GmailHiba, match="Érvénytelen"):
        gc.level_lekerese("TOKEN", "../../send", get=lambda *a, **kw: pytest.fail("nem hívható"))


def test_level_szovege_plain_elonyben_melleklet_kimarad():
    payload = {"mimeType": "multipart/mixed", "headers": fej("Fuvar"), "parts": [
        {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/plain", "body": {"data": b64("Sima szöveg: 6 raklap")}},
            {"mimeType": "text/html", "body": {"data": b64("<p>HTML</p>")}},
        ]},
        {"mimeType": "application/pdf", "filename": "rendeles.pdf", "body": {"attachmentId": "x1"}},
    ]}
    get = HamisGmail({"m1": {"id": "m1", "payload": payload}})
    level = gc.level_lekerese("TOKEN", "m1", get=get)
    assert level.szoveg == "Sima szöveg: 6 raklap"
    assert level.mellekletek == ["rendeles.pdf"]
    assert get.hivasok[0][2] == {"format": "full"}


def test_csak_html_level():
    payload = {"mimeType": "text/html", "body": {"data": b64(
        "<html><head><style>p{}</style></head><body><p>Felrakás: Győr</p><table><tr><td>6</td><td>raklap</td></tr>"
        "</table><script>alert(1)</script></body></html>")}}
    szoveg = gc.torzs_szovege(payload)
    assert "Felrakás: Győr" in szoveg and "6 raklap" in szoveg
    assert "alert" not in szoveg and "p{}" not in szoveg


def test_ai_bemenet_csak_targy_es_torzs():
    level = gc.Level("m1", "Titkos Feladó <titok@example.com>", "Ajánlatkérés", "dátum", "Törzs " * 3000)
    bemenet = gc.ai_bemenet(level)
    assert bemenet.startswith("Tárgy: Ajánlatkérés\n\nTörzs")
    assert "titok@example.com" not in bemenet
    assert len(bemenet) == gc.MAX_AI_HOSSZ
    assert gc.ai_bemenet(gc.Level("m2", "", "", "", "csak törzs")) == "csak törzs"


@pytest.mark.parametrize("targy, szoveg, vart", [
    ("Transport request", "Please quote FTL, 33 pallets, loading Wien, delivery Milano", True),
    ("Anfrage", "Bitte Angebot für 10 Paletten, Abholung Graz", True),
    ("Számla", "Mellékelten küldjük a novemberi számlát.", False),
    ("", "", False),
])
def test_felismeres(targy, szoveg, vart):
    pont, indokok = gc.fuvar_keres_pontszam(targy, szoveg)
    fej_ = gc.LevelFej("x", "", targy, "", szoveg, pont, indokok)
    assert fej_.fuvar_keres is vart


@pytest.mark.parametrize("targy, vart", [
    ("Fwd: FW: SK-934 01 Levice – PT-2950 Palmela", True),
    ("Fwd: FW: AT-2320 Schwechat - PT-4470-640 Maia", True),
    ("HU-8000 Székesfehérvár -> AT-1230 Wien", True),
    ("D-80331 München / A-1230 Wien", True),
    ("Számla 2026-11 - fizetési emlékeztető", False),
    ("Meeting 10-12 - room B-204", False),
    ("Order AB-1234 - shipped", False),
    ("Biztonsági értesítés", False),
])
def test_orszagkodos_viszonylat_a_targyban(targy, vart):
    """Továbbított ajánlatkérés: a tárgyban csak „ország-irányítószám hely – ország-irányítószám hely” áll."""
    pont, indokok = gc.fuvar_keres_pontszam(targy, "")
    assert gc.LevelFej("x", "", targy, "", "", pont, indokok).fuvar_keres is vart
