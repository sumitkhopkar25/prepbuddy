# Next implementation milestone

Generated: 2026-12-23T18:03:50+00:00 | Model: gpt-6.2-sol

## 1. Current project state

## Implemented
- PrepBuddy has Auth0-backed local identity, one candidate per user, durable CV ingestion, and a browser flow for reviewing and confirming evidence-backed candidate profiles. A confirmed snapshot becomes active without replacing its history; generating or reviewing a draft does not change the active profile. See `README.md#candidate-profile-onboarding`, `docs/database.md#candidate-profile-persistence`, and `web/app/profiles/`.
- The supplied Git status is clean. Merge `76be85f` includes `69e8a77`, the CV-to-profile onboarding implementation. `.ai/project-state.md` reports 382 passing tests in the latest PostgreSQL run, seven separately passing service integration tests, and six passing Chromium scenarios. These are historical results, not checks run for this plan.

## Remaining gap and evidence limits
- `docs/architecture.md` §15 and `.ai/project-state.md` identify target-role selection and baseline evaluation as the next unimplemented workflow. `docs/database.md` lists `candidate_target_roles`, the taxonomy tables, and `fit_evaluations`, which supports exactly one target per row. Those tables are schema evidence, not evidence of working endpoints, populated taxonomy data, or scoring behavior.
- The current ORM models, initial migration, profile routes and services, and web proxy implementation were omitted from the supplied file contents. Inspect them before finalizing persistence and routing. No live database, ESCO release artifact, or current test-service availability was verified.

## 2. Next milestone

## Completed outcome: target direction and a baseline roadmap before the first job description
After confirming a CV profile, a candidate can choose or revise up to three technology role directions, or explicitly choose **Not sure yet**. For selected roles, they can generate and revisit a baseline comparison that explains what their confirmed profile demonstrates, what remains unverified, and what to prepare first. The app detects an outdated result when the active profile or target direction changes and lets the candidate refresh it.

## In scope
- A small, reviewed, release-pinned ESCO-backed occupation catalog for technology roles, with stable occupation identifiers and versioned PrepBuddy criteria for each role. Product-facing names can differ from official occupation labels; document the mapping. Provide an offline runtime and a repeatable load path. Keep catalog loading distinct from candidate data.
- Owned target-direction persistence, including the distinction between not configured, selected roles, and explicitly undecided. Keep target direction on the same candidate across CV uploads and profile revisions.
- Deterministic, versioned target-role evaluation from the active confirmed snapshot, with a score breakdown, evidence and unknowns, and a short ordered roadmap. Persist results with their exact inputs and policy versions; never overwrite an earlier result. The undecided flow offers role exploration without assigning a target or fabricating a score.
- A complete authenticated **Target direction** page reachable after confirmation and from navigation, plus the API, migration or seed tooling where needed, and integration tests.

## Proposed HTTP contracts
| Method and path | Behavior |
| --- | --- |
| `GET /taxonomy/target-roles` | Return the bounded MVP catalog with stable IDs, display labels, descriptions, and catalog revision. No candidate is required; use the existing authenticated API boundary. |
| `GET /candidates/me/target-direction` | Return mode (`UNCONFIGURED`, `SELECTED`, or `UNDECIDED`), selected role IDs and labels, and the current preference revision. |
| `PUT /candidates/me/target-direction` | Replace the whole direction with `SELECTED` and 1–3 distinct supported IDs, or `UNDECIDED` and no IDs. Require the observed preference revision. Return `200` with the saved direction; an identical replay returns the saved direction without advancing the revision, while a differing stale write returns `409`. Return a redacted `422` for invalid combinations or unsupported IDs. |
| `GET /candidates/me/baseline` | Return `NO_ACTIVE_PROFILE`, `NO_DIRECTION`, `UNDECIDED`, `NOT_GENERATED`, `CURRENT`, or `STALE`. Include the current input identifiers the client needs for generation when eligible. Return scores and roadmap as current only when the saved input versions match; for a stale result, return a refresh prompt rather than presenting old scores as current. This read does not generate results. |
| `POST /candidates/me/baseline` | Generate for the observed active profile ID and direction revision. Return `201` for a newly committed baseline and `200` if the current inputs already have a result. Return `409` when the profile or direction changed, no active confirmed profile exists, or there are no selected roles. Return the same baseline payload shape as the read. |

