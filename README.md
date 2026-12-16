# Samkørsel

Selvhostet ugeplan til samkørsel til fodbold, skole og fritidsaktiviteter. Erstatter det fælles Excel-ark:
forældre opretter deres biler, tilbyder pladser pr. dag og sætter børn med – med login, flere aktiviteter og invitationer.

- Ingen tredjepartsafhængigheder: kun Python-standardbiblioteket og SQLite
- Kører i Docker, data i én SQLite-fil med automatisk backup
- Dansk brugerflade · [MIT-licens til koden](LICENSE) · [SAEM Design-licens](LICENSE-DESIGN.md) · [Changelog](CHANGELOG.md) · [Designbeslutninger](docs/DESIGNBESLUTNINGER.md)

## Funktioner

**Roller**
- **Administrator** (hele systemet): opretter aktiviteter, inviterer brugere, nulstiller adgangskoder, deaktiverer/sletter brugere.
- **Aktivitetsadministrator** (fx træner): inviterer til og styrer sin egen aktivitet – børn, medlemmer, ugedage og aktive uger.
- **Medlem** (forælder): opretter egne biler, tilbyder pladser og sætter børn med.
- Man ser kun de aktiviteter, man er medlem af – også som administrator.

**Biler og pladser**
Hver bruger opretter sine biler (navn + antal pladser til børn ud over føreren). I ugeplanen vælger man pr. dag og retning
("Kan aflevere" / "Kan hente") hvilken bil og hvor mange pladser man tilbyder den dag, op til bilens maksimum.
Appen forhindrer overfyldte biler og sørger for, at et barn kun sidder i én bil pr. dag og retning.

**Behov for kørsel og automatisk fordeling**
Børn oprettes med behov for kørsel alle aktivitetens dage (aflevering og hentning). Forældre og holdadministratorer justerer det
faste behov under "Børn", og enkelte uger i ugeplanen (×, "+ Behov for kørsel"). Ugeplanen viser pr. dag og retning, hvor mange
der har behov, hvem der har plads, og hvem der mangler. Forældre og chauffører sætter børn på en bil, eller man trykker
**Fordel automatisk** (for en dag/retning eller hele ugen). Fordelingen sætter først børn i deres egen forælders bil, samler
søskende, respekterer antal pladser og flytter aldrig børn, der allerede er placeret.

**Tidspunkter og overblik**
Aktivitetens indstillinger har afleveringstid og hentetid pr. ugedag, som en administrator kan ændre for en enkelt uge. "Mit overblik"
samler mine kørsler og mine børns kørsel (med chaufførens nummer). "Kopiér som tekst" lægger ugens plan på udklipsholderen til en
beskedgruppe, og "Kopiér mine biler fra forrige uge" gentager dine biler.

**Aktive uger**
En aktivitet kører i bestemte uger (fx "10-12, 15"). Ugerne vælges, når aktiviteten oprettes, og kan ændres i aktivitetens indstillinger. "Start" i toppen går til aktivitetens første uge.
I uger uden aktivitet vises en besked med genvej til forrige/næste aktive uge, og der kan ikke oprettes biler.

**Navne og telefonnumre**
Børn registreres med fornavn og efternavn, og brugere angiver deres telefonnummer. Medlemmer af en aktivitet kan se hinandens
navn og nummer: chaufførens nummer står på bilen, og et tryk på et barn viser forældrenes numre.

## Kom i gang

```bash
cp .env.example .env        # sæt mindst ADMIN_EMAIL
docker compose -f docker-compose.build.yml up -d --build
```

Åbn <http://localhost:8080>. Ved første start (tom database) oprettes administratoren:
- Er `ADMIN_PASSWORD` tom, skrives et engangslink til at vælge adgangskode i containerens log (`docker logs samkorsel`).
- Er den sat, bruges den som adgangskode.

Derefter: opret en aktivitet (med uger) under **Administration**, tilføj børnene, og invitér forældrene.

## Konfiguration

Alt styres med miljøvariabler (se `.env.example`):

| Variabel | Standard | Beskrivelse |
|---|---|---|
| `HOST_PORT` | `8080` | Port på værten (compose) |
| `BASE_URL` | `http://localhost:8080` | Offentlig adresse, bruges i invitationslinks |
| `TRUST_PROXY` | `0` | `1` hvis al trafik går via en reverse proxy (se nedenfor) |
| `TRUST_CLOUDFLARE` | `0` | `1` hvis al trafik går via Cloudflare Tunnel (se nedenfor) |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | – | Opretter administratoren ved første start |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | – | Mail til invitationer (valgfrit) |
| `BACKUP_KEEP` | `14` | Antal daglige backups, der gemmes |
| `DATA_DIR` | `/data` | Hvor databasen ligger |
| `TZ` | `Europe/Copenhagen` | Tidszone |

