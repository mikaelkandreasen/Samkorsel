# Installation med Dockhand og Cloudflare Tunnel

Denne vejledning bruger eksempeladressen `samkorsel.example.com` og serveradressen `<server-ip>`. Erstat dem med dine egne.
Menunavne i Dockhand og Cloudflare kan afvige lidt mellem versioner.

## Overblik

1. Gør mail klar (valgfrit, men anbefalet): Brevo eller anden SMTP-udbyder.
2. Tilføj repoet i Dockhand og opret en stack fra Git.
3. Sæt miljøvariabler og deploy.
4. Opret administratoren via linket i loggen.
5. Kobl Cloudflare Tunnel på, så siden kan nås på internettet uden åbne porte.

## 1. Mail (Brevo)

1. Brevo: **Settings → SMTP & API → SMTP**. Notér **Login** og opret en **SMTP-nøgle** (ikke en API-nøgle).
2. Godkend dit domæne eller som minimum afsenderadressen under **Senders, domains & dedicated IPs**.

Uden mail virker appen stadig: administratoren ser invitationslinket i appen og sender det selv.

## 2. Compose-filer

| Fil | Bruges når |
|---|---|
| `docker-compose.yml` | **Standard, bruges af Dockhand.** Henter et færdigt image fra GitHub. Der bygges intet på serveren. |
| `docker-compose.build.yml` | Bygger imaget selv fra `Dockerfile` (udvikling eller egen server med build). |

Imaget udgives automatisk, når du pusher en ændret `app/VERSION` til `main` (det kan gøres direkte fra GitHub Desktop, uden kommandolinje; GitHub opretter selv tagget og en Release). Du kan også starte det manuelt via Actions → Release → Run workflow. Pakken `ghcr.io/<ejer>/samkorsel` skal sættes til **Public** på GitHub (**Package settings → Change visibility**), ellers skal Dockhand have login til `ghcr.io`.

### Fejlen `mkdir /root/.docker: read-only file system`

Fejlen opstår, når Dockhand forsøger at *bygge* et image (loggen siger `Image … Building`), og dens egen container har en skrivebeskyttet `/root/.docker`. Det er et forhold ved Dockhand og ikke ved appen. Standardfilen bygger ikke, så den undgår fejlen. Ser du stadig `Building`, bruger stacken en gammel compose-fil: synkronisér repoet i Dockhand, og kontrollér at stacken peger på `docker-compose.yml`.

Vil du bygge på serveren alligevel, skal Dockhand have en skrivbar Docker-konfigurationsmappe, fx `DOCKER_CONFIG=/tmp/.docker` i Dockhands egen compose-fil (og genstart Dockhand).

## 3. Tilføj repoet og opret stacken i Dockhand

1. Vælg det miljø (den Docker-host), appen skal køre på.
2. **Git → Repositories → Add Repository**: URL `https://github.com/<ejer>/Samkorsel.git`, branch `main`, ingen credentials (offentligt repo).
3. Opret en ny **stack fra Git**, navn `samkorsel`, vælg repoet og **compose-sti `docker-compose.yml`**.
4. Sæt miljøvariabler (der ligger bevidst ingen `.env` i repoet):

```
HOST_PORT=666
BASE_URL=https://samkorsel.example.com
TRUST_CLOUDFLARE=1
TZ=Europe/Copenhagen
ADMIN_EMAIL=din@mail.dk
ADMIN_PASSWORD=
SAMKORSEL_VERSION=latest
SMTP_HOST=smtp-relay.brevo.com
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USER=<Login fra Brevo>
SMTP_PASSWORD=<SMTP-nøglen>
SMTP_FROM=Samkørsel <samkorsel@example.com>
```

Lad `ADMIN_PASSWORD` stå **tom**, så udskrives et engangslink i containerens log. Pin gerne `SAMKORSEL_VERSION` til en bestemt version (fx `1.8.1`) i stedet for `latest`.

5. **Deploy.** Containeren skal blive *running* og efter lidt tid *healthy*.
6. Test på lokalnettet: `http://<server-ip>:666/api/healthz` skal svare `{"ok": true, "version": "…"}`.

## 4. Opret administratoren

1. Åbn containerens log og kopiér linket `…/#invite=…`.
2. Før Cloudflare er sat op: erstat starten med `http://<server-ip>:666`, så det virker på lokalnettet.
3. Vælg navn, telefonnummer og adgangskode.
4. Er linket udløbet: `docker exec samkorsel python server.py --reset-link din@mail.dk`.

## 5. Cloudflare Tunnel

Med en tunnel åbner du **ingen porte** i routeren, og du skal ikke bruge en egen reverse proxy. Cloudflare sørger for https og certifikat.

Vælg én af to veje:

### A. Du har allerede en cloudflared-tunnel

