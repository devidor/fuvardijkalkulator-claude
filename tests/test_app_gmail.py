"""Gmail-beolvasás az AI fülön (Streamlit AppTest) – Google-, Gmail- és AI-hívások mockolva, hálózat nélkül."""

import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import distance
import email_extraction as ee
import gmail_client as gc
import gmail_oauth as go
from email_samples import BUDAPEST_MUNCHEN, minta_adat
from email_schema import Bizonyossag, KinyertMezo

APP = str(Path(__file__).resolve().parent.parent / "app.py")
GMAIL_MOD = "📬 Gmail-fiókból"
LEKERES = "📥 Utolsó 10 e-mail lekérése"
FELDOLGOZAS = "🔍 Fuvaradatok kinyerése a kiválasztott levélből"
TITKOK = {"client_id": "kliens.apps.googleusercontent.com", "client_secret": "TITKOS-KLIENSKULCS",
          "redirect_uri": "https://fuvar.example/"}

LEVELEK = [
    gc.LevelFej("a1", "Kiss Péter <kiss@example.com>", "Ajánlatkérés Budapest–München", "Mon, 30 Nov 2026",
                "6 EUR raklap", 9, ["ajánlatkérés", "raklap", "fuvar/szállítás"]),
    gc.LevelFej("b2", "Webshop <hir@example.com>", "Hírlevél", "Sun, 29 Nov 2026", "akciók", 2, ["fuvar/szállítás"]),
]


@pytest.fixture
def gmail(monkeypatch):
    """Mockolt Google: a „jo” state érvényes, minden hívás naplózva."""
    naplo = {"kod_csere": [], "visszavonas": [], "ai_bemenet": []}
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_EMBED_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "teszt-kulcs")
    monkeypatch.setattr(distance, "google_tavolsag", lambda h, v, k, **_: distance.Tavolsag(683.4, None, "google"))

    def felhasznal(self, state, most=None):
        if state != "jo":
            raise go.OAuthHiba("Érvénytelen vagy már felhasznált hitelesítési kérés (state).")
        return "ellenorzo"

    def kod_csere(konfig, kod, verifier, **_):
        naplo["kod_csere"].append((kod, verifier))
        return go.Token("HOZZAFERESI", time.time() + 3600, "FRISSITO")

    eredeti_kinyeres = ee.fuvarigeny_kinyerese

    def kinyeres(szoveg, *a, **kw):
        naplo["ai_bemenet"].append(szoveg)
        return eredeti_kinyeres(szoveg, *a, **kw)

    monkeypatch.setattr(go.FuggoKeresTar, "felhasznal", felhasznal)
    monkeypatch.setattr(go, "kod_csere", kod_csere)
    monkeypatch.setattr(go, "visszavonas", lambda token, **_: naplo["visszavonas"].append(token.refresh_token))
    monkeypatch.setattr(gc, "profil_cim", lambda token, **_: "fuvar@example.com")
    monkeypatch.setattr(gc, "utolso_levelek", lambda token, db=10, **_: [gc.LevelFej(**vars(lv)) for lv in LEVELEK])
    monkeypatch.setattr(gc, "level_lekerese",
                        lambda token, i, **_: gc.Level(i, "Kiss Péter <kiss@example.com>", "", "", BUDAPEST_MUNCHEN.szoveg))
    monkeypatch.setattr(ee, "fuvarigeny_kinyerese", kinyeres)
    return naplo


