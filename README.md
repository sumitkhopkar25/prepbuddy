# PrepBuddy

**PrepBuddy** is an AI-powered job preparation planner that helps candidates turn many job applications into a focused, realistic preparation roadmap.

Unlike traditional job trackers or resume-tailoring tools, PrepBuddy is designed around a core problem: candidates often apply to dozens of jobs at once, but they do not know which skills, projects, and interview topics deserve their limited preparation time.

PrepBuddy analyzes a candidate's CV, target role direction, and multiple job descriptions to identify repeated market patterns, group jobs into dynamic preparation clusters, evaluate the candidate's fit against those clusters, and generate a stable weekly preparation plan.

Existing tools often focus on:

- Resume tailoring
- Cover letter generation
- ATS keyword checks
- Job tracking
- Application autofill
- Generic interview practice

PrepBuddy focuses on a different problem:

> How can a candidate understand the repeated preparation patterns across many jobs and turn them into one focused execution roadmap?

The product helps answer questions such as:

- Which types of roles am I closest to?
- What skills are appearing repeatedly across my target jobs?
- Which gaps matter most for my current job search?
- Should I prepare differently for different branches of the same job domain?
- Which project should I build to improve my interview readiness?
- How do I avoid changing my preparation plan every time I add a new job description?

---

## Product Motivation

The motivation behind PrepBuddy is that job preparation is fragmented.

A candidate usually has:

- A CV in one place
- Job descriptions saved elsewhere
- A spreadsheet or Notion tracker
- Interview prep notes
- Coding practice plans
- System design topics
- Project ideas
- Follow-up reminders

But there is no single system that connects these pieces into a preparation strategy.

PrepBuddy identifies common role patterns and creates preparation clusters. The candidate then prepares for the clusters that matter most.

---

## Core Concept

PrepBuddy is based on four main objects:

```text
Candidate Profile
Job Profile
Cluster Profile
Prep Plan
```

### 1. Candidate Profile

Created from the user's CV and target role direction.

For the MVP, each user account owns at most one candidate: zero before onboarding
and one after candidate creation. Each candidate belongs to exactly one user.
Additional CV uploads, profile revisions, and target roles belong to that same
candidate. Candidate-profile history is stored as versions, with at most one active
version per candidate. Career-coach workflows remain a future enhancement.

It represents:

- Current role
- Years of experience
- Core skills
- Secondary skills
- Projects
- Domains
- Seniority signals
- Achievements
- Weak areas
- Target role direction

Example:

```json
{
  "current_role": "Software Development Engineer",
  "experience_years": 6,
  "core_skills": ["JavaScript", "Node.js", "SQL", "REST APIs"],
  "secondary_skills": ["CI/CD", "Linux", "Oracle APEX"],
  "target_direction": ["Senior Full-Stack Engineer", "AI Product Engineer"],
  "weak_signals": ["React depth", "AWS deployment", "LLM production experience"]
}
```

---

### 2. Job Profile

Created from each job description uploaded by the user.

It represents:

- Role title
- Seniority
- Required skills
- Nice-to-have skills
- Responsibilities
- Tools/platforms
- Domain
- Work style
- AI relevance
- Likely interview topics

Example:

```json
{
  "job_title": "Senior Full-Stack Engineer",
  "seniority": "Senior",
  "core_skills": ["React", "TypeScript", "Node.js", "PostgreSQL"],
  "secondary_skills": ["AWS", "Docker", "CI/CD"],
  "domain": "Enterprise SaaS",
  "responsibilities": ["build product features", "design APIs", "own delivery"],
  "interview_topics": ["API design", "React architecture", "system design"]
}
```

---

### 3. Cluster Profile

Created by grouping similar job profiles.

A cluster is not manually hardcoded. It is dynamically created from patterns found across the user's uploaded job descriptions. Only the initial clusters before a user has uploaded any jobs come from a base model called ESCO for the initial taxonomy.

Example cluster:

```json
{
  "cluster_name": "Senior Full-Stack TypeScript Roles",
  "jobs_count": 18,
  "required_skills": {
    "TypeScript": 16,
    "React": 15,
    "Node.js": 14,
    "PostgreSQL": 10,
    "AWS": 8
  },
  "common_responsibilities": [
    "build full-stack product features",
    "design APIs",
    "collaborate with product and design",
    "own delivery from design to deployment"
  ],
  "common_interview_topics": [
    "React architecture",
    "API design",
    "database schema design",
    "system design",
    "testing strategy"
  ],
  "confidence": "High"
}
```

---

### 4. Prep Plan

Created from the Candidate Profile and one or more Cluster Profiles.

It represents:

- Active weekly tasks
- Skill priorities
- Project tasks
- Practice topics
- Behavioural interview stories
- CV improvement suggestions
- Plan lock status
- Next refresh date

Example:

```json
{
  "plan_name": "Senior Full-Stack TypeScript Prep Plan",
  "duration_weeks": 4,
  "active_week": 1,
  "locked_until": "2026-07-19",
  "top_priorities": [
    "React architecture",
    "API design",
    "cloud deployment",
    "system design communication"
  ],
  "weekly_tasks": [
    "Build a React + TypeScript dashboard",
    "Create REST API endpoints with Node.js",
    "Deploy MVP to a cloud platform",
    "Prepare one ownership story for behavioural interviews"
  ]
}
```

