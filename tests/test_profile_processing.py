import json
import subprocess
import sys
from io import BytesIO
from time import monotonic
from types import SimpleNamespace

import pytest
from profile_fakes import FakeExtractor

from app.profiles import jobs, openai, openai_request
from app.profiles.extractor import (
    MAX_INPUT_CHARACTERS,
    ExtractionFailure,
    FailureCode,
    verify_profile,
)

TEXT = "🚀 Synthetic Engineer\nUsed Python to model examples."


def test_verification_normalizes_skills_and_preserves_character_offsets():
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output["skills"].append({"value": "ＰＹＴＨＯＮ", "excerpt": "Used Python"})
    verified = verify_profile(TEXT, json.dumps(output).encode())
    assert verified.fields.skills == ["Python"]
    assert verified.evidence[0].start_offset == 2
    for reference in verified.evidence:
        assert TEXT[reference.start_offset : reference.end_offset] == reference.excerpt


def test_verification_omits_claims_with_non_supporting_quotes():
    sql = "Built SQL dashboards"
    text = f"Synthetic Engineer\n{sql}. Used JavaScript. No Terraform experience."
    output = json.loads(FakeExtractor().extract(text, timeout=1))
    output.update(
        experience_years={"value": "12.0", "excerpt": sql},
        skills=[
            {"value": "SQL", "excerpt": sql},
            {"value": "Kubernetes", "excerpt": sql},
            {"value": "Java", "excerpt": "Java"},
            {"value": "Terraform", "excerpt": "Terraform"},
        ],
        achievements=[{"value": "Increased revenue by 25%", "excerpt": sql}],
    )
    verified = verify_profile(text, json.dumps(output).encode())
    assert verified.fields.experience_years is None
    assert verified.fields.skills == ["SQL"]
    assert verified.fields.achievements == []
    assert [reference.field_name for reference in verified.evidence] == ["current_role", "skills.0"]


@pytest.mark.parametrize("full_quote", [False, True])
@pytest.mark.parametrize(
    "sentence,expected",
    [
        ("No experience with Python.", []),
        ("No commercial experience with Python.", []),
        ("I do not have experience with Python.", []),
        ("I don't have any practical experience using Python.", []),
        ("I don’t have prior professional experience in Python.", []),
        ("No downtime\nExperience with Python.", ["Python"]),
        ("Without prior experience in Python.", []),
        ("No experience\nusing Python.", []),
        ("I have never used Python.", []),
        ("I have never\nused Python.", []),
        ("I haven't worked with Python.", []),
        ("I have used Python.", ["Python"]),
        ("Skills\nMachine Learning\nPython", ["Python"]),
        ("Skills\nDeep Learning\nPython", ["Python"]),
        ("Skills\nE-learning\nPython", ["Python"]),
        ("Currently learning Python.", []),
        ("Experience with Python.", ["Python"]),
        ("No experience with Rust. Experience with Python.", ["Python"]),
    ],
)
def test_skill_negation_checks_context_outside_quote(sentence, expected, full_quote):
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output["skills"][0]["excerpt"] = sentence if full_quote else "Python"
    verified = verify_profile(f"Synthetic Engineer\n{sentence}", json.dumps(output).encode())
    assert verified.fields.skills == expected
    assert len(verified.evidence) == 1 + len(expected)


@pytest.mark.parametrize("full_quote", [False, True])
@pytest.mark.parametrize(
    "sentence,expected",
    [
        ("No experience with Python or Java.", []),
        ("I have never used Python, Java, or Go.", []),
        ("No experience with Python and Java. Used Go.", ["Go"]),
        ("No Python or Java, but I use Go.", ["Go"]),
        ("No Python; experience with Java and Go.", ["Go", "Java"]),
        ("No Python, but I use Java and Go.", ["Go", "Java"]),
        ("No Python, I use Java and Go.", ["Go", "Java"]),
        ("Machine learning, Python and Java.", ["Java", "Python"]),
        ("Released without downtime\nSkills: Python, Docker", ["Docker", "Python"]),
        (
            "Released without downtime\nDocker, Kubernetes, Python",
            ["Docker", "Kubernetes", "Python"],
        ),
        ("No commercial experience with Java,\nKotlin, or\nScala.", []),
        ("I don't have experience\nusing Docker or Python.", []),
        ("No Java, Kotlin\nPython, Docker", ["Docker", "Python"]),
        ("Deployed with no data loss using Kubernetes, Terraform", ["Kubernetes", "Terraform"]),
        ("No experience with Java, Kotlin, or Scala.", []),
        ("No experience with Node.js, Machine Learning or Java.", []),
        ("Experience with Python, Java and Go.", ["Go", "Java", "Python"]),
    ],
)
def test_skill_list_negation_stops_at_new_clause(sentence, expected, full_quote):
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output["skills"] = [
        {"value": skill, "excerpt": sentence if full_quote else skill}
        for skill in (
            "Python",
            "Java",
            "Go",
            "Docker",
            "Kubernetes",
            "Terraform",
            "Kotlin",
            "Scala",
        )
        if skill in sentence
    ]
    verified = verify_profile(f"Synthetic Engineer\n{sentence}", json.dumps(output).encode())
    assert verified.fields.skills == expected
    assert len(verified.evidence) == 1 + len(expected)


