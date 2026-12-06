# Chessiq development status

## Implemented

- Phases 1–3 provide FastAPI, PostgreSQL/Alembic, Redis, CoinGecko history, immutable evidence snapshots and three deterministic challenge templates. The template catalog is public to authenticated operators. General challenge registry and lifecycle management are still open.
- Phases 4–5 provide Knight, Bishop and Rook, bounded independent research, five persisted competition rounds, event cursors, and replay.
- Phase 6 provides deterministic evidence verification, scoring, shared ranks, leaderboards and canonical result commitments.
- Phase 7 provides signed Solana devnet Memo submission, persisted receipts, retry and finalized transaction verification. A live finalized attestation remains unverified.
- Phase 8 includes backend and proxy regression tests, a full scripted arena runner on isolated PostgreSQL and browser audit tools. Provider and production load testing remain open.
- Phase 9 includes the landing page, Arena, dashboard, challenge catalog, agent profiles, evidence explorer, competition history, rankings and status. The landing page has original SVG artwork, kinetic typography, reduced-motion support, scoring figures and a timestamped SOL/USD observation card. The observation card retries on failure and offers explicitly labeled synthetic playback.

The browser can load historical data, save and verify a snapshot, create a competition, start research, inspect activity and debate, evaluate locked submissions, replay the result, and request or verify a devnet commitment. The Arena starts in live mode and offers a separate offline walkthrough. Native Node serves the frontend and proxies authenticated requests to FastAPI.

## Verification and known limits

- The latest recorded workspace audit passed 45 backend tests, the Node proxy smoke test, and Chrome navigation at 1440, 768 and 390 pixels. Browser checks covered mode switching, fixture-backed chart and evidence verification, competition creation, and kinetic scrolling. Later landing refinements were checked with syntax and HTTP smoke checks.
- An isolated PostgreSQL 16 database passed migrations 0001–0005, integrity and concurrency checks, and scripted contests across all three templates with scoring and replay. Scripted providers and observations are synthetic.
- The configured PostgreSQL and Redis connections failed on the previous host. Docker's daemon was unavailable. OpenAI returned a provider error and CoinGecko returned 502 in the last live audit. Provider settings being present did not establish authentication.
- Public devnet genesis lookup succeeded. The previous environment had no configured signer. No live result-anchoring transaction or chain finality has been verified.
- The workspace is a local operator interface. Deployment requires authenticated user sessions and authorization. The task workers are in process. Remaining engineering work includes trusted challenge provenance, distributed recovery, child-run cancellation, pre-call provider budgets, debate schema hardening, live integration and scale testing.

## Resume order

Follow [environment setup](ENVIRONMENT_SETUP.md), run the regression tests, then check the configured services. Run an actual CoinGecko snapshot and an actual OpenAI-backed competition before attempting a real devnet attestation. Use the fixture scripts to investigate reproducible issues. See [test report](TEST_REPORT.md) and [architecture](FRONTEND_ARCHITECTURE.md) for what each check covers.
