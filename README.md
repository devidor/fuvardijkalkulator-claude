# 🚚 Fuvardíjkalkulátor 3.0 – rakománytervező

Magyar nyelvű Streamlit alkalmazás fuvarszervezőknek: elméleti, fizikai, tömegalapú és elszámolási
rakományméter (LDM), optimalizált raklapelrendezés, halmozási ellenőrzés, fuvarozónak küldhető
rakodási terv és fuvardíj-becslés.

## Funkciók

- **Pótkocsitípusok** (cm): Normál 1360 × 245 × 270, Semi-mega 1360 × 245 × 285, Mega 1360 × 245 × 300,
  vagy egyedi méret; a ténylegesen szabad rakodótér külön megadható.
- **Rakománycsoportok**: darabszám, méret (cm), tömeg egységenként vagy összesen, halmozhatóság
  (nem / 2 / 3 / 4 / egyedi szint), 90°-os forgathatóság, halomban eltérő tájolás, alsó egység
  megengedett felső terhelése. Különböző méretű egységek együtt is kezelhetők.
- **Elméleti LDM** = darab × hossz × szélesség ÷ (245 × 100) – területalapú alsó becslés.
- **Fizikai LDM**: kétdimenziós téglalap-elhelyezés (2D strip packing) – heurisztikák, alsó korlát és
  idő­korlátos pontos keresés. A bizonyított optimumot és a közelítő megoldást egyértelműen megkülönbözteti.
- **Tömegalapú és elszámolási LDM**: össztömeg ÷ 1750 kg/LDM (módosítható), elszámolási LDM =
  MAX(fizikai, tömegalapú), konfigurálható kerekítéssel.
- **Halmozás**: halommagasság, belmagasság, ráterhelés, túlnyúlás, felváltva forgatott halmozás;
  hiányzó adatnál „Nem igazolt” állapot.
- **3D rakodási nézet** (forgatható, nagyítható; halmok szintenként).
- **Felülnézeti rakodási ábra** (méretarányos): lefedett terület, szabad területek, felhasznált sáv,
  kihasználtság, elhelyezési koordináták, automatikus átfedés-ellenőrzés.
- **Tervezett / visszaigazolt / tényleges LDM** külön kezelve, eltérésekkel és indokkal.
- **Rakodási terv export** (nyomtatható HTML, visszaigazolási mezőkkel) és CSV-k.
- **Fuvardíj**: EUR vagy HUF / LDM, minimumdíj, felárak, haszonkulcs vagy árrés.
- **AI e-mail-feldolgozás**: beillesztett fuvardíj-ajánlatkérésből kinyeri a fuvarozási adatokat
  (felrakás/lerakás helye, országa, irányítószáma, dátuma, árumegnevezés, járműigény), az ajánlatkérés
  adatait (megbízó, kapcsolattartó, hivatkozási szám, határidő), a kért szolgáltatást (FTL/LTL), pénznemet,
  pótkocsitípust, különleges igényeket, és a rakománytételeket (darabszám, hosszúság, szélesség, magasság,
  tömeg, halmozhatóság, raklaptípus). Amit a levél nem mond ki egyértelműen, azt **nem találja ki** –
  hiányzóként vagy bizonytalanként jelzi.
- **Párhuzamos kitöltés**: jóváhagyás után egyetlen kattintással kitölti a Rakomány fület, a pótkocsitípust,
  a Fuvardíj fül viszonylatát, szolgáltatását és pénznemét, valamint a Visszaigazolás fület; Google
  Maps-kulccsal a távolságot is lekéri, és azonnal megmutatja az LDM-et, a km-t és az ajánlott árat. Átadás
  előtt egy táblázat mutatja, mi hova kerül; kézzel átírt mezőt csak megerősítés után ír felül, díjparamétert
  (€/km, szorzó, profit, pótdíj, árfolyam) soha nem tölt ki.

