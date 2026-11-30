"""Minta fuvarigény-levelek és a hozzájuk tartozó, előre rögzített kinyerési eredmény.

Ezeket használja a felület a „Minta levél betöltése” gombnál, a teszt üzemmód
(API-kulcs nélküli, offline kipróbálás) és az automatizált tesztek is.
A mintaeredmények kézzel ellenőrzött, a levélben ténylegesen szereplő adatok –
ugyanazt a fegyelmet követik, amit az AI-tól is elvárunk: amit a levél nem mond
ki egyértelműen, az „hiányzik” vagy „bizonytalan”, nincs kitalálva.
"""

from __future__ import annotations

from dataclasses import dataclass

from email_schema import FuvarIgenyAdat

MEZO = lambda ertek, bizonyossag="biztos", megjegyzes="": {  # noqa: E731
    "ertek": ertek, "bizonyossag": bizonyossag, "megjegyzes": megjegyzes,
}
HIANYZIK = lambda: {"ertek": None, "bizonyossag": "hianyzik", "megjegyzes": ""}  # noqa: E731


@dataclass(frozen=True)
class MintaLevel:
    cim: str
    szoveg: str
    adat: dict  # a FuvarIgenyAdat.from_dict bemenete


BUDAPEST_MUNCHEN = MintaLevel(
    cim="Budapest – München, 6 EUR-raklap (a fejlesztési prompt tesztlevele)",
    szoveg=(
        "Tisztelt Fuvarszervező!\n\n"
        "Budapestről Münchenbe szeretnénk szállítani 6 EUR-raklapot. Raklaponként "
        "120 × 80 × 150 cm, 500 kg. Az áru nem halmozható. Felrakás 2026. november 18-án.\n\n"
        "Kérjük árajánlatukat."
    ),
    adat={
        "felrakas_hely": MEZO("Budapest"),
        "felrakas_orszagkod": MEZO("HU", "bizonytalan", "a városnévből következtetve, a levél nem nevezi meg az országot"),
        "felrakas_irsz": HIANYZIK(),
        "felrakas_cim": HIANYZIK(),
        "felrakas_datum": MEZO("2026-11-18"),
        "lerakas_hely": MEZO("München"),
        "lerakas_orszagkod": MEZO("DE", "bizonytalan", "a városnévből következtetve, a levél nem nevezi meg az országot"),
        "lerakas_irsz": HIANYZIK(),
        "lerakas_cim": HIANYZIK(),
        "lerakas_datum": HIANYZIK(),
        "rakomany_megnevezese": MEZO("EUR-raklap", "bizonytalan", "a levél csak a raklaptípust nevezi meg, az áru fajtáját nem"),
        "jarmuigeny": HIANYZIK(),
        "tetelek": [{
            "nev": MEZO("EUR-raklap"),
            "darab": MEZO(6),
            "hossz_cm": MEZO(120),
            "szelesseg_cm": MEZO(80),
            "magassag_cm": MEZO(150),
            "suly_kg": MEZO(500, "biztos", "raklaponkénti tömeg"),
            "halmozhato": MEZO(False),
            "halmozasi_szint": MEZO(1),
            "raklaptipus": MEZO("EUR"),
            "suly_megadas": MEZO("egyseg"),
            "ossz_suly_kg": HIANYZIK(),
            "forgathato": HIANYZIK(),
        }],
        "altalanos_megjegyzesek": ["A pontos felrakási és lerakási cím, valamint a lerakási időpont nem szerepel a levélben."],
    },
)

GYOR_HAMBURG = MintaLevel(
    cim="Győr – Hamburg, vegyes rakomány, 2 tétel",
    szoveg=(
        "Jó napot kívánok!\n\n"
        "Szállítást kérnénk Győrből Hamburgba. 10 db ipari raklap, raklaponként "
        "120×100×140 cm, 650 kg/db, kettesével halmozható. Emellett 3 db egyedi doboz "
        "is megy, 200×120×90 cm, összesen 1800 kg, nem halmozható.\n\n"
        "Felrakás jövő héten, pontos időpontot még egyeztetünk. Hűtős felépítmény szükséges."
    ),
    adat={
        "felrakas_hely": MEZO("Győr"),
        "felrakas_orszagkod": MEZO("HU", "bizonytalan", "a városnévből következtetve, a levél nem nevezi meg az országot"),
        "felrakas_irsz": HIANYZIK(),
        "felrakas_cim": HIANYZIK(),
        "felrakas_datum": MEZO("jövő hét", "bizonytalan", "a levél csak hozzávetőleges időpontot ad meg, pontos dátum nincs"),
        "lerakas_hely": MEZO("Hamburg"),
        "lerakas_orszagkod": MEZO("DE", "bizonytalan", "a városnévből következtetve, a levél nem nevezi meg az országot"),
        "lerakas_irsz": HIANYZIK(),
        "lerakas_cim": HIANYZIK(),
        "lerakas_datum": HIANYZIK(),
        "rakomany_megnevezese": MEZO("ipari raklapos áru és egyedi dobozos áru", "bizonytalan", "két eltérő tételtípus, pontos árumegnevezés nélkül"),
        "jarmuigeny": MEZO("hűtős felépítmény"),
        "potkocsi_tipus": MEZO("hűtős"),
        "kulonleges_igenyek": ["hőmérséklet-szabályozás (hűtős felépítmény)"],
        "tetelek": [
            {
                "nev": MEZO("Ipari raklap"),
                "darab": MEZO(10),
                "hossz_cm": MEZO(120),
                "szelesseg_cm": MEZO(100),
                "magassag_cm": MEZO(140),
                "suly_kg": MEZO(650, "biztos", "raklaponkénti tömeg"),
                "halmozhato": MEZO(True),
                "halmozasi_szint": MEZO(2),
                "raklaptipus": MEZO("ipari"),
                "suly_megadas": MEZO("egyseg"),
            },
            {
                "nev": MEZO("Egyedi doboz"),
                "darab": MEZO(3),
                "hossz_cm": MEZO(200),
                "szelesseg_cm": MEZO(120),
                "magassag_cm": MEZO(90),
                "suly_kg": MEZO(600, "biztos", "a levélben megadott 1800 kg összsúlyból, 3 db-ra osztva"),
                "halmozhato": MEZO(False),
                "halmozasi_szint": MEZO(1),
                "raklaptipus": MEZO("egyedi"),
                "suly_megadas": MEZO("ossz"),
                "ossz_suly_kg": MEZO(1800),
            },
        ],
        "altalanos_megjegyzesek": ["A felrakás pontos dátuma még nem ismert, csak a hét van megadva."],
    },
)

