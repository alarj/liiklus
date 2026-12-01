# Live-view cache ja kaadriajalugu

## 1. Dokumendi päritolu

Dokumendi koostas OpenAI Codex 27. novembril 2026 kasutajaga peetud
lahendusarutelu, projekti olemasoleva live-view teostuse ning
`kaamerate-live-view-teostusplaan.md` põhjal. Dokumenti täiendati 30. novembril
2026 vaatajapõhise kaadriajaloo otsustega. Dokument kirjeldab kinnitatud
lahendust.

## 2. Sisukord

- [3. Lahendatavad probleemid](#3-lahendatavad-probleemid)
- [4. Eesmärk ja ulatus](#4-eesmärk-ja-ulatus)
- [5. Põhimõisted](#5-põhimõisted)
- [6. Lahenduse ülevaade](#6-lahenduse-ülevaade)
- [7. Jagatud tuvastustulemuste cache](#7-jagatud-tuvastustulemuste-cache)
- [8. Puhaste originaalkaadrite hoidla](#8-puhaste-originaalkaadrite-hoidla)
- [9. Vaatajapõhine kaadriajalugu](#9-vaatajapõhine-kaadriajalugu)
- [10. Lease ja brauseri kadumise tuvastamine](#10-lease-ja-brauseri-kadumise-tuvastamine)
- [11. Seire peatamine](#11-seire-peatamine)
- [12. Live-kaadri saatmine treeningusse](#12-live-kaadri-saatmine-treeningusse)
- [13. Cache'ide koristusreeglid](#13-cacheide-koristusreeglid)
- [14. Samaaegsus ja päringute järjekord](#14-samaaegsus-ja-päringute-järjekord)
- [15. API-lepingu täiendused](#15-api-lepingu-täiendused)
- [16. Kasutajaliidese käitumine](#16-kasutajaliidese-käitumine)
- [17. Mälu piiramine](#17-mälu-piiramine)
- [18. Veakäitumine](#18-veakäitumine)
- [19. Mitme protsessi piirang](#19-mitme-protsessi-piirang)
- [20. Kinnitatud reeglite kokkuvõte](#20-kinnitatud-reeglite-kokkuvõte)

## 3. Lahendatavad probleemid

### 3.1. Tuvastus-API kui kriitilise ressursi koormus

Ühe pildi töötlemine tuvastusmudeliga võtab ligikaudu 0,5 sekundit. Kaamera
JPEG-pildi allalaadimine ja SHA-256 räsi arvutamine ei ole selle kõrval
kriitilised ressursid.

Praeguses live-view töövoos käivitab iga brauser oma pollimistsükli. Kui mitu
brauserit jälgivad sama profiili sama mudeli, lävendi ja filtriseadetega, võivad
nad saata sama kaadri tuvastus-API-sse mitu korda. Brauseri `previous_hash`
väldib kordust ainult ühe brauseri piires; see ei jaga tulemust eri brauserite
vahel.

Näiteks kahe viiesekundilise, kuid ajaliselt nihkes pollija korral võib teine
brauser saata sama kaadri mudelisse mõni sekund pärast esimest. Kahekümne
vaataja korral võib üks unikaalne kaader põhjustada kuni kakskümmend identset
inferentsi. Eesmärk on teha ühe unikaalse kaadri ja ühe seadekomplekti kohta
ainult üks tuvastus-API päring sõltumata vaatajate arvust ja
pollimisintervallidest.

### 3.2. Ärivajadus fikseerida puhas treeningpilt

Live-vaates kuvatakse kasutajale kastidega pilt, kuid treeningkandidaadiks tuleb
salvestada sama kaadri puhas, kastideta originaalpilt. Brauser ei tohi pilti
backendile tagasi saata. Treeningusse saatmisel edastab brauser kaadri räsi ja
metaandmed; backend leiab räsi järgi varem allalaaditud puhta originaali.

Treeninguks huvipakkuv kaader võib kiire voo korral jääda märkamata. Seetõttu
peab kasutaja saama seire peatada ja sirvida sama brauserivahekaardi viimaseid
kaadreid. Ühe vaataja polling ei tohi muuta teise vaataja ajalugu.

Kaadriajalugu on ajutine. Puhtad originaalid säilivad ainult serveri
operatiivmälus lease'iga piiratud aja. Pilt salvestatakse püsivalt alles siis,
kui administraator kinnitab selle kasutamise süsteemi treenimisel.

## 4. Eesmärk ja ulatus

Lahendus lisab olemasolevale live-kihile:

- jagatud tuvastustulemuste cache'i;
- sama cache-võtme samaaegseid päringuid koondava single-flight-loogika;
- räsi järgi deduplikeeritud puhaste originaalkaadrite mäluhoidla;
- iga brauserivahekaardi konfigureeritava kaadriajaloo;
- lease'i ja heartbeat'i põhise koristuse;
- pausil kogu kogutud ajaloo fikseerimise;
- live-kaadri treeningkandidaadiks salvestamise.

Lahendus ei muuda üldise `POST /api/detect/image` tuvastus-API vastutust.
Kaamera laadimise, räsiarvutuse, cache'i, single-flight'i ja vaataja oleku eest
vastutab live-kiht. Tuvastus-API võtab endiselt vastu pildi ning tagastab
tuvastustulemuse, teadmata pildi päritolu või kasutusotstarvet.

## 5. Põhimõisted

**Puhas kaader** on välisest kaameraallikast laaditud JPEG- või PNG-pilt enne
ROI-maskimist ja tuvastuskastide joonistamist.

**Tuvastustulemus** on `POST /api/detect/image` tagastatud JSON koos kastidega
`annotated_image` pildiga.

**Vaataja** on üks brauseri vahekaart ehk üks live-view instants. Sama kasutaja
kaks vahekaarti on kaks eri vaatajat.

**`viewer_id`** on brauseri vahekaardis loodud juhuslik identifikaator. See ei
ole autentimistunnus ega saladus; kasutaja tuvastamiseks kasutatakse endiselt
olemasolevat sessiooni.

**Lease** on serveripoolne ajaliselt piiratud õigus hoida vaataja olekut ja
selle kaadriviiteid elus. Lease'i uuendavad live-päringud või pausil oleva
vaate heartbeat.

**Single-flight** tähendab, et sama cache-võtme samaaegsetest päringutest ainult
üks kutsub tuvastus-API-t ning ülejäänud ootavad sama poolelioleva töö tulemust.

## 6. Lahenduse ülevaade

Ühe live-päringu töövoog on:

1. brauser saadab profiili, `viewer_id`, viimati kuvatud räsi ja
   tuvastusseaded;
2. live-kiht laadib kaamera hetke JPEG-i ja arvutab SHA-256 räsi;
3. live-kiht lisab puhta pildi räsi järgi originaalkaadrite hoidlasse või
   kasutab seal juba olevat sama pilti;
4. kui räsi võrdub selle brauseri `previous_hash` väärtusega, uuendatakse
   vaataja lease'i ja tagastatakse `204 No Content`;
5. uue räsi korral kontrollitakse jagatud tuvastustulemuste cache'i;
6. valmis tulemuse korral kasutatakse seda ilma tuvastus-API päringuta;
7. poolelioleva sama võtme korral oodatakse olemasolevat single-flight-tööd;
8. cache-miss'i korral käivitab üks päring tuvastus-API;
9. enne vastuse saatmist seob backend puhta kaadri vaataja ajalooga;
10. sama tuvastustulemus saadetakse eraldi igale seda vajavale brauserile.

Brauseritele vastuste saatmine jääb vaatajapõhiseks. Jagatakse kriitilist
tuvastustööd, mitte brauseri HTTP-vastust.

### 6.1. Välise kaamerapäringu coalescing

Sama profiili täpselt samaaegsed välised kaamerapäringud koondatakse üheks
pooleliolevaks tööks. Esimene päring laadib kaamera JPEG-i ning teised samal
ajal saabunud päringud ootavad sama tulemust. See vähendab välise
kaameraserveri koormust, kuid ei ole tuvastustulemuste cache'i asendus.

Esialgses lahenduses ei hoita lõpetatud välise kaamerapäringu tulemust eraldi
1–2-sekundilises cache'is. Pärast poolelioleva päringu lõppu võib järgmine
mittekattuv poll laadida kaamerast uue pildi. Nii ei lisata live-vaatele
kokkuleppimata kunstlikku pildi vanust. Lühikese valmis pildi cache'i võib
hiljem lisada eraldi otsusena, kui välise allika koormus seda nõuab.

## 7. Jagatud tuvastustulemuste cache

### 7.1. Cache-võti

Tuvastustulemuse cache-võti sisaldab vähemalt:

```text
profile_code
image_sha256
model
confidence
cross_class_dedup
cross_class_iou_threshold
```

Pollimisintervall ei kuulu cache-võtmesse. Erineva intervalliga brauserid
kasutavad sama tulemust, kui pildiräsi ja tuvastusseaded kattuvad.

### 7.2. Põhikoristusreegel

Tuvastustulemuste cache'i põhikoristusreegel on:

> Uus unikaalne kaader asendab profiili eelmise kaadri tuvastustulemused.

Profiili kohta hoitakse cache'is ainult kõige uuema teadaoleva kaadri
tuvastustulemusi. Uue räsi saabumisel eemaldatakse eelmise räsi valmis JSON-id
ja kastidega pildid kohe. Vanad tuvastustulemused ei ole live-vaate jaoks
vajalikud, sest iga pollija saab päringu hetkel kõige uuema kaamerapildi.

TTL ei juhi tavapärast kaadrivahetust. Keskkonnaseade
`LIVE_HOT_CACHE_TTL_SECONDS` määrab ainult viimase kaadri varukoristuse juhuks,
kui profiili enam ei pollita ja uut kaadrit ei saabu. Esialgne väärtus on 15
sekundit.

### 7.3. Single-flight

Kui mitu päringut saavad sama cache-miss'i samaaegselt, peab üks neist saama
cache-võtme töö omanikuks. Teised päringud ootavad sama tulemust. Cache'i
kontroll tehakse uuesti pärast võtmekohase lukustuse saamist.

Sama profiili, räsi ja seadete korral tähendab see:

```text
20 live-frame päringut
20 brauserile saadetavat vastust
1 tuvastus-API päring
1 mudeli inferents
```

Single-flight peab olema cache-võtme põhine. Ühe profiili või kaadri töötlus ei
tohi põhjendamatult blokeerida teise profiili või erinevate seadete töötlust.

### 7.4. Pooleliolev vana tuvastus

Kui uue kaadri räsi saabub ajal, mil eelmise kaadri inferents on pooleli, ei
tohi vana töö tulemus muutuda profiili uusimaks cache-kirjeks. Inferentsi lõpus
kontrollitakse, kas töödeldud räsi vastab endiselt profiili uusimale räsile.

Vana tulemust võib kasutada ainult päring, mis seda juba ootas. Ühisesse
viimase kaadri cache'i seda enam ei lisata.

## 8. Puhaste originaalkaadrite hoidla

Puhaste piltide hoidla on tuvastustulemuste cache'ist eraldi. See sisaldab
räsi järgi indekseeritud puhtaid pilte ja nende minimaalset metaandmestikku:

```text
camera_profile_id
image_sha256
image bytes
media type
source filename
image width and height
created/accessed time
reference count or equivalent viewer references
```

Sama profiili ja sama räsi JPEG-i hoitakse mälus ühe eksemplarina. Mitu
vaatajat võivad viidata samale kaadriobjektile. Vaatajapuhvrid ei kopeeri pildi
baite.

Originaalkaadri eluiga ei võrdu tuvastustulemuse lühikese TTL-iga. Puhas pilt
säilib seni, kuni vähemalt üks järgmistest tingimustest kehtib:

- pilt kuulub üldisesse lühikesse hot-cache'i perioodi;
- aktiivse vaataja kaadriajalugu viitab sellele;
- pausil oleva vaataja lease viitab sellele;
- käimasolev treeningusse salvestamine kasutab seda.

## 9. Vaatajapõhine kaadriajalugu

Kaadriajalugu on brauserivahekaardi ja seirekäivituse, mitte kasutajaülene.
Serveripoolne võti sisaldab autentitud kasutajat, kaameraprofiili ja
`viewer_id` väärtust.

Ajaloo ulatus tuleb keskkonnaseadest:

```dotenv
LIVE_VIEWER_HISTORY_FRAMES=10
```

Väärtus on positiivne täisarv ja vaikeväärtus on 10. Backend edastab väärtuse
UI konfiguratsioonis; frontend ei dubleeri seda konstandina.

Brauser hoiab kuni selle arvuni tuvastustulemusi koos annotatsioonipildi ja
metaandmetega. Aktiivse vaataja serveripuhver hoiab ühe poolelioleva vastuse
turvavaru ehk kuni `LIVE_VIEWER_HISTORY_FRAMES + 1` puhta kaadri räsiviidet.
Sama räsi ei lisata ajalukku teist korda.

Kui kogutud on vähem kaadreid kui seadistatud maksimum, sisaldab ajalugu ainult
tegelikult kogutud kaadreid. Sama JPEG-i baidid on serveri operatiivmälus ühes
eksemplaris ka siis, kui neile viitab mitu vaatajat.

Ajalugu ei säili lehe uuesti laadimisel, vahekaardi sulgemisel, profiili
vahetamisel ega uue seire käivitamisel.

## 10. Lease ja brauseri kadumise tuvastamine

Lahendus ei eelda, et brauser teatab vaate sulgemisest. Kasutaja võib sulgeda
vahekaardi, sulgeda brauseri, kaotada võrguühenduse või sisestada aadressiribale
uue URL-i. `beforeunload`, `sendBeacon` ja muud sulgemisteated võivad olla
abistavad, kuid need ei ole koristuse eeltingimus.

Aktiivse seire iga live-päring uuendab vaataja lease'i. Lease peab olema
konfigureeritav ning pollimisintervallist piisavalt pikem, et tavapärane
võrguviivitus või brauseri taustataimerite aeglustamine ei eemaldaks aktiivset
vaatajat.

Kui live-päringuid ega pausil oleva vaate heartbeat'i enam ei saabu, lease
aegub. Seejärel:

1. eemaldatakse vaataja olek;
2. vabastatakse tema kaadriviited;
3. viideteta puhas pilt muutub üldise koristuse kandidaadiks.

## 11. Seire peatamine

Seire peatamisel saadab UI ekraanil oleva räsi pausiankruna backendile. Backend
kontrollib ankru kuulumist vaataja puhvrisse, eemaldab ankrust uuema
poolelioleva vastuse kaadri ning jätab lease'i alla kuni
`LIVE_VIEWER_HISTORY_FRAMES` kaadrit, mis lõpevad ankruga.

Pausil ei tehta kaamera- ega tuvastuspäringuid. UI saadab ainult kerge
heartbeat'i, mis pikendab pausil oleva vaataja lease'i. Heartbeat ei sisalda
pilti ega käivita tuvastusmudelit.

Heartbeat jätkub ajaloo- ja treeningumodali kasutamise ajal. See kasutab
peatamisel fikseeritud `pauseAnchorHash` väärtust; ajaloos valitud kaadri
vahetamine ei muuda pausiankrut.

Pausi heartbeat'i intervall tuleb keskkonnaseadest
`LIVE_PAUSE_HEARTBEAT_SECONDS`; esialgne väärtus on 60 sekundit. Pausi lease
tuleb keskkonnaseadest `LIVE_PAUSE_LEASE_SECONDS`; esialgne väärtus on 300
sekundit ehk 5 minutit.

Iga edukas heartbeat pikendab lease'i uuesti 300 sekundini. Viie minuti pikkune
lease jätab varu brauseri taustavahekaardi taimerite aeglustamiseks ja üksikute
heartbeat'ide hilinemiseks. Kui pausil vahekaart suletakse, heartbeat lõpeb
ning server koristab vaataja ja tema viited hiljemalt lease'i aegumisel.

Enne pausi alanud, kuid pärast pausi lõppenud live-päring ei tohi pausil oleva
vaataja ajalugu muuta.

## 12. Live-kaadri saatmine treeningusse

### 12.1. UI reegel

Nupp **„Eelmised kaadrid“** on nähtav kõigile autentitud kasutajatele ainult
peatatud seire ja olemasoleva ajaloo korral. See avab modali uusimal kaadril.
Positsioon kuvatakse kujul `N / N`, kus teine arv on tegelikult kogutud
kaadrite arv. Näiteks kuue kaadri korral avaneb modal seisus `6 / 6`.

Vanimal kaadril on vasak nool keelatud, uusimal parem nool keelatud ning ühe
kaadri korral on mõlemad keelatud. Ajaloo kerimine ei tee API-päringut ega
muuda sessiooniloendureid.

Nupp **„Saada treeningusse“** on ajaloomodalis nähtav ainult
administraatorile. Nupp fikseerib valitud kaadri räsi ja seaded ning avab
olemasoleva põhjuste ja siltide treeningumodali.

Treeningumodali all olev ajaloomodal jääb nähtavaks, kuid on täielikult
mitteaktiivne: sinna ei saa viia fookust, selle juhtelemendid ei reageeri ning
klaviatuur ja taustaklõps mõjutavad ainult pealmist modali. Tühistamisel või
edukal salvestamisel suletakse ainult treeningumodal. Ajaloomodal aktiveerub
uuesti sama kaadri ja positsiooniga.

Eduka salvestamise järel märgitakse ajalookirje „Saadetud treeningusse“ ja
selle treeningunupp keelatakse. Teised kaadrid jäävad valitavaks. Sama profiili
ja räsi duplikaadikonflikti korral märgitakse kaader „Juba treeningus“.

### 12.2. Backendi töö

Brauser ei saada pilti tagasi. Päring sisaldab vähemalt:

```text
profile_code
image_sha256
reason
tags
```

Lisaks edastatakse treeningkandidaadi eelmärgistuseks vajalik mudeli- ja
filtrikonfiguratsioon sama põhimõtte järgi nagu ühe pildi analüüsivaatest
treeningusse saatmisel.

Backend:

1. kontrollib kasutajasessiooni, CSRF-kaitset ja administraatoriõigust;
2. leiab profiili ja räsi järgi puhta kaadri;
3. kontrollib, et kaader on endiselt vaataja lease'i all;
4. kasutab olemasolevat treeningkandidaadi loomise äriloogikat;
5. salvestab puhta, kastideta originaalpildi;
6. loob YOLO eelmärgistuse olemasoleva treeninguloogika järgi;
7. rakendab olemasolevat sama profiili duplikaadikontrolli;
8. tagastab loodud kandidaadi metaandmed.

Live-tuvastuse kastidega JPEG-i ei salvestata treeningpildiks. Brauserist ei
saadeta tuvastuskaste tagasi serverisse. Live-kaadriajalugu säilib ainult
piiratud aja serveri operatiivmälus. Puhas originaal kirjutatakse kettale ja
metaandmed andmebaasi ainult administraatori kinnitatud treeningusse saatmisel.

## 13. Cache'ide koristusreeglid

### 13.1. Tuvastustulemused

1. Uus unikaalne kaader eemaldab profiili eelmise kaadri valmis
   tuvastustulemused.
2. Pooleliolev vana tulemus ei tohi pärast valmimist uut tulemust üle kirjutada.
3. Viimase kaadri lühike TTL on ainult varukoristus, kui uut kaadrit ei saabu.

### 13.2. Puhas originaal

Puhas originaal eemaldatakse alles siis, kui:

- ükski aktiivne ega pausil vaataja sellele ei viita;
- ükski käimasolev toiming seda ei kasuta;
- selle üldine hot-cache periood on lõppenud.

### 13.3. Vaataja olek

Vaataja eemaldatakse lease'i aegumisel. Brauseri sulgemisteade võib koristust
kiirendada, kuid selle puudumine ei takista ega lükka koristust lõputult edasi.

## 14. Samaaegsus ja päringute järjekord

Kaamerapäringutele määratakse profiilipõhine kasvav generatsioon. Varem
alustatud, kuid hiljem lõppenud päring ei tohi uuema päringu kaadrit profiili
uusima kaadrina tagasi vanemaks muuta.

Single-flight'i olekud on vähemalt:

```text
missing
processing
ready
failed/removed
```

Tuvastusvea korral ei jäeta ebaõnnestunud tulemust pikaajaliselt cache'i.
Pooleliolevat tööd oodanud päringud saavad sama vea ning järgmine sobiv päring
võib uuesti proovida.

Cache'i ja viidete muudatused peavad olema lukuga kaitstud. Kallis
tuvastusmudeli töö ei tohi toimuda globaalse cache-luku all; lukk kaitseb ainult
oleku lugemist ja muutmist.

Koondatud kaamerapäringu timeout, HTTP-viga või vigane pilt tagastatakse sama
veana kõigile ootajatele. Viga ei muuda profiili uusimat räsi, vaataja ajalugu,
brauseri `previous_hash` väärtust, pilti ega loendureid. Järgmine poll võib
uuesti proovida.

## 15. API-lepingu täiendused

Teostuses kasutatakse järgmisi otspunkte.

### 15.1. Live-frame

Olemasolev live-frame päring saab lisaks `viewer_id` ja kasutaja valitud
pollimisintervalli. Pollimisintervalli kasutatakse lease'i kestuse arvutamiseks,
mitte tuvastustulemuse cache-võtmena.

```http
GET /api/camera-profiles/{profile_code}/live-frame
```

### 15.2. Paus ja heartbeat

Pausioperatsioon kasutab ekraanil oleva räsi pausiankruna, eemaldab ankrust
uuemad poolelioleva vastuse kaadrid ja seob ankruga lõppeva ajaloo
pausilease'iga. Eraldi kerge heartbeat pikendab lease'i ilma kaamerat või
tuvastus-API-t kutsumata. Backend annab UI-le konfiguratsioonina heartbeat'i
intervalli ja ajaloo ulatuse.

```http
POST /api/camera-profiles/{profile_code}/live-viewers/{viewer_id}/pause
POST /api/camera-profiles/{profile_code}/live-viewers/{viewer_id}/heartbeat
```

### 15.3. Treeningkandidaat puhverdatud live-kaadrist

Eraldi treeninguoperatsioon võtab vastu profiili, pildiräsi, põhjuse, sildid ja
vajaliku eelmärgistuse konfiguratsiooni. Pildi baite päringus ei ole.

```http
POST /api/training-pool/live-frame
```

Pausile fikseeritud vaataja lease'i ega ajalugu ei tohi muuta ükski enne pausi
alanud, kuid pärast pausi lõppenud live-frame päring. Iga uus seirekäivitus saab
uue `viewer_id`.

Kõik operatsioonid kasutavad olemasolevat autentimist. Oleku muutvad päringud
kasutavad olemasolevat CSRF-kaitset. `viewer_id` ei asenda autentimist.

## 16. Kasutajaliidese käitumine

- Iga live-vaate brauserivahekaart loob mälus juhusliku `viewer_id`.
- Iga uus seirekäivitus saab uue `viewer_id` ja tühja ajaloo.
- Aktiivne live-päring uuendab lease'i.
- Seire peatamine fikseerib pausiankruga lõppeva tegelikult kogutud ajaloo.
- Pausil vaade saadab iga 60 sekundi järel kerget heartbeat'i ning iga edukas
  heartbeat pikendab viieminutilist pausi lease'i.
- Heartbeat jätkub ajaloo- ja treeningumodali kasutamise ajal.
- „Eelmised kaadrid“ kuvatakse kõigile autentitud kasutajatele ainult pausil ja
  olemasoleva ajaloo korral.
- Ajaloomodali „Saada treeningusse“ kuvatakse ainult administraatorile.
- Pealmise modali avamisel on kõik alumised modalid mitteaktiivsed. Edukas
  salvestamine sulgeb ainult treeningumodali ja taasaktiveerib ajaloomodali.
- Edukalt salvestatud kaader märgitakse saadetuks ja selle treeningunupp
  keelatakse.
- Seire jätkamisel lõpetatakse pausi heartbeat ning tavapärane polling jätkab
  lease'i uuendamist.
- Lehe uuesti laadimisel või sulgemisel ajalugu ei säili.

## 17. Mälu piiramine

TTL-i ja lease'ide kõrval kasutatakse konfigureeritavat cache'i maksimaalse
mahu piirangut. Kokkulepitud esialgsed keskkonnaseaded on:

```dotenv
LIVE_CACHE_MAX_MB=512
LIVE_HOT_CACHE_TTL_SECONDS=15
LIVE_PAUSE_HEARTBEAT_SECONDS=60
LIVE_PAUSE_LEASE_SECONDS=300
LIVE_VIEWER_HISTORY_FRAMES=10
```

Cache'i mälupiirangu algväärtus on 512 MB. `LIVE_CACHE_MAX_MB` on kõva piir.
Hot-cache'i 15-sekundiline TTL on tuvastustulemuste viimase kaadri
varukoristus ning viideteta puhta originaali lühike säilitusaeg. Pausi
heartbeat on 60 sekundit ja pausi lease 300 sekundit.

Kõik seaded lisatakse `.env.example` faili. UI jaoks vajalik heartbeat'i
intervall ja ajaloo ulatus edastatakse serveri konfiguratsioonivastuses; neid
ei kirjutata JavaScripti eraldi konstantidena.

Piirang arvestab tegelikult cache'is hoitavaid baite, vähemalt puhaste piltide,
kastidega Base64-piltide ja tuvastustulemuste JSON-i mahtu. Piirangut ei
arvutata oletusliku kaadrite arvu järgi.

Koristusjärjekord on:

1. aegunud ja viideteta kirjed;
2. viideteta LRU-kirjed;
3. aegunud vaatajate viited;
4. aktiivse lease'iga kaadreid ei eemaldata tavapärase LRU tõttu.

Üks aktiivne vaataja hoiab maksimaalselt `LIVE_VIEWER_HISTORY_FRAMES + 1`
räsiviidet ja pausil vaataja maksimaalselt `LIVE_VIEWER_HISTORY_FRAMES`
räsiviidet. Sama JPEG-i jagavad vaatajad ei suurenda pildi baidimahu kasutust
vaatajate arvuga võrdeliselt.

Aktiivse lease'iga viiteid ei eemaldata ega ajalugu vaikselt lühendata. Kui
uut unikaalset kaadrit ei saa pärast aegunud tulemuste ja viideteta kirjete
koristamist mahutada, tagastab live-frame `503 Live frame cache is full`.
Brauser jätab viimase eduka pildi, räsi, ajaloo ja loendurid muutmata. Juba
cache'is olevale JPEG-ile uue viite lisamine on lubatud, sest see ei lisa
pildibaite.

Rakendus peab piirama ka ühe pildi maksimaalset lubatud suurust olemasoleva
üleslaadimispiirangu põhimõttel. Cache'i täitumine ei tohi põhjustada kogu
protsessi kontrollimatut mälukasvu.

## 18. Veakäitumine

Kui treeningusse saadetavat räsi puhaste piltide hoidlas enam ei ole, tagastab
backend konkreetse veateate, et kaader ei ole enam saadaval. UI jätab seire
peatatuks ja võimaldab kasutajal seiret jätkata ning valida uue kaadri.

Kui sama profiili ja räsi treeningkandidaat on juba aktiivselt olemas,
rakendatakse olemasolevat duplikaadikontrolli, tagastatakse konflikt ja UI
märgib ajalookirje „Juba treeningus“.

Tuvastus-API vea korral ei asendata brauseris viimast edukat kaadrit ega
salvestata vigast cache-kirjet. Teised sama single-flight-tööd oodanud päringud
saavad sama ebaõnnestumise.

Koondatud kaamerapäringu või cache'i täitumise viga ei muuda serveri ega
brauseri viimast edukat live-olekut.

## 19. Mitme protsessi piirang

Mälus olev cache, single-flight ja vaatajapuhvrid töötavad protsessi piires.
Praeguse ühe API protsessi korral on see piisav.

Kui backend käivitatakse hiljem mitme protsessi või replika kujul, ei taga
protsessipõhine lukk enam ühte tuvastust unikaalse kaadri kohta. Sel juhul tuleb
cache, lease'id ja single-flight koordineerida jagatud hoidla kaudu, näiteks
Redise abil, või tagada sama profiili päringute püsiv suunamine samale
protsessile. Seda keerukust ei lisata enne, kui käitusmudel seda nõuab.

## 20. Kinnitatud reeglite kokkuvõte

- Sama profiili, räsi ja seadekomplekti kohta tehakse üks inferents.
- Puhas JPEG deduplikeeritakse profiili ja SHA-256 räsi järgi.
- Ajalugu on brauserivahekaardi ja seirekäivituse põhine; selle ulatus tuleb
  `.env` muutujast `LIVE_VIEWER_HISTORY_FRAMES` ja vaikeväärtus on 10.
- Backend hoiab aktiivselt kuni `N + 1` ja pausil kuni `N` puhast originaali
  piiratud aja serveri operatiivmälus; brauser hoiab kuni `N`
  annotatsioonitulemust.
- Paus säilitab kogu tegelikult kogutud ajaloo lease'i all. Aegunud lease
  vabastab serveri mälus olevad viited.
- Heartbeat jätkub modalite kasutamise ajal ja on seotud pausiankruga.
- `LIVE_CACHE_MAX_MB` on kõva piir; täitumisel lükatakse uus kaader tagasi ja
  senist ajalugu ei lühendata.
- „Eelmised kaadrid“ on kättesaadav kõigile autentitud kasutajatele;
  „Saada treeningusse“ ja salvestus-API ainult administraatorile.
- Pealmise modali ajal on kõik alumised modalid mitteaktiivsed. Edukas
  salvestamine sulgeb ainult treeningumodali ja märgib valitud kaadri saadetuks.
- Live-kaadreid ei salvestata püsivalt. Puhas originaal kirjutatakse kettale
  ja metaandmed andmebaasi ainult administraatori kinnitatud treeningusse
  saatmisel.
- Cache'i mahupiir, TTL-id, heartbeat, lease ja ajaloo ulatus tulevad `.env`
  failist ning dokumenteeritakse `.env.example` failis.

