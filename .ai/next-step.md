# Next implementation step

Generated: 2026-10-29T18:27:10+00:00 | Model: gpt-5.6-terra

## 1. Current project state

## Implemented

- FastAPI provides database-independent `GET /health`, Auth0-backed identity resolution via `GET /me`, authenticated candidate creation via `POST /candidates`, and owner-scoped candidate retrieval via `GET /candidates/me` (`app/main.py`).
- Candidate ownership is enforced as zero-or-one candidate per user by `Candidate.user_id` and `uq_candidates_user_id` (`app/db/models.py`, `alembic/versions/20261024_0002_one_candidate_per_user.py`).
- The database schema already contains `source_documents`, including `candidate_id`, `document_type`, `content_hash`, `extracted_text`, and a per-candidate/document-type/content-hash uniqueness rule (`app/db/models.py`).
- Existing project-state notes report historical successful mock, SQLite, and disposable PostgreSQL validation for the current candidate APIs (`.ai/project-state.md`), but no commands have been executed for the proposed milestone in this recommendation.

## Not implemented

- CV ingestion, source-document API endpoints, text extraction, object storage, background work, candidate-profile extraction, target-role selection, and baseline evaluation remain planned (`.ai/project-state.md`, `docs/architecture.md`).
- The architecture’s next implementation order after identity/candidate ownership is document upload and text extraction (`docs/architecture.md` §15). No queue or object-storage provider dependency is present in `pyproject.toml`.

## Uncertainty

- The initial migration source is omitted from supplied context, so its generated database constraint name cannot be confirmed from the migration file. The implementation should derive or verify the SQLAlchemy metadata constraint name in tests rather than assuming a PostgreSQL constraint-name string.
- Database evidence is schema/migration context only; no live database inspection was performed for this recommendation.

## 2. Next milestone

## Add authenticated pasted-CV intake

Implement one small ingestion boundary: `POST /candidates/me/cv` accepts validated pasted CV text for the authenticated user, persists it as that candidate’s `SourceDocument`, and returns a minimal `202 Accepted` receipt with `PENDING` processing status.

This milestone deliberately does **not** upload files, configure object storage, extract files, call an LLM, or run background jobs. It establishes the owned, deduplicated source-evidence record required before CV processing can be added.

## 3. Reasoning

The product workflow is CV-first, and the accepted implementation order places document ingestion immediately after the implemented identity and candidate-ownership work (`README.md`, `docs/architecture.md` §7 and §15). A pasted-text endpoint is the smallest useful and testable entry point because the README explicitly includes “CV Upload / Paste,” while the existing schema already supports a CV source document (`SourceDocument.document_type == CV`, `content_hash`, `extracted_text`, and `status` in `app/db/models.py`).

The endpoint should be ownership-scoped through the existing authenticated local user and candidate lookup rather than accepting candidate IDs from clients. It should preserve the architecture’s source-evidence boundary without prematurely introducing S3, Redis, workers, files, or profile extraction. Returning `PENDING` is honest: the text is durably accepted, but the downstream extraction/profile pipeline is not implemented yet.

Target-role selection is also product-relevant, but the documented sequence puts it after CV/profile processing. Building pasted-CV intake first creates the evidence record that later profile extraction and review will need.

## 4. Tasks

1. **Define the narrow HTTP contract and persistence behavior.**
   - Add a request schema for `POST /candidates/me/cv` with exactly one `text` field; forbid unknown fields, trim surrounding whitespace, reject blank/whitespace-only input, and set a conservative explicit maximum payload length suitable for pasted text (document the selected limit).
   - Add a receipt response schema that exposes only safe metadata: source-document UUID, `CV` document type, and `PENDING` status. Do **not** return CV text, its content hash, database errors, or storage details.
   - Canonicalize text deterministically before hashing and persistence (at minimum normalize CRLF/CR to LF and trim outer whitespace). Compute a SHA-256 hex content hash from the canonical UTF-8 text.
   - Persist `SourceDocument` with the authenticated user’s existing candidate ID, `DocumentType.CV`, the hash, canonical text in `extracted_text`, and `ProcessingStatus.PENDING`. Leave file-specific fields such as `storage_key`, filename, and MIME type null.
   - If the authenticated user has no candidate, return the existing generic `404 {"detail":"Candidate not found"}`. A duplicate canonical CV for the same candidate must return generic `409 {"detail":"CV already submitted"}`. Unexpected persistence/configuration failures must return generic `503 {"detail":"CV ingestion service unavailable"}`.

