# Changelog

All notable changes to PBIScore will be documented in this file.

Format based on [Keep a Changelog](https://keepachangelog.com/),
versioning follows [Semantic Versioning](https://semver.org/).

## [3.0.0] - 2026-03-01

### Added
- Supabase Auth integration (replaces local JWT/bcrypt)
- Stripe payment integration with subscription billing
- Pricing page with plan comparison
- Supabase Python client with graceful env var handling
- Initial SQL migration for Supabase database schema
- `.env.example` with all required environment variables
- Pre-commit hooks (ruff, merge-conflict, private-key, large-file detection)
- GitHub Actions CI (test + lint on push/PR)
- CHANGELOG.md

### Changed
- Auth dependencies now validate Supabase JWT tokens
- Auth router proxies to Supabase (login, register, password reset)
- `audit_profile` model uses Supabase UID as user reference
- Frontend templates and JS updated for Supabase auth flow
- `.gitignore` expanded (local DB, Stripe CLI binary, agent tooling)
- Requirements updated (added supabase/httpx, removed python-jose/passlib/bcrypt)

### Removed
- Local user model and token blacklist
- Custom CSRF module (Supabase handles this)
- `security.py` utilities (password hashing, JWT creation)
- `auth/service.py` (replaced by Supabase Auth SDK)
- Redundant agent skill reference docs (frontend-design trimmed)

## [2.0.0] - 2026-02-27

### Added
- Comprehensive SaaS test suite (264 tests)
- CSRF validation on JSON API endpoints
- Rate limiting with slowapi
- Audit profile CRUD (user-customizable rule configs)

### Changed
- Default port changed to 8001
- Dependencies pinned for security

## [1.0.0] - 2026-02-25

### Added
- Multi-dimension audit engine (Naming, DAX, Relationships, Governance)
- TMDL parser (state-machine for tab-indented Power BI format)
- 14 Portuguese semantic prefix rules (E-001)
- DAX quality rules (DIVIDE safety, hardcoded values, obsolete functions)
- Relationship anti-pattern detection (M:M, bidirectional, fact-to-fact)
- Interactive HTML reports with Mermaid diagrams and DAX syntax highlighting
- FastAPI + Uvicorn server with Jinja2 templates
- JWT + bcrypt authentication system
- SQLAlchemy 2.0 + SQLite database
