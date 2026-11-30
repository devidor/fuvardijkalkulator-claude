"""Gmail OAuth: state/PKCE, tokencsere, frissítés, jogosultság-ellenőrzés – hálózat nélkül."""

import base64
import hashlib
import urllib.parse

import pytest
import requests

import gmail_oauth as go

KONFIG = go.OAuthKonfig("kliens-id", "titkos-kliens-kulcs", "https://app.example/")


class Valasz:
    def __init__(self, status: int, adat):
        self.status_code = status
        self._adat = adat

    def json(self):
        if isinstance(self._adat, Exception):
            raise self._adat
        return self._adat


class HamisPost:
    def __init__(self, *valaszok):
        self.valaszok = list(valaszok)
        self.hivasok = []

    def __call__(self, url, data=None, timeout=None):
        self.hivasok.append((url, dict(data or {})))
        v = self.valaszok.pop(0)
        if isinstance(v, Exception):
            raise v
        return v


def test_state_egyszer_hasznalhato_es_lejar():
    tar = go.FuggoKeresTar(ervenyes_s=600)
    state, verifier = tar.uj(most=1000)
    assert len(state) >= 40 and len(verifier) >= 43
    assert tar.felhasznal(state, most=1100) == verifier
    with pytest.raises(go.OAuthHiba, match="már felhasznált"):
        tar.felhasznal(state, most=1100)  # újrajátszás
    lejaro, _ = tar.uj(most=1000)
    with pytest.raises(go.OAuthHiba, match="lejárt"):
        tar.felhasznal(lejaro, most=1000 + 601)
    with pytest.raises(go.OAuthHiba):
        tar.felhasznal("hamisitott-state")
    with pytest.raises(go.OAuthHiba):
        tar.felhasznal("")


def test_tar_merete_korlatos():
    tar = go.FuggoKeresTar(max_db=3)
    for i in range(10):
        tar.uj(most=1000 + i)
    assert len(tar._tar) <= 3


def test_engedelyezesi_url_csak_olvasasi_jog_es_pkce():
    url = go.engedelyezesi_url(KONFIG, "allapot123", "ellenorzo" * 6)
    p = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    assert url.startswith(go.AUTH_URL)
    assert p["scope"] == "https://www.googleapis.com/auth/gmail.readonly"
    assert p["state"] == "allapot123" and p["redirect_uri"] == "https://app.example/"
    assert p["code_challenge_method"] == "S256"
    vart = base64.urlsafe_b64encode(hashlib.sha256(("ellenorzo" * 6).encode()).digest()).rstrip(b"=").decode()
    assert p["code_challenge"] == vart
    assert "titkos-kliens-kulcs" not in url and "ellenorzo" not in url  # titok és ellenőrző nincs a linkben
    assert p["access_type"] == "offline"


def test_sikeres_kodcsere():
    post = HamisPost(Valasz(200, {"access_token": "AT", "expires_in": 3599, "refresh_token": "RT",
                                  "scope": go.SCOPE, "token_type": "Bearer"}))
    t = go.kod_csere(KONFIG, "kod", "ver", post=post, most=1000)
    assert (t.access_token, t.refresh_token, t.lejarat) == ("AT", "RT", 4599)
    url, adat = post.hivasok[0]
    assert url == go.TOKEN_URL and adat["code_verifier"] == "ver" and adat["grant_type"] == "authorization_code"
    assert "AT" not in repr(t) and "RT" not in repr(t)  # titok nem kerül naplóba
    assert "titkos" not in repr(KONFIG)


@pytest.mark.parametrize("valasz, minta", [
    (Valasz(400, {"error": "invalid_grant"}), "újra"),
    (Valasz(401, {"error": "invalid_client"}), "OAuth-kliens"),
    (Valasz(500, ValueError("nem json")), "500"),
    (requests.ConnectionError("le"), "hálózati"),
])
def test_sikertelen_kodcsere(valasz, minta):
    with pytest.raises(go.OAuthHiba, match=minta):
        go.kod_csere(KONFIG, "kod", "ver", post=HamisPost(valasz))


def test_hianyzo_kod():
    with pytest.raises(go.OAuthHiba):
        go.kod_csere(KONFIG, "", "ver", post=HamisPost())


def test_olvasasi_jog_nelkuli_token_elutasitva():
    post = HamisPost(Valasz(200, {"access_token": "AT", "expires_in": 3600, "scope": "openid email"}))
    with pytest.raises(go.OAuthHiba, match="olvasási engedélye"):
        go.kod_csere(KONFIG, "kod", "ver", post=post)


def test_bovebb_jogu_tokent_visszavonja(monkeypatch):
    visszavont = []
    monkeypatch.setattr(go, "visszavonas", lambda token, post=None: visszavont.append(token.access_token))
    post = HamisPost(Valasz(200, {"access_token": "AT", "expires_in": 3600,
                                  "scope": f"{go.SCOPE} https://www.googleapis.com/auth/gmail.send"}))
    with pytest.raises(go.OAuthHiba, match="visszavontuk"):
        go.kod_csere(KONFIG, "kod", "ver", post=post)
    assert visszavont == ["AT"]


def test_lejarat_es_frissites():
    t = go.Token("AT", lejarat=1000, refresh_token="RT")
    assert t.lejart(most=1000 - go.LEJARAT_TURES_S) and not t.lejart(most=900)
    post = HamisPost(Valasz(200, {"access_token": "AT2", "expires_in": 3600, "scope": go.SCOPE}))
    uj = go.frissites(KONFIG, t, post=post, most=2000)
    assert uj.access_token == "AT2" and uj.refresh_token == "RT" and uj.lejarat == 5600  # a régi RT megmarad
    assert post.hivasok[0][1]["grant_type"] == "refresh_token"


def test_frissites_nelkul_ujrahitelesites_kell():
    with pytest.raises(go.OAuthHiba, match="újra"):
        go.frissites(KONFIG, go.Token("AT", lejarat=0), post=HamisPost())
    with pytest.raises(go.OAuthHiba, match="újra"):
        go.frissites(KONFIG, go.Token("AT", 0, "RT"), post=HamisPost(Valasz(400, {"error": "invalid_grant"})))


def test_visszavonas():
    post = HamisPost(Valasz(200, {}))
    assert go.visszavonas(go.Token("AT", 0, "RT"), post=post)
    assert post.hivasok[0] == (go.REVOKE_URL, {"token": "RT"})
    assert not go.visszavonas(go.Token("AT", 0), post=HamisPost(requests.Timeout()))


def test_konfig_betoltese():
    assert go.konfig_betoltese(None) is None
    assert go.konfig_betoltese({"client_id": "a", "client_secret": "", "redirect_uri": "x"}) is None
    k = go.konfig_betoltese({"client_id": " a ", "client_secret": "b", "redirect_uri": "https://x/"})
    assert k == go.OAuthKonfig("a", "b", "https://x/")


def test_visszateresi_hiba():
    assert "tesztfelhasználói" in go.visszateresi_hiba("access_denied")
    assert "valami" in go.visszateresi_hiba("valami")
