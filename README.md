# Chessiq Backend

Think. Compete. Verify.

Chessiq is an evidence-backed historical cryptocurrency research arena. It combines a FastAPI backend with a native Node-served frontend for evidence exploration, agent competitions, debate, scoring, replay, and Solana devnet commitments. See [environment setup](ENVIRONMENT_SETUP.md) to run both services and [development status](DEVELOPMENT_STATUS.md) for verification and remaining blockers.

## Layout

`app/` contains market and evidence APIs, challenge generation, agents, arena orchestration, evaluation, and Solana integration. `frontend/` contains the landing page, Arena, workspace, proxy, motion styles and original SVGs. `migrations/` contains revisions through 0005. `tests/` has offline and SQLite API checks. `tools/` contains sanitized probes and isolated PostgreSQL fixture runners. `requirements.lock` records tested dependency pins.

## Requirements and local run

Python 3.12+, Docker Desktop with Compose, and a CoinGecko API key. Copy `.env.example` to `.env`, set `COINGECKO_API_KEY`, then run:

```powershell
docker compose up --build
```

The API is at http://localhost:8000. Swagger UI is at `/docs`, ReDoc at `/redoc`, liveness at `/health`, readiness at `/ready`. Compose runs the Alembic migration before starting the API. Local development without containers: `python -m venv .venv`, `.venv\Scripts\Activate.ps1`, `pip install -e ".[test]"`, start PostgreSQL and Redis, run `alembic upgrade head`, then `uvicorn app.main:app --reload`.

Run unit tests with `pytest`. They use mocked CoinGecko responses; they are not live market data tests. No live API test has been run by default.

## Environment

`DATABASE_URL` is an async SQLAlchemy URL; `REDIS_URL` configures cache and readiness. `COINGECKO_API_KEY` is a secret. Demo keys use `x-cg-demo-api-key`; paid plans use `x-cg-pro-api-key`. `COINGECKO_API_BASE_URL` supports regional or Pro URLs. `COINGECKO_API_TIER` is `demo`, `basic`, `paid`, or `enterprise`. `MAX_HISTORY_DAYS` is additionally capped to published plan ceilings (Demo 365 days, Basic 730 days); paid tiers use the configured value, defaulting to 3650. `COINGECKO_TIMEOUT_SECONDS`, `COINGECKO_MAX_RETRIES`, `COINGECKO_CACHE_TTL_SECONDS`, `API_V1_PREFIX`, `APP_NAME`, `ENVIRONMENT`, and `LOG_LEVEL` tune the service. Docker Compose overrides database and Redis hostnames to their service names; local development uses localhost URLs.

## API

All market and evidence endpoints are under `/api/v1`; OpenAPI documents response schemas and validation.

* `GET /health`: liveness; does not depend on backing services.
* `GET /ready`: 200 only when PostgreSQL and Redis answer, otherwise 503 with per-service state.
* `GET /api/v1/market/coins?vs_currency=usd&per_page=100&page=1&category=...`: current market listing; `per_page` is 1–250.
* `GET /api/v1/market/coins/{coin_id}`: CoinGecko coin metadata with market data.
* `GET /api/v1/market/coins/{coin_id}/history?from_date=2024-01-01T00:00:00Z&to_date=2024-02-01T00:00:00Z&vs_currency=usd`: historical prices, market cap, and volume; timestamps must be timezone-aware, range must end in the past and meet configured plan limit.
* `POST /api/v1/evidence/snapshots`: JSON `{ "coin_id": "bitcoin", "vs_currency": "usd", "from_date": "2024-01-01T00:00:00Z", "to_date": "2024-02-01T00:00:00Z" }`; fetches and persists upstream raw response, normalized series, provenance, retrieval time, schema version, and SHA-256.
* `GET /api/v1/evidence/snapshots/{snapshot_id}` returns the stored evidence.
* `GET /api/v1/evidence/snapshots/{snapshot_id}/verify` recomputes its integrity hash and reports both hashes.

CoinGecko errors return a stable `detail` and `upstream` field: 422 invalid request, 404 missing series/snapshot, 503 missing credentials or exhausted rate limit, 502 upstream/malformed response, 504 timeout, 500 unexpected internal error. Transient upstream errors and timeouts retry with bounded exponential backoff. Cache outages are logged and bypass cache so they do not hide upstream errors.

