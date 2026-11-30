"""Automatikus feldolgozás: párhuzamos rakomány- és távolságszámítás → fuvardíj → fuvarajánlat-tervezet.

Streamlit-független modul, a meglévő számítási függvényeket hívja változtatás nélkül:
`load_planner.tervez` (LDM, elhelyezés), `distance.google_tavolsag` (km),
`freight_pricing.szamol_km_dij` és `pricing.szamol_dij` (díj).

A párhuzamos szálak csak a kapott (másolt, egyszerű) bemenetekkel dolgoznak és eredményt adnak
vissza; a Streamlit session state-et soha nem érik el – az eredményeket a fő folyamat vezeti át
a felületre.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

import distance as tav
import email_mapping as em
import freight_pricing as fp
import rate_tables as rt
from billing_config import ElszamolasiKonfig
from cargo_models import RakomanyCsoport
from email_schema import Bizonyossag, FuvarIgenyAdat
from load_planner import RakodasiTerv, tervez
from pricing import DijEredmeny, DijParameterek, szamol_dij
from trailer_config import Potkocsi

LDM_ELSZAMOLASI, LDM_FIZIKAI, LDM_ELMELETI = "elszamolasi", "fizikai", "elmeleti"

OK, HIBA, KIMARADT = "kész", "hiba", "kimaradt"


# ---------------------------------------------------------------------------
# Mikor indulhat automatikusan a feldolgozás?
# ---------------------------------------------------------------------------


def _hianyzik(mezo) -> bool:
    return mezo.bizonyossag == Bizonyossag.HIANYZIK or mezo.ertek in (None, "")


def automatikus_akadalyok(adat: FuvarIgenyAdat) -> list[str]:
    """A számításhoz nélkülözhetetlen, de hiányzó vagy bizonytalan adatok (AI-megbízhatóság alapján).

    Ha a lista nem üres, az automatikus kitöltés és számítás nem indul el: a felhasználónak kell
    kiegészítenie vagy megerősítenie az adatokat. A program hiányzó értéket nem helyettesít.
    Az ország városnévből/irányítószámból következtetett „bizonytalan” értéke nem akadály
    (az átadás előtti kitöltési terv ezt külön jelzi).
    """
    akadalyok = []
    for elotag, cimke in (("felrakas", "felrakás"), ("lerakas", "lerakás")):
        hely, irsz, orszag = (getattr(adat, f"{elotag}_{m}") for m in ("hely", "irsz", "orszagkod"))
        if _hianyzik(hely) and _hianyzik(irsz):
            akadalyok.append(f"hiányzik a {cimke} helye (település vagy irányítószám)")
        elif all(m.bizonyossag != Bizonyossag.BIZTOS for m in (hely, irsz) if not _hianyzik(m)):
            akadalyok.append(f"bizonytalan a {cimke} helye")
        if _hianyzik(orszag):
            akadalyok.append(f"hiányzik a {cimke} országa")
    if not adat.tetelek:
        akadalyok.append("nincs rakománytétel")
    for i, t in enumerate(adat.tetelek, start=1):
        nev = f"{i}. tétel" if len(adat.tetelek) > 1 else "rakomány"
        for mezo, cimke in (("darab", "darabszám"), ("hossz_cm", "hosszúság"), ("szelesseg_cm", "szélesség"),
                            ("magassag_cm", "magasság"), ("suly_kg", "tömeg")):
            m = getattr(t, mezo)
            if _hianyzik(m):
                akadalyok.append(f"{nev}: hiányzik – {cimke}")
            elif m.bizonyossag == Bizonyossag.BIZONYTALAN:
                akadalyok.append(f"{nev}: bizonytalan – {cimke}")
        if _hianyzik(t.halmozhato) and _hianyzik(t.halmozasi_szint):
            akadalyok.append(f"{nev}: hiányzik – halmozhatóság")
        elif t.halmozhato.ertek is True and _hianyzik(t.halmozasi_szint):
            akadalyok.append(f"{nev}: hiányzik – halmozási szint (a levél szerint halmozható, de nem tudni, hány szintig)")
        if t.tomeg_ellentmondas():
            akadalyok.append(f"{nev}: ellentmondásos tömeg")
    return akadalyok


def adatlap_akadalyok(lap: em.Adatlap) -> list[str]:
    """A (felhasználó által ellenőrzött) adatlap alapján: elindítható-e a számítás."""
    akadalyok = []
    for elotag, cimke in (("f", "felrakás"), ("l", "lerakás")):
        if not (getattr(lap, f"{elotag}_hely").strip() or getattr(lap, f"{elotag}_irsz").strip()):
            akadalyok.append(f"hiányzik a {cimke} helye")
        if not getattr(lap, f"{elotag}_orszag"):
            akadalyok.append(f"hiányzik a {cimke} országa")
    if not lap.tetelek:
        akadalyok.append("nincs rakománytétel")
    for i, t in enumerate(lap.tetelek, start=1):
        if min(t.darab, t.hossz_cm, t.szelesseg_cm, t.magassag_cm, t.suly_kg) <= 0:
            akadalyok.append(f"{i}. tétel: hiányos alapadat")
        if not t.halmozas_ismert:
            akadalyok.append(f"{i}. tétel: a halmozhatóság nincs megerősítve")
    return akadalyok


# ---------------------------------------------------------------------------
# Párhuzamos számítás
# ---------------------------------------------------------------------------


@dataclass
class ReszEredmeny:
    terv: Optional[RakodasiTerv] = None
    terv_hiba: Optional[str] = None
    km: Optional[float] = None
    km_hiba: Optional[str] = None
    km_forras: str = ""
    idotartam_s: float = 0.0


def _rakomany_szamitas(csoportok: tuple[RakomanyCsoport, ...], pk: Potkocsi, cfg: ElszamolasiKonfig,
                       idokorlat_s: float, pakolo) -> RakodasiTerv:
    if not csoportok:
        raise ValueError("Nincs érvényes rakománycsoport.")
    return tervez(list(csoportok), pk, cfg, idokorlat_s, pakolo=pakolo)


def _tavolsag_szamitas(honnan: str, hova: str, kulcs: Optional[str], tavolsag_fv,
                       ismert_km: Optional[float] = None) -> float:
    if ismert_km and ismert_km > 0:
        return float(ismert_km)
    if not kulcs:
        raise tav.TavolsagHiba("Nincs Google Maps-kulcs (GOOGLE_MAPS_API_KEY) – a távolságot kézzel kell megadni.")
    return float(tavolsag_fv(honnan, hova, kulcs).km)


def parhuzamos_szamitas(
    csoportok: list[RakomanyCsoport], pk: Potkocsi, cfg: ElszamolasiKonfig, idokorlat_s: float,
    honnan: str, hova: str, google_kulcs: Optional[str],
    tavolsag_fv: Optional[Callable] = None, pakolo=None, ismert_km: Optional[float] = None,
) -> ReszEredmeny:
    """A rakományszámítás (LDM + elhelyezés) és a távolságszámítás egyszerre, két szálon.

    A szálak nem írnak közös állapotba; mindkettő hibáját külön, szövegesen adja vissza.
    `ismert_km`: a Fuvardíj fülön már megadott távolság – ilyenkor nincs újabb (fizetős) Google-hívás.
    """
    tavolsag_fv = tavolsag_fv or tav.google_tavolsag
    kezdet = time.perf_counter()
    e = ReszEredmeny()
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="ajanlat") as vegrehajto:
        f_rakomany = vegrehajto.submit(_rakomany_szamitas, tuple(csoportok), pk, cfg, idokorlat_s, pakolo)
        f_tav = vegrehajto.submit(_tavolsag_szamitas, honnan, hova, google_kulcs, tavolsag_fv, ismert_km)
        try:
            e.terv = f_rakomany.result()
        except ValueError as exc:
            e.terv_hiba = str(exc)
        except Exception as exc:  # váratlan hiba se akassza meg a másik ágat
            e.terv_hiba = f"A rakományszámítás nem sikerült: {exc}"
        try:
            e.km = f_tav.result()
            e.km_forras = ("Fuvardíj fül (megadott távolság)" if ismert_km and ismert_km > 0
                           else f"Google Maps: {_szam(e.km, 1)} km ({honnan} → {hova})")
        except tav.TavolsagHiba as exc:
            e.km_hiba = str(exc)
        except Exception as exc:
            e.km_hiba = f"A távolságszámítás nem sikerült: {exc}"
    e.idotartam_s = time.perf_counter() - kezdet
    return e


# ---------------------------------------------------------------------------
# Fuvardíj (a Fuvardíj fül logikája szerint, a meglévő függvényekkel)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DijBeallitasok:
    """A Fuvardíj fül aktuális díjparaméterei – a felhasználó adja meg, az e-mailből soha nem jönnek."""

    km_alapu: bool = True
    penznem: str = "EUR"
    arfolyam: float = 1.0  # Ft/€, csak km-alapú díjnál HUF pénznemben
    eur_per_km: float = 0.0
    szolgaltatas: str = fp.SZOLG_AUTO
    ltl_csoport: Optional[int] = None
    alvallalkozoi_dij_eur: float = 0.0
    dij_per_ldm: float = 0.0
    ldm_alap: str = LDM_ELSZAMOLASI
    minimum_dij: float = 0.0
    utdij: float = 0.0
    uzemanyag_pct: float = 0.0
    varakozas_ora: float = 0.0
    varakozas_oradij: float = 0.0
    egyeb_felar: float = 0.0
    arazas_mod: str = "haszonkulcs"
    szazalek: float = 15.0
    fix_profit: float = 0.0


class DijHiba(ValueError):
    pass


def dij_ldm(terv: RakodasiTerv, ldm_alap: str) -> float:
    if ldm_alap == LDM_FIZIKAI:
        return terv.fizikai_ldm
    if ldm_alap == LDM_ELMELETI:
        return terv.elmeleti_ldm
    return terv.elszamolas.elszamolasi_ldm


def fuvardij_szamitas(terv: RakodasiTerv, km: float, f_orszag: str, l_orszag: str,
                      b: DijBeallitasok) -> tuple[Optional[fp.KmDijEredmeny], DijEredmeny]:
    ldm = dij_ldm(terv, b.ldm_alap)
    km_e = None
    kulso = None
    if b.km_alapu:
        arfolyam = b.arfolyam if b.penznem == "HUF" else 1.0
        v = rt.viszonylat(f_orszag, l_orszag)
        if v.egyedi and not v.tiltott:
            if b.alvallalkozoi_dij_eur <= 0:
                raise DijHiba("Ehhez a viszonylathoz alvállalkozói díj kell – adja meg a 💶 Fuvardíj fülön.")
            kulso = b.alvallalkozoi_dij_eur * arfolyam
        else:
            try:
                km_e = fp.szamol_km_dij(f_orszag, l_orszag, km=km, eur_per_km=b.eur_per_km, ldm=ldm or None,
                                        szolgaltatas=b.szolgaltatas, csoport_felulir=b.ltl_csoport)
            except fp.KmDijHiba as exc:
                raise DijHiba(str(exc)) from exc
            kulso = km_e.alapdij * arfolyam
    dij = szamol_dij(DijParameterek(
        ldm=ldm, dij_per_ldm=b.dij_per_ldm, penznem=b.penznem, minimum_dij=b.minimum_dij, utdij=b.utdij,
        uzemanyag_pct=b.uzemanyag_pct, varakozas_ora=b.varakozas_ora, varakozas_oradij=b.varakozas_oradij,
        egyeb_felar=b.egyeb_felar, arazas_mod=b.arazas_mod, szazalek=b.szazalek, fix_profit=b.fix_profit,
        kulso_alapdij=kulso,
    ))
    return km_e, dij


# ---------------------------------------------------------------------------
# Fuvarajánlat-tervezet
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AjanlatAdatok:
    """Az ajánlathoz az adatlapról átvett szöveges adatok (a fő folyamat adja át)."""

    honnan: str
    hova: str
    hivatkozas: str = ""
    kapcsolattarto: str = ""
    felrakas_datum: str = ""
    lerakas_datum: str = ""
    arunev: str = ""
    potkocsi: str = ""
    kulonleges: tuple[str, ...] = ()


def _szam(x: float, tizedes: int = 2) -> str:
    return f"{x:,.{tizedes}f}".replace(",", " ").replace(".", ",")


def _penz(x: float, penznem: str) -> str:
    return f"{_szam(x, 0 if penznem == 'HUF' else 2)} {'Ft' if penznem == 'HUF' else '€'}"


def ajanlat_szovege(a: AjanlatAdatok, terv: RakodasiTerv, km: float, dij: DijEredmeny,
                    km_e: Optional[fp.KmDijEredmeny], ldm_alap: str = LDM_ELSZAMOLASI) -> str:
    """Ügyfélnek szóló ajánlattervezet. Csak kiszámolt vagy a levélből jóváhagyott adatot tartalmaz;
    érvényességi időt, feltételt nem talál ki. Elküldés előtt a felhasználó ellenőrzi és szerkeszti."""
    targy = f"Fuvarajánlat – {a.hivatkozas}" if a.hivatkozas else f"Fuvarajánlat – {a.honnan} → {a.hova}"
    szolg = km_e.szolgaltatas if km_e else ""
    sorok = [
        f"Tárgy: {targy}",
        "",
        f"Tisztelt {a.kapcsolattarto}!" if a.kapcsolattarto else "Tisztelt Partnerünk!",
        "",
        "Köszönjük ajánlatkérését. A megadott adatok alapján az alábbi ajánlatot adjuk:",
        "",
        f"Viszonylat: {a.honnan} → {a.hova} ({_szam(km, 0)} km)",
    ]
    if a.felrakas_datum or a.lerakas_datum:
        sorok.append(f"Felrakás: {a.felrakas_datum or 'egyeztetés szerint'} · Lerakás: {a.lerakas_datum or 'egyeztetés szerint'}")
    rakomany = f"{terv.darab} egység, {_szam(terv.ossz_suly_kg, 0)} kg"
    if a.arunev:
        rakomany = f"{a.arunev} – {rakomany}"
    sorok.append(f"Rakomány: {rakomany}")
    sorok.append(f"Rakományméter: {_szam(dij_ldm(terv, ldm_alap))} LDM"
                 + (" (elszámolási)" if ldm_alap == LDM_ELSZAMOLASI else ""))
    if szolg in (fp.SZOLG_FTL, fp.SZOLG_LTL):
        sorok.append(f"Szolgáltatás: {'komplett rakomány (FTL)' if szolg == fp.SZOLG_FTL else 'részrakomány (LTL)'}")
    if a.potkocsi:
        sorok.append(f"Jármű: {a.potkocsi} pótkocsi")
    sorok += ["", f"Fuvardíj: {_penz(dij.ajanlott_ar, dij.penznem)} + ÁFA (nettó)", ""]
    if a.kulonleges:
        sorok.append("Különleges igények (az árban külön nem szerepelnek, egyeztetendők): " + "; ".join(a.kulonleges))
    if not terv.berakhato:
        sorok.append("Megjegyzés: a rakomány elhelyezhetősége a megadott adatokkal nem igazolt – egyeztetés szükséges.")
    sorok += [
        "Az ajánlat a megadott rakományadatokon alapul; eltérő méret, tömeg vagy halmozhatóság esetén a díj változhat.",
        "",
        "Üdvözlettel:",
    ]
    return "\n".join(sorok)


# ---------------------------------------------------------------------------
# Teljes folyamat
# ---------------------------------------------------------------------------


@dataclass
class FolyamatEredmeny:
    resz: ReszEredmeny
    km_dij: Optional[fp.KmDijEredmeny] = None
    dij: Optional[DijEredmeny] = None
    dij_hiba: Optional[str] = None
    ajanlat: str = ""
    lepesek: list[tuple[str, str, str]] = field(default_factory=list)  # (lépés, állapot, részlet)

    @property
    def sikeres(self) -> bool:
        return self.dij is not None and bool(self.ajanlat)


def folyamat(
    csoportok: list[RakomanyCsoport], pk: Potkocsi, cfg: ElszamolasiKonfig, idokorlat_s: float,
    honnan: str, hova: str, f_orszag: str, l_orszag: str, google_kulcs: Optional[str],
    beallitasok: DijBeallitasok, ajanlat_adatok: AjanlatAdatok,
    tavolsag_fv: Optional[Callable] = None, pakolo=None, ismert_km: Optional[float] = None,
) -> FolyamatEredmeny:
    """3. párhuzamos számítás → 4. díj (csak ha mindkettő sikerült) → 5. ajánlattervezet."""
    resz = parhuzamos_szamitas(csoportok, pk, cfg, idokorlat_s, honnan, hova, google_kulcs, tavolsag_fv, pakolo,
                               ismert_km)
    e = FolyamatEredmeny(resz=resz)
    if resz.terv:
        e.lepesek.append(("Rakományszámítás", OK, f"elszámolási LDM {_szam(resz.terv.elszamolas.elszamolasi_ldm)}, "
                                                  f"fizikai LDM {_szam(resz.terv.fizikai_ldm)}"))
    else:
        e.lepesek.append(("Rakományszámítás", HIBA, resz.terv_hiba or ""))
    if resz.km is not None:
        e.lepesek.append(("Távolságszámítás", OK, f"{_szam(resz.km, 0)} km"))
    else:
        e.lepesek.append(("Távolságszámítás", HIBA, resz.km_hiba or ""))

    if not (resz.terv and resz.km is not None):
        e.lepesek.append(("Fuvardíjszámítás", KIMARADT, "csak mindkét számítás sikere után indul"))
        e.lepesek.append(("Fuvarajánlat", KIMARADT, "nincs díj"))
        return e
    try:
        e.km_dij, e.dij = fuvardij_szamitas(resz.terv, resz.km, f_orszag, l_orszag, beallitasok)
    except (DijHiba, ValueError) as exc:
        e.dij_hiba = str(exc)
        e.lepesek.append(("Fuvardíjszámítás", HIBA, e.dij_hiba))
        e.lepesek.append(("Fuvarajánlat", KIMARADT, "nincs díj"))
        return e
    e.lepesek.append(("Fuvardíjszámítás", OK, f"ajánlott ár {_penz(e.dij.ajanlott_ar, e.dij.penznem)}"))
    e.ajanlat = ajanlat_szovege(ajanlat_adatok, resz.terv, resz.km, e.dij, e.km_dij, beallitasok.ldm_alap)
    e.lepesek.append(("Fuvarajánlat", OK, "tervezet elkészült – küldés előtt ellenőrizze"))
    return e
