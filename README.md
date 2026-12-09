# Samkørsel

Selvhostet ugeplan til samkørsel (fodbold/skole) med brugerlogin, flere hold og invitationer.

## Roller
- **Administrator** (hele systemet): opretter hold, inviterer brugere, nulstiller adgangskoder, deaktiverer/sletter brugere.
- **Holdadministrator** (fx træner): inviterer til og styrer sit eget hold – børn, medlemmer, ugedage.
- **Medlem** (forælder): opretter egne biler, tilbyder pladser pr. dag og sætter børn med.

## Navne og telefonnumre
- Børn registreres med fornavn og efternavn.
- Alle brugere registrerer deres telefonnummer (kræves ved oprettelse via invitation).
- Medlemmer af et hold kan se hinandens navn og telefonnummer: chaufførens nummer står på bilen, og et tryk på et barn viser forældrenes numre. Andre hold og udenforstående ser intet.
- Man ser kun de hold, man er medlem af. Det gælder også administratorer.

## Biler og pladser
Under **Konto & biler** opretter hver bruger sine biler (navn + antal pladser til børn ud over én selv).
I ugeplanen vælger man pr. dag og retning ("Kan aflevere" / "Kan hente") hvilken bil, og hvor mange pladser man tilbyder den dag (op til bilens max). Pladsantallet kan ændres bagefter.

## Installation i Dockhand (NUC10, 192.168.1.212, port 666)
1. Opret stack fra dette repo (eller upload mappen). `docker-compose.yml` bygger imaget og eksponerer **666 → 8080**.
2. Sæt miljøvariabler (se `.env.example`): mindst `ADMIN_EMAIL`. `BASE_URL` er `https://samkorsel.saem.dk`.
3. Start stacken. Er `ADMIN_PASSWORD` tom, står et engangslink i containerens log – åbn det og vælg adgangskode.
4. Reverse proxy: `samkorsel.saem.dk` → `http://192.168.1.212:666`, med TLS.
   Proxyen skal sende `Host`, `X-Forwarded-For` og `X-Forwarded-Proto` (Nginx Proxy Manager, Caddy og Traefik gør det som standard).
5. DNS: A/CNAME for `samkorsel.saem.dk` til din offentlige adresse. Åbn kun 443 mod proxyen – **port 666 må ikke videresendes direkte fra internettet**, da appen ved `TRUST_PROXY=1` stoler på proxyens headere.

## Invitationer og mail (Brevo)
Administrator/holdadmin skriver en e-mail → brugeren får et link (gyldigt 7 dage) til at oprette adgangskode og angive navn og telefonnummer.
Findes e-mailen allerede, tilføjes brugeren blot til holdet.

Mail sendes via Brevos SMTP-relay (`smtp-relay.brevo.com`, port 587, STARTTLS):
1. I Brevo: **Settings → SMTP & API → SMTP**. Kopiér **Login** til `SMTP_USER` og generér en **SMTP-nøgle** til `SMTP_PASSWORD`.
   Brug en SMTP-nøgle, ikke en API-nøgle, og brug ikke relay-adressen som login.
2. Verificér afsenderen (eller godkend domænet `saem.dk` med SPF/DKIM) i Brevo og sæt `SMTP_FROM` til en verificeret adresse – ellers afvises mails.
3. Er `SMTP_USER`/`SMTP_PASSWORD` tomme, vises invitationslinket i appen, så det kan kopieres og sendes manuelt.

Mistet adgang uden mail? Lav et nødlink:

    docker exec samkorsel python server.py --reset-link din@mail.dk

## Sikkerhed
- Adgangskoder hashes med scrypt; sessioner er tilfældige tokens (HttpOnly, SameSite=Lax, Secure bag https), 30 dage med løbende forlængelse.
- Forsøgsbegrænsning på login, glemt adgangskode og links; CSRF-beskyttelse (header + origin); CSP og andre sikkerhedsheadere.
- Der gemmes børns navne og forældres navn, e-mail og telefonnummer – kun synligt for medlemmer af samme hold. Sletter man et hold, slettes børn og biler; sletter man en bruger, slettes brugerens oplysninger.

## Data og backup
SQLite i volumen `samkorsel-data` (`/data/samkorsel.db`). Der tages automatisk en backup pr. døgn i `/data/backups` (de seneste 14 gemmes).
