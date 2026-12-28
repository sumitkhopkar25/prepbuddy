# Architectural decisions

## Target direction and demonstrated readiness — 2026-12-24

The proposed workflow matches [MVP step 6](../docs/architecture.md#15-mvp-implementation-order)
and the [five scoring areas](../docs/architecture.md#9-fit-evaluation). Use the
confirmed snapshot and up to three locally selected occupations. This comparison
is bounded deterministic work and runs synchronously. Slow document and model
work stays with the existing workers. Choosing **Not sure yet** saves intent
without inferring a target. The read-only priorities create no weekly plan.

Use the [pinned ESCO subset](../docs/database.md#target-role-catalog) for
occupation identity and version PrepBuddy's role criteria independently from
the [scoring formula](../README.md#demonstrated-readiness). Keep interview
performance unknown until it can be assessed. Show evidence coverage and the
original 100-point scale.

The existing fit table has one target per row, and deleting a target would
cascade to its fits. Retain inactive targets, store a revision on the candidate
and group fits with their roadmap under a unique set of input versions.
Serialize generation, reads, direction changes and confirmation on the same
owned candidate row. See [baseline persistence](../docs/database.md#target-direction-persistence)
and the [API](../README.md#target-direction-and-baseline).

## Profile verification and web deployment — 2026-12-16

Anchor model claims to the quoted CV text and require explicit matching years
of experience. Preserve historical field values and verify their evidence when
reading them. Use a bounded subprocess for the provider call so DNS, connection,
and response delays share one deadline. The revised prompt creates a new
extraction revision that candidates can request with fresh authorization.
[Profile workflow](../README.md#candidate-profile-onboarding)

Use Tailwind with the existing Next.js app. Authenticate CV uploads in the
same-origin route handler so the Next.js session proxy does not truncate
multipart bodies. Vercel's default request-body limit requires a 4 MiB browser
file limit with room for multipart overhead. Local and Vercel deployments with
larger request bodies can accept 10 MiB. [Deployment model](../docs/architecture.md#14-deployment-model)

## Candidate profile onboarding — 2026-12-14

Use the existing profile, skill, extraction-run, evidence, and correction entities.
Add a separate durable profile job and Redis key so source-text processing and
model retries have independent states. Bind consent to a document and a versioned
extractor configuration. Publish inactive drafts and require explicit, stale-checked
confirmation of a separate immutable snapshot under the candidate lock.
Use exact CV excerpts and character offsets for evidence. Apply Unicode skill label
deduplication during review and defer ESCO mapping to the taxonomy milestone.
Use a Next.js Auth0 server session for the onboarding workflow and a same-origin
API proxy for authenticated backend calls.
See the [API and setup](../README.md#candidate-profile-onboarding),
[persistence design](../docs/database.md#candidate-profile-persistence), and
[browser authentication](../docs/authentication.md#6-configure-the-nextjs-browser-app).

## Durable CV text ingestion — 2026-12-01

Use one PostgreSQL job per CV and commit it together with source evidence.
Dispatch reservations, leases, and generation/attempt checks support recovery
and atomic retry. Use a Redis sorted set for the worker queue.
The queue only needs to deliver an attempt identifier. A sorted-set member
deduplicates repeated publication while waiting for a worker, and PostgreSQL
already owns retries, time limits, and completion. See the
[Redis pop command](https://redis.io/docs/latest/commands/bzpopmin/) and
[CV persistence design](../docs/database.md#cv-ingestion-persistence).

Store original uploads through boto3 with opaque keys, private S3-compatible
access, and a bounded orphan reconciler. Use SeaweedFS for the local Compose
configuration. Use pypdf for PDF and bounded ZIP/defused XML parsing for DOCX,
with validation and extraction in a resource-limited subprocess. Files use
byte hashes and pasted text retains its canonical hash. Semantic deduplication
is deferred. The documented API exposes owned CV metadata, extracted text, and
safe failures. See the [API and limits](../README.md#cv-ingestion) and
[SeaweedFS standalone setup](https://github.com/seaweedfs/seaweedfs/blob/4.55/weed/command/mini.go).

## Project advisor milestone scope — 2026-11-30

Use the accepted MVP implementation order to choose one complete, testable capability or
workflow. Group its remaining endpoints, pages, supporting dependencies, and integration
checks in one plan. This supersedes the original advisor decision on milestone size and
uses the existing repository evidence and structured plan and summary. See the
[MVP implementation order](../docs/architecture.md#15-mvp-implementation-order) and
[advisor workflow](../docs/project-advisor.md).

## Pasted CV content identity — 2026-11-30

Normalize CRLF and CR to LF and trim surrounding whitespace before storing
pasted text or hashing it as UTF-8 with SHA-256. Identical canonical text is
unique per candidate and document type. PostgreSQL enforces this through the
existing `uq_source_documents_candidate_id` constraint on `source_documents`,
including concurrent submissions. The API maps violations of that constraint
to HTTP 409 after rollback. See the [API contract](../README.md#backend-api)
and the [ingestion boundary](../docs/architecture.md#ingestion).

## Isolated PostgreSQL API validation — 2026-10-29

Run local database validation with a uniquely named disposable PostgreSQL +
pgvector container, generated credentials, loopback-only dynamic port, and
temporary storage. Apply the real Alembic migrations and set both database URL
variables only for child commands. Keep the development database and `.env`
independent of this runner. See [automated testing](../docs/database.md#automated-postgresql-and-api-testing).

The automated API flow uses real HTTP, production JWT validation, and committed
PostgreSQL persistence for two generated users. Replace only the external JWKS
transport with generated signing keys; real Auth0 browser login remains a separate
integration check. This permits repeatable backend validation without storing user
tokens or requiring interactive login. Tests clean up their generated rows and the
runner removes its own container after completion or failure.

## Current-candidate retrieval — 2026-10-29

`GET /candidates/me` queries only by the authenticated local user's UUID and returns
the existing candidate response or generic HTTP 404. Retrieve the owned row as
stored, including retained soft-deleted candidates, consistent with the
[retained-candidate ownership invariant](../docs/database.md#candidate-ownership).
This endpoint does not introduce deletion/restoration behavior; that policy remains
planned. The query adds no schema or migration change and follows the existing lazy
session and sanitized HTTP error boundaries. See the
[API contract](../README.md#backend-api) and
[identity boundary](../docs/architecture.md#identity).

## Authenticated candidate creation — 2026-10-24

Implement `POST /candidates` as a synchronous route behind `get_current_user`.
Only the authenticated local user sets ownership. Accept optional trimmed
baseline text (1–200 characters) and non-negative experience matching `NUMERIC(4,1)`;
reject unknown request fields, including owner IDs. Serialize response UUIDs as
strings and experience as a one-decimal-place string or null. See the
[API contract](../README.md#backend-api) and
[identity boundary](../docs/architecture.md#identity).

Keep the `app/candidates` persistence service separate from HTTP error translation.
Load database imports inside protected execution, use a dedicated caller-owned
session, and materialize a detached response before closing it. Let the existing
database constraint enforce the ownership limit, including concurrent attempts:
roll back and translate only PostgreSQL `23505` on `uq_candidates_user_id` to
`CandidateAlreadyExists` and generic HTTP 409. Other persistence/configuration
errors become generic HTTP 503 without exposing or logging exception details.
Use the [existing ownership migration](../docs/database.md#candidate-ownership);
this API milestone adds no schema change. Retrieval and resource authorization
queries remain planned.

## One candidate per user for the MVP — 2026-10-24

A user owns zero or one candidate; each candidate belongs to exactly one user.
The account exists independently of candidate onboarding. Additional CV uploads,
target roles, and profile revisions reuse the same candidate. Profile versions
preserve that person's history. This makes the personal workflow in the
[product scope](../README.md#1-candidate-profile) explicit under the
[identity boundary](../docs/architecture.md#identity); career-coach workflows
remain deferred.

Enforce this in SQLAlchemy and a new Alembic migration with the full
`uq_candidates_user_id` unique constraint, including retained soft-deleted rows.
The migration locks the table, rejects existing duplicates without exposing
identifiers, and preserves all records. Do not modify the initial migration or
automatically merge/delete candidates. See
[database ownership and migration behavior](../docs/database.md#candidate-ownership).

The candidate API contract is: the first creation returns 201;
a second creation returns a generic 409, including concurrent requests rejected
by this specific constraint. Roll back before translating the conflict. Other
integrity/persistence failures remain generic 503 errors. Owner identity always
comes from the authenticated local user. See the
[updated implementation plan](next-step.md).

## Provider-neutral authentication boundary — 2026-09-26

Use an immutable external-subject principal and an asynchronous token-validator
protocol in `app/identity/`, with FastAPI dependency injection for provider adapters.
The default validator fails closed. Missing, malformed, and rejected bearer credentials
return a generic HTTP 401 with `WWW-Authenticate: Bearer`, without exposing credentials.
`GET /me` demonstrates validated subject resolution only; no local user row is implied.
`GET /health` remains public and database-independent. Provider selection, user
persistence, and ownership enforcement remain future work under the
[identity module boundary](../docs/architecture.md#5-backend-module-boundaries) and
[security requirements](../docs/architecture.md#12-security-and-privacy).

## Initial API liveness boundary — 2026-09-21

Expose a FastAPI factory and `app.main:app` with `GET /health` returning a fixed
`{"status": "ok"}` response. This reports process liveness only; database readiness
requires a separate future design with explicit failure and timeout behavior.
Application construction and health requests do not initialize database settings
or sessions. Use base Uvicorn without optional performance/reload extras for this
minimal runtime. This implements the first API boundary in the
[accepted backend milestone](../docs/architecture.md#15-mvp-implementation-order).
See [local API setup](../README.md#backend-api).

## Local database configuration — 2026-09-19

Require `DATABASE_URL` from environment configuration instead of embedding default
credentials in Python. Docker Compose reads `POSTGRES_*` values from `.env` and
publishes PostgreSQL on host loopback only. Keep existing database credentials and
volumes intact. See [database setup](../docs/database.md).

## Accepted MVP architecture

Source: [`docs/architecture.md`](../docs/architecture.md), accepted for MVP and dated
2026-09-12. The following summarizes existing decisions; it does not change them.

- Build a modular monolith with a shared Python codebase for the API and worker.
- Use Next.js, React, TypeScript, and Tailwind for the planned web application.
- Use FastAPI, Pydantic, SQLAlchemy, and Alembic for the backend.
- Store relational data and embeddings in PostgreSQL with pgvector.
- Process slow work through a Redis-backed queue and store uploads in S3-compatible storage.
- Keep scoring and state transitions deterministic; use LLMs for interpretation and explanation.
- Preserve version history and keep active weekly preparation plans locked for seven days.
- Isolate provider choices behind application interfaces.

Refer to the architecture document for rationale, boundaries, and deferred features.

## Repository support structure — 2026-09-12

Add `AGENTS.md`, `.ai/project-state.md`, `.ai/decisions.md`, and
`tools/project_advisor.py` alongside the existing README and architecture document.
Preserve all existing files and directories, as requested by the project owner.

## Repository advisor — 2026-09-12

The `next` command uses the OpenAI Responses API with structured output to produce
one small implementation milestone and its testing plan. Configure the model through
`ADVISOR_MODEL` or `--model`; credentials come from `OPENAI_API_KEY` in the process
environment. The implementation uses the Python standard library. It inspects schema
files rather than live database records and never executes the generated instructions.

## Local advisor configuration — 2026-09-14

Superseding environment-only configuration, use `python-dotenv` to read the
project-root `.env`, which remains ignored by Git. Environment variables take
precedence, followed by `--model` for the model selection. Keep credentials out
of Python source. See [advisor setup](../docs/project-advisor.md).

Use `ADVISOR_MODEL` for advisor model configuration. Keep local configuration in
`.env` only, with setup documented in [database setup](../docs/database.md) and
[advisor setup](../docs/project-advisor.md).

## Project advisor summary — 2026-11-30

Generate the detailed implementation plan and a plain-language What, Why, and How
in one structured response so both files describe the same milestone. Exclude both
generated files from subsequent context collection. See [advisor output](../docs/project-advisor.md).

## Persistent local identity with lazy database access — 2026-09-28

Superseding the subject-only `/me` probe, resolve the verified subject to the existing
unique user ownership root. A dedicated session commits new users, rolls back failures,
and re-queries the winner of a unique-subject creation race. Run synchronous persistence
after authentication in a FastAPI dependency, deferring database imports until execution.
Return a detached identity result and sanitize persistence/configuration errors as 503.
This preserves public liveness isolation and implements the
[identity boundary](../docs/architecture.md#5-backend-module-boundaries) using the
[existing schema](../docs/database.md).

## Auth0 user access tokens — 2026-10-05

The user selected Auth0. Keep the provider behind `TokenValidator`; use PyJWT's
RS256 verification against one configured HTTPS issuer and API audience, with a
cached JWKS client (five-minute TTL, five-second timeout, 30-second unknown-key
refresh cooldown). Require exp/iat/iss/aud/sub, reject service-account subjects,
and return only the verified subject to the existing user resolver. Settings load
on verification and blocking work runs in a thread, preserving public liveness.
Invalid credentials return 401; configuration/connectivity failures return 503.

No client secret is needed for API verification. Use Postman's Authorization Code
with PKCE flow and a separate native Auth0 development client for initial live tests;
frontend SDK/session integration remains planned. Local JWT checks cannot immediately
revoke existing access tokens; token expiry bounds that delay. The current subject-only
user key assumes a single trusted issuer and requires a migration plan before switching
tenants or accepting multiple issuers. See [Auth0 setup and boundaries](../docs/authentication.md),
[Auth0 validation guidance](https://auth0.com/docs/secure/tokens/access-tokens/validate-access-tokens),
and the [accepted identity boundary](../docs/architecture.md#5-backend-module-boundaries).
