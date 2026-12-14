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

## Gjort i 1.8.0
Adresse pr. barn, påmindelse 1 time før, CSV-import af børn, overdragelse af administratorrolle og kørselsregnskab.

## Besluttet
- Faste, gentagne voksenture: **nej**, enkeltture er nok.
- Web push: **vent** og se først, om mail fungerer i praksis (krav: service worker, VAPID og en krypteringspakke).

## Stadig åbent
- Bekræftelse af kørsler (kun relevant, hvis andre end chaufføren begynder at oprette biler for dem).
- Hvad der sker, når tre-fire aktiviteter bruges samtidigt i produktion: følg backup-status og mailfejl i den første måned.

## P3 – senere
- Web push (kræver service worker og VAPID; vær forsigtig med persondata i push-tekster).
- Kørselsøkonomi (km pr. tur/familie/sæson) som valgfrit modul.
- Offline-visning af seneste plan (kun uden børns kontaktoplysninger, og ryddes ved logout).
- Fælles platform med PartyHub/Photobooth/Frame. Børns transportoplysninger skal holdes adskilt med eksplicit adgangskontrol.
- Test af genstart midt i en ændring (kill -9 under skrivning).
