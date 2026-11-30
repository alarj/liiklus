# Tallinna liikluse tuvastuse API ja UI

## 1. Dokumendi päritolu

Dokumendi koostas OpenAI Codex kasutaja lähteülesande ja tehniliste otsuste
põhjal. Sisu on viimati ajakohastatud 28. novembril 2026.

## 2. Sisukord

- [3. Ülevaade](#3-ülevaade)
- [4. Kasutajate autentimine](#4-kasutajate-autentimine)
- [5. API](#5-api)
- [6. Git ja konteinerite käivitamine](#6-git-ja-konteinerite-käivitamine)
- [6.1. V3 mudeli kvantimine](#61-v3-mudeli-kvantimine)
- [7. Keskkonnamuutujad](#7-keskkonnamuutujad)
- [8. Testid](#8-testid)
- [9. Litsents](#9-litsents)
- [10. Lähteülesanne](#10-lähteülesanne)

## 3. Ülevaade

Süsteem on loodud TalTechi kursusetööna aines Masinõppe alused (ICM0035)
2026. aasta sügisel. Projekti eesmärk on uurida erinevate masinõppemudelite
tööd ja treenimist ning luua kerge, töökindel ja iseseisev lahendus, mis
tuvastab fikseeritud vaatenurgaga kaamera kaadritelt sõiduautosid, busse,
veoautosid, kaubikuid ja tramme. Toetatud sõidukitüübid sõltuvad mudelist.

Süsteem koosneb YOLOv8 arhitektuuril treenitud ja ONNX-vormingus käitatavat
mudelit kasutavast API-st, veebipõhisest kasutajaliidesest ja Oracle'i
andmebaasist. Treeningandmeid valmistatakse ette
Roboflows ning GPU-põhine treenimine toimub Kaggles. Valmis mudel on
optimeeritud töötama ARM64 tootmisserveril ONNX Runtime'i abil.

Mudelifailid ei kuulu Docker image'i koosseisu. Need asuvad serveri
`models` kataloogis, mis ühendatakse API konteinerisse kirjutuskaitstud
volume'ina. API loob käivitamisel kaameraprofiilides nimetatud mudelifailidest
ONNX Runtime'i sessioonid ja hoiab neid päringute teenindamiseks mälus.

Süsteemi looja ei paku kasutajatuge. Kasutamine ja edasiarendamine toimub
kasutaja enda vastutusel; tagasiside ja ettepanekud on teretulnud.

## 4. Kasutajate autentimine

UI kasutab Google'i ID-tokenit ainult sisselogimiseks. API kontrollib tokenit,
loob `USER` rolliga `APP_USERS` kirje ja kasutab edaspidi turvalist
sessiooniküpsist. `GET /api/health` jääb avalikuks.

Roll `USER` saab kasutada pildianalüüsi ja kaamerate live-vaadet. Roll `ADMIN`
saab lisaks hallata treeningukandidaate ja treeningpakke.

## 5. API

Avalik API asub aadressil `https://liiklus.fun-o.eu/api`. Swagger UI on
aadressil <https://liiklus.fun-o.eu/api/docs> ja OpenAPI kirjeldus aadressil
<https://liiklus.fun-o.eu/api/openapi.json>.

| Meetod ja otspunkt | Funktsioon |
| --- | --- |
| `GET /api/health` | API tervise kontroll |
| `POST /api/detect` | Pildi analüüs JSON-vastusega |
| `POST /api/detect/image` | Pildi analüüs koos märgendatud pildiga |

Kasutajaliides kasutab sama API-t. Otspunktide täpsed sisendid, vastused ja
valideerimisreeglid on kirjeldatud OpenAPI dokumendis.

## 6. Git ja konteinerite käivitamine

Git-repositoorium asub aadressil <https://github.com/alarj/liiklus>.
Rakendus töötab konteinerites `liiklus-api` ja `liiklus-ui`. Avalik nginx
asub eraldi Compose'i projektis ning kõik kolm kasutavad Docker-võrku
`funo_net`.

1. Loo `.env` fail näidise põhjal ja täida vajalikud väärtused:

   ```bash
   cp .env.example .env
   ```

2. Veendu, et mudeli-, Oracle Walleti ja treeningfailide kataloogid on olemas
   ning õigete õigustega.

3. Ehita ja uuenda ainult muudetud teenus:

   ```bash
   ./deploy.sh ui   # ainult UI muudatus
   ./deploy.sh api  # ainult API muudatus
   ```

   Kui muutusid mõlemad teenused, kasuta `./deploy.sh all`. Ainult README ja
   muu dokumentatsiooni muutmine ei vaja konteinerite ehitamist ega
   käivitamist.

Skript ehitab ja uuendab ainult käsus nimetatud teenuse, ootab selle
healthcheck'i ning kontrollib avalikku HTTPS-vaadet. Välist nginx'i tavapärase
juurutuse käigus ei taaskäivitata ega laadita uuesti. Vea korral lõpetab
skript veakoodiga ja kuvab vastava teenuse logi.

Konteinerite oleku vaatamine:

```bash
docker compose ps
```

Konteinerite peatamine ja käivitamine ilma image'it vahetamata:

```bash
docker compose stop api ui
docker compose start api ui
```

### 6.1. V3 mudeli kvantimine

Pärnu mnt profiili `best v3.onnx` mudeli staatiliseks INT8-kvantimiseks on
eraldi ühekordne konteiner. See ei kuulu tavapärase `docker compose up`
käivituse hulka ega muuda API või UI image'it.

```bash
docker compose --profile quantization run --build --rm quantization
```

Tööriist valib kalibreerimispildid Oracle'i paki
`2026-11-25 trammid, topeltmärked` seoste alusel, kasutab API-ga sama Pärnu mnt
eeltöötlust ning kirjutab tulemuse faili `models/best v3 INT8.onnx`. Olemasolevat
samanimelist väljundit vaikimisi üle ei kirjutata. Täpne tööplaan asub failis
[`docs/v3-kvantimise-tööplaan.md`](docs/v3-kvantimise-tööplaan.md).
 
## 7. Keskkonnamuutujad

Parameetrid, mis on vajalikud süsteemi käivitamiseks

| Muutuja | Vaikeväärtus | Tähendus |
| --- | ---: | --- |
| `MODEL_DIR` | `/app/models` | ONNX-mudelite kataloog konteineris |
| `ORT_INTRA_OP_NUM_THREADS` | `3` | ONNX Runtime'i operaatorite arvutuslõimed |
| `MODEL_CONFIDENCE_THRESHOLD` | `0.45` | Mudeli usalduslävendi vaikeväärtus |
| `MAX_UPLOAD_BYTES` | `5242880` | Pildifaili maksimaalne suurus baitides |
| `MAX_IMAGE_PIXELS` | `10000000` | Pildi maksimaalne pikslite arv |
| `LIVE_CACHE_MAX_MB` | `512` | Live-cache'i kõva mälupiir megabaitides |
| `LIVE_HOT_CACHE_TTL_SECONDS` | `15` | Viimase tulemuse varu-TTL ja viideteta originaali hot-cache |
| `LIVE_PAUSE_HEARTBEAT_SECONDS` | `60` | Pausil live-vaate heartbeat'i intervall sekundites |
| `LIVE_PAUSE_LEASE_SECONDS` | `300` | Pausil kaadri lease sekundites |
| `LIVE_VIEWER_HISTORY_FRAMES` | `10` | Ühe live-vaate brauseris kuvatava kaadriajaloo maksimaalne pikkus |
| `TRAINING_POOL_DIR` | `/srv/liiklus/training_pool` | Treeningfailide kataloog |
| `TRAINING_LABEL_CONFIDENCE` | `0.25` | YOLO eelmärgenduse lävend |
| `ORACLE_USER`, `ORACLE_PASSWORD`, `ORACLE_DSN` | puudub | Oracle'i ühendus |
| `GOOGLE_CLIENT_ID`, `SESSION_SECRET` | puudub | Google'i sisselogimine ja sessioon |

## 8. Testid

Automatiseeritud testid asuvad kataloogis [`tests`](tests). Testid ei kuulu
tootmisimage'isse ega käivitu API ehitamisel, konteinerite käivitamisel või
juurutusskripti kasutamisel. Testimise reeglid ja sihitud kontrollide ajalugu
asuvad failis [`docs/testid.md`](docs/testid.md).

## 9. Litsents

Projekt on avaldatud [GNU Affero General Public License v3.0](LICENSE) alusel.

## 10. Lähteülesanne

Projekti eesmärgid, ulatus ja vastuvõtukriteeriumid on kirjeldatud
[lähteülesandes](docs/lähteülesanne.md).


