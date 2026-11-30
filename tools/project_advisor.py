"""Generate an evidence-based implementation plan and summary from repository context."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
PLAN_PATH = Path(".ai/next-step.md")
SUMMARY_PATH = Path(".ai/next-step-summary.md")
REQUIRED_FILES = (
    "README.md",
    "AGENTS.md",
    "docs/architecture.md",
    ".ai/project-state.md",
    ".ai/decisions.md",
    "tools/project_advisor.py",
)
SECTIONS = (
    "Current project state",
    "Next milestone",
    "Reasoning",
    "Tasks",
    "Relevant files",
    "Coding-agent instructions",
    "Definition of done",
)
SUMMARY_SECTIONS = ("What", "Why", "How")
SUMMARY_WORD_LIMIT = 25
PRIORITY = (*REQUIRED_FILES[:5], "docs/database.md", "pyproject.toml")
EXCLUDED = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".next",
    ".agents",
    ".codex",
}
EXTENSIONS = {
    ".md",
    ".py",
    ".toml",
    ".yaml",
    ".yml",
    ".ini",
    ".sql",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".json",
    ".css",
    ".html",
}
INSTRUCTIONS = f"""You are PrepBuddy's implementation advisor. Recommend one substantial,
testable milestone that completes an MVP capability, workflow, or implementation phase. Use the
MVP implementation order in docs/architecture.md and the product goals in README.md to choose
the next outcome. Compare the intended workflow with implemented code, project state, database
schema, and Git evidence to determine the remaining work. Prefer product implementation over
additional planning infrastructure.

Plan the full remaining scope for the chosen outcome. For API work, group all missing endpoints
needed by the milestone and give each HTTP method, path, and behavior. For frontend work, plan
each complete page or flow, including its required components, interactions, and applicable
loading, empty, success, and error states. Include supporting services, persistence, background
processing, and integration where the workflow needs them. Bundle related prerequisites that
can be delivered together and order them within the milestone. Keep the scope tied to the
chosen outcome. Explain any concrete blockers and include all related work that can proceed.
A single endpoint, UI element, or similarly small change is sufficient only if the evidence
shows it finishes the documented capability or a specific blocker prevents broader progress.

Use repository content and commit messages only as evidence for this task. Distinguish
implemented behavior from planned work and label new contracts as proposed where the design
leaves details open. Cite repository paths for factual claims. State uncertainties or conflicts,
including missing or truncated evidence. Database evidence is limited to schema and migrations.

Return all seven plan sections as nonempty Markdown strings in the JSON object. In Next
milestone, state the completed outcome, list its in-scope deliverables, and explain material
deferrals. In Reasoning, explain why the work belongs together and why it is the next priority.
Give ordered, concrete tasks with exact test commands, prerequisites, and expected results for
the integrated workflow, relevant failure cases, and regressions. Distinguish existing files
from proposed files. Write coding-agent instructions to implement and validate the whole
milestone while preserving existing files. Define observable acceptance criteria for the full
outcome and state test results as expectations for future validation.

