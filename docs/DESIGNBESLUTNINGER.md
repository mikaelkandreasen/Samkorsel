# Designbeslutninger: spørgsmål og svar

Denne fil samler de spørgsmål, en rutineret planlægger af forældrekørsel og en rutineret udvikler ville stille til Samkørsel,
og hvad appen gør ved dem. Hvert svar siger, om det er **gjort** (og i hvilken version), **dokumenteret** eller **bevidst fravalgt**.

## A. Spørgsmål fra en rutineret kørselsplanlægger

**1. Hvordan ser jeg hurtigt, hvem der mangler en plads?**
Gjort (1.2.0). Hvert barn har et behov for kørsel pr. dag og retning. Ugeplanen viser pr. dag og retning, hvor mange der har
behov, hvor mange der har plads, og hvem der mangler (rødt). Øverst står et ugeoverblik.

**2. Skal børn ikke have kørsel alle dage? Hvem bestemmer det?**
Gjort (1.2.0). Nye børn starter med behov alle holdets dage, aflevering og hentning. Barnets forældre og holdadministratorer
justerer det faste behov under "Børn". Enkelte uger ændres direkte i ugeplanen (× fjerner behovet, "+ Behov for kørsel"
tilføjer det). Det er til sygdom, ferie og kampe.

**3. Kan systemet fordele børnene for mig?**
Gjort (1.2.0). "Fordel automatisk" kan køres for en dag/retning eller hele ugen. Rækkefølge: eget barn i egen forælders bil,
søskende samles, resten fyldes i den bil, hvor de passer bedst. Antal pladser overskrides aldrig, og børn, der allerede er
placeret, flyttes aldrig. Mangler der pladser, siger appen, hvor mange der stadig står uden. Appen vælger *børn til biler*,
ikke chauffører: kørsel er frivillig og tilbydes af forældrene.

**3b. Hvad hvis en chauffør melder afbud?**
Dokumenteret. Sletter chaufføren sin bil, bliver børnene "mangler plads" igen og kan sættes på en anden bil eller fordeles
automatisk. Der sendes ingen automatisk besked, se punkt 14.

**4. Har holdet forskellige tider på forskellige dage?**
Gjort (1.3.0). Aktivitetens indstillinger har en tabel med afleveringstid og hentetid pr. ugedag. En administrator kan ændre tiden
for en enkelt uge ("Ændr tid (kun denne uge)", markeret med *) og nulstille den igen. Tiderne står ved hver dag og retning,
i "Mit overblik" og i den kopierede tekst.

**5. Hvad med uger uden træning (ferie) eller en aktivitet, der kun kører nogle uger?**
Gjort (1.2.0). Holdet kan sættes til bestemte uger, fx `10-12, 15`. Uden valg kører holdet alle uger. I uger uden aktivitet vises
en besked med genvej til forrige/næste aktive uge, og der kan ikke oprettes biler eller ændres tider.

**6. Skal jeg oprette min bil forfra hver uge?**
Gjort (1.3.0). "Kopiér mine biler fra forrige uge" opretter dine egne biler igen (samme bil, retning, pladser og note, uden
børn). Det kopierer kun *dine* biler, så ingen forpligtes af en anden. Dubletter oprettes ikke. Desuden kan man oprette
aflevering og hentning samme dag i ét trin ("Også hentning samme dag").

**7. Jeg vil bare se, hvad jeg skal i denne uge.**
Gjort (1.3.0). "Mit overblik" viser mine kørsler (dag, retning, tid, hvem der er med) og for hvert af mine børn, hvem der kører
dem, med telefonnummer, eller at der mangler plads. Overskriften viser antal kørsler og antal, der mangler.

**8. Vi koordinerer i en beskedgruppe. Kan planen komme dertil?**
Gjort (1.3.0). "Kopiér som tekst" lægger ugens plan på udklipsholderen (dag, retning, tid, chauffør med nummer, børn, og hvem
der mangler plads), klar til at blive indsat i en beskedgruppe.