SZEKESFEHERVAR_WIEN = MintaLevel(
    cim="Székesfehérvár – Wien, FTL, ADR, két felrakó (AK-2026-118)",
    szoveg=(
        "Tárgy: Ajánlatkérés AK-2026-118\n\n"
        "Tisztelt Partnerünk!\n\n"
        "A Kovács Logisztika Kft. nevében kérnék ajánlatot komplett (FTL) fuvarra. Felrakás két helyen: "
        "8000 Székesfehérvár és 2800 Tatabánya, lerakás: AT-1230 Wien. 12 db EUR-raklap, raklaponként "
        "120×80×160 cm, összesen 7200 kg, nem halmozható. A rakomány ADR-köteles (UN1263, 3. osztály).\n\n"
        "Felrakás 12.03-án vagy 12.04-én, a lerakás a felrakást követő munkanapon. Az árat EUR-ban kérjük, "
        "célárunk 1100 EUR. Válaszukat december 1-ig várjuk.\n\n"
        "Üdvözlettel:\nNagy Anna\nKovács Logisztika Kft.\nanna.nagy@example.com\n+36 30 123 4567"
    ),
    adat={
        "felrakas_hely": MEZO("Székesfehérvár", "biztos", "az első felrakóhely; a második: 2800 Tatabánya"),
        "felrakas_orszagkod": MEZO("HU", "bizonytalan", "a városnévből és az irányítószámból következtetve"),
        "felrakas_irsz": MEZO("8000"),
        "felrakas_cim": HIANYZIK(),
        "felrakas_datum": MEZO("12.03-án vagy 12.04-én", "bizonytalan", "két lehetséges nap, évszám nélkül"),
        "lerakas_hely": MEZO("Wien"),
        "lerakas_orszagkod": MEZO("AT", "biztos", "a levélben: AT-1230"),
        "lerakas_irsz": MEZO("1230"),
        "lerakas_cim": HIANYZIK(),
        "lerakas_datum": MEZO("a felrakást követő munkanap", "bizonytalan", "a felrakás napjától függ"),
        "rakomany_megnevezese": MEZO("ADR-köteles áru (UN1263, 3. osztály)"),
        "jarmuigeny": HIANYZIK(),
        "megbizo_ceg": MEZO("Kovács Logisztika Kft."),
        "kapcsolattarto_nev": MEZO("Nagy Anna"),
        "kapcsolattarto_email": MEZO("anna.nagy@example.com"),
        "kapcsolattarto_telefon": MEZO("+36 30 123 4567"),
        "hivatkozasi_szam": MEZO("AK-2026-118"),
        "valaszadasi_hatarido": MEZO("december 1.", "bizonytalan", "évszám nélkül"),
        "szolgaltatas": MEZO("FTL"),
        "penznem": MEZO("EUR"),
        "potkocsi_tipus": HIANYZIK(),
        "felrako_helyek_szama": MEZO(2),
        "lerako_helyek_szama": MEZO(1),
        "ugyfel_celar": MEZO("1100 EUR"),
        "kulonleges_igenyek": ["ADR (UN1263, 3. osztály)"],
        "tetelek": [{
            "nev": MEZO("EUR-raklap"),
            "darab": MEZO(12),
            "hossz_cm": MEZO(120),
            "szelesseg_cm": MEZO(80),
            "magassag_cm": MEZO(160),
            "suly_kg": MEZO(600, "biztos", "a levélben megadott 7200 kg összes tömegből, 12 db-ra osztva"),
            "halmozhato": MEZO(False),
            "halmozasi_szint": MEZO(1),
            "raklaptipus": MEZO("EUR"),
            "suly_megadas": MEZO("ossz"),
            "ossz_suly_kg": MEZO(7200),
            "forgathato": HIANYZIK(),
        }],
        "altalanos_megjegyzesek": [
            "Két felrakóhely van (Székesfehérvár, Tatabánya); a km-alapú díj csak az elsővel számol.",
            "A felrakás napja nem egyértelmű, a pontos címek hiányoznak.",
        ],
    },
)

MINTAK: dict[str, MintaLevel] = {m.cim: m for m in (BUDAPEST_MUNCHEN, GYOR_HAMBURG, SZEKESFEHERVAR_WIEN)}


def minta_adat(level: MintaLevel) -> FuvarIgenyAdat:
    return FuvarIgenyAdat.from_dict(level.adat)


def talalt_minta(szoveg: str) -> MintaLevel | None:
    """Ha a beírt/beillesztett szöveg megegyezik (vagy majdnem megegyezik) egy mintával."""
    tisztitott = " ".join(szoveg.split()).strip().lower()
    for m in MINTAK.values():
        if tisztitott == " ".join(m.szoveg.split()).strip().lower():
            return m
    return None
