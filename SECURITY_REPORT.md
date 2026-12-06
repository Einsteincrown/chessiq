# Phase 8 security review

- Competition creation binds idempotency keys to the full challenge, evidence scope, participants and settings. Concurrent start requests acquire a database row lock.
- Evaluation pins the supported template, schema, category, difficulty and tolerance. Rehashing caller-controlled inputs cannot widen numerical tolerance. Malformed structured claim fields receive no verification credit.
- Competition workers fail when a participant fails independent research. Evaluation requires all configured participants to have initial and final submissions.
- The PostgreSQL arena run exposed missing async timestamp refreshes and foreign-key insert ordering. The start/cancel responses and post-evaluation reads now refresh explicitly, and research submission parents are flushed before dependent claims and citations.
- Existing tests exercise unauthorized evidence/tool access, private-answer filtering, submission duplicates, evidence and result tampering, and bearer authorization. PostgreSQL mutation guards were verified in the isolated fixture.
- Adversarial prompt injection effectiveness against live models remains unmeasured. Provider outputs are untrusted, tool access is scoped, and ranking is deterministic.
- Remaining deployment concerns include service-wide authorization, query-string WebSocket credentials, bounded request sizes and replay pagination, budget enforcement before provider calls, worker coordination and cross-agent isolation for service-token holders. Use a trusted server-side proxy for frontend integration.