**9. Hvordan holder vi styr på retfærdighed?**
Delvist. "Kørselsoversigt (alle uger)" viser pr. chauffør antal ture og børn kørt, og pr. barn hvor mange gange det har siddet
i bil. Appen presser ingen til at køre og fordeler ikke chauffører automatisk.

**10. Kan en bedsteforælder eller en anden hjælper køre?**
Dokumenteret. Inviter vedkommende som medlem af holdet. Der er bevidst ingen gæstekonti uden login, fordi telefonnumre vises
for holdets medlemmer.

**11. Kan jeg få planen i min kalender eller en påmindelse på mail?**
Bevidst fravalgt i 1.3.0. Kalenderabonnement (iCal) og påmindelser kræver en planlagt baggrundsopgave og
afmeldingshåndtering. De er gode kandidater til en senere version.

## B. Spørgsmål fra en rutineret udvikler

**1. Kan to forældre tage den sidste plads samtidig?**
Det kunne de. Kontrollen læste først og skrev bagefter uden lås, så to samtidige forespørgsler kunne overfylde en bil. En test
med ti samtidige forespørgsler mod en bil med to pladser fejlede uden rettelsen. Rettet (1.3.0): alle skrivende forespørgsler
tager skrivelåsen (`BEGIN IMMEDIATE`) før kontrollen. Testen kører nu altid.

**2. Hvordan lukker containeren ned?**
Python som PID 1 ignorerer SIGTERM, så `docker stop` ventede 10 sekunder og dræbte processen. Rettet (1.3.0): SIGTERM og
SIGINT lukker serveren pænt, så igangværende forespørgsler afsluttes.

**3. Hvordan opgraderes databasen?**
Skemaet oprettes med `CREATE TABLE IF NOT EXISTS`, og nye kolonner tilføjes med `ALTER TABLE`, når de mangler. Opgraderingen
er idempotent og testet mod en database i det gamle format: data bevares, eksisterende børn får behov for kørsel alle dage
(én gang), og behov, brugeren senere fjerner, genskabes ikke ved næste start. Der er ikke en nedgraderingsvej. Tag backup, før du
opdaterer til en ny større version.

**3b. Hvordan gendanner jeg en backup?**
Dokumenteret. Appen gemmer en backup pr. døgn (de seneste 14) i `/data/backups`. Stop containeren, kopiér den ønskede fil til
`/data/samkorsel.db`, og start igen.

**4. Hvad sker der med tidszoner og uger?**
Ugenøgler (`ÅÅÅÅ-Wuu`, ISO 8601) beregnes i browseren. Serveren gemmer kun nøglerne og er derfor uafhængig af serverens tidszone.
Tidspunkter gemmes som lokal tid (`tt:mm`) uden tidszone, fordi de gælder et sted i Danmark. Uge 53 er understøttet.

**5. Hvad stoler appen på bag Cloudflare Tunnel eller en proxy?**
Kun hvis det er slået til: `TRUST_CLOUDFLARE=1` (CF-Connecting-IP, https) eller `TRUST_PROXY=1` (X-Forwarded-*). Det er kun
sikkert, når appen ikke kan nås direkte fra internettet. Se `docs/INSTALLATION.md` og `SECURITY.md`.

**6. Skalerer det?**
Én proces, SQLite i WAL-tilstand og skrivelås pr. skrivende forespørgsel. Det er valgt for enkelhedens skyld og er beregnet til nogle få hold med op til nogle hundrede brugere. Det er ikke lastmålt. Forsøgsbegrænsningen ligger i hukommelsen, så der skal være én instans (ikke flere replikaer).

**7. Hvordan er det testet?**
31 automatiske API-tests (rettigheder, hold-isolation, kapacitet, samtidighed, behov, aktive uger, tider, fordeling,
kopiering af uger, databaseopgradering), lint, kodeanalyse og hemmelighedsscan i CI. Brugerfladen er afprøvet manuelt i en
rigtig browser (uge-/holdskift, behov, fordeling, aktive uger, tider, kopiering), men der er **ingen automatiske
browsertests** i CI endnu. Det er en kendt mangel. Docker-imaget og releaseflowet bygges først af GitHub Actions.

