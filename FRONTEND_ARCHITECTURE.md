# Chessiq frontend architecture

Node serves the production frontend files directly. There is no bundler or
transpilation step. Run `node --env-file=.env frontend/server.mjs` from the
repository. The proxy binds to loopback and uses the existing FastAPI application.
It allowlists routes, limits write payloads, enforces same-origin writes, and keeps
the service bearer token server-side. A hosted deployment needs user authentication,
authorization, and a server-side proxy.

| Route | Purpose |
| --- | --- |
| / | Product story and entry into the Arena |
| /dashboard | Dashboard counts and recent competitions |
| /arena | Competition controls, agent activity, debate, correction, replay, evaluation and attestation |
| /challenges | Supported challenge templates and a link into historical evidence |
| /agents | Knight, Bishop and Rook profiles |
| /evidence | Historical charts, snapshot creation, lookup and hash verification |
| /history | Paginated competition history |
| /rankings | Deterministic leaderboard |
| /status | Readiness and credential presence without secret values |

`workspace.js` selects the workspace view from the route. It uses DOM text
nodes for backend data and draws charts from returned observations only.
The creation path is challenge catalog → historical evidence → snapshot →
Arena. The backend generates the private challenge from the persisted
snapshot. Arena polls saved events using the last sequence number. Agent
activity in the browser receives timestamps and event names, with research
metadata kept in the operator API. Replay and evidence use saved records.
The fixture toggle is local to the Arena and hides live write controls.
The landing estimate polls CoinGecko history through FastAPI while its card is
visible. Its price is the latest timestamped observation in the returned window.
The fallback sample is labeled explicitly and starts only on user action.

`style.css` establishes the base. `reference.css` supplies shared gutters,
type, surface, spacing and motion tokens. Marketing and workspace preserve
distinct density. Reduced motion keeps motion-dependent content visible.

Use `node frontend/smoke.test.mjs` to exercise the production server's route
and proxy contract. `node frontend/verify-browser.mjs` audits the browser
against an isolated PostgreSQL-backed fixture deployment on port 4177.
Screenshots from that audit represent fixture records and are ignored by Git.
The four original SVGs under `frontend/assets/` are tracked. Environment setup
and service recovery details are in [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md).