CoinGecko's market chart range endpoint returns price, market capitalization, and 24-hour volume series. This project uses CoinGecko coin IDs to identify Solana ecosystem assets; listing supports the provider category parameter where CoinGecko exposes one. Asset availability remains provider-dependent. Demo plan historical access is limited to the prior year and auto granularity; request scope also depends on data availability and subscription. See [CoinGecko historical endpoint guide](https://docs.coingecko.com/reference/coins-id-market-chart-range) and [current plan limits](https://www.coingecko.com/learn/coingecko-api-troubleshooting-guide-and-solutions).

## Evidence guarantees and limits

Serialization before SHA-256 is deterministic (sorted object keys, compact separators, UTF-8, UTC timestamps). PostgreSQL trigger rejects updates and deletes to completed records. A successful hash check detects changes relative to the stored digest; SHA-256 alone does not prove upstream authenticity or accuracy, and an administrator able to alter both row and digest can forge a consistent pair. Use database access controls, backups, and external attestations in a future phase.

## Phase 3 challenge generation

`app/challenges/` defines validated challenge, template, evidence reference, answer, verification, scoring, lifecycle, and generation-configuration schemas. `ChallengeGenerationService` deterministically calculates first-to-last percentage changes for price, market-cap, and volume series from persisted evidence snapshots. It uses an explicit seed, deterministic candidate ordering, snapshot digests, pinned template versions, and a canonical SHA-256 challenge integrity hash. `POST /api/v1/competitions/from-snapshot` uses this service and saves the challenge with the competition. A standalone challenge registry remains open.

Integration assumptions: normalized datasets use the existing `HistoryResponse.model_dump(mode="json")` shape, containing timestamp/value arrays for `prices`, `market_caps`, and `total_volumes`; timestamps are timezone-aware ISO 8601. Percentage change is `(last - first) / first * 100`, using chronological endpoints, and generation rejects series with fewer than two observations or a zero first observation. Tolerance is expressed in the output value's units (percentage points for calculated percentage changes). The configured timestamp is used for generated and reference calculation timestamps so reruns with the same inputs and seed remain byte-for-byte reproducible. Challenge IDs are deterministic from seed, selected candidate, snapshot, and answer. Runtime verification of earlier phases remains pending; challenge tests are offline unit tests and do not establish live CoinGecko or database behavior.

## Phase 4 agent research

Three profiles (Knight, Bishop, Rook) share identical tool permissions and differ only in their research strategy prompts. The provider interface currently has one functional OpenAI Chat Completions-compatible adapter, configured by `AGENT_LLM_PROVIDER`, `AGENT_LLM_MODEL`, `AGENT_LLM_BASE_URL`, and secret `AGENT_LLM_API_KEY`. Credentials are environment-only and are not persisted. Agent execution requires a separate shared bearer secret in `AGENT_EXECUTE_TOKEN`; set a long random value before exposing execution endpoints. Without the LLM key or execution token, requests fail closed. Test doubles are only used in isolated tests and are not reported as real agent runs.

The workflow uses a small explicit async state machine instead of adding LangGraph: it supports bounded tool-call selection, iteration, timeout, concurrency, provider retries, persisted checkpoints, and restart-from-input recovery of unfinished runs. Checkpoints support audit/replay and recovery starts the run over from its immutable challenge input; it does not continue a partially completed provider conversation. A service-wide bearer token protects read and execution APIs. Tool code only reads authorized evidence snapshots, checks their SHA-256 before use, and exposes no filesystem, shell, secret store, reference answer, or other agent submission tool. Provider prompts prohibit hidden reasoning; persisted records contain summaries, tool actions, results, claims, and evidence references only.

Agent routes (all require `Authorization: Bearer $AGENT_EXECUTE_TOKEN`): `GET /api/v1/agents`, `GET /api/v1/agents/{agent_id}`, `POST /api/v1/agents/{agent_id}/execute`, `POST /api/v1/challenges/{challenge_id}/execute-agents`, `GET /api/v1/agent-runs/{run_id}`, `GET /api/v1/agent-runs/{run_id}/events`, `GET /api/v1/agent-runs/{run_id}/submission`, and `POST /api/v1/agent-runs/{run_id}/cancel`. Execution takes a serialized Challenge, challenge-scoped evidence snapshot IDs, and an idempotency key. Multi-agent execution creates independent runs and schedules them under `AGENT_MAX_CONCURRENCY`. OpenAPI describes request and response schemas.

Example submission payload (generated by the service after validated model output):

