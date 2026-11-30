# Mudelite kvantimise tööplaan

## 1. Dokumendi päritolu

Dokumendi koostas OpenAI Codex 29. novembril 2026 kasutajaga kokku lepitud
kvantimise töövoo ning projekti olemasoleva koodi, konteinerite ja andmete
lugemiskontrolli põhjal. Samal kuupäeval täiendati dokumenti pärast tööriista
loomist ja esimese kvanditud mudeli edukat valmimist. Seejärel lisati
kokkulepe arendada Pärnu mnt V3 jaoks loodud lahendus universaalseks,
administraatori kasutajaliidesest käivitatavaks mudelite kvantimise tööriistaks.

## 2. Sisukord

- [3. Eesmärk](#3-eesmärk)
- [4. Kinnitatud lähteolukord](#4-kinnitatud-lähteolukord)
- [5. Töö ulatus](#5-töö-ulatus)
- [6. Kvantimiskonteiner](#6-kvantimiskonteiner)
- [7. Kalibreerimisandmete valimine](#7-kalibreerimisandmete-valimine)
- [8. Piltide eeltöötlus](#8-piltide-eeltöötlus)
- [9. Esimese INT8 mudeli loomine](#9-esimese-int8-mudeli-loomine)
- [10. Väljund ja tervikluskontrollid](#10-väljund-ja-tervikluskontrollid)
- [11. Mudeli lisamine Pärnu mnt profiili](#11-mudeli-lisamine-pärnu-mnt-profiili)
- [12. Kiiruse ja täpsuse võrdlus](#12-kiiruse-ja-täpsuse-võrdlus)
- [13. Järgmised kvantimisvariandid](#13-järgmised-kvantimisvariandid)
- [14. Teostamise järjekord](#14-teostamise-järjekord)
- [15. Teostuse tulemus](#15-teostuse-tulemus)
- [16. Universaalne mudelite kvantimise tööriist](#16-universaalne-mudelite-kvantimise-tööriist)

## 3. Eesmärk

Esimeses etapis luua olemasolevast Pärnu mnt profiili mudelist `best v3.onnx`
staatiliselt kvanditud INT8 ONNX-mudel. Kvanditud mudelit võrreldakse FP32
mudeliga nii tuvastustäpsuse kui ka olemasoleva API tegeliku töötluskiiruse
alusel.

Järgmises etapis muudetakse sama eraldiseisev kvantimislahendus
universaalseks tööriistaks, millega administraator saab kasutajaliideses
valida kaameraprofiili FP32 mudeli, sama profiili treeningandmetest
kalibreerimisandmed ning luua uue INT8 mudeli.

Valmis mudel peab asuma serveri projekti `models` kataloogis failina:

```text
models/best v3 INT8.onnx
```

`models` kataloog on Gitist välja jäetud ning kvanditud mudelit
Git-repositooriumi ei lisata.

## 4. Kinnitatud lähteolukord

- Aktiivne tööharu on `mvp7_kvant`.
- Lähtemudel on `models/best v3.onnx` ja selle suurus on ligikaudu 43 MB.
- Lähtemudeli SHA-256 on
  `a538d7ad057f725d0b7a8d12d82728a1817f8c115bd0efa54b661984cbc9ff63`.
- Mudeli sisend on `1 × 3 × 576 × 1152` tüüpi `float32`.
- Mudeli väljund on `1 × 7 × 13608`.
- Tootmiskeskkond on neljatuumaline ARM64 Neoverse-N1 server.
- API kasutab ONNX Runtime 1.32.0 `CPUExecutionProvider`-it ja kolme
  inferentsilõime.
- ONNX Runtime'i kvantimismoodul on olemas, kuid tootmis-API Pythonipakettides
  puudub kvantimistööriistale vajalik `onnx` pakett.
- Kalibreerimiseks kasutatakse andmebaasi aktiivset treeningpakki
  `2026-11-25 trammid, topeltmärked`, milles on 59 pilti.

## 5. Esimese V3 etapi ulatus

See jaotis kirjeldab esimese, nüüdseks teostatud Pärnu mnt V3 etapi ulatust.
Kvantimise jaoks lisati eraldi ühekordne tööriistakonteiner. Selle tööga:

- ei muudeta API ega UI rakendusloogikat;
- ei lisata kvantimise Pythonisõltuvusi tootmis-API image'isse;
- ei ehitata ega taaskäivitata UI konteinerit;
- ei ehitata kvantimise pärast ümber API image'it;
- ei muudeta kalibreerimispilte, nende märgendeid ega andmebaasi;
- ei kirjutata üle lähtemudelit `best v3.onnx`.

Kvantimistööriista loomise ajal ei pea töötavaid API ja UI konteinereid
peatama ega taaskäivitama.

## 6. Kvantimiskonteiner

Dockerfile'i lisatakse eraldi kvantimise target ning `docker-compose.yml`
faili eraldi `quantization` profiiliga teenus. Teenus ei käivitu tavalise
`docker compose up` käsuga ja sellel ei ole restart-poliitikat ega avatud
võrguporti.

Konteiner käivitatakse ühekordse käsuga:

```bash
docker compose --profile quantization run --rm quantization
```

Konteiner sisaldab vähemalt:

- tootmisega sama `onnxruntime==1.32.0` versiooni;
- `onnx` paketti;
- NumPy ja OpenCV sõltuvusi;
- kvantimisskripti;
- olemasolevat andmebaasiühenduse ja pildi eeltöötluse koodi.

Konteineri ühendused:

- `models` → `/app/models`, kirjutatav;
- treeningpiltide kataloog → sama konteinerisisene tee, ainult loetav;
- Oracle Wallet → `/app/oracle-wallet`, ainult loetav;
- `.env` → olemasolevad Oracle'i ja kataloogide seaded.

Konteiner peab töötama hosti sobiva UID ja GID-ga, et valmis mudel ei jääks
`models` kataloogis root-kasutaja omandisse. Pärast töö lõppu konteiner
eemaldatakse, kuid hosti `models` kataloogi kirjutatud mudel säilib.

## 7. Kalibreerimisandmete valimine

Kalibreerimispildid leitakse ainult andmebaasi seoste alusel:

```text
training_packages
→ training_package_images
→ training_images
→ image_relative_path
```

Failinimesid, kuupäevamustreid ega kataloogi skannimist piltide valimiseks ei
kasutata. Tööriist peab leidma täpse nimega aktiivse paki
`2026-11-25 trammid, topeltmärked` ning nõudma, et sellel oleks 59 aktiivset
pildiseost.

Enne kalibreerimist kontrollitakse:

- kõik 59 andmebaasis viidatud pilti on kettal olemas;
- ükski viidatud failitee ei välju treeningpiltide juurkataloogist;
- kõik pildid on dekodeeritavad;
- piltide kontrollsummad on loetavad.

Märgendifaile kvantimiseks ei kasutata. Andmebaasi tehakse ainult
lugemispäringuid ning paki allalaadimise ajalugu ei muudeta.

Need 59 pilti on pärast kasutamist kvanditud mudeli kalibreerimisandmed. Neid
ei kasutata kvanditud mudeli sõltumatu täpsuse hindamiseks. Samade piltidega
võib teha tehnilise inferentsikontrolli ja kiirusmõõtmise.

## 8. Piltide eeltöötlus

Kalibreerimissisend peab kasutama täpselt sama eeltöötlust nagu Pärnu mnt
profiili API:

1. pilt dekodeeritakse OpenCV abil;
2. vajaduse korral vähendatakse pilti kuvasuhet säilitades;
3. pilt paigutatakse `1152 × 576` lõuendi vasakusse ülanurka;
4. ülejäänud lõuend täidetakse väärtusega 114;
5. BGR kanalijärjekord teisendatakse RGB-ks;
6. HWC paigutus teisendatakse CHW paigutuseks;
7. väärtused teisendatakse `float32` kujule ja jagatakse 255-ga;
8. tulemuse kuju on `1 × 3 × 576 × 1152`.

Pärnu mnt profiilil ROI-maski ei rakendata. Eeltöötluse lahknemise vältimiseks
kasutab kvantimisskript rakenduse olemasolevat eeltöötlusloogikat, mitte selle
eraldi koopiat.

## 9. Esimese INT8 mudeli loomine

Esimene kandidaat luuakse ühe kindla seadekomplektiga:

- staatiline post-training quantization;
- ONNX Runtime `quantize_static`;
- esitusvorming `QuantFormat.QDQ`;
- aktivatsioonid `QInt8`;
- kaalud `QInt8`;
- kalibreerimismeetod `MinMax`;
- esimesel katsel per-tensor kvantimine;
- enne kvantimist tehakse ONNX shape inference ja eraldi eeltöötlus.

YOLO mudeli lõppväljund ühendab samasse tensorisse suure arvvahemikuga
kastikoordinaadid ja vahemikus 0–1 klassiskoorid. Kogu lõppväljundi ühe INT8
skaalaga kvantimine võib seetõttu ümardada kõik klassiskoorid nulliks.
Kvantimistööriist leiab mudeligraafist lõppväljundit tootva sõlme automaatselt
ning jätab selle kvantimisest välja. Praeguses v3 mudelis on see sõlm
`/model.22/Concat_3`.

Lähtemudel avatakse ainult lugemiseks. Kvantimine kirjutab esmalt ajutise
väljundi ning avaldab selle nime `best v3 INT8.onnx` all alles pärast edukat
mudeli laadimise ja kuju kontrolli. Olemasolevat samanimelist väljundit ei
kirjutata vaikimisi üle.

## 10. Väljund ja tervikluskontrollid

Valmis mudeli kohta talletatakse tööriista väljundis vähemalt:

- lähtemudeli failinimi ja SHA-256;
- kvanditud mudeli failinimi ja SHA-256;
- kalibreerimispaki nimi ning piltide arv;
- ONNX Runtime'i ja ONNX-i versioon;
- mudeli faili suurus enne ja pärast kvantimist;
- kvantimise algus- ja lõppaeg;
- sisendi ja väljundi nimed, tüübid ning kujud.

Enne faili avaldamist kontrollitakse `CPUExecutionProvider`-iga, et:

- mudel avaneb ONNX Runtime'is;
- sisend jääb `1 × 3 × 576 × 1152` kujule;
- väljund jääb `1 × 7 × 13608` kujule;
- mudeli lõppväljundit ei tooda `QuantizeLinear` ega `DequantizeLinear` sõlm;
- ühe kalibreerimispildi inferents õnnestub;
- väljund sisaldab lõplikke arvväärtusi, mitte `NaN`- ega lõpmatuid väärtusi;
- FP32 mudelis esinevad positiivsed klassiskoorid ei kuku INT8 mudelis kõik
  nulliks.

## 11. Mudeli lisamine Pärnu mnt profiili

Pärast kvantimise ja tervikluskontrollide õnnestumist lisatakse
  `best v3 INT8.onnx` Pärnu mnt profiili olemasolevasse mudelite loendisse.
`best v3.onnx` jääb loendi esimeseks ja profiili vaikemudeliks.

Skeemimuudatust ega migratsiooni ei tehta. Pärast mudeliloendi väärtuse
täiendamist piisab API konteineri restartimisest, sest mudelid laaditakse API
käivitamisel hosti `models` kataloogist. API image'it ei ehitata ümber ja UI
konteinerit ei muudeta ega taaskäivitata.

## 12. Kiiruse ja täpsuse võrdlus

Mõõtmiseks kasutatakse ainult JSON-vastusega otspunkti:

```text
POST /api/detect
```

`POST /api/detect/image` ei kasutata, sest annotatsioonikastide joonistamine
ja JPEG-i kodeerimine lisaksid mudelite võrdlusse kõrvalise ajakulu.

### 12.1. Esialgne kiirusvõrdlus

Kiirust võib võrrelda 59 kalibreerimispildiga:

- võrreldakse `best v3.onnx` ja `best v3 INT8.onnx`;
- mõlemal kasutatakse Pärnu mnt profiili;
- mõlemal kasutatakse sama confidence'i ja duplikaadifiltri seadistust;
- enne mõõtmist tehakse mõlemale mudelile soojenduspäringud;
- peamine mõõdik on API vastuse `processing_duration_ms`;
- esitatakse vähemalt mediaan ja p95 ning mudelifailide suurused.

Kalibreerimispiltide kasutamine ei kalluta kiirusvõrdlust, kuid nende põhjal ei
tehta järeldust kvanditud mudeli sõltumatu täpsuse kohta.

### 12.2. Lõplik võrdlus

Lõplik täpsuse ja kiiruse võrdlus tehakse eraldi fikseeritud testkomplektil,
mis sisaldab 100 päevast ja 100 öist Pärnu mnt pilti ning ei ole osalenud ühegi
mudeli treenimises ega kvantimise kalibreerimises.

Täpsuse võrdluses kasutatakse:

- sama käsitsi kontrollitud ground truth'i kõigile mudelitele;
- IoU lävendit 0,50;
- AP50, precision'it ja recall'i klasside kaupa;
- päeva- ja öötulemusi eraldi;
- FP32 v3 ja INT8 v3 tulemuste otsest erinevust.

Kiiruse võrdluses kasutatakse production-seadeid ning esitatakse vähemalt
`processing_duration_ms` mediaan ja p95.

## 13. Järgmised kvantimisvariandid

Täiendavaid variante ei looda enne esimese QDQ S8S8 MinMax kandidaadi
tulemuste hindamist. Kui selle täpsus või kiirus ei sobi, proovitakse ükshaaval:

1. per-channel kaalude kvantimist;
2. `Percentile` kalibreerimist;
3. `Entropy` kalibreerimist;
4. täpsust enim kahjustavate operaatorite jätmist FP32 kujule;
5. vajaduse korral quantization-aware training'ut.

Iga järgmine variant saab eraldi failinime ja kontrollsumma. Varasemat mudelit
ei kirjutata üle.

## 14. Teostamise järjekord

1. Lisada kvantimise sõltuvusfail ja kvantimisskript.
2. Lisada Dockerfile'i eraldi kvantimise target.
3. Lisada Compose'i ainult profiiliga käivitatav `quantization` teenus.
4. Lisada tööriista kasutusjuhend README-sse.
5. Ehitada ainult kvantimiskonteiner; API ja UI image'e mitte ehitada.
6. Käivitada kvantimine 59 andmebaasi seosega valitud pildil.
7. Kontrollida kvantimistoimingu posttingimusena väljundmudeli kuju,
   loetavust, suurust ja kontrollsummat. Eraldi kooditestikomplekti ei käivitata.
8. Lisada mudel Pärnu mnt profiili mudeliloendisse ja restartida ainult API
   konteiner.
9. Teha esialgne JSON-otspunkti kiirusvõrdlus.
10. Teha pärast sõltumatu testkomplekti valmimist lõplik täpsuse ja kiiruse
    võrdlus.

## 15. Teostuse tulemus

29. novembril 2026 loodi ARM64 serveris eraldi `quantization` konteineriga
staatiline QDQ S8S8 mudel `models/best v3 INT8.onnx`.

- Kalibreerimispakk: `2026-11-25 trammid, topeltmärked`.
- Kalibreerimispilte: 59.
- Edukalt valideeritud pilte: 59.
- Lähtemudeli SHA-256:
  `a538d7ad057f725d0b7a8d12d82728a1817f8c115bd0efa54b661984cbc9ff63`.
- INT8-mudeli SHA-256:
  `ff4915faaf5cb8db27a323a317955093164660704a15bfadac2ef3e8df8305c9`.
- Lähtemudeli suurus: 44 853 851 baiti.
- INT8-mudeli suurus: 11 581 585 baiti.
- QDQ-sõlmi: 611.
- Kvantimisest välja jäetud lõppväljundi sõlm: `/model.22/Concat_3`.
- Kalibreerimispiltide FP32 ja INT8 suurim klassiskoor: `0.9836116`.
- Sisend säilis kujul `1 × 3 × 576 × 1152`.
- Väljund säilis kujul `1 × 7 × 13608`.
- Kvantimiseks kasutati ONNX Runtime 1.32.0 ja ONNX 1.23.2.

Esimene käivitus peatus enne andmete töötlemist, sest tööriista Python-tees
puudus `/app`. Kvantimiskonteinerile lisati `PYTHONPATH=/app`, mis kõrvaldas
juurpõhjuse. API ja UI image'e ei ehitatud.

Esimene loodud INT8-mudel kvantis ka lõpliku `Concat`-väljundi. Selle ühine
skaala `4.6202` lähtus kastikoordinaatidest ja ümardas kõik vahemikus 0–1
klassiskoorid nulliks. Tööriist parandati lõppväljundi tootjat automaatselt
kvantimisest välja jätma ning lükkama tagasi mudeli, mille väljundit toodab
QDQ-sõlm või mille klassiskoorid kukuvad nulli. Vigane mudel asendati alles
pärast parandatud mudeli 59 kalibreerimispildi ja eraldi probleemipildi
edukat kontrolli.

Esialgse kiiruse indikatsioonina mõõdeti sama probleemipilti JSON-vastusega
`POST /api/detect` otspunktis, `conf=0.45` juures. Mõlemale mudelile tehti kolm
soojenduspäringut ja 20 vahelduvas järjekorras mõõtepäringut. Tulemused:

- `best v3.onnx`: mediaan 519 ms, p95 530 ms;
- `best v3 INT8.onnx`: mediaan 160 ms, p95 163 ms.

Mõlemad mudelid tagastasid kuus autot ja ühe trammi. Mõõtmine ei sisaldanud
annotatsioonipildi joonistamist ega JPEG-iks kodeerimist. Tulemus on esmane
indikatsioon; lõplik kiiruse ja kvaliteedi võrdlus tehakse sõltumatu 100 päeva-
ja 100 ööpildiga testkomplektiga.

## 16. Universaalne mudelite kvantimise tööriist

### 16.1. Kasutajaliides ja töövoog

Administraatorile lisatakse vahekaart `Seadistused`. Tavakasutajale seda
vahekaarti ega selle API toiminguid ei võimaldata.

Kvantimise töövoog on järgmine:

1. administraator valib kaameraprofiili;
2. administraator valib selle profiiliga seotud FP32 mudeli;
3. kasutajaliides näitab valitud mudelist varem loodud INT8 mudeleid;
4. administraator valib sama profiili treeningpaki, mille pilte kasutatakse
   kalibreerimiseks;
5. administraator käivitab staatilise lineaarse INT8 kvantimise ning API
   registreerib töö olemasolevas Oracle'i ja ORDS-i ühises tööjärjekorras;
6. API annab piiratud hostipoolsele kontrollerile käsu kvantimisworker
   käivitada; juba töötava workeri korral on käsk korduskindel ega käivita
   teist eksemplari;
7. API tagastab keskse töö tunnuse kohe ega hoia brauseri päringut kvantimise
   lõpuni avatuna;
8. kvantimisworker võtab töö keskse järjekorra kaudu, loob ja kontrollib
   mudeli ning salvestab selle `/models` kataloogi;
9. õnnestunud mudel aktiveeritakse andmebaasis ja seotakse valitud
   kaameraprofiiliga;
10. administraator saab samal lehel API ühe nupuvajutusega uuesti käivitada,
   et uus mudel kasutusse laaditaks.

Liikluse rakendusse eraldi töövoomootorit, kohalikku järjekorda ega
kvantimistöö olekumasinat ei lisata. Keskne ORDS-i töö on järjekorra ja
tööoleku ainus tõeallikas. Liikluse kasutajaliides küsib mõõduka intervalliga
ainult selle töö värsket olekut ning kuvab kompaktse oleku `Järjekorras`,
`Kvantimine käib`, `Valmis` või `Ebaõnnestus`. Pikka HTTP-ühendust,
voogedastust ega kohalikku staatusefaili ei kasutata.

Detailne järjekord, ajatemplid ja sündmused jäävad olemasolevasse
`haldus.fun-o.eu` järjekorrahaldurisse ning neid Liikluse kasutajaliideses ei
dubleerita. Kvantimise ajal takistab UI sama mudeli uut kvantimist.

### 16.2. Mudelite register

Mudelite metaandmed viiakse uude `models` tabelisse. Tabel sisaldab vähemalt:

- `model_id`;
- `filename`;
- `sha256`;
- `precision` — kohustuslik tekstiväli, mida rakendus täidab väärtusega
  `FP32` või `INT8`;
- `parent_model_id` — nullable viide sama tabeli algmudelile;
- `training_package_id` — nullable viide kvantimisel kasutatud
  kalibreerimisandmete pakile;
- `ords_job_id` — nullable viide keskse järjekorra tööle;
- `start_date`;
- `end_date`;
- `created`;
- `last_updated`.

Andmebaasis ei piirata `precision` võimalikke tekstiväärtusi eraldi
`CHECK`-reegliga. Rakendus vastutab väärtuse määramise eest. Kvantimiseks
pakutakse ainult mudeleid, mille `precision` on `FP32`, ning sama kontroll
tehakse ka backendis. Nii ei saa INT8 mudelit uuesti kvantida.

Algmudeli `parent_model_id` on `NULL`. Kõik samast algmudelist loodud INT8
versioonid viitavad sama algmudeli `model_id`-le. See võimaldab näidata UI-s
mudeli päritolu ja sellest juba loodud variante ilma eraldi
`model_quantizations` tabelita.

Kvantimise käivitamisel reserveeritakse loodava mudeli nimi `models` tabeli
kirjega, mille `sha256` on `NULL`. Selle kirje `model_id` saadetakse ORDS-i
`application_job_id` väärtusena ning keskne `job_id` salvestatakse
`ords_job_id` väljale. `sha256 = NULL` kirjet ei pakuta tuvastamiseks ega seota
veel kaameraprofiiliga. Eduka töö järel täidab worker kontrollsumma ja lisab
profiiliseose. Ebaõnnestunud reservatsioon suletakse `end_date` kaudu;
ORDS-is säilib töö tulemus ja sündmusajalugu.

Kui ORDS-i töö registreerimine ebaõnnestub, suleb API loodud mudelireservatsiooni
kohe `end_date` väärtustamisega ega käivita kvantimisworkerit. Sama muutumatu
idempotentsusvõtmega ORDS-i korduspäringut võib teha ainult seni, kuni API ei
ole saanud kindlat vastust selle kohta, kas keskne töö loodi. UI ei käsitle
suletud reservatsiooni aktiivse kvantimistööna.

Kirjete füüsilist kustutamist ei kasutata. Aktiivsel kirjel on `end_date`
`NULL`; mudeli registrist eemaldamine toimub kirje sulgemisega.

### 16.3. Kaameraprofiilide ja mudelite seos

Kaameraprofiilide mudelid viiakse sidetabelisse `camera_profile_models`, mis
sisaldab vähemalt:

- `camera_profile_id`;
- `model_id`;
- `sort_order`;
- `is_default` — `1` või `0`;
- `start_date`;
- `end_date`;
- `created`;
- `last_updated`.

`sort_order` määrab profiili mudelite kuvamise järjekorra. `is_default = 1`
märgib profiili vaikemudeli selgelt ega seo vaikemudeli tähendust loendi
esimese positsiooniga. Rakendus tagab, et profiilil on üks aktiivne
vaikemudel.

Pärast olemasolevate seoste üleviimist eemaldatakse
`camera_profiles.model_files_json`. Mudelite seost ja järjestust ei hoita
korraga JSON-väljal ja sidetabelis; `camera_profile_models` on selle info
ainus tõeallikas.

Sama FP32 mudel võib olla seotud mitme kaameraprofiiliga, mistõttu ei tuletata
kvantimise profiili ainult `parent_model_id` kaudu. Esimeses versioonis kasutab
üks kvantimine ühe valitud profiili treeningpakki ja ROI-maski. Autoriteetne
profiil leitakse seose kaudu:

```text
models.training_package_id
→ training_packages.camera_profile_id
```

API kontrollib töö registreerimisel ning worker enne kvantimise alustamist,
et lähtemudel on selle profiiliga aktiivselt seotud ja valitud treeningpakk
kuulub samale profiilile. Edukas INT8 mudel seotakse ainult selle
kaameraprofiiliga. Teiste sama FP32 mudelit kasutavate profiilidega uut INT8
mudelit automaatselt ei seota.

Kui tulevikus soovitakse kasutada ühte INT8 mudelit mitmes erineva
ROI-maskiga profiilis, peab kalibreerimiskomplekt sisaldama kõigi nende
profiilide algpilte. Iga pilt töödeldakse kalibreerimisel oma profiili maskiga.
Selline mitme profiili ja treeningpaki põhine kvantimine ei kuulu esimesse
versiooni; praegu kvanditakse sama FP32 mudel iga vajaliku profiili jaoks
eraldi.

### 16.4. Mudelifailide nimetamine

Esimese kvanditud mudeli nimi moodustatakse lähtemudeli nimest sufiksiga
` INT8.onnx`. Näiteks:

```text
cam217 v3.onnx -> cam217 v3 INT8.onnx
```

Kui samast FP32 mudelist luuakse järgmine variant, kasutatakse järjest
sufikseid ` INT8v2.onnx`, ` INT8v3.onnx` ja nii edasi. Olemasolevat faili ei
kirjutata üle. Väljundnimi määratakse backendis andmebaasi ja `/models`
kataloogi olemasolevate nimede põhjal.

### 16.5. Kvantimistööriista üldistamine

Praeguse Pärnu mnt mudeli jaoks loodud konteiner jääb eraldiseisvaks, kuid
sellest tehakse keskse järjekorraga liidestatud kvantimisworker. Konteiner ei
tööta alaliselt: see käivitatakse esimese kvantimistöö registreerimisel ning
peatub, kui Liiklusel ei ole enam lõpetamata kvantimistöid. Tööriistast
eemaldatakse Pärnu mnt mudeli, treeningpaki, piltide arvu ning sisendi kuju
püsiväärtused.

Tööriist saab valitud mudeli ja treeningpaki rakenduselt. Kalibreerimispildid
leitakse jätkuvalt ainult andmebaasi viidete kaudu. Kalibreerimiseks loetakse
treeningpildi algfail, mitte treeningpaki allalaadimisel loodav maskitud
ekspordikoopia.

Eeltöötluses kasutatakse valitud kaameraprofiili seadeid, mudeli tegelikku
sisendkuju ja profiili ROI-maski. ROI-mask loetakse profiili
`roi_mask_json` väärtusest, teisendatakse samaks `RoiMask` objektiks ning
rakendatakse sama jagatud `_decode_and_prepare` eeltöötluse kaudu nagu
tootmis-API inferentsis. Mask rakendatakse algpildile täpselt ühe korra. Nii
saavad kalibreerimine ja tootmisinferents sama maskimise, täitevärvi,
mõõtmete muutmise, padding'u, kanalijärjekorra ning normaliseerimise.

Praegune maskiga profiili tagasi lükkav erikontroll eemaldatakse alles siis,
kui kvantimisworker kasutab kirjeldatud jagatud eeltöötlust. Kui profiili
maski ei saa üheselt lugeda või rakendada, kvantimine katkestatakse enne
väljundmudeli avaldamist. Kvantimismeetod jääb staatiliseks lineaarseks QDQ
S8S8 INT8 kvantimiseks `MinMax` kalibreerimisega.

Universaalne tööriist säilitab olemasolevad tervikluskontrollid, sealhulgas
lõppväljundi tootva sõlme kvantimisest väljajätmise, FP32 ja INT8
klassiskooride kontrolli ning ajutise faili atomaarse avaldamise. Valmis
mudelifail paigutatakse `/models` kataloogi. Ebaõnnestumisel eemaldatakse
`finally`-plokis poolik ajutine mudelifail ja eeltöödeldud ajutine ONNX-fail.

Lisaks võrreldakse FP32 ja INT8 mudeli tulemusi samadel
kalibreerimispiltidel ning sama confidence'i lävendi juures. Töö kokkuvõttes
esitatakse vähemalt mõlema mudeli tuvastuste koguarv ja nende erinevus.
Esimeses versioonis ei ole sellele erinevusele blokeerivat protsendi- ega
arvulist piiri: võrdlus on administraatorile nähtav diagnostika. Olemasolev
blokeeriv kontroll jääb alles juhuks, kui FP32 mudelis esinevad positiivsed
klassiskoorid kukuvad INT8 mudelis kõik nulliks, sest selline väljund tähendab
tehniliselt vigast mudelit.

### 16.6. Keskse tööjärjekorra kasutamine

Keskregistrisse lisatakse rakendus koodiga `liiklus`, töötüüp
`model_quantization` ja Liikluse rakenduse eraldi OAuth-klient. Liikluse
saladuste konfiguratsioonis hoitakse ORDS-i baasaadressi, kliendi tunnust ja
kliendi saladust.

Kvantimistöö registreeritakse keskse API `POST /application/jobs` kaudu.
Töö seos on järgmine:

- `application_code`: `liiklus`;
- `job_type_code`: `model_quantization`;
- `application_job_id`: loodava mudeli `model_id`;
- `idempotency_key`: sama kvantimiskatse muutumatu unikaalne võti;
- `previous_job_id`: `NULL`;
- `parameters`: haldusvaates kuvatavad kaameraprofiili, lähtemudeli,
  väljundmudeli ja kalibreerimispaki nimetused ning referentspiltide arv.

Worker ei kasuta kuvatavaid nimetusi autoriteetse töökäsuna. Ta leiab
`application_job_id` järgi `models` kirje ning loeb tegeliku lähtemudeli,
treeningpaki ja profiili seosed Liikluse andmebaasist. Worker valideerib
`job_type_code` väärtuse, kinnitab tegeliku töö alguse, saadab töötamise ajal
heartbeat'i ning teatab lõpus kesksele järjekorrale tulemuse.

Käivitunud worker teeb `/worker/startup` päringu ning pollib jõudeolekus
`/worker/claim` endpoint'i. Kui ORDS tagastab `204`, ei lõpeta worker ainult
selle vastuse põhjal tööd: kvantimistöö võib oodata järjekorras mõne teise
rakenduse töö taga. Worker kontrollib Liikluse andmebaasist, kas aktiivsete
`models` kirjete seas on veel `sha256 = NULL` ja täidetud `ords_job_id`
väärtusega kvantimisreservatsioone. Nende olemasolul jätkab ta ORDS-i
pollimist kokkulepitud intervalliga.

Pärast iga töö lõpetamist kontrollib worker uuesti lõpetamata
kvantimisreservatsioonide olemasolu. Kui neid on, jätkab ta järgmise töö
claim'imist. Kui neid ei ole, lõpetab worker oma protsessi ja
kvantimiskonteiner peatub. Konteineril ei ole automaatset restart-poliitikat,
mis selle pärast normaalset lõpetamist uuesti käivitaks.

Keskne järjekord jõustab rakendusteülese järjestuse ja ühe raske töö piirangu.
Liikluse API ei vali järgmist tööd ega muuda järjekorra olekut. UI olekupäringu
korral küsib API keskse töö värske staatuse endpoint'ist
`GET /application/jobs/{job_id}` ja tagastab kasutajaliidesele selle kompaktse
vaste.

Keskse haldusliidese töödetailis on nähtavad rakendus `liiklus`, tööliik
`model_quantization`, loodava mudeli `model_id`, parameetrid, ajatemplid ja
automaatsed sündmused `JOB_CREATED`, `JOB_CLAIMED`, `JOB_STARTED` ning
`JOB_SUCCEEDED` või vastav veasündmus.

### 16.7. Hostipoolne kontroller

Liikluse API-le ei anta Docker socket'it ega õigust käivitada suvalisi
hostikäske. Kvantimisworkeri käivitamiseks kasutatakse piiratud hostipoolset
kontrollerit. Kontroller lubab ainult ette määratud toiminguid:

- Liikluse kvantimisworkeri käivitamine;
- Liikluse API konteineri taaskäivitamine.

Kontroller ei võta vastu suvalist konteinerinime, Compose'i teenust ega
shellikäsku. Kvantimisworkeri käivitamine on korduskindel: kui worker juba
töötab, loetakse soov täidetuks ning teist workerit ei käivitata. Kontroller
ei juhi tööjärjekorda ega kvantimist; need vastutused jäävad vastavalt
ORDS-ile ja kvantimisworkerile.

### 16.8. API taaskäivitamine

`Seadistused` lehel on administraatorile eraldi API taaskäivitamise nupp.
API edastab taaskäivitamise soovi piiratud hostipoolsele kontrollerile.
Taaskäivitamine laadib andmebaasist kaameraprofiilide mudeliseosed ja kettalt
uued mudelifailid. UI kuvab taaskäivitamise tulemuse. API image'it ei ole uue
mudeli kasutuselevõtuks vaja ümber ehitada. API taaskäivitamine on
kvantimisest eraldi sõltumatu toiming ning seda ei lisata raskete tööde
ühisesse järjekorda.

### 16.9. Teostatud koodimuudatuste piir

Rakenduskoodis on lisatud administraatori `Seadistused` vaade, ADMIN-rolliga
kaitstud kvantimise ja API taaskäivitamise endpoint'id, ORDS-i klient,
üldistatud ROI-maskiga kvantimisworker ning piiratud hostikontroller. Tavalise
`USER` rolliga kasutajale `Seadistused` tabi ei kuvata ja samad toimingud on
keelatud ka backendis.

Ülemineku ajal kasutab API profiili relatsioonilisi mudeliseoseid ainult siis,
kui need on selle profiili jaoks olemas. Muul juhul jätkab API olemasoleva
`camera_profiles.model_files_json` kasutamist. Seega ei kustutata JSON-välja
ega selle andmeid enne migratsiooni ja kontrolli lõppu.

Andmete migratsioon, konteinerite ehitamine või taaskäivitamine ning testide
käivitamine tehakse eraldi ainult kasutaja loal.

