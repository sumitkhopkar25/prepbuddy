"""Opt-in loopback integration with real API, dispatcher, workers, and providers."""

import io
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import uvicorn
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.hazmat.primitives.asymmetric import rsa
from profile_fakes import fake_extractor
from redis import Redis
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import sessionmaker

from app.db.models import CVIngestionJob, User
from app.ingestion.parsers import CVFormat
from app.ingestion.queue import QUEUE_KEY
from app.ingestion.storage import S3CVStorage, get_cv_storage, original_key

ROOT = Path(__file__).resolve().parents[1]
UPLOAD = "/candidates/me/cv/files"
DOCUMENTS = "/candidates/me/cv/documents"
DOMAIN = "integration.prepbuddy.test"
AUDIENCE = "https://api.prepbuddy.test"


def serve_api(public_keys: Path, listener_fd: int) -> None:
    """Keep production signature validation and replace the remote JWKS transport."""
    data = public_keys.read_bytes()

    def fetch(request, **_kwargs):
        assert request.full_url == f"https://{DOMAIN}/.well-known/jwks.json"
        return io.BytesIO(data)

    jwt.jwks_client.urllib.request.build_opener = lambda *_args: SimpleNamespace(open=fetch)
    from app.profiles import routes

    routes.get_extractor = fake_extractor
    uvicorn.run("app.main:app", fd=listener_fd, log_level="critical", access_log=False)


