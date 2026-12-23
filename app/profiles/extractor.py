"""Provider-neutral CV extraction and source verification."""

import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Protocol

from pydantic import Field

from app.profiles.schemas import (
    ClaimText,
    Evidence,
    PrivateInput,
    ProfileFields,
    Role,
    Skill,
    Years,
    skill_key,
)

logger = logging.getLogger(__name__)
PROMPT_VERSION = "cv-profile-3"
SCHEMA_VERSION = "cv-profile-2"
MAX_INPUT_CHARACTERS = 100_000
MAX_OUTPUT_BYTES = 192_000
MAX_EXCERPT = 600

_YEARS = r"(?P<years>[0-9]{1,3}(?:\.[0-9]+)?)\s*(?:years?|yrs?)\b"
_EXPERIENCE = (
    re.compile(rf"\bexperience\s*:\s*{_YEARS}"),
    re.compile(
        rf"(?<![\w.+/–—-])(?<![0-9],){_YEARS}['’]?\s+"
        r"(?:of\s+)?(?:[a-z]+[ -]+){0,3}experience\b"
    ),
)
_QUALIFIED_DURATION = re.compile(
    r"(?:[~≈<>≤≥]=?|\b(?:about|approximately|approx\.?|around|almost|nearly|roughly|circa|"
    r"over|under|minimum(?: of)?|maximum(?: of)?|"
    r"at least|at most|up to|more than|less than|to|or|between|and|"
    r"[0-9]+\s*[-‐‑‒–—−]))\s*$"
)
_DURATION_SUFFIX = re.compile(
    r"\s*(?:\+|\b(?:or (?:more|less|fewer|above|below)|and (?:up|counting)|"
    r"at (?:least|most)|minimum|maximum|approximately|roughly|plus)\b)"
)
_NEGATION = (
    r"\b(?:(?:no|without|lack of|(?:not|don['’]t|doesn['’]t) have) "
    r"(?:(?:any|prior|commercial|professional|hands-on|practical|relevant|direct|"
    r"production|previous|real-world|work) ){0,3}experience (?:with|in|using)|"
    r"(?:never|not|haven['’]t|hasn['’]t) (?:used|worked with)|"
    r"not (?:familiar|experienced|proficient) (?:with|in)|no|without)\b"
)
_UNSUPPORTED_CONTEXT = re.compile(
    rf"(?:{_NEGATION}|\b(?:interested in|planning to learn)|"
    r"(?<!machine )(?<!deep )(?<!reinforcement )(?<!e-)\blearning)\s*$"
)
_LIST_NEGATION = re.compile(_NEGATION)
_LIST_SEPARATOR = re.compile(r"(?:,\s*(?:(?:and|or|nor)\b)?|[/&]|\b(?:and|or|nor)\b)\s*")
_SKILL_ITEM = re.compile(r"[\w+#.-]*[\w+#-](?: [\w+#.-]*[\w+#-]){0,3}")
_NEW_CLAUSE = re.compile(
    r"\b(?:but|however|yet|whereas|although|i|we|used?|using|worked|with|"
    r"proficient|experienced|skills)\b"
)


class FailureCode(StrEnum):
    INPUT_UNAVAILABLE = "INPUT_UNAVAILABLE"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_CONFIGURATION = "PROVIDER_CONFIGURATION"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    PROCESSING_INTERRUPTED = "PROCESSING_INTERRUPTED"