@pytest.mark.parametrize(
    "sentence,excerpt,value,expected",
    [
        ("2,5 years of experience", "2,5 years of experience", "5", None),
        ("2,5 years of experience", "5 years of experience", "5", None),
        ("2.5 years of experience", "2.5 years of experience", "2.5", "2.5"),
        ("5 years or more of experience", "5 years or more of experience", "5", None),
        ("5 years or less of experience", "5 years or less of experience", "5", None),
        ("5 years minimum experience", "5 years minimum experience", "5", None),
        ("5 years of minimum experience", "5 years of minimum experience", "5", None),
        ("5 years of experience", "5 years of experience", "5", "5.0"),
    ],
)
def test_experience_requires_a_complete_unqualified_number(sentence, excerpt, value, expected):
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output["experience_years"] = {"value": value, "excerpt": excerpt}
    verified = verify_profile(f"{TEXT}\n{sentence}", json.dumps(output).encode())
    assert verified.fields.experience_years == expected
    assert any(ref.field_name == "experience_years" for ref in verified.evidence) == (
        expected is not None
    )


@pytest.mark.parametrize("full_quote", [False, True])
@pytest.mark.parametrize(
    "suffix,expected",
    [
        (" or more", None),
        ("\nor less", None),
        (" at least", None),
        (" in engineering", "4.5"),
        (". More details below.", "4.5"),
    ],
)
def test_experience_checks_qualifiers_after_quote(suffix, expected, full_quote):
    duration = "4.5 years of experience"
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output["experience_years"] = {
        "value": "4.5",
        "excerpt": duration + suffix if full_quote else duration,
    }
    verified = verify_profile(f"{TEXT}\n{duration}{suffix}", json.dumps(output).encode())
    assert verified.fields.experience_years == expected


@pytest.mark.parametrize("full_quote", [False, True])
@pytest.mark.parametrize(
    "prefix",
    [
        "3 - ",
        "3- ",
        "3 -",
        "3–",
        "3 — ",
        "2.5\n− ",
        "3‑ ",
        "nearly ",
        "roughly ",
        "almost ",
        "circa ",
        "approx. ",
        "~",
        "≈ ",
        ">",
        "≥ ",
        "< ",
        "≤",
        "<=",
        ">= ",
    ],
)
def test_qualified_experience_is_not_an_exact_duration(prefix, full_quote):
    duration = "5 years of experience"
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output["experience_years"] = {
        "value": "5",
        "excerpt": prefix + duration if full_quote else duration,
    }
    verified = verify_profile(f"{TEXT}\n{prefix}{duration}", json.dumps(output).encode())
    assert verified.fields.experience_years is None
    assert all(ref.field_name != "experience_years" for ref in verified.evidence)


@pytest.mark.parametrize(
    "excerpt,expected",
    [
        ("Experience: 4.5 years", "4.5"),
        ("4.5 years of software engineering experience", "4.5"),
        ("5 years of experience", None),
        ("4.5 years ago", None),
        ("3–4.5 years of experience", None),
        ("About 4.5 years of experience", None),
    ],
)
def test_experience_requires_an_explicit_matching_duration(excerpt, expected):
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output["experience_years"] = {"value": "4.5", "excerpt": excerpt}
    verified = verify_profile(f"{TEXT}\n{excerpt}.", json.dumps(output).encode())
    assert verified.fields.experience_years == expected


