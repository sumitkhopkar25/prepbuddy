"""Deliver identifier-only CV tickets through Redis."""

from collections.abc import Callable
from time import time
from typing import Protocol
from uuid import UUID

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy.orm import Session

from app.ingestion.jobs import DispatchTicket, recover_and_reserve

QUEUE_KEY = "prepbuddy:cv-ingestion"


class CVQueue(Protocol):
    def publish(self, tickets: list[DispatchTicket]) -> None: ...


class RedisCVQueue:
    def __init__(self, url: str) -> None:
        self.client = Redis.from_url(
            url, socket_connect_timeout=3, socket_timeout=5, retry=Retry(NoBackoff(), 0),
            decode_responses=True,
        )

    def publish(self, tickets: list[DispatchTicket]) -> None:
        timestamp = time()
        members = {
            f"{ticket.document_id.hex}:{ticket.generation}:{ticket.attempt}": timestamp
            for ticket in tickets
        }
        # Repeated dispatch of a still-queued attempt occupies just one slot.
        self.client.zadd(QUEUE_KEY, members, nx=True)

    def receive(self) -> DispatchTicket | None:
        item = self.client.bzpopmin(QUEUE_KEY, timeout=2)
        if item is None:
            return None
        try:
            member = item[1]
            if isinstance(member, bytes):
                member = member.decode("ascii")
            document_id, generation, attempt = member.split(":")
            return DispatchTicket(UUID(hex=document_id), int(generation), int(attempt))
        except ValueError:
            return None

    def close(self) -> None:
        self.client.close()


def dispatch_once(
    sessions: Callable[[], Session], queue: CVQueue, redelivery_seconds: int,
) -> int:
    with sessions() as session:
        tickets = recover_and_reserve(session, redelivery_seconds)
    if tickets:
        queue.publish(tickets)
    return len(tickets)
