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
3. **Dátumszűrés** – *Ma*, *Tegnap*, *Utolsó 7 nap*, *Utolsó 30 nap*, *Összes levél* vagy *Egyéni* (kezdő és
   befejező dátum) → **🔎 Levelek keresése**. A szűrés a Gmail-lekérdezésben történik (magyar idő szerint), nem a
   letöltés után; a postafiók összes beérkező levele elérhető, 50-es oldalakra bontva (a lista csak a fejléceket
   tölti le, egy szűrésre legfeljebb 5000 találat).
4. **Találatok / Kiválasztva / Exportálva / Feldolgozásra vár** számlálók; **Összes kijelölése** (a szűrés minden
   találata, minden oldalon), **Még nem exportáltak kijelölése**, **Kijelölés törlése**. A táblázatban
   (Kiválasztás · Beérkezés időpontja · Feladó · Tárgy · Feldolgozási állapot · Fuvarkérés? · 👁 Megnyitás) a
   leveleket egyenként is ki lehet jelölni, a 👁 oszloppal a teljes tartalom megtekinthető. Állapot: *Új*,
   *Exportálva*, *Ellenőrzendő*, *Hiányos*, *Külön feldolgozást igényel* (a táblázat technikai lapja alapján).
5. **📤 Kiválasztott levelek exportálása (N)** – a meglévő AI-modul (Claude) kinyeri és ellenőrzi az adatokat, és a
   táblázatba menti őket (lásd [Google Sheets-integráció](#google-sheets-integráció)); folyamatjelző mutatja, hol tart
   („Feldolgozás: 3/5”) és melyik lépést végzi. A már exportált levelek AI-hívás nélkül kimaradnak; egy levél hibája
   nem érinti a többit, és később duplikáció nélkül újra exportálható. A végén a **⏱️ Mérés** táblázat a lépések
   valós idejét mutatja. A kalkulátor űrlapjai ekkor még nem változnak.
6. **Google Sheets – Beérkezett fuvarajánlat-kérések**: sor kiválasztása → betöltés a Rakomány és a Fuvardíj fülre →
   halmozhatóság, forgathatóság (és ha kell, ország) megerősítése → **✅ Megerősítés és számítás**: párhuzamos
   rakomány- és távolságszámítás, majd díj és szerkeszthető, letölthető fuvarajánlat-tervezet.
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

## Google Sheets-integráció

A Google Sheets a Gmail és a kalkulátor közötti köztes adattár: a levélből kinyert adat először validálva a
táblázatba kerül, és csak onnan – a felhasználó választására – a kalkulátorba.

### A táblázat szerkezete

**Fuvarajánlat-kérések** munkalap (egy egyszerű, egyféle rakományú kérés = egy sor):

| Oszlop | Funkció | Mező | Típus |
|---|---|---|---|
| A | Rakomány (világoskék fejléc) | Darabszám | egész szám |
| B | Rakomány | Hosszúság | szám, cm |
| C | Rakomány | Szélesség | szám, cm |
| D | Rakomány | Magasság | szám, cm |
| E | Rakomány | Egység tömege | szám, kg |
| F | Fuvardíj (világoszöld fejléc) | Felrakó irányítószám | szöveg |
| G | Fuvardíj | Felrakó település | szöveg |
| H | Fuvardíj | Lerakó irányítószám | szöveg |
| I | Fuvardíj | Lerakó település | szöveg |
| J | technikai kulcs (szürke) | Fuvarazonosító | szöveg – ne módosítsa |

**Technikai adatok** munkalap: Fuvarazonosító, Gmail-üzenetazonosító, beérkezés és exportálás időpontja,
feldolgozási állapot (*Feldolgozható* / *Ellenőrzendő* / *Hiányos* / *Külön feldolgozást igényel*), hiányzó és
ellenőrzendő adatok, a levélből kinyert ország (csak előválasztás), megjegyzés.

A két lapot a **fuvarazonosító** köti össze (`FK-` + a Gmail-üzenetazonosító hash-e; több tételnél `FK-…-1`,
`FK-…-2`) – ez nem sorszám, így a lapok rendezése, szűrése után is helyes marad a kapcsolat. A munkalapokat,
fejléceket, színeket és az irányítószám-oszlopok szövegformátumát az első exportálás hozza létre.

### Exportálás és ellenőrzés

- Egy Gmail-üzenet csak egyszer exportálható (Gmail-üzenetazonosító + fuvarazonosító); a duplikációt az AI-hívás
  előtt ellenőrzi, így ismételt kattintás nem jár költséggel.
- A darabszám pozitív egész, a méretek és az egységtömeg pozitív számok a kalkulátor tartományain belül.
  Egyértelmű mértékegységet átvált (mm/dm/m → cm, g/dkg/t → kg); nem egyértelmű értéket („1,200”, „kb. 7 t”,
  ismeretlen egység) nem találgat: a cella üres marad, és a technikai lap jelzi.
- Egységtömeg ≠ össztömeg: ha csak össztömeg van, az egységtömeg csak ismert darabszámmal számolható
  (össztömeg ÷ darab), és ilyenkor *ellenőrzendő*; az össztömeg sosem kerül az E oszlopba.
- Az irányítószám szöveg (a kezdő nullák megmaradnak).
- Több különböző rakománytétel: tételenként külön sor, összevonás nélkül; több fel-/lerakóhely: a technikai lapon
  jelölve – mindkét esetben *Külön feldolgozást igényel*.
- Hiba (AI, Gmail, Sheets API) esetén magyar nyelvű üzenet, az alkalmazás nem omlik össze.

### Betöltés a kalkulátorba

A *Google Sheets – Beérkezett fuvarajánlat-kérések* szakaszban: **📄 Google Sheets megnyitása**,
**🔄 Táblázat frissítése**, a mentett kérések táblázata (egy sor kijelölése azonnal betölt), vagy a lenyíló lista +
**⬇️ Betöltés a kalkulátorba**. Az adatok közvetlenül a táblázatból jönnek (új AI-hívás nélkül; a táblázatban
kézzel javított érték is érvényes):

- A–E → a Rakomány fül meglévő rakománycsoport-mezői (darab, hossz, szélesség, magasság, egységtömeg) – a
  csoport cseréje, mintha kézzel töltötték volna ki; a meglévő rakományszámítás azonnal lefut.
- F–I → a Fuvardíj fül irányítószám- és településmezői; az országot a meglévő Google-felismerés adja (a település
  nevével szűrve). Ha nem egyértelmű, a felhasználó erősíti meg.
- A táblázatban nem szereplő **halmozhatóságot és forgathatóságot** a program nem feltételezi: megerősítést kér.
  A **✅ Megerősítés és számítás** a meglévő függvényekkel számol (párhuzamos rakomány- és távolságszámítás →
  km-alapú díj → ajánlattervezet).

### Beállítás (Google Cloud + Streamlit Secrets)

1. **Google Cloud Console** → a meglévő projekt → *APIs & Services → Library* → **Google Sheets API** → *Enable*.
2. *IAM & Admin → Service accounts → Create service account* (pl. `fuvar-sheets`); szerepkör nem kell.
   A fiók → *Keys → Add key → Create new key → JSON* – a letöltött fájlt biztonságosan kezelje, ne tegye a repóba.
3. Hozzon létre egy Google Sheets-táblázatot (pl. „Fuvarajánlat-kérések”), és a **Megosztás** gombbal ossza meg a
   szolgáltatásfiók `client_email` címével **Szerkesztő** joggal. A táblázat azonosítója az URL-ben a `/d/` és az
   `/edit` közötti rész.
4. **Streamlit Community Cloud** → az app → *Settings → Secrets* (helyben `.streamlit/secrets.toml`), a meglévő
   `ANTHROPIC_API_KEY`, `GOOGLE_MAPS_API_KEY` és `[gmail]` mellé:

   ```toml
   [sheets]
   spreadsheet_id = "<a táblázat azonosítója>"
   engedelyezett_cimek = ["<a fuvarszervező Gmail-címe>"]   # ajánlott

   [gcp_service_account]
   # a JSON-kulcsfájl összes mezője, változatlanul (type, project_id, private_key_id, private_key,
   # client_email, client_id, token_uri …); a private_key sortöréseit "\n" formában
   ```

5. *Save* → az app újraindul. Az AI-fülön a Gmail-mód alatt megjelenik az exportálás és a Sheets-szakasz.

A Gmail-jogosultság változatlan (`gmail.readonly`, felhasználónként). A Sheets-hozzáférés az alkalmazás
szolgáltatásfiókjáé, és csak a vele megosztott táblázatra terjed ki (`spreadsheets` hatókör). A táblázat üzleti
adatot tartalmaz, ezért a szakasz csak csatlakoztatott Gmail-fiókkal érhető el; az `engedelyezett_cimek` megadásával
ez tovább szűkíthető. Kulcs, token vagy titok nem kerül a GitHubra (`.gitignore`: `.streamlit/secrets.toml`).

### Sebesség

A kötegelt export a levelek letöltését és AI-kinyerését párhuzamosan futtatja (alapértelmezés: 3 levél egyszerre;
Secretsben vagy környezeti változóban `AI_PARHUZAMOS = 1…8`). Alacsony Anthropic-díjszinten a percenkénti
tokenkorlát szűk – ha sok „kéréskorlát” hibát lát, csökkentse az értéket; a hibás levelek később duplikáció nélkül
újra exportálhatók. A Sheets-írás levelenként egyetlen, atomikus kérés. Mérési eredmények és a lassúság feltárt
okai: [meres/EREDMENY.md](meres/EREDMENY.md).

### Automatikus háttérfeldolgozás (előkészítve)

A `hatter_feldolgozas.py` Streamlit nélkül futtatható: egy kör lekéri a legutóbbi leveleket, a felismert
fuvarajánlat-kéréseket ugyanazzal a kóddal exportálja, mint a felület, és a már exportáltakat kihagyja (idempotens).
Parancs: `python -m hatter_feldolgozas`; a titkok környezeti változókból jönnek (lásd a modul fejlécét).

Javasolt üzemeltetés, ha az app nincs megnyitva:

- **Egyszerű, ajánlott:** **Cloud Run Job** (ez a repó konténerként) + **Cloud Scheduler** 5–10 percenként; a
  titkok a **Secret Managerben**.
- **Valós idejű:** Gmail `users.watch` → **Pub/Sub** téma (a `gmail-api-push@system.gserviceaccount.com`
  publikálhat) → push-előfizetés egy **Cloud Run** szolgáltatásra, amely értesítésenként egy kört futtat; a
  `watch` 7 naponta lejár, napi Cloud Scheduler-hívással kell megújítani.

Előfeltétel mindkettőhöz: a postafiók **offline (frissítő) tokenje** a Secret Managerben. Figyelem: amíg az OAuth
hozzájárulási képernyő *Testing* állapotú, a frissítő token 7 nap után lejár; tartós működéshez az alkalmazást
*In production* állapotba kell tenni (a `gmail.readonly` korlátozott hatókör – saját/belső használatra ez
ellenőrzés nélkül is működik, figyelmeztető képernyővel; Google Workspace-en *Internal* típus javasolt).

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
| `sheets_client.py` | Google Sheets API: `SheetsKonfig`, `konfig_betoltese`, `munkamenet` (szolgáltatásfiók), `SheetsKliens` (`elokeszites`, `mindket_lap` – egy olvasás, `atomikus_hozzaadas` – egy írás, `fo_sorok`, `tech_sorok`, `hozzaadas`) |
| `gmail_lista.py` | A levéllista logikája: dátumszűrés (`idoszak_tartomany`, magyar idő), állapotok (`allapot`), számlálók (`szamok`), kijelölés (`tabla_szerkesztes`, `nem_exportaltak`), lapozás |
| `meres/teljesitmeny_meres.py` | Teljesítménymérés (API-hívásszámok, szimulált késleltetéssel mért idő) – eredmény: `meres/EREDMENY.md` |
| `sheets_export.py` | Gmail → AI → validálás → táblázat: `fuvar_azonosito`, `egysegtomeg`, `export_osszeallitasa`, `level_exportalasa`, `kotegelt_exportalas` (párhuzamos, atomikus írással), `allapot_index`, `exportalt_azonositok`, `sorok_osszekapcsolasa`, `betoltendo` |
| `hatter_feldolgozas.py` | Háttérfeldolgozás (Cloud Run / Scheduler / Pub/Sub előkészítés): `feldolgozasi_kor`, `kornyezetbol_futtatas`, `main` |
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
