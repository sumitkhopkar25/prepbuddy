"""Run real CV ingestion against disposable PostgreSQL, Redis, and S3 services."""

from test_postgresql import main

if __name__ == "__main__":
    raise SystemExit(main(ingestion=True))
