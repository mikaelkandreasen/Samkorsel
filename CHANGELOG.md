# Changelog

Alle væsentlige ændringer dokumenteres her. Formatet følger [Keep a Changelog](https://keepachangelog.com/da/1.1.0/),
og versionerne følger [Semantic Versioning](https://semver.org/lang/da/).

## [Unreleased]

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