def futtat(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def indit(titkok=True, query=None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=90)
    if titkok:
        at.secrets["gmail"] = dict(TITKOK)
    if query:
        at.query_params.update(query)
    return futtat(at)


def kattint(at: AppTest, felirat: str) -> AppTest:
    at.button[[b.label for b in at.button].index(felirat)].click()
    return futtat(at)


def szoveg(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown) + " " + " ".join(c.value for c in at.caption)


def csatlakoztatott(gmail) -> AppTest:
    at = indit(query={"code": "engedelyezesi-kod", "state": "jo"})
    at.query_params.clear()  # a böngésző címsorából a kód törlődik
    return at


def test_beallitas_nelkul_tajekoztat(gmail):
    at = indit(titkok=False)
    at.radio(key="ai_bemenet_mod").set_value(GMAIL_MOD)
    at = futtat(at)
    assert "nincs beállítva" in szoveg(at) and not at.get("link_button")


def test_csatlakoztatas_link_csak_olvasasi_jog(gmail):
    at = indit()
    at.radio(key="ai_bemenet_mod").set_value(GMAIL_MOD)
    at = futtat(at)
    [link] = at.get("link_button")
    url = link.proto.url
    assert url.startswith(go.AUTH_URL) and "gmail.readonly" in url and "code_challenge_method=S256" in url
    assert "TITKOS" not in url
    # Újrafutáskor ugyanaz a link (nem keletkezik minden futásnál új state).
    assert futtat(at).get("link_button")[0].proto.url == url
    assert "TITKOS" not in szoveg(at)


def test_sikeres_hitelesites(gmail):
    at = csatlakoztatott(gmail)
    assert gmail["kod_csere"] == [("engedelyezesi-kod", "ellenorzo")]
    assert isinstance(at.session_state["gmail_token"], go.Token)
    assert at.radio(key="ai_bemenet_mod").value == GMAIL_MOD
    s = szoveg(at)
    assert "fuvar@example.com" in s and "csatlakoztatva" in s
    assert "HOZZAFERESI" not in s and "FRISSITO" not in s  # token nem jelenik meg


@pytest.mark.parametrize("query, minta", [
    ({"error": "access_denied", "state": "jo"}, "tesztfelhasználói"),
    ({"code": "kod", "state": "hamis"}, "Érvénytelen"),
])
def test_sikertelen_hitelesites(gmail, query, minta):
    at = indit(query=query)
    assert "gmail_token" not in at.session_state
    assert minta in szoveg(at) and gmail["kod_csere"] == []
    assert at.get("link_button")  # újra csatlakoztatható


def test_levelek_felismeres_es_automatikus_feldolgozas(gmail):
    at = kattint(csatlakoztatott(gmail), LEKERES)
    assert at.dataframe and at.selectbox(key="gmail_valasztott").value == "a1"  # a fuvarkérés előre kiválasztva
    at = kattint(at, FELDOLGOZAS)
    ss = at.session_state

    # Csak a kiválasztott levél törzse ment az AI-modulnak (a feladó nem).
    assert gmail["ai_bemenet"] == [BUDAPEST_MUNCHEN.szoveg] and "kiss@example.com" not in gmail["ai_bemenet"][0]
    # 1–2. Rakomány és Fuvardíj fül kitöltve
    assert len(ss["csoport_idk"]) == 1
    assert at.text_input(key="fd_l_telepules").value == "München"
    # 3–4. párhuzamos számítás és díj
    folyamat = ss["ai_folyamat"]
    assert folyamat.sikeres and at.number_input(key="fd_km").value == 683
    # A díj megegyezik a Fuvardíj fül saját számításával (nincs eltérés-figyelmeztetés).
    s = szoveg(at)
    assert "Automatikus feldolgozás" in s and "értékei az ajánlat elkészülte óta változtak" not in s
    # 5. ajánlattervezet
    ajanlat = at.text_area(key="ai_ajanlat_szoveg").value
    assert ajanlat.startswith("Tárgy: Fuvarajánlat") and "München" in ajanlat and "+ ÁFA" in ajanlat
    assert at.get("download_button")


def test_hianyos_adatnal_nem_tolt_ki_automatikusan(gmail, monkeypatch):
    def hianyos(szoveg_, *a, **kw):
        adat = minta_adat(BUDAPEST_MUNCHEN)
        adat.tetelek[0].hossz_cm = KinyertMezo(None, Bizonyossag.HIANYZIK)
        return ee.KinyerasEredmeny(adat, mod="ai", forras="teszt")
    monkeypatch.setattr(ee, "fuvarigeny_kinyerese", hianyos)
    at = csatlakoztatott(gmail)
    eredeti_csoportok = list(at.session_state["csoport_idk"])
    at = kattint(kattint(at, LEKERES), FELDOLGOZAS)
    ss = at.session_state
    assert ss["ai_folyamat_akadaly"] and "ai_folyamat" not in ss and "ai_atadas" not in ss
    assert ss["csoport_idk"] == eredeti_csoportok
    assert "nem helyettesíti" in szoveg(at) and "hiányzik – hosszúság" in szoveg(at)


def test_ai_hiba_megjelenik(gmail, monkeypatch):
    def hibas(*a, **kw):
        raise ee.KinyerasiHiba("Az AI-szolgáltatás túlterhelt.")
    monkeypatch.setattr(ee, "fuvarigeny_kinyerese", hibas)
    at = kattint(kattint(csatlakoztatott(gmail), LEKERES), FELDOLGOZAS)
    assert "túlterhelt" in szoveg(at) and "ai_eredmeny" not in at.session_state


@pytest.mark.parametrize("hiba, leval", [
    (gc.GmailHiba("A Gmail-kapcsolat lejárt vagy visszavonták – csatlakoztassa újra a fiókot.", True), True),
    (gc.GmailHiba("A Gmail API kéréskorlátja elérve – próbálja újra kicsit később."), False),
])
def test_gmail_api_hiba(gmail, monkeypatch, hiba, leval):
    def hibas(*a, **kw):
        raise hiba
    monkeypatch.setattr(gc, "utolso_levelek", hibas)
    at = kattint(csatlakoztatott(gmail), LEKERES)
    assert str(hiba) in szoveg(at)
    assert ("gmail_token" not in at.session_state) is leval


def test_lejart_token_frissitese_es_sikertelen_frissites(gmail, monkeypatch):
    at = csatlakoztatott(gmail)
    at.session_state["gmail_token"] = go.Token("REGI", time.time() - 10, "FRISSITO")
    monkeypatch.setattr(go, "frissites", lambda konfig, token, **_: go.Token("UJ", time.time() + 3600, token.refresh_token))
    at = kattint(at, LEKERES)
    assert at.session_state["gmail_token"].access_token == "UJ" and at.dataframe

    # Frissítő token nélkül a valódi `frissites` újracsatlakoztatást kér (hálózati hívás nélkül).
    monkeypatch.undo()
    at.session_state["gmail_token"] = go.Token("REGI", time.time() - 10, None)
    at = kattint(at, LEKERES)
    assert "gmail_token" not in at.session_state and "lejárt" in szoveg(at)


def test_levalasztas_visszavonja_a_hozzaferest(gmail):
    at = kattint(kattint(csatlakoztatott(gmail), LEKERES), "Leválasztás")
    assert gmail["visszavonas"] == ["FRISSITO"]
    for kulcs in ("gmail_token", "gmail_cim", "gmail_levelek"):
        assert kulcs not in at.session_state
    assert "leválasztva" in szoveg(at) and at.get("link_button")


def test_munkamenetek_elkulonulnek(gmail):
    """Egy másik felhasználó (új munkamenet) nem látja az első csatlakoztatott postafiókját."""
    elso = csatlakoztatott(gmail)
    assert "gmail_token" in elso.session_state
    masik = indit()
    assert "gmail_token" not in masik.session_state and "gmail_levelek" not in masik.session_state
