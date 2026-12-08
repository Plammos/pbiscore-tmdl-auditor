# PBIScore TMDL Auditor

PBIScore audits Power BI semantic models stored as TMDL. It parses the model definition, checks naming, DAX, relationships and governance, and produces a weighted score (overall grade A-F) and a standalone HTML report with the violations found.

This is a snapshot published for portfolio purposes. See [License](#license).

## What it checks

| Category | Examples |
|---|---|
| Naming | Column prefixes by data type (`cd_`, `nm_`, `dt_`, `vl_`, `fl_`, ...), suggested prefix per column, exempt tables (auto-date, what-if) |
| DAX quality | Division without `DIVIDE`, hardcoded years and constants, `IFERROR`/`ISERROR`, obsolete or test-named measures, alias measures, duplicate measures, excessive comments, nested `IF` chains |
| DAX performance | `FILTER` over a whole table, unnecessary iterators (`SUMX(T, T[c])`), nested iterators, iterators repeated across `SWITCH`/`IF` branches |
| Relationships | Bidirectional filters, inactive relationships never used with `USERELATIONSHIP`, isolated tables, many-to-many |
| Governance | Missing measure descriptions and display folders, RLS presence, model metadata |

Rule IDs (`E-`, `D-`, `W-`, `G-`) live in `pbi-score/app/engine/rules/`. Scores are computed per category and combined with fixed weights in `pbi-score/app/engine/audit.py`. Results can also be exported as SARIF and used as a quality gate (`quality_gate.py`).

## Architecture

```
TMDL files -> parser.py -> extractor.py -> rules (naming, dax, relationships) -> audit.py (score) -> reporter/html.py
```

- Backend: FastAPI (Python), Jinja2 templates, vanilla JS/CSS.
- Data and auth: Supabase (Postgres, Auth, row-level security); schema in `supabase/migrations/`.
- Billing: Stripe subscriptions, with webhook handling.
- Hosting: Vercel serverless Python (`vercel.json`, `pbi-score/index.py`).
- Public API: `/api/v1/audit` with API-key auth, plus integrations for GitHub Actions, GitLab CI and Azure DevOps in `integrations/`.

The audit engine has no external dependencies; Supabase and Stripe are only needed for the web app (accounts, plans, API keys).

## Run the engine locally

Python 3.11 or newer.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r pbi-score/requirements.txt pytest
cd pbi-score
python - <<'PY'
from app.engine.audit import run_audit
from app.reporter.html import render_report

result = run_audit("../tests/fixtures/sample_model/definition")
print(result.score)
open("report.html", "w", encoding="utf-8").write(render_report(result))
PY
```

The sample model is synthetic (a fictional sales model with `Sales`, `Product`, `Customer` and `Date` tables). It includes well-written measures and deliberately bad ones so that the rules have something to flag.

To run the web app, copy `.env.example` to `pbi-score/.env`, fill in your own Supabase and Stripe values, and run `uvicorn app.main:app --reload --port 8001` from `pbi-score/`. Without those values the app starts in a degraded dev mode.

## Tests

```bash
pytest pbi-score/tests -q
```

The suite needs no external services (Supabase and Stripe calls are mocked). Last run: 507 passed, 1 skipped, 2 xfailed. `pbi-score/tests/test_sample_model.py` audits the synthetic fixture end to end.

## Repository layout

```
pbi-score/
  app/
    api/         HTTP routes (audit, v1 API, payments, webhooks, settings, forum)
    auth/        Supabase auth, API-key auth
    core/        CSRF, database, Stripe/Supabase clients, file handling
    engine/      parser, extractor, rules/, audit scoring, SARIF, quality gate
    reporter/    HTML report renderer and template
  templates/     Jinja2 pages
  static/        CSS, JS, locales, images
  tests/         pytest suite
supabase/migrations/   SQL schema and RLS policies
integrations/          GitHub Action, GitLab CI, Azure DevOps extension
tests/fixtures/sample_model/   Synthetic TMDL model
```

## License

Copyright (c) 2026 Giuliano Gobbi. All rights reserved. This source code is published for portfolio and evaluation purposes only. No permission is granted to use, copy, modify or distribute it without written permission. See [LICENSE](LICENSE).
