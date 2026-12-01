"""Memóriában futó Google Sheets API (v4) utánzat a tesztekhez – hálózat és Google-fiók nélkül."""

import re
import urllib.parse

import sheets_client as sc


class Valasz:
    def __init__(self, status: int, adat=None):
        self.status_code = status
        self._adat = adat if adat is not None else {}
        self.content = b"{}"

    def json(self):
        return self._adat


def _oszlop(betu: str) -> int:
    return ord(betu.upper()) - ord("A")


class HamisSheets:
    """A `SheetsKliens` által használt végpontok: metaadat, values.get/put/append, batchUpdate (addSheet)."""

    def __init__(self, spreadsheet_id: str = "teszt-tabla"):
        self.spreadsheet_id = spreadsheet_id
        self.lapok: dict[str, list[list]] = {}
        self.lap_idk: dict[str, int] = {}
        self.formazasok: list[dict] = []
        self.hivasok: list[tuple[str, str]] = []
        self.hiba: int | None = None  # pl. 403 – minden hívás erre fut

    def lap_hozzaadasa(self, nev: str) -> None:
        self.lapok.setdefault(nev, [])
        self.lap_idk.setdefault(nev, len(self.lap_idk) + 100)

    def request(self, method, url, params=None, json=None, timeout=None, **_):
        self.hivasok.append((method, url))
        if self.hiba:
            return Valasz(self.hiba, {"error": {"message": "teszthiba"}})
        alap = f"{sc.API}/{self.spreadsheet_id}"
        assert url.startswith(alap), url
        ut = url[len(alap):]
        if ut == "" and method == "GET":
            return Valasz(200, {"sheets": [{"properties": {"title": t, "sheetId": i}} for t, i in self.lap_idk.items()]})
        if ut == ":batchUpdate":
            for k in json["requests"]:
                if "addSheet" in k:
                    self.lap_hozzaadasa(k["addSheet"]["properties"]["title"])
                else:
                    self.formazasok.append(k)
            return Valasz(200, {})
        m = re.fullmatch(r"/values/([^:]+)(:append)?", ut)
        assert m, ut
        tartomany = urllib.parse.unquote(m.group(1))
        lap, cellak = re.fullmatch(r"'(.+)'!(.+)", tartomany).groups()
        if lap not in self.lapok:
            return Valasz(400, {"error": {"message": f"Unable to parse range: {tartomany}"}})
        sorok = self.lapok[lap]
        if m.group(2):  # append
            assert params["valueInputOption"] == "RAW"
            sorok.extend([list(s) for s in json["values"]])
            return Valasz(200, {})
        if method == "PUT":
            kezdo = int(re.match(r"[A-Z]+(\d+)", cellak).group(1)) - 1
            while len(sorok) < kezdo + len(json["values"]):
                sorok.append([])
            for i, s in enumerate(json["values"]):
                sorok[kezdo + i] = list(s)
            return Valasz(200, {})
        # GET values: A1:J1 vagy A2:J
        mm = re.fullmatch(r"([A-Z])(\d+):([A-Z])(\d*)", cellak)
        a, r1, b, r2 = mm.groups()
        r1, r2 = int(r1) - 1, (int(r2) if r2 else len(sorok))
        ki = [s[_oszlop(a):_oszlop(b) + 1] for s in sorok[r1:r2]]
        while ki and not any(str(x) != "" for x in ki[-1]):
            ki.pop()
        return Valasz(200, {"values": ki} if ki else {})

    # Kényelmi segédek a tesztekhez
    def fo(self) -> list[list]:
        return self.lapok.get(sc.FO_LAP, [])[1:]

    def tech(self) -> list[list]:
        return self.lapok.get(sc.TECH_LAP, [])[1:]
