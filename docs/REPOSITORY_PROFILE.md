# Repository Profile

GitHub "About" values for `joaosantossgp/analysis`, verified through the repository
API on 2026-11-16. This is the maintenance reference for profile changes.

## Description

Local-first Windows desktop financial data tool for Brazilian public companies, built with Python, SQLite, pywebview, and Vite.

## Website / Homepage

None. The landing page and its GitHub Pages deploy were removed (#772); the
product is distributed through [GitHub Releases](https://github.com/joaosantossgp/analysis/releases).
The repository setting still holds the retired `https://joaosantossgp.github.io/analysis/`
(404) until the owner clears it with the update command below (#677).
The product runtime is the packaged Windows desktop executable.

## Topics

```text
brazilian-market
cvm
data-pipeline
desktop-app
equity-research
financial-data
python
pywebview
sqlite
vite
windows
```

## Releases

The [latest stable release](https://github.com/joaosantossgp/analysis/releases/latest)
provides the stable asset alias
[Analytics-windows.zip](https://github.com/joaosantossgp/analysis/releases/latest/download/Analytics-windows.zip)
and its checksum, alongside versioned ZIP/checksum assets. Repository access is
required while the repository is private; these are not anonymous public downloads.

The ZIP root contains `Analytics.exe` and `_internal/`. The authoritative layout,
versioning and updater contract is [build-release.md](build-release.md).

## Update commands

Run only for an intended profile update.

```bash
gh repo edit joaosantossgp/analysis \
  --description "Local-first Windows desktop financial data tool for Brazilian public companies, built with Python, SQLite, pywebview, and Vite." \
  --homepage "" \
  --add-topic brazilian-market --add-topic cvm --add-topic data-pipeline \
  --add-topic desktop-app --add-topic equity-research --add-topic financial-data \
  --add-topic python --add-topic pywebview --add-topic sqlite \
  --add-topic vite --add-topic windows
```