---

## Recommended User Workflow

PrepBuddy should follow a CV-first workflow.

```text
Upload CV
   ↓
Confirm extracted profile
   ↓
Choose target role direction
   ↓
Get initial recommended role clusters
   ↓
Add job descriptions
   ↓
Jobs are converted into structured job profiles
   ↓
Similar jobs are grouped into dynamic prep clusters
   ↓
CV is evaluated against each cluster
   ↓
App creates a stable weekly preparation plan
```

---

## Why CV First?

The CV acts as the candidate's baseline profile.

Without a CV, the app can only say:

> This job requires React, Node.js, AWS, and system design.

With a CV, the app can say:

> You already have backend, database, and enterprise software experience, but you need stronger React, AWS deployment, and AI project proof for this cluster.

The core value is not just job description analysis. The core value is personalized fit analysis.

---

## Dynamic Prep Clustering

### What Is a Dynamic Prep Cluster?

A dynamic prep cluster is a group of similar job descriptions that share repeated preparation requirements.

Example:

```text
50 uploaded jobs
   ↓
18 jobs look like Full-Stack TypeScript roles
10 jobs look like Backend API roles
8 jobs look like AI Product Engineer roles
5 jobs look like Enterprise SaaS roles
```

Instead of creating 50 separate preparation plans, PrepBuddy creates 4–6 focused cluster-level plans.

---

## Where Do Clusters Come From?

Dynamic clusters come from the job descriptions uploaded by the user.

For each job, the app extracts structured signals:

- Skills
- Tools
- Responsibilities
- Seniority
- Domain
- Role family
- Interview topics
- Work style

Then it compares jobs based on similarity.

A possible similarity scoring model:

```text
Skill overlap: 40%
Responsibility overlap: 25%
Tools/platform overlap: 15%
Domain overlap: 10%
Seniority/interview depth: 10%
```

Jobs with high similarity are grouped into the same cluster.

---

## Predetermined Clusters vs Dynamic Clusters

PrepBuddy should not manually predetermine clusters for every possible profession. That would not scale.

Instead, it should use a hybrid approach:

1. Use a standard occupation and skills taxonomy for broad classification.
2. Dynamically generate preparation clusters from the user's actual job descriptions.

Potential taxonomy sources:

- ESCO: useful for Europe/Ireland-focused occupation and skills mapping
- O*NET: useful for detailed occupation, task, skill, and tool profiles
- ESCO/O*NET crosswalk: useful for interoperability between European and US occupation structures

The taxonomy provides a foundation. The user's uploaded jobs create the final prep clusters.

Example:

```text
Standard taxonomy occupation:
Software Developer

Dynamic prep clusters:
- Senior Full-Stack TypeScript Roles
- Backend API + Database Roles
- AI Product / LLM Application Roles
- Enterprise SaaS Workflow Roles
```

---

## CV Strength Evaluation

The CV should be evaluated at three levels.

### Level 1: Target Direction Fit

Before any job descriptions are added, the CV is evaluated against the user's target direction.

Example:

| Target Role | CV Strength |
|---|---:|
| Senior Full-Stack Engineer | 72% |
| Backend Engineer | 78% |
| AI Product Engineer | 48% |
| Platform Engineer | 45% |

This gives an initial recommendation.

---

### Level 2: Individual Job Fit

Each job description gets a lightweight fit score.

Example:

```text
This role is a 74% match.
Strong match: backend APIs, SQL, enterprise software
Weak match: React, AWS, distributed system design
```

This helps with resume tailoring and prioritization, but it should not create a full preparation plan by itself.

---

### Level 3: Cluster-Level Fit

This is the most important evaluation.

The CV is compared against the cluster profile created from many similar JDs.

Example:

| Dynamic Cluster | CV Strength | Main Gaps |
|---|---:|---|
| Backend API + Database Roles | 82% | cloud deployment, distributed systems |
| Senior Full-Stack TypeScript Roles | 68% | React depth, frontend architecture |
| AI Product / LLM Roles | 52% | RAG, evaluations, vector search, AI project proof |

This cluster-level fit drives the preparation plan.

---

## When Should a Preparation Plan Be Created?

The app should not create a full plan after only one job description. It should use staged planning.

```text
0 JDs:
CV-based baseline roadmap

1–4 JDs:
Job-level analysis only + early cluster hints

5–9 JDs:
Draft cluster plan with low/medium confidence

10–15 JDs:
First stable cluster-based preparation plan

15+ JDs:
Weekly refresh only, unless a major shift is detected
```

Recommended threshold for the first stable plan:

```text
10–15 job descriptions
```

This is enough to identify repeated patterns without delaying value too much.

---

## Preventing Constant Plan Changes

Dynamic clusters may update regularly as new jobs are added. However, the active preparation plan should not change every time a new JD is uploaded.

PrepBuddy should separate:

```text
Market Signals
```

from:

```text
Active Prep Plan
```

### Market Signals

