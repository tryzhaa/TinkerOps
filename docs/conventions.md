# Conventions

Last updated: 2026-10-04 · Tags: **[Decided]** **[Open]** **[To verify]**

## Summary (plain language)

All code follows language defaults: Python uses snake_case, TypeScript uses camelCase. Tests live in a separate `tests/` folder organized by type (unit, integration). Shared code lives in `packages/common/`. Linting (Black, Prettier, ESLint) is strict and blocks merges on CI. Environment secrets use `.env.example` templates (committed) and `.env.local` (gitignored). Errors go to Sentry in production, stderr in local development. A `CONTRIBUTING.md` will explain local setup once there is scaffolding to set up.

## Naming [Decided]

- **Python backend (`apps/api`, `apps/helper`):** snake_case for variables, functions, files, classes.
- **TypeScript frontend (`apps/web`):** camelCase for variables, functions. kebab-case for filenames (e.g., `approval-inbox.tsx`).
- **Database:** snake_case for table and column names (e.g., `event_brief_history`, `brief_version`).
- **Environment variables:** SCREAMING_SNAKE_CASE (e.g., `SUPABASE_URL`, `AI_API_KEY`).
- **Monorepo folders and packages:** kebab-case (e.g., `packages/common`, `apps/web`, `evals/promptfoo`).

Rationale: each language has community conventions; follow them to keep code familiar to developers in that language.

## Code organization [Decided]

### Monorepo layout
```
tinkerops/
├── apps/
│   ├── web/              (Next.js frontend)
│   │   ├── src/
│   │   ├── public/
│   │   ├── package.json
│   │   └── tsconfig.json
│   ├── api/              (FastAPI backend)
│   │   ├── src/
│   │   │   ├── main.py
│   │   │   ├── models/
│   │   │   ├── routes/
│   │   │   ├── agents/
│   │   │   ├── prompts/  (prompt files with id/version)
│   │   │   └── ai/       (model adapter)
│   │   ├── tests/
│   │   ├── requirements.txt
│   │   └── pyproject.toml
│   └── helper/           (Python helper)
│       ├── src/
│       ├── tests/
│       └── pyproject.toml
├── packages/
│   └── common/           (shared utilities)
│       ├── python/       (shared Python code, imported by api and helper)
│       ├── typescript/   (shared TS types, imported by web)
│       └── README.md
├── evals/
│   └── promptfoo/        (golden test set)
│       ├── test-cases.json
│       └── config.yaml
├── docs/                 (design specs, local-only)
├── CLAUDE.md             (Claude Code guide, local-only)
├── CONTRIBUTING.md       (setup and development)
├── .gitignore
├── .env.example
├── .pre-commit-config.yaml
└── package.json / pyproject.toml (monorepo root)
```

### Tests [Decided]
Tests live in a separate `tests/` folder per app, organized by type:
- `apps/api/tests/unit/` — unit tests (pytest, fast, no DB).
- `apps/api/tests/integration/` — integration tests (pytest, real DB, slower).
- `apps/web/tests/unit/` — component and utility tests (vitest).
- `apps/helper/tests/` — helper tests (pytest).
- `evals/promptfoo/` — golden test set (promptfoo, runs in CI).

File naming: test files are `test_*.py` (Python) or `*.test.ts` (TypeScript), mirroring the source file they test (e.g., `src/agents/command_box.py` → `tests/unit/agents/test_command_box.py`).

### Shared code [Decided]
`packages/common/` holds code shared across apps:
- **Python:** shared utilities (date resolution, validation, constants). Imported as `from common.utils import resolve_date`.
- **TypeScript:** shared types and constants. Imported as `import type { Brief } from '@common/types'`.

Each app can import from `packages/common` but **not** directly from other apps. If helper needs something from the API, it goes in `packages/common`.

## Code style [Decided]

### Python (backend, helper)
- **Formatter:** Black (line length 100).
- **Linter:** Pylint or Ruff (strict mode).
- **Type hints:** Required for all function signatures.
- **Docstrings:** Google-style, one-liners for simple functions, multi-line for complex logic.
- **Imports:** Organized by standard library, third-party, local. Run isort to auto-format.
- **Pre-commit hook:** Runs Black, isort, Pylint on staged files.

