# Bidrag

Tak fordi du vil hjælpe! Små, fokuserede ændringer er nemmest at gennemgå.

## Kom i gang

```bash
python3 app/server.py          # kræver Python 3.12+, ingen afhængigheder
# eller
docker compose -f docker-compose.build.yml up --build
```

Sæt miljøvariabler som i `.env.example` (mindst `ADMIN_EMAIL`, og `DATA_DIR=./data` ved kørsel uden Docker).

## Før du åbner en pull request

```bash
python3 -m unittest discover -s tests -v     # tests
pip install ruff && ruff check .             # lint
node --check app/static/app.js               # syntakstjek af frontend
```

Valgfrit: `pip install pre-commit && pre-commit install` kører lint og hemmelighedsscan ved hver commit.

## Retningslinjer

- Ingen hemmeligheder, rigtige navne, telefonnumre eller e-mails i kode, tests eller eksempler. Brug `example.com` og opdigtede værdier.
- Hold afhængighederne på nul – brug Pythons standardbibliotek, medmindre der er en rigtig god grund.
- Nye funktioner får tests. Rettigheder (hvem kan se/ændre hvad) skal altid have en test.
- Opdater `CHANGELOG.md` under `[Unreleased]`.
- Commit-beskeder: kort overskrift i nutid, evt. forklaring på hvorfor.

## Versionering og udgivelse

Versionsnummeret står i `app/VERSION` ([SemVer](https://semver.org/lang/da/)): `MAJOR` ved brud på eksisterende opsætning/data,
`MINOR` ved nye funktioner, `PATCH` ved fejlrettelser.

1. Flyt indholdet fra `[Unreleased]` i `CHANGELOG.md` til en ny `## [x.y.z] - ÅÅÅÅ-MM-DD`.
2. Opdatér `app/VERSION`.
3. Commit, og tag: `git tag vX.Y.Z && git push --tags`.
4. GitHub Actions kontrollerer, at tag og `VERSION` stemmer, kører tests, bygger og udgiver Docker-imaget til GitHub Container Registry
   (`ghcr.io/<ejer>/<repo>:X.Y.Z`, `X.Y` og `latest`) og opretter en GitHub Release med noterne fra changelog.
