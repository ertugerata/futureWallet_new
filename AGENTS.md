## Agent skills

### Issue tracker

Issues live as GitHub issues in this repo (`github.com/ertugerata/futureWallet_new`). See `docs/agents/issue-tracker.md`.

### Triage labels

Five canonical triage roles, labels match their names: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout: one `GLOSSARY.md` at the repo root (to be created when terms are actually resolved) and `docs/adr/` for ADRs. See `docs/agents/domain.md`.

### Environment, Docker & Package Management

- **Zero Host Pollution:** Never install system-level packages, global runtimes, or OS dependencies directly onto the host machine. Run the application and services via **Docker / Docker Compose**.
- **Python & `uv`:** Always use `uv` for Python package operations and isolated virtual environments (`./bin/uv pip ...` or `uv ...`). Do not ask for confirmation every time.

### File Size & Modularity

Strictly enforce maximum line limits per file:

- **Backend files (`.py`):** Max **600 lines**.
- **Frontend files (`.ts`, `.tsx`, `.js`, `.jsx`):** Max **1000 lines**.

**Mandatory Modularization:**
- Always check line counts (`wc -l`) on modified or newly created files before completing a task.
- If a file exceeds (or planned changes will push it over) its limit, **split it into cohesive, single-responsibility modules** (e.g., separate services, repositories, or schemas in backend; sub-components, custom hooks, or utilities in frontend) rather than keeping everything in one file.

### Git Commits & Dependency Checks

- **Pre-Commit Hook (`graphify`):** A git `pre-commit` hook is configured in `scripts/git-hooks/pre-commit` to automatically run `graphify` on every commit.
- **No Bypassing:** Never use `git commit --no-verify` to skip dependency checks. If `graphify` reports circular or broken dependencies, resolve them before committing.
- **Hook Activation:** In a fresh clone, ensure the hook is active via `git config core.hooksPath scripts/git-hooks`.