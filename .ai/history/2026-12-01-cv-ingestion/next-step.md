> **Superseded ingestion milestone.** Preserved as originally written on 1 December 2026.
> See [current project state](../../project-state.md) for implemented behavior.

# Next implementation milestone

Generated: 2026-12-01T09:36:39+00:00 | Model: gpt-6.1-sol

## 1. Current project state

## Implemented baseline
- The repository has PostgreSQL models, Alembic setup, a FastAPI application, Auth0 token verification, persistent local identities, and one-candidate-per-user ownership. Protected candidate creation and retrieval are implemented in `app/main.py`, `app/candidates/`, and `app/identity/`.
- Pasted CV intake is implemented: `POST /candidates/me/cv` validates and canonicalizes text, stores a `SourceDocument`, and returns a 202 `PENDING` receipt. It does not enqueue or process anything (`app/ingestion/service.py`, `app/ingestion/schemas.py`). Canonical text hashes and the existing unique constraint enforce per-candidate duplicates (`.ai/decisions.md`).
- `SourceDocument` already has filename, storage key, MIME type, extracted text, status, and error fields. `ProcessingStatus` supplies all four durable states. These schema facilities are not evidence of working upload, storage, or extraction services (`app/db/models.py`, `app/db/enums.py`).
- The supplied dependency and Compose files contain no document parser, object-storage adapter, Redis queue, or worker runtime (`pyproject.toml`, `compose.yaml`, `compose.test.yaml`). No frontend is present in the supplied structure.

## Evidence and limitations
- Git summaries show candidate creation, retrieval, and CV intake landing before the latest advisor upgrade: `389f4e8`, `2850925`, `68ed9e5`, and `42b05fe`. The supplied Git status is clean. Commit summaries do not establish additional implementation beyond the supplied code.
- `.ai/project-state.md` reports 166 passing tests with 10 PostgreSQL checks skipped at the latest intake checkpoint. Its latest PostgreSQL attempt failed Docker preflight; the earlier 142-test PostgreSQL run predates CV intake. These are historical reports, not validation performed for this plan.
- The initial migration, several test modules, and the PostgreSQL runner implementation were omitted by the context budget. Inspect them before modifying persistence or test orchestration. No live database contents or current service availability are known.

## 2. Next milestone

## Completed outcome: durable CV upload and text extraction
Complete implementation-order step 4 from `docs/architecture.md`: an authenticated candidate can paste a CV or upload a supported file, follow durable processing status, retrieve extracted text, and safely retry failed extraction. Accepted work survives an API or queue interruption and never crosses ownership boundaries.

### In-scope deliverables
1. Private S3-compatible storage for original uploaded CVs, with provider-neutral application interfaces.
2. Bounded PDF and DOCX upload, validation, duplicate detection, and asynchronous text extraction; pasted CVs join the same durable processing lifecycle without changing their existing request or receipt contract.
3. Redis-backed background processing, persistent dispatch intent, bounded retries, interrupted-job recovery, and idempotent completion.
4. Owned CV document listing, detail/text retrieval, and explicit failed-processing retry.
5. Local service configuration, reproducible integration validation, migrations where needed, and accurate user-facing API documentation.

### Proposed HTTP contracts
These are new contracts, not existing repository behavior:
- `POST /candidates/me/cv/files`: accept multipart field `file` containing PDF or DOCX, with a proposed 10 MiB maximum enforced while streaming. Validate media type and file structure; store the original privately and commit durable processing intent. Return 202 with the existing receipt shape: `id`, `document_type: CV`, `status: PENDING`. Return 413 for excess size, 415 for unsupported format, 422 for malformed supported files, 409 for duplicate file bytes, and sanitized 503 for unavailable persistence/storage.
- `GET /candidates/me/cv/documents?limit=20&cursor=...`: return an owned, cursor-paginated newest-first list of document IDs, safe filenames, MIME types, timestamps, processing states, and safe failure codes. Return 200 with an empty list when the candidate has no documents; 404 when no candidate exists. Bound `limit` to 1–100 and return 422 for invalid pagination.
- `GET /candidates/me/cv/documents/{document_id}`: return owned document metadata and processing state; include extracted text after successful processing and a safe failure code when failed. Do not return storage keys, signed URLs, internal exceptions, or parser diagnostics. Return the same generic 404 for missing and foreign documents.
- `POST /candidates/me/cv/documents/{document_id}/retry`: atomically requeue only failed owned processing and return a 202 `PENDING` receipt. Return 409 for pending, processing, or succeeded documents, and generic 404 for missing/foreign documents.
- Existing `POST /candidates/me/cv`: retain its JSON body, canonical text identity, 20,000-character pre-trim limit, receipt, and duplicate behavior; add durable background scheduling behind it.

