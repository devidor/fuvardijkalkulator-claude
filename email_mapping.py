"""Kitöltési terv: a jóváhagyott AI-adatlapból mely kalkulátormezők mit kapnak.

Streamlit-független: a bemenet a (felhasználó által szerkesztett) adatlap és a mezők
jelenlegi értéke egyszerű dict-ként, a kimenet a mezőnkénti kitöltés állapottal.
A felület ebből rajzolja az átadás előtti táblázatot, és ugyanezt hajtja végre.

Díjparamétert (€/km, LTL-szorzócsoport, alvállalkozói díj, profit, pótdíjak, árfolyam,
elszámolási index) soha nem tölt ki: ezek üzleti döntések vagy a díjtáblából jönnek,
nem az ügyfél leveléből.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import freight_pricing as fp
import rate_tables as rt
from cargo_models import (
    MOD_EGYEDI, MOD_SZABVANYOS, SULY_EGYSEG, SULY_OSSZES, SZINT_FORDITOTT, Uzenet,
)

KITOLTHETO = "kitölthető"
VALTOZATLAN = "változatlan"
MEGEROSITES = "felhasználói érték – megerősítés kell"
HIANYZIK = "hiányzik"
NEM_VEHETO_AT = "nem vehető át"

ATADAS_CSERE = "Új ajánlatkérés – a jelenlegi rakomány cseréje"
ATADAS_HOZZAADAS = "Hozzáadás a jelenlegi rakományhoz"

FUL_RAKOMANY = "📦 Rakomány"
FUL_POTKOCSI = "🚛 Oldalsáv – Pótkocsi"
FUL_DIJ = "💶 Fuvardíj"
FUL_VISSZAIG = "✅ Visszaigazolás"

CSOPORTOK = "csoportok"  # ál-kulcs: a rakománycsoportok cseréje/hozzáadása
KM = "fd_km"  # a távolságot nem a levélből, hanem a Google-lekérésből kapja
KULON_KEZELT = frozenset({CSOPORTOK, KM})

# Ezeket az AI-átadás soha nem írhatja (a teszt is ellenőrzi).
TILTOTT_KULCSOK = frozenset({
    "fd_eur_per_km", "fd_csoport", "fd_alvallalkozo", "arazas", "uzemanyag_pct", "arfolyam",
    "kg_per_ldm", "kerekites", "varakozas_ora",
})
TILTOTT_ELOTAGOK = ("szazalek_", "fix_profit_", "dij_per_ldm_", "minimum_", "utdij_", "varakozas_oradij_", "egyeb_")

RAKLAP_KOD = {
    "EUR": "EUR-raklap (120 × 80 cm)",
    "ipari": "Ipari raklap (120 × 100 cm)",
    "fél": "Félraklap (80 × 60 cm)",
}
POTKOCSI_KOD = {"normál": "Normál", "semi-mega": "Semi-mega", "mega": "Mega"}
HUTOS = "hűtős"


def tiltott(kulcs: str) -> bool:
    return kulcs in TILTOTT_KULCSOK or kulcs.startswith(TILTOTT_ELOTAGOK)


@dataclass
class TetelLap:
    """Egy rakománytétel az adatlapon, a felhasználó javításaival."""

    nev: str
    darab: int
    hossz_cm: float
    szelesseg_cm: float
    magassag_cm: float
    suly_kg: float  # egységsúly (összes tömeg esetén abból számolva)
    szint: int = 1
    halmozas_ismert: bool = True
    raklaptipus: str = ""  # "" | "egyedi" | "EUR" | "ipari" | "fél"
    suly_megadas: str = "egyseg"  # "egyseg" | "ossz"
    ossz_suly_kg: float = 0.0
    forgathato: Optional[bool] = None  # None = a levél nem mondja

    @property
    def alapadatok_ok(self) -> bool:
        return all(x and x > 0 for x in (self.darab, self.hossz_cm, self.szelesseg_cm, self.magassag_cm, self.suly_kg))

    def csoport_adatok(self, sorszam: int) -> dict:
        """A Rakomány fül `csoport_hozzaad` paraméterei."""
        d: dict[str, Any] = dict(
            nev=self.nev.strip() or f"AI tétel {sorszam}",
            darab=int(self.darab), hossz=float(self.hossz_cm), szel=float(self.szelesseg_cm),
            mag=float(self.magassag_cm),
        )
        tipus = RAKLAP_KOD.get(self.raklaptipus)
        if tipus:
            d.update(mod=MOD_SZABVANYOS, tipus=tipus)
        else:
            d["mod"] = MOD_EGYEDI
        if self.suly_megadas == "ossz" and self.ossz_suly_kg > 0:
            d.update(suly_mod=SULY_OSSZES, ossz_suly=float(self.ossz_suly_kg), suly=float(self.suly_kg))
        else:
            d.update(suly_mod=SULY_EGYSEG, suly=float(self.suly_kg))
        szint = max(1, min(20, int(self.szint)))
        d.update(szint_opcio=SZINT_FORDITOTT.get(szint, "Egyedi szintszám"), szint_egyedi=szint)
        if self.forgathato is not None:
            d["forgathato"] = bool(self.forgathato)
        return d


@dataclass
class Adatlap:
    """Az AI-fül szerkesztett adatlapja (minden mező a felhasználó által jóváhagyott érték)."""

    f_hely: str = ""
    f_orszag: str = ""
    f_irsz: str = ""
    f_datum: str = ""
    l_hely: str = ""
    l_orszag: str = ""
    l_irsz: str = ""
    l_datum: str = ""
    hivatkozas: str = ""
    szolgaltatas: str = ""  # "" | "FTL" | "LTL"
    penznem: str = ""  # "" | "EUR" | "HUF"
    potkocsi: str = ""  # "" | "normál" | "semi-mega" | "mega" | "hűtős"
    felrako_db: int = 1
    lerako_db: int = 1
    kulonleges: list[str] = field(default_factory=list)
    celar: str = ""
    tetelek: list[TetelLap] = field(default_factory=list)


@dataclass
class MezoKitoltes:
    cel_kulcs: str
    ful: str
    felirat: str
    uj_ertek: Any
    regi_ertek: Any
    allapot: str
    megjegyzes: str = ""
    megjelenites: tuple[str, str] = ("", "")  # (régi, új) olvasható formában


@dataclass
class KitoltesiTerv:
    mezok: list[MezoKitoltes]
    csoportok: list[dict]
    csere: bool
    kihagyott_tetelek: int
    km_lekeres: bool
    figyelmeztetesek: list[Uzenet] = field(default_factory=list)

    @property
    def megerosites_kell(self) -> list[MezoKitoltes]:
        return [m for m in self.mezok if m.allapot == MEGEROSITES]

    def beallitando(self, felulir: bool = False) -> dict[str, Any]:
        """A session state-be írandó kulcs → érték párok (a különlegesen kezelt mezők nélkül)."""
        return {
            m.cel_kulcs: m.uj_ertek for m in self.mezok
            if m.cel_kulcs not in KULON_KEZELT
            and (m.allapot == KITOLTHETO or (felulir and m.allapot == MEGEROSITES))
        }


def _ures(x: Any) -> bool:
    return x is None or (isinstance(x, str) and not x.strip())


def _olvashato(kulcs: str, ertek: Any) -> str:
    if _ures(ertek):
        return "–"
    if kulcs.endswith("_orszag"):
        return rt.orszag_cimke(ertek)
    if kulcs == "fd_szolg":
        return fp.SZOLG_CIMKE.get(ertek, str(ertek))
    if isinstance(ertek, float):
        return f"{ertek:g}"
    return str(ertek)


def kitoltesi_terv(
    lap: Adatlap,
    allapot: dict[str, Any],
    alapertekek: dict[str, Any],
    ai_forras: Optional[dict[str, Any]] = None,
    mod: str = ATADAS_CSERE,
    google_kulcs_van: bool = False,
    csoportszam: int = 0,
) -> KitoltesiTerv:
    """Összeállítja, mi hova kerül. Nem módosít semmit.

    `allapot`: a célmezők jelenlegi értéke; `alapertekek`: az alkalmazás alapértékei
    (ezektől eltérő, nem az AI által beírt érték számít felhasználói értéknek);
    `ai_forras`: a legutóbbi átadáskor az AI által beírt értékek.
    """
    ai_forras = ai_forras or {}
    mezok: list[MezoKitoltes] = []
    figy: list[Uzenet] = []

    def felhasznaloi(kulcs: str, regi: Any) -> bool:
        return (not _ures(regi) and regi != alapertekek.get(kulcs) and ai_forras.get(kulcs) != regi)

    def mezo(kulcs: str, ful: str, felirat: str, uj: Any, megjegyzes: str = "", torolheto: bool = False) -> None:
        regi = allapot.get(kulcs)
        if _ures(uj):
            if torolheto and not _ures(regi):
                uj = ""
                megjegyzes = megjegyzes or "a levélben nincs – a korábbi érték törlődik"
            else:
                mezok.append(MezoKitoltes(kulcs, ful, felirat, None, regi, HIANYZIK,
                                          megjegyzes or "nincs a levélben – a mező nem változik",
                                          (_olvashato(kulcs, regi), "–")))
                return
        if regi == uj:
            allapot_ = VALTOZATLAN
        elif felhasznaloi(kulcs, regi):
            allapot_ = MEGEROSITES
        else:
            allapot_ = KITOLTHETO
        mezok.append(MezoKitoltes(kulcs, ful, felirat, uj, regi, allapot_, megjegyzes,
                                  (_olvashato(kulcs, regi), _olvashato(kulcs, uj))))

    def info(felirat: str, ful: str, uj: str, megjegyzes: str) -> None:
        mezok.append(MezoKitoltes("", ful, felirat, uj, None, NEM_VEHETO_AT, megjegyzes, ("–", uj)))

    # --- Rakomány -------------------------------------------------------------------------
    csere = mod == ATADAS_CSERE
    csoportok, kihagyott = [], 0
    for i, t in enumerate(lap.tetelek, start=1):
        if not t.alapadatok_ok:
            kihagyott += 1
            continue
        csoportok.append(t.csoport_adatok(i))
        if not t.halmozas_ismert:
            figy.append(Uzenet("figyelmeztetes", f"{i}. tétel: a halmozhatóság nem ismert – „Nem halmozható” "
                                                 "beállítással kerül át, ellenőrizze."))
    if kihagyott:
        figy.append(Uzenet("hiba", f"{kihagyott} tétel nem adható át: hiányzik a darabszám, egy méret vagy a tömeg."))
    ossz_db = sum(c["darab"] for c in csoportok)
    if csoportok:
        megj = (f"a jelenlegi {csoportszam} csoport törlődik" if csere and csoportszam
                else "hozzáadás a meglévőkhöz" if not csere else "")
        mezok.append(MezoKitoltes(CSOPORTOK, FUL_RAKOMANY, "Rakománycsoportok", len(csoportok), csoportszam,
                                  KITOLTHETO, megj,
                                  (f"{csoportszam} csoport", f"{len(csoportok)} csoport, {ossz_db} db")))
    else:
        mezok.append(MezoKitoltes(CSOPORTOK, FUL_RAKOMANY, "Rakománycsoportok", None, csoportszam, HIANYZIK,
                                  "nincs átadható tétel", (f"{csoportszam} csoport", "–")))

    # --- Pótkocsi ----------------------------------------------------------------------------
    potkocsi = (lap.potkocsi or "").strip().lower()
    if potkocsi == HUTOS:
        info("Pótkocsitípus", FUL_POTKOCSI, "hűtős", "nincs hűtős típus a kalkulátorban – a beállítás nem változik")
        figy.append(Uzenet("figyelmeztetes", "Hűtős felépítményt kérnek: a pótkocsitípus nem változik "
                                             "automatikusan, és a díjtábla nem tartalmaz hűtős felárat – egyeztesse."))
    else:
        mezo("pk_tipus", FUL_POTKOCSI, "Pótkocsitípus", POTKOCSI_KOD.get(potkocsi))

    # --- Fuvardíj: viszonylat ----------------------------------------------------------------
    for elotag, cim, orszag, irsz, hely in (("f", "Felrakó", lap.f_orszag, lap.f_irsz, lap.f_hely),
                                             ("l", "Lerakó", lap.l_orszag, lap.l_irsz, lap.l_hely)):
        mezo(f"fd_{elotag}_orszag", FUL_DIJ, f"{cim} ország", rt.normalizal_orszagkod(orszag))
        mezo(f"fd_{elotag}_irsz", FUL_DIJ, f"{cim} irányítószám", (irsz or "").strip(), torolheto=True)
        mezo(f"fd_{elotag}_telepules", FUL_DIJ, f"{cim} település", (hely or "").strip(), torolheto=True)

    mindket_vegpont = all(not _ures(h) or not _ures(i) for h, i in ((lap.f_hely, lap.f_irsz), (lap.l_hely, lap.l_irsz)))
    km_lekeres = google_kulcs_van and mindket_vegpont
    if km_lekeres:
        mezok.append(MezoKitoltes(KM, FUL_DIJ, "Távolság (km)", "Google Maps", allapot.get(KM), KITOLTHETO,
                                  "lekérés az átadáskor", (_olvashato(KM, allapot.get(KM)), "Google Maps-lekérés")))
    else:
        ok = "nincs Google Maps-kulcs – a km-t kézzel kell megadni" if mindket_vegpont else "hiányzik a felrakó vagy a lerakó helye"
        mezok.append(MezoKitoltes(KM, FUL_DIJ, "Távolság (km)", None, allapot.get(KM), HIANYZIK, ok,
                                  (_olvashato(KM, allapot.get(KM)), "–")))

    szolg = {"FTL": fp.SZOLG_FTL, "LTL": fp.SZOLG_LTL}.get((lap.szolgaltatas or "").upper(), fp.SZOLG_AUTO)
    mezo("fd_szolg", FUL_DIJ, "Szolgáltatás", szolg,
         "" if szolg != fp.SZOLG_AUTO else "a levél nem kér FTL-t vagy LTL-t – automatikus (ldm alapján)")
    penznem = (lap.penznem or "").upper()
    mezo("penznem", FUL_DIJ, "Pénznem", penznem if penznem in ("EUR", "HUF") else None)

    # --- Visszaigazolás --------------------------------------------------------------------
    if not _ures(lap.f_hely) or not _ures(lap.l_hely):
        mezo("viszonylat", FUL_VISSZAIG, "Viszonylat",
             f"{(lap.f_hely or '?').strip()} – {(lap.l_hely or '?').strip()}")
    mezo("hivatkozas", FUL_VISSZAIG, "Hivatkozás / ajánlatszám", (lap.hivatkozas or "").strip())

    # --- Ami nem vehető át ---------------------------------------------------------------------
    info("Díjparaméterek", FUL_DIJ, "€/km, LTL-szorzó, profit, pótdíjak, árfolyam",
         "üzleti döntés vagy díjtábla – nem a levélből; a €/km a díjtábla javaslatából töltődik")
    if not _ures(lap.f_datum) or not _ures(lap.l_datum):
        info("Felrakási / lerakási időpont", "–", f"{lap.f_datum or '–'} / {lap.l_datum or '–'}",
             "nincs ilyen mező a kalkulátorban – az összefoglalóban látható")
    if not _ures(lap.celar):
        info("Ügyfél célára", "–", lap.celar.strip(), "csak tájékoztató – a díjszámítás bemenete nem lehet")
    if lap.kulonleges:
        lista = ", ".join(lap.kulonleges)
        info("Különleges igények", "–", lista, "a kalkulátor nem árazza – külön egyeztetendő")
        figy.append(Uzenet("figyelmeztetes", f"Különleges igények: {lista}. A kalkulátor ezeket nem árazza, "
                                             "külön egyeztetni kell."))
    if lap.felrako_db > 1 or lap.lerako_db > 1:
        def db(n: int) -> str:
            return str(n) if n > 0 else "ismeretlen számú"
        figy.append(Uzenet("hiba", f"{db(lap.felrako_db)} felrakó- és {db(lap.lerako_db)} lerakóhely: a km-alapú díj "
                                   "egyetlen szakasszal számol, ezért csak az első felrakó és az első lerakó "
                                   "került a Fuvardíj fülre."))
    if any(m.allapot == MEGEROSITES for m in mezok):
        figy.append(Uzenet("info", "Néhány mezőt korábban kézzel módosított – ezeket az átadás csak a "
                                   "„Felülírhatók a kézzel módosított mezők” jelölése után írja felül."))

    return KitoltesiTerv(mezok, csoportok, csere, kihagyott, km_lekeres, figy)