Candidate-scoped routes derive ownership from the authenticated user and return `404` when no candidate exists. Keep the existing `401` Bearer challenge and sanitized `503` service failures. Accept no client-supplied owner IDs, scores, evidence, or policy versions.

## Material deferrals
Full ESCO occupation import and skill normalization, inferred target recommendations, job intake and job fit, embeddings, and dynamic clustering are later work. The baseline roadmap is a read-only set of preparation priorities, not an active weekly plan: task tracking, plan versions and locks, approval, and scheduled refresh stay in the planning milestones. No new LLM, Redis job, or external runtime request is needed for this bounded workflow.

## 3. Reasoning

## Why this is next
`docs/architecture.md` §15 puts target-role selection and baseline evaluation immediately after profile confirmation and before job-profile extraction. The CV-first workflow in `README.md` promises useful guidance with zero job descriptions. Onboarding now supplies the candidate evidence, but without role criteria and evaluation, a confirmed profile remains a record of past experience rather than a preparation starting point.

## Why these changes belong together
A role picker alone saves intent without delivering guidance. A score without a chosen direction has no useful comparison target. A roadmap without input lineage can quietly become outdated after a new CV is confirmed. The catalog, preference, evaluation, and browser experience together let a candidate choose a direction, see why particular gaps matter, and refresh the result when their inputs change. Scoring at most three roles against bounded local data is suitable for synchronous execution; asynchronous infrastructure is reserved for slow work.

## Scope decisions and uncertainties
- The architecture names ESCO as the cold-start foundation, while `.ai/project-state.md` defers full ESCO mapping. Use a verifiable subset for occupation identity and label PrepBuddy-authored criteria separately. Do not imply that those criteria are official ESCO requirements or that the roadmap is a market-derived cluster. If release data or redistribution terms cannot be verified, build the local importer, seed validation, evaluator, and UI with clearly synthetic fixtures; report production catalog verification as outstanding rather than inventing mappings.
- `docs/architecture.md` §9 defines five weighted dimensions. Confirmed CV fields do not necessarily establish skill depth or interview readiness. Report missing signals as unknown, make the evidence coverage visible, and label the score as demonstrated readiness rather than hiring probability. Inspect actual profile fields and provenance before finalizing what counts in each dimension.
- The schema summary does not establish whether the existing target-role entities can preserve evaluation lineage after a selection is removed, or whether fit rows already carry the required input identity. Resolve that by inspecting the ORM and migrations; add only the missing persistence. Docker availability affects verification, not implementation.

## 4. Tasks

