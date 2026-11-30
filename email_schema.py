"""Az e-mailből kinyert fuvarigény adatszerkezete.

Minden mezőt egy (érték, bizonyosság, megjegyzés) hármasként tárolunk, hogy a
felület külön tudja jelezni, mi egyértelmű, mi bizonytalan, és mi hiányzik.
A modul Streamlit- és AI-független: csak az adatszerkezetet és az abból
levezethető ellenőrzéseket tartalmazza.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Union

Ertek = Union[str, float, int, bool, None]


class Bizonyossag(str, Enum):
    BIZTOS = "biztos"
    BIZONYTALAN = "bizonytalan"
    HIANYZIK = "hianyzik"


BIZONYOSSAG_CIMKE = {
    Bizonyossag.BIZTOS: "felismert",
    Bizonyossag.BIZONYTALAN: "bizonytalan",
    Bizonyossag.HIANYZIK: "hiányzik",
}


@dataclass
class KinyertMezo:
    """Egy kinyert adat: érték, megbízhatóság és (ha van) indoklás/megjegyzés."""

    ertek: Ertek = None
    bizonyossag: Bizonyossag = Bizonyossag.HIANYZIK
    megjegyzes: str = ""

    @property
    def ismert(self) -> bool:
        return self.bizonyossag != Bizonyossag.HIANYZIK and self.ertek is not None

    @classmethod
    def ures(cls) -> "KinyertMezo":
        return cls(None, Bizonyossag.HIANYZIK, "")

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "KinyertMezo":
        if d is None or d == "" or d == {}:
            return cls.ures()
        if not isinstance(d, dict):
            # Séma szerinti objektum helyett puszta érték: átvesszük, de ellenőrzendőként jelöljük.
            return cls(ertek=d, bizonyossag=Bizonyossag.BIZONYTALAN,
                       megjegyzes="az AI nem a várt formátumban adta meg – ellenőrizze")
        try:
            bizonyossag = Bizonyossag(d.get("bizonyossag", "hianyzik"))
        except ValueError:
            bizonyossag = Bizonyossag.HIANYZIK
        ertek = d.get("ertek")
        if ertek is None:
            bizonyossag = Bizonyossag.HIANYZIK
        return cls(ertek=ertek, bizonyossag=bizonyossag, megjegyzes=(d.get("megjegyzes") or "").strip())


def _szam_mezo(d, egesz: bool = False) -> KinyertMezo:
    """Számmező: szövegként kapott számot („120”, „1 200,5”) számmá alakít; ha nem szám, hiányzónak
    jelöli megjegyzéssel – nem találja ki az értéket."""
    m = KinyertMezo.from_dict(d)
    if m.ertek is None or isinstance(m.ertek, bool) or isinstance(m.ertek, (int, float)):
        if isinstance(m.ertek, bool):
            return KinyertMezo(None, Bizonyossag.HIANYZIK, f"nem számérték: {m.ertek}")
        return m
    szoveg = str(m.ertek).replace(" ", "").replace(" ", "").replace(",", ".")
    try:
        szam = float(szoveg)
    except ValueError:
        return KinyertMezo(None, Bizonyossag.HIANYZIK, f"nem értelmezhető szám: „{m.ertek}” – adja meg kézzel")
    if egesz:
        if szam != int(szam):
            return KinyertMezo(None, Bizonyossag.HIANYZIK, f"nem egész szám: „{m.ertek}” – adja meg kézzel")
        szam = int(szam)
    return KinyertMezo(szam, m.bizonyossag, m.megjegyzes)


@dataclass
class RakomanyTetelAdat:
    """Egy rakománytétel: darabszám, méretek (cm), tömeg (kg), halmozhatóság."""

    nev: KinyertMezo = field(default_factory=KinyertMezo.ures)
    darab: KinyertMezo = field(default_factory=KinyertMezo.ures)
    hossz_cm: KinyertMezo = field(default_factory=KinyertMezo.ures)
    szelesseg_cm: KinyertMezo = field(default_factory=KinyertMezo.ures)
    magassag_cm: KinyertMezo = field(default_factory=KinyertMezo.ures)
    suly_kg: KinyertMezo = field(default_factory=KinyertMezo.ures)
    halmozhato: KinyertMezo = field(default_factory=KinyertMezo.ures)
    halmozasi_szint: KinyertMezo = field(default_factory=KinyertMezo.ures)
    raklaptipus: KinyertMezo = field(default_factory=KinyertMezo.ures)  # "EUR" | "ipari" | "fél" | "egyedi"
    suly_megadas: KinyertMezo = field(default_factory=KinyertMezo.ures)  # "egyseg" | "ossz" – ahogy a levél adta
    ossz_suly_kg: KinyertMezo = field(default_factory=KinyertMezo.ures)  # a levélben szereplő összes tömeg
    forgathato: KinyertMezo = field(default_factory=KinyertMezo.ures)

    @property
    def alapadatok_ismertek(self) -> bool:
        """A kalkulátorhoz feltétlenül szükséges mezők (darab, méret, súly) megvannak-e."""
        return all(m.ismert for m in (self.darab, self.hossz_cm, self.szelesseg_cm, self.magassag_cm, self.suly_kg))

    @property
    def ossztomeg_kg(self) -> Optional[float]:
        if self.darab.ismert and self.suly_kg.ismert:
            try:
                return float(self.darab.ertek) * float(self.suly_kg.ertek)
            except (TypeError, ValueError):
                return None
        return None

    @classmethod
    def from_dict(cls, d: dict) -> "RakomanyTetelAdat":
        return cls(
            nev=KinyertMezo.from_dict(d.get("nev")),
            darab=_szam_mezo(d.get("darab"), egesz=True),
            hossz_cm=_szam_mezo(d.get("hossz_cm")),
            szelesseg_cm=_szam_mezo(d.get("szelesseg_cm")),
            magassag_cm=_szam_mezo(d.get("magassag_cm")),
            suly_kg=_szam_mezo(d.get("suly_kg")),
            halmozhato=KinyertMezo.from_dict(d.get("halmozhato")),
            halmozasi_szint=_szam_mezo(d.get("halmozasi_szint"), egesz=True),
            raklaptipus=KinyertMezo.from_dict(d.get("raklaptipus")),
            suly_megadas=KinyertMezo.from_dict(d.get("suly_megadas")),
            ossz_suly_kg=_szam_mezo(d.get("ossz_suly_kg")),
            forgathato=KinyertMezo.from_dict(d.get("forgathato")),
        )

    def tomeg_ellentmondas(self) -> Optional[str]:
        """Ha a levél összes tömege és a darab × egységsúly nem egyezik, annak leírása."""
        if not (self.darab.ismert and self.suly_kg.ismert and self.ossz_suly_kg.ismert):
            return None
        try:
            szamolt = float(self.darab.ertek) * float(self.suly_kg.ertek)
            megadott = float(self.ossz_suly_kg.ertek)
        except (TypeError, ValueError):
            return None
        if abs(szamolt - megadott) > 0.5:
            return (f"darab × egységsúly = {szamolt:g} kg, de a levélben szereplő összes tömeg "
                    f"{megadott:g} kg")
        return None


@dataclass
class FuvarIgenyAdat:
    """Egy e-mailből kinyert teljes fuvarigény."""

    felrakas_hely: KinyertMezo = field(default_factory=KinyertMezo.ures)
    felrakas_orszagkod: KinyertMezo = field(default_factory=KinyertMezo.ures)
    felrakas_irsz: KinyertMezo = field(default_factory=KinyertMezo.ures)
    felrakas_cim: KinyertMezo = field(default_factory=KinyertMezo.ures)
    felrakas_datum: KinyertMezo = field(default_factory=KinyertMezo.ures)
    lerakas_hely: KinyertMezo = field(default_factory=KinyertMezo.ures)
    lerakas_orszagkod: KinyertMezo = field(default_factory=KinyertMezo.ures)
    lerakas_irsz: KinyertMezo = field(default_factory=KinyertMezo.ures)
    lerakas_cim: KinyertMezo = field(default_factory=KinyertMezo.ures)
    lerakas_datum: KinyertMezo = field(default_factory=KinyertMezo.ures)
    rakomany_megnevezese: KinyertMezo = field(default_factory=KinyertMezo.ures)
    jarmuigeny: KinyertMezo = field(default_factory=KinyertMezo.ures)
    # Ajánlatkérés adatai
    megbizo_ceg: KinyertMezo = field(default_factory=KinyertMezo.ures)
    kapcsolattarto_nev: KinyertMezo = field(default_factory=KinyertMezo.ures)
    kapcsolattarto_email: KinyertMezo = field(default_factory=KinyertMezo.ures)
    kapcsolattarto_telefon: KinyertMezo = field(default_factory=KinyertMezo.ures)
    hivatkozasi_szam: KinyertMezo = field(default_factory=KinyertMezo.ures)
    valaszadasi_hatarido: KinyertMezo = field(default_factory=KinyertMezo.ures)
    # Szolgáltatás, jármű, útvonal
    szolgaltatas: KinyertMezo = field(default_factory=KinyertMezo.ures)  # "FTL" | "LTL"
    penznem: KinyertMezo = field(default_factory=KinyertMezo.ures)  # "EUR" | "HUF"
    potkocsi_tipus: KinyertMezo = field(default_factory=KinyertMezo.ures)  # "normál" | "semi-mega" | "mega" | "hűtős"
    felrako_helyek_szama: KinyertMezo = field(default_factory=KinyertMezo.ures)
    lerako_helyek_szama: KinyertMezo = field(default_factory=KinyertMezo.ures)
    ugyfel_celar: KinyertMezo = field(default_factory=KinyertMezo.ures)  # csak tájékoztató
    kulonleges_igenyek: list[str] = field(default_factory=list)
    tetelek: list[RakomanyTetelAdat] = field(default_factory=list)
    altalanos_megjegyzesek: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "FuvarIgenyAdat":
        return cls(
            felrakas_hely=KinyertMezo.from_dict(d.get("felrakas_hely")),
            felrakas_orszagkod=KinyertMezo.from_dict(d.get("felrakas_orszagkod")),
            felrakas_irsz=KinyertMezo.from_dict(d.get("felrakas_irsz")),
            felrakas_cim=KinyertMezo.from_dict(d.get("felrakas_cim")),
            felrakas_datum=KinyertMezo.from_dict(d.get("felrakas_datum")),
            lerakas_hely=KinyertMezo.from_dict(d.get("lerakas_hely")),
            lerakas_orszagkod=KinyertMezo.from_dict(d.get("lerakas_orszagkod")),
            lerakas_irsz=KinyertMezo.from_dict(d.get("lerakas_irsz")),
            lerakas_cim=KinyertMezo.from_dict(d.get("lerakas_cim")),
            lerakas_datum=KinyertMezo.from_dict(d.get("lerakas_datum")),
            rakomany_megnevezese=KinyertMezo.from_dict(d.get("rakomany_megnevezese")),
            jarmuigeny=KinyertMezo.from_dict(d.get("jarmuigeny")),
            megbizo_ceg=KinyertMezo.from_dict(d.get("megbizo_ceg")),
            kapcsolattarto_nev=KinyertMezo.from_dict(d.get("kapcsolattarto_nev")),
            kapcsolattarto_email=KinyertMezo.from_dict(d.get("kapcsolattarto_email")),
            kapcsolattarto_telefon=KinyertMezo.from_dict(d.get("kapcsolattarto_telefon")),
            hivatkozasi_szam=KinyertMezo.from_dict(d.get("hivatkozasi_szam")),
            valaszadasi_hatarido=KinyertMezo.from_dict(d.get("valaszadasi_hatarido")),
            szolgaltatas=KinyertMezo.from_dict(d.get("szolgaltatas")),
            penznem=KinyertMezo.from_dict(d.get("penznem")),
            potkocsi_tipus=KinyertMezo.from_dict(d.get("potkocsi_tipus")),
            felrako_helyek_szama=KinyertMezo.from_dict(d.get("felrako_helyek_szama")),
            lerako_helyek_szama=KinyertMezo.from_dict(d.get("lerako_helyek_szama")),
            ugyfel_celar=KinyertMezo.from_dict(d.get("ugyfel_celar")),
            kulonleges_igenyek=[str(x).strip() for x in d.get("kulonleges_igenyek") or [] if str(x).strip()],
            tetelek=[RakomanyTetelAdat.from_dict(t) for t in d.get("tetelek") or []],
            altalanos_megjegyzesek=[str(x).strip() for x in d.get("altalanos_megjegyzesek") or [] if str(x).strip()],
        )


# A fuvarozási (nem rakomány-) mezők felirata, a hiányzó/bizonytalan lista összeállításához.
_FUVAR_MEZO_CIMKE = {
    "felrakas_hely": "felrakási hely",
    "felrakas_orszagkod": "felrakási ország",
    "felrakas_irsz": "felrakási irányítószám",
    "felrakas_cim": "felrakási cím",
    "felrakas_datum": "felrakási időpont",
    "lerakas_hely": "lerakási hely",
    "lerakas_orszagkod": "lerakási ország",
    "lerakas_irsz": "lerakási irányítószám",
    "lerakas_cim": "lerakási cím",
    "lerakas_datum": "lerakási időpont",
    "rakomany_megnevezese": "rakomány megnevezése",
    "jarmuigeny": "járműigény",
}
# Nem kötelező mezők: hiányukat nem soroljuk fel, csak a bizonytalanságukat.
_OPCIONALIS_MEZO_CIMKE = {
    "megbizo_ceg": "megbízó", "kapcsolattarto_nev": "kapcsolattartó", "kapcsolattarto_email": "kapcsolattartó e-mail",
    "kapcsolattarto_telefon": "kapcsolattartó telefon", "hivatkozasi_szam": "hivatkozási szám",
    "valaszadasi_hatarido": "válaszadási határidő", "szolgaltatas": "kért szolgáltatás", "penznem": "pénznem",
    "potkocsi_tipus": "pótkocsitípus", "felrako_helyek_szama": "felrakóhelyek száma",
    "lerako_helyek_szama": "lerakóhelyek száma", "ugyfel_celar": "ügyfél célára",
}
_TETEL_MEZO_CIMKE = {
    "darab": "darabszám", "hossz_cm": "hosszúság", "szelesseg_cm": "szélesség",
    "magassag_cm": "magasság", "suly_kg": "tömeg", "halmozhato": "halmozhatóság",
}


def hianyzo_es_bizonytalan_mezok(adat: FuvarIgenyAdat) -> tuple[list[str], list[str]]:
    """(hiányzó mezők, bizonytalan mezők) emberi olvasható feliratokkal."""
    hianyzik, bizonytalan = [], []
    for nev, cimke in _FUVAR_MEZO_CIMKE.items():
        mezo: KinyertMezo = getattr(adat, nev)
        if mezo.bizonyossag == Bizonyossag.HIANYZIK:
            hianyzik.append(cimke)
        elif mezo.bizonyossag == Bizonyossag.BIZONYTALAN:
            bizonytalan.append(cimke + (f" ({mezo.megjegyzes})" if mezo.megjegyzes else ""))
    for nev, cimke in _OPCIONALIS_MEZO_CIMKE.items():
        mezo = getattr(adat, nev)
        if mezo.bizonyossag == Bizonyossag.BIZONYTALAN:
            bizonytalan.append(cimke + (f" ({mezo.megjegyzes})" if mezo.megjegyzes else ""))
    if not adat.tetelek:
        hianyzik.append("rakománytételek")
    for i, t in enumerate(adat.tetelek, start=1):
        elotag = f"{i}. tétel" if len(adat.tetelek) > 1 else "rakomány"
        for nev, cimke in _TETEL_MEZO_CIMKE.items():
            mezo: KinyertMezo = getattr(t, nev)
            if mezo.bizonyossag == Bizonyossag.HIANYZIK:
                hianyzik.append(f"{elotag}: {cimke}")
            elif mezo.bizonyossag == Bizonyossag.BIZONYTALAN:
                bizonytalan.append(f"{elotag}: {cimke}" + (f" ({mezo.megjegyzes})" if mezo.megjegyzes else ""))
        ellentmondas = t.tomeg_ellentmondas()
        if ellentmondas:
            bizonytalan.append(f"{elotag}: tömeg – ellentmondás: {ellentmondas}")
    return hianyzik, bizonytalan