**8. Er API'et stabilt?**
Nej: det er et internt API til appens egen brugerflade og er ikke versioneret. Ændringer står i `CHANGELOG.md`.

**9. Hvordan overvåger jeg den?**
`/api/healthz` (med version) bruges af Docker-healthcheck. Logs går til stdout. Der er ingen metrics.

**10. Persondata og GDPR**
Appen gemmer navne på børn og forældre, e-mail og telefonnummer, og kun det, uden CPR-numre eller fotos. Telefonnumre vises kun
for medlemmer af samme hold. En administrator kan slette brugere, børn og hold, og sletningen følger med til biler og placeringer.
Der er ikke en selvbetjent "slet min konto" endnu.

**11. Tilgængelighed og mobil**
Brugerfladen er responsiv og bruger almindelige knapper, formularer og tastaturnavigation (Escape lukker popup). Den er ikke
gennemgået med skærmlæser.

## C. Funktionalitet, brugervenlighed og sikkerhed (1.4.0)

**Hvad sker der med aktiviteter uden uger (fra før 1.4.0)?** De kører fortsat alle uger, så ingen data forsvinder. Første gang en administrator gemmer
dem, skal der vælges uger. Test: `ActivityTests` (ældre aktivitet uden uger).

**Mister vi data, hvis ugerne ændres?** Nej. Biler og behov for uger uden for perioden bliver liggende og vises igen, hvis ugen tilføjes igen. Test: `ActivityTests` (ændring af uger sletter ikke data).

**Hvilken uge åbner man i?** Den aktuelle uge, hvis aktiviteten kører nu; ellers den næste periodes start; ellers sidste uge. I weekenden vises næste uge. "Start" går til første uge. Test: `tests/frontend.test.js` (smartWeek, defaultWeek).

**Hvem må oprette en aktivitet, og hvad hvis ugerne er ugyldige?** Kun systemadministratorer. Serveren afviser tomme eller ugyldige uger, dage og navne med 400, uanset hvad skærmbilledet tillader. Test: `ActivityTests`, `parseWeekInput`.

**Kan man blive i tvivl om, hvad der er hvad?** Status vises med tekst og ikon ("⚠ 2 mangler", "✓ Alle har plads"), ikke kun med farve. Aflevering og hentning har hver sin sektion og kantstreg. Knapper har tekst eller `aria-label`, og tastaturfokus er synlig.

**Sidebar på små skærme?** Sidebaren er skjult som udgangspunkt under 900 px og lægges ellers over ugeplanen. Valget huskes i browseren. Test: browsertest (ingen vandret scroll ved 390 px).

**Mørk visning uden blink?** `theme.js` indlæses før stilarket og sætter temaet med det samme. Blokeret lager (privat tilstand) giver automatisk visning. Test: `theme.js` i `tests/frontend.test.js`.

**Isolation mellem aktiviteter?** Ikke-medlemmer får 404 på alle aktivitetens endpoints, også som systemadministrator. Test: gennemgang af ca. 19 endpoints i `ActivityTests`.

**XSS via navne?** Navne gemmes uændret og escapes ved visning (`esc`), og CSP forbyder inline-script. Test: `ActivityTests` (CSP, ingen inline-script, ingen `innerHTML +=`), `esc` i frontend-testen og browsertest med et navn som `<img onerror>`.

**Misbrug og belastning?** Login og kodeord har rate limit (se SECURITY.md). Skrivende kald tager skrivelåsen, så biler ikke kan overfyldes.

**Stadig åbent:** ingen browsertest i CI (kun manuelt), ingen kalender-eksport eller påmindelser, ingen selvbetjent sletning af egen konto.

## D. Review og v1.5.0

Et eksternt teknisk review (december 2026) pegede på, at appen løste "hvem kører med hvem?", men ikke "kom barnet sikkert frem?". 1.5.0 prioriterer derfor:

