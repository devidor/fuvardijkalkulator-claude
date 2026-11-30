"""Az „AI e-mail-feldolgozás” fül végponttól végpontig (Streamlit AppTest, API-kulcs és hálózat nélkül)."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

import distance
from email_samples import BUDAPEST_MUNCHEN, GYOR_HAMBURG

APP = str(Path(__file__).resolve().parent.parent / "app.py")
ATADAS = "➕ Átadás a FuvarDíj kalkulátornak"


def indit(monkeypatch, google_km: float | None = None) -> AppTest:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_MAPS_EMBED_API_KEY", raising=False)
    if google_km is None:
        monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    else:
        monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "teszt-kulcs")
        monkeypatch.setattr(distance, "google_tavolsag",
                            lambda honnan, hova, kulcs, **_: distance.Tavolsag(google_km, None, "google"))
    at = AppTest.from_file(APP, default_timeout=90)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def kattint(at: AppTest, felirat: str) -> AppTest:
    at.button[[b.label for b in at.button].index(felirat)].click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def kinyer(at: AppTest, minta) -> AppTest:
    at.selectbox(key="ai_minta_valasztott").set_value(minta.cim)
    at = kattint(at, "Minta beillesztése")
    return kattint(at, "🔍 Fuvaradatok kinyerése")


def szoveg(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def test_minta_betoltese_es_kinyeres_teszt_uzemmodban(monkeypatch):
    at = kinyer(indit(monkeypatch), BUDAPEST_MUNCHEN)
    s = szoveg(at)
    assert "Teszt üzemmód" in s and BUDAPEST_MUNCHEN.cim in s
    assert at.text_input(key="ai_f_hely").value == "Budapest"
    assert at.text_input(key="ai_l_hely").value == "München"
    assert at.text_input(key="ai_f_datum").value == "2026-11-18"
    assert at.number_input(key="ai_t_0_darab").value == 6
    assert at.number_input(key="ai_t_0_hossz_cm").value == 120
    assert at.number_input(key="ai_t_0_szelesseg_cm").value == 80
    assert at.number_input(key="ai_t_0_magassag_cm").value == 150
    assert at.number_input(key="ai_t_0_suly_kg").value == 500
    assert at.selectbox(key="ai_t_0_raklap").value == "EUR"
    assert at.checkbox(key="ai_t_0_halmozhato").value is False
    assert "Hiányzó adat: felrakási cím" in s
    assert "Kitöltési terv" in s and at.dataframe  # a terv táblázata az átadás előtt látszik


def test_parhuzamos_atadas_budapest_munchen(monkeypatch):
    at = kinyer(indit(monkeypatch, google_km=683.4), BUDAPEST_MUNCHEN)
    at = kattint(at, ATADAS)
    ss = at.session_state

    # Rakomány fül: a korábbi csoportok helyett egyetlen EUR-raklapos csoport.
    assert len(ss["csoport_idk"]) == 1
    gid = ss["csoport_idk"][0]
    assert ss[f"mod_{gid}"] == "Szabványos raklap" and ss[f"tipus_{gid}"].startswith("EUR-raklap")
    assert (ss[f"darab_{gid}"], ss[f"hossz_{gid}"], ss[f"szel_{gid}"], ss[f"mag_{gid}"]) == (6, 120, 80, 150)
    assert ss[f"suly_{gid}"] == 500 and ss[f"szint_opcio_{gid}"] == "Nem halmozható"

    # Fuvardíj fül: viszonylat, távolság (mockolt Google), díjtábla-javaslat; a pénznem nem változik.
    assert at.selectbox(key="fd_f_orszag").value == "HU"
    assert at.selectbox(key="fd_l_orszag").value == "DE"
    assert at.text_input(key="fd_f_telepules").value == "Budapest"
    assert at.text_input(key="fd_l_telepules").value == "München"
    assert at.number_input(key="fd_km").value == 683
    assert at.number_input(key="fd_eur_per_km").value == 1.6  # DE export, a díjtáblából
    assert at.radio(key="penznem").value == "EUR"
    assert ss["viszonylat"] == "Budapest – München"

    s = szoveg(at)
    assert "Eredmény-összefoglaló" in s
    assert "Ajánlott ár" in s and "A díj nem számolható" not in s
    assert '<div class="ertek">683 km</div>' in s


def test_kulcs_nelkul_a_km_hianyzik_es_jelzi(monkeypatch):
    at = kattint(kinyer(indit(monkeypatch), BUDAPEST_MUNCHEN), ATADAS)
    s = szoveg(at)
    assert at.number_input(key="fd_km").value == 0
    assert "A távolság hiányzik" in s and "google.com/maps/dir" in s


def test_gyor_hamburg_ket_csoport_hutos_figyelmeztetes(monkeypatch):
    at = kinyer(indit(monkeypatch), GYOR_HAMBURG)
    assert at.selectbox(key="ai_potkocsi").value == "hűtős"
    assert "Hűtős felépítményt kérnek" in szoveg(at)
    at = kattint(at, ATADAS)
    ss = at.session_state
    assert len(ss["csoport_idk"]) == 2
    ipari, doboz = ss["csoport_idk"]
    assert ss[f"tipus_{ipari}"].startswith("Ipari raklap") and ss[f"szint_opcio_{ipari}"] == "2 szintig halmozható"
    assert ss[f"suly_mod_{doboz}"] == "Teljes tömeg" and ss[f"ossz_suly_{doboz}"] == 1800
    assert ss["pk_tipus"] == "Normál"  # hűtős igénynél nem vált automatikusan


def test_hozzaadas_mod_es_kezi_ertek_megerositese(monkeypatch):
    at = indit(monkeypatch)
    at.text_input(key="viszonylat").set_value("Kézi viszonylat")
    at.run()
    eredeti = len(at.session_state["csoport_idk"])
    at = kinyer(at, BUDAPEST_MUNCHEN)
    at.radio(key="ai_atadas_mod").set_value("Hozzáadás a jelenlegi rakományhoz")
    at.run()
    assert at.checkbox(key="ai_felulir").value is False  # megerősítés nélkül nem írja felül
    at = kattint(at, ATADAS)
    assert len(at.session_state["csoport_idk"]) == eredeti + 1
    assert at.session_state["viszonylat"] == "Kézi viszonylat"
    assert "kézzel módosított mező nem változott" in szoveg(at)


def test_ismeretlen_szoveg_api_kulcs_nelkul_hibat_jelez(monkeypatch):
    at = indit(monkeypatch)
    at.text_area(key="ai_level_szoveg").set_value("Ez egy teljesen kitalált, ismeretlen fuvarigény szövege.")
    at.run()
    at = kattint(at, "🔍 Fuvaradatok kinyerése")
    assert at.error
    assert "Teszt üzemmódban" in at.error[0].value
