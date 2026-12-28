"""Run migrations and pytest against a disposable local PostgreSQL + pgvector container."""

import os
import secrets
import shlex
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main(args: list[str] | None = None, *, ingestion: bool = False) -> int:
    args = sys.argv[1:] if args is None else args
    environment = os.environ.copy()
    environment["COMPOSE_DISABLE_ENV_FILE"] = "1"
    environment.pop("PREPBUDDY_TEST_INGESTION", None)
    password = secrets.token_hex(24)
    redacted = [password]
    environment["PREPBUDDY_TEST_PASSWORD"] = password
    compose = [
        "docker", "compose", "--project-name", f"prepbuddy-test-{uuid4().hex[:12]}",
        "--file", str(ROOT / "compose.test.yaml"),
    ]
    if ingestion:
        compose += ["--file", str(ROOT / "compose.ingestion.yaml")]
        access_key = secrets.token_hex(12)
        secret_key = secrets.token_hex(24)
        redacted += [access_key, secret_key]
        environment.update(
            CV_REDIS_PUBLISHED_PORT="0",
            CV_S3_PUBLISHED_PORT="0",
            CV_S3_BUCKET="prepbuddy-test-cvs",
            CV_S3_REGION="us-east-1",
            CV_S3_ACCESS_KEY_ID=access_key,
            CV_S3_SECRET_ACCESS_KEY=secret_key,
        )

    def run(command: list[str], *, quiet: bool = False) -> subprocess.CompletedProcess:
        result = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True, check=False,
        )
        if not quiet or result.returncode:
            output = result.stdout + result.stderr
            for value in redacted:
                output = output.replace(value, "[redacted]")
            print(output, end="", flush=True)
        return result

    def published_port(service: str, target: str) -> int:
        result = run([*compose, "port", service, target], quiet=True)
        if result.returncode:
            raise ValueError("The test service did not publish a port")
        host, port = result.stdout.strip().rsplit(":", 1)
        if host != "127.0.0.1" or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError("Docker did not publish the expected loopback port")
        return int(port)

    try:
        if run(["docker", "info"], quiet=True).returncode:
            print("Docker is unavailable. Start Docker Desktop and enable this WSL distro.")
            return 1
        if run(["docker", "compose", "version"], quiet=True).returncode:
            return 1
    except OSError:
        print("Docker with Compose is required. Start Docker Desktop and enable WSL integration.")
        return 1

    result_code = 1
    try:
        services = "PostgreSQL, Redis, and S3" if ingestion else "PostgreSQL"
        print(f"Starting isolated {services} test services...", flush=True)
        if run([*compose, "up", "--detach", "--wait", "--wait-timeout", "60"]).returncode:
            return 1
        port = published_port("postgres", "5432")
        url = f"postgresql+psycopg://prepbuddy_test:{password}@127.0.0.1:{port}/prepbuddy_test"
        # Override both variables only in child processes; never read or modify the user's .env.
        environment["DATABASE_URL"] = url
        environment["PREPBUDDY_TEST_DATABASE_URL"] = url
        if ingestion:
            redis_port = published_port("redis", "6379")
            storage_port = published_port("storage", "8333")
            environment.update(
                PREPBUDDY_TEST_INGESTION="1",
                CV_REDIS_URL=f"redis://127.0.0.1:{redis_port}/0",
                CV_S3_ENDPOINT_URL=f"http://127.0.0.1:{storage_port}",
                CV_DISPATCH_REDELIVERY_SECONDS="2",
                CV_WORKER_LEASE_SECONDS="5",
            )
        print("Applying migrations to the test database...", flush=True)
        if run([sys.executable, "-m", "alembic", "upgrade", "head"]).returncode:
            return 1
        if run([sys.executable, "-m", "app.taxonomy.seed"]).returncode:
            return 1
        print(f"Running tests with {services} enabled...", flush=True)
        default_tests = ["-q"]
        if ingestion:
            default_tests.extend(("tests/test_ingestion_integration.py", "tests/test_profile_integration.py"))
        result_code = run([sys.executable, "-m", "pytest", *(args or default_tests)]).returncode
    except (OSError, ValueError):
        print("Test database setup failed; check Docker and its published port.")
        result_code = 1
    except KeyboardInterrupt:
        result_code = 130
    finally:
        print("Removing this run's test services...", flush=True)
        try:
            if run([*compose, "down", "--volumes"]).returncode:
                credentials = "CV_S3_ACCESS_KEY_ID=unused CV_S3_SECRET_ACCESS_KEY=unused " if ingestion else ""
                if ingestion:
                    credentials += "CV_S3_BUCKET=prepbuddy-test-cvs "
                print("Cleanup failed. Retry: " + credentials + "PREPBUDDY_TEST_PASSWORD=unused "
                      + shlex.join([*compose, "down", "--volumes"]))
                result_code = 1
        except OSError:
            print("Docker cleanup could not start for project " + compose[3])
            result_code = 1
    return result_code


if __name__ == "__main__":
    raise SystemExit(main())
