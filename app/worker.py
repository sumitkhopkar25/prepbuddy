"""Entrypoints for document and profile dispatch, workers, and orphan reconciliation."""

import argparse
import json
import logging
import signal
from collections.abc import Callable
from threading import Event

from app.ingestion.parsers import IsolatedCVParser
from app.ingestion.processing import process_cv
from app.ingestion.queue import RedisCVQueue, dispatch_once
from app.ingestion.settings import get_worker_settings
from app.ingestion.storage import get_cv_storage, reconcile_orphans
from app.profiles.jobs import process as process_profile
from app.profiles.openai import get_extractor
from app.profiles.queue import ProfileQueue, dispatch_profiles

logger = logging.getLogger(__name__)


def _run_loop(action: Callable[[], object], interval: float) -> None:
    stop = Event()

    def request_stop(*_args) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    while not stop.is_set():
        try:
            action()
        except Exception:  # noqa: BLE001 - keep the loop running through provider failures
            # Provider and database exceptions can include credentials or CV contents.
            logger.warning("CV worker operation failed, waiting before retry")
            stop.wait(2)
        else:
            stop.wait(interval)


def main(argv: list[str] | None = None, *, load_extractor=get_extractor) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    dispatch = commands.add_parser("dispatch", help="Deliver due tickets and recover expired leases")
    dispatch.add_argument("--once", action="store_true")
    commands.add_parser("worker", help="Process CV tickets from Redis")
    commands.add_parser("profile-worker", help="Process profile extraction tickets from Redis")
    reconcile = commands.add_parser("reconcile", help="Check one page for unreferenced originals")
    reconcile.add_argument("--cursor", help="Continue from the previous page")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        from app.db.session import SessionLocal

        if args.command == "reconcile":
            deleted, cursor = reconcile_orphans(SessionLocal, get_cv_storage(), args.cursor)
            print(json.dumps({"deleted": deleted, "next_cursor": cursor}))
            return 0

        settings = get_worker_settings()
        redis_url = settings.redis_url.get_secret_value()
        if args.command == "profile-worker":
            profiles = ProfileQueue(redis_url)
            try:
                def extract_profile() -> None:
                    ticket = profiles.receive()
                    if ticket is not None:
                        process_profile(SessionLocal, ticket, load_extractor)

                _run_loop(extract_profile, interval=0)
            finally:
                profiles.close()
            return 0

        queue = RedisCVQueue(redis_url)
        profiles = ProfileQueue(redis_url) if args.command == "dispatch" else None
        try:
            if args.command == "dispatch":
                def deliver() -> None:
                    # Reserve both queues even if delivery for the first one fails.
                    try:
                        dispatch_once(SessionLocal, queue, settings.dispatch_redelivery_seconds)
                    finally:
                        dispatch_profiles(SessionLocal, profiles, settings.dispatch_redelivery_seconds)

                if args.once:
                    deliver()
                else:
                    _run_loop(deliver, interval=1)
            else:
                cv_parser = IsolatedCVParser()

                def work() -> None:
                    ticket = queue.receive()
                    if ticket is not None:
                        process_cv(
                            SessionLocal, ticket, cv_parser, get_cv_storage,
                            settings.worker_lease_seconds,
                        )

                _run_loop(work, interval=0)
        finally:
            queue.close()
            if profiles is not None:
                profiles.close()
    except Exception:  # noqa: BLE001 - keep provider configuration out of CLI errors
        logger.error("CV worker command failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
