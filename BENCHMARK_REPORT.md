# Phase 8 benchmark

Run `python tools/verify_competition.py` from the repository with the isolated PostgreSQL 16 fixture listening on loopback port 55432. It runs one competition per supported template on Windows and Python 3.13. The three templates cover price movement (easy), volume movement (medium), and market cap movement (medium). There are currently no hard or expert templates.

The runner measures snapshot creation and hash verification, challenge generation, arena runtime, evaluation, and replay. Each scripted agent makes one calculation tool call and seven provider calls across research and debate, with 30 fixture tokens reported per call. The fixtures deliberately change the return from 19% to the correct 20% after debate. This checks correction plumbing. Live model accuracy, citation quality, unsupported claim rate, latency, efficiency, and any causal benefit from debate remain unmeasured. Database query efficiency under load and streaming throughput remain unmeasured.

All three fixture competitions completed. Snapshot creation and verification took 129.8 ms.
Times below are milliseconds from a single run per template.

| Template | Generation | Arena | Evaluation | Replay |
| --- | ---: | ---: | ---: | ---: |
| Price | 1.11 | 1589.84 | 72.00 | 19.21 |
| Volume | 1.05 | 1131.37 | 37.54 | 12.59 |
| Market cap | 1.06 | 1539.82 | 35.29 | 20.37 |
