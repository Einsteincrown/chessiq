# Phase 8 verification

## Workspace audit

45 backend tests passed. The frontend route and proxy smoke test passed.
The native Node server served the production assets directly. No bundling step applies.

Chrome loaded all nine pages at widths of 1440, 768 and 390 px. The first
mobile check caught Arena overflow. The corrected build passed all widths.
Browser checks also verified switching between offline and live modes,
loading and verifying a saved PostgreSQL snapshot, drawing its chart,
creating a competition from that snapshot, and scroll-linked movement.
The browser and PostgreSQL fixture runs used isolated synthetic research data.

All three supported templates completed the scripted five-stage competition
workflow on PostgreSQL, including evaluation and replay. The browser creation
check stopped at Created. Live provider-driven research remains unverified.

Configured PostgreSQL returned OperationalError and Redis returned
ConnectionError. OpenAI returned provider_error and CoinGecko returned 502.
The public Solana RPC returned the expected devnet genesis hash. An absent
signer prevented transaction submission and live finality checks.

The automated suite finished with 45 passed, 0 failed and 0 skipped. The isolated
competition runner passed all three templates. It verified all five rounds, 15 locked
submissions per competition, deterministic rankings, leaderboard, attestation payload,
replay hashes and HTTP event cursor continuation. Live WebSocket reconnection remains untested.

| Component | Status | Evidence |
| --- | --- | --- |
| Configured PostgreSQL | FAILED | OperationalError from sanitized connection probe |
| Isolated PostgreSQL 16 migrations | VERIFIED | Repeated upgrades through revision 0005 |
| Configured Redis | FAILED | ConnectionError from sanitized probe |
| Live OpenAI-compatible provider | FAILED | Provider returned provider_error |
| Live CoinGecko history | FAILED | Adapter returned 502 |
| Evaluation and leaderboard | VERIFIED | Deterministic unit tests, API wiring and isolated persistence checks |
| Solana | PARTIALLY VERIFIED | Local cryptography, simulated RPC and persistence tests. Prior live genesis check passed. No signer configured and no verified transaction receipt |
| Connection recovery, streaming throughput, and production shutdown | NOT TESTED | Require a running deployment and bounded load runs |

Run `python -m pytest -q` and `python tools/verify_competition.py`. The integration runner uses synthetic historical observations and scripted agents with real PostgreSQL, real tool execution and real arena orchestration. Run the sanitized provider and infrastructure probes via `tools/check_providers.py` and `tools/check_environment.py`.
