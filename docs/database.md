# Database architecture

PrepBuddy uses PostgreSQL as its system of record and `pgvector` for job-profile
embeddings. The schema is implemented with SQLAlchemy 2.x and managed by Alembic.

## Design principles

- Candidate, job, cluster, fit, and plan history is preserved rather than overwritten.
- Raw evidence is separated from structured interpretation and recommendations.
- Frequently queried skills and cluster membership are relational; flexible AI output and
  explanations use JSONB.
- Active versions are protected by partial unique indexes.
- Plan changes are proposed separately and require acceptance before a new plan version is
  activated.
- All ownership roots lead back to a candidate and user. API authorization must still scope
  every query to the authenticated user.

## Schema areas

| Area | Main tables |
| --- | --- |
| Identity | `users`, `candidates`, `candidate_target_roles` |
| Taxonomy | `taxonomy_occupations`, `taxonomy_skills`, `taxonomy_occupation_skills`, `skill_aliases` |
| Source and provenance | `source_documents`, `cv_ingestion_jobs`, `extraction_runs`, `profile_extraction_jobs`, `evidence_references`, `user_corrections` |
| Candidate profile | `candidate_profile_versions`, `candidate_skills` |
| Job profiles | `job_descriptions`, `job_profile_versions`, profile detail tables |
| Clustering | `clustering_runs`, `clusters`, `cluster_versions`, `cluster_memberships`, `cluster_skill_summaries` |
| Evaluation | `baseline_evaluations`, `fit_evaluations` |
| Market signals | `market_signal_snapshots`, `market_signals` |
| Planning | `prep_plans`, `prep_plan_versions`, `prep_tasks`, `plan_change_proposals` |

`fit_evaluations` supports exactly one target per row: a target role, an individual job,
or a cluster. PostgreSQL enforces this with a check constraint.

## Candidate ownership

The MVP allows a user to own zero or one candidate. Each candidate must belong to
exactly one user through the non-null `candidates.user_id` foreign key to `users.id`.
The `uq_candidates_user_id` unique constraint enforces the per-user limit, including
concurrent inserts. A user may exist before candidate onboarding is complete.

The constraint includes soft-deleted records (`deleted_at IS NOT NULL`): retaining
a deleted candidate does not release its user's slot for another candidate. Updating
a CV or target direction uses the same candidate; profile history belongs in
`candidate_profile_versions`, which separately permits only one active version.
Deletion/restoration API behavior and career-coach access remain planned.

Migration `20261024_0002` adds this constraint after the initial schema. It takes an
exclusive table lock for the transaction, checks for duplicate owners, and aborts
with a generic error if any exist, including soft-deleted duplicates. It does not
delete, merge, or reassign records. Resolve duplicates deliberately before retrying;
the check does not output user IDs or candidate contents. Downgrading to
`20260830_0001` removes only the new unique constraint and preserves candidate data
and the existing ownership index. Keep the initial migration unchanged.

## CV ingestion persistence

Migration `20261201_0003` adds `cv_ingestion_jobs`, a cascading one-to-one
foreign key from the job to its source document, and indexes for dispatch, lease
recovery, recent-document listing, and original-file lookup. It creates a job
for each valid pending pasted CV while preserving source IDs, statuses, and
hashes. Stop the previous API version before applying the migration so all new
submissions use durable processing. Apply the migration before starting the API,
dispatcher, and worker. The migration is forward-only because the job rows
contain recovery state for accepted CVs.

Each acceptance commits a `PENDING` source document and available job together.
File uploads stage the document in that transaction and put the original into a
private bucket before commit. PostgreSQL uniqueness arbitrates duplicate
submissions before the second object write. An advisory transaction lock
coordinates object writes and cleanup for a key. After a failed commit,
cleanup checks for a committed reference before deleting. Ambiguous writes and
crashes can leave older unreferenced objects for reconciliation.

Run the bounded reconciler from the project root with the worker's database and
object-storage configuration.

```bash
.venv/bin/python -m app.worker reconcile
```

It checks one page of up to 100 keys under `cv/originals/`, limits deletion to
unreferenced app-generated keys at least one hour old, and reports `deleted` and
`next_cursor` as JSON. Pass a non-null cursor with `--cursor` to check the next
page. Use a private bucket dedicated to PrepBuddy originals.

