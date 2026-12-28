"""Read or atomically generate one owned baseline for the exact current inputs."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import BaselineEvaluation, CandidateProfileVersion, FitEvaluation
from app.profiles.service import get_profile, version_query
from app.scoring import policy
from app.scoring.schemas import Baseline, Comparison, GenerateBaseline, Result
from app.target_roles import InputConflict
from app.target_roles.service import Preferences, preferences


def _result(session: Session, group: BaselineEvaluation, prefs: Preferences) -> Result:
    fits = session.scalars(
        select(FitEvaluation).where(
            FitEvaluation.baseline_id == group.id,
            FitEvaluation.candidate_profile_version_id == group.candidate_profile_version_id,
            FitEvaluation.scoring_policy_version == group.scoring_policy_version,
            FitEvaluation.candidate_target_role_id.in_([target.id for _, target in prefs.selected]),
        )
    )
    by_target = {fit.candidate_target_role_id: fit for fit in fits}
    comparisons = [
        Comparison.model_validate(by_target[target.id].score_breakdown["comparison"])
        for _, target in prefs.selected
    ]
    if [c.role.id for c in comparisons] != [role.id for role, _ in prefs.selected]:
        raise RuntimeError("Baseline roles do not match")
    return Result(id=group.id, comparisons=comparisons, roadmap=group.roadmap)


def _generate(session: Session, owner: UUID, prefs: Preferences, inputs: dict) -> Result:
    profile = get_profile(session, owner, inputs["candidate_profile_version_id"])
    selected = prefs.selected
    comparisons = [policy.evaluate(profile, role) for role, _ in selected]
    priorities = policy.roadmap(comparisons)
    group = BaselineEvaluation(
        **inputs,
        roadmap=[item.model_dump(mode="json") for item in priorities],
    )
    session.add(group)
    session.flush()
    versions = dict(
        session.execute(
            select(
                FitEvaluation.candidate_target_role_id, func.max(FitEvaluation.evaluation_version)
            )
            .where(
                FitEvaluation.candidate_profile_version_id == profile.id,
                FitEvaluation.candidate_target_role_id.in_([target.id for _, target in selected]),
            )
            .group_by(FitEvaluation.candidate_target_role_id)
        ).all()
    )
    for (role, target), comparison in zip(selected, comparisons, strict=True):
        dimensions = comparison.dimensions
        skills, experience, seniority, projects, interview = dimensions
        session.add(
            FitEvaluation(
                baseline_id=group.id,
                candidate_profile_version_id=profile.id,
                candidate_target_role_id=target.id,
                evaluation_version=versions.get(target.id, 0) + 1,
                scoring_policy_version=policy.VERSION,
                overall_score=comparison.score,
                skill_score=skills.score,
                experience_score=experience.score,
                seniority_score=seniority.score,
                project_proof_score=projects.score,
                interview_readiness_score=interview.score,
                strengths=[e.label for d in dimensions for e in d.evidence],
                gaps=[gap for d in dimensions for gap in d.unknowns],
                recommendations=[d.action for d in dimensions if d.action],
                score_breakdown={
                    "esco_version": prefs.catalog.esco_version,
                    "criteria": role.model_dump(mode="json"),
                    "comparison": comparison.model_dump(mode="json"),
                },
            )
        )
    result = Result(id=group.id, comparisons=comparisons, roadmap=priorities)
    session.commit()
    return result


def baseline(
    session: Session,
    owner: UUID,
    request: GenerateBaseline | None = None,
) -> tuple[Baseline, bool]:
    prefs = preferences(session, owner)
    candidate = prefs.candidate
    profile = session.execute(
        version_query(candidate.id)
        .with_only_columns(CandidateProfileVersion.id, CandidateProfileVersion.version)
        .where(CandidateProfileVersion.is_active, CandidateProfileVersion.is_user_confirmed)
    ).one_or_none()
    direction = prefs.snapshot()
    if request and (
        not profile
        or profile.id != request.observed_active_version_id
        or direction.mode != "SELECTED"
        or direction.revision != request.observed_direction_revision
    ):
        raise InputConflict

    state = Baseline(
        status="NO_ACTIVE_PROFILE",
        direction=direction,
        active_profile_id=profile.id if profile else None,
        profile_version=profile.version if profile else None,
        catalog_revision=prefs.catalog.revision,
        scoring_policy_version=policy.VERSION,
    )
    if not profile:
        return state, False
    if direction.mode != "SELECTED":
        state.status = "UNDECIDED" if direction.mode == "UNDECIDED" else "NO_DIRECTION"
        return state, False

    inputs = {
        "candidate_id": candidate.id,
        "candidate_profile_version_id": profile.id,
        "direction_revision": direction.revision,
        "catalog_revision": state.catalog_revision,
        "scoring_policy_version": policy.VERSION,
    }
    group = session.scalar(select(BaselineEvaluation).filter_by(**inputs))
    if group is not None:
        state.result = _result(session, group, prefs)
        state.status = "CURRENT"
        return state, False
    if request is None:
        previous = session.scalar(
            select(BaselineEvaluation.id)
            .where(BaselineEvaluation.candidate_id == candidate.id)
            .limit(1)
        )
        state.status = "STALE" if previous else "NOT_GENERATED"
        return state, False

    state.result = _generate(session, owner, prefs, inputs)
    state.status = "CURRENT"
    return state, True