All protected routes retain existing 401 Bearer challenges and sanitized identity/service failure behavior. Validation responses must omit submitted document contents.

### Material deferrals
Candidate-profile generation, review/correction, taxonomy mapping, and target-role evaluation remain steps 5–6, not part of text extraction. No LLM calls or profile records are needed here. The Next.js interface remains deferred; this is a complete backend capability demonstrable through HTTP. OCR, encrypted PDFs, legacy DOC, additional file formats, document download, deletion/restoration policy, and production deployment are deferred explicitly. Scanned or otherwise textless files must fail clearly rather than appear successfully processed.

## 3. Reasoning

## Why this is next
`docs/architecture.md` places document upload and text extraction immediately after authentication/ownership and before candidate-profile extraction. The existing pasted-text endpoint finishes only intake: its service always writes `PENDING`, while `README.md` and `.ai/project-state.md` explicitly leave file uploads, extraction, and processing jobs planned.

The README's CV-first workflow requires usable source text before a candidate can confirm an extracted profile. Advancing to profile generation now would leave the preceding implementation phase incomplete and preserve documents that can remain pending forever.

## Why these deliverables belong together
Upload alone would create another incomplete intake path. Storage, extraction workers, status retrieval, retries, and durable dispatch jointly turn accepted input into an observable, recoverable result. They also establish the shared asynchronous boundary required by the accepted architecture without introducing unrelated planning infrastructure.

`SourceDocument` provides most document metadata, but it has no durable queue-dispatch, attempt, or lease fields (`app/db/models.py`). PostgreSQL must remain authoritative: Redis availability cannot decide whether accepted work disappears. A small ingestion-job record with a recoverable dispatch lifecycle is therefore a related prerequisite, not a separate platform project.

## Open decisions and concrete blockers
- Queue library, storage vendor, supported formats, upload limits, and HTTP paths are unspecified by the accepted architecture. This plan proposes RQ with Redis, a boto3-backed S3 adapter, PDF/DOCX parsers, and the contracts above; record these as implementation decisions rather than historical requirements.
- Existing pasted documents hash canonical text. Uploaded documents should hash original bytes for intake deduplication, preserving the pasted-text contract. Cross-format semantic deduplication is deferred and must not be implied. Identical extracted text from different uploaded bytes can remain separate sources.
- The current `CVReceipt` permits only `PENDING`; retain it for acceptance responses and introduce separate status schemas rather than broadening the old receipt accidentally.
- Docker/service availability is unknown. This may block running real integration tests, but not implementation, parser fixtures, API/service tests, migration review, or documentation. Report unexecuted integration checks explicitly.

## 4. Tasks

## Ordered implementation and validation
1. **Inspect and establish the baseline.** Read the omitted initial migration, ingestion tests, health isolation tests, and PostgreSQL runner before editing. Use Python 3.12+ and an existing or newly created `.venv`. Run `.venv/bin/python -m pip install -e '.[dev]'`, `.venv/bin/python -m pytest -q`, and `.venv/bin/ruff check app tests alembic tools`. Expected: existing tests pass, with PostgreSQL skips explained when no isolated database is configured. Do not treat historical counts as mandatory current counts.

2. **Implement bounded ingestion contracts and private storage.** Add injectable storage and parser interfaces, multipart support, lazy settings, and proposed RQ/boto3/PDF/DOCX dependencies. Stream uploads with an enforced byte limit; generate opaque object keys and sanitize display filenames. Check file signatures/container structure instead of trusting extensions or client MIME types. Bound decompressed DOCX size, PDF pages, extracted output, and parser execution time. Disable XML external-entity/network resolution and reject encrypted, malformed, textless, and unsupported inputs with safe codes. Keep originals private and avoid content in logs or exceptions. Add deterministic synthetic fixtures and storage-failure tests.

3. **Persist accepted work and define state transitions.** Add a forward-only migration for a proposed ingestion-job table containing document ownership linkage, attempt/generation identity, dispatch timing, attempt count, lease/claim information, and safe failure classification. Update metadata expectations. Preserve existing migrations and documents. Store pasted text plus job intent in one transaction; store file bytes privately before committing document plus intent. Delete objects after failed commits when possible and provide bounded orphan reconciliation for crash windows. Backfill pending CVs with valid existing text into dispatch intent without changing hashes. Define `SourceDocument.status` here as text-ingestion status only: success does not mean profile extraction succeeded.

