# Plan for videreudvikling (fra review, december 2026)

Princip: behold arkitekturen (Python, SQLite, Docker, vanilla JS). Byg i små, testede trin, og flyt fokus fra at *planlægge* kørsel til at *gennemføre* den sikkert.

## Gjort i 1.5.0 (fase 1 og 2)
| Review-punkt | Status |
|---|---|
| IDOR/rettigheder på alle endpoints | Gjort tidligere; gennemgangstest dækker alle endpoints, nye endpoints er med |
| Containerhærdning, pinnede versioner, portbinding | Gjort (compose, `HOST_BIND`, `CLOUDFLARED_VERSION`) |
| Backup: konsistent, kontrolleret, ekstern, varsling, RPO/RTO | Gjort |
| Dataminimering: arkivering og automatisk sletning | Gjort |
| Lukket kørselsflow (hentet, afleveret, udeblev, uafklaret) | Gjort |
| Aflysning med omfordeling og besked | Gjort |
| Ændringslog og dashboard | Gjort |
| Fairness som tiebreaker i fordelingen | Gjort (simpel: færrest børn kørt hidtil) |
| Testscenarier fra reviewet | Gjort, undtagen genstart midt i en ændring (dækkes af SQLites transaktioner, ikke testet automatisk) |
| PWA-manifest | Gjort (uden offline-lager) |

## Gjort i 1.6.0
Kalender-feed (ICS), mailpåmindelser, autostole, fravær, CSV-eksport, masseinvitation, kopiering til næste sæson og blød frysning med dobbelt bekræftelse og besked til alle medlemmer.

## P2 – stadig åbent
1. **Bekræftelse af kørsler:** gælder kun, hvis andre end chaufføren begynder at oprette biler for dem. I dag opretter chaufføren selv sin bil, så der er intet at bekræfte.
2. **Afhentningssteder:** adresse/mødested pr. barn og pr. kørsel. Adresser er følsomme; kun synlige for chaufføren og administratorer på kørselsdagen.
3. **Påmindelser 1 time før** (i dag kun aftenen før) og CSV-*import*, overdragelse af administratorrolle.
4. **Ægte web push** til frysningsbeskeder: kræver service worker, VAPID (ES256) og et krypteringsbibliotek, som ikke findes i Pythons standardbibliotek. I dag sendes mail og ændringerne vises i appen.

## P3 – senere
- Web push (kræver service worker og VAPID; vær forsigtig med persondata i push-tekster).
- Kørselsøkonomi (km pr. tur/familie/sæson) som valgfrit modul.
- Offline-visning af seneste plan (kun uden børns kontaktoplysninger, og ryddes ved logout).
- Fælles platform med PartyHub/Photobooth/Frame. Børns transportoplysninger skal holdes adskilt med eksplicit adgangskontrol.
- Test af genstart midt i en ændring (kill -9 under skrivning).
