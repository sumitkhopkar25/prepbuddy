"""Real API, dispatcher, and job worker with synthetic CVs and model output."""

import json
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

from profile_fakes import FakeExtractor
from sqlalchemy import select
from test_ingestion_integration import (
    DOCUMENTS,
    background,
    dispatch_once,
    upload,
    wait_for,
    wait_for_status,
)
from test_ingestion_integration import (
    services as ingestion_services,  # noqa: F401 - opt-in disposable service fixture
)

from app.db.enums import DocumentType, ProcessingStatus, SkillType, SourceType
from app.db.models import (
    CandidateProfileVersion,
    CandidateSkill,
    EvidenceReference,
    ExtractionRun,
    ProfileExtractionJob,
    SourceDocument,
    UserCorrection,
)
from app.ingestion.parsers import CVFormat
from app.profiles.extractor import FailureCode, verify_profile
from app.profiles.jobs import ProfileTicket, claim, finish
from app.profiles.service import ENTITY

BASE = "/candidates/me"
PROFILES = BASE + "/profiles"
RUNS = BASE + "/profile-extractions"
WORKER = """
from profile_fakes import fake_extractor
from app.worker import main
raise SystemExit(main(["profile-worker"], load_extractor=fake_extractor))
"""


def test_cv_to_review_to_replacement(ingestion_services, make_docx):  # noqa: F811 - imported pytest fixture
    services = ingestion_services
    client, auth, sessions = services.client, services.auth, services.sessions
    headers = auth(0)
    environment = services.environment
    worker_env = {**environment, "PYTHONPATH": str(Path(__file__).parent)}
    pasted = "Synthetic Engineer\nUsed\nPython\nSynthetic retry"
    new = client.post(BASE + "/cv", headers=headers, json={"text": pasted})
    assert new.status_code == 202
    document_id = new.json()["id"]
    document_path = f"{DOCUMENTS}/{document_id}/profile-extractions"
    permission = {"authorize_external_processing": True}
    assert client.post(document_path, headers=headers, json=permission).status_code == 409
    assert client.get(PROFILES, headers=headers).json() == {"items": [], "next_cursor": None}

    with (
        background(environment, "-m", "app.worker", "dispatch"),
        background(
            environment,
            "-m",
            "app.worker",
            "worker",
        ),
    ):
        wait_for_status(services, document_id, "SUCCEEDED")
        second_doc = upload(
            services,
            make_docx("Synthetic Engineer. Used Python on simulations."),
            CVFormat.DOCX,
            "synthetic.docx",
        )
        wait_for_status(services, second_doc, "SUCCEEDED")

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda _: client.post(document_path, headers=headers, json=permission), range(2)
            )
        )
    assert [response.status_code for response in responses] == [202, 202]
    run_id = responses[0].json()["id"]
    assert responses[1].json()["id"] == run_id
    assert client.get(document_path, headers=headers).json()["id"] == run_id
    other = auth(1)
    assert client.post(document_path, headers=other, json=permission).status_code == 404
    assert client.get(document_path, headers=other).status_code == 404
    assert client.get(f"{RUNS}/{run_id}", headers=other).status_code == 404
    assert client.post(f"{RUNS}/{run_id}/retry", headers=other).status_code == 404

    # Reserve durably while Redis is unavailable, then age the reservation to redeliver.
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        port = unavailable.getsockname()[1]
        failed = dispatch_once({**environment, "CV_REDIS_URL": f"redis://127.0.0.1:{port}/0"})
    assert failed.returncode != 0
    with sessions.begin() as session:
        job = session.get(ProfileExtractionJob, UUID(run_id))
        assert job.dispatch_at > job.available_at
        job.dispatch_at = job.available_at

    def status(run, target):
        def read():
            state = client.get(f"{RUNS}/{run}", headers=headers)
            assert state.status_code == 200
            data = state.json()
            return data if data["status"] == target else None

        return wait_for(read, f"profile run {target}")

    with (
        background(environment, "-m", "app.worker", "dispatch"),
        background(worker_env, "-c", WORKER),
    ):
        assert status(run_id, "FAILED")["failure_code"] == "INVALID_OUTPUT"
        assert client.post(document_path, headers=headers, json=permission).status_code == 200
        assert (
            client.get(f"{DOCUMENTS}/{document_id}", headers=headers).json()["status"]
            == "SUCCEEDED"
        )
        retry = client.post(f"{RUNS}/{run_id}/retry", headers=headers)
        assert retry.status_code == 202
        first = status(run_id, "SUCCEEDED")["draft_version_id"]
        response = client.post(
            f"{DOCUMENTS}/{second_doc}/profile-extractions",
            headers=headers,
            json=permission,
        )
        assert response.status_code == 202
        second = status(response.json()["id"], "SUCCEEDED")["draft_version_id"]

    replay_extractor = FakeExtractor()
    replay_extractor.failed_once = True
    replay_output = verify_profile(pasted, replay_extractor.extract(pasted, timeout=1))
    with sessions() as session:
        assert not finish(session, ProfileTicket(UUID(run_id), 1, 1), replay_output)
        assert session.get(ExtractionRun, UUID(run_id)).raw_output is None

    assert client.get(f"{PROFILES}/active", headers=headers).status_code == 404
    assert client.get(f"{PROFILES}/{first}", headers=auth(1)).status_code == 404
    draft = client.get(f"{PROFILES}/{first}", headers=headers).json()
    assert draft["evidence"][0]["excerpt"] == "Synthetic Engineer"
    assert draft["evidence"][1]["excerpt"] == "Used\nPython"
    changes = {
        "observed_active_version_id": None,
        "fields": {
            **draft["fields"],
            "current_role": "Reviewed engineer",
            "skills": ["Python", "SQL"],
        },
    }
    confirm_path = f"{PROFILES}/{first}/confirm"
    assert client.post(confirm_path, json=changes, headers=auth(1)).status_code == 404
    with ThreadPoolExecutor(max_workers=2) as pool:
        confirmations = list(
            pool.map(lambda _: client.post(confirm_path, json=changes, headers=headers), range(2))
        )
    assert sorted(response.status_code for response in confirmations) == [200, 201]
    first_active = confirmations[0].json()
    assert first_active["id"] == confirmations[1].json()["id"]
    assert first_active["reviewed_draft_id"] == first
    assert first_active["skill_sources"] == {"Python": "CV", "SQL": "USER"}
    assert [row["field_name"] for row in first_active["evidence"]] == ["skills.0"]

    second_draft = client.get(f"{PROFILES}/{second}", headers=headers).json()
    next_confirm = {"observed_active_version_id": None, "fields": second_draft["fields"]}
    next_path = f"{PROFILES}/{second}/confirm"
    assert client.post(next_path, json=next_confirm, headers=headers).status_code == 409
    next_confirm["observed_active_version_id"] = first_active["id"]
    replacement = client.post(next_path, json=next_confirm, headers=headers)
    assert replacement.status_code == 201
    assert (
        client.get(f"{PROFILES}/active", headers=headers).json()["id"] == replacement.json()["id"]
    )
    replay = client.post(confirm_path, json=changes, headers=headers)
    assert replay.status_code == 200 and not replay.json()["is_active"]
    assert replay.json()["id"] == first_active["id"]
    changes["fields"]["current_role"] = "Different submission"
    assert client.post(confirm_path, json=changes, headers=headers).status_code == 409
    history = client.get(PROFILES + "?limit=2", headers=headers).json()
    assert len(history["items"]) == 2 and history["next_cursor"]
    assert (
        len(
            client.get(f"{PROFILES}?cursor={history['next_cursor']}", headers=headers).json()[
                "items"
            ]
        )
        == 2
    )

    with sessions() as session:
        confirmed = session.get(CandidateProfileVersion, UUID(first_active["id"]))
        active = session.scalars(
            select(CandidateProfileVersion).where(
                CandidateProfileVersion.candidate_id == confirmed.candidate_id,
                CandidateProfileVersion.is_active,
            )
        ).all()
        assert [str(row.id) for row in active] == [replacement.json()["id"]]
        values = session.scalars(
            select(UserCorrection).where(UserCorrection.entity_id == confirmed.id)
        ).all()
        assert {item.field_name for item in values} == {"current_role", "skills"}