1. **Inspect contracts and run a baseline.** Read `AGENTS.md`, `web/AGENTS.md`, `docs/database.md`, the omitted ORM and initial migration, profile confirmation and its candidate-row lock, and the browser proxy allowlist. Confirm actual profile fields, evidence provenance, target-role/fit foreign keys, and the supported route conventions. With Python 3.12+ and Node 24, run `.venv/bin/python -m pip install -e '.[dev]'`, `.venv/bin/python -m pytest -q`, and `npm --prefix web ci`. Expect existing tests to pass with explicitly reported service-dependent skips; do not use historical counts as targets.
2. **Deliver the role catalog and rubric.** Verify the ESCO release, reuse terms, and each curated occupation mapping. Record stable identifiers, release provenance, and repeatable installation in `docs/database.md`. Keep the tested runtime offline: use a checked-in versioned artifact if permitted, or a documented local-artifact import. Validate unique supported IDs, complete rubric coverage, and repeatable loading; a missing or invalid catalog must fail clearly, not appear as a valid empty catalog. Keep scenarios and fixtures synthetic.
3. **Persist direction and baseline lineage.** Reuse the existing target-role, taxonomy, and fit tables where their constraints fit. Model preference revision and explicit undecided state, and make every evaluation group identifiable by candidate, active profile version, direction revision, catalog revision, and scoring policy version. Snapshot enough role and explanation data to interpret historical results after role edits or catalog changes; do not delete target rows referenced by history. Preserve old data and migrations; add an additive Alembic revision after `20261214_0004` if needed. Serialize preference updates and baseline generation with the existing candidate-row lock or an equivalent verified boundary; use a database uniqueness constraint for replay/concurrent generation and commit a complete comparison and roadmap atomically. Use a fresh read or a consistent snapshot so the baseline read cannot pair a result with a different direction or active profile.
4. **Implement the deterministic evaluator.** Use §9's maxima: skills 40, experience 20, seniority 15, project proof 15, and interview readiness 10. Document what qualifies for credit, how contributions are rounded, and how unknowns affect the result. Do not renormalize away unassessed dimensions; show coverage alongside the demonstrated score. Use simple, explicit local label matching; distinguish a verified excerpt from a user-entered correction and presence from demonstrated depth. Missing evidence is not proof of inability. Give each role a traceable breakdown and an ordered list of practical next actions tied to the most important gaps or evidence to verify. Keep ordering and ties deterministic, and do not invent a generic interview-readiness score when the profile provides no basis for it.
5. **Implement the full API and browser flow.** Register all five proposed routes with lazy persistence and privacy-safe validation. Under the same-origin proxy, allow only the required methods and paths and preserve its authentication, origin checks, and existing upload behavior. Build `/target-direction` with catalog browsing, a 1–3 role selection form, **Not sure yet**, save/edit controls, confirmation and sign-in links as appropriate, and clear loading, not-configured, no-profile, undecided, not-generated, generating, current, and stale states. Compare roles with breakdowns and evidence labels, and show the roadmap without implying an active plan. Offer retries on load, save, and generation failures; on a stale write or generation conflict, reload authoritative state and keep unsaved selections available for review. Do not require target selection to finish CV confirmation.
6. **Exercise service and persistence boundaries.** Add `tests/test_target_direction.py` and `tests/test_baseline_evaluation.py`. Run `.venv/bin/python -m pytest -q tests/test_target_direction.py tests/test_baseline_evaluation.py tests/test_candidate_profiles.py tests/test_candidate_retrieval.py tests/test_identity.py tests/test_health.py`, then `.venv/bin/python -m pytest -q`. Expect deterministic totals, explicit unknowns, a useful undecided screen state, redacted invalid bodies, correct auth and no-candidate responses, ownership isolation, stale-state detection, safe replay, rollback on failure, and unchanged liveness. Add real HTTP/PostgreSQL checks to `tests/test_api_postgresql.py` and run `.venv/bin/python tools/test_postgresql.py` with Docker. Expect a fresh upgrade to head, upgrade preservation checks if there is a migration, and committed results verified in independent sessions. Exercise two users with different profiles, concurrent preference writes, duplicate generation, and a profile confirmation racing with generation. If Docker is unavailable, follow `docs/database.md` for an explicitly isolated database; otherwise report PostgreSQL verification as outstanding.
7. **Exercise the browser and close out.** With the fixture-based Playwright setup, install Chromium if needed using `npm --prefix web exec -- playwright install --with-deps chromium`, then run `npm --prefix web run build` and `npm --prefix web run test:e2e`. Expect confirmation → target selection → comparison and roadmap → reload persistence, plus undecided → later selection, preference edits, stale profile refresh, and failed request recovery. Run existing onboarding scenarios unchanged. Run `.venv/bin/ruff check app tests alembic tools`, `.venv/bin/python -m pip check`, `.venv/bin/python tools/project_advisor.py check`, and `git diff --check`. Update contracts, setup, rubric limits, decisions, and project state using observed results only.

## 5. Relevant files

