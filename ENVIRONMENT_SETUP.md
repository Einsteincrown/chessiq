# Chessiq environment setup

Run these commands from the repository root, the directory containing
`pyproject.toml` and `frontend/`. The nested Git repository root was named
`chessiq` in the original workspace. The original parent workspace's files
are outside the repository.

## Requirements

Python 3.12 or newer (the recorded Windows test pass used 3.13), Node.js 22
or newer, Git, and PostgreSQL 16 and Redis 7. Docker Compose is the simplest
way to provision local services. Chrome is needed only for the optional
browser audit. There are no npm dependencies or frontend build artifacts.
`requirements.lock` pins observed Python package versions as pip constraints.
Platform-only dependencies may resolve separately.

## Create local config and install dependencies

Copy `.env.example` to `.env` without overwriting any existing configuration.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c requirements.lock -e ".[test]"
```

On macOS/Linux, use `cp -n .env.example .env`, `python3 -m venv .venv`
and `.venv/bin/python -m pip install -c requirements.lock -e '.[test]'`.

Configure `AGENT_EXECUTE_TOKEN` with a new random secret shared by FastAPI and
Node. Set `COINGECKO_API_KEY` and match the API tier and base URL to your plan.
Set `AGENT_LLM_API_KEY`, `AGENT_LLM_MODEL`, and the compatible provider URL.
Configure the database and Redis URLs for your environment. `SOLANA_SIGNER_KEY`
is optional and enables devnet submission when set to a funded devnet-only
base58 keypair. Use a private secret store or the ignored local environment file.
Never paste keys into project documentation, source, the browser console or AI chat.

## Run the app

Docker option, from the project root:

```sh
docker compose up --build -d
node --env-file=.env frontend/server.mjs
```

Compose starts PostgreSQL and Redis, runs Alembic, and starts FastAPI on port
8000. Compose uses disposable development database settings. Keep this
deployment local. Node runs separately on loopback.

Native option, after starting PostgreSQL and Redis and creating the database
and role named in `DATABASE_URL`:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In another terminal run `node --env-file=.env frontend/server.mjs`.
Use `.venv/bin/python` on macOS/Linux. Open
[the local workspace](http://127.0.0.1:4173/dashboard) and
[system status](http://127.0.0.1:4173/status).
Check FastAPI on `/health`, `/ready`, and `/docs` at port 8000.
A failing readiness check identifies database/cache reachability. The status
page reports provider credential presence separately from connectivity.

Create a snapshot in Evidence, choose a challenge, and create a competition.
Start research from the Arena. After the final round locks, evaluate the
competition and inspect its rankings, replay and optional devnet commitment.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
node frontend/smoke.test.mjs
.\.venv\Scripts\python.exe tools/check_environment.py
```

`tools/check_providers.py` makes bounded live provider calls and may consume
provider quota. Use it once credentials are configured. For isolated PostgreSQL
testing, initialize a disposable PG16 cluster owned by your user with a
`chessiq_test` role, bound only to `127.0.0.1:55432`. The scripts
`tools/verify_postgres.py` and `tools/verify_competition.py` create fresh fixture
databases there. Never point fixture tools at application data. Stop the fixture
cluster after testing. For browser testing, run FastAPI against a seeded fixture
database and Node against that fixture API with the same temporary token.
Set `CHESSIQ_TEST_ORIGIN` if the fixture proxy differs from port 4177 and
`CHESSIQ_CHROME` if Chrome is installed outside its default Windows path.
Then run `node frontend/verify-browser.mjs`.

## Migration boundaries

Clone the Git repository and recreate the environment from the template.
Git carries source, migrations, original art and tests. Local environment
files, signing keys, database volumes, dependencies and generated screenshots
are excluded. If historical records must move, use a separately authorized
database backup and restore procedure. Transfer only necessary secrets via a
private secret store and issue fresh credentials where practical.
Read [AGENTS.md](AGENTS.md), [project context](PROJECT_CONTEXT.md),
[development status](DEVELOPMENT_STATUS.md), and [frontend architecture](FRONTEND_ARCHITECTURE.md)
before continuing implementation.
