# Toado

Place search, validation, enrichment and site facts for Vietnam, built for AI agents. 1.77 million places from Overture Maps, plus terrain,
water, land and power data from open sources.

- [Product plan, spec and definition of done](docs/SPEC.md)
- [Release report: evidence for each item](docs/RELEASE.md)
- [Runbook: data refresh, deploy, rollback, backup](docs/RUNBOOK.md)

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pipeline.refresh
.venv/bin/uvicorn app.main:app --port 8080
```

Open http://localhost:8080. The full build takes about 12 minutes.

## Test

```bash
.venv/bin/python -m pytest -q tests          # needs the sample data, see below
.venv/bin/python -m evals.intents            # does it understand queries?
.venv/bin/python -m evals.accuracy           # does it find and match the right record?
.venv/bin/python -m evals.site               # do site facts agree with well-known geography?
```

`data/sample.db` is a 2% build: `python -m pipeline.build --new NEW --old OLD --sample 0.02 --out data/sample.db`.
The sample site layers: `python -m pipeline.site --release NEW --bbox 106.4,10.5,107,11 --out data/sample-site`.

## Layout

| Path | What |
|---|---|
| `pipeline/` | Overture extract, dataset build, monthly refresh |
| `app/text.py`, `app/lexicon.py` | Vietnamese folding and the words people use for categories |
| `app/engine.py` | Query understanding, ranking, matching, status |
| `app/site.py` | Physical facts at a point |
| `app/accounts.py` | Keys, credits, purchases, rate limits, bulk jobs |
| `app/billing.py` | Credit packs and payment provider webhooks |
| `app/verify.py` | Live website checks |
| `app/admin.py` | Owner's command-line tool |
| `docs/DECISIONS.md` | Architectural decisions and who made them |
| `app/main.py` | HTTP API, MCP, website |
| `evals/` | Accuracy, load and smoke checks |

## Data licence

Places: Overture Maps Foundation contributors (CDLA-Permissive-2.0, Apache-2.0 and CC0 depending on the source; each record lists
its sources). Boundaries: © OpenStreetMap contributors and others under ODbL, via Overture. Water, land use and power features: © OpenStreetMap contributors, ODbL. Elevation: © DLR e.V. 2010–2014 and © Airbus Defence and
Space GmbH 2014–2018, provided under COPERNICUS by the European Union and ESA, all rights reserved. Land cover: © ESA WorldCover 2021,
contains modified Copernicus Sentinel data, CC BY 4.0. Review ODbL share-alike duties
with a lawyer before selling exports that contain ward, province or site fields.