@pytest.mark.parametrize(
    "text,change",
    [
        (TEXT, {"current_role": None, "skills": [{"value": "Rust", "excerpt": "Wrote Rust"}]}),
        (TEXT + "\nUsed Python", {"current_role": None}),
        (TEXT, {"current_role": None, "skills": []}),
        (TEXT, {"experience_years": {"value": 2, "excerpt": "Used Python"}}),
        (TEXT, {"experience_years": {"value": "5+", "excerpt": "Used Python"}}),
        (TEXT, {"unexpected": True}),
        (TEXT, {"projects": [{"value": " " * 400, "excerpt": "Used Python"}]}),
    ],
)
def test_verification_rejects_unverifiable_or_invalid_provider_output(text, change):
    output = json.loads(FakeExtractor().extract(TEXT, timeout=1))
    output.update(change)
    with pytest.raises(ExtractionFailure, match="INVALID_OUTPUT"):
        verify_profile(text, json.dumps(output).encode())


def test_wrapped_quotes_are_stored_as_exact_original_spans():
    text = "🚀\tSynthetic\u00a0 Engineer\r\nUsed\n   Python to model examples."
    verified = verify_profile(text, FakeExtractor().extract(text, timeout=1))
    assert verified.fields.current_role == "Synthetic Engineer"
    assert verified.fields.skills == ["Python"]
    assert [ref.excerpt for ref in verified.evidence] == [
        "Synthetic\u00a0 Engineer",
        "Used\n   Python",
    ]
    for ref in verified.evidence:
        assert text[ref.start_offset : ref.end_offset] == ref.excerpt


@pytest.mark.parametrize(
    "text,change",
    [
        (TEXT, {"skills": [{"value": "Rust", "excerpt": "Wrote Rust"}]}),
        (TEXT + "\nUsed Python", {}),
        (TEXT + "\nUsed\nPython", {}),
        (
            TEXT.replace("Used Python", "No\nPython"),
            {"skills": [{"value": "Python", "excerpt": "Python"}]},
        ),
        (TEXT.replace("Used Python", "Used" + " " * 601 + "Python"), {}),
    ],
)
def test_unverifiable_claim_cannot_discard_verified_role(text, change):
    output = json.loads(FakeExtractor().extract(text, timeout=1))
    output.update(change)
    verified = verify_profile(text, json.dumps(output).encode())
    assert verified.fields.current_role == "Synthetic Engineer"
    assert verified.fields.skills == []
    assert [ref.field_name for ref in verified.evidence] == ["current_role"]


def test_omitted_claims_leave_only_verified_fields_and_contiguous_references():
    text = TEXT + "\nUsed SQL\nUsed Python"
    output = json.loads(FakeExtractor().extract(text, timeout=1))
    output["current_role"]["excerpt"] = "Misquoted role"
    output["skills"].extend(
        [
            {"value": "SQL", "excerpt": "Used SQL"},
            {"value": "Python", "excerpt": "Used Python to model examples."},
        ]
    )
    verified = verify_profile(text, json.dumps(output).encode())
    assert verified.fields.current_role is None
    assert verified.fields.skills == ["Python", "SQL"]
    assert [(ref.field_name, ref.excerpt) for ref in verified.evidence] == [
        ("skills.0", "Used Python to model examples."),
        ("skills.1", "Used SQL"),
    ]


def test_rejection_diagnostics_exclude_private_text_and_provider_values(caplog):
    for payload in (b'{"private":"model-value"}', FakeExtractor().extract(TEXT, timeout=1)):
        with pytest.raises(ExtractionFailure, match="INVALID_OUTPUT"):
            verify_profile("Private source text", payload)
    assert caplog.messages == [
        "Profile output failed schema validation",
        "Profile output contained no uniquely supported claims",
    ]


def test_worker_checks_the_authorized_revision_before_using_provider():
    def unexpected_use():
        return SimpleNamespace(spec=FakeExtractor.spec, extract=lambda *_: pytest.fail("Text sent"))

    assert (
        jobs._extract(jobs.Claim("prior-revision", TEXT), unexpected_use)
        == FailureCode.PROVIDER_CONFIGURATION
    )
    assert jobs.PROVIDER_TIMEOUT_SECONDS < jobs.LEASE_SECONDS


def test_isolated_worker_can_import_request_module_outside_checkout(tmp_path):
    subprocess.run(
        [sys.executable, "-I", "-c", "import app.profiles.openai_request"],
        cwd=tmp_path,
        env={},
        timeout=10,
        check=True,
    )


