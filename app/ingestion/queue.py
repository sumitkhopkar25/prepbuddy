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


class RedisTicketQueue:
    def __init__(self, url: str, key: str) -> None:
        self.key = key
        self.client = Redis.from_url(
            url, socket_connect_timeout=3, socket_timeout=5, retry=Retry(NoBackoff(), 0),
            decode_responses=True,
        )

    def publish_members(self, members: list[str]) -> None:
        timestamp = time()
        # Repeated dispatch of a still-queued attempt occupies just one slot.
        self.client.zadd(self.key, dict.fromkeys(members, timestamp), nx=True)

    def receive_member(self) -> str | None:
        item = self.client.bzpopmin(self.key, timeout=2)
        if item is None:
            return None
        member = item[1]
        return member.decode("ascii") if isinstance(member, bytes) else member

    def close(self) -> None:
        self.client.close()


class RedisCVQueue(RedisTicketQueue):
    def __init__(self, url: str) -> None:
        super().__init__(url, QUEUE_KEY)

    def publish(self, tickets: list[DispatchTicket]) -> None:
        self.publish_members([
            f"{ticket.document_id.hex}:{ticket.generation}:{ticket.attempt}" for ticket in tickets
        ])

    def receive(self) -> DispatchTicket | None:
        try:
            member = self.receive_member()
            if member is None:
                return None
            document_id, generation, attempt = member.split(":")
            return DispatchTicket(UUID(hex=document_id), int(generation), int(attempt))
        except ValueError:
            return None


def dispatch_once(
    sessions: Callable[[], Session], queue: CVQueue, redelivery_seconds: int,
) -> int:
    with sessions() as session:
        tickets = recover_and_reserve(session, redelivery_seconds)
    if tickets:
        queue.publish(tickets)
    return len(tickets)
