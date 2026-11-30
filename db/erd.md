# Tallinna liiklustuvastuse aktiivõppe ERD

## 1. Dokumendi päritolu

Dokumendi koostas OpenAI Codex 24. novembril 2026 kasutaja kinnitatud
aktiivõppe, kasutajate, treeningpiltide ja treeningpakkide nõuete põhjal ning
täiendas 27. novembril 2026 kaameraprofiilide seostega. 29. novembril 2026
lisati mudelite register ja kaameraprofiilide ning mudelite sidetabel
universaalse mudelite kvantimise töövoo jaoks.

## 2. Mermaid ER-diagramm

```mermaid
erDiagram
    APP_USERS ||--o{ TRAINING_IMAGES : selects_candidate
    APP_USERS ||--o{ TRAINING_PACKAGES : creates
    APP_USERS o|--o{ TRAINING_PACKAGES : first_downloads
    APP_USERS ||--o{ TRAINING_PACKAGE_IMAGES : adds_to_package
    APP_USERS ||--o{ TRAINING_PACKAGE_DOWNLOADS : downloads

    CAMERA_PROFILES ||--o{ TRAINING_IMAGES : classifies
    CAMERA_PROFILES ||--o{ TRAINING_PACKAGES : scopes
    CAMERA_PROFILES ||--o{ CAMERA_PROFILE_MODELS : uses

    TRAINING_IMAGES ||--o{ TRAINING_PACKAGE_IMAGES : belongs_to
    TRAINING_PACKAGES ||--o{ TRAINING_PACKAGE_IMAGES : contains
    TRAINING_PACKAGES ||--o{ TRAINING_PACKAGE_DOWNLOADS : has_downloads
    TRAINING_PACKAGES o|--o{ MODELS : calibrates

    MODELS o|--o{ MODELS : derives_from
    MODELS ||--o{ CAMERA_PROFILE_MODELS : assigned_to

    APP_USERS {
        NUMBER user_id PK
        VARCHAR2 public_id UK
        VARCHAR2 identity_provider
        VARCHAR2 external_subject
        VARCHAR2 email UK
        VARCHAR2 display_name
        VARCHAR2 role_code
        NUMBER enabled
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }

    CAMERA_PROFILES {
        NUMBER camera_profile_id PK
        VARCHAR2 profile_code
        NUMBER profile_version
        VARCHAR2 profile_name
        NUMBER sort_order
        NUMBER is_default
        VARCHAR2 source_image_url
        NUMBER capture_interval_seconds
        JSON model_files_json
        JSON vehicle_classes_json
        JSON roi_mask_json
        NUMBER default_confidence
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }

    TRAINING_IMAGES {
        NUMBER training_image_id PK
        VARCHAR2 public_id UK
        NUMBER candidate_by_user_id FK
        NUMBER camera_profile_id FK
        VARCHAR2 original_filename
        NUMBER auto_source
        VARCHAR2 image_relative_path UK
        VARCHAR2 label_relative_path UK
        VARCHAR2 source_media_type
        VARCHAR2 stored_media_type
        NUMBER source_size_bytes
        NUMBER stored_size_bytes
        NUMBER source_width
        NUMBER source_height
        NUMBER stored_width
        NUMBER stored_height
        CHAR source_sha256
        CHAR stored_sha256
        VARCHAR2 reason
        JSON tags_json
        JSON analysis_json
        CHAR model_sha256
        NUMBER label_confidence
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }

    TRAINING_PACKAGES {
        NUMBER training_package_id PK
        VARCHAR2 public_id UK
        VARCHAR2 package_name UK
        NUMBER created_by_user_id FK
        NUMBER camera_profile_id FK
        TIMESTAMP first_downloaded_at
        NUMBER first_downloaded_by_user_id FK
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }

    MODELS {
        NUMBER model_id PK
        VARCHAR2 filename
        CHAR sha256
        VARCHAR2 precision
        NUMBER parent_model_id FK
        NUMBER training_package_id FK
        NUMBER ords_job_id
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }

    CAMERA_PROFILE_MODELS {
        NUMBER camera_profile_model_id PK
        NUMBER camera_profile_id FK
        NUMBER model_id FK
        NUMBER sort_order
        NUMBER is_default
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }

    TRAINING_PACKAGE_IMAGES {
        NUMBER training_package_image_id PK
        VARCHAR2 public_id UK
        NUMBER training_package_id FK
        NUMBER training_image_id FK
        NUMBER added_by_user_id FK
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }

    TRAINING_PACKAGE_DOWNLOADS {
        NUMBER training_package_download_id PK
        VARCHAR2 public_id UK
        NUMBER training_package_id FK
        NUMBER downloaded_by_user_id FK
        NUMBER image_count
        DATE start_date
        DATE end_date
        TIMESTAMP created
        TIMESTAMP last_updated
    }
```

