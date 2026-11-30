# Next implementation step

Generated: 2026-11-30T22:01:33+00:00 | Model: gpt-6.1-sol

## 1. Current project state

- **Implemented:** authenticated user resolution, candidate creation/retrieval, and pasted CV intake are wired in `app/main.py`. `app/ingestion/service.py` commits canonical CV text as a `PENDING` source document and rejects duplicate content.
- **Current gap:** intake returns a document UUID, but no implemented route lets its owner retrieve that document's processing status. `CVReceipt` in `app/ingestion/schemas.py` intentionally permits only `PENDING`.
- **Schema support:** `SourceDocument` in `app/db/models.py` already stores document type and status; `ProcessingStatus` in `app/db/enums.py` defines all four processing states. These tables and enums are persistence foundations, not evidence of an implemented worker or profile extractor.
- **Repository evidence:** supplied Git status is clean, and the latest commit is `68ed9e5`, “Add CV ingestion endpoint,” consistent with the source. Background processing and profile generation remain planned in `docs/architecture.md` and `.ai/project-state.md`.
- **Uncertainty:** the initial migration, CV unit tests, several other tests, and the PostgreSQL runner source were omitted from the supplied context. Inspect them before editing. Historical validation notes are not current verification; no tests were executed or live database inspected for this recommendation.

## 2. Next milestone

## Retrieve an owned CV's processing status
Implement **`GET /candidates/me/cv/{document_id}`** as a small, authenticated read endpoint using the existing schema.

Return HTTP 200 with exactly `id`, `document_type`, and `status` for an owned CV. Support `PENDING`, `PROCESSING`, `SUCCEEDED`, and `FAILED` in a new response schema while preserving the existing POST receipt contract.

Return the same generic HTTP 404 for an unknown document, another user's document, a non-CV document, or an absent candidate. Preserve existing authentication failures and return a sanitized 503 for persistence/configuration failures.

This milestone reads stored state only. It does not create processing jobs, extract profiles, expose CV text, or change document status.

## 3. Reasoning

The current CV receipt cannot be followed up through the API. An owner-scoped status lookup closes that immediate product gap and establishes the resource authorization boundary needed before asynchronous processing is exposed to users.

`docs/architecture.md` explicitly calls for displaying durable processing states. Implementing their retrieval now uses the existing `SourceDocument` model without introducing a queue, AI provider, file storage, or schema migration. It is a smaller, independently testable increment than combining worker operations, extraction, and profile versioning.

This does not make pending CVs process automatically. That limitation must remain explicit rather than presenting a status endpoint as completed extraction functionality.

## 4. Tasks

1. **Inspect and prepare.** Read the omitted ingestion tests, initial migration, PostgreSQL runner, and existing candidate retrieval tests. From the repository root, use Python 3.12+ and install dependencies with `python -m venv .venv` if needed, then `.venv/bin/python -m pip install -e '.[dev]'`. Keep `.env` and development database volumes unchanged.
2. **Implement the scoped read service and response.** Add a separate CV status response schema. Query `SourceDocument` joined to `Candidate`, requiring the requested UUID, `Candidate.user_id == authenticated_user_id`, and document type `CV` in the same query. Raise a domain-level not-found exception when no row matches. Roll back SQLAlchemy failures. Preserve existing retained soft-deleted candidate behavior; do not add deletion policy.
3. **Wire the HTTP boundary.** Add a lazy, dedicated-session retrieval wrapper and the GET route behind `get_current_user`. Materialize the response before closing the session. Use HTTP 404 with `{"detail":"CV not found"}` for every intentional miss and HTTP 503 with `{"detail":"CV retrieval service unavailable"}` for unexpected persistence/configuration errors. Do not return raw text, hashes, storage details, extraction output, or error messages.
4. **Add focused automated tests.** Create `tests/test_cv_retrieval.py` covering all four stored statuses, exact response fields, authenticated UUID propagation, unknown documents, absent candidates, another owner's CV, wrong document type, malformed UUIDs, missing/invalid credentials, and persistence/session/serialization failures. Assert 401 with the Bearer challenge, 422 for malformed UUIDs, indistinguishable 404 responses for resource misses, generic 503 errors, rollback, and session closure. Ensure a client-supplied ownership query parameter cannot redirect the lookup. Run `.venv/bin/python -m pytest -q tests/test_cv_retrieval.py tests/test_cv_ingestion.py tests/test_candidate_retrieval.py tests/test_identity.py tests/test_health.py`; expected result is passing applicable tests, with PostgreSQL-only skips reported explicitly when no isolated database is configured.
5. **Verify real persistence and isolation.** Extend `tests/test_api_postgresql.py` so a submitted CV's receipt UUID can be retrieved by its owner but not the second user; verify an unknown UUID also returns the identical 404. Add database-backed coverage for the real query's document-type filter and all four states using synthetic fixtures. With Docker Desktop running and `docker version` showing a server, run `.venv/bin/python tools/test_postgresql.py`. Expected: fresh migrations apply, the full suite passes including PostgreSQL checks, and the disposable resources are cleaned up. Never use the development database; if Docker is unavailable, report this validation as unverified.
6. **Document and validate the bounded change.** Update the API contract and project state, explicitly retaining processing as planned. Run `.venv/bin/python -m pytest -q`, `.venv/bin/ruff check app tests alembic tools`, and `git diff --check`. Expected: no introduced failures, lint errors, or whitespace errors. Record actual outcomes and skips without copying historical pass claims.