```json
{
  "agent_id": "knight",
  "challenge_id": "00000000-0000-0000-0000-000000000001",
  "final_answer": {"price_return_pct": 12.5},
  "claims": [{"statement": "Observed price increased 12.5%", "value": 12.5, "unit": "percent", "evidence_reference_ids": ["00000000-0000-0000-0000-000000000002"]}],
  "evidence_references": [{"snapshot_id": "00000000-0000-0000-0000-000000000003", "snapshot_sha256": "<64-hex-digest>", "metric": "prices"}],
  "methodology": ["Compared first and last chronological observations"],
  "calculation_results": [],
  "assumptions": [],
  "limitations": [],
  "confidence": 0.7,
  "tool_execution_ids": [],
  "execution_duration_ms": 1400,
  "model_identifier": "configured-model",
  "token_usage": {"prompt_tokens": 600, "completion_tokens": 120},
  "summary": "Concise evidence-backed result",
  "integrity_sha256": "<64-hex-digest>"
}
```

Phase 4 currently includes a limitation inherited from Phase 3: the repository has no persisted challenge registry or challenge lifecycle API. The execution request therefore carries the challenge payload and server-side verifies its self-consistent integrity hash and that authorized snapshot IDs are referenced by that payload. This prevents accidental scope expansion inside tool calls, but does not establish issuer authenticity against a trusted challenge table; use only through a trusted caller until challenge persistence and authorization are added. Restart recovery replays the validated input with the same run ID; unique per-run submission constraints prevent duplicate submissions. Database-backed agent tables are introduced by Alembic revision `0002_agent_research`; migration execution and service behavior require runtime verification.

Available tools: `get_snapshot`, `inspect_series` (prices, market caps, or total volumes), `calculate_change` (reads endpoints from an authorized snapshot), `statistics`, `historical_volatility`, `compare_snapshots`, `missing_observations`, `detect_anomalies`, and `validate_evidence_reference`. Tool inputs use Pydantic validation; calls have a timeout and allowlist. Statistical and anomaly outputs are descriptive inputs, not factual guarantees; confidence is metadata, never proof of correctness. Phase 4 does not add debate, scoring, trading, Solana, or frontend behavior. Tests in `tests/test_agents.py` use provider stubs/MockTransport and do not demonstrate a real LLM execution.

## Phase 5 competition and debate

The `app/arena/` package adds persisted competition lifecycle, round, submission, and event records. `POST /api/v1/competitions` accepts a validated Phase 3 challenge, authorized evidence snapshot IDs, versioned fairness budgets, participants, and an idempotency key. `POST /api/v1/competitions/{id}/start` schedules five sequential rounds: independent Knight/Bishop/Rook research through the Phase 4 runtime; claim-specific cross-examination; structured defense; claim correction; and locked final submissions. Final status is `AWAITING_EVALUATION`; this phase deliberately has no winner or score logic.

All competition routes require the Phase 4 bearer token. Routes include `GET /api/v1/competitions`, `GET /api/v1/competitions/{id}`, `POST /api/v1/competitions/{id}/cancel`, `GET /api/v1/competitions/{id}/participants`, `/rounds`, `/submissions`, `/events?after=0&limit=100`, `/replay`, and `WS /api/v1/competitions/{id}/stream?token=...&after=0`. Event sequence numbers support reconnect and replay. Events and JSON submissions are persisted in PostgreSQL. Run `alembic upgrade head` to apply revision `0003_competitions`.

Example creation body:

```json
{
  "challenge": { "challenge_id": "<validated Phase 3 challenge>", "...": "all required Challenge fields" },
  "evidence_snapshot_ids": ["<challenge evidence UUID>"],
  "configuration": {
    "version": "1.0", "participants": ["knight", "bishop", "rook"],
    "per_agent_token_budget": 4800, "total_token_budget": 14400,
    "round_timeout_seconds": 300, "max_objections_per_agent": 5, "temperature": 0.2
  },
  "idempotency_key": "market-debate-2026-01"
}
```

Fairness controls include equal participant evidence scope, shared model configuration, independent Phase 4 research contexts, submission lock before cross-review, bounded challenge count and token/time budgets, allowlisted evidence references, sanitized JSON round outputs, and no reference-answer fields in agent prompts or public competition read responses. Agent text and evidence are explicitly treated as untrusted data. The competition runner uses the configured OpenAI-compatible provider for debate turns and records only public structured outputs and usage; it does not collect hidden reasoning. The competition record stores a validated challenge snapshot, including its private reference answer needed by the Phase 4 validator; that field is not returned by the competition API and Phase 4 strips it before model prompting.