2. **Implement a small `app/ingestion/` module without changing unrelated modules.**
   - Add service code using caller-owned sessions to: locate the candidate only by server-derived user ID, insert the source document, commit it, roll back on SQLAlchemy failures, and translate only the source-document duplicate constraint path into a domain duplicate exception.
   - Add dependency/HTTP-boundary code following the established patterns in `app/candidates/dependencies.py`: lazy database imports, dedicated session ownership, detached response materialization before session closure, and sanitized HTTP errors.
   - Reuse the existing identity dependency in `app/main.py`; the route must not accept `candidate_id`, `user_id`, a caller-provided status, or a caller-provided hash.
   - Do not add a migration unless implementation reveals that the existing schema cannot represent this contract. The supplied model indicates that it can.

3. **Add focused tests before or alongside implementation.**
   - Add API/service tests covering the happy path: an authenticated owner with a candidate receives 202; the stored document is a CV, contains canonicalized text, has a deterministic SHA-256 hash, and is `PENDING`.
   - Cover ownership isolation: two users with separate candidates can submit identical CV text because the uniqueness scope includes candidate ownership; client query/body attempts to select an owner must be rejected or ignored according to the strict request schema.
   - Cover failures: no candidate gives 404; missing/invalid authentication remains 401 with `WWW-Authenticate: Bearer`; identity resolution remains 503; blank input, oversized input, and unknown fields give 422; a repeated canonical CV for the same candidate gives 409; session/configuration/query/commit failures roll back where applicable and expose no private text, hash, URL, or database detail.
   - Include a real-service ownership query test using SQLite where compatible, plus the existing opt-in PostgreSQL HTTP flow to verify committed storage and duplicate behavior against PostgreSQL.

4. **Update concise implementation documentation and project state.**
   - Update `README.md` with the new endpoint, accepted body, 202/404/409/422/503 behavior, and the explicit limitation that processing is not yet scheduled or performed.
   - Update `docs/architecture.md` only if needed to distinguish implemented pasted-text intake from still-planned file upload, object storage, and asynchronous extraction.
   - Update `.ai/project-state.md` after implementation with exact validation commands actually run and whether disposable PostgreSQL validation was available. Add a focused decision entry only if a durable policy is selected beyond this endpoint (for example, canonicalization or duplicate semantics).

5. **Validate the change.**
   - Prerequisite: use Python 3.12+ and install development dependencies: `python -m pip install -e '.[dev]'`.
   - Run focused checks:
     ```bash
     python -m pytest -q tests/test_cv_ingestion.py tests/test_candidates.py tests/test_candidate_retrieval.py tests/test_identity.py tests/test_health.py
     ruff check app tests
     python tools/project_advisor.py check
     git diff --check
     ```
     Expected result: all selected tests pass; Ruff, advisor required-file checks, and whitespace checks report no failures.
   - Prerequisite for PostgreSQL validation: Docker Desktop is running and available to the shell (`docker version` shows client and server). Run:
     ```bash
     .venv/bin/python tools/test_postgresql.py
     ```
     Expected result: the disposable pgvector database applies migrations, the full suite includes the new PostgreSQL/API path, and the runner cleans up its container/network. If Docker is unavailable, do not substitute a development database; report PostgreSQL validation as unverified.
   - Manual happy-path check, only with a migrated local database and valid Auth0 user token:
     ```bash
     curl -i -X POST http://127.0.0.1:8000/candidates/me/cv \
       -H 'Authorization: Bearer YOUR_ACCESS_TOKEN' \
       -H 'Content-Type: application/json' \
       --data '{"text":"Jane Doe\nBackend Engineer\nPython, PostgreSQL"}'
     ```
     Expected result: HTTP 202 and a receipt containing a document UUID, `CV`, and `PENDING`; repeating the same canonical text for that user returns HTTP 409. Do not place real CV content in committed fixtures or logs.

## 5. Relevant files

## Existing files to modify

- `app/main.py` — register the authenticated `POST /candidates/me/cv` route using the existing `get_current_user` dependency.
- `app/db/models.py` — reuse `SourceDocument`, `DocumentType`, and `ProcessingStatus`; modify only if a concrete implementation defect is discovered.
- `app/candidates/service.py` or a small shared candidate lookup helper — reuse/refactor carefully if needed for server-derived owner-to-candidate lookup; preserve current candidate API behavior.
- `app/candidates/dependencies.py` — preserve its retrieval/creation behavior; only share code if doing so remains clear and fully covered.
- `README.md` — document the implemented CV intake contract and the absence of processing.
- `.ai/project-state.md` — record the completed milestone and actual validation status.
- `.ai/decisions.md` — update only if a new durable ingestion decision is made.
- `tests/test_api_postgresql.py` — extend the real HTTP/PostgreSQL flow with CV intake if this remains the repository’s integration-test location.

## Existing files to consult, not necessarily modify