4. **Implement reliable asynchronous execution.** Add a dispatcher that recovers durable undispatched work and a Redis-backed worker using only document/job identifiers in messages. Commit claims before slow work; use leases and generation checks so duplicate deliveries or stale workers cannot overwrite a newer retry. Atomically save extracted text, terminal state, and job completion. Persist safe failures, automatically retry transient failures with bounded backoff, and leave exhausted/permanent failures available for explicit retry. Reconcile abandoned processing leases after worker termination. Pasted documents undergo bounded normalization/validation asynchronously, retaining their canonical hash. Add proposed commands `.venv/bin/python -m app.worker dispatch --once`, `.venv/bin/python -m app.worker dispatch`, and `.venv/bin/python -m app.worker worker` and document their environment prerequisites.

5. **Implement all HTTP paths together.** Add upload, list, detail, and retry routes described in Next milestone. Reuse authenticated local-user resolution and candidate lookup, scope every document query through candidate ownership, and materialize responses before sessions close. Add separate metadata/detail schemas, pagination validation, privacy-safe multipart error handling, and atomic failed-to-pending retry. Ensure acceptance receipts are fixed `PENDING` responses even if a worker completes immediately. Preserve current candidate soft-deletion retrieval semantics without introducing an unrelated policy change.

6. **Validate parsers, APIs, and recovery without external providers.** Add proposed `tests/test_cv_files.py`, `tests/test_cv_processing.py`, and `tests/test_cv_documents.py`. Run `.venv/bin/python -m pytest -q tests/test_cv_ingestion.py tests/test_cv_files.py tests/test_cv_processing.py tests/test_cv_documents.py tests/test_health.py`. Expected cases include valid PDF/DOCX and pasted CV completion; pending/processing/success/failure responses; empty lists; pagination; duplicate and concurrent retry handling; foreign document reads/retries; missing candidate; invalid credentials; oversized, spoofed, encrypted, corrupt, compressed-bomb, and textless files; storage/database/Redis outages; duplicate delivery; stale-worker completion; lease recovery; and absence of sensitive text in errors/logs. Assert public health still works without database, Redis, storage, or Auth0 configuration.

7. **Validate committed persistence and the real processing boundary.** Extend `tests/test_api_postgresql.py` for owned documents, job intent, duplicate uploads, retries, concurrent claims, and migration-backed constraints. Run `.venv/bin/python tools/test_postgresql.py` with Docker available; expected: fresh migrations and the complete suite succeed against an isolated database. Add a focused proposed `tools/test_ingestion.py` runner reusing existing isolation/cleanup conventions, plus opt-in `tests/test_ingestion_integration.py`. Run `.venv/bin/python tools/test_ingestion.py` to provision disposable PostgreSQL, Redis, and S3-compatible storage, migrate, start real API/dispatcher/worker processes, and run the integrated ingestion tests. Expected: authenticated upload → committed pending work → background extraction → owned success/text; failure → explicit retry → success; queue interruption after acceptance → eventual processing after recovery; worker termination → lease recovery; and clean removal of only test-created resources. Use generated JWT signing keys and synthetic documents, not live Auth0 or personal CVs. Ensure service-dependent tests skip explicitly outside this runner.

8. **Finish regression and documentation checks.** Run `.venv/bin/python -m pytest -q`, `.venv/bin/ruff check app tests alembic tools`, `.venv/bin/python -m pip check`, `.venv/bin/python tools/project_advisor.py check`, and `git diff --check`. Update README API/startup instructions, database migration guidance, architecture implementation notes, project state, and decisions. Record actual outcomes, skipped checks, and environment blockers; all results above are future expectations, not claims that validation has run.

## 5. Relevant files

## Existing files to inspect and extend
- `app/main.py`: protected route registration and existing receipt contract.
- `app/ingestion/__init__.py`, `dependencies.py`, `schemas.py`, `service.py`: current intake, deduplication, lazy persistence, and privacy-safe validation.
- `app/candidates/service.py`, `app/identity/dependencies.py`: ownership and authentication boundaries to reuse.
- `app/db/models.py`, `app/db/enums.py`, `app/db/session.py`: document state, proposed durable job persistence, and dedicated sessions.
- `alembic/versions/20260830_0001_initial_prepbuddy_schema.py` and `20261024_0002_one_candidate_per_user.py`: inspect and preserve unchanged.
- `pyproject.toml`, `compose.yaml`, `compose.test.yaml`: dependencies and opt-in Redis/object-storage configuration; preserve existing PostgreSQL settings and volumes.
- `tests/test_cv_ingestion.py`, `tests/test_api_postgresql.py`, `tests/test_database_metadata.py`, `tests/test_health.py`, `tests/test_postgresql_runner.py`, `tools/test_postgresql.py`: regression coverage and isolated-service conventions. Some contents were omitted from this context.
- `README.md`, `docs/architecture.md`, `docs/database.md`, `.ai/project-state.md`, `.ai/decisions.md`, `AGENTS.md`: contracts, sequencing, evidence, and contributor requirements.