These can update continuously.

Examples:

- React appeared in 65% of jobs this week.
- AWS appeared in 42% of jobs.
- LLM/RAG appeared in 18% of jobs.
- Kubernetes appears only in a small number of outlier roles.

### Active Prep Plan

This should remain stable long enough for the user to execute.

Recommended behavior:

- Lock weekly plans for 7 days.
- Refresh plans weekly.
- Do not rewrite active tasks unless a major shift is detected.
- Ask the user before applying major plan changes.

Example alert:

```text
7 of your latest jobs mention AWS deployment. Add AWS deployment to next week's plan?
```

---

## Plan Stability Rules

### Rule 1: Do not change the active weekly plan for minor signals

Example:

```text
One new JD mentions GraphQL.
```

This should not change the plan.

---

### Rule 2: Suggest updates only for major shifts

Example:

```text
12 of the latest 20 jobs mention Python/FastAPI, and the user is now applying heavily to backend Python roles.
```

The app can suggest a roadmap update.

---

### Rule 3: Use confidence levels

Example:

| Cluster | Jobs | Confidence | Plan Status |
|---|---:|---:|---|
| Senior Full-Stack TypeScript | 14 | High | Active plan |
| AI Product / LLM Apps | 5 | Medium | Secondary plan |
| Platform Engineering | 2 | Low | Watch only |

Only high-confidence clusters should drive the main preparation plan.

---

### Rule 4: Let the user control changes

The user should be able to:

- Merge clusters
- Split clusters
- Rename clusters
- Move jobs between clusters
- Mark clusters as low priority
- Accept or reject plan updates
- Lock the plan for a week

---

## Suggested MVP Scope

### MVP Goal

Build a working version that demonstrates the full product logic without trying to support every advanced feature.

### MVP Features

#### 1. CV Upload / Paste

- User uploads or pastes a CV.
- App extracts candidate profile.
- User can confirm or edit extracted details.

#### 2. Target Role Selection

User chooses target directions such as:

- Senior Full-Stack Engineer
- Backend Engineer
- AI Product Engineer
- Platform Engineer
- Data Engineer
- Not sure yet

#### 3. Job Description Input

- User pastes job descriptions.
- Each JD is converted into a structured job profile.

#### 4. Dynamic Clustering

- App groups similar jobs.
- App generates cluster names.
- App shows cluster confidence.

#### 5. Cluster-Level CV Evaluation

- App compares the candidate profile against each cluster.
- App identifies strengths and gaps.

#### 6. Preparation Plan Generation

- App creates a baseline plan after CV input.
- App creates a draft plan after 5+ JDs.
- App creates a stable plan after 10–15 JDs.

#### 7. Plan Locking

- Active plan is locked for 7 days.
- New JDs update market signals but do not automatically rewrite the plan.

#### 8. Dashboard

Dashboard should show:

- Active role clusters
- CV strength per cluster
- Top skill gaps
- Active weekly plan
- Market signal changes
- Recommended project tasks

---

## Possible Tech Stack

### Frontend

```text
React
TypeScript
Tailwind CSS
```

### Backend

```text
Node.js + NestJS
```

or

```text
Python + FastAPI
```

### Database

```text
PostgreSQL
```

Optional:

```text
pgvector
```

for embedding-based similarity search.

### AI Layer

Use an LLM for:

- CV parsing
- JD parsing
- Skill extraction
- Cluster naming
- Gap analysis
- Plan generation

Use embeddings for:

- JD similarity
- Cluster grouping
- Similar job retrieval

### Deployment

Potential options:

```text
Vercel for frontend
Render / Railway / Fly.io for backend
Supabase / Neon for PostgreSQL
```

---

## Suggested Data Model

### Candidate