class ExtractionFailure(Exception):
    def __init__(self, code: FailureCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class ExtractorSpec:
    provider: str
    model: str
    prompt: str = PROMPT_VERSION
    schema: str = SCHEMA_VERSION

    @property
    def revision(self) -> str:
        value = json.dumps([self.provider, self.model, self.prompt, self.schema])
        return hashlib.sha256(value.encode()).hexdigest()


class Extractor(Protocol):
    spec: ExtractorSpec

    def extract(self, text: str, timeout: float) -> bytes: ...


class QuotedClaim(PrivateInput):
    value: ClaimText
    excerpt: Annotated[str, Field(min_length=1, max_length=MAX_EXCERPT)]


class QuotedRole(QuotedClaim):
    value: Role


class QuotedSkill(QuotedClaim):
    value: Skill


class QuotedYears(QuotedClaim):
    value: Years


class QuotedProfile(PrivateInput):
    current_role: QuotedRole | None
    experience_years: QuotedYears | None
    skills: Annotated[list[QuotedSkill], Field(max_length=50)]
    projects: Annotated[list[QuotedClaim], Field(max_length=20)]
    domains: Annotated[list[QuotedClaim], Field(max_length=20)]
    achievements: Annotated[list[QuotedClaim], Field(max_length=20)]
    seniority_signals: Annotated[list[QuotedClaim], Field(max_length=20)]


@dataclass(frozen=True)
class VerifiedProfile:
    fields: ProfileFields
    evidence: list[Evidence]


class _Source:
    """Find unique quotes across PDF line wraps, retaining original character offsets."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.folded = re.sub(r"\s+", " ", text)
        self.offsets = [m.start() for m in re.finditer(r"\s+|\S", text)]
        self.offsets.append(len(text))

    def reference(self, field: str, claim: QuotedClaim) -> Evidence | None:
        quote = " ".join(claim.excerpt.split())
        position = self.folded.find(quote)
        if not quote or position < 0 or self.folded.find(quote, position + 1) != -1:
            return None
        start = self.offsets[position]
        end = self.offsets[position + len(quote)]
        if end - start > MAX_EXCERPT:
            return None
        reference = Evidence(
            field_name=field, excerpt=self.text[start:end], start_offset=start, end_offset=end
        )
        return reference if supports_claim(field, claim.value, self.text, reference) else None


def _normalized(value: str) -> str:
    # Keep one character per whitespace run so flattened matches still index the lines.
    folded = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", lambda m: "\n" if re.search(r"[\r\n\u2028\u2029]", m[0]) else " ", folded)


def _unsupported_claim(field: str, before: str) -> bool:
    flat = before.replace("\n", " ")
    if _UNSUPPORTED_CONTEXT.search(flat):
        return True
    if field != "skills":
        return False
    # Only propagate a cue across a connected list, never across headings or prose.
    cues = list(_LIST_NEGATION.finditer(flat))
    if not cues:
        return False
    # A separator consumes the following line wrap. Other breaks end the list.
    items = _LIST_SEPARATOR.split(before[cues[-1].end() :].lstrip())
    return (
        len(items) > 1
        and not items[-1]
        and all(
            _SKILL_ITEM.fullmatch(item.strip(" ")) and not _NEW_CLAUSE.search(item)
            for item in items[:-1]
        )
    )


def supports_claim(field: str, value: str, text: str, reference: Evidence) -> bool:
    start, end = reference.start_offset, reference.end_offset
    if start is None or end is None or start < 0 or end <= start or end > len(text):
        return False
    if text[start:end] != reference.excerpt:
        return False

    excerpt = _normalized(reference.excerpt)
    claim = _normalized(value).strip().replace("\n", " ")
    if not claim or not excerpt.strip():
        return False
    # A provider can omit qualifiers on either side of a quoted phrase.
    preceding = text[max(0, start - MAX_EXCERPT) : start]
    following = text[end : end + 100]
    prefix, suffix = _normalized(preceding), _normalized(following)
    lines = prefix + excerpt + suffix
    context = lines.replace("\n", " ")
    excerpt_end = len(prefix) + len(excerpt)
    if field == "experience_years":
        if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9])?", claim):
            return False
        return any(
            len(prefix) <= match.start()
            and match.end() <= excerpt_end
            and Decimal(match["years"]) == Decimal(claim)
            and not _QUALIFIED_DURATION.search(context[: match.start()])
            # The words between "years" and "experience" can also express a bound.
            and not _DURATION_SUFFIX.search(match[0])
            and not _DURATION_SUFFIX.match(context, match.end())
            and not _UNSUPPORTED_CONTEXT.search(context[: match.start()])
            for pattern in _EXPERIENCE
            for match in pattern.finditer(context)
        )

    phrase = re.compile(rf"(?<![\w+#])(?<!\w[.-]){re.escape(claim)}(?![\w+#]|[.-]\w)")
    return any(
        len(prefix) <= match.start()
        and match.end() <= excerpt_end
        and not _unsupported_claim(field, lines[: match.start()])
        for match in phrase.finditer(context)
    )


def _claim_key(field: str, value: str) -> str:
    return skill_key(value) if field == "skills" else " ".join(value.split())


def verify_profile(text: str, output: bytes) -> VerifiedProfile:
    if len(output) > MAX_OUTPUT_BYTES:
        logger.warning("Profile output exceeded the byte limit")
        raise ExtractionFailure(FailureCode.INVALID_OUTPUT)
    try:
        profile = QuotedProfile.model_validate_json(output)
        claims = {name: getattr(profile, name) for name in QuotedProfile.model_fields}
        fields = ProfileFields.model_validate(
            {
                name: [item.value for item in claim]
                if isinstance(claim, list)
                else claim.value
                if claim is not None
                else None
                for name, claim in claims.items()
            }
        ).model_dump()
    except ValueError:
        logger.warning("Profile output failed schema validation")
        raise ExtractionFailure(FailureCode.INVALID_OUTPUT) from None

    source = _Source(text)
    evidence = []
    for name, claim in claims.items():
        if isinstance(claim, list):
            references = {}
            for item in claim:
                reference = source.reference(name, item)
                if reference is not None:
                    references.setdefault(_claim_key(name, item.value), reference)

            supported = []
            for value in fields[name]:
                reference = references.get(_claim_key(name, value))
                if reference is not None:
                    evidence.append(
                        reference.model_copy(update={"field_name": f"{name}.{len(supported)}"})
                    )
                    supported.append(value)
            fields[name] = supported
        elif claim is not None:
            reference = source.reference(name, claim)
            if reference is not None:
                evidence.append(reference)
            else:
                fields[name] = None
    if not evidence:
        logger.warning("Profile output contained no uniquely supported claims")
        raise ExtractionFailure(FailureCode.INVALID_OUTPUT)
    return VerifiedProfile(ProfileFields.model_validate(fields), evidence)
