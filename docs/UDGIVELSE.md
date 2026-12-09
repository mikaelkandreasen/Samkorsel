# Tjekliste: gør repoet offentligt på GitHub

Gør dette **før** (eller samtidig med) at repoet gøres offentligt.

## 1. Kontrollér indholdet

Kør først `python -m unittest discover -s tests` og `node --test tests/frontend.test.js`.

- [ ] Ingen `.env`, databaser (`*.db`), backups eller zip-filer i repoet: `git ls-files | grep -E '\.(env|db|zip)$|^\.env'` skal være tom (undtagen `.env.example`).
- [ ] Ingen rigtige navne, telefonnumre, e-mails eller interne adresser: `git grep -nIiE "192\.168\.|10\.0\.|@gmail|@hotmail"` skal være tom.
- [ ] Historikken er også ren: `git log -p | grep -iE "password|secret|api[_-]?key|token"` – gennemgå fundene (testadgangskoder i `tests/` er bevidst falske).
- [ ] Har du tidligere committet en hemmelighed, så **skift den** (SMTP-nøgle osv.) – at slette filen fjerner ikke historikken.

## 2. Indstillinger på GitHub (Settings)
- [ ] **Code security → Secret scanning** og **Push protection**: slå til (gratis for offentlige repos).
- [ ] **Dependabot alerts** og **Dependabot security updates**: slå til (`.github/dependabot.yml` følger allerede med).
- [ ] **Private vulnerability reporting**: slå til (så `SECURITY.md` virker).
- [ ] **Code scanning**: CodeQL kører via `.github/workflows/codeql.yml`.
- [ ] **Branches → beskyt `main`**: kræv pull request og grønne checks (`test`, `docker`, `secrets`).
- [ ] **Actions → General**: sæt "Workflow permissions" til *Read repository contents*, og kræv godkendelse for workflows fra eksterne bidragydere.
- [ ] Slå tofaktor til på din GitHub-konto.
- [ ] Tilføj en beskrivelse og emner (topics), fx `carpool`, `self-hosted`, `docker`.

## 3. Første udgivelse
```bash
git tag v1.0.0
git push origin main --tags
```
Release-workflowet bygger og udgiver `ghcr.io/<ejer>/<repo>:1.0.0` og opretter en GitHub Release. Pakken i GitHub Container Registry er som standard privat –
gør den offentlig under *Packages → Package settings*, hvis andre skal kunne hente imaget.

## 4. Persondata
Repoet indeholder ingen persondata, men en kørende instans gør. Se afsnittet om persondata i `SECURITY.md` og `README.md`.