def test_transient_retries_are_bounded_and_expired_worker_is_fenced(ingestion_services):  # noqa: F811 - imported pytest fixture
    services = ingestion_services
    client, headers, sessions = services.client, services.auth(0), services.sessions
    doc = client.post(
        BASE + "/cv", headers=headers, json={"text": f"Synthetic Engineer\nUsed Python\n{uuid4()}"}
    )
    assert doc.status_code == 202
    document_id = doc.json()["id"]
    environment = {**services.environment, "CV_DISPATCH_REDELIVERY_SECONDS": "1"}
    with (
        background(environment, "-m", "app.worker", "dispatch"),
        background(
            environment,
            "-m",
            "app.worker",
            "worker",
        ),
    ):
        wait_for_status(services, document_id, "SUCCEEDED")
    result = client.post(
        f"{DOCUMENTS}/{document_id}/profile-extractions",
        headers=headers,
        json={"authorize_external_processing": True},
    )
    assert result.status_code == 202
    run_id = UUID(result.json()["id"])
    stale = ProfileTicket(run_id, 1, 1)
    with sessions() as session:
        assert claim(session, stale) is not None
    with sessions.begin() as session:
        session.get(ProfileExtractionJob, run_id).lease_expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
    with sessions() as session:
        assert not finish(session, stale, FailureCode.PROVIDER_UNAVAILABLE)
    assert dispatch_once(environment).returncode == 0
    for attempt in (2, 3):
        with sessions.begin() as session:
            now = datetime.now(UTC)
            job = session.get(ProfileExtractionJob, run_id)
            job.available_at = now
            job.dispatch_at = now
        ticket = ProfileTicket(run_id, 1, attempt)
        with sessions() as session:
            assert claim(session, ticket) is not None
        with sessions() as session:
            assert not finish(session, stale, FailureCode.PROVIDER_UNAVAILABLE)
            assert finish(session, ticket, FailureCode.PROVIDER_UNAVAILABLE)
    state = client.get(f"{RUNS}/{run_id}", headers=headers).json()
    assert state["status"] == "FAILED"
    assert state["failure_code"] == "PROVIDER_UNAVAILABLE" and state["draft_version_id"] is None