## Existing files to inspect or extend
- `AGENTS.md`, `web/AGENTS.md`, `README.md`, `docs/architecture.md`, `docs/database.md`, `.ai/project-state.md`, `.ai/decisions.md`: product sequence, contributor guidance, scoring, persistence, and status.
- `app/db/models.py`, `app/db/enums.py`, `app/db/session.py`, `alembic/versions/20260830_0001_initial_prepbuddy_schema.py`, and `alembic/versions/20261214_0004_profile_extraction.py`: inspect actual schema and lineage, and preserve existing migrations.
- `app/main.py`, `app/candidates/service.py`, `app/identity/dependencies.py`, `app/profiles/routes.py`, and `app/profiles/service.py`: route registration, authenticated ownership, active profile lookup, and confirmation locking.
- `web/app/onboarding.tsx`, `web/app/navigation.tsx`, `web/app/profiles/`, `web/app/api/prep/[...segments]/route.ts`, and `web/lib/api.ts`: entry points, signed-in navigation, authenticated proxy, and request handling.
- `tests/test_api_postgresql.py`, `tests/test_database_metadata.py`, `tests/test_candidate_profiles.py`, `tests/test_health.py`, `tools/test_postgresql.py`, and `web/tests/onboarding.spec.ts`: persistence, migration, profile/liveness regression, and test harness conventions.

## Proposed additions
- `app/taxonomy/` for the catalog and its versioned data or importer; `app/target_roles/` for preferences and HTTP transport; `app/scoring/` for the baseline policy, explanation, and result persistence. Confirm names against local conventions before adding files.
- One new Alembic revision if schema inspection shows that revision, provenance, or replay constraints are missing.
- `web/app/target-direction/page.tsx` and supporting components, plus `web/tests/target-direction.spec.ts`.
- `tests/test_target_direction.py` and `tests/test_baseline_evaluation.py`, with synthetic catalog and candidate fixtures.

## 6. Coding-agent instructions

Implement the entire zero-job workflow, not a standalone selector or score endpoint. Preserve existing files and migrations, current authentication and candidate ownership semantics, configuration-free `/health`, and CV/profile processing and confirmation. Keep catalog lookup, deterministic scoring, HTTP transport, and persistence separate within the modular monolith. Inspect omitted files rather than assuming their columns or conventions. Resolve any conflict with accepted architecture using concrete repository evidence; document the smallest necessary change in `.ai/decisions.md`.

Use the authenticated ownership root for every candidate query. Evaluate only the active confirmed snapshot, distinguish verified from user-supplied facts, and never send CV data to a new provider for this milestone. Keep secrets, raw documents, and private evidence out of logs and fixtures. Materialize responses inside their session boundary. Treat catalog and scoring versions as reproducible inputs, and ensure concurrent work cannot leave partial or duplicate results or expose an old result as current.

Run the focused, full, isolated PostgreSQL, and browser checks. Use neither the development database nor real CVs or credentials for tests. Record exact passes, skips, and blockers; do not claim live provider or deployment verification from synthetic tests. Do not send repository context to the external advisor to validate the change.

## 7. Definition of done

## Observable acceptance
- From a confirmed profile, a signed-in candidate can open Target direction, select one to three supported roles or choose **Not sure yet**, save, reload, and edit. Candidates without an active profile get a clear next step; undecided candidates see role exploration without arbitrary scores.
- For selected roles and zero job descriptions, explicit generation returns a persisted comparison and prioritized roadmap. Each result shows what drove the score, what is unknown, and which action follows from which gap. The same inputs reproduce the same explanation and roadmap; an identical request does not create another result.
- Changing the selected roles or confirming a different profile marks the old result stale rather than silently reusing it or overwriting it. Refresh generates from the new inputs. Concurrent requests cannot commit half a comparison or duplicate a result, and history remains attributable to its original inputs.
- The browser recovers from validation, stale-state, authentication, and temporary service errors without presenting misleading scores. Two-user tests demonstrate isolation; invalid inputs expose no submitted content. CV ingestion, draft review, profile confirmation, and public liveness retain their existing behavior.
- The role catalog is reproducible and sourced, the five API contracts and rubric are documented, and deferred job, taxonomy, clustering, and plan capabilities are not presented as implemented.

## Expected validation
Focused and full pytest runs, lint and dependency checks, isolated PostgreSQL migration and HTTP checks, and a production web build with Chromium tests are expected to pass. No checks were run for this plan; unavailable service or artifact checks must be reported explicitly as unverified.
