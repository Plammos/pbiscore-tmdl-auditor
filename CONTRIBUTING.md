# Contributing to PBI Score

## Branch Convention

All branches start from an up-to-date `main`:

| Prefix | Usage |
|---|---|
| `feat/` | New feature |
| `fix/` | Bug fix |
| `perf/` | Performance optimization |
| `docs/` | Documentation |
| `chore/` | Maintenance, refactor, CI/CD |

**Format:** `prefix/short-kebab-description`
**Examples:** `feat/stripe-checkout`, `fix/csrf-validation`, `chore/ci-coverage`

## Workflow

1. **Create branch** from `main`: `git checkout -b feat/my-feature main`
2. **Develop** with small, focused commits
3. **Push** and open a PR against `main`
4. **CI runs** automatically: tests, lint, security scan, coverage
5. **Squash merge** into `main` (default)
6. **Branch auto-deletes** after merge

## Commit Messages

Follow conventional commits: `type(scope): description`

Examples:
- `feat(auth): add OAuth login`
- `fix(parser): handle empty TMDL files`
- `perf(landing): lazy load hero images`
- `chore(ci): add Bandit security scan`

## CI Pipeline

Every PR runs 4 parallel checks:

| Check | Tool | What it does |
|---|---|---|
| **test** | pytest | Runs test suite |
| **lint** | Ruff | Code style and errors |
| **security** | Bandit | Vulnerability scan (medium+ severity) |
| **coverage** | pytest-cov | Coverage report (no blocking threshold) |

All 4 must pass before merge.

## Local Development

```bash
make install    # Install dependencies
make test       # Run tests
make lint       # Run linter
make run        # Start dev server (port 8001)
```