def test_concurrent_drafts_and_unchanged_skill_evidence(ingestion_services):  # noqa: F811
    client, headers, sessions = (
        ingestion_services.client,
        ingestion_services.auth(0),
        ingestion_services.sessions,
    )
    candidate_id = UUID(client.get(BASE, headers=headers).json()["id"])
    text = "Synthetic Engineer\nUsed SQL\nUsed Python\nUsed aws"
    output = json.loads(FakeExtractor().extract(text, timeout=1))
    output["skills"].insert(0, {"value": "SQL", "excerpt": "Used SQL"})
    # A raw string sort puts lowercase aws last, unlike the normalized skill key.
    output["skills"].append({"value": "aws", "excerpt": "Used aws"})
    verified = verify_profile(text, json.dumps(output).encode())
    tickets = []
    for label in ("a", "b"):
        with sessions.begin() as session:
            doc = SourceDocument(
                candidate_id=candidate_id,
                document_type=DocumentType.CV,
                status=ProcessingStatus.SUCCEEDED,
                content_hash=label * 64,
                extracted_text=f"{text}\n{label}",
            )
            session.add(doc)
        response = client.post(
            f"{DOCUMENTS}/{doc.id}/profile-extractions",
            headers=headers,
            json={"authorize_external_processing": True},
        )
        assert response.status_code == 202
        ticket = ProfileTicket(UUID(response.json()["id"]), 1, 1)
        with sessions() as session:
            assert claim(session, ticket) is not None
        tickets.append(ticket)

    ready = Barrier(2, timeout=10)

    def complete(ticket):
        with sessions() as session:
            ready.wait()
            return finish(session, ticket, verified)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(complete, tickets)) == [True, True]

    newest = client.get(f"{PROFILES}?limit=1", headers=headers).json()
    older = client.get(f"{PROFILES}?cursor={newest['next_cursor']}", headers=headers).json()
    assert [row["version"] for row in newest["items"] + older["items"]] == [2, 1]
    draft_path = f"{PROFILES}/{newest['items'][0]['id']}"
    draft = client.get(draft_path, headers=headers).json()
    # A client may submit the same labels in a different order than the snapshot.
    reordered = {**draft["fields"], "skills": ["SQL", "aws", "Python"]}
    confirmation = client.post(
        f"{draft_path}/confirm",
        headers=headers,
        json={"fields": reordered, "observed_active_version_id": None},
    )
    assert confirmation.status_code == 201
    assert confirmation.json()["corrected_fields"] == []
    active = client.get(f"{PROFILES}/active", headers=headers).json()
    for snapshot in (draft, active):
        assert snapshot["fields"]["skills"] == ["aws", "Python", "SQL"]
        assert snapshot["skill_sources"] == {"aws": "CV", "Python": "CV", "SQL": "CV"}
        assert {ref["field_name"]: ref["excerpt"] for ref in snapshot["evidence"]} == {
            "current_role": "Synthetic Engineer",
            "skills.0": "Used aws",
            "skills.1": "Used Python",
            "skills.2": "Used SQL",
        }


