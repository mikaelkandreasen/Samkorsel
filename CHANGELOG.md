# Changelog

Alle væsentlige ændringer dokumenteres her. Formatet følger [Keep a Changelog](https://keepachangelog.com/da/1.1.0/),
og versionerne følger [Semantic Versioning](https://semver.org/lang/da/).

## [Unreleased]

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
