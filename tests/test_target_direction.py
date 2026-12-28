"""Private HTTP contracts and offline catalog loading with synthetic owners."""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.base import Base
from app.db.models import Candidate, CandidateTargetRole, TaxonomyOccupation
from app.identity.dependencies import get_token_validator
from app.identity.service import UnconfiguredTokenValidator
from app.main import create_app
from app.taxonomy import catalog
from app.taxonomy.seed import install

CATALOG = "/taxonomy/target-roles"
TARGET = "/candidates/me/target-direction"
BASELINE = "/candidates/me/baseline"
OTHER = {"x-test-owner": "1"}
NO_CANDIDATE = {"x-test-owner": "2"}
IDS = [role.id for role in catalog.load_catalog().roles]
SELECT = {"mode": "SELECTED", "role_ids": IDS[:2], "observed_revision": 0}
UNDECIDED = {"mode": "UNDECIDED", "role_ids": [], "observed_revision": 1}
GENERATE = {"observed_active_version_id": str(uuid4()), "observed_direction_revision": 1}
ROUTES = [
    ("GET", CATALOG, None),
    ("GET", TARGET, None),
    ("PUT", TARGET, SELECT),
    ("GET", BASELINE, None),
    ("POST", BASELINE, GENERATE),
]


@pytest.fixture
def client(cv_sessions, cv_client):
    Base.metadata.create_all(
        cv_sessions.kw["bind"],
        tables=[
            TaxonomyOccupation.__table__,
            CandidateTargetRole.__table__,
        ],
    )
    with cv_sessions.begin() as session:
        install(session)
    return cv_client


@pytest.mark.parametrize("method,path,data", ROUTES)
def test_all_routes_require_authentication(method, path, data):
    app = create_app()
    app.dependency_overrides[get_token_validator] = UnconfiguredTokenValidator
    with TestClient(app) as client:
        response = client.request(method, path, json=data)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("method,path,data", ROUTES[1:])
def test_missing_candidate(client, method, path, data):
    response = client.request(method, path, headers=NO_CANDIDATE, json=data)
    assert response.status_code == 404
    assert response.json() == {"detail": "Candidate not found"}


def test_catalog_is_complete_without_a_candidate_and_idempotent(client, cv_sessions):
    first = client.get(CATALOG, headers=NO_CANDIDATE)
    assert first.status_code == 200
    assert first.json()["esco_version"] == "1.2.0"
    assert [r["id"] for r in first.json()["roles"]] == IDS
    assert all(len(r["skills"]) == 4 for r in first.json()["roles"])
    with cv_sessions.begin() as session:
        install(session)
        assert len(session.scalars(select(TaxonomyOccupation)).all()) == len(IDS)
        assert not session.scalars(select(CandidateTargetRole)).all()
    assert client.get(CATALOG).json() == first.json()
    with cv_sessions.begin() as session:
        session.scalar(select(TaxonomyOccupation)).preferred_label = "private-mismatch"
    response = client.get(CATALOG)
    assert response.status_code == 503
    assert "private-mismatch" not in response.text
    with pytest.raises(RuntimeError), cv_sessions.begin() as session:
        install(session)


@pytest.mark.parametrize("case", ["missing", "empty", "duplicate", "incomplete", "release"])
def test_invalid_catalog_fails_closed(monkeypatch, tmp_path, client, case):
    contents = catalog.load_catalog().model_dump()
    if case == "empty":
        contents["roles"] = []
    elif case == "duplicate":
        contents["roles"][0]["id"] = IDS[1]
    elif case == "incomplete":
        contents["roles"][0]["criteria"].pop()
    elif case == "release":
        contents["esco_version"] = "unverified"
    path = tmp_path / "roles.json"
    if case != "missing":
        path.write_text(json.dumps(contents))
    monkeypatch.setattr(catalog, "ARTIFACT", path)
    with pytest.raises(RuntimeError, match="invalid target role catalog"):
        catalog.load_catalog()
    assert client.get(CATALOG).status_code == 503
    assert client.put(TARGET, json=SELECT).status_code == 503
    assert client.get("/health").json() == {"status": "ok"}