`GET /replay` reconstructs from stored events, round snapshots, and locked submissions without regenerating model output. The event stream uses WebSocket polling over the persistent sequence, not a broker; a reconnecting client supplies its last sequence number. Competition retries reuse idempotent Phase 4 run records and locked submissions. Worker recovery restarts a competition from its original input; prior artifacts remain persisted, and duplicate round submissions are skipped.

Phase 5 does not implement evaluation, Solana, frontend behavior, or database-level immutability triggers for competition rows. Authorization is service-wide via the existing shared bearer secret. WebSocket authentication uses a query parameter because browser WebSocket clients cannot set the normal Authorization header; deploy only over TLS and avoid logging that URL. No configured OpenAI key or successful provider connectivity test is claimed here; check runtime configuration and execute the tests/migration in an environment with a working Python interpreter and PostgreSQL.

## Phase 6 deterministic evaluation

After a competition reaches `AWAITING_EVALUATION`, call authenticated
`POST /api/v1/competitions/{id}/evaluate`. The result is persisted once, and retries return
the same report. `GET /api/v1/competitions/{id}/evaluation` returns the report and canonical
result hash. `GET /api/v1/leaderboard` aggregates scores from saved evaluations.

Version 1.0 uses factual accuracy 40%, evidence quality 25%, analytical consistency 20%,
error correction 10%, execution efficiency 5%. It independently recomputes answers from
integrity-checked evidence for the three existing endpoint-change templates. Unsupported
templates fail closed. Numeric claim values must be `{ "field": "price_return_pct", "value": 20 }`
using an exact answer field name; legacy scalar values and prose are marked unverifiable.
References must match challenge scope, digest, metric, and cite both endpoint observations.
No LLM scores or selects winners. Ties share rank and winner status. PROJECT_CONTEXT.md
defines the formulas and limits, including structured rather than semantic prose consistency.
The competition evaluator's pinned rubric supersedes legacy challenge rubric metadata.

Migration 0004 adds immutable evaluation rows and database protection for locked submissions.
Run `alembic upgrade head` against PostgreSQL before using these APIs.

## Phase 7 Solana devnet commitments

`GET /api/v1/competitions/{id}/attestation-payload` returns the canonical commitment envelope.
Set `SOLANA_SIGNER_KEY` to an environment-only base58 devnet keypair with devnet fee balance;
`SOLANA_RPC_URL` defaults to the public devnet endpoint. No mainnet mode is supported.
An absent signer disables transaction creation. No key is generated automatically.

Authenticated `POST /api/v1/competitions/{id}/attestation` creates a signed Memo transaction,
persists its signature and bytes before broadcasting, and returns `submitted` until finalized.
Repeat the POST or call `GET /api/v1/competitions/{id}/attestation/verify` to check finality;
`GET /api/v1/competitions/{id}/attestation` reads the stored receipt without an RPC call.
Verification compares finalized chain transaction bytes, cryptographic signature, payer,
Memo program, and exact canonical payload. It also rechecks the local evaluation hash.
The envelope commits result, evidence and submission hashes; the result in turn commits
configuration, evaluator version, verification report and rankings. It contains no private answers.

The Memo design uses Solana's existing signature-checked program, not a custom deployed program.
See the [Memo program specification](https://www.solana-program.com/docs/memo) and
[finalized transaction RPC](https://solana.com/developers/docs/rpc/http/gettransaction).
Network checks use the [full devnet genesis hash](https://edge.docs.solanalabs.com/clusters/available),
not the truncated CAIP identifier. Migration 0005 protects saved transaction commitments.

Retries reuse identical signed bytes and never silently create a replacement transaction.
An expired/unavailable transaction returns 409 for archival-RPC reconciliation; automatic
replacement attempts are not implemented. Finalized verification depends on RPC history
availability, and devnet can reset. An anchor proves a signed commitment, not provider truth
or research accuracy. No live competition attestation has yet been submitted from this environment.

## Remaining integration work

See [frontend integration](FRONTEND_API_CONTRACT.md), [security review](SECURITY_REPORT.md),
[test report](TEST_REPORT.md), and [benchmark report](BENCHMARK_REPORT.md).

PostgreSQL migrations, immutability triggers and concurrent evaluation have been verified in
an isolated PostgreSQL 16 fixture database. Configured application PostgreSQL/Redis connectivity,
live OpenAI/CoinGecko competition execution, finalized devnet attestation, trusted challenge
persistence, distributed workers, and broader benchmarks remain. See
DEVELOPMENT_STATUS.md. Fixture tests do not establish live provider or blockchain execution.
