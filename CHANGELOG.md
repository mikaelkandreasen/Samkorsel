# Changelog

Alle væsentlige ændringer dokumenteres her. Formatet følger [Keep a Changelog](https://keepachangelog.com/da/1.1.0/),
og versionerne følger [Semantic Versioning](https://semver.org/lang/da/).

## [Unreleased]

## [1.8.4] - 2026-12-17

### Sikkerhed
- `cloudflared` er hævet fra 2026.5.0 til 2026.11.0 (standardværdien i `docker-compose.yml` og i `.env.example`). Version 2026.5.2 rettede to moderate sårbarheder i afhængigheder, og de nyere versioner normaliserer URL-stier, før reglerne matches.

## [1.8.3] - 2026-12-16

### Ændret
- Licens: koden er fortsat MIT, men SAEM-designet (logo, favicon, stylesheet og udformning) er nu proprietært og dækket af `LICENSE-DESIGN.md`. Fonten SAEM Normal er uændret under SIL OFL 1.1. Fodtekst, README og Docker-label er opdateret.

## [1.8.2] - 2026-12-16

### Ændret
- Designet følger nu SAEM-designreglerne: næsten skarpe hjørner (2 px) i stedet for runde, ingen skygger (linjer og omrids i stedet), og kun SAEM-farver. Advarsler er mørkerød, og bekræftelser er SAEM-grøn.

## [1.8.1] - 2026-12-14

### Ændret
- Udgivelse kræver ikke længere et manuelt tag: et push til `main`, hvor `app/VERSION` er ændret (fx fra GitHub Desktop), bygger og udgiver Docker-imaget og opretter tag og Release automatisk.

## [1.8.0] - 2026-12-11

### Tilføjet
- **Afhentningsadresse pr. barn** (valgfri). Kun barnets forældre, aktivitetens administratorer og chaufføren på selve kørselsdagen kan se den. Den står aldrig i mails, log, eksport eller kalender, og kopieres ikke til en ny sæson.
- **Påmindelse 1 time før** en tur (mail til chauffør og børnenes forældre; også voksenture). Kræver, at aktiviteten har et tidspunkt for dagen. Tjekkes hvert 5. minut og sendes højst én gang pr. tur; kan slås fra under Konto.
- **Import af børn** fra liste/CSV (`Fornavn Efternavn;forælder@mail`), med kobling af forældre, der allerede er medlemmer.
- **Overdragelse af administratorrollen** med én knap.
- **Kørselsregnskab** (valgfrit): gennemførte ture og børn kørt pr. chauffør, og kilometer, hvis aktiviteten angiver km pr. tur. Administratorer ser alle; andre kun sig selv.

## [1.7.0] - 2026-12-11

### Tilføjet
- **Vi henter hinanden:** ny side, hvor voksne kan ønske kørsel fra A til B på en dato og et tidspunkt, evt. som tur/retur (to ben, der kan tages af hver sin chauffør). Andre medlemmer kan *tage turen* og senere *frigive* den igen; ønsker kan slettes (begge ben eller kun ét), og administratorer kan slette alle.
- **Abonnement:** man kan abonnere på mail, når nogen ønsker en tur i aktiviteten, og når en tur mister sin chauffør. Mails indeholder aldrig telefonnumre.
- Egne ønsker og turer man kører vises i kalender-feedet. Forlader man aktiviteten, aflyses ens ønsker, og ture man skulle køre, åbnes igen med besked. Ture slettes automatisk 30 dage efter datoen.

## [1.6.0] - 2026-12-11

### Tilføjet
- **Blød frysning:** aktivitetens administrator kan fryse planen (fx når begivenheden starter eller lukkes). Planen kan stadig ændres, men hver ændring kræver dobbelt bekræftelse (to dialoger plus en servertoken bundet til brugeren), og alle medlemmer får en mail med præcis, hvad der er ændret. Ændringerne vises i et banner og i ændringsloggen. Kørselsstatus (hentet/afleveret) er ikke omfattet. NB: det er mail og visning i appen, ikke web push.
- **Kalender-feed (ICS):** hemmeligt link pr. bruger, vist én gang (kun hash gemmes), kan nulstilles og slettes. Viser egen kørsel med hvilke børn, der skal med, og egne børns kørsel med hvem de kører med. Aldrig telefonnumre.
- **Påmindelser på mail** aftenen før (kan slås fra under Konto; aflysninger og udeblevne børn kan ikke slås fra). Chauffører får besked om, hvem de skal have med, forældre om deres børns kørsel, og administratorer om kørsler uden chauffør.
- **Autostole/puder:** krav pr. barn og antal pr. bil, som hård begrænsning i manuel og automatisk placering.
- **Fravær** pr. barn og uge: barnet tages af ugens biler, og chaufførerne får besked.
- **Administrative værktøjer:** CSV-eksport (beskyttet mod formelinjektion), masseinvitation (op til 50) og kopiering af en aktivitet til næste sæson (børn, behov, medlemmer og tider, men ikke biler).

### Ændret
- Intern: `dt.UTC`, `ApiError` kan bære ekstra felter.

## [1.5.0] - 2026-12-11

Bygget på et teknisk review. Prioritet: først sikkerhed og pålidelighed, så sporbarhed; kalender, push og avanceret fordeling ligger i `docs/PLAN_V2.md`.

### Tilføjet
- **Lukket kørselsflow:** chaufføren (eller en administrator) registrerer hvert barn som hentet, afleveret eller mødte ikke op. Kørslen vises som Undervejs, Afsluttet eller Uafklaret. Uafklarede kørsler efter dato vises som en tydelig advarsel for administratorer, chaufføren og barnets forældre. Et barn, der mødte ikke op, giver straks mail til forældre og administratorer.
- **Aflysning med omfordeling:** når en bil fjernes (af chaufføren, ved sletning af bil, når et medlem forlader aktiviteten eller en bruger deaktiveres/slettes), flyttes børnene automatisk til andre biler samme dag og retning, hvis der er plads. Berørte forældre får mail, og administratorer får besked, hvis nogen mangler plads. Kun fremtidige kørsler berøres; historik bevares.
- **Ændringslog** pr. aktivitet (administratorer) og **overblik** for aktivitetsadministratorer (børn, forældre, biler, pladser, mangler, uafklarede ture, forældre uden børn).
- **Arkivering og automatisk sletning:** en afsluttet aktivitet kan arkiveres og slettes efter `RETENTION_DAYS` (standard 365).
- **Backup:** integritetstjek af hver backup, valgfri ekstern kopi (`BACKUP_COPY_DIR`), backupstatus i Administration, mail til administratorer ved fejl, `--verify-backup`.
- Retfærdig fordeling: ved lige gode biler vælges den chauffør, der hidtil har kørt færrest børn (påvirker aldrig plads eller søskende).
- PWA-manifest (kan lægges på hjemmeskærmen). Ingen offline-lager af persondata.
- `docs/PLAN_V2.md`: resten af reviewet som prioriteret plan.

### Ændret
- Compose er hærdet (skrivebeskyttet filsystem, ingen capabilities, no-new-privileges, ressourcegrænser) og `cloudflared` er pinnet til en fast version (`CLOUDFLARED_VERSION`).
- Arkiverede aktiviteter er skjult for alle medlemmer.

### Tests
- 21 nye tests: statusflow og rettigheder, uafklarede ture, aflysning (flyttet, ingen plads, fuld bil), deaktivering, bil/medlem fjernet, barn slettet, log, fairness, tilfældige fordelingsscenarier (ingen overfyldte biler, ingen børn to steder, gentagelse ændrer intet), arkivering, opbevaring, backup og gendannelse på ren installation, genbrug og udløb af invitation, manifest.

## [1.4.2] - 2026-12-10

### Ændret
- Udseendet følger SAEM-profilen: Navy, guld, mørk guld, sten, sand, skifer, dæmpet blå og streg som farver. Overskrifter i SAEM Normal (selvhostet, OFL-licens), brødtekst i Inter eller systemskrift, logo i sidehoved og login, SAEM-ikonet som favicon.
- Mørk visning bruger navy som baggrund og guld som accent.
- `Content-Security-Policy` har fået `font-src 'self'` til de selvhostede skrifter.

## [1.4.1] - 2026-12-10

### Ændret
- Ugedagene fylder hele sidens bredde og ombrydes til flere rækker på mindre skærme (mindst ca. 240 px pr. dag). Det er det samme, om sidebaren er åben eller lukket.
- Sidebaren er nu et overlay oven på ugeplanen (lukkes med ✕, klik udenfor eller Escape) og er lukket som standard.

## [1.4.0] - 2026-12-09

### Ændret
- "Hold" hedder nu "aktivitet" overalt i brugerfladen og i beskeder. API og database bruger stadig `teams`.
- Børn, medlemmer og aktivitetens indstillinger ligger i en sammenklappelig sidebar til venstre (☰, valget huskes). På mobil lægges den over ugeplanen.
- Børn og biler er samlet ét sted (stamdata, oprettes én gang). Kontosiden har kun konto, udseende og adgangskode.
- Tydeligere ugeplan: overskrift med aktivitet og periode, tal for behov / har plads / mangler, og statusmærker med tekst og ikon (ikke kun farve).
- Knappen "I dag" er erstattet af "Start", som går til aktivitetens første uge. Appen åbner i den aktuelle uge, hvis aktiviteten kører nu, ellers i næste periodes start.
- **Oprettelse af en aktivitet kræver nu mindst én uge** (API: `weeks` er påkrævet). En aktivitet kan ikke længere gemmes uden uger; ældre aktiviteter uden uger kører stadig alle uger, indtil de får valgt uger.

### Tilføjet
- Mørk visning (automatisk, lys, mørk) uden blink ved indlæsning.
- `app/static/weeks.js` med rene funktioner og `tests/frontend.test.js` (kør `node --test tests/frontend.test.js`).
- Tests for aktiviteter og uger, isolation mellem aktiviteter, XSS/CSP og frontendens hjælpefunktioner.

### Rettet
- Dag-/ugenavigation kunne nulstilles ved opdatering (adressen blev læst igen ved hver opdatering).

## [1.3.0] - 2026-12-09

### Tilføjet
- Afleverings- og hentetider pr. ugedag for holdet, med mulighed for at ændre tiden for en enkelt uge. Tiderne vises i ugeplanen.
- "Mit overblik": mine kørsler og mine børns kørsel med tider, chauffør og telefonnummer.
- "Kopiér som tekst": ugens plan på udklipsholderen til en beskedgruppe.
- "Kopiér mine biler fra forrige uge" og "Også hentning/aflevering samme dag" ved oprettelse af bil.
- `docs/DESIGNBESLUTNINGER.md`: spørgsmål og svar fra planlægger og udvikler, med hvad der er gjort og fravalgt.

### Rettet
- Samtidige forespørgsler kunne overfylde en bil. Skrivende forespørgsler tager nu skrivelåsen, før der kontrolleres.
- `docker stop` ventede på timeout, fordi SIGTERM blev ignoreret. Serveren lukker nu pænt ned.

### Tests
- Tests for tider, kopiering af uger, samtidighed og opgradering af en gammel database.

## [1.2.0] - 2026-12-09

### Tilføjet
- Behov for kørsel: børn har et fast behov (dage og retninger) og kan få en undtagelse for en enkelt uge. Ugeplanen viser, hvem der har plads, og hvem der mangler.
- Automatisk fordeling af børn på ugens biler (hele ugen eller én dag/retning): eget barn i egen bil, søskende samles, pladser respekteres, eksisterende placeringer flyttes ikke.
- Aktive uger pr. hold: holdet kan begrænses til bestemte uger. Inaktive uger viser en besked med genvej til forrige/næste aktive uge.
- Nye API-endpoints: `POST /api/teams/{id}/needs`, `/children/{cid}/needs` og `/allocate`.

### Rettet
- Uge- og holdskift i ugeplanen blev nulstillet af adressen (`#team=…&week=…`), så knapperne ‹ og › ikke flyttede ugen. Adressen læses nu kun ved opstart.

### Ændret
- Eksisterende børn får ved opgradering behov for kørsel alle dage, så intet ændrer sig, før man selv justerer det.

## [1.1.2] - 2026-12-09

### Ændret
- Release-workflowet kan nu startes manuelt (Actions → Release → Run workflow) og udgiver versionen i `app/VERSION`.
- Workflowet springer oprettelse af GitHub Release over, hvis den allerede findes, og opretter ellers både tag og release.

## [1.1.1] - 2026-12-09

### Ændret
- `docker-compose.yml` bruger nu som standard det færdige image fra GitHub (ingen build på serveren). Det undgår Dockhand-fejlen `mkdir /root/.docker: read-only file system`, uanset hvilken compose-sti stacken har.
- Den byggende variant hedder nu `docker-compose.build.yml`. `docker-compose.image.yml` er udgået.

## [1.1.0] - 2026-12-09

### Tilføjet
- Understøttelse af Cloudflare Tunnel: `TRUST_CLOUDFLARE=1` bruger `CF-Connecting-IP` og sætter sikre cookies.
- `docker-compose.image.yml`: kør et færdigt image fra GitHub uden build på serveren.
- Valgfri `cloudflared`-service i begge compose-filer (profil `tunnel`).
- `docs/INSTALLATION.md`: komplet vejledning til Dockhand og Cloudflare Tunnel.
- `HOST_BIND` til at binde værtsporten til en bestemt adresse.

## [1.0.0] - 2026-12-09

Første udgivelse.

### Tilføjet
- Ugeplan for samkørsel (mandag–søndag, valgfrie ugedage pr. hold) med "kan aflevere" og "kan hente".
- Brugerlogin med invitation via mail eller link, nulstilling af adgangskode og nødlink via `--reset-link`.
- Flere hold pr. bruger. Man ser kun de hold, man er medlem af. Roller: administrator, holdadministrator, medlem.
- Brugere opretter egne biler og vælger antal pladser pr. dag og retning.
- Børn registreres med fornavn og efternavn. Brugere registrerer telefonnummer.
- Tryk på et barn viser forældrenes telefonnumre. Chaufførens nummer vises på bilen.
- Mail via SMTP (testet opsætning til Brevo).
- Dagligt backup af SQLite-databasen (de seneste 14 gemmes).
- Sikkerhed: scrypt-hashede kodeord, HttpOnly/SameSite-cookies, forsøgsbegrænsning, CSRF-beskyttelse, CSP og sikkerhedsheadere.
- Automatiske tests, CI, kodeanalyse (CodeQL), hemmelighedsscan (gitleaks) og releaseflow til GitHub Container Registry.
