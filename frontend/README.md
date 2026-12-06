# Chessiq frontend

Run `node frontend/server.mjs` from the Chessiq repository. Open
`http://127.0.0.1:4173/` for the landing page or `/arena` for the terminal.
Node 22 or newer is sufficient. There is no frontend package install.
The same server delivers the production assets without a compile step.
See [workspace architecture](../FRONTEND_ARCHITECTURE.md) for all routes.

The Arena opens in **Live backend** mode. It loads saved competitions through
the loopback proxy and reports connectivity or authorization failures.
**Offline fixture** is an optional walkthrough with an explicitly synthetic calculation.
To load real records, start FastAPI and provide `AGENT_EXECUTE_TOKEN` to Node
as a server-side environment variable. With a configured repository environment
file, `node --env-file=.env frontend/server.mjs` loads it server-side.
`CHESSIQ_API_ORIGIN` defaults to `http://127.0.0.1:8000`.
With a configured backend, use an existing evidence snapshot UUID and select
a challenge template to create a competition. Start research from the new
competition, then evaluate it once the final submissions are locked. The
loopback proxy accepts the three write actions from its own origin. It keeps
the service token server-side. A hosted frontend needs a session-authenticated
proxy as described in the API contract.

## Visual direction and validation

The landing page moves from a silver knight against a construction grid to
three agent studies, a sticky round sequence, evidence and attestation flows,
and a closing Arena link. Native scrolling, CSS masks and transforms, and an
IntersectionObserver control the motion. The vector artwork is also the
static fallback. Reduced motion disables the animation and smooth scrolling.
Headlines combine scroll-linked word masks with staggered letter entrances.
The oversized tagline moves horizontally with scroll, and pointer effects
are limited to devices with a fine pointer.

Vect rendered only its opening screen. The later Index walkthrough provides the
reference for this refinement. See [recording review](REFERENCE_REVIEW.md) for
the observed motion and layout cues and their Chessiq adaptations.

Node syntax checks and local HTTP smoke checks passed. Desktop Chrome captures
are in `screenshots/`. Live event updates use the backend's HTTP cursor every
five seconds. The browser audit checks the production assets at desktop, tablet
and phone widths using an isolated test API. See ../TEST_REPORT.md for the
current results and the separate live infrastructure checks.
