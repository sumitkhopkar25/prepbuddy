"""Policy examples contain only synthetic profile facts and evidence pointers."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.profiles.schemas import ProfileSnapshot
from app.scoring.policy import evaluate, roadmap
from app.taxonomy.catalog import load_catalog

ROLES = load_catalog().roles
BACKEND = ROLES[0]


def profile(*, verified=(), sources=None, corrected=(), **fields):
    return ProfileSnapshot(
        id=uuid4(),
        version=2,
        source_document_id=uuid4(),
        reviewed_draft_id=uuid4(),
        is_active=True,
        is_user_confirmed=True,
        created_at=datetime.now(UTC),
        fields={
            "current_role": None,
            "experience_years": None,
            "skills": [],
            "projects": [],
            "domains": [],
            "achievements": [],
            "seniority_signals": [],
            **fields,
        },
        skill_sources=sources or {},
        corrected_fields=list(corrected),
        evidence=[
            {
                "field_name": field,
                "excerpt": "synthetic-private-excerpt",
                "start_offset": 0,
                "end_offset": 25,
            }
            for field in verified
        ],
        confirmed_version_id=None,
        is_reviewable=False,
    )


def test_deterministic_totals_unknowns_and_correction_provenance():
    snapshot = profile(
        skills=["ＰＹＴＨＯＮ", "sql", "Docker", "JavaScript"],
        sources={"ＰＹＴＨＯＮ": "CV", "sql": "CV", "Docker": "USER"},
        verified=["skills.0", "skills.1", "projects.0", "current_role"],
        corrected=["experience_years", "skills", "seniority_signals"],
        current_role="Senior Backend Engineer",
        experience_years="1.0",
        projects=["Built and tested a Python service"],
        seniority_signals=["Mentored developers"],
    )
    result = evaluate(snapshot, BACKEND)
    assert [d.maximum for d in result.dimensions] == [40, 20, 15, 15, 10]
    assert [d.score for d in result.dimensions] == [20, 7, 15, 15, 0]
    assert result.score == 57 and result.covered_dimensions == 4
    skills, experience, seniority, _, interview = result.dimensions
    assert [e.source for e in skills.evidence] == ["CV", "CV", "CV", "USER"]
    assert [e.source for e in experience.evidence] == ["CV", "USER"]
    assert seniority.evidence[-1].source == "USER"
    assert "REST APIs" in skills.action
    assert interview.unknowns and not interview.evidence
    assert "synthetic-private-excerpt" not in result.model_dump_json()
    assert evaluate(snapshot, BACKEND) == result
    assert [p.dimension for p in roadmap([result])] == [
        "Skills",
        "Relevant experience",
        "Interview readiness",
    ]


def test_no_assessment_is_not_renormalized_or_inferred_from_unrelated_experience():
    empty = profile(
        current_role="Accountant",
        experience_years="8.0",
        projects=[{"historical": "Python"}],
        seniority_signals=None,
    )
    comparisons = [evaluate(empty, role) for role in ROLES[:3]]
    for result in comparisons:
        assert result.score == 0 and result.covered_dimensions == 0
        assert all(d.unknowns and not d.evidence for d in result.dimensions)
    steps = roadmap(comparisons)
    assert [s.role.id for s in steps] == [r.id for r in ROLES[:3]]
    assert len({s.action for s in steps}) == 3
    assert all(s.dimension == "Skills" for s in steps)
    assert roadmap(comparisons) == steps


@pytest.mark.parametrize(
    "project,verified,skill_score,proof_score",
    [
        ("Built a Python service", True, 8, 15),
        ("Built and monitored a Python service", True, 10, 15),
        ("Built and tested a Python service", False, 6, 8),
        ("Built a service without Python", True, 6, 0),
        ("Built a service. Tested Python in a tutorial", True, 6, 0),
        ("Built a service but didn't use Python", True, 6, 0),
        ("Built a service with Pythonic syntax and NoSQL", True, 6, 0),
        ("Learning Python", True, 6, 0),
        ("Python", True, 6, 0),
    ],
)
def test_skill_presence_application_and_depth_are_distinct(
    project, verified, skill_score, proof_score
):
    candidate = profile(
        skills=["Python"],
        sources={"Python": "CV"},
        projects=[project],
        verified=["skills.0", "projects.0"] if verified else ["skills.0"],
    )
    result = evaluate(candidate, BACKEND)
    assert result.dimensions[0].score == skill_score
    assert result.dimensions[3].score == proof_score


def test_maximum_demonstrable_score_and_policy_boundaries():
    snapshot = profile(
        skills=BACKEND.skills,
        sources={s: "CV" for s in BACKEND.skills},
        projects=["Built and tested Python, SQL, REST APIs and Docker components"],
        verified=["projects.0", *(f"skills.{i}" for i in range(4))],
        experience_years="20.0",
        current_role="Lead Backend Engineer",
        seniority_signals=["Led a small team"],
    )
    result = evaluate(snapshot, BACKEND)
    assert result.score == 90
    assert roadmap([result])[0].dimension == "Interview readiness"
    for field in ["is_active", "is_user_confirmed"]:
        with pytest.raises(ValueError):
            evaluate(snapshot.model_copy(update={field: False}), BACKEND)
