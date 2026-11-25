# Avenfold Architecture

## Product boundary

Avenfold is **local-first**. Files never leave the user's computer. The desktop app runs a loopback-only (127.0.0.1) API plus a React frontend. There is no telemetry.

```
React frontend (Vite build, static)  <--->  Python loopback API (organizer/web.py)
                                                  |
                                  scanner / planner / executor
                                                  |
                                        local filesystem only
```

## Trust model

- **Scanner** — reads names, sizes, extensions. Never moves anything.
- **Extractor** — reads content excerpts of supported types; sensitive files are never opened.
- **Dedupe** — SHA-256 exact-match only. Zero-byte files excluded.
- **Classifier** — deterministic rules first; LLM is advisory and must be corroborated by independent evidence.
- **Reviewer** — sensitive, unknown, and directory rows can never be auto-approved; force-approval needs an explicit confirmation.
- **Executor** — moves (never copies by default), no overwrite, collision suffixes, full JSONL manifest, undo support.

## AI providers

| Provider | What is sent | When |
|---|---|---|
| Ollama (local) | filename, parent path, extension, short excerpt | default; everything stays on-device |
| OpenAI-compatible API | **filename + extension only** | only after explicit per-scan consent; HTTPS enforced |

API keys are held **in memory only** for the session — never written to disk, plan files, logs or the repo.

## Authentication (local)

- scrypt password hashing, random salt, stored in `%LOCALAPPDATA%\Avenfold\settings.json` (or `$AVENFOLD_DATA_DIR`).
- HttpOnly SameSite=Strict session cookie + CSRF token required on every mutating request.
- Rate limiting on login attempts.
- Loopback-only binding; the API is unreachable from the network.

## Future: hosted subscription edition (design only — not built)

```
React control plane (hosted)  <--HTTPS/mTLS-->  authenticated desktop connector
        |                                              |
 accounts, billing, reports,              local worker (this codebase)
 agent orchestration, audit log           executes approved jobs locally
```

Principles for the hosted edition:
1. The cloud **never** receives file contents or paths unless the user explicitly opts in per scan — the control plane stores metadata, job state and reports, not documents.
2. Multi-tenant isolation per workspace; row-level tenant keys.
3. Entitlements: files/scan, AI tokens, agents, seats, retention.
4. Billing activates only after account security, metering, deletion/export and support flows are tested.
5. Data-retention and deletion policy published before launch.

## Repository layout

```
organizer/        core engine: scanner, planner, executor, llm, web API, security
frontend/         React + Vite app (fa/en/ar/fr, RTL/LTR)
tests/            unittest suite
docs/             architecture, security policy
launcher.py       exe entry point (windowed, error log beside exe)
```