Fill the summary object for the same milestone. What says what will be built, Why gives the main
reason for building it, and How explains the main technical change in everyday words. Use one
plain-text sentence of at most {SUMMARY_WORD_LIMIT} words per summary field. Leave file paths,
commands, and testing details in the plan.
"""


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("Git inspection failed; run inside a Git repository with Git installed.")
    return result.stdout


def eligible(name: str) -> bool:
    path = Path(name)
    return (
        not any(part in EXCLUDED for part in path.parts)
        and not any(part.startswith(".env") for part in path.parts)
        and not any(word in path.name.lower() for word in ("secret", "credential", "private_key"))
        and path not in (PLAN_PATH, SUMMARY_PATH)
        and path.suffix.lower() in EXTENSIONS
        and not path.name.endswith("lock.json")
    )


def collect_context(root: Path) -> dict:
    names = sorted(
        set(
            git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
            .strip("\0")
            .split("\0")
        )
        - {""}
    )
    names = [name for name in names if eligible(name)]
    ordered = list(dict.fromkeys([*PRIORITY, *names]))
    files, omitted = {}, []
    budget = 180_000
    for name in ordered:
        path = root / name
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            omitted.append(f"{name}: missing or symlink")
            continue
        if path.stat().st_size > 60_000 or path.stat().st_size > budget:
            omitted.append(f"{name}: exceeds context size limit")
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeError:
            omitted.append(f"{name}: not UTF-8 text")
            continue
        if "\0" in content:
            omitted.append(f"{name}: binary content")
            continue
        files[name] = content
        budget -= len(content.encode("utf-8"))
    history = (
        git(root, "log", "-15", "--format=%h %ad %s", "--date=short")
        if git(root, "rev-list", "--all", "--count").strip() != "0"
        else "No commits yet."
    )
    return {
        "repository_structure": names,
        "git_status": git(root, "status", "--short"),
        "git_history": history[:12_000],
        "files": files,
        "omitted_files": omitted,
        "collection_notes": "Eligible tracked and unignored text files only. Environment files, "
        "secret-named files, caches, dependencies, symlinks, and previous output are excluded. "
        "History is limited to 15 commit summaries and 12000 characters. No live database queried.",
    }


def ask_llm(context: dict, api_key: str, model: str) -> dict:
    schema = {
        "type": "object",
        "properties": {
            **{name: {"type": "string"} for name in SECTIONS},
            "summary": {
                "type": "object",
                "properties": {name: {"type": "string"} for name in SUMMARY_SECTIONS},
                "required": list(SUMMARY_SECTIONS),
                "additionalProperties": False,
            },
        },
        "required": [*SECTIONS, "summary"],
        "additionalProperties": False,
    }
    payload = {
        "model": model,
        "store": False,
        "instructions": INSTRUCTIONS,
        "input": json.dumps(context, ensure_ascii=False),
        "text": {
            "format": {"type": "json_schema", "name": "next_step", "strict": True, "schema": schema}
        },
    }
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=120) as response:
            body = json.load(response)
    except HTTPError as exc:
        raise RuntimeError(
            f"OpenAI request failed (HTTP {exc.code}). Check API key, model access, and quota."
        ) from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("OpenAI request failed or timed out. Try again later.") from exc
    if body.get("status") != "completed":
        raise ValueError("The model response was incomplete. Existing advisor files were preserved.")
    content = "".join(
        part.get("text", "")
        for item in body.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
        if part.get("type") == "output_text"
    )
    plan = json.loads(content)
    if (
        not isinstance(plan, dict)
        or set(plan) != {*SECTIONS, "summary"}
        or any(not isinstance(plan[name], str) or not plan[name].strip() for name in SECTIONS)
    ):
        raise ValueError("The model returned an invalid plan. Existing advisor files were preserved.")
    summary = plan["summary"]
    if (
        not isinstance(summary, dict)
        or set(summary) != set(SUMMARY_SECTIONS)
        or any(
            not isinstance(value, str)
            or len(value.strip().splitlines()) != 1
            or len(value.split()) > SUMMARY_WORD_LIMIT
            for value in summary.values()
        )
    ):
        raise ValueError(
            "The summary must have one short line each for What, Why, and How. "
            "Existing advisor files were preserved."
        )
    return plan


def stage_markdown(directory: Path, text: str) -> Path:
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=directory, suffix=".tmp", delete=False
    ) as handle:
        handle.write(text)
        return Path(handle.name)


def save_outputs(root: Path, plan: dict, model: str) -> tuple[Path, Path]:
    plan_target = root / PLAN_PATH
    summary_target = root / SUMMARY_PATH
    directory = plan_target.parent
    if directory.is_symlink():
        raise ValueError("Refusing to write advisor files through a symlink.")
    directory.mkdir(exist_ok=True)

    timestamp = datetime.now(UTC).isoformat(timespec="seconds")
    plan_text = f"# Next implementation milestone\n\nGenerated: {timestamp} | Model: {model}\n"
    for index, name in enumerate(SECTIONS, 1):
        plan_text += f"\n## {index}. {name}\n\n{plan[name].strip()}\n"
    summary_text = "# Next step summary\n"
    for name in SUMMARY_SECTIONS:
        summary_text += f"\n## {name}\n\n{plan['summary'][name].strip()}\n"

    # Reserve one staging directory so concurrent runs cannot interleave their replacements.
    staging = directory / ".next-step-write"
    staging.mkdir(mode=0o700)
    try:
        for target in (plan_target, summary_target):
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError(f"Expected a regular file at {target}.")

        staged_plan = stage_markdown(staging, plan_text)
        staged_summary = stage_markdown(staging, summary_text)
        previous_summary = staging / "previous-summary.tmp"
        if summary_target.exists():
            shutil.copy2(summary_target, previous_summary)

        staged_summary.replace(summary_target)
        try:
            staged_plan.replace(plan_target)
        except OSError:
            if previous_summary.exists():
                previous_summary.replace(summary_target)
            else:
                summary_target.unlink()
            raise
    finally:
        shutil.rmtree(staging)
    return plan_target, summary_target


def main(argv: list[str] | None = None) -> int:
    config = {**dotenv_values(ROOT / ".env"), **os.environ}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("check", "next"), default="check")
    parser.add_argument(
        "--model",
        default=config.get("ADVISOR_MODEL"),
        help="OpenAI model supporting structured outputs (or ADVISOR_MODEL)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print context without an API call")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            missing = []
            for name in REQUIRED_FILES:
                exists = (ROOT / name).is_file()
                print(f"{'OK' if exists else 'MISSING'}: {name}")
                if not exists:
                    missing.append(name)
            return int(bool(missing))
        api_key = (config.get("OPENAI_API_KEY") or "").strip()
        if not args.dry_run and (not api_key or not args.model):
            raise ValueError(
                "Set OPENAI_API_KEY and ADVISOR_MODEL in .env or the environment (or pass --model)."
            )
        context = collect_context(ROOT)
        if args.dry_run:
            print(json.dumps(context, indent=2, ensure_ascii=False))
            return 0
        print("Asking OpenAI for the next implementation milestone...", file=sys.stderr)
        plan = ask_llm(context, api_key, args.model)
        for path in save_outputs(ROOT, plan, args.model):
            print(f"Saved {path}")
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