### Bag en reverse proxy (internettet)

Kør appen bag en proxy med TLS (Nginx Proxy Manager, Caddy, Traefik …), der videresender til containerens port og sender
`Host`, `X-Forwarded-For` og `X-Forwarded-Proto`. Sæt så `BASE_URL=https://dit.domæne` og `TRUST_PROXY=1`.
Containerens port må **ikke** være direkte tilgængelig fra internettet, da `TRUST_PROXY=1` får appen til at stole på proxyens headere.

### Bag Cloudflare Tunnel (cloudflared)

Brug `TRUST_CLOUDFLARE=1` og `BASE_URL=https://dit.domæne`, når al trafik går gennem en Cloudflare Tunnel. Appen bruger så `CF-Connecting-IP` som besøgendes adresse og sætter sikre cookies. Port må ikke videresendes fra internettet. Se [docs/INSTALLATION.md](docs/INSTALLATION.md) for en komplet vejledning til Dockhand med færdigt image (`docker-compose.yml`) og tunnel.

### Mail (eksempel: Brevo)

Invitationer og nulstilling sendes via SMTP. Er `SMTP_USER`/`SMTP_PASSWORD` tomme, vises linket i appen, så administratoren kan
kopiere det og sende det selv. Med Brevo (SMTP-relay):

1. I Brevo: **Settings → SMTP & API → SMTP**. Kopiér **Login** til `SMTP_USER` og generér en **SMTP-nøgle** til `SMTP_PASSWORD`
   (en SMTP-nøgle, ikke en API-nøgle).
2. Verificér afsenderen (eller godkend dit domæne med SPF/DKIM) i Brevo, og sæt `SMTP_FROM` til en verificeret adresse.
3. `SMTP_HOST=smtp-relay.brevo.com`, `SMTP_PORT=587`, `SMTP_SECURITY=starttls`.

### Mistet adgang

Lav et nødlink til en bruger (kræver adgang til serveren):

```bash
docker exec samkorsel python server.py --reset-link bruger@example.com
```

## Data, backup og persondata

- Databasen er `/data/samkorsel.db` (volumen `samkorsel-data`). Appen tager automatisk en backup pr. døgn i `/data/backups`.
- Appen indeholder **børns fulde navne** og **forældres navn, e-mail og telefonnummer** – kun synligt for medlemmer af samme aktivitet.
  Den, der driver en instans, er dataansvarlig og skal selv sikre behandlingsgrundlag og information til de registrerede.
  Sletter man en aktivitet eller en bruger, slettes de tilknyttede data.

## Sikkerhed

Se [SECURITY.md](SECURITY.md) for hvordan man rapporterer en sårbarhed, og hvad appen gør for at beskytte data
(scrypt-hashede kodeord, sikre cookies, forsøgsbegrænsning, CSRF-beskyttelse, CSP m.m.).

## Udvikling

```bash
python3 -m unittest discover -s tests -v   # tests
pip install ruff && ruff check .           # lint
```

Se [CONTRIBUTING.md](CONTRIBUTING.md). Versionering følger [SemVer](https://semver.org/lang/da/); versionen står i `app/VERSION`
og vises nederst i appen. En udgivelse sker ved at pushe en ændret `app/VERSION` til `main` (tagget `vX.Y.Z` oprettes automatisk), hvorefter GitHub Actions bygger og udgiver Docker-imaget og en GitHub Release
(se [docs/UDGIVELSE.md](docs/UDGIVELSE.md) for tjekliste til at gøre repoet offentligt).

## Licens

- **Kode:** [MIT](LICENSE) © 2026 DIY_Solutions_By_Mikael
- **Design** (logo, favicon, stylesheet og udformning): proprietær, alle rettigheder forbeholdes, se [LICENSE-DESIGN.md](LICENSE-DESIGN.md). Du må køre appen som udgivet, men skal fjerne eller erstatte designfilerne, hvis du udgiver en fork.
- **Skrifttype** (SAEM Normal): SIL Open Font License 1.1, se `app/static/fonts/OFL.txt`.

## Brugerfladen

Sidebjælken til venstre (☰) samler børn og biler (stamdata, oprettes én gang), medlemmer, aktivitetens indstillinger og kørselsoversigt.
Udseende (automatisk, lys eller mørk) skiftes med knappen i toppen eller under Konto.

## Sikker gennemførsel af kørsel

Chaufføren (eller en administrator) registrerer hvert barn som hentet, afleveret eller mødte ikke op. En kørsel er først afsluttet, når alle børn er afsluttet, og uafklarede kørsler vises som en advarsel. Fjernes en bil, flyttes børnene automatisk til andre biler, og berørte forældre får besked. Aktivitetsadministratorer har overblik og en ændringslog. Se `docs/PLAN_V2.md` for det, der kommer senere.