## 3. Olulised reeglid

- `TRAINING_PACKAGES.package_name` on unikaalne.
- Aktiivse `CAMERA_PROFILES.profile_code` kohta saab olla üks versioon ja
  aktiivseid vaikeprofiile saab olla maksimaalselt üks. Rakendus nõuab
  käivitamisel täpselt ühte aktiivset vaikeprofiili.
- Kaameraprofiili `model_files_json` jääb ülemineku ajaks alles. Kui profiilil
  leidub aktiivseid `CAMERA_PROFILE_MODELS` seoseid, loeb rakendus mudelid ja
  vaikemudeli uutest tabelitest; seoste puudumisel kasutab ta senist JSON-i.
  JSON eemaldatakse alles pärast eraldi lubatud andmemigratsiooni ja uue koodi
  kontrollimist.
- `MODELS` on mudelifailide register. `precision` on rakenduse täidetav
  kohustuslik tunnus, näiteks `FP32` või `INT8`; võimalikke väärtusi ei piirata
  andmebaasi `CHECK`-reegliga. Failinimi on unikaalne aktiivsete mudelikirjete
  seas; suletud ebaõnnestunud reservatsioon ei blokeeri sama nime uut
  kasutamist.
- `MODELS.parent_model_id` seob kvanditud mudeli selle FP32 algmudeliga.
  `training_package_id` seob mudeli kalibreerimiseks kasutatud pakiga ning
  selle kaudu ühe konkreetse kaameraprofiiliga.
- Kvantimise alguses reserveeritud mudelil on `sha256 = NULL`. Sellist kirjet
  ei pakuta inferentsiks ega seota veel kaameraprofiiliga. Edu korral
  väärtustatakse kontrollsumma; ebaõnnestunud reservatsioon suletakse
  `end_date` kaudu.
- `CAMERA_PROFILE_MODELS` määrab profiili mudelite kuvamisjärjekorra.
  `is_default = 1` tähistab profiili vaikemudelit; täpselt ühe aktiivse
  vaikemudeli reegli tagab rakendus.
- Sama mudel võib olla seotud mitme kaameraprofiiliga, kuid esimese versiooni
  kvantimine kasutab ühe profiili treeningpakki ja ROI-maski ning seob loodud
  INT8 mudeli ainult selle profiiliga.
- Iga treeningpilt ja treeningpakk kuulub ühele konkreetsele
  kaameraprofiilile. Pakki võib lisada ainult sama profiili pilte.
- Sama pilt võib kuuluda mitmesse paketti; sama pildi ja paketi aktiivne seos
  võib esineda ainult üks kord.
- Paketi koosseisu võib muuta kuni esimese allalaadimiseni. Esimene
  allalaadimine väärtustab `first_downloaded_at` ja lukustab koosseisu.
- Avatud paketist võib sulgeda ühe või kõik aktiivsed pildiseosed; treeningpilte
  endid see ei sulge ega kustuta.
- `TRAINING_IMAGES.created` näitab kandidaadiks märkimise aega ning
  `TRAINING_PACKAGE_IMAGES.created` konkreetsesse paketti lisamise aega.
- `TRAINING_IMAGES.auto_source = 1` tähistab live-kaamerast salvestatud pilti;
  väärtusi `0` ja `NULL` käsitletakse käsitsi üles laaditud pildina.
- Treeningpaki ZIP-is kasutavad live-kaamera pilt ja YOLO-märgend sama
  kandidaadiks märkimise ajatempliga failitüve; käsitsi üles laaditud pilt
  säilitab algse failitüve.
- Polügoniga kaameraprofiili korral maskitakse ZIP-i lisatav pilt ekspordi ajal
  mälus. `TRAINING_IMAGES.image_relative_path` kaudu viidatud kettapilt jääb
  alati maskimata ja muutmata.
- Viimane allalaadija ja aeg leitakse `TRAINING_PACKAGE_DOWNLOADS` kõige
  uuemast kirjest.
- Pilt ja YOLO `.txt` asuvad kettal. Pildi kustutamisel failid eemaldatakse,
  kuid Oracle'i metaandmed ja pakiseosed säilivad soft delete'iga.
- `TRAINING_IMAGES.analysis_json` sisaldab eelmärgenduseks kasutatud mudeli
  failinime ja kontrollsummat; `model_sha256` veerg säilitab kontrollsumma ka
  eraldi auditeeritava väärtusena.
- Kõigi `DATE` ja `TIMESTAMP` väärtuste autoriteetne ajavöönd on UTC. API
  lisab Oracle'ist loetud ajatemplitele UTC-ajavööndi enne JSON-väljundit ning
  UI kuvab need brauseri kohalikus ajavööndis.

