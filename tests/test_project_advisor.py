import io
import json
import subprocess
from pathlib import Path
from urllib.error import HTTPError

import pytest

from tools import project_advisor as advisor


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "README.md").write_text("Build a preparation planner.")
    (tmp_path / ".gitignore").write_text("ignored.py\n")
    (tmp_path / "ignored.py").write_text("ignored content")
    (tmp_path / ".env").write_text("OPENAI_API_KEY=do-not-send")
    (tmp_path / "credentials.json").write_text("do-not-send")
    (tmp_path / "app.py").write_text("# Current implementation")
    (tmp_path / "linked.py").symlink_to(tmp_path / ".env")
    (tmp_path / ".ai").mkdir()
    (tmp_path / ".ai/next-step.md").write_text("Previous plan")
    (tmp_path / ".ai/next-step-summary.md").write_text("Previous summary")
    return tmp_path


@pytest.fixture
def plan():
    return {
        **{name: f"Details for {name}" for name in advisor.SECTIONS},
        "Next milestone": (
            "Complete CV intake and background text extraction.\n\n"
            "- `POST /candidates/me/cv/upload` submits a CV file.\n"
            "- `GET /candidates/me/cv/{document_id}` retrieves processing status.\n"
            "- `POST /candidates/me/cv/{document_id}/retry` retries failed extraction."
        ),
        "summary": {
            "What": "Let signed-in users upload or paste a CV and follow its processing.",
            "Why": "Extracted CV text gives PrepBuddy the material for a candidate profile.",
            "How": "Store the CV, extract its text in the background, and support status and retry.",
        },
    }


def test_context_includes_code_and_missing_evidence_but_excludes_private_files(repo):
    context = advisor.collect_context(repo)
    assert context["files"]["app.py"] == "# Current implementation"
    assert "Build a preparation planner." in context["files"]["README.md"]
    assert context["git_history"] == "No commits yet."
    assert "do-not-send" not in json.dumps(context)
    assert "ignored.py" not in context["files"]
    for path in (".ai/next-step.md", ".ai/next-step-summary.md"):
        assert path not in context["files"]
        assert path not in context["repository_structure"]
    assert "docs/architecture.md: missing or symlink" in context["omitted_files"]


def response(plan, status="completed"):
    return io.BytesIO(
        json.dumps(
            {
                "status": status,
                "output": [
                    {"type": "reasoning"},
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps(plan)},
                        ],
                    },
                ],
            }
        ).encode()
    )


def test_next_writes_plan_and_summary_with_one_request(repo, monkeypatch, capsys, plan):
    monkeypatch.setattr(advisor, "ROOT", repo)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    requests = []

    def fake_open(request, timeout):
        payload = json.loads(request.data)
        requests.append(payload)
        assert payload["store"] is False
        assert payload["model"] == "test-model"
        output_format = payload["text"]["format"]
        assert output_format["strict"] is True
        schema = output_format["schema"]
        assert schema["required"] == [*advisor.SECTIONS, "summary"]
        assert schema["properties"]["summary"]["required"] == ["What", "Why", "How"]
        assert "app.py" in payload["input"]
        instructions = " ".join(payload["instructions"].split())
        assert "MVP implementation order in docs/architecture.md" in instructions
        assert "Plan the full remaining scope for the chosen outcome" in instructions
        assert "group all missing endpoints" in instructions
        assert "each complete page or flow" in instructions
        assert "implement and validate the whole milestone" in instructions
        assert timeout == 120
        return response(plan)

    monkeypatch.setattr(advisor, "urlopen", fake_open)
    assert advisor.main(["next", "--model", "test-model"]) == 0
    assert len(requests) == 1
    text = (repo / ".ai/next-step.md").read_text()
    assert text.startswith("# Next implementation milestone\n")
    for index, name in enumerate(advisor.SECTIONS, 1):
        assert f"## {index}. {name}" in text
    assert plan["Next milestone"] in text
    assert (repo / ".ai/next-step-summary.md").read_text() == (
        "# Next step summary\n\n"
        "## What\n\nLet signed-in users upload or paste a CV and follow its processing.\n\n"
        "## Why\n\nExtracted CV text gives PrepBuddy the material for a candidate profile.\n\n"
        "## How\n\nStore the CV, extract its text in the background, and support status and retry.\n"
    )
    assert "Saved " + str(repo / ".ai/next-step-summary.md") in capsys.readouterr().out
    assert (repo / "app.py").read_text() == "# Current implementation"


