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

## P2 – næste fase
1. **Kalender-feed (ICS)** pr. bruger med hemmeligt token: mine kørsler og mine børns kørsel. Token kan nulstilles. Kræver tabel `calendar_tokens` og endpoint `GET /cal/{token}.ics`.
2. **Påmindelser på mail** dagen før og kl. 1 time før. Kræver en planlagt baggrundsopgave og brugerindstilling pr. kategori; kritiske beskeder (aflysning, udeblevet barn) kan ikke slås fra.
3. **Bekræftelse af kørsler:** biler oprettet af andre end chaufføren (fx administrator) skal accepteres af chaufføren.
4. **Afhentningssteder:** adresse/mødested pr. barn og pr. kørsel. Adresser er følsomme; kun synlige for chaufføren og administratorer på kørselsdagen.
5. **Autostole/selepuder:** krav pr. barn og udstyr pr. bil, og matchning i fordelingen (hård begrænsning).
6. **Fravær** som egen funktion pr. barn og uge (i dag: fjern behov for den uge).
7. **Administrative værktøjer:** kopiér aktivitet til næste sæson, CSV-import/-eksport, masseinvitation, overdragelse af administratorrolle.

## P3 – senere
- Web push (kræver service worker og VAPID; vær forsigtig med persondata i push-tekster).
- Kørselsøkonomi (km pr. tur/familie/sæson) som valgfrit modul.
- Offline-visning af seneste plan (kun uden børns kontaktoplysninger, og ryddes ved logout).
- Fælles platform med PartyHub/Photobooth/Frame. Børns transportoplysninger skal holdes adskilt med eksplicit adgangskontrol.
- Test af genstart midt i en ændring (kill -9 under skrivning).
