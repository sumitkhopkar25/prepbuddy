import sys

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_returns_ok() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_rejects_post() -> None:
    with TestClient(create_app()) as client:
        response = client.post("/health")

    assert response.status_code == 405
    assert response.headers["allow"] == "GET"


def test_health_does_not_initialize_external_services(monkeypatch) -> None:
    for module in ("app.db.session", "app.identity.auth0", "boto3", "redis"):
        monkeypatch.setitem(sys.modules, module, None)
    with TestClient(create_app()) as client:
        assert client.get("/health").json() == {"status": "ok"}
