"""Pure target-role policy. Inputs come from one confirmed profile and one catalog."""

import re
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal

from app.db.enums import SourceType
from app.profiles.schemas import ProfileSnapshot, skill_key
from app.scoring.schemas import Comparison, Dimension, EvidenceLink, Priority
from app.target_roles.schemas import RoleLabel
from app.taxonomy.catalog import Role

VERSION = "target-v1"
SENIOR = re.compile(r"^(?:senior|lead|staff|principal) ")
LEADERSHIP = re.compile(r"^(?:i )?(?:led|owned|mentored|managed) .+")
DELIVERY = re.compile(r"^(?:i )?(?:built|implemented|deployed|developed|shipped|created) .+")
DEPTH = re.compile(r"\b(?:tested|monitored|benchmarked)\b")
UNSUPPORTED = re.compile(
    r"\b(?:no|never|not|without|instead of|except|(?<!machine )learning|planned|"
    r"avoid(?:ed|ing)?|excluding|rather than)\b|n['’]t\b"
)
Projects = dict[str, tuple[EvidenceLink, bool]]


def _link(profile: ProfileSnapshot, path: str, label: str) -> EvidenceLink:
    field, _, index = path.partition(".")
    verified = any(ref.field_name == path for ref in profile.evidence)
    if field == "skills":
        skill = profile.fields.skills[int(index)]
        edited = profile.skill_sources.get(skill) == SourceType.USER
    else:
        edited = field in profile.corrected_fields and not verified
    return EvidenceLink(
        field_name=path, source="USER" if edited else "CV" if verified else "CONFIRMED", label=label
    )


def _claims(values: object) -> Iterator[tuple[int, str]]:
    if isinstance(values, list):
        for index, value in enumerate(values):
            if isinstance(value, str) and value.strip():
                # Do not transfer a delivery verb to a separate sentence or contrast.
                text = re.split(r"[.!?;](?:\s|$)|\b(?:but|however)\b", skill_key(value), 1)[0]
                if not UNSUPPORTED.search(text):
                    yield index, text


def _projects(profile: ProfileSnapshot, role: Role) -> Projects:
    # Match a whole criterion in a delivery statement. A skill list alone cannot
    # establish application, depth, or project proof.
    matches: Projects = {}
    for i, claim in _claims(profile.fields.projects):
        if not DELIVERY.match(claim):
            continue
        for skill in role.skills:
            if not re.search(
                rf"(?<![\w+#.-]){re.escape(skill_key(skill))}(?![\w+#]|[.-]\w)", claim
            ):
                continue
            depth = bool(DEPTH.search(claim))
            label = f"Project {i + 1} mentions {skill}"
            if depth:
                label += " with testing, monitoring or benchmarking"
            link = _link(profile, f"projects.{i}", label)
            previous = matches.get(skill)
            if not previous or (link.source == "CV", depth) > (
                previous[0].source == "CV",
                previous[1],
            ):
                matches[skill] = (link, depth)
    return matches


def _skills(profile: ProfileSnapshot, role: Role, projects: Projects) -> Dimension:
    labels = {skill_key(s): i for i, s in enumerate(profile.fields.skills) if s.strip()}
    points, evidence, unknowns, gaps = 0, [], [], []
    for criterion in role.criteria:
        skill = criterion.skill
        index = labels.get(skill_key(skill))
        if index is None:
            unknowns.append(f"Your skill list does not mention {skill}.")
            gaps.append((0, criterion.exercise))
            continue
        link = _link(profile, f"skills.{index}", skill)
        credit = 6 if link.source == "CV" else 4
        if link.source == "CV" and skill in projects:
            project, depth = projects[skill]
            if project.source == "CV":
                credit = 10 if depth else 8
                evidence.append(project)
        if credit < 10:
            gaps.append((credit, criterion.exercise))
            unknowns.append(f"To show depth in {skill}, include a tested example in your CV.")
        link.label = f"{skill} · {credit}/10"
        evidence.append(link)
        points += credit
    action = min(gaps, key=lambda gap: gap[0])[1] if gaps else None
    return Dimension(
        name="Skills", score=points, maximum=40, evidence=evidence, unknowns=unknowns, action=action
    )