## 5. Relevant files

## Existing files
- `app/main.py` — add the authenticated GET route.
- `app/ingestion/schemas.py` — add a status response without changing `CVReceipt`.
- `app/ingestion/__init__.py` — add the intentional not-found exception.
- `app/ingestion/service.py` — implement the owner- and type-scoped document query.
- `app/ingestion/dependencies.py` — lazy session handling and sanitized HTTP translation.
- `app/db/models.py`, `app/db/enums.py` — reuse existing ownership, document type, and status definitions; no changes expected.
- `tests/test_cv_ingestion.py`, `tests/test_candidate_retrieval.py` — inspect existing patterns and retain regression coverage; contents were omitted.
- `tests/test_api_postgresql.py` — extend the real HTTP ownership flow.
- `tools/test_postgresql.py`, `compose.test.yaml`, `docs/database.md` — existing isolated database validation mechanism; runner source was omitted.
- `alembic/versions/20260830_0001_initial_prepbuddy_schema.py` — inspect schema compatibility; do not modify the historical migration.
- `README.md`, `docs/architecture.md`, `.ai/project-state.md` — document the implemented read contract and remaining limitations.

## Proposed file
- `tests/test_cv_retrieval.py` — focused HTTP, service, failure-handling, and opt-in PostgreSQL query tests.

## 6. Coding-agent instructions

Implement only the owned-CV status retrieval milestone described above. Inspect omitted files before relying on their behavior. Preserve all existing files, POST response semantics, canonicalization rules, authentication wiring, and retained-candidate behavior.

Derive ownership exclusively from the authenticated local user. Enforce owner, UUID, and CV type together in the persistence query; do not fetch an unrestricted document and authorize it afterward. Use indistinguishable not-found responses for unavailable resources. Keep synchronous database work off the async event loop through the existing synchronous route pattern, load persistence lazily, and serialize before session closure.

Do not add migrations, queues, background tasks, AI adapters, upload support, retries, list endpoints, or status mutations. Do not reuse the POST-only `PENDING` literal response for reads or broaden that existing receipt unnecessarily. Never expose or log private source content, raw database exceptions, or stored processing errors.

Add the focused and database-backed tests, run the specified validation where prerequisites permit, and report actual results and blockers. Preserve database-independent `/health` behavior and existing tests that protect lazy imports. Update documentation only to reflect this implemented increment; do not regenerate advisor plans or export repository context.

## 7. Definition of done

- An authenticated owner can follow the UUID returned by CV intake and receive HTTP 200 containing exactly `id`, `document_type: CV`, and the stored processing status.
- Automated tests demonstrate serialization of all four states without introducing a worker or changing state during GET requests.
- Unknown, foreign-owned, non-CV, and absent-candidate lookups produce the identical generic 404 response; ownership query parameters cannot bypass scoping.
- Missing or invalid credentials retain HTTP 401 and the Bearer challenge; malformed UUIDs return 422; unexpected persistence/configuration failures return sanitized 503 responses.
- Responses and captured logs contain no CV text, content hashes, storage information, or private error details. Sessions close on success and failure, and SQLAlchemy failures trigger rollback.
- Existing CV submission behavior and database-independent health checks remain unchanged; no schema migration is introduced.
- Focused tests, regression tests, Ruff, and whitespace checks have recorded actual outcomes. The isolated PostgreSQL run verifies committed HTTP retrieval and real query isolation, or is explicitly documented as unverified if unavailable.
- Documentation clearly distinguishes implemented status retrieval from still-planned processing. No validation outcome is assumed in advance.