PostgreSQL controls dispatch timing, attempts, leases, completion, and safe
failure codes. A dispatch reservation commits before publication to Redis. An
unclaimed ticket is eligible to dispatch again after 15 seconds by default. A
worker claims a job for 90 seconds by default and commits the claim before
reading file contents. A completion requires the active generation, attempt,
and lease. Expired claims share the three-attempt transient recovery policy.
Explicit retry increments the generation and resets the attempt count. The
document's status and final text commit with the corresponding job transition.

## Candidate profile persistence

Migration `20261214_0004` adds `profile_extraction_jobs`, nullable extraction
revision and authorization metadata, and confirmation lineage. Existing extraction
runs and versions are preserved. Apply it before deploying the updated API,
dispatcher, and profile worker. The migration is forward-only because the new
columns and table contain accepted jobs and confirmation history.

A generation request commits the job, its run, and the explicit authorization
timestamp together. A unique constraint on source document and revision makes
concurrent requests idempotent. The revision is derived from the provider, model,
prompt version, and schema version. The worker checks that revision before
sending text. A request using a newer configured revision can create a separate run.

The Redis ticket contains the run ID, generation, and attempt. PostgreSQL owns
status and redelivery. A worker claims a 165-second lease and bounds the provider
subprocess to 120 seconds, including connection setup and the full response.
The remaining 45 seconds cover local work such as verifying evidence and saving
the draft. A worker that stops mid-request may hold the lease until it expires.
Expirations and transient provider failures share the
three-attempt policy with five- and ten-second backoff. Explicit retry increments
the generation. A completion requires a current generation, matching attempt, and
valid lease. Successful runs commit the draft, skills, and references together.
CV ingestion status is independent of profile retries.

Draft allocation and confirmation serialize on the candidate row. Confirmation
requires the observed active version and records a single confirmed snapshot per
draft. A duplicate with the same validated request fields and observed version
returns that snapshot even after replacement. Skill and evidence provenance follow
unchanged claims. Corrections record old and new values on the new snapshot and
mark new or changed skills as user-sourced. The partial unique index enforces one
active snapshot per candidate. Historical fields are read without applying current
draft limits. The reader checks stored excerpts against the source and omits
evidence that fails current verification.

## Target role catalog