@contextmanager
def background(environment, *command, pass_fds=()):
    process = subprocess.Popen(
        [sys.executable, *command], cwd=ROOT, env=environment, pass_fds=pass_fds,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def wait_for(check, description, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    pytest.fail(f"Timed out waiting for {description}")


@pytest.fixture
def services(tmp_path):
    if os.environ.get("PREPBUDDY_TEST_INGESTION") != "1":
        pytest.skip("Run tools/test_ingestion.py to provision isolated ingestion services")
    environment = os.environ.copy()
    url = environment["PREPBUDDY_TEST_DATABASE_URL"]
    assert environment["DATABASE_URL"] == url
    for service_url in (url, environment["CV_REDIS_URL"], environment["CV_S3_ENDPOINT_URL"]):
        assert urlsplit(service_url).hostname == "127.0.0.1"
    assert environment["CV_S3_BUCKET"] == "prepbuddy-test-cvs"
    environment.update(AUTH0_DOMAIN=DOMAIN, AUTH0_AUDIENCE=AUDIENCE)
    get_cv_storage.cache_clear()
    storage = get_cv_storage()
    assert isinstance(storage, S3CVStorage)

    def bucket_ready():
        try:
            storage.client.head_bucket(Bucket=storage.bucket)
        except (BotoCoreError, ClientError):
            return False
        return True

    wait_for(bucket_ready, "the disposable private S3 bucket")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk.update(kid="integration-key", use="sig", alg="RS256")
    public_keys = tmp_path / "jwks.json"
    public_keys.write_text(json.dumps({"keys": [jwk]}))
    subjects = [f"auth0|ingestion-test-{uuid4()}" for _ in range(2)]

    def auth(index):
        now = int(time.time())
        token = jwt.encode(
            {"sub": subjects[index], "iss": f"https://{DOMAIN}/", "aud": AUDIENCE,
             "iat": now, "exp": now + 300},
            key, algorithm="RS256", headers={"kid": "integration-key"},
        )
        return {"Authorization": f"Bearer {token}"}

    engine = create_engine(url, hide_parameters=True)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    originals = []
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            with background(
                environment, str(Path(__file__).resolve()), str(public_keys), str(listener.fileno()),
                pass_fds=(listener.fileno(),),
            ) as api, httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False,
            ) as client:
                def api_ready():
                    assert api.poll() is None, "Integration API process exited before readiness"
                    try:
                        return client.get("/health", timeout=0.25).status_code == 200
                    except httpx.TransportError:
                        return False

                wait_for(api_ready, "API liveness")
                for index in range(2):
                    assert client.post("/candidates", headers=auth(index), json={}).status_code == 201
                yield SimpleNamespace(
                    client=client, auth=auth, sessions=sessions, storage=storage,
                    environment=environment, originals=originals,
                )
    finally:
        try:
            with engine.begin() as connection:
                connection.execute(delete(User).where(User.auth_provider_subject.in_(subjects)))
            for key in originals:
                storage.delete(key)
        finally:
            engine.dispose()
            storage.client.close()
            get_cv_storage.cache_clear()


def upload(services, data, file_format, filename):
    response = services.client.post(
        UPLOAD, headers=services.auth(0), files={"file": (filename, data, file_format.value)},
    )
    assert response.status_code == 202, response.json()
    receipt = response.json()
    document_id = UUID(receipt["id"])
    services.originals.append(original_key(document_id))
    assert receipt == {"id": str(document_id), "document_type": "CV", "status": "PENDING"}
    return document_id


def wait_for_status(services, document_id, status):
    def detail():
        response = services.client.get(f"{DOCUMENTS}/{document_id}", headers=services.auth(0))
        assert response.status_code == 200, response.json()
        data = response.json()
        return data if data["status"] == status else None
    return wait_for(detail, f"CV status {status}")


def dispatch_once(environment):
    return subprocess.run(
        [sys.executable, "-m", "app.worker", "dispatch", "--once"], cwd=ROOT, env=environment,
        capture_output=True, timeout=15, check=False,
    )


def test_upload_to_text_with_two_user_isolation_and_explicit_retry(services, make_pdf, make_docx):
    pdf, docx = make_pdf(), make_docx()
    pdf_id = upload(services, pdf, CVFormat.PDF, "synthetic.pdf")
    docx_id = upload(services, docx, CVFormat.DOCX, "synthetic.docx")
    pdf_key, docx_key = original_key(pdf_id), original_key(docx_id)
    with services.sessions() as session:
        for document_id in (pdf_id, docx_id):
            assert session.get(CVIngestionJob, document_id).attempts == 0
    assert wait_for_status(services, pdf_id, "PENDING")["extracted_text"] is None
    foreign = services.auth(1)
    assert services.client.get(DOCUMENTS, headers=foreign).json()["items"] == []
    assert services.client.get(f"{DOCUMENTS}/{pdf_id}", headers=foreign).status_code == 404
    assert services.client.post(f"{DOCUMENTS}/{docx_id}/retry", headers=foreign).status_code == 404
    with httpx.Client(trust_env=False) as client:
        endpoint = services.environment["CV_S3_ENDPOINT_URL"]
        response = client.get(f"{endpoint}/{services.storage.bucket}/{pdf_key}", timeout=5)
        assert response.status_code == 403

    services.storage.delete(docx_key)
    dispatched = dispatch_once(services.environment)
    assert dispatched.returncode == 0
    with Redis.from_url(services.environment["CV_REDIS_URL"], decode_responses=True) as redis:
        members = redis.zrange(QUEUE_KEY, 0, -1)
        assert set(members) == {f"{pdf_id.hex}:1:1", f"{docx_id.hex}:1:1"}

    with (
        background(services.environment, "-m", "app.worker", "dispatch"),
        background(services.environment, "-m", "app.worker", "worker"),
    ):
        success = wait_for_status(services, pdf_id, "SUCCEEDED")
        assert success["extracted_text"] == "Synthetic PDF CV"
        assert "storage_key" not in success
        failure = wait_for_status(services, docx_id, "FAILED")
        assert failure["failure_code"] == "SOURCE_MISSING" and failure["extracted_text"] is None

        services.storage.put(docx_key, io.BytesIO(docx), len(docx), CVFormat.DOCX)
        retry = services.client.post(f"{DOCUMENTS}/{docx_id}/retry", headers=services.auth(0))
        assert retry.status_code == 202 and retry.json()["status"] == "PENDING"
        assert wait_for_status(services, docx_id, "SUCCEEDED")["extracted_text"] == "Synthetic DOCX CV"


def test_dispatch_recovers_after_redis_connection_loss(services):
    response = services.client.post(
        "/candidates/me/cv", headers=services.auth(0), json={"text": "Synthetic pasted CV"},
    )
    assert response.status_code == 202
    document_id = UUID(response.json()["id"])
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        port = unavailable.getsockname()[1]
        failed_dispatch = dispatch_once({
            **services.environment, "CV_REDIS_URL": f"redis://127.0.0.1:{port}/0",
        })
    assert failed_dispatch.returncode == 1
    assert b"CV worker command failed" in failed_dispatch.stderr
    assert wait_for_status(services, document_id, "PENDING")["extracted_text"] is None
    with (
        background(services.environment, "-m", "app.worker", "dispatch"),
        background(services.environment, "-m", "app.worker", "worker"),
    ):
        assert (
            wait_for_status(services, document_id, "SUCCEEDED")["extracted_text"]
            == "Synthetic pasted CV"
        )


def test_terminated_worker_lease_is_recovered_by_another_process(services, make_pdf):
    document_id = upload(services, make_pdf(), CVFormat.PDF, "synthetic.pdf")
    with (
        socket.socket() as stalled_storage,
        background(services.environment, "-m", "app.worker", "dispatch"),
    ):
        stalled_storage.bind(("127.0.0.1", 0))
        stalled_storage.listen()
        port = stalled_storage.getsockname()[1]
        stalled_worker = {**services.environment, "CV_S3_ENDPOINT_URL": f"http://127.0.0.1:{port}"}
        with background(stalled_worker, "-m", "app.worker", "worker") as worker:
            wait_for_status(services, document_id, "PROCESSING")
            worker.kill()
            worker.wait(timeout=5)
        with background(services.environment, "-m", "app.worker", "worker"):
            assert (
                wait_for_status(services, document_id, "SUCCEEDED")["extracted_text"]
                == "Synthetic PDF CV"
            )
    with services.sessions() as session:
        job = session.get(CVIngestionJob, document_id)
        assert job.attempts == 2 and job.generation == 1 and job.lease_expires_at is None


if __name__ == "__main__":
    serve_api(Path(sys.argv[1]), int(sys.argv[2]))
