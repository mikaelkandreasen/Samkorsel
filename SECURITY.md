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
- Medlemmer ser kun data for de hold, de selv er medlem af. Det gælder også administratorer.
- Appen har ingen tredjepartsafhængigheder (kun Pythons standardbibliotek), så forsyningskæden er lille.

## Anbefalet drift

- Kør bag en reverse proxy med TLS (https). Sæt `TRUST_PROXY=1` **kun** hvis al trafik går via proxyen, og eksponér ikke containerens port direkte mod internettet.
- Sæt `BASE_URL` til den rigtige https-adresse.
- Opbevar `SMTP_PASSWORD` og eventuelt `ADMIN_PASSWORD` som hemmeligheder i din stack/`.env` – aldrig i git. `.env` er ekskluderet i `.gitignore`.
- Brug en stærk adgangskode til administratorkontoen og slå gerne tofaktor til hos din mailudbyder.
- Tag backup af volumen `/data` (appen laver også et dagligt dump i `/data/backups`).
- Hold imaget opdateret (se `CHANGELOG.md`).

## Persondata

Appen indeholder børns fulde navne samt forældres navn, e-mail og telefonnummer. Den, der driver en instans, er dataansvarlig og skal selv
sikre grundlag, information til de registrerede og sletning efter behov. Sletter man et hold eller en bruger, slettes de tilknyttede data.