def _experience(profile: ProfileSnapshot, role: Role, title: str) -> Dimension:
    years = profile.fields.experience_years
    titles = {SENIOR.sub("", skill_key(t)) for t in [role.label, *role.titles]}
    evidence, unknowns = [], []
    points = 0
    if SENIOR.sub("", title) in titles:
        evidence.append(_link(profile, "current_role", "Current title matches this direction"))
        if years is not None:
            ratio = min(Decimal(years) / role.years, Decimal(1))
            points = int((20 * ratio).to_integral_value(rounding=ROUND_HALF_UP))
            evidence.append(
                _link(
                    profile,
                    "experience_years",
                    f"{years} total years against a {role.years}-year reference. Role tenure is unknown.",
                )
            )
        else:
            unknowns.append("Duration of experience is unknown.")
    else:
        unknowns.append("Your current title does not establish experience in this direction.")
    return Dimension(
        name="Relevant experience",
        score=points,
        maximum=20,
        evidence=evidence,
        unknowns=unknowns,
        action="Map the dates and responsibilities of your most relevant work to this role."
        if points < 20
        else None,
    )


def _seniority(profile: ProfileSnapshot, title: str) -> Dimension:
    points, evidence, unknowns = 0, [], []
    if SENIOR.match(title) and not UNSUPPORTED.search(title):
        evidence.append(_link(profile, "current_role", "Senior title · 5/15"))
        points += 5
    else:
        unknowns.append("A senior title is unverified.")
    for i, claim in _claims(profile.fields.seniority_signals):
        if LEADERSHIP.match(claim):
            evidence.append(
                _link(profile, f"seniority_signals.{i}", "Ownership or mentoring · 10/15")
            )
            points += 10
            break
    else:
        unknowns.append("Ownership or mentoring is unverified.")
    return Dimension(
        name="Seniority",
        score=points,
        maximum=15,
        evidence=evidence,
        unknowns=unknowns,
        action="Prepare a story about a decision you owned, its scope and who it helped."
        if unknowns
        else None,
    )


def evaluate(profile: ProfileSnapshot, role: Role) -> Comparison:
    if not profile.is_active or not profile.is_user_confirmed:
        raise ValueError("An active confirmation is required")
    title = (
        skill_key(profile.fields.current_role)
        if (profile.fields.current_role or "").strip()
        else ""
    )
    projects = _projects(profile, role)
    proof = [link for link, _ in projects.values()]
    verified = any(link.source == "CV" for link in proof)
    dimensions = [
        _skills(profile, role, projects),
        _experience(profile, role, title),
        _seniority(profile, title),
        Dimension(
            name="Project proof",
            score=15 if verified else 8 if proof else 0,
            maximum=15,
            evidence=proof,
            unknowns=[]
            if verified
            else ["A CV-backed project using a target skill is unverified."],
            action=None if verified else role.project,
        ),
        Dimension(
            name="Interview readiness",
            score=0,
            maximum=10,
            evidence=[],
            unknowns=["The profile contains no assessment of interview performance."],
            action=f"Practise explaining a {role.skills[0]} design choice aloud and ask for feedback.",
        ),
    ]
    return Comparison(
        role=RoleLabel.model_validate(role),
        score=sum(d.score for d in dimensions),
        covered_dimensions=sum(bool(d.evidence) for d in dimensions),
        dimensions=dimensions,
    )


def roadmap(comparisons: list[Comparison]) -> list[Priority]:
    # First cover each selected role, then fill remaining places by point gap.
    # Python's stable sort preserves catalog and dimension order on ties.
    actions = []
    for comparison in comparisons:
        ranked = sorted(
            (d for d in comparison.dimensions if d.action),
            key=lambda d: d.score - d.maximum,
        )
        for rank, d in enumerate(ranked):
            priority = Priority(role=comparison.role, dimension=d.name, action=d.action)
            actions.append((rank > 0, d.score - d.maximum, priority))
    return [p for _, _, p in sorted(actions, key=lambda item: item[:2])[:3]]