@pytest.mark.parametrize("kind", ["http", "incomplete", "empty", "malformed"])
def test_failure_preserves_previous_outputs(repo, monkeypatch, kind):
    monkeypatch.setattr(advisor, "ROOT", repo)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    def fake_open(*args, **kwargs):
        if kind == "http":
            raise HTTPError("https://api.openai.com", 401, "Unauthorized", {}, None)
        if kind == "malformed":
            return io.BytesIO(b"not json")
        return response({}, status="incomplete" if kind == "incomplete" else "completed")

    monkeypatch.setattr(advisor, "urlopen", fake_open)
    assert advisor.main(["next", "--model", "test-model"]) == 1
    assert (repo / ".ai/next-step.md").read_text() == "Previous plan"
    assert (repo / ".ai/next-step-summary.md").read_text() == "Previous summary"


@pytest.mark.parametrize("invalid_how", [" ", "Line one.\nLine two.", "word " * 26])
def test_invalid_summary_preserves_previous_outputs(repo, monkeypatch, plan, invalid_how):
    monkeypatch.setattr(advisor, "ROOT", repo)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    plan["summary"]["How"] = invalid_how
    monkeypatch.setattr(advisor, "urlopen", lambda *args, **kwargs: response(plan))

    assert advisor.main(["next", "--model", "test-model"]) == 1
    assert (repo / ".ai/next-step.md").read_text() == "Previous plan"
    assert (repo / ".ai/next-step-summary.md").read_text() == "Previous summary"


def test_plan_replace_failure_restores_previous_summary(repo, monkeypatch, plan):
    plan_path = repo / ".ai/next-step.md"
    summary_path = repo / ".ai/next-step-summary.md"
    replace = Path.replace

    def fail_plan_replace(source, target):
        if target == plan_path:
            raise PermissionError("Plan file is unavailable")
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_plan_replace)
    with pytest.raises(PermissionError, match="Plan file is unavailable"):
        advisor.save_outputs(repo, plan, "test-model")
    assert plan_path.read_text() == "Previous plan"
    assert summary_path.read_text() == "Previous summary"
    assert set((repo / ".ai").iterdir()) == {plan_path, summary_path}


def test_dry_run_requires_no_credentials_and_does_not_write(repo, monkeypatch, capsys):
    monkeypatch.setattr(advisor, "ROOT", repo)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert advisor.main(["next", "--dry-run"]) == 0
    assert "files" in json.loads(capsys.readouterr().out)
    assert (repo / ".ai/next-step.md").read_text() == "Previous plan"
    assert (repo / ".ai/next-step-summary.md").read_text() == "Previous summary"


def test_missing_credentials_is_actionable(repo, monkeypatch, capsys):
    monkeypatch.setattr(advisor, "ROOT", repo)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    (repo / ".env").write_text("OPENAI_API_KEY=\nADVISOR_MODEL=\n")
    assert advisor.main(["next"]) == 1
    assert "OPENAI_API_KEY" in capsys.readouterr().err


@pytest.mark.parametrize("override", ["none", "environment", "cli"])
def test_dotenv_configuration_and_precedence(repo, monkeypatch, plan, override):
    monkeypatch.setattr(advisor, "ROOT", repo)
    monkeypatch.chdir(repo.parent)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ADVISOR_MODEL", raising=False)
    (repo / ".env").write_text('OPENAI_API_KEY="local-key"\nADVISOR_MODEL="local-model"\n')
    expected_key, expected_model = "local-key", "local-model"
    if override in {"environment", "cli"}:
        monkeypatch.setenv("OPENAI_API_KEY", "env-key")
        monkeypatch.setenv("ADVISOR_MODEL", "env-model")
        expected_key, expected_model = "env-key", "env-model"
    args = ["next"]
    if override == "cli":
        args += ["--model", "cli-model"]
        expected_model = "cli-model"

    def fake_llm(context, api_key, model):
        assert api_key == expected_key
        assert model == expected_model
        assert "local-key" not in json.dumps(context)
        return plan

    monkeypatch.setattr(advisor, "ask_llm", fake_llm)
    assert advisor.main(args) == 0