This service uses the [ESCO classification](https://esco.ec.europa.eu/en) of
the European Commission. The Commission's [reuse conditions](https://esco.ec.europa.eu/en/about-esco/faq)
require acknowledgement and identification of adaptations. The [local catalog](../app/taxonomy/roles_v1.json)
uses a subset of the English v1.2.0 classification. Only the occupation identifiers
and preferred labels come from ESCO. PrepBuddy defines its display names, descriptions,
skills, title matches, reference years, projects and exercises.

| PrepBuddy direction | ESCO preferred label | Stable occupation ID |
| --- | --- | --- |
| Backend Engineer | software developer | [f2b15a0e-e65a-438a-affb-29b9d50b77d1](https://ec.europa.eu/esco/api/resource/occupation?language=en&uri=http%3A%2F%2Fdata.europa.eu%2Fesco%2Foccupation%2Ff2b15a0e-e65a-438a-affb-29b9d50b77d1&selectedVersion=v1.2.0) |
| Senior Full-Stack Engineer | web developer | [c40a2919-48a9-40ea-b506-1f34f693496d](https://ec.europa.eu/esco/api/resource/occupation?language=en&uri=http%3A%2F%2Fdata.europa.eu%2Fesco%2Foccupation%2Fc40a2919-48a9-40ea-b506-1f34f693496d&selectedVersion=v1.2.0) |
| AI Product Engineer | artificial intelligence engineer | [35553663-deab-4d9a-bf22-15c1625d28e8](https://ec.europa.eu/esco/api/resource/occupation?language=en&uri=http%3A%2F%2Fdata.europa.eu%2Fesco%2Foccupation%2F35553663-deab-4d9a-bf22-15c1625d28e8&selectedVersion=v1.2.0) |
| Platform Engineer | cloud engineer | [349ee6f6-c295-4c38-9b98-48765b55280e](https://ec.europa.eu/esco/api/resource/occupation?language=en&uri=http%3A%2F%2Fdata.europa.eu%2Fesco%2Foccupation%2F349ee6f6-c295-4c38-9b98-48765b55280e&selectedVersion=v1.2.0) |
| Data Engineer | data engineer | [2079755f-d809-49e6-8037-4de6180e54c0](https://ec.europa.eu/esco/api/resource/occupation?language=en&uri=http%3A%2F%2Fdata.europa.eu%2Fesco%2Foccupation%2F2079755f-d809-49e6-8037-4de6180e54c0&selectedVersion=v1.2.0) |

The links query the [versioned Commission API](https://esco.ec.europa.eu/en/use-esco/use-esco-services-api/esco-web-service-api)
with `selectedVersion=v1.2.0`. The external URI is
`http://data.europa.eu/esco/occupation/{id}`. The user-facing ID is its UUID
suffix. Internal UUIDs may differ across databases.

After migration, run `.venv/bin/python -m app.taxonomy.seed` before serving the
new routes. The offline installer validates the five roles and four distinct
criteria per role, inserts missing ESCO occupations in one transaction and checks
the preferred labels. Reruns preserve existing IDs and leave candidate records
untouched. An invalid artifact or mismatched label fails installation. Requests
fail with 503 for missing or inconsistent catalog data. Inspect the seeded
occupations and installed artifact before retrying. No request seeds the database.

## Target direction persistence

Migration `20261224_0005` adds `direction_mode` and `direction_revision` to
`candidates`. Existing candidates start unconfigured at revision 0. No earlier
rows are deleted and no preferences are inferred from free text. Saving an
explicit selection or undecided choice advances the revision only when the
choice changes. Catalog order determines display order. Target rows in
`candidate_target_roles` are linked by occupation and deactivated on removal.
Deleting them would cascade to earlier fits.

Reads and writes lock the authenticated candidate row before observing the
direction and active profile. This uses the same transaction boundary as
profile confirmation. A direction save succeeds if it uses the current revision
or repeats the saved choice. Only a different choice submitted with a stale
revision triggers a direction conflict. The read-only status endpoint never
evaluates the profile. Preparing another draft leaves a baseline current.

Each `baseline_evaluations` row records the roadmap and a unique combination of
candidate, profile version, preference revision, catalog revision and scoring
policy version. The catalog revision is the SHA-256 digest of the validated
catalog JSON including ordered criteria. Change the policy version for scoring
rule changes. The nullable `fit_evaluations.baseline_id` preserves previous fits
and allows future job and cluster targets. Each baseline can have only one fit
per target. Generation commits all fits and the roadmap together. Each fit
retains its own version, numeric scores, role criteria, explanation, field
references and provenance. The evidence pointers lead to the immutable profile
without copying CV excerpts. Only a complete match on current inputs is returned
as current. This migration is forward-only to retain the new history.

## Local setup

Set `DATABASE_URL` in the project-root `.env` file (ignored by Git). For the
local PostgreSQL service, use:

```dotenv
DATABASE_URL=postgresql+psycopg://prepbuddy:prepbuddy@localhost:5432/prepbuddy
POSTGRES_DB=prepbuddy
POSTGRES_USER=prepbuddy
POSTGRES_PASSWORD=prepbuddy
```

These are example local development values. The application requires `DATABASE_URL`
from `.env` or the process environment; there is no credential fallback in source.
Keep its database name, username, and password consistent with the `POSTGRES_*`
values used by Docker Compose. URL-encode special characters in URL credentials.
Docker publishes PostgreSQL only on `127.0.0.1`, so other machines cannot connect
through the host's network interfaces. The URL's `localhost` only controls where
the application connects; it does not control where PostgreSQL accepts connections.

The `POSTGRES_*` values initialize a new database volume. Changing them does not
change credentials in an existing database; update the database role separately
if rotating credentials, preserving the existing volume.

From the project root, start PostgreSQL and apply the migration:

```bash
docker compose up -d postgres
alembic upgrade head
python -m app.taxonomy.seed
```

The initial migration enables the `vector` extension. The configured embedding width is
1,536 dimensions in `app/db/models.py`; changing embedding providers to one with a different
width requires a migration.

To inspect SQL without connecting to a database:

```bash
alembic upgrade head --sql
```

## Automated PostgreSQL and API testing

With Python development dependencies installed and Docker Desktop running, execute
from the repository root:

```bash
.venv/bin/python tools/test_postgresql.py
```

On Windows/WSL, enable this distro in Docker Desktop under **Settings → Resources →
WSL Integration**, then apply the change. `docker version` must show both a client
and a server. See [Docker's WSL instructions](https://docs.docker.com/desktop/features/wsl/).

The runner uses `compose.test.yaml` to start a uniquely named PostgreSQL 16 + pgvector
container with a generated password, an automatically assigned loopback port, and
temporary in-memory storage. It waits for readiness, supplies `DATABASE_URL` and
`PREPBUDDY_TEST_DATABASE_URL` only to its child processes, applies `alembic upgrade
head`, loads the target catalog and runs the full pytest suite. It removes that run's container and network
on completion or failure. It does not change `.env`, the development Compose
service, or its database volume. Docker must remain available for cleanup; a
cleanup failure is reported as a failed run. The first run may download the image.

Pass pytest arguments to select tests, for example:

```bash
.venv/bin/python tools/test_postgresql.py -q tests/test_api_postgresql.py
```

`tests/test_api_postgresql.py` starts a real loopback Uvicorn server and exercises
HTTP authentication, persistent local-user resolution, missing candidate state,
candidate creation and retrieval, pasted CV intake, duplicate rejection under
concurrent requests, uploaded CV and job persistence, concurrent claims and
explicit retries, input validation, and two-user ownership isolation. The baseline
tests exercise competing preference writes, duplicate generation, a confirmation
race, atomic rollback, input changes and migration preservation. The suite verifies
committed data through independent PostgreSQL sessions and removes its generated
test users, candidates, and CV documents afterward.
JWT signatures and claims use the production validator with generated RSA keys;
only the Auth0 signing-key HTTP transport is replaced. This checks the implemented
backend flow with synthetic identity. The browser has separate fixture-based coverage.
Use [the live authentication procedure](authentication.md#5-sign-in-and-call-me-from-postman)
for that external-provider check.

### Using an existing isolated test database

Alternatively, provision a separate PostgreSQL database with pgvector available.
The migration account must be allowed to create the `vector` extension (or an
administrator must install it first). Export its URL in your terminal:

```bash
export PREPBUDDY_TEST_DATABASE_URL='postgresql+psycopg://TEST_USER:TEST_PASSWORD@127.0.0.1:5432/prepbuddy_test'
DATABASE_URL="$PREPBUDDY_TEST_DATABASE_URL" .venv/bin/python -m alembic upgrade head
DATABASE_URL="$PREPBUDDY_TEST_DATABASE_URL" .venv/bin/python -m app.taxonomy.seed
DATABASE_URL="$PREPBUDDY_TEST_DATABASE_URL" .venv/bin/python -m pytest -q
```

Replace the placeholders locally. The opt-in tests read the process environment;
adding `PREPBUDDY_TEST_DATABASE_URL` to `.env` alone does not enable them. Without
the exported variable, normal `python -m pytest -q` skips the PostgreSQL cases.
Use a database dedicated to automated tests: migrations change its schema and the
HTTP flow commits generated rows before cleanup. Existing service and constraint
tests use rollback transactions. The disposable runner handles this configuration
automatically and is the preferred local command.

## Automated CV ingestion testing

With Docker and development dependencies available, run the disposable
integration suite from the repository root.

```bash
.venv/bin/python tools/test_ingestion.py
```

The runner reuses the PostgreSQL setup and adds Redis and private SeaweedFS
storage on automatically allocated loopback ports. It generates storage
credentials and applies migrations to the disposable database. The opt-in tests
start real API, dispatcher, and worker processes and use generated JWTs and
synthetic files. They cover upload-to-text processing, two-user isolation,
private originals, explicit retry, Redis connection loss, and worker lease
recovery. The profile suite also runs the real profile worker with a deterministic
test extractor. It validates pasted and uploaded CVs through confirmation,
correction provenance, queue recovery, and concurrent replay against committed
database state. Cleanup removes only the per-run containers, network, and storage.