1. Cloudflare **Zero Trust → Networks → Tunnels →** din tunnel **→ Public Hostname → Add**.
2. Hostname `samkorsel.example.com`, service **HTTP**, URL `<server-ip>:666` (eller `localhost:666`, hvis cloudflared kører på samme maskine).
3. DNS-posten oprettes automatisk af Cloudflare.

### B. Tunnel som en del af stacken

1. Opret en tunnel i Zero Trust (**Create a tunnel → Cloudflared → Docker**) og kopiér **token**.
2. Tilføj variablerne i Dockhand: `COMPOSE_PROFILES=tunnel`, `CLOUDFLARE_TUNNEL_TOKEN=<token>` og gerne `HOST_BIND=127.0.0.1`.
3. I tunnelens **Public Hostname**: hostname `samkorsel.example.com`, service **HTTP**, URL `samkorsel:8080`.
4. Deploy stacken igen.

### Vigtigt om sikkerhed

- `TRUST_CLOUDFLARE=1` får appen til at stole på Cloudflares headere (`CF-Connecting-IP`) og til at regne forbindelsen for https. Det er kun sikkert, når appen **ikke** kan nås direkte fra internettet. **Videresend aldrig port 666 fra routeren.**
- `BASE_URL` skal være den præcise https-adresse, brugerne bruger, ellers peger invitationslinks forkert, og login afvises.
- Vil du have ekstra beskyttelse, kan du lægge Cloudflare Access foran `/` (men ikke foran invitationslinks, hvis forældrene ikke har en Cloudflare-identitet).

## 6. Tag den i brug

1. **Administration → Aktiviteter:** opret en aktivitet med navn, ugedage og de uger, den kører. Du bliver aktivitetsadministrator.
2. Tilføj børnene med fornavn og efternavn.
3. Invitér forældrene under **Medlemmer**. Står der "mail ikke sat op", er SMTP-variablerne forkerte, og linket kan kopieres manuelt.
4. Hver forælder opretter sin bil under **Konto & biler** og tilbyder pladser i ugeplanen.

## Opdatering

- **Image-stack:** sæt `SAMKORSEL_VERSION` til den nye version (eller brug `latest`), og tryk **Deploy** med pull af nyt image.
- **Byggede stacks:** brug `docker-compose.build.yml`, synkronisér repoet og deploy. Versionen vises nederst i appen.
- Data ligger i volumen `samkorsel-data` og bevares.

## Backup

Appen tager en konsistent backup pr. døgn (SQLites backup-API), kontrollerer den med et integritetstjek og gemmer de seneste 14 i `/data/backups`.
Status vises under **Administration → Backup**, og administratorer får en mail, hvis en backup fejler.

**Ekstern kopi (anbefalet):** montér en mappe på en anden disk eller NAS, fx i `.env`: `BACKUP_HOST_DIR=/mnt/nas/samkorsel` og `BACKUP_COPY_DIR=/backup-ekstern`, og fjern `#` ved volumenlinjen i `docker-compose.yml`. Backup i samme volumen beskytter ikke mod, at disken går tabt.
Mål: RPO højst ét døgn. Kontrollér en backupfil med `python server.py --verify-backup /data/backups/<fil>` (i containerens terminal).

**Gendan:** stop stacken, kopiér den ønskede backupfil til `/data/samkorsel.db` i volumen `samkorsel-data`, og start igen.
Prøv en gendannelse på en test-stack et par gange om året.

## Opbevaring af persondata

Når sæsonen er slut: **Administration → Aktiviteter → Arkivér**. Arkiverede aktiviteter er skjult for alle og slettes automatisk (børn, biler, log) efter `RETENTION_DAYS` dage (standard 365, 0 = aldrig). Gendan en aktivitet inden da med **Gendan**.

Se også [DESIGNBESLUTNINGER.md](DESIGNBESLUTNINGER.md).

## Fejlsøgning

| Symptom | Årsag og løsning |
|---|---|
| `mkdir /root/.docker: read-only file system` | Se afsnit 2. Synkronisér repoet; standardfilen bygger ikke. |
| `pull access denied` / `unauthorized` ved image | Pakken på GitHub er ikke offentlig. Gør den offentlig, eller giv Dockhand login til `ghcr.io`. |
| Invitationslink peger på `localhost` | `BASE_URL` mangler. |
| "Ugyldig oprindelse" ved login | `BASE_URL` passer ikke til adressen i browseren. |
| Cloudflare viser fejl 502 | Tunnelens service-URL er forkert, eller containeren kører ikke. Tjek `samkorsel:8080` (indbygget tunnel) eller `<server-ip>:666`. |
| Ingen mails | Tjek `SMTP_USER`/`SMTP_PASSWORD` (SMTP-nøgle) og verificeret afsender. |
| Mistet adgang | `--reset-link` (se afsnit 4). |
