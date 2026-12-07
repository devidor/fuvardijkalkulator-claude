"""E-mail-feldolgozás: séma, mintalevelek, AI-hívás (mockolva), teszt üzemmód, gyorsítótár."""

import pytest

import email_extraction as ee
from email_schema import Bizonyossag, FuvarIgenyAdat, KinyertMezo, hianyzo_es_bizonytalan_mezok
from email_samples import BUDAPEST_MUNCHEN, GYOR_HAMBURG, minta_adat, talalt_minta


# --- séma ---------------------------------------------------------------------

def test_kinyert_mezo_hianyzo_es_ismert():
    assert KinyertMezo.ures().ismert is False
    assert KinyertMezo.from_dict(None).bizonyossag == Bizonyossag.HIANYZIK
    assert KinyertMezo.from_dict({"ertek": None, "bizonyossag": "biztos"}).bizonyossag == Bizonyossag.HIANYZIK
    m = KinyertMezo.from_dict({"ertek": "Budapest", "bizonyossag": "biztos"})
    assert m.ismert and m.ertek == "Budapest"
    # ismeretlen bizonyossag-érték -> biztonságosan hiányzóként kezeljük
    assert KinyertMezo.from_dict({"ertek": "x", "bizonyossag": "???"}).bizonyossag == Bizonyossag.HIANYZIK


def test_tetel_ossztomeg_es_alapadatok():
    t = minta_adat(BUDAPEST_MUNCHEN).tetelek[0]
    assert t.alapadatok_ismertek
    assert t.ossztomeg_kg == pytest.approx(3000)
    ures = FuvarIgenyAdat.from_dict({}).tetelek
    assert ures == []


# --- mintalevelek ---------------------------------------------------------------

def test_budapest_muncheni_pelda_megfelel_a_prompt_elvarasainak():
    adat = minta_adat(BUDAPEST_MUNCHEN)
    t = adat.tetelek
    assert len(t) == 1
    assert (t[0].darab.ertek, t[0].hossz_cm.ertek, t[0].szelesseg_cm.ertek,
            t[0].magassag_cm.ertek, t[0].suly_kg.ertek) == (6, 120, 80, 150, 500)
    assert t[0].ossztomeg_kg == pytest.approx(3000)
    assert t[0].halmozhato.ertek is False
    assert adat.felrakas_hely.ertek == "Budapest"
    assert adat.lerakas_hely.ertek == "München"
    assert adat.felrakas_datum.ertek == "2026-11-18"

    hianyzik, _ = hianyzo_es_bizonytalan_mezok(adat)
    for cimke in ("felrakási cím", "lerakási cím", "lerakási időpont"):
        assert any(cimke in h for h in hianyzik), cimke


def test_gyor_hamburg_pelda_ket_tetel_es_osszsulybol_szamolt_egysegsuly():
    adat = minta_adat(GYOR_HAMBURG)
    assert len(adat.tetelek) == 2
    doboz = adat.tetelek[1]
    assert doboz.darab.ertek == 3 and doboz.suly_kg.ertek == pytest.approx(600)
    assert doboz.ossztomeg_kg == pytest.approx(1800)
    assert adat.felrakas_datum.bizonyossag == Bizonyossag.BIZONYTALAN


def test_talalt_minta_pontos_es_whitespace_toleralo_egyezes():
    assert talalt_minta(BUDAPEST_MUNCHEN.szoveg) is BUDAPEST_MUNCHEN
    assert talalt_minta("  " + BUDAPEST_MUNCHEN.szoveg.replace("\n\n", "\n") + "  ") is BUDAPEST_MUNCHEN
    assert talalt_minta("Ez egy teljesen más levél, Szegedről Pécsre.") is None


# --- séma a Claude eszközhíváshoz -----------------------------------------------

def test_eszkoz_sema_tetel_mezosorrendje():
    kotelezo = ee._TETEL_SEMA["required"]
    assert kotelezo[:8] == ["nev", "darab", "hossz_cm", "szelesseg_cm", "magassag_cm", "suly_kg", "halmozhato",
                            "halmozasi_szint"]
    assert {"raklaptipus", "suly_megadas", "ossz_suly_kg", "forgathato"} <= set(kotelezo)
    tulajdonsagok = ee.FUVARIGENY_ESZKOZ["input_schema"]["properties"]
    assert "tetelek" in tulajdonsagok
    for mezo in ("megbizo_ceg", "hivatkozasi_szam", "szolgaltatas", "penznem", "potkocsi_tipus",
                 "felrako_helyek_szama", "ugyfel_celar", "kulonleges_igenyek"):
        assert mezo in tulajdonsagok, mezo
    assert tulajdonsagok["szolgaltatas"]["properties"]["ertek"]["enum"] == ["FTL", "LTL", ""]
    assert set(ee.FUVARIGENY_ESZKOZ["input_schema"]["required"]) == set(tulajdonsagok)