The implemented schema uses a required, unique `user_id` referencing `users.id`.
This limit also includes retained soft-deleted candidate records; see
[candidate ownership](docs/database.md#candidate-ownership).

```text
id
user_id
name
current_role
experience_years
target_roles
created_at
updated_at
```

### CandidateSkill

```text
id
candidate_id
skill_name
skill_type
confidence
source
```

### JobDescription

```text
id
candidate_id
company_name
job_title
raw_text
status
created_at
updated_at
```

### JobProfile

```text
id
job_description_id
seniority
role_family
domain
core_skills
secondary_skills
responsibilities
tools
interview_topics
embedding
```

### Cluster

```text
id
candidate_id
name
confidence
status
created_at
updated_at
```

### ClusterJob

```text
id
cluster_id
job_description_id
membership_type
similarity_score
```

### ClusterProfile

```text
id
cluster_id
required_skills_summary
common_responsibilities
common_tools
common_interview_topics
market_signal_summary
```

### FitEvaluation

```text
id
candidate_id
cluster_id
overall_score
skill_score
experience_score
seniority_score
project_proof_score
interview_readiness_score
strengths
gaps
recommendations
```

### PrepPlan

```text
id
candidate_id
cluster_id
name
status
plan_stage
locked_until
created_at
updated_at
```

### PrepTask

```text
id
prep_plan_id
title
description
task_type
priority
status
due_date
```

---

## Plan Stages

```text
BASELINE
EARLY_SIGNAL
DRAFT_CLUSTER_PLAN
STABLE_PLAN
WEEKLY_REFRESH
```

### BASELINE

Created after CV upload and target role selection.

### EARLY_SIGNAL

Created after 1–4 job descriptions.

### DRAFT_CLUSTER_PLAN

Created after 5–9 job descriptions.

### STABLE_PLAN

Created after 10–15 job descriptions.

### WEEKLY_REFRESH

Created after stable planning begins. New JDs update market signals, but the active plan changes only during weekly refresh or after user approval.

---

## Example User Scenario

A user uploads their CV and says they are targeting senior software engineering roles.

The app identifies:

```text
Strengths:
- Backend APIs
- SQL
- Enterprise product experience
- CI/CD exposure

Weak signals:
- React depth
- Cloud deployment
- LLM project proof
- System design communication
```

The user then adds 20 job descriptions.

PrepBuddy creates these clusters:

| Cluster | Jobs | Confidence |
|---|---:|---:|
| Senior Full-Stack TypeScript Roles | 9 | High |
| Backend API + Database Roles | 6 | High |
| AI Product / LLM Roles | 4 | Medium |
| Platform / Cloud Engineering Roles | 1 | Low |

The app evaluates the CV against each cluster:

| Cluster | CV Strength | Main Gap |
|---|---:|---|
| Backend API + Database Roles | 82% | Cloud deployment |
| Senior Full-Stack TypeScript Roles | 68% | React architecture |
| AI Product / LLM Roles | 52% | RAG and AI project proof |

The app creates a 4-week preparation plan focused on:

- React + TypeScript project feature
- API design
- Cloud deployment
- System design practice
- AI feature proof-of-work
- Behavioural stories around ownership and debugging

---

## Future Enhancements

Potential future features:

- Gmail integration for job application tracking
- LinkedIn/job board import
- Calendar-based prep scheduling
- Interview stage tracking
- Resume tailoring per cluster
- Cover letter generation
- Mock interview generation
- Behavioural story builder
- Project recommendation engine
- Progress analytics
- Skill trend dashboard
- Multi-user support for career coaches

---

## Project Differentiation

PrepBuddy is not just a job tracker.

It is not just a resume tailoring tool.

It is not just a generic interview prep app.

Its core differentiator is:

> It identifies preparation patterns across many job descriptions and converts them into a stable execution plan.

---

## MVP Success Criteria

The MVP is successful if it can:

- Parse a CV into a candidate profile
- Parse multiple JDs into structured job profiles
- Group similar jobs into meaningful clusters
- Evaluate CV strength against each cluster
- Identify repeated skill gaps
- Create a weekly preparation plan
- Avoid changing the active plan every time a new JD is added
- Explain its recommendations clearly to the user

---

## Final Summary

PrepBuddy helps candidates move from application chaos to focused preparation.

---

## Database Implementation

The initial PostgreSQL database layer is implemented with SQLAlchemy, Alembic, and pgvector.
See [docs/database.md](docs/database.md) for the schema organization and local setup.

## Architecture Reference

The finalized MVP architecture, technical stack, processing flows, and design decisions are
recorded in [docs/architecture.md](docs/architecture.md).
Implementation follows the accepted architecture unless a concrete blocker
requires a documented exception. [Architecture conformance](docs/architecture.md#architecture-conformance)

## Backend API

With Python 3.12 or newer, activate a virtual environment and run:

```bash
python -m pip install -e '.[dev]'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`GET /health` returns HTTP 200 with `{"status": "ok"}`. Process liveness works
without configuration or running PostgreSQL, Redis, object storage, or Auth0.
`POST /health` returns HTTP 405.

`GET /me` validates an Auth0 user access token, resolves or creates the local user,
and returns its UUID and verified external subject. Authentication remains disabled
(HTTP 401 with `WWW-Authenticate: Bearer`) until `AUTH0_DOMAIN` and `AUTH0_AUDIENCE`
are configured. The API uses Auth0 public signing keys; no client secret is needed
for token verification. See [Auth0 setup and live testing](docs/authentication.md)
for first-time dashboard setup, `.env` settings, and a Postman browser login.
Successful `/me` requests require PostgreSQL; `/health` remains independent.

`POST /candidates` creates the authenticated user's candidate and returns HTTP 201
with `id`, `user_id`, `name`, `current_role`, and `experience_years`. Apply
`alembic upgrade head` before using it. Supply the Auth0 access token as
`Authorization: Bearer YOUR_ACCESS_TOKEN` and a JSON body, for example:

```json
{"name": "Example Candidate", "current_role": "Backend Engineer", "experience_years": 6.5}
```

All three input fields are optional or nullable; `{}` creates an empty baseline.
Text is trimmed and must contain 1–200 characters when supplied. Experience must
be between 0 and 999.9 with at most one decimal place; responses serialize it as
a decimal string with one decimal place (for example, `"6.5"`), or `null`.
Unknown fields, including client-supplied `user_id`, are rejected with HTTP 422.
Ownership always comes from the authenticated local user.

A second creation returns HTTP 409 with `{"detail": "Candidate already exists"}`,
including concurrent attempts and retained soft-deleted candidates. Authentication
failures return the existing 401 Bearer challenge; other candidate persistence or
configuration failures return a generic 503.

`GET /candidates/me` returns HTTP 200 with the authenticated user's candidate using
the same response fields and decimal-string format as creation:

```bash
curl http://127.0.0.1:8000/candidates/me \
  -H 'Authorization: Bearer YOUR_ACCESS_TOKEN'
```

The lookup uses only the authenticated local user ID. A user without a candidate
receives HTTP 404 with `{"detail": "Candidate not found"}`. Missing or invalid
credentials return HTTP 401 with `WWW-Authenticate: Bearer`; identity resolution
failures return the existing generic 503. Candidate persistence/configuration
failures return HTTP 503 with `{"detail": "Candidate service unavailable"}`.
Retrieval includes the owned row as stored, including retained soft-deleted rows;
deletion/restoration behavior remains planned. Candidate listing and job resource
authorization also remain planned. See [target direction and baseline](#target-direction-and-baseline)
for the next step after profile confirmation.

### CV ingestion

`POST /candidates/me/cv` stores pasted CV text for the authenticated user's
candidate. Send the Auth0 access token and a JSON object with a single `text` field.

```json
{"text": "Example Candidate\nBackend Engineer\nPython and PostgreSQL"}
```

The text may contain up to 20,000 characters before trimming. PrepBuddy trims
surrounding whitespace and converts Windows and legacy Mac line endings to LF
before saving the text and computing its SHA-256 hash. The receipt contains only
the source-document UUID and processing metadata.

```json
{"id": "84aa46a8-e79f-4dcf-97cc-e4d4fd187866", "document_type": "CV", "status": "PENDING"}
```

| Status | Meaning |
| --- | --- |
| 202 | PrepBuddy committed the CV and its processing job. The acceptance receipt always reports `PENDING`. |
| 401 | The access token is missing or invalid. The response includes `WWW-Authenticate: Bearer`. |
| 404 | The user has no candidate. The detail is `Candidate not found`. |
| 409 | The candidate already has this canonical CV text. The detail is `CV already submitted`. |
| 422 | The body is malformed, contains extra fields, or supplies blank, oversized, or invalid text. The response omits submitted content. |
| 503 | The identity service or CV ingestion service is unavailable. The response contains a generic error. |

`POST /candidates/me/cv/files` accepts one multipart field named `file`.

```bash
curl http://127.0.0.1:8000/candidates/me/cv/files \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -F 'file=@./example.pdf;type=application/pdf'
```

Upload a PDF or DOCX up to 10 MiB. PrepBuddy checks the signature and document
structure. The multipart part may declare the matching MIME type or
`application/octet-stream`, or omit the part MIME type. PDFs may
have up to 100 pages. DOCX archives may have up to 512 entries, 32 MiB of
uncompressed content, and 8 MiB per XML part read during validation and extraction.
The parser has a 12-second wall-clock limit, and extraction accepts up to 200,000
characters of text.

The upload returns the same 202 receipt as pasted text after PrepBuddy saves the
original privately and commits the document and processing job. File deduplication
uses the original bytes' SHA-256 hash per candidate. Pasted CVs use the canonical
text hash. Two different file encodings can produce the same extracted text.

| Upload status | Meaning |
| --- | --- |
| 404 | The authenticated user has no candidate. |
| 409 | The candidate already submitted these bytes. |
| 413 | The file exceeds 10 MiB or the multipart request exceeds the file limit plus 64 KiB of overhead. |
| 415 | The format or declared media type is unsupported. |
| 422 | The multipart body is invalid, or the document is malformed, encrypted, or outside a structural limit. |
| 503 | The identity, ingestion, or private storage service is unavailable. |

| Endpoint | Result |
| --- | --- |
| `GET /candidates/me/cv/documents?limit=20&cursor=…` | Returns `items` and `next_cursor`. Items contain the document UUID, type, sanitized filename, MIME type, timestamps, status, and failure code. The empty page has `items: []` and `next_cursor: null`. Use the returned cursor to fetch the next page. The limit accepts 1–100, and invalid pagination returns 422. A missing candidate returns 404. |
| `GET /candidates/me/cv/documents/{document_id}` | Returns the same metadata and `extracted_text`. Text appears after `SUCCEEDED`. Earlier and failed states return `null` for text. |
| `POST /candidates/me/cv/documents/{document_id}/retry` | Returns a 202 `PENDING` receipt and starts a fresh processing attempt for a `FAILED` CV. Other states return 409. |

Lookup and retry return the same 404 for missing and foreign documents. Protected
routes require an Auth0 Bearer token and retain the existing 401 challenge and
generic 503 errors. The API exposes safe status and failure codes, with private
storage access limited to the application.

CVs transition through `PENDING`, `PROCESSING`, and `SUCCEEDED` or `FAILED`.
Temporary storage or processing outages and expired worker leases trigger up to
three total attempts per processing generation, with five- and ten-second backoff.
Permanent failures reach `FAILED` immediately. A textless document reports
`NO_TEXT`, a missing original reports `SOURCE_MISSING`, and a document that
exceeds parser limits reports `DOCUMENT_LIMIT_EXCEEDED`. Invalid or changed
originals report `INVALID_DOCUMENT`. Other failures use the corresponding safe
codes `UNSUPPORTED_FORMAT`, `ENCRYPTED_DOCUMENT`, `STORAGE_UNAVAILABLE`,
`PROCESSING_UNAVAILABLE`, or `PROCESSING_INTERRUPTED`.

`SUCCEEDED` means extracted text is ready to retrieve. OCR, encrypted PDFs,
legacy DOC, document downloads, and deletion and restoration remain future work.

### Run CV ingestion locally

Use Python 3.12+ on Linux or WSL for the isolated parser. Start with the existing
database and Auth0 settings, then add these values to the Git-ignored `.env`.
Choose a local storage access key and secret before starting Compose.

```dotenv
CV_REDIS_URL=redis://127.0.0.1:6379/0
CV_S3_ENDPOINT_URL=http://127.0.0.1:8333
CV_S3_BUCKET=prepbuddy-cvs
CV_S3_ACCESS_KEY_ID=<local-access-key>
CV_S3_SECRET_ACCESS_KEY=<local-secret-key>
```

```bash
docker compose -f compose.yaml -f compose.ingestion.yaml up -d
.venv/bin/python -m alembic upgrade head
```

The opt-in Compose file adds loopback Redis and SeaweedFS to the PostgreSQL
development configuration. SeaweedFS creates the private bucket at startup. The
bucket uses its own persistent volume. External S3-compatible storage should use
a private bucket and scoped credentials. For AWS S3, leave `CV_S3_ENDPOINT_URL`
unset and use `CV_S3_REGION` and the standard boto3 credential chain.

Run the API, dispatcher, and worker in separate terminals from the project root.

```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
.venv/bin/python -m app.worker dispatch
.venv/bin/python -m app.worker worker
```

Use `.venv/bin/python -m app.worker dispatch --once` to deliver one batch and recover
expired claims. The API commits work in PostgreSQL even during a Redis outage.
The dispatcher redelivers unclaimed work when Redis returns. See the migration
and original-file cleanup commands in [CV ingestion persistence](docs/database.md#cv-ingestion-persistence).

### Candidate profile onboarding

Create a candidate, submit or select a CV, and wait for its text to be ready.
Authorize draft generation, then review the role, experience, skills, projects,
domains, achievements, and seniority signals against CV excerpts. Confirm the
reviewed fields to activate a new profile version. The current profile remains
active during generation and review. Profile history includes drafts and earlier
confirmed versions.

These authenticated endpoints use the `/candidates/me` prefix.

| Method and path | Result |
| --- | --- |
| `POST /cv/documents/{id}/profile-extractions` | Send `{"authorize_external_processing": true}`. Returns a run with HTTP 202 while pending or processing, and HTTP 200 when a repeat returns a terminal run. |
| `GET /cv/documents/{id}/profile-extractions` | Latest run for the owned CV, or HTTP 404. |
| `GET /profile-extractions/{id}` | Run status, safe failure code when failed, draft version ID after success, and whether a newer extractor revision is available. |
| `POST /profile-extractions/{id}/retry` | Restart a failed run with its original extraction revision and authorization. Returns HTTP 202. |
| `GET /profiles?limit=20&cursor={version}` | Newest-first version metadata. Use the returned `next_cursor` for the next page. |
| `GET /profiles/active` | Active snapshot, or HTTP 404 if none exists. |
| `GET /profiles/{id}` | Snapshot with editable `fields`, skill sources, verified evidence, and any confirmation reference. |
| `POST /profiles/{draft_id}/confirm` | Send `fields` from the draft with any edits and `observed_active_version_id` from when review began, or null. Returns HTTP 201 and the confirmed snapshot. An exact replay returns HTTP 200 and that same version ID. |

Missing and foreign resources return the same HTTP 404. An unready CV, an
ineligible retry, a conflicting confirmation replay, or a stale observed active
version returns HTTP 409. Invalid fields return a redacted HTTP 422. Experience
years are a decimal string with at most one decimal place, or null. Evidence
offsets are Unicode character indices into the extracted CV text with an
exclusive end. Drafts and confirmation requests accept up to 50 skills and 20
items for each other list field. History displays the fields stored in each version.
See the [versioning and retry rules](docs/database.md#candidate-profile-persistence).

#### Run candidate onboarding locally

Start the [CV ingestion services](#run-cv-ingestion-locally) and apply all
Alembic migrations. Configure the profile adapter in the root `.env` for the API
and profile worker.

```dotenv
PROFILE_OPENAI_API_KEY=your-profile-processing-key
PROFILE_OPENAI_MODEL=your-structured-output-model-id
```

The profile worker does not automatically use the project advisor's
`OPENAI_API_KEY`. To reuse that key locally, set
`PROFILE_OPENAI_API_KEY=${OPENAI_API_KEY}` below its definition in the root
`.env`. Set `PROFILE_OPENAI_MODEL` to a model available to that key that supports
Structured Outputs. Restart the API and profile worker when switching keys or models.
Use a single-line key without spaces or control characters. The worker treats
malformed keys as configuration errors and skips automatic retries.

If **Generate draft** returns HTTP 503 immediately, check both profile settings
before troubleshooting the queue. Run this from the repository root to verify
that the extractor loads without printing credentials or contacting OpenAI.

```bash
.venv/bin/python -c 'from app.profiles.openai import get_extractor; get_extractor(); print("Profile settings loaded")'
```

Draft generation sends only the extracted CV text, up to 100,000 characters, to
the OpenAI Responses API after explicit authorization. The request disables
response storage and tool use. Each provider attempt has a 120-second deadline.
Transient failures can trigger [up to three attempts](docs/database.md#candidate-profile-persistence),
each of which may incur provider charges.

The worker treats runs of whitespace, including PDF line breaks, as a single
space when locating excerpts. It preserves line boundaries when checking whether
a negation applies to a skill list. It saves the original text and character
offsets only when a unique passage supports the claim.
Missing or ambiguous quotes leave the affected claims out of the draft. A malformed
response or a draft with no verified claims fails with `INVALID_OUTPUT`. The
profile worker logs the failure category without the CV or model response.
Years of experience require an explicitly stated matching duration. The API
rejects input above the limit so the candidate can select a shorter CV.

After an extractor update, restart the API and profile worker. Select the existing
CV, authorize processing again, and choose **Generate with current extractor**.
The new run uses the existing CV text and leaves the previous run in history.

Run the additional profile worker alongside the shared dispatcher and CV worker.

```bash
.venv/bin/python -m app.worker profile-worker
```

The browser app uses Node 24, pinned in `web/.nvmrc`, and Tailwind CSS. Configure its separate
[Auth0 browser client](docs/authentication.md#6-configure-the-nextjs-browser-app)
and then run these commands from the repository root.

```bash
npm --prefix web ci
npm --prefix web run dev
```

The browser accepts PDF and DOCX files up to 10 MiB locally. Deployments with
Vercel's default request-body limit cap browser uploads at 4 MiB to leave room for
multipart overhead. The app detects Vercel through the `VERCEL` system environment
variable. To offer 10 MiB uploads on Vercel, follow the
[request body size requirements](https://vercel.com/docs/functions/limitations#request-body-size).

1. Use a Pro or Enterprise project and enable Fluid compute.
2. Set function memory to Performance (4 GB) for the Node.js runtime.
3. Set `VERCEL_SUPPORT_LARGE_REQUEST_BODY=1` in each target environment and redeploy.

Leave the flag unset until these requirements are met. The app uses the flag
to select the upload limit and cannot detect the project's memory setting.

Browser tests use a synthetic encrypted Auth0 session and a loopback API fixture.
Run all commands from the repository root. After `npm --prefix web ci`, install
Chromium once. On Linux and WSL, `--with-deps` installs the required system
libraries and may prompt for your sudo password.

```bash
npm --prefix web exec -- playwright install --with-deps chromium
```

Build the web app and run the tests. Rebuild whenever the app changes.

```bash
npm --prefix web run build
npm --prefix web run test:e2e
```

### Target direction and baseline

After confirming a profile, follow **Choose target roles** or open **Target direction**
at `/target-direction`. Save one to three roles, then choose **Generate baseline**.
Open a score area to inspect the supporting profile fields and unknowns. The
roadmap suggests up to three priorities without creating or changing a weekly plan.
Choose **Not sure yet** to explore the catalog without receiving scores.
You can change your direction at any time. Confirming another profile keeps your
choices and prompts you to refresh any earlier comparison.

Before using these routes, apply the migrations and install the offline catalog
from the repository root using the configured PostgreSQL database.

```bash
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m app.taxonomy.seed
```

The seed command is repeatable and touches only taxonomy data. This service uses
the [ESCO classification](https://esco.ec.europa.eu/en) of the European Commission.
PrepBuddy adapts five occupation identities from v1.2.0. PrepBuddy supplies the
display names, examples, exercises and scoring criteria. See the [source mappings
and installation checks](docs/database.md#target-role-catalog).

All five routes require a Bearer access token. The four candidate routes derive
ownership from the authenticated user. Responses are private and uncached.

| Method and path | Behavior |
| --- | --- |
| `GET /taxonomy/target-roles` | Returns `catalog_revision`, `esco_version` and `roles` with stable IDs, labels, descriptions, ESCO labels and focus skills. Works before candidate creation. |
| `GET /candidates/me/target-direction` | Returns `mode`, `revision` and `roles` containing each selected ID and label. Starts at `UNCONFIGURED`, revision 0. |
| `PUT /candidates/me/target-direction` | Replaces the selection and returns HTTP 200. Send `observed_revision`, `mode` and `role_ids`. Use `SELECTED` with 1–3 distinct catalog IDs or `UNDECIDED` with an empty list. Replaying a saved selection in any order keeps its revision. A different stale write returns 409. |
| `GET /candidates/me/baseline` | Returns `status`, the saved `direction`, `active_profile_id`, `profile_version`, `catalog_revision`, `scoring_policy_version` and a nullable `result`. Reading never generates a comparison. |
| `POST /candidates/me/baseline` | Send `observed_active_version_id` and `observed_direction_revision` from the last read. Returns the same shape with 201 for a new comparison or 200 on replay. Ineligible or changed inputs return 409. |

For example, to select Backend Engineer on the first save, send this PUT body.

```json
{"observed_revision":0,"mode":"SELECTED","role_ids":["f2b15a0e-e65a-438a-affb-29b9d50b77d1"]}
```

Without a confirmed active profile the status is `NO_ACTIVE_PROFILE`. Otherwise
`NO_DIRECTION` and `UNDECIDED` distinguish an untouched preference from an explicit
choice to explore. For selected roles, `NOT_GENERATED` means the first comparison
is available to generate. `STALE` means the saved inputs have changed. Only
`CURRENT` includes a result ID, per-role comparisons and the ordered roadmap.
After a conflict, read the current state and review any unsaved changes.

**Testing edits in two tabs.** Start with Backend Engineer saved and click
**Edit direction** in both tabs. Save the same selection in Tab 1, then switch
to Data Engineer in Tab 2 and save. Both saves should succeed without a warning.
Reload both tabs and verify that **Saved direction** shows Data Engineer.
Expect a conflict warning only if Tab 2 submits a different selection using
an older revision than the one currently saved. Its unsaved choices stay
available for review.

Missing or invalid credentials return 401 with the Bearer challenge. Missing
candidates return 404. Invalid bodies, unsupported IDs and extra fields return
a redacted 422. Requests over 512 KiB return 413. Persistence, configuration or
catalog failures return a generic 503.

#### Demonstrated readiness

The [target-v1 policy](app/scoring/policy.py) scores only the active confirmed
snapshot. A verified CV excerpt shows where a claim came from. An edit is
user-supplied. Other confirmed fields have no verified excerpt. Coverage counts
areas with at least one supporting field, even when evidence is partial. Unknowns
earn zero points and do not imply inability. The score is a preparation aid and
cannot estimate hiring probability.

| Area | How points are earned |
| --- | --- |
| Skills, 40 | Each of four exact skill labels earns 4 for a confirmed listing, 6 with verified CV evidence, 8 with a verified delivery example as well, or 10 when that example also mentions testing, monitoring or benchmarking. These levels replace one another. |
| Relevant experience, 20 | A matching current title allows total years as a proxy. Multiply 20 by years divided by the role reference, cap at 20 and round half up to whole points. The reference is five years for Senior Full-Stack Engineer and three for the other roles. Actual time in the role remains unknown. |
| Seniority, 15 | A senior, lead, staff or principal title prefix earns 5. A seniority signal beginning with led, owned, mentored or managed earns 10 once. |
| Project proof, 15 | A delivery example mentioning a focus skill earns 8, rising to 15 with a verified CV excerpt. |
| Interview readiness, 10 | Always unknown and zero with the current profile fields. The maximum demonstrable total is 90/100. |

The policy normalizes case, whitespace and Unicode for labels. Titles use
the catalog's display name and explicit aliases after removing a seniority
prefix. Delivery examples begin with built, implemented, deployed, developed,
shipped or created. The matcher checks the first clause, permits an initial
“I”, and excludes common negations. These English cues can miss other phrasing
or misread context. Depth and experience are proxies for review.

Each role contributes its largest point gap first. Remaining slots go to the
largest other gaps, breaking ties in catalog and then score-area order. Skill
exercises target the lowest-scoring skill in catalog order. Full taxonomy
mapping, job intake, clustering and scheduled planning remain future work.

### Verify the backend

Run the identity and health tests with
`python -m pytest -q tests/test_identity.py tests/test_health.py`.
Run candidate creation and retrieval tests with
`python -m pytest -q tests/test_candidates.py tests/test_candidate_retrieval.py`.
Run direction and scoring tests with
`python -m pytest -q tests/test_target_direction.py tests/test_baseline_evaluation.py`.
Run the CV unit and HTTP tests with
`python -m pytest -q tests/test_cv_ingestion.py tests/test_cv_files.py tests/test_cv_processing.py tests/test_cv_documents.py`.
PostgreSQL service tests are opt-in through `PREPBUDDY_TEST_DATABASE_URL`, pointing
to an isolated database with all migrations applied; default tests use mocks and
in-memory SQLite ownership checks.

For automatic database setup and the complete PostgreSQL/API suite, start Docker
Desktop (with WSL integration enabled) and run:

```bash
.venv/bin/python tools/test_postgresql.py
```

This provisions a disposable pgvector database, applies migrations, runs tests, and
cleans up. See [automated database testing](docs/database.md#automated-postgresql-and-api-testing)
for setup, existing-database configuration, and the boundary between the automated
HTTP flow and live Auth0 login testing.

Run the complete CV workflow against disposable PostgreSQL, Redis, and SeaweedFS
with `.venv/bin/python tools/test_ingestion.py`. It exercises the real API,
dispatcher, and worker with generated credentials and synthetic CVs. See
[automated CV ingestion testing](docs/database.md#automated-cv-ingestion-testing).
