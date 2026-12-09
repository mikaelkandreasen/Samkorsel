# Samkørsel

Lille selvhostet ugeplan til samkørsel (til fodbold/skole). Erstatter et fælles Excel-ark:
pr. ugedag kan forældre melde "kan aflevere" / "kan hente", oprette en bil med ledige pladser
og sætte børn med. Appen sørger for, at en bil ikke bliver overfyldt, og at et barn kun sidder
i én bil pr. dag og retning.

## Kør

    docker compose up -d --build

Åbn http://<server>:8085 . Data ligger i volumen `samkorsel-data` (SQLite).

## Brug

1. Tilføj børnene under **Børn** (flere ad gangen med komma).
2. Vælg "Jeg er" øverst (huskes i browseren).
3. Under hver dag/retning: **+ Jeg kan køre** opretter en bil; **Kør med** sætter et barn i en bil.
4. Linket indeholder ugen (`#2026-W50`), så du kan dele en bestemt uge.

Ingen login: den er tænkt til lokalt netværk eller bag en reverse proxy med adgangskontrol.

## Teknik

Kun Python-standardbibliotek + SQLite, ingen afhængigheder. Backup: kopiér `/data/samkorsel.db`.
