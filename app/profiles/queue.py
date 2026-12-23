"""Dispatch profile extraction attempts using an independent Redis key."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from app.ingestion.queue import RedisTicketQueue
from app.profiles.jobs import ProfileTicket, reserve

QUEUE_KEY = "prepbuddy:profile-extraction"


class ProfileQueue(RedisTicketQueue):
    def __init__(self, url: str) -> None:
        super().__init__(url, QUEUE_KEY)

    def publish(self, tickets: list[ProfileTicket]) -> None:
        self.publish_members(
            [f"{ticket.run_id.hex}:{ticket.generation}:{ticket.attempt}" for ticket in tickets]
        )

    def receive(self) -> ProfileTicket | None:
        try:
            member = self.receive_member()
            if member is None:
                return None
            run_id, generation, attempt = member.split(":")
            return ProfileTicket(UUID(hex=run_id), int(generation), int(attempt))
        except ValueError:
            return None


def dispatch_profiles(
    sessions: Callable[[], Session],
    queue: ProfileQueue,
    redelivery_seconds: int,
) -> int:
    with sessions() as session:
        tickets = reserve(session, redelivery_seconds)
    if tickets:
        queue.publish(tickets)
    return len(tickets)
