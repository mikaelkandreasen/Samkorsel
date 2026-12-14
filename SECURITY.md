# Sikkerhed

## Rapportér en sårbarhed

Opret **ikke** et offentligt issue for en sikkerhedsfejl. Brug i stedet GitHubs private rapportering:
fanen **Security → Report a vulnerability** i dette repo.

Beskriv, hvad du har fundet, hvordan det kan reproduceres, og hvilken version det gælder (står i bunden af appen og i `/api/healthz`).
Jeg bestræber mig på at svare inden for en uge og udgive en rettelse hurtigst muligt.

## Understøttede versioner

Kun den nyeste udgivelse får sikkerhedsrettelser.

## Hvad appen gør for at beskytte data

- Adgangskoder gemmes som scrypt-hash. Sessioner er tilfældige tokens (kun hashen gemmes) i HttpOnly-cookies med SameSite=Lax (og Secure bag https).
- Invitations- og nulstillingslinks er engangs, tilfældige og tidsbegrænsede; de ligger i URL'ens `#`-del og sendes dermed ikke til serveren eller i referrer-headere.
- Forsøgsbegrænsning på login, glemt adgangskode og link-løsning.
- CSRF-beskyttelse (påkrævet header og kontrol af origin), streng Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`.
- Medlemmer ser kun data for de aktiviteter, de selv er medlem af. Det gælder også administratorer, og alle endpoints kontrollerer det på serveren (en automatisk test gennemgår dem alle for IDOR).
- Kørselsstatus (hentet, afleveret, mødte ikke op) kan kun sættes af chaufføren eller aktivitetens administrator, og ikke for fremtidige kørsler. Uafklarede kørsler vises kun for administratorer, chaufføren og barnets forældre.
- Ændringslog pr. aktivitet (kun for administratorer, uden telefonnumre), som gemmes i 12 måneder.
- Dataminimering: en afsluttet aktivitet kan arkiveres (skjules for alle), og slettes automatisk med børn, biler og log efter `RETENTION_DAYS` (standard 365).
- Notifikationsmails indeholder ikke telefonnumre.
- Containeren kører som ikke-root med skrivebeskyttet filsystem, uden Linux capabilities og med `no-new-privileges`, hukommelses- og CPU-grænse.
- Appen har ingen tredjepartsafhængigheder (kun Pythons standardbibliotek), så forsyningskæden er lille.

## Anbefalet drift

- Kør bag en reverse proxy med TLS (https). Sæt `TRUST_PROXY=1` **kun** hvis al trafik går via proxyen, og eksponér ikke containerens port direkte mod internettet.
- Sæt `BASE_URL` til den rigtige https-adresse.
- Opbevar `SMTP_PASSWORD` og eventuelt `ADMIN_PASSWORD` som hemmeligheder i din stack/`.env` – aldrig i git. `.env` er ekskluderet i `.gitignore`.
- Brug en stærk adgangskode til administratorkontoen og slå gerne tofaktor til hos din mailudbyder.
- Backup: appen laver dagligt en konsistent backup (SQLites backup-API), kontrollerer den (integritetstjek) og gemmer den i `/data/backups`. Sæt `BACKUP_COPY_DIR` til en monteret mappe på en anden disk/NAS, så der også ligger en kopi uden for volumen, og krypter den eksterne placering. Administratorer ser backupstatus i Administration og får mail, hvis en backup fejler.
- Mål: RPO højst ét døgn, RTO under en time (kopiér backupfilen til `/data/samkorsel.db` og start). Test gendannelse jævnligt med `python server.py --verify-backup <fil>`.
- Bind kun porten til localhost (`HOST_BIND=127.0.0.1`), hvis proxyen kører på samme maskine, og pin imageversionerne (`SAMKORSEL_VERSION`, `CLOUDFLARED_VERSION`).
- Hold imaget opdateret (se `CHANGELOG.md`).

## Persondata

Appen indeholder børns fulde navne samt forældres navn, e-mail og telefonnummer. Den, der driver en instans, er dataansvarlig og skal selv
sikre grundlag, information til de registrerede og sletning efter behov. Sletter man en aktivitet eller en bruger, slettes de tilknyttede data. Arkivér aktiviteter, når sæsonen er slut; arkiverede aktiviteter slettes automatisk efter opbevaringsfristen.


## Kalenderlink og frysning (1.6.0)

Kalenderlinket er en hemmelighed: hvem som helst med linket kan se brugerens kørsler og børnenes fornavne (ikke telefonnumre). Kun en hash gemmes, og linket kan nulstilles eller slettes under Konto. Linket kan hentes højst 120 gange i timen pr. IP. En frossen plan kan ændres af medlemmer med dobbelt bekræftelse; alle ændringer logges og mailes til medlemmerne.


## Adresser (1.8.0)

Afhentningsadresser vises kun for barnets forældre, aktivitetens administratorer og chaufføren på kørselsdagen. De sendes aldrig i mails og skrives ikke i logfilen. Del ikke skærmbilleder af planen uden at tjekke, om der står adresser.
