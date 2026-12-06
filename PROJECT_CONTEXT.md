# Chessiq — Think. Compete. Verify.

Chessiq is an autonomous competitive intelligence arena for historical cryptocurrency research
and education. Knight explores evidence, Bishop emphasizes calculations, Rook critiques claims.
They receive comparable tools and evidence, independently research, cross-examine, defend,
correct and lock final submissions. No trading, wagering, speculation execution or token incentives.

## Existing architecture

Python 3.12+, FastAPI, Pydantic, async SQLAlchemy/PostgreSQL, Alembic, Redis, HTTPX,
Docker Compose, Pytest. An explicit async state machine supplies orchestration rather than
LangGraph. A Chat Completions compatible adapter provides OpenAI access. Workers are in-process;
database rows, public structured events and checkpoints are authoritative for replay.
Authorization currently uses a shared service bearer token, not per-user accounts.

The local frontend uses native HTML, CSS, JavaScript and a Node loopback proxy.
The landing page tells the product story and links to the Arena and workspace.
The workspace reads live operator data by default. A labeled Arena walkthrough
is available separately. The SOL/USD landing estimate displays the latest
timestamped CoinGecko observation and offers a labeled sample when unavailable.
The browser can save evidence, create competitions from snapshots, start research,
review submissions and replay, evaluate results, and request a devnet commitment.
See [frontend architecture](FRONTEND_ARCHITECTURE.md) and [status](DEVELOPMENT_STATUS.md).

CoinGecko history is normalized into persisted, SHA-256 committed evidence. PostgreSQL rejects
evidence mutations. Three versioned challenge templates support price, market-cap and volume
endpoint percentage changes. Challenge generation is a pure service without a trusted registry.
Competition creation stores the full private challenge despite the legacy `challenge_public`
column name; agent inputs and API outputs strip private reference answers.

## Evaluation decisions (version 1.0)

Evaluation independently recomputes endpoints from integrity-checked evidence, checks the
supplied private answer, and rejects unsupported templates or versions. It never calls a model.
Default weights: factual accuracy 40%, evidence quality 25%, analytical consistency 20%,
error correction 10%, execution efficiency 5%. Legacy challenge rubrics remain historical
metadata; the separate pinned competition evaluator rubric is authoritative and hashed.

Factual accuracy averages required-answer correctness and verified structured-claim fraction.
Numeric claim `value` must be `{field: <answer field>, value: <number>}`. Legacy scalar/prose
claims are explicitly unverifiable. Evidence quality is the fraction of claims with scoped,
matching references and valid cited observations. Consistency compares structured claims to
final answers; it does not claim semantic evaluation of prose. Correction measures initially
incorrect answer fields repaired; initially correct answers receive final-answer retention credit.
Efficiency measures unused server-recorded token budget, gated by answer accuracy; absent or
invalid usage receives zero credit. Weighted components are rounded to six decimals, ties share
rank/winner status, and agent ID only stabilizes display order. No hardcoded winner exists.

Reports bind evaluator version, weights, challenge, evidence and submission commitments,
configuration, competition identity, verification outcomes and rankings. SHA-256 uses sorted
keys, compact UTF-8 JSON, no NaN. Evaluation is explicit through an authenticated POST after
all rounds. One immutable result per competition makes evaluation idempotent. A row lock
serializes evaluation; status and completion event commit atomically with the report.

## Trust limits

The frontend reads the template catalog and redacted competition challenges.
The backend generates and persists a challenge from a verified snapshot during
competition creation. The evaluator pins policy to shipped templates. The API
contract describes the proxy and event cursor.

Hashes detect alteration relative to commitments; they do not establish provider truth or issuer
authenticity. A trusted challenge registry and per-user authorization are outstanding. In-process
worker recovery is not a distributed scheduler. Solana attestations must bind canonical result,
evidence and submission commitments; anchoring does not validate research correctness.

## Solana decision (Phase 7)

Use the existing signed Memo program on devnet rather than introduce a custom Rust program.
Solders builds/signs/verifies legacy transactions; HTTPX provides JSON RPC. Pin the full devnet
genesis hash and reject other clusters before signing, broadcast or verification. Signer keys
are environment-only SecretStr settings; no automatic wallet creation or funding.

One saved commitment per evaluated competition binds result hash, evaluator version, evidence
commitment hash and submission commitment hash. The result transitively binds the complete
canonical verification report. Migration 0005 prevents mutation/deletion of transaction bytes,
signature, signer, payload or identity. Status and verification receipt may advance.
Persist signed bytes before broadcasting; retries reuse the signature. Verify via finalized
getTransaction, exact transaction bytes, local signature verification and exact signed Memo.
An expired transaction is retained for reconciliation; automatic replacement is intentionally
unimplemented. Read-only receipt lookup differs from live RPC verification.

Sources: https://www.solana-program.com/docs/memo,
https://solana.com/developers/docs/rpc/http/gettransaction,
https://edge.docs.solanalabs.com/clusters/available,
https://kevinheavey.github.io/solders/api_reference/transaction.html.