# --- api_kulcs_elerheto ---------------------------------------------------------

def test_api_kulcs_elerheto_sorrendje(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert ee.api_kulcs_elerheto() is None
    assert ee.api_kulcs_elerheto("explicit-kulcs") == "explicit-kulcs"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-kulcs")
    assert ee.api_kulcs_elerheto() == "env-kulcs"
    assert ee.api_kulcs_elerheto("explicit-kulcs") == "explicit-kulcs"  # explicit elsőbbséget élvez


# --- fuvarigeny_kinyerese --------------------------------------------------------

def test_kulcs_nelkul_ismert_mintara_mukodik_es_teszt_modot_jelez(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    eredmeny = ee.fuvarigeny_kinyerese(GYOR_HAMBURG.szoveg)
    assert eredmeny.mod == "minta"
    assert eredmeny.adat.felrakas_hely.ertek == "Győr"


def test_kulcs_nelkul_ismeretlen_szovegre_hibat_ad(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ee.KinyerasiHiba):
        ee.fuvarigeny_kinyerese("Egy teljesen ismeretlen, kitalált fuvarigény szövege.")


def test_ures_szovegre_hibat_ad():
    with pytest.raises(ee.KinyerasiHiba):
        ee.fuvarigeny_kinyerese("   ")


def test_ai_hivas_mockolva_es_gyorsitotarazva(monkeypatch):
    hivasok = {"n": 0}

    def hamis_hivas(szoveg, api_kulcs, modell):
        hivasok["n"] += 1
        return {
            "felrakas_hely": {"ertek": "Szeged", "bizonyossag": "biztos", "megjegyzes": ""},
            "felrakas_cim": {"ertek": None, "bizonyossag": "hianyzik", "megjegyzes": ""},
            "felrakas_datum": {"ertek": None, "bizonyossag": "hianyzik", "megjegyzes": ""},
            "lerakas_hely": {"ertek": "Pécs", "bizonyossag": "biztos", "megjegyzes": ""},
            "lerakas_cim": {"ertek": None, "bizonyossag": "hianyzik", "megjegyzes": ""},
            "lerakas_datum": {"ertek": None, "bizonyossag": "hianyzik", "megjegyzes": ""},
            "rakomany_megnevezese": {"ertek": None, "bizonyossag": "hianyzik", "megjegyzes": ""},
            "jarmuigeny": {"ertek": None, "bizonyossag": "hianyzik", "megjegyzes": ""},
            "tetelek": [],
            "altalanos_megjegyzesek": [],
        }

    monkeypatch.setattr(ee, "_hivja_a_modellt", hamis_hivas)
    ee._GYORSITOTAR.clear()
    eredmeny = ee.fuvarigeny_kinyerese("Szeged -> Pécs, teszt szöveg.", api_kulcs="hamis-kulcs")
    assert eredmeny.mod == "ai" and eredmeny.adat.felrakas_hely.ertek == "Szeged"
    assert hivasok["n"] == 1
    ee.fuvarigeny_kinyerese("Szeged -> Pécs, teszt szöveg.", api_kulcs="hamis-kulcs")
    assert hivasok["n"] == 1  # ugyanarra a szövegre nem hív újra


def test_hianyos_valasz_eszkoz_nelkul_hibat_ad(monkeypatch):
    def hamis_hivas(szoveg, api_kulcs, modell):
        raise ee.KinyerasiHiba("A modell nem adott vissza strukturált adatot.")

    monkeypatch.setattr(ee, "_hivja_a_modellt", hamis_hivas)
    with pytest.raises(ee.KinyerasiHiba):
        ee.fuvarigeny_kinyerese("Bármilyen szöveg.", api_kulcs="hamis-kulcs")


def test_harmadik_minta_ftl_adr_ket_felrako_osszes_tomeg():
    from email_samples import SZEKESFEHERVAR_WIEN
    adat = minta_adat(SZEKESFEHERVAR_WIEN)
    assert adat.szolgaltatas.ertek == "FTL" and adat.penznem.ertek == "EUR"
    assert adat.felrako_helyek_szama.ertek == 2 and adat.felrakas_irsz.ertek == "8000"
    assert adat.lerakas_orszagkod.ertek == "AT" and adat.lerakas_irsz.ertek == "1230"
    assert adat.hivatkozasi_szam.ertek == "AK-2026-118" and adat.ugyfel_celar.ertek == "1100 EUR"
    assert adat.kulonleges_igenyek == ["ADR (UN1263, 3. osztály)"]
    assert adat.felrakas_datum.bizonyossag == Bizonyossag.BIZONYTALAN
    [t] = adat.tetelek
    assert t.suly_megadas.ertek == "ossz" and t.ossz_suly_kg.ertek == 7200 and t.suly_kg.ertek == 600
    assert t.tomeg_ellentmondas() is None
    assert talalt_minta(SZEKESFEHERVAR_WIEN.szoveg) is SZEKESFEHERVAR_WIEN


def test_tomeg_ellentmondas_bizonytalankent_jelenik_meg():
    adat = FuvarIgenyAdat.from_dict({"tetelek": [{
        "darab": {"ertek": 10, "bizonyossag": "biztos"}, "suly_kg": {"ertek": 500, "bizonyossag": "biztos"},
        "ossz_suly_kg": {"ertek": 4000, "bizonyossag": "biztos"},
    }]})
    _, bizonytalan = hianyzo_es_bizonytalan_mezok(adat)
    assert any("ellentmondás" in b and "5000" in b and "4000" in b for b in bizonytalan)


# --- Az élő API-hívás paraméterei (HTTP 400 elleni regressziós tesztek, hálózat nélkül) --------------------

class _HamisValasz:
    stop_reason = "tool_use"

    def __init__(self, bemenet):
        self.content = [type("B", (), {"type": "tool_use", "name": ee.FUVARIGENY_ESZKOZ["name"], "input": bemenet})()]


def test_api_keres_parameterei_ervenyesek_a_modellhez(monkeypatch):
    kapott = {}

    class HamisKliens:
        def __init__(self, api_key, **kw):
            self.messages = self

        def create(self, **kw):
            kapott.update(kw)
            return _HamisValasz({"ok": True})

    monkeypatch.setattr(ee.anthropic, "Anthropic", HamisKliens)
    assert ee._hivja_a_modellt("levél", "kulcs", ee.MODELL) == {"ok": True}
    # claude-sonnet-5-5: temperature és kényszerített tool_choice → 400; a thinking a max_tokens-be számít.
    assert "temperature" not in kapott and "top_p" not in kapott and "top_k" not in kapott
    assert kapott["tool_choice"] == {"type": "auto"}
    assert kapott["max_tokens"] >= 16000 and kapott["output_config"] == {"effort": "medium"}
    assert kapott["model"] == "claude-sonnet-5-5"
    # Prompt-gyorsítótár: a változatlan rendszerprompt (és előtte az eszközséma) cache-elve.
    assert kapott["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert kapott["system"][0]["text"] == ee.RENDSZERUZENET


def test_api_hiba_pontos_uzenete():
    import httpx
    valasz = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"),
                            headers={"request-id": "req_teszt123"})
    hiba = ee.anthropic.BadRequestError(
        "hiba", response=valasz,
        body={"type": "error", "error": {"type": "invalid_request_error",
                                         "message": "Your credit balance is too low to access the Anthropic API."}})
    szoveg = ee.api_hiba_szovege(hiba)
    assert "HTTP 400, invalid_request_error" in szoveg and "credit balance is too low" in szoveg
    assert "req_teszt123" in szoveg and "szervezet" in szoveg


def test_megszakadt_vagy_elutasitott_valasz(monkeypatch):
    class HamisKliens:
        stop = "max_tokens"

        def __init__(self, api_key, **kw):
            self.messages = self

        def create(self, **kw):
            v = _HamisValasz({})
            v.stop_reason = HamisKliens.stop
            return v

    monkeypatch.setattr(ee.anthropic, "Anthropic", HamisKliens)
    with pytest.raises(ee.KinyerasiHiba, match="megszakadt"):
        ee._hivja_a_modellt("levél", "kulcs", ee.MODELL)
    HamisKliens.stop = "refusal"
    with pytest.raises(ee.KinyerasiHiba, match="elutasította"):
        ee._hivja_a_modellt("levél", "kulcs", ee.MODELL)


def test_json_szovegkent_kapott_tetelek_es_puszta_ertekek(monkeypatch):
    """Élő hiba: „'str' object has no attribute 'get'” – a modell a tétellistát JSON-szövegként adta."""
    import json as _json
    tetel = {"nev": {"ertek": "EUR-raklap", "bizonyossag": "biztos"}, "darab": {"ertek": 6, "bizonyossag": "biztos"},
             "hossz_cm": "120", "halmozhato": False}
    valasz = {
        "felrakas_hely": "Levice",  # objektum helyett puszta érték
        "lerakas_hely": _json.dumps({"ertek": "Palmela", "bizonyossag": "biztos"}),
        "tetelek": _json.dumps([tetel]),
        "kulonleges_igenyek": "ADR",
        "altalanos_megjegyzesek": None,
    }
    monkeypatch.setattr(ee, "_hivja_a_modellt", lambda *a: valasz)
    ee._GYORSITOTAR.clear()
    adat = ee.fuvarigeny_kinyerese("Levice -> Palmela, élő hiba szövege.", api_kulcs="hamis").adat
    assert adat.felrakas_hely.ertek == "Levice" and adat.felrakas_hely.bizonyossag.value == "bizonytalan"
    assert adat.lerakas_hely.ertek == "Palmela" and adat.lerakas_hely.bizonyossag.value == "biztos"
    [t] = adat.tetelek
    assert t.darab.ertek == 6 and t.hossz_cm.ertek == 120.0 and t.hossz_cm.bizonyossag.value == "bizonytalan"
    assert t.halmozhato.ertek is False
    assert adat.kulonleges_igenyek == ["ADR"] and adat.altalanos_megjegyzesek == []


def test_feldolgozhatatlan_valasz_nem_kerul_gyorsitotarba(monkeypatch):
    hivasok = {"n": 0}

    def hamis(*a):
        hivasok["n"] += 1
        return "nem objektum"

    monkeypatch.setattr(ee, "_hivja_a_modellt", hamis)
    ee._GYORSITOTAR.clear()
    for _ in range(2):
        with pytest.raises(ee.KinyerasiHiba):
            ee.fuvarigeny_kinyerese("Ugyanaz a szöveg.", api_kulcs="hamis")
    assert hivasok["n"] == 2 and not ee._GYORSITOTAR


# --- Szigorú séma és kiszivárgott jelölés („<parameter name="ertek">2111” a táblázatban) -------------------

def _bejar(sema, ut="$"):
    if sema.get("type") == "object":
        assert sema.get("additionalProperties") is False, ut
        assert set(sema["required"]) == set(sema["properties"]), ut
        for nev, al in sema["properties"].items():
            _bejar(al, f"{ut}.{nev}")
    elif sema.get("type") == "array":
        _bejar(sema["items"], f"{ut}[]")
    else:
        assert isinstance(sema.get("type"), str), (ut, sema)  # nincs típusunió


def test_szigoru_sema_megfelel_a_strict_kovetelmenyeknek():
    assert ee.FUVARIGENY_ESZKOZ["strict"] is True
    _bejar(ee.FUVARIGENY_ESZKOZ["input_schema"])
    tetel = ee._TETEL_SEMA["properties"]
    assert tetel["darab"]["properties"]["ertek"] == {"type": "string"}
    assert tetel["halmozhato"]["properties"]["ertek"]["enum"] == ["igen", "nem", ""]


def test_szoveges_ertekek_a_validalas_utan_tipushelyesek(monkeypatch):
    valasz = {"felrakas_irsz": {"ertek": "2111", "bizonyossag": "biztos", "megjegyzes": ""},
              "felrakas_hely": {"ertek": "Szada", "bizonyossag": "biztos", "megjegyzes": ""},
              "felrako_helyek_szama": {"ertek": "1", "bizonyossag": "biztos", "megjegyzes": ""},
              "penznem": {"ertek": "", "bizonyossag": "hianyzik", "megjegyzes": ""},
              "tetelek": [{"darab": {"ertek": "12", "bizonyossag": "biztos", "megjegyzes": ""},
                           "hossz_cm": {"ertek": "120", "bizonyossag": "biztos", "megjegyzes": ""},
                           "halmozhato": {"ertek": "nem", "bizonyossag": "biztos", "megjegyzes": ""},
                           "forgathato": {"ertek": "", "bizonyossag": "hianyzik", "megjegyzes": ""}}]}
    monkeypatch.setattr(ee, "_hivja_a_modellt", lambda *a: valasz)
    ee._GYORSITOTAR.clear()
    e = ee.fuvarigeny_kinyerese("Szada → Halle, szöveges értékek.", api_kulcs="hamis")
    a, t = e.adat, e.adat.tetelek[0]
    assert a.felrakas_irsz.ertek == "2111" and a.felrako_helyek_szama.ertek == 1 and not a.penznem.ismert
    assert t.darab.ertek == 12 and t.hossz_cm.ertek == 120.0 and t.halmozhato.ertek is False
    assert not t.forgathato.ismert and e.adathibak == []


def test_kiszivargott_parameter_jeloles_javitva_es_ellenorzendo(monkeypatch):
    valasz = {"felrakas_irsz": '<parameter name="ertek">2111',
              "felrakas_hely": '<parameter name="ertek">Szada</parameter><parameter name="bizonyossag">biztos',
              "lerakas_irsz": '<parameter name="ertek">33790',
              "lerakas_hely": '<parameter name="ertek">Halle (Westfalen)',
              "tetelek": [{"darab": '<parameter name="ertek">12', "hossz_cm": "<valami>120</valami>"}]}
    monkeypatch.setattr(ee, "_hivja_a_modellt", lambda *a: valasz)
    ee._GYORSITOTAR.clear()
    a = ee.fuvarigeny_kinyerese("Élő hiba: kiszivárgott jelölés.", api_kulcs="hamis").adat
    assert (a.felrakas_irsz.ertek, a.felrakas_hely.ertek, a.lerakas_irsz.ertek, a.lerakas_hely.ertek) == (
        "2111", "Szada", "33790", "Halle (Westfalen)")
    assert a.felrakas_irsz.bizonyossag.value == "bizonytalan"
    assert a.tetelek[0].darab.ertek == 12
    assert a.tetelek[0].hossz_cm.ertek is None  # ismeretlen jelölés → érvénytelen, nem kerül tovább
    for m in (a.felrakas_irsz, a.lerakas_hely):
        assert "<" not in str(m.ertek)


def test_jeloles_soha_nem_kerul_a_tablazatba():
    import sheets_export as sx
    from email_schema import FuvarIgenyAdat
    adat = FuvarIgenyAdat.from_dict({"felrakas_irsz": {"ertek": '<parameter name="x">2111', "bizonyossag": "biztos"},
                                     "lerakas_hely": "<b>Halle</b>"})
    e = sx.export_osszeallitasa(adat, "m")
    assert all("<" not in str(c) for sor in e.fo_sorok for c in sor)
    assert "felrakó irányítószám" in e.hianyzo


def test_szigoru_sema_elutasitasa_eseten_ujraprobalas_strict_nelkul(monkeypatch):
    import httpx
    hivasok = []

    class Kliens:
        def __init__(self, api_key, **kw):
            self.messages = self

        def create(self, **kw):
            hivasok.append(kw["tools"][0].get("strict"))
            if len(hivasok) == 1:
                valasz = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
                raise ee.anthropic.BadRequestError("hiba", response=valasz, body={"type": "error", "error": {
                    "type": "invalid_request_error", "message": "tools.0: strict schema is too complex"}})
            v = type("V", (), {"stop_reason": "tool_use"})()
            v.content = [type("B", (), {"type": "tool_use", "name": ee.FUVARIGENY_ESZKOZ["name"], "input": {"x": 1}})()]
            return v

    monkeypatch.setattr(ee.anthropic, "Anthropic", Kliens)
    assert ee._hivja_a_modellt("levél", "kulcs", ee.MODELL) == {"x": 1}
    assert hivasok == [True, None]


def test_mas_400_hiba_nem_probal_ujra(monkeypatch):
    import httpx
    hivasok = []

    class Kliens:
        def __init__(self, api_key, **kw):
            self.messages = self

        def create(self, **kw):
            hivasok.append(1)
            valasz = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
            raise ee.anthropic.BadRequestError("hiba", response=valasz, body={"type": "error", "error": {
                "type": "invalid_request_error", "message": "Your credit balance is too low."}})

    monkeypatch.setattr(ee.anthropic, "Anthropic", Kliens)
    with pytest.raises(ee.KinyerasiHiba, match="credit balance"):
        ee._hivja_a_modellt("levél", "kulcs", ee.MODELL)
    assert len(hivasok) == 1