def test_large_profile_can_take_longer_than_thirty_seconds():
    skills = [f"Skill{i:02}" for i in range(50)]
    text = (TEXT + "\n" + ", ".join(skills)).ljust(MAX_INPUT_CHARACTERS, ".")
    output = json.loads(FakeExtractor().extract(text, timeout=1))
    output["skills"] = [{"value": skill, "excerpt": skill} for skill in skills]

    def slow_provider(source, timeout):
        assert source == text
        if timeout < 90:
            raise ExtractionFailure(FailureCode.PROVIDER_UNAVAILABLE)
        assert timeout <= jobs.LEASE_SECONDS - 45
        return json.dumps(output).encode()

    provider = SimpleNamespace(spec=FakeExtractor.spec, extract=slow_provider)
    result = jobs._extract(jobs.Claim(provider.spec.revision, text), lambda: provider)
    assert result.fields.skills == skills


@pytest.mark.parametrize(
    "key", ["synthetic\n", "synthetic\r\nextra", "synthetic key", "synthetic\t"]
)
def test_malformed_provider_key_is_a_configuration_failure(key, monkeypatch, caplog):
    settings = openai.ProfileProviderSettings(api_key=key, model="test-model")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("Started subprocess"))
    claim = jobs.Claim(openai.ExtractorSpec("openai", settings.model).revision, TEXT)
    result = jobs._extract(claim, lambda: openai.OpenAIExtractor(settings))
    assert result == FailureCode.PROVIDER_CONFIGURATION
    assert result not in jobs.TRANSIENT
    assert "synthetic" not in caplog.text


def test_child_header_failure_is_redacted_and_non_retryable(monkeypatch, capsys):
    payload = json.dumps({"key": "synthetic\n", "body": {}}).encode()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=BytesIO(payload)))

    def invalid_header(request):
        raise ValueError(request.get_header("Authorization"))

    monkeypatch.setattr(
        openai_request, "build_opener", lambda *_args: SimpleNamespace(open=invalid_header)
    )
    assert openai_request.main() == openai_request.RequestExit.CONFIGURATION
    assert capsys.readouterr() == ("", "")


def test_openai_request_uses_fixed_destination_and_no_tools(monkeypatch):
    extractor = openai.OpenAIExtractor(
        openai.ProfileProviderSettings(api_key="test-key", model="test-model")
    )
    payload = FakeExtractor().extract(TEXT, timeout=1)
    reply = {
        "status": "completed",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": payload.decode()}]},
        ],
    }

    def open_request(request):
        data = json.loads(request.data)
        assert request.full_url == "https://api.openai.com/v1/responses"
        assert request.get_header("Authorization") == "Bearer test-key"
        assert data["input"] == TEXT and data["store"] is False
        assert data["max_output_tokens"] > 0 and data["text"]["format"]["strict"]
        assert "tools" not in data
        schema = data["text"]["format"]["schema"]
        for obj in [schema, *schema["$defs"].values()]:
            assert obj["additionalProperties"] is False
            assert set(obj["required"]) == set(obj["properties"])
        return BytesIO(json.dumps(reply).encode())

    def run(command, *, input, env, timeout, stderr, **_kwargs):
        assert stderr == subprocess.DEVNULL
        assert command == [sys.executable, "-I", "-m", "app.profiles.openai_request", "1"]
        assert timeout == 1 and not (set(env) - {"SSL_CERT_FILE", "SSL_CERT_DIR"})
        child_output = BytesIO()
        with monkeypatch.context() as child:
            child.setattr(sys, "stdin", SimpleNamespace(buffer=BytesIO(input)))
            child.setattr(sys, "stdout", SimpleNamespace(buffer=child_output))
            child.setattr(
                openai_request,
                "build_opener",
                lambda *_args: SimpleNamespace(open=open_request),
            )
            status = openai_request.main()
        return subprocess.CompletedProcess(command, status, stdout=child_output.getvalue())

    monkeypatch.setattr(openai.subprocess, "run", run)
    assert extractor.extract(TEXT, timeout=1) == payload


def test_openai_timeout_maps_to_safe_transient_failure(monkeypatch):
    extractor = openai.OpenAIExtractor(
        openai.ProfileProviderSettings(api_key="test-key", model="test-model")
    )

    run = subprocess.run

    def delay(_command, **kwargs):
        # A child which keeps running without a complete provider response.
        return run([sys.executable, "-I", "-c", "import time; time.sleep(5)"], **kwargs)

    monkeypatch.setattr(openai.subprocess, "run", delay)
    start = monotonic()
    with pytest.raises(ExtractionFailure, match="^PROVIDER_UNAVAILABLE$"):
        extractor.extract(TEXT, timeout=0.1)
    assert monotonic() - start < 2