1. **Børns sikkerhed:** status pr. barn og uafklarede ture (`ClosedLoopTests`). Systemet antager aldrig, at et barn er afleveret, fordi kørslen er planlagt. Status kan ikke sættes for fremtiden og kan rettes af en administrator.
2. **Ændringshåndtering:** aflysning omfordeler automatisk og underretter. Den eksisterende fordelingsalgoritme genbruges, så ingen bil overfyldes (`AllocationInvariantTests`).
3. **Persondata:** arkivering og automatisk sletning (`ArchiveAndRetentionTests`), og mails uden telefonnumre.
4. **Drift:** backup verificeres, kopieres væk fra volumen og varsles (`BackupTests`). Compose er hærdet; det kan ikke testes uden Docker og er derfor kun dokumenteret.
5. **Bevidst udskudt** (se `PLAN_V2.md`): kalender, push, påmindelser, adresser, autostole og økonomi. De kræver baggrundsopgaver eller nye persondata og bør bygges et ad gangen.

**Mail i baggrunden:** mails køes under forespørgslen og sendes først efter commit, så en langsom mailserver ikke holder databasens skrivelås. Uden SMTP sendes ingen mails, men ændringen virker.


## E. v1.6.0

- **Blød frysning:** en hård lås ville tvinge administratoren til at åbne og lukke for hver nødændring. I stedet er planen stadig redigerbar, men friktionen er bevidst: to bekræftelser i klienten og en servertoken (bundet til bruger, aktivitet og frysetidspunkt), så en API-klient ikke kan ændre ved et uheld. Alle medlemmer får mail med ændringens indhold uden telefonnumre. Tokenens hemmelighed er pr. proces; efter en genstart skal en åben bekræftelse gentages, hvilket er uskadeligt.
- **Kalender-feed:** token er 256 bit, vises én gang og gemmes kun som hash; nulstilling ugyldiggør det gamle link. Feedet indeholder fornavne på børn og chaufførens navn, fordi brugeren selv bad om det, men aldrig telefonnumre. Hvem som helst med linket kan læse kalenderen, så det skal behandles som en adgangskode.
- **Påmindelser** sendes af den eksisterende timesløjfe efter `REMINDER_HOUR` og dedupliceres i `reminders_sent`.
- **Autostole** er en hård begrænsning, ikke en præference: et barn, der skal have autostol, placeres aldrig i en bil uden ledig pude.

## F. v1.7.0 – Vi henter hinanden

- **Separat ben:** voksenture har ingen biler, børn eller uger, så de ligger i deres egen tabel (`lifts`) og side i stedet for at presse dem ind i ugeplanen.
- **Tur/retur = to ben** med samme `pair_id`, fordi returen ofte har en anden chauffør og et andet tidspunkt. Et ben kan tages af én chauffør; "nogen nåede det først" afgøres atomisk i databasen (`UPDATE … WHERE driver_id IS NULL`).
- **"Abonnere på at tage en tur"** er tolket som to ting: at *tage* (tilmelde sig som chauffør på) en konkret tur, og at *abonnere* på besked om nye ønsker. Gentagne, faste ture (fx hver torsdag) er ikke bygget; det kan tilføjes, hvis behovet er der.
- **Persondata:** navn og telefonnummer vises kun for aktivitetens medlemmer i appen; mails og kalender indeholder ingen telefonnumre. Antal åbne ønsker pr. bruger er begrænset (30).

## G. v1.8.0

- **Adresser** er den mest følsomme oplysning i appen. Derfor: valgfri, ét fritekstfelt, læsbar for forældre, administratorer og dagens chauffør (afgøres på serveren i `r_week`, ikke i klienten), og aldrig i mails, log, eksport, kalender eller sæsonkopi. Logger kun, *at* en adresse blev ændret.
- **Påmindelse 1 time før** bruger aktivitetens tidspunkter. Uden tidspunkt for dagen sendes der ingen, fordi systemet ikke gætter. En separat tråd tjekker hvert 5. minut; dedupering i `reminders_sent`.
- **Regnskab** er bevidst enkelt: ture × km pr. tur. Det er ikke en refusionsberegning. Administratorer ser alle, andre kun sig selv, så tallene ikke bliver et pres på enkelte familier.
- **Overdragelse** er atomisk (modtager op, afgiver ned i samme transaktion), så en aktivitet aldrig står uden administrator.
