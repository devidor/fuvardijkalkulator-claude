# Gmail → Google Sheets export – teljesítménymérés (2026-12-07)

Mérőszkript: `meres/teljesitmeny_meres.py` (`py meres/teljesitmeny_meres.py`). A **fejlesztés előtti** mérés a
változatlan `main` ágon (c0c5020) futott, a **fejlesztés utáni** a `feature/gmail-gyorsitas` ágon.

## Módszer

Élő Gmail-, Sheets- és AI-hozzáférés nélkül, éles adatok módosítása nélkül: a valódi programkód fut, a hálózati
szolgáltatásokat késleltetett utánzatok helyettesítik.

- **API-hívások száma:** pontos – a valódi kódút hívásait számolja.
- **Idő:** a feltételezett hálózati késleltetésekkel mért falióra-idő (gyorsított futás, visszaskálázva). Ezek
  nagyságrendi becslések, nem éles mérések: Gmail `messages.list` 0,25 s, `messages.get` 0,15 s, Sheets-olvasás
  0,30 s, Sheets-írás 0,45 s, OAuth-token 0,20 s, **AI-kinyerés 8 s** (claude-sonnet-5-5, effort medium).
  A prompt-gyorsítótár hatását a mérés nem tartalmazza (az AI-idő mindkét oldalon 8 s) – a valós gyorsulás
  ennél valamivel nagyobb lehet.
- **Előtte:** „Utolsó 10 e-mail lekérése”, majd levelenként egy kattintás (a régi felületen csoportos export nem
  volt; az 5/10/50 leveles sor az egyenkénti kattintások összege, a felhasználó saját idejét nem számolva).
- **Utána:** keresés (azonosítók + az első oldal 50 fejléce + a táblázat állapota), majd egyetlen
  „Kiválasztott levelek exportálása”, 3 párhuzamos szállal (alapérték), végül a táblázatlista frissítése.

Az éles időket az alkalmazás minden exportálás után megmutatja („⏱️ Mérés – az exportálás lépései”).

## Eredmények

| E-mailek | Előtte | Utána | Gyorsulás | Sheets-hívás | OAuth-token | Gmail-hívás | AI-hívás |
|---|---|---|---|---|---|---|---|
| 1 | 15,3 s | 12,7 s | 17 % | 12 → 7 | 2 → 1 | 12 → 52 | 1 → 1 |
| 5 | 67,5 s | 21,4 s | 68 % | 60 → 11 | 10 → 1 | 16 → 56 | 5 → 5 |
| 10 | 132,3 s | 37,3 s | 72 % | 120 → 16 | 20 → 1 | 21 → 61 | 10 → 10 |
| 50 | 653,3 s | 144,8 s | 78 % | 600 → 56 | 100 → 1 | 61 → 101 | 50 → 50 |

A Gmail-hívások száma nőtt, mert a lista most 50 levél fejlécét mutatja (korábban 10-et) – ezek párhuzamosan
futnak, így a lista gyorsabban jelenik meg, mint korábban a 10 egymás utáni kérés. Az AI-hívások száma nem
változott: pontosan annyi, ahány új levelet exportálunk (a már exportáltak AI-hívás nélkül kimaradnak).

Streamlit: egy teljes újrafutás helyben ~0,5 s (medián, 6 mérés; a Cloudon több). Korábban minden kattintás a
levéllistában ezt váltotta ki; most a lista fragmentként fut, így a kijelölés, lapozás és megnyitás csak a listát
rajzolja újra.

## A lassúság feltárt okai (mért hívásszámok alapján)

1. **AI-kinyerés egymás után, levelenként külön kattintással** – a teljes idő ~60%-a; független levelek.
2. **Sheets: levelenként 12 hívás** – 3 előkészítő olvasás (a táblázat szerkezete minden kattintásnál újra
   ellenőrizve), 2 duplikációs olvasás, 2 írás, majd a lista frissítéséhez újabb 3 előkészítő + 2 olvasás.
3. **OAuth-token minden kattintásnál kétszer** – a Sheets-munkamenet nem volt újrahasznosítva.
4. **Gmail-fejlécek egymás után** – a lista 10 kérése sorban futott.
5. **Nem atomikus írás** – a két munkalap két külön írással: hiba esetén félig exportált levél maradhatott.
6. **Teljes Streamlit-újrafutás minden kattintásra** a Gmail-részen.

## Javítások

| Ok | Javítás |
|---|---|
| 1 | Kötegelt export: a kiválasztott levelek Gmail-letöltése és AI-kinyerése párhuzamosan (alap 3 szál, `AI_PARHUZAMOS`); a kinyerés modellje, promptja, sémája változatlan → a pontosság nem változik. Prompt-gyorsítótár a változatlan rendszerpromptra és sémára. |
| 2 | Előkészítés munkamenetenként egyszer; duplikációs index kötegenként egyszer, a két lap egyetlen `values:batchGet` olvasással; a lista frissítése szintén egy olvasás. |
| 3 | Munkamenetenként egy Sheets-kliens (token, munkalap-azonosítók újrahasznosítva). |
| 4 | Fejlécek párhuzamosan (8 szál), csak a látható oldalé (50), csak a szükséges mezőkkel (`fields`); a törzs csak megnyitáskor/exportáláskor töltődik le. |
| 5 | Levelenként egyetlen atomikus `batchUpdate` (appendCells mindkét lapra): vagy minden sor bekerül, vagy egy sem. 429-nél újrapróbálás (ilyenkor a kérés biztosan nem hajtódott végre). |
| 6 | A levéllista `st.fragment`: kijelölés, lapozás, megnyitás csak a listát futtatja újra. |
