# Developing Avow

This is how the core team (and anyone else) builds, tests and ships Avow.

## Layout

| Folder | What it is |
|---|---|
| `spec/` | The protocol spec (Markdown). Changes follow GOVERNANCE.md. |
| `packages/sdk` | TypeScript SDK, published as `@avowprotocol/sdk` |
| `packages/cli` | `@avowprotocol/cli` |
| `packages/mcp` | `@avowprotocol/mcp` (MCP server) |
| `packages/python` | Python SDK, published as `avowprotocol` on PyPI |
| `apps/registry` | Registry + verify API (Fastify + Postgres) |
| `apps/website` | avowprotocol.dev (static site built by a Node script) |
| `conformance/` | Test vectors every SDK must pass |

## Run it on your machine

Needs Node 20+, Python 3.9+ for the Python package, and Postgres 15+ only if you want data to
survive restarts. Works on macOS, Linux and Windows.

Two terminals: the registry API on port 8787 and the website on port 4321. `VERIFY_URL` makes
verify links point at the local website; `AVOW_API_BASE` tells the website where the API is.

macOS / Linux:

```bash
npm ci
npm run build -w @avowprotocol/sdk && npm run build -w @avowprotocol/registry

# terminal 1: registry (in-memory store, fresh key each start)
PORT=8787 VERIFY_URL=http://localhost:4321 node apps/registry/dist/main.js
# with Postgres: add DATABASE_URL=postgres://localhost/avow_dev

# terminal 2: website with live reload, then open http://localhost:4321/v/
AVOW_API_BASE=http://localhost:8787 npm run dev -w @avowprotocol/website
```

Windows (PowerShell):

```powershell
npm ci
npm run build -w @avowprotocol/sdk; npm run build -w @avowprotocol/registry

# terminal 1: registry
$env:PORT = "8787"; $env:VERIFY_URL = "http://localhost:4321"
node apps/registry/dist/main.js

# terminal 2: website, then open http://localhost:4321/v/
$env:AVOW_API_BASE = "http://localhost:8787"
npm run dev -w @avowprotocol/website
```

Try code `000000` (the permanent demo) on the local verify page.

Tests (same on every OS):

```bash
npm test -w @avowprotocol/sdk
npm test -w @avowprotocol/registry
npm test -w @avowprotocol/cli
npm test -w @avowprotocol/mcp
npm run check -w @avowprotocol/website
cd packages/python
python -m venv .venv
# macOS / Linux: source .venv/bin/activate     Windows: .venv\Scripts\Activate.ps1
pip install -e ".[test]"
python -m pytest
```

Windows notes: the repo forces Unix line endings (`.gitattributes`), so clone it fresh after
pulling this change if you cloned before. The CLI test that checks the private key file is
mode 600 is skipped on Windows, which has no Unix file modes.

## Branches and pull requests

| Branch | Goes to | Who merges |
|---|---|---|
| `feature/<task-code>-short-name` | nowhere (your work) | you |
| `staging` | **staging**, automatically on every merge | reviewer, after checks pass |
| `main` | **production** (avowprotocol.dev), released by hand | project owner only |

1. Branch from `staging`: `git checkout staging && git pull && git checkout -b feature/AVOW-123-enrolment-api`
2. Commit with sign-off (`git commit -s`) and the task code in the message.
3. Open a pull request **into `staging`**. The checks (secret scan, build, tests) must be green.
4. One other team member reviews. Security-related changes (keys, auth, Voice Passkey, rate limits) need a second reviewer.
5. After the merge, GitHub Actions deploys staging within a few minutes: **https://avow-staging.161-97-111-56.sslip.io**. Check your change there, then move the task to QA with the staging link.

Never push straight to `staging` or `main`.

## Staging

- Own database, own signing key, own admin key: nothing is shared with production.
- Never indexed by search engines. Data on staging may be wiped at any time.
- Use only test data. Never real customer voices, numbers or keys.
- If a deploy is unhealthy it switches back to the previous release by itself; the Actions log shows why.

## Rules

- No secrets in the repo, ever (keys, tokens, `.env`). The secret scan fails the build.
- Never store raw voice audio. Voiceprints are encrypted per customer.
- Voice alone never approves money: payments always need a one-time code as well.
- New behaviour needs tests. Spec changes need an Avow Proposal (`spec/proposals/`).