- `docs/architecture.md` — accepted CV-first workflow and asynchronous-processing boundary.
- `docs/database.md` — source-document and isolated PostgreSQL test guidance.
- `app/candidates/schemas.py` — established Pydantic response conventions.
- `app/identity/dependencies.py` and `app/identity/service.py` — authenticated local-user boundary.
- `AGENTS.md` — contributor validation and documentation requirements.
- `alembic/versions/20260830_0001_initial_prepbuddy_schema.py` — inspect locally before relying on a generated source-document unique-constraint name; it was omitted from supplied context.

## Proposed new files

- `app/ingestion/__init__.py` — ingestion domain exceptions, if needed.
- `app/ingestion/schemas.py` — pasted-CV request and safe receipt response models.
- `app/ingestion/service.py` — canonicalization, SHA-256 computation, owner-scoped candidate lookup, and source-document persistence.
- `app/ingestion/dependencies.py` — lazy session boundary and sanitized HTTP translation.
- `tests/test_cv_ingestion.py` — unit/API/service tests for this endpoint and its failure cases.

No Alembic migration is proposed because the supplied `SourceDocument` model already contains the required columns and uniqueness scope.

## 6. Coding-agent instructions

Implement **only** authenticated pasted-CV intake; do not add files uploads, S3/object storage, Redis, background workers, LLM calls, profile versions, target-role APIs, or frontend work.

1. Read `AGENTS.md`, `docs/architecture.md`, and `docs/database.md` first. Inspect the complete initial migration locally before relying on any generated source-document constraint name.
2. Create `app/ingestion/` with explicit schemas, domain exceptions, service, and dependency boundary. Follow the existing candidate pattern: database/session imports must be lazy on protected paths; services receive caller-owned sessions; successful responses must be materialized before session close; failures must be rolled back and sanitized at the HTTP boundary.
3. Add `POST /candidates/me/cv` in `app/main.py`, guarded by `get_current_user`. Convert `LocalUser.id` server-side to UUID. Never accept an ownership identifier, candidate identifier, client hash, or client processing status.
4. Canonicalize pasted CV text deterministically, hash with SHA-256, and persist it in the existing `source_documents` table as `CV`/`PENDING`. The endpoint should be idempotent only in the limited duplicate sense: a repeated canonical CV for the same candidate returns generic 409 rather than creating another record. Different candidates must remain isolated and may submit identical text.
5. Avoid logging raw CV content, hashes, Auth tokens, exception strings, database URLs, or storage details. Keep response and error messages generic as specified.
6. Preserve all existing routes, models, migrations, documentation, and tests. Do not create a migration unless tests demonstrate the current schema cannot implement the contract.
7. Add focused tests for happy path, canonicalized duplicate handling, candidate absence, ownership isolation, strict request validation, authentication/identity failures, rollback, response detachment, and error sanitization. Extend PostgreSQL HTTP coverage where practical.
8. Update user-facing documentation and `.ai/project-state.md` only after implementation. Record only validation that was actually run; if Docker is unavailable, explicitly say PostgreSQL validation was not run.
9. Run the required focused checks, then the disposable PostgreSQL runner when Docker is available. Fix relevant failures before reporting completion; do not claim unexecuted checks passed.

## 7. Definition of done

- `POST /candidates/me/cv` exists and requires the existing bearer-authentication/local-user dependency.
- A valid authenticated user who already owns a candidate can submit a valid pasted CV and receives HTTP 202 with only safe receipt metadata: source-document UUID, `CV` document type, and `PENDING` status.
- The persisted row is owned by the authenticated user’s candidate, uses canonicalized submitted text, has a SHA-256 content hash, and does not require file-storage fields.
- The route never accepts client-selected `user_id`, `candidate_id`, hash, or status; unknown fields are rejected with HTTP 422.
- Blank text, text above the documented limit, and malformed bodies return HTTP 422 without persistence.
- An authenticated user without a candidate receives HTTP 404 with `{"detail":"Candidate not found"}`.
- Submitting equivalent canonical text twice for the same candidate returns HTTP 409 with `{"detail":"CV already submitted"}` and leaves one stored row. Two different candidate owners can submit identical text without cross-user conflict or disclosure.
- Missing/invalid credentials still return the established HTTP 401 Bearer challenge; identity failures remain sanitized 503s; unexpected ingestion persistence/configuration failures return only `{"detail":"CV ingestion service unavailable"}` and do not leak CV text, hashes, database details, or private exception text.
- Service tests demonstrate rollback on relevant SQLAlchemy failures and API tests demonstrate response materialization/session cleanup and owner scoping.
- Documentation states that this endpoint stores pasted CV evidence but does not yet schedule extraction or generate a profile.
- The coding agent reports outcomes for the specified focused pytest, Ruff, advisor, and diff checks; it additionally reports the disposable PostgreSQL runner outcome when Docker was available. No test outcome is assumed by this plan.