def test_historical_snapshots_preserve_legacy_fields_without_mislabeled_evidence(
    ingestion_services,  # noqa: F811 - imported pytest fixture
):
    client, headers, sessions = (
        ingestion_services.client,
        ingestion_services.auth(0),
        ingestion_services.sessions,
    )
    candidate_id = UUID(client.get(BASE, headers=headers).json()["id"])
    now = datetime.now(UTC)
    excerpt = "Used SQL on a synthetic project."
    legacy_projects = [{"title": "Synthetic project", "details": ["SQL"]}]
    with sessions.begin() as session:
        document = SourceDocument(
            candidate_id=candidate_id,
            document_type=DocumentType.CV,
            status=ProcessingStatus.SUCCEEDED,
            content_hash="a" * 64,
            extracted_text=excerpt,
        )
        session.add(document)
        session.flush()
        run = ExtractionRun(
            source_document_id=document.id,
            status=ProcessingStatus.SUCCEEDED,
            model_provider="synthetic",
            model_name="deterministic",
            prompt_version="cv-profile-1",
            schema_version="cv-profile-1",
            profile_revision="a" * 64,
            authorized_at=now,
            completed_at=now,
        )
        session.add(run)
        session.flush()
        profile = CandidateProfileVersion(
            candidate_id=candidate_id,
            source_document_id=document.id,
            extraction_run_id=run.id,
            version=1,
            experience_years="12.0",
            projects=legacy_projects,
            is_active=True,
            is_user_confirmed=True,
        )
        session.add(profile)
        session.flush()
        session.add_all(
            [
                CandidateSkill(
                    candidate_profile_version_id=profile.id,
                    skill_name=" SQL ",
                    normalized_name="sql",
                    skill_type=SkillType.CORE,
                    source_type=SourceType.CV,
                ),
                EvidenceReference(
                    source_document_id=document.id,
                    entity_type=ENTITY,
                    entity_id=profile.id,
                    field_name="skills.0",
                    excerpt=excerpt,
                    start_offset=None,
                    end_offset=None,
                ),
                EvidenceReference(
                    source_document_id=document.id,
                    entity_type=ENTITY,
                    entity_id=profile.id,
                    field_name="experience_years",
                    excerpt=excerpt,
                    start_offset=0,
                    end_offset=len(excerpt),
                ),
                ProfileExtractionJob(
                    run_id=run.id,
                    available_at=now,
                    dispatch_at=now,
                    completed_at=now,
                ),
            ]
        )

    for path in (f"{PROFILES}/active", f"{PROFILES}/{profile.id}"):
        response = client.get(path, headers=headers)
        assert response.status_code == 200
        snapshot = response.json()
        assert snapshot["fields"]["skills"] == [" SQL "]
        assert snapshot["fields"]["experience_years"] == "12.0"
        assert snapshot["fields"]["projects"] == legacy_projects
        assert snapshot["skill_sources"] == {" SQL ": "CV"}
        assert snapshot["evidence"] == []
        assert snapshot["is_reviewable"] is False
    state = client.get(f"{DOCUMENTS}/{document.id}/profile-extractions", headers=headers).json()
    assert state["new_revision_available"] is True
