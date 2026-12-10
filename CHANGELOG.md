# Changelog

Alle væsentlige ændringer dokumenteres her. Formatet følger [Keep a Changelog](https://keepachangelog.com/da/1.1.0/),
og versionerne følger [Semantic Versioning](https://semver.org/lang/da/).

## [Unreleased]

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
