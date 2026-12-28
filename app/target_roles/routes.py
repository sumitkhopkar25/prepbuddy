"""Private, synchronous target selection and zero-job baseline endpoints."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response

from app.candidates import CandidateNotFound
from app.identity.dependencies import get_current_user
from app.identity.service import LocalUser
from app.private_route import PrivateRequestRoute
from app.scoring.schemas import Baseline, GenerateBaseline
from app.target_roles import InputConflict, UnsupportedRole
from app.target_roles.schemas import Direction, DirectionChange, RoleCatalog

User = Annotated[LocalUser, Depends(get_current_user)]


class TargetRoute(PrivateRequestRoute):
    resource = "target direction"


router = APIRouter(route_class=TargetRoute)


@contextmanager
def _session() -> Iterator:
    try:
        from app.db.session import SessionLocal

        with SessionLocal() as session:
            yield session
    except CandidateNotFound:
        raise HTTPException(404, "Candidate not found") from None
    except UnsupportedRole:
        raise HTTPException(422, "Invalid target direction request") from None
    except InputConflict:
        raise HTTPException(409, "Check your active profile and target direction") from None
    except Exception:  # noqa: BLE001 - prevent disclosure of private data and configuration
        raise HTTPException(503, "Target direction service unavailable") from None


@router.get("/taxonomy/target-roles")
def target_roles(user: User) -> RoleCatalog:
    from app.target_roles import service

    with _session() as session:
        return service.list_roles(session)


@router.get("/candidates/me/target-direction")
def get_direction(user: User) -> Direction:
    from app.target_roles import service

    with _session() as session:
        return service.preferences(session, UUID(user.id)).snapshot()


@router.put("/candidates/me/target-direction")
def save_direction(data: DirectionChange, user: User) -> Direction:
    from app.target_roles import service

    with _session() as session:
        return service.replace(session, UUID(user.id), data)


@router.get("/candidates/me/baseline")
def get_baseline(user: User) -> Baseline:
    from app.scoring import service

    with _session() as session:
        return service.baseline(session, UUID(user.id))[0]


@router.post("/candidates/me/baseline", status_code=201, responses={200: {"model": Baseline}})
def generate_baseline(data: GenerateBaseline, user: User, response: Response) -> Baseline:
    from app.scoring import service

    with _session() as session:
        result, created = service.baseline(session, UUID(user.id), data)
    if not created:
        response.status_code = 200
    return result
