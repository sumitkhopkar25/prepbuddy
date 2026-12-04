"""Entrypoints for CV dispatch, extraction workers, and orphan reconciliation."""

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    dispatch = commands.add_parser("dispatch", help="Deliver due tickets and recover expired leases")
    dispatch.add_argument("--once", action="store_true")
    commands.add_parser("worker", help="Process CV tickets from Redis")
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
        queue = RedisCVQueue(settings.redis_url.get_secret_value())
        try:
            if args.command == "dispatch":
                def deliver() -> int:
                    return dispatch_once(SessionLocal, queue, settings.dispatch_redelivery_seconds)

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
    except Exception:  # noqa: BLE001 - keep provider configuration out of CLI errors
        logger.error("CV worker command failed")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