### TypeScript/JavaScript (frontend)
- **Formatter:** Prettier (80-char line length, single quotes).
- **Linter:** ESLint with recommended config + React plugin.
- **Type annotations:** Required; no `any` without a comment explaining why.
- **Imports:** Absolute imports from `@/` prefix (e.g., `import Button from '@/components/Button'`).
- **React:** Functional components with hooks. Prop types via TypeScript interfaces, not PropTypes.
- **Pre-commit hook:** Runs Prettier, ESLint on staged files.

### General
- **Line length:** 100 chars (Python), 80 chars (TypeScript/CSS).
- **Indentation:** 4 spaces (Python), 2 spaces (TypeScript/YAML).
- **Comments:** Code explains *what*, comments explain *why*. Only add a comment if the reasoning is non-obvious.
- **Unused code:** Delete it. Don't leave `// TODO` comments or dead code.

## Linting and CI [Decided]
- **Local:** Pre-commit hooks run on staged files before every commit. Blocks on lint failures.
- **CI:** GitHub Actions runs full linter suite on every PR. Blocks merge on failure.
- **Strictness:** Errors, not warnings. No waivers or `# noqa` unless approved in code review.
- **Coverage targets:** 70% overall, 80% for critical paths (state machine, agents, approval gates). Monitor in CI.

## Environment and secrets [Decided]
- **.env.example:** Committed template with placeholders. Example:
  ```
  SUPABASE_URL=https://YOUR_PROJECT.supabase.co
  SUPABASE_KEY=eyJhbGc...
  AI_API_KEY=sk-...
  SENTRY_DSN=https://...
  ```
- **.env.local:** Gitignored, created by each developer locally. Never committed.
- **In code:** Never hardcode API keys, database URLs, or other secrets. Always read from environment variables.
- **GitHub secrets:** Production secrets stored as GitHub Actions secrets, not in repo or `.env` files.

## Logging and errors [Decided]
- **Production:** All errors go to Sentry (free plan). Include context: event_id, user_id (anonymized), stack trace.
- **Local development:** Errors log to stderr (or FastAPI console). No Sentry locally; set `SENTRY_DSN=""` in `.env.local`.
- **Format:** Structured logs where possible (JSON for critical events). Include timestamp, severity level, message, context.
- **Secrets:** Never log personal data (student emails, OTPs, API keys, session tokens). Strip them before logging.

## Versioning [Decided]
- **Prompts:** Tracked in front-matter. Example:
  ```
  ---
  id: command_box_v1
  version: 2
  ---
  ```
  Changing a prompt increments `version`. Used to link eval scenarios and approvals to exact prompts.
- **Git commits:** Semantic commits (feat:, fix:, docs:, refactor:, test:). No attribution lines; user handles attribution via git config.
- **Releases:** Semantic versioning (MAJOR.MINOR.PATCH). Tag on main after merge. No release notes yet (month one is pre-1.0).

## Contributing guide [Decided, not yet written]
A `CONTRIBUTING.md` file **will be added at the repo root once the first scaffolding lands**, not before. Writing it earlier would mean documenting commands that cannot be run, and an unverified command is worse than a missing one.

When written, it covers:
- Setup (clone, install dependencies, environment variables from `.env.example`).
- Running locally (dev servers, helper polling, database reset).
- Running tests (unit, integration, RLS suite, golden set) — see `testing-strategy.md`.
- Making a PR (branch naming, commit messages, code review).
- Deploying and rolling back — see `deployment-ops.md`. Note there is **no staging environment**; production is the only environment and rehearsal happens via dry-run events.
- Security guidelines: no secrets in code, no student data in tests or fixtures — see `security-privacy.md`.

This file links to CLAUDE.md for architecture and conventions rather than restating them.

**Until it exists:** `deployment-ops.md` holds the helper install steps and `testing-strategy.md` holds the test commands.

## Naming and repo identity [Open]
- **Product name:** **TinkerOps** [Decided 2026-10-05]. The repo is renamed to match (`tinkerops`); the GitHub-side rename is the lead's action, after which the local remote URL is updated.