def test_legacy_free_text_role_does_not_block_or_become_a_selection(client, cv_sessions, cv_users):
    with cv_sessions.begin() as session:
        candidate = session.scalar(select(Candidate).where(Candidate.user_id == cv_users[0]))
        previous = CandidateTargetRole(candidate_id=candidate.id, role_name="Backend Engineer")
        session.add(previous)
    assert client.get(TARGET).json()["mode"] == "UNCONFIGURED"
    saved = client.put(TARGET, json=SELECT)
    assert saved.status_code == 200 and saved.json()["roles"][0]["id"] == IDS[0]
    with cv_sessions() as session:
        previous = session.get(CandidateTargetRole, previous.id)
        assert not previous.is_active and previous.taxonomy_occupation_id is None


def test_direction_ownership_replay_and_inactive_history(client, cv_sessions):
    initial = {"mode": "UNCONFIGURED", "revision": 0, "roles": []}
    assert client.get(TARGET).json() == initial
    saved = client.put(TARGET, json=SELECT)
    assert saved.status_code == 200
    assert saved.json()["revision"] == 1
    assert [r["id"] for r in saved.json()["roles"]] == IDS[:2]
    assert client.get(TARGET, headers=OTHER).json() == initial
    assert client.get(TARGET, params={"user_id": str(uuid4())}).json() == saved.json()
    replay = client.put(TARGET, json={**SELECT, "role_ids": IDS[1::-1]})
    assert replay.status_code == 200 and replay.json() == saved.json()
    assert client.put(TARGET, json={**SELECT, "role_ids": IDS[1:]}).status_code == 422
    assert client.put(TARGET, json={**SELECT, "role_ids": IDS[1:3]}).status_code == 409
    with cv_sessions() as session:
        ids = set(session.scalars(select(CandidateTargetRole.id)))
        assert len(ids) == 2

    undecided = {"mode": "UNDECIDED", "roles": [], "revision": 2}
    assert client.put(TARGET, json=UNDECIDED).json() == undecided
    assert client.put(TARGET, json=UNDECIDED).json() == undecided
    assert client.get(TARGET).json() == undecided
    with cv_sessions() as session:
        assert not any(t.is_active for t in session.scalars(select(CandidateTargetRole)))
    updated = client.put(TARGET, json={**SELECT, "observed_revision": 2})
    assert updated.json()["revision"] == 3
    with cv_sessions() as session:
        assert set(session.scalars(select(CandidateTargetRole.id))) == ids


@pytest.mark.parametrize(
    "bad",
    [
        {"role_ids": []},
        {"role_ids": IDS[:4]},
        {"role_ids": IDS[:1] * 2},
        {"role_ids": [str(uuid4())]},
        {"role_ids": ["private-value"]},
        {"role_ids": None},
        {"mode": "UNDECIDED"},
        {"mode": "UNCONFIGURED"},
        {"mode": "private-value"},
        {"observed_revision": True},
        {"observed_revision": -1},
        {"observed_revision": "0"},
        {"candidate_id": "private-value"},
        {"user_id": "private-value"},
    ],
)
def test_direction_validation_is_strict_and_redacted(client, bad, caplog):
    response = client.put(TARGET, json={**SELECT, **bad})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid target direction request"}
    assert "private-value" not in caplog.text
    assert client.get(TARGET).json()["revision"] == 0


def test_private_input_errors_and_generation_contract(client):
    for body in [
        {},
        {**GENERATE, "observed_direction_revision": False},
        {**GENERATE, "observed_active_version_id": "private-value"},
        *({**GENERATE, key: "private-value"} for key in ["user_id", "score", "policy", "evidence"]),
    ]:
        response = client.post(BASELINE, json=body)
        assert response.status_code == 422 and "private-value" not in response.text
    assert (
        client.put(
            TARGET, content='{"private-value":', headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    assert client.put(TARGET, json={"private-value": "x" * (512 * 1024)}).status_code == 413