- **Gmail-integráció** (csak olvasás): az AI-fülön Gmail-fiók csatlakoztatható (OAuth 2.0); a legutóbbi 10 levél
  közül a program kiemeli a valószínű fuvarajánlat-kéréseket, a kiválasztott levélből kinyeri az adatokat, és
  megfelelő adatok esetén automatikusan kitölti a Rakomány és a Fuvardíj fület, **párhuzamosan** kiszámolja a
  rakományt és a távolságot, majd a díjat, és előkészíti a fuvarajánlat-tervezetet. Lásd:
  [Gmail-integráció](#gmail-integráció).

## Használati útmutató (röviden)

1. Oldalsáv: válassza ki a pótkocsitípust; szükség esetén adja meg az eltérő szabad rakodóteret,
   az elszámolási indexet és a kerekítést.
2. **AI e-mail-feldolgozás** fül (opcionális): illessze be az ajánlatkérő e-mailt, kattintson a
   „Fuvaradatok kinyerése” gombra, ellenőrizze/javítsa az adatlapot, nézze át a kitöltési tervet
   (csere vagy hozzáadás), majd az „Átadás a FuvarDíj kalkulátornak” gombbal töltse ki egyszerre a
   Rakomány, a Fuvardíj és a Visszaigazolás fület. Az eredmény-összefoglaló az AI fülön marad. Lásd lent: [AI e-mail-feldolgozás beállítása](#ai-e-mail-feldolgozás-beállítása).
3. **Rakomány** fül: vegye fel a rakománycsoportokat (kézzel, példával, vagy az AI-fülről átadva).
   A jobb oldali eredménypanel és alatta a rakodási terv minden módosításkor újraszámolódik.
4. **Visszaigazolás** fül: töltse le a rakodási tervet, küldje el a fuvarozónak, majd rögzítse a
   visszaigazolt és a rakodás utáni tényleges LDM-et.
5. **Fuvardíj** fül: válassza ki a díj LDM-alapját (alapértelmezés: elszámolási LDM) és a díjtételeket.

Részletes leírás az alkalmazás **Útmutató** fülén.

## Telepítés és futtatás

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
streamlit run app.py
```

## AI e-mail-feldolgozás beállítása

A funkció az Anthropic (Claude) API-t használja – **API-kulcs nélkül is kipróbálható** a három
beépített mintalevéllel (teszt üzemmód: rögzített, kézzel ellenőrzött eredményt ad, nem hív AI-t).
Élő feldolgozáshoz:

1. Szerezzen Anthropic API-kulcsot: <https://console.anthropic.com/>.
2. **Helyi futtatáskor**: másolja le a `.streamlit/secrets.toml.example` fájlt
   `.streamlit/secrets.toml` néven, és írja bele a kulcsot –
   vagy állítsa be a `ANTHROPIC_API_KEY` környezeti változót. A `secrets.toml` a `.gitignore`
   miatt nem kerül fel GitHubra.
3. **Streamlit Community Cloudon**: App settings → Secrets → `ANTHROPIC_API_KEY = "sk-ant-..."`.

A kulcs sosincs a forráskódban. Egy e-mail feldolgozása kb. 1-2 ezer tokent használ (néhány
század dolláros nagyságrend); ugyanarra a szövegre ismételt kinyerés a folyamaton belül
gyorsítótárazott, nem hív újra API-t. A hosszú leveleket a program az első kb. 8000 karakterre
rövidíti, és ezt jelzi is.

Az átadás utáni automatikus távolság-lekéréshez `GOOGLE_MAPS_API_KEY` kell (ugyanaz, mint a Fuvardíj fülön);
kulcs nélkül a km-t kézzel kell megadni – az összefoglaló ezt jelzi, és Google Maps-linket ad. Ugyanarra a
viszonylatra a lekérés gyorsítótárazott.

**Mit nem vesz át a levélből**: €/km díj, LTL-szorzócsoport, alvállalkozói díj, profit, pótdíjak, árfolyam,
elszámolási index – ezek üzleti döntések vagy a díjtáblából jönnek. Az ügyfél célára csak tájékoztatásként
jelenik meg. Több felrakó-/lerakóhelynél csak az első kerül a Fuvardíj fülre (a km-díj egy szakasszal számol),
hűtős igénynél a pótkocsitípus nem változik; ADR-t, hűtést, emelőhátfalat a kalkulátor nem áraz.

**Korlátok**: a jelenlegi verzió csak a beillesztett szöveget dolgozza fel – postafiók-csatlakoztatás,
PDF/Excel-melléklet, duplikátumszűrés és automatikus levélküldés nincs megvalósítva (ezek a
fejlesztési prompt szerinti következő fázis részei). A kinyert adatok mindig felhasználói
jóváhagyásra/szerkesztésre várnak, mielőtt a kalkulátorba kerülnek.

## Gmail-integráció

### Beállítás

1. Google Cloud Console: Gmail API engedélyezve, OAuth-hozzájárulási képernyő (tesztüzemmódban a használók
   tesztfelhasználóként felvéve), **OAuth client ID** (*Web application*), az *Authorized redirect URIs* között
   az alkalmazás pontos címe (pl. `https://fuvardijkalkulator-claude-….streamlit.app/`, helyben
   `http://localhost:8501/`).
2. Streamlit Secrets (Cloudon: App settings → Secrets; helyben `.streamlit/secrets.toml`, sablon:
   `.streamlit/secrets.toml.example`):

   ```toml
   [gmail]
   client_id = "....apps.googleusercontent.com"
   client_secret = "..."
   redirect_uri = "https://<az-alkalmazás-címe>.streamlit.app/"
   ```

   A titkos értékek nincsenek a forráskódban és a GitHubon; a felület sem jeleníti meg őket.

### Használat

1. AI e-mail-feldolgozás fül → *E-mail forrása*: **📬 Gmail-fiókból** (a kézi beillesztés továbbra is elérhető).
2. **🔗 Gmail-fiók csatlakoztatása** – a Google bejelentkezése új lapon nyílik meg; a hozzájárulás után abban a
   lapban folytassa. Megjelenik a csatlakoztatott Gmail-cím.
3. **📥 Utolsó 10 e-mail lekérése** – táblázat a beérkezett levelekről; a valószínű fuvarajánlat-kérések
   ✅ jelet kapnak, és közülük az első előre ki van választva.
4. **🔍 Fuvaradatok kinyerése a kiválasztott levélből** – a meglévő AI-modul (Claude) kinyeri az adatokat.
5. Ha minden számításhoz szükséges adat egyértelmű (helyek, országok, darabszám, méretek, tömeg, halmozhatóság), és
   az *automatikus kitöltés* be van kapcsolva: (1) kitölti a Rakomány fület, (2) a Fuvardíj fület, (3) párhuzamosan
   elindítja a rakomány- és a távolságszámítást, (4) mindkettő sikere után kiszámolja a díjat, (5) előkészíti a
   fuvarajánlat-tervezetet (szerkeszthető, .txt-ként letölthető). Hiányzó vagy bizonytalan adatnál megáll, és
   felsorolja, mit kell kiegészíteni; ezután az **⚡ Átadás + számítás + ajánlat** gomb indítja a folyamatot.
6. **🔄 Ajánlat frissítése** – a Fuvardíj fülön módosított paraméterekkel (vagy kézzel megadott km-rel) újraszámol;
   ha a fül díja eltér az ajánlatétól, a felület figyelmeztet.
7. **Leválasztás** – a Google-hozzáférést visszavonja, és törli a munkamenetből a tokent és a levéllistát.

### Biztonság

- Jogosultság: kizárólag `https://www.googleapis.com/auth/gmail.readonly`. A tokencserénél a program ellenőrzi,
  hogy a Google nem adott-e bővebb (küldési/módosítási) jogot – ha igen, a tokent visszavonja. A Gmail API-t
  csak GET kérésekkel hívja: levelet nem küld, nem módosít, nem töröl, címkét nem állít.
- OAuth: szerveroldali *authorization code* folyamat **PKCE**-vel; a `client_secret` csak a szerveren van. A
  `state` egyszer használatos, 10 percig érvényes véletlen érték – ismeretlen, lejárt vagy már felhasznált
  `state` esetén a visszairányítást elutasítja. A visszaérkezett kódot a címsorból azonnal törli.
- Tokenek: csak az adott böngészőmunkamenet (Streamlit session) memóriájában; nincs lemezen, gyorsítótárban,
  naplóban, és más felhasználó munkamenete nem éri el. Lejárt tokent a frissítő tokennel megújít; ha ez nem
  sikerül (pl. visszavont engedély), leválaszt és újracsatlakoztatást kér. Az oldal újratöltésekor a kapcsolat
  megszűnik (újra kell csatlakoztatni).
- Levéltartalom: adatként kezelve – az AI-modul csak a kiválasztott levél tárgyát és szöveges törzsét kapja
  (feladót, címzetteket, mellékleteket nem), a rendszerprompt pedig kifejezetten tiltja a levélben lévő
  utasítások követését. A felület a levél szövegét nyers szövegként (nem HTML-ként) jeleníti meg.
- Hiányzó adatot a program nem helyettesít; a díjparaméterek (€/km, szorzó, profit, pótdíj, árfolyam) soha nem
  a levélből jönnek.

### Korlátok

- A visszairányítási cím (redirect URI) a fő alkalmazásra mutat, ezért élőben csak az ott telepített változat
  csatlakoztatható; egy külön ágból telepített Cloud-alkalmazáshoz a Google-kliensnél a saját címét is fel kell venni.
- A hitelesítés új lapon fejeződik be; a `state` a szerveren ellenőrződik, de böngészősütihez nincs kötve
  (a Streamlit nem állít be sütit), ezért a csatlakoztatás után ellenőrizze a megjelenő Gmail-címet.
- Mellékleteket (PDF, Excel) nem dolgoz fel, csak a nevüket jelzi. A fuvarkérés-felismerés kulcsszavas
  (magyar/angol/német), AI-hívás nélkül – csak javaslat, a levelet mindig a felhasználó választja ki.
- Az ajánlattervezet a Fuvardíj fül díjparamétereivel készül; a *Fuvarozó által visszaigazolt* és a *Kézi* LDM-alapnál
  az ajánlat a tervezett elszámolási LDM-mel számol (eltérés esetén a felület figyelmeztet).

## Tesztek

```bash
pip install -r requirements-dev.txt
python -m pytest tests
```

A tesztek lefedik az A és B referenciapéldát (240 cm, 210 cm), a díjpéldákat (2,00 és 4,00 LDM),
a forgatást, az átfedések kizárását, a határok betartását, a halmozási korlátokat, a kerekítést,
a Gmail-integrációt (sikeres és sikertelen hitelesítés, state-ellenőrzés, csak olvasási jog, tokenfrissítés,
leválasztás, API-hibák, hiányos fuvaradatok, munkamenetek elkülönülése – mockolt Google-hívásokkal), a két
számítás tényleges párhuzamosságát és a díj/ajánlat elkészítését,
az AI e-mail-feldolgozás sémáját és teszt üzemmódját (API-kulcs nélkül, mockolt AI-hívással) és
– a Streamlit `AppTest` segítségével – az eredmények megjelenítését a felületen, a Rakomány fül
mezősorrendjét és az AI-fülről a kalkulátorba történő átadást.

## Streamlit Community Cloud

A tároló közvetlenül telepíthető: **Create app** → tároló, `main` ág, fő fájl: `app.py`.

## Modulok

| Fájl | Tartalom |
|---|---|
| `app.py` | Streamlit felület |
| `trailer_config.py` | Pótkocsitípusok, szabad rakodótér |
| `cargo_models.py` | Rakományadatok, validáció |
| `stacking_validator.py` | Halmozási korlátok |
| `packing_optimizer.py` | Geometriai elhelyezés (2D strip packing) |
| `ldm_calculator.py` | Elméleti, fizikai, tömegalapú, elszámolási LDM |
| `billing_config.py` | Elszámolási index és kerekítési szabályok |
| `load_planner.py` | A rakodási terv összeállítása |
| `ldm_tracking.py` | Tervezett / visszaigazolt / tényleges LDM |
| `visualization.py` | Felülnézeti SVG-ábra |
| `visualization_3d.py` | 3D rakodási nézet (Plotly) |
| `load_plan_export.py` | Fuvarozói rakodási terv (HTML) |
| `pricing.py` | Fuvardíj-becslés |
| `email_schema.py` | Kinyert fuvarigény adatszerkezete (érték / megbízhatóság / megjegyzés) |
| `email_samples.py` | Mintalevelek és rögzített eredményük (teszt üzemmód, tesztek) |
| `email_extraction.py` | AI-hívás (Anthropic/Claude), séma, gyorsítótár, hibakezelés |
| `ai_adat_validacio.py` | Az AI-adatok központi validálása és típuskonverziója: számmezők (tartománnyal), logikai és felsorolt mezők; érvénytelen érték → hiányzó + magyar hibaüzenet, önkényes alapérték nélkül |
| `email_mapping.py` | Kitöltési terv: a jóváhagyott adatlap → a kalkulátor mezői (Streamlit-független) |
| `gmail_oauth.py` | OAuth 2.0 + PKCE: `FuggoKeresTar` (state), `engedelyezesi_url`, `kod_csere`, `frissites`, `visszavonas`, `Token`, `OAuthKonfig` |
| `gmail_client.py` | Gmail API, csak olvasás: `profil_cim`, `utolso_levelek`, `level_lekerese`, `torzs_szovege`, `ai_bemenet`, `fuvar_keres_pontszam` |
| `ajanlat_folyamat.py` | Automatikus feldolgozás: `automatikus_akadalyok`, `adatlap_akadalyok`, `parhuzamos_szamitas` (két szál), `fuvardij_szamitas`, `ajanlat_szovege`, `folyamat` |
| `tests/` | Automatizált tesztek |

## Korlátok és továbbfejlesztés

Nem modellezett: tengelyterhelés, rakományrögzítés, rakodási sorrend, különböző csoportok egymásra
helyezése, több megbízó árujának együttes elhelyezése. Az AI e-mail-feldolgozás egyelőre csak
beillesztett szöveggel működik; a postafiók-csatlakoztatás, a melléklet-feldolgozás, a
duplikátumszűrés és az automatikus levélküldés a következő fejlesztési fázis része.

> Az eredmények tervezési becslések; a tervezett LDM a fuvarozó írásos visszaigazolásáig nem garantált.
