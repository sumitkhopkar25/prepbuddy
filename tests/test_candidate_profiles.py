import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import ANY, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.identity.dependencies import get_current_user, get_token_validator
from app.identity.service import LocalUser, UnconfiguredTokenValidator
from app.main import create_app
from app.profiles import jobs

BASE = "/candidates/me"


@pytest.fixture
def client():
    app = create_app()
    app.dependency_overrides[get_token_validator] = UnconfiguredTokenValidator
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(
    "path", ["/profiles", "/profiles/active", f"/profile-extractions/{uuid4()}"]
)
def test_profile_reads_require_authentication_and_disable_caching(client, path):
    response = client.get(BASE + path)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.headers["cache-control"] == "private, no-store"


def test_profile_input_validation_redacts_submitted_values(client):
    client.app.dependency_overrides[get_current_user] = lambda: LocalUser(str(uuid4()), "synthetic")
    generation = f"{BASE}/cv/documents/{uuid4()}/profile-extractions"
    for value in (False, 1, "private-value"):
        response = client.post(generation, json={"authorize_external_processing": value})
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid profile request"}
    response = client.post(f"{BASE}/profiles/{uuid4()}/confirm", json={"private-value": "private"})
    assert response.status_code == 422
    assert "private-value" not in response.text
    response = client.post(
        generation, json={"authorize_external_processing": "a" * (512 * 1024 + 1)}
    )
    assert response.status_code == 413


def test_profile_errors_hide_provider_and_database_details(client, monkeypatch):
    owner = uuid4()
    client.app.dependency_overrides[get_current_user] = lambda: LocalUser(str(owner), "synthetic")
    session = object()
    monkeypatch.setitem(
        sys.modules, "app.db.session", SimpleNamespace(SessionLocal=lambda: nullcontext(session))
    )

    document_id = uuid4()
    failed = Mock(side_effect=RuntimeError("private database contents and credentials"))
    monkeypatch.setattr(jobs, "submit", failed)
    result = client.post(
        f"{BASE}/cv/documents/{document_id}/profile-extractions",
        json={"authorize_external_processing": True},
    )
    failed.assert_called_once_with(session, owner, document_id, ANY)
    assert result.status_code == 503
    assert result.json() == {"detail": "Profile service unavailable"}
    assert result.headers["cache-control"] == "private, no-store"
