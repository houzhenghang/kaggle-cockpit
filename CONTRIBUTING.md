# Contributing to Kaggle Cockpit

Thank you for your interest in improving **Kaggle Cockpit**!

## Prerequisites

- **Python 3.12+** and [`uv`](https://docs.astral.sh/uv/getting-started/installation/)
- **Node.js 22+** and [`pnpm`](https://pnpm.io/) (only needed when modifying `ui/`)

## Local Development Workflow

### 1. Run Python MCP Server tests

```bash
cd server
uv sync --extra dev
uv run pytest -v
```

### 2. Rebuild the single-file MCP App UI bundle

Whenever you edit files under `ui/src/`, rebuild `ui/dist/dashboard.html` so users without Node.js stay up to date:

```bash
cd ui
pnpm install --frozen-lockfile
pnpm build
```

## Pull Request Checklist

- [ ] `cd server && uv run pytest -v` passes.
- [ ] If you modified `ui/src/`, `ui/dist/dashboard.html` has been rebuilt with `pnpm build` and committed.
- [ ] No credentials (`~/.kaggle/*`, `access_token`, `kaggle.json`, `.env`) or personal leaderboard CSVs are included in the diff.
- [ ] Any new MCP tool is documented in `README.md` and `skills/kaggle-cockpit/SKILL.md`.

## License

By contributing to Kaggle Cockpit, you agree that your contributions will be licensed under the [MIT License](LICENSE).
