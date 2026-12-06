# Chessiq engineering instructions

Continue the existing project; do not rebuild it or introduce duplicate services.
Product: autonomous, evidence-backed historical crypto research competitions. No trading,
wagering, token incentives, or real-money transactions. Solana development is devnet only.

- Never expose credentials, signer keys, or `.env` contents in logs, responses, or documentation.
- Never fabricate market data, AI runs, chain receipts, test results, or winners.
- Scores and winners must be deterministic code decisions; never delegate judging to an LLM.
- Preserve historical evidence and locked submissions. Verify hashes before evaluation.
- Keep reference answers out of model prompts and public APIs before final submissions lock.
- Persist only public methodology, actions, results and summaries; never hidden reasoning.
- Distinguish implementation, offline test coverage, integration verification and live verification.
- Read PROJECT_CONTEXT.md and DEVELOPMENT_STATUS.md before changes; update them after major phases.
- Use the existing FastAPI/SQLAlchemy/Alembic/Redis/HTTPX stack and explicit async state machine.
- Follow [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) for environment setup.
- Run `python -m pytest -q` in the project virtual environment and
  `node frontend/smoke.test.mjs` from the repository root. Do not weaken
  tests or substitute mock providers in production.
- Keep dependencies, local database files, environment files, credentials and
  generated browser captures out of Git. Commit the empty configuration template.

No agent delegation is required. Test fixtures may use clearly identified synthetic evidence
and isolated provider/RPC doubles; these are never evidence of live service operation.
Use TEST_REPORT.md, SECURITY_REPORT.md and BENCHMARK_REPORT.md for Phase 8 verification limits.
