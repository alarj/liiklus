# V3 mudeli kvantimise tööplaan

## 1. Dokumendi päritolu

Dokumendi koostas OpenAI Codex 29. novembril 2026 kasutajaga kokku lepitud
kvantimise töövoo ning projekti olemasoleva koodi, konteinerite ja andmete
lugemiskontrolli põhjal. Samal kuupäeval täiendati dokumenti pärast tööriista
loomist ja esimese kvanditud mudeli edukat valmimist.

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

## 3. Eesmärk

Luua olemasolevast Pärnu mnt profiili mudelist `best v3.onnx` staatiliselt
kvanditud INT8 ONNX-mudel. Kvanditud mudelit võrreldakse FP32 mudeliga nii
tuvastustäpsuse kui ka olemasoleva API tegeliku töötluskiiruse alusel.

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

## 5. Töö ulatus

Kvantimise jaoks lisatakse eraldi ühekordne tööriistakonteiner. Selle tööga:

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