## Proposed new files
- `app/ingestion/storage.py`, `parsers.py`, `processing.py`, `jobs.py`, `settings.py`: small provider interfaces/adapters, bounded extraction, state transitions, durable dispatch, and lazy configuration.
- `app/worker.py`: worker and dispatcher CLI entry points shared with the API's application code.
- A new migration under `alembic/versions/` for durable ingestion jobs and any strictly necessary document metadata.
- `tests/test_cv_files.py`, `tests/test_cv_processing.py`, `tests/test_cv_documents.py`, `tests/test_ingestion_integration.py`: complete behavior and recovery checks.
- `tests/fixtures/cv/`: small synthetic, nonpersonal parser fixtures.
- `tools/test_ingestion.py`: disposable full-ingestion integration orchestration.

Names are proposed; inspect existing conventions before final placement. Avoid introducing general-purpose workflow machinery beyond CV ingestion.

## 6. Coding-agent instructions

Implement the entire durable CV ingestion milestone, not just upload or a queue stub. Preserve existing files, migrations, candidate ownership behavior, pasted-CV canonical hashes, authentication semantics, and database-independent liveness. Follow `AGENTS.md` and inspect all omitted files before changing related code.

Keep HTTP transport, persistence, parsing, storage, and queue adapters separated within the modular monolith. Load configuration and external clients lazily. Use real S3-compatible and Redis-backed adapters for the executable workflow; test doubles are for deterministic tests, not substitutes for production paths. Do not enqueue raw CV text or credentials. Do not make extraction run synchronously in the API process or rely on FastAPI in-process background tasks for durability.

Adopt or explicitly reconcile the proposed contracts and limits, documenting any evidence-based change. Use a new migration for schema changes and maintain model/migration/test agreement. Design transaction boundaries and stale-job fencing before implementing retries. Make recovery cover both newly accepted work and existing pending pasted CVs. Treat the database as authoritative and Redis dispatch as repeatable.

Use private storage, opaque keys, restricted parser execution, bounded resource use, generic public errors, and synthetic fixtures. Never log document contents, SQL parameters containing them, tokens, storage credentials, or unredacted parser exceptions. Preserve development `.env` and all persistent volumes. Run only isolated database/integration tests; do not inspect live candidate data.

Execute the ordered validation commands and update implementation status only after observing results. If Docker or another prerequisite is unavailable, complete all independent work, report precisely which integrated checks remain unverified, and do not claim successful end-to-end delivery. Do not invoke the advisor's external `next` request merely to validate this implementation.

## 7. Definition of done

## Observable acceptance criteria
- An authenticated candidate can upload a bounded PDF/DOCX or submit pasted text and receive the documented 202 receipt only after source evidence and durable processing intent are committed.
- Original uploaded bytes are stored privately. Duplicate binary uploads return 409 for the same candidate, while existing canonical pasted-text duplicate behavior remains unchanged. Different candidates remain independent.
- Real separate dispatcher and worker processes extract text through Redis-backed jobs. Successful document detail exposes usable text; profiles, taxonomy mappings, and plans are not created.
- Document list/detail APIs represent empty, pending, processing, succeeded, and failed states consistently. Foreign resources are indistinguishable from missing resources, and every read/write uses authenticated ownership.
- Invalid, excessive, unsupported, encrypted, malformed, or textless files fail according to documented contracts without leaking document content or internal exceptions.
- Accepted jobs survive queue outages, worker interruption, duplicate dispatch, and repeated delivery. Recovery eventually completes or reaches a safe terminal failure; stale workers cannot overwrite newer attempts.
- Explicit retry atomically resets failed work and cannot create concurrent active attempts. Existing pending pasted CVs can be processed after migration without resubmission.
- New migrations preserve existing records; existing candidate/authentication behavior and configuration-free `/health` continue to pass regression checks.
- Documentation states supported formats, limits, hash semantics, extraction-only success, startup commands, retry behavior, and deferred features.

## Expected validation evidence
Focused tests, the full regression suite, lint, dependency checks, migration-backed PostgreSQL tests, and the disposable real-service ingestion flow are expected to pass. Integration evidence must include upload-to-text completion, two-user isolation, failure/retry, queue recovery, and worker recovery. These are acceptance expectations for future execution; no tests were executed while preparing this plan. Any unavailable real-service validation remains explicitly unverified.
