# Projekt: Tallinna liikluse tuvastuse API

## Dokumendi päritolu

Dokumendi koostas algselt inimene. OpenAI Codex täiendas dokumenti 23., 24.,
26. ja 30. novembril 2026 kasutajaga kokku lepitud tehniliste otsuste põhjal.

## Sisukord

- [Eesmärk](#eesmärk)
- [Tehniline virn](#tehniline-virn)
- [Sisendpildi eeltöötlus](#sisendpildi-eeltöötlus-kriitiline-nõue)
- [Sisendi piirangud ja säilitamine](#sisendi-piirangud-ja-säilitamine)
- [API otspunktid](#api-otspunktid)
- [Docker-konteiner](#docker-konteiner)
- [Swagger](#swagger-api-kasutamiseks)
- [UI](#ui)
- [Kaamerate live view](#kaamerate-live-view)
- [Autentimine](#autentimine)
- [Tarnitavad failid](#failistruktuur-ja-tarnitavad-failid)

## Eesmärk
Luua kerge FastAPI rakendus Ubuntu ARM64 serverile, mis võtab vastu
kaamerapildi ja tagastab kasutaja valitud ONNX-mudeli põhjal tuvastatud
sõidukite (auto, buss, tramm) arvud ning koordinaadid.

## Tehniline virn
- **Keel ja raamistik:** Python 3.11+, FastAPI, Uvicorn
- **Mudeli jooksutamine:** `onnxruntime` (ainult CPU, ilma PyTorchi/Ultralyticsi sõltuvusteta)
- **Pilditöötlus:** `opencv-python-headless`, `numpy`
- **UI:** staatiline HTML, eraldi CSS ja vanilla JavaScript eraldi nginx-konteineris
- **Mudeli failid:** `.env` muutuja `MODEL_FILES_JSON` järjestatud nimekiri;
  esimene fail on vaikemudel.
- **Klassid:** loetakse käivitamisel ONNX-metaandmetest; praeguse mudeli
  järjestus on `0: bus`, `1: car`, `2: tram`.

## Sisendpildi eeltöötlus (kriitiline nõue)
- Mudeli sisendmõõt on fikseeritud: **`1152 × 576`** (laius × kõrgus).
- **Ei tohi skaleerida** pilte, mis mahuvad `1152 × 576` sisse (nt `1150 × 550`).
- Väiksemad pildid paigutatakse ülemisse vasakusse nurka `(0, 0)` ja täidetakse paremalt ning alt halli taustaga (`RGB 114, 114, 114`) kuni mõõduni `1152 × 576`.
- Ainult juhul, kui sisendpilt on suurem kui `1152 × 576`, skaleeritakse see kuvasuhet hoides alla ja täidetakse ülejäänud servad halliga.

## Sisendi piirangud ja säilitamine

- Lubatud vormingud on JPEG (`image/jpeg`) ja PNG (`image/png`).
- Pildifaili maksimaalne suurus on 5 MiB ehk 5 242 880 baiti.
- Pildi laius korrutatud kõrgusega võib olla kuni 10 000 000 pikslit.
- Mõõt kontrollitakse kodeeritud pildi päisest enne OpenCV-ga dekodeerimist.
- Tavaline tuvastuspäring pilti ei säilita. Kasutaja kinnitatud
  treeningukandidaat salvestatakse `TRAINING_POOL_DIR` kataloogi; Oracle'is
  hoitakse metaandmed ja analüüsi JSON.
- Treeningukandidaadi kustutamisel eemaldatakse pilt ja YOLO märgend kettalt,
  kuid Oracle'i kirje suletakse soft delete'iga.

## API otspunktid
1. **`POST /api/detect`**
   - **Sisend:** `multipart/form-data` (`file`: pildifail), valikulised
     query-parameetrid `conf`, `model`, `cross_class_dedup` ja
     `cross_class_iou_threshold`. `conf` on mudeli tuvastuse minimaalne
     usalduslävend vaikeväärtusega `0.45`. `model` on mudelifaili nimi;
     puudumisel kasutatakse `MODEL_FILES_JSON` esimest mudelit.
     `cross_class_dedup` lubab ainult väärtusi `0` ja `1`; puudumisel kasutatakse
     `CROSS_CLASS_DEDUP_DEFAULT` väärtust. Lävendit võib päringus anda ainult
     sisselülitatud filtri korral ning selle puudumisel kasutatakse
     `CROSS_CLASS_IOU_THRESHOLD` väärtust.
   - **Töötlus:** eeltöötlus -> ONNX inferents -> sama klassi NMS (`iou=0.5`)
     -> valikuline klassideülene duplikaadifilter -> koordinaatide teisendus
     algse pildi pikslitesse. Klassideülene filter töötleb confidence'i järgi
     kahanevalt esimese NMS-i läbinud kaste ja eemaldab madalama confidence'iga
     eri klassi kasti, kui kastide standardne IoU on lävendiga võrdne või
     sellest suurem. Sama klassi kaste ja ainult sisaldumise tõttu kattuvaid
     objekte see filter ei eemalda.
   - **Väljund (JSON):**
     ```json
     {
       "request_received_at": "2026-11-23T19:42:07.123Z",
       "processing_duration_ms": 612.4,
       "filename": "kaamera.jpg",
       "conf": 0.45,
       "model": "best v2.onnx",
       "model_sha256": "...",
       "cross_class_dedup": 1,
       "cross_class_iou_threshold": 0.8,
       "image_size": {"width": 1150, "height": 550},
       "counts": {"bus": 0, "car": 0, "tram": 0},
       "total": 0,
       "detections": [
         {"class": "tram", "confidence": 0.91, "bbox_xyxy": [412, 310, 895, 425]}
       ]
     }
     ```
2. **`POST /api/detect/image`**
   - **Sisend:** sama mis `/api/detect`.
   - **Väljund:** sama JSON mis `/api/detect`, millele lisandub
     `annotated_image`. Selle `media_type` on `image/jpeg` ja `base64` sisaldab
     tuvastuskastide, klassinimede ja usaldusväärtustega JPEG-pilti.
   - Sisendpilt saadetakse tavalise `multipart/form-data` failina. Mudel
     käivitatakse ühe päringu jooksul ainult üks kord.
   - Mõlema tuvastusotspunkti `request_received_at` on UTC-s ISO 8601
     ajatempel, `processing_duration_ms` on valideerimise, eeltöötluse,
     inferentsi ja järeltöötluse kestus millisekundites ning `filename` on
     kliendi saadetud failinime basename või selle puudumisel `null`. Väli
     `conf` näitab päringus tegelikult kasutatud usalduslävendit, sealhulgas
     `.env` vaikeväärtust, kui query-parameeter puudub.
   - Väli `model` näitab tegelikult kasutatud mudelifaili ja `model_sha256`
     selle kontrollsummat.
   - Väli `cross_class_dedup` näitab tegelikult kasutatud väärtust `0` või `1`.
     `cross_class_iou_threshold` tagastatakse ainult siis, kui filter oli sees.
3. **`GET /api/health`**
   - Tagastab `{"status": "ok"}`.
4. **Treeningupildi otspunktid**
   - `/api/training-pool` haldab kandidaate ja nende algpilte. Kandidaadi
     eelmärgendus kasutab vormiväljas `model` valitud mudelit või välja
     puudumisel vaikemudelit. Vormiväljad `cross_class_dedup` ja
     `cross_class_iou_threshold` järgivad tuvastusotspunktidega sama lepingut;
     tegelikult rakendatud väärtused salvestatakse kandidaadi `analysis_json`
     metaandmetesse. Väljalülitatud filtri korral lävendit ei salvestata.
   - `/api/training-packages` haldab pakke, piltide seoseid ja ZIP-eksporti.
     Polügoniga kaameraprofiili korral rakendatakse mask ZIP-i koostamisel
     mälus; kettal olev treeningpilt jääb muutmata. Maskita profiili korral
     lisatakse ZIP-i kettal olev originaalpilt.
     Live-kaamera pildi ja YOLO-märgendite nimi sisaldab ZIP-is kandidaadiks
     märkimise aega; käsitsi üles laaditud pilt säilitab algse failinime.
     Paki sisu kuvatakse eraldi modalis ZIP-iga samade failinimedega;
     lisamise sihtpaki valimine sisuvaadet automaatselt ei ava.
     Avatud pakist saab pildi eemaldada nii kandidaadi kaardilt kui ka
     sisumodalist ning sisumodal võimaldab eemaldada kogu paki sisu korraga.
     Lukustatud paki puhul eemaldamise toiminguid ei kuvata.
   - Täpne andmemudel on failis [`../db/erd.md`](../db/erd.md).

## Docker-konteiner

- Rakendus töötab teenuses ja konteineris `liiklus-api`.
- Uvicorn kasutab ühte worker'it.
- ONNX Runtime kasutab `.env` väärtuse `ORT_INTRA_OP_NUM_THREADS=3` järgi
  kolme operaatorite arvutuslõime. Eraldi Docker CPU-piirangut ei rakendata.
- ONNX Runtime’i 1DS telemeetria on Docker image’is väärtusega
  `ORT_DISABLE_TELEMETRY=1` välja lülitatud.
- Mudeli usalduslävendi vaikeväärtus tuleb `.env` muutujast
  `MODEL_CONFIDENCE_THRESHOLD=0.45`; päringu `conf` võib selle üle kirjutada.
- Klassideülese duplikaadifiltri vaikeolek ja IoU lävend tulevad kohustuslikest
  `.env` muutujatest `CROSS_CLASS_DEDUP_DEFAULT` ja
  `CROSS_CLASS_IOU_THRESHOLD`; päringu parameetrid võivad need konkreetse
  analüüsi jaoks üle kirjutada.
- Mudelite kataloog ühendatakse konteinerisse read-only mount'ina ja kõik
  seadistatud mudelid laaditakse API käivitamisel mällu.
- Kohalik ligipääs on `http://127.0.0.1:8010`.
- Konteiner ühendatakse olemasolevasse välisesse `funo_net` võrku.

## Swagger api kasutamiseks

- Swagger UI asub `/api/docs` ja OpenAPI skeem `/api/openapi.json`.

## UI

- Kavandatav avalik API asub aadressil `https://liiklus.fun-o.eu/api/...`.
- `liiklus.fun-o.eu` DNS-kirje on olemas.
- `fun_o/nginx/default.conf` sisaldab `liiklus.fun-o.eu` `/api/` proxy
  seadistust, selle süntaks on kontrollitud ning konfiguratsioon on aktiivne.
- `fun-o.eu` Let's Encrypt sertifikaat sisaldab `liiklus.fun-o.eu` nime ja
  kehtib 21. veebruarini 2027. Renewal kasutab hosti Certboti webroot-meetodit.
- UI töötab eraldi `liiklus-ui` nginx-konteineris; UI-d ei ühendata API
  rakenduse ega API Docker image'iga.
- Avalik nginx suunab `/` UI-le ja `/api/` API-le.
- Rakenduse konteinerid juurutatakse `deploy.sh` skriptiga. Skripti `ui` ja
  `api` režiimid ehitavad ainult muudetud teenuse, ootavad selle healthcheck'i
  ning kontrollivad avalikku vaadet; välist nginx'i tavapärase juurutuse käigus
  ei taaskäivitata ega laadita uuesti.
- UI võtab vastu ühe JPEG- või PNG-pildi korraga ja saadab selle otspunktile
  `POST /api/detect/image`. Brauser ei korda tuvastus-, loendus-, pilditöötlus-
  ega sisendi piirangute äriloogikat.
- UI kuvab API tagastatud märgendatud pildi, loendused, metaandmed ja
  tuvastused. API JSON-vastust saab vaadata eraldi modalis; kuvamiseks loodud
  koopiast eemaldatakse lennult `annotated_image.base64`, sest pilt kuvatakse
  eraldi tavavaates. Modali ikoonnupust saab sama JSON-i ilma Base64-väljata
  `.json` failina alla laadida. JSON-vaate nupu kõrval saab märgendatud pildi
  alla laadida; tuvastuspiirkond lisatakse faili ainult siis, kui selle kuvamise
  lüliti on sees. Uue pildi saab valida lehe ülaosas oleva pildisisendi kaudu.
- Märgendatud pildi kastijoone paksus, klassiteksti suurus, tekstitaust ja
  vahed skaleeruvad algpildi mõõdu järgi. Ligikaudu 1152 px laiuse pildi juures
  kasutatakse baasväärtusi; suure pildi vähendamisel UI-s peab annotatsioon
  jääma sama hästi loetavaks.
- UI CSS asub eraldi failis ja kasutab TTÜ-loengu projekti olemasolevat
  kujunduskeelt. Kasutajaliidese tekstid tulevad eestikeelsest tõlkefailist.
- UI kuvab tuvastuslävendi seletuses API vaikeväärtuse. Väärtus antakse UI
  konteinerile Compose'i kaudu samast `MODEL_CONFIDENCE_THRESHOLD`
  keskkonnamuutujast ega ole brauseri äriloogikas eraldi määratud.
- UI kuvab API antud mudelinimekirja dropdown'is samas järjestuses. Mudeli
  vahetamine eemaldab vana analüüsitulemuse. Uue pildi valimine eemaldab kolme
  taseme valiku, kuid jätab mudelivaliku alles.
- UI saab klassideülese duplikaadifiltri algoleku ja IoU lävendi API kaudu
  serveri seadistusest. Väljalülitatud filtri korral lävendivälja ei kuvata ega
  saadeta. Tulemuste metaandmetes kuvatakse filtri tegelik olek ning lävend
  ainult siis, kui filter oli sees. JSON-vaates kehtib sama tingimus.
- Analüüsi ja treeningukandidaadi tegevusnupud paiknevad „Vali pilt“ pealkirjaga
  samal päisereal ning „Analüüsi pilti“ on kõige parempoolsem nupp. Pildiala all paiknevad kompaktsed
  tuvastuslävendi ja mudeli väljad, duplikaadifiltri switch, selle järel
  tingimuslik kompaktne IoU väli ning paremas servas kolme taseme switch.
  Pildi valiku olekut eraldi sildiga ei dubleerita. Kitsamal ekraanil murtakse
  juhtelemendid ilma kattumiseta järgmistele ridadele.
- Kolme taseme režiimis teeb UI kolm `/api/detect/image` päringut lävenditega
  `default`, `max(0.01, default - 0.20)` ja
  `max(0.01, default - 0.40)` ning kuvab kolm tulemust kõrvuti.
- UI võimaldab märkida pildi treeningukandidaadiks ning koostada kandidaatidest
  enne esimest allalaadimist muudetavaid treeningpakke. Eelmärgendus tehakse
  UI-s valitud mudeliga.

## Kaamerate live view

- Live-vaade laadib profiili kaamerapildi backendis, analüüsib ainult muutunud
  pildi ja kuvab serveris märgendatud tulemuse.
- Sama profiili, pildiräsi ja tuvastusseadete päringud jagavad üht
  tuvastustulemust.
- Igal brauserivahekaardil ja seirekäivitusel on eraldi `viewer_id` põhine
  ajalugu. Selle ulatus tuleb `.env` muutujast
  `LIVE_VIEWER_HISTORY_FRAMES`, vaikeväärtusega 10.
- Brauser hoiab ajutiselt annotatsioonitulemusi ja server sama ulatusega
  puhtaid originaale operatiivmälus. Aktiivse poolelioleva vastuse kaitseks
  võib server hoida üht lisakaadrit. Ajalugu säilib ainult lease'iga piiratud
  aja ega säili lehe uuesti laadimisel, vahekaardi sulgemisel, profiili
  vahetamisel ega uue seire käivitamisel.
- Peatatud seire korral saavad kõik autentitud kasutajad avada „Eelmised
  kaadrid“ modali. Modal näitab ainult tegelikult kogutud kaadreid ja avaneb
  uusimal kaadril.
- Ainult administraator saab ajaloomodalis valitud kaadri treeningusse saata.
  Treeningumodali avamisel muutuvad kõik alumised modalid mitteaktiivseks.
  Edukas salvestamine sulgeb ainult treeningumodali ja jätab ajaloomodali sama
  valikuga avatuks. Valitud kaader märgitakse saadetuks ja selle
  treeningunupp keelatakse.
- Pausi heartbeat jätkub modalite kasutamise ajal. Cache'i kõva mälupiiri või
  kaamerapäringu vea korral säilib viimane edukas pilt ja ajalugu muutmata.
- Live-kaadreid ei salvestata püsivalt. Puhas originaal kirjutatakse kettale
  ja metaandmed andmebaasi ainult siis, kui administraator kinnitab valitud
  kaadri kasutamise süsteemi treenimisel.
- Täpne cache'i, lease'i, API ja modali käitumine on kirjeldatud failis
  [`live-view-cache-ja-treeningukaadri-lahendus.md`](live-view-cache-ja-treeningukaadri-lahendus.md).

## Autentimine

- UI kasutab Google'i autentimist ja serveripoolset sessiooniküpsist.
- Esmakordsel sisselogimisel luuakse `APP_USERS` kirje rolliga `USER`;
  treeninguandmete muutmine ja live-kaadri treeningusse saatmine nõuavad
  `ADMIN` rolli. Live-view ja selle kaadriajaloo vaatamine on lubatud kõigile
  autentitud kasutajatele.
- `GET /api/health` ning autentimise alustamise otspunktid on avalikud, muud
  API otspunktid nõuavad sessiooni.
- Välise API Basic- või Bearer-autentimine lisatakse hiljem.

## Failistruktuur ja tarnitavad failid
- `app.py` – API ja tuvastusloogika
- `database.py` – Oracle'i andmekiht
- `db/schema/001_core_schema.sql` – käivitatav skeemi loomise skript
- `db/erd.md` – andmemudel
- `requirements.txt` – minimaalsed teegid
- `Dockerfile` – kerge `python:3.11-slim` ARM64 konteiner
- `ui/` – eraldi staatiline UI, CSS, tõlked ja nginx-konteiner
- `docker-compose.yml` – API ja UI konteinerite käitus, mudeli mount ja `funo_net` võrk
- `.env.example` – käituskeskkonna seadistuse näidis
- `README.md` – käivitamise ja `curl` testimise juhend
- `docs/testid.md` – enne käivitamist ülevaadatav minimaalne testiplaan
