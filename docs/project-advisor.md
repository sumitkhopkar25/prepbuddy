# Project advisor

Generate an implementation and testing plan for the next milestone, with a short summary.

The advisor uses the accepted MVP implementation order and current code to find the next
unfinished capability or workflow. It groups the remaining endpoints, complete pages, and
supporting services or infrastructure needed for that outcome into one milestone. For example,
a CV intake and text extraction milestone can cover file upload, background extraction,
status retrieval, and retry together. The plan orders the work by dependency and explains
any deferrals. A narrow milestone is appropriate when it finishes the documented capability
or a specific blocker prevents broader progress.

Install dependencies with `python -m pip install -e '.[dev]'`, then fill in the
project-root `.env` file (ignored by Git):

```dotenv
OPENAI_API_KEY=your-api-key
ADVISOR_MODEL=your-model-id
```

Run `python tools/project_advisor.py next`.

Choose a model available to your API account that supports the Responses API and
structured outputs. You can override `ADVISOR_MODEL` with `--model MODEL_ID`.
The script uses `python-dotenv` to read the project-root `.env` regardless of your
working directory. Exported environment variables override `.env` values, and
`--model` overrides both. Git is required. The key and model are not stored in Python code.

The command sends selected repository context to OpenAI and refreshes two files
from the same response on each successful run. Open `.ai/next-step-summary.md`
for one plain-language sentence each on what will be built, why, and how. Each
sentence is at most 25 words. `.ai/next-step.md` contains the full implementation
and testing plan. Failed requests and invalid responses preserve both files.
No implementation commands, tests, or migrations are executed by the advisor.

The detailed plan contains these sections.

1. Current project state, with evidence and uncertainties
2. One next milestone with the full set of deliverables for the chosen outcome
3. Reasoning for its priority
4. Ordered tasks, including test commands, prerequisites, and expected results
5. Relevant existing and proposed files
6. Instructions ready to hand to a coding agent
7. Definition of done with observable acceptance criteria for the integrated workflow

## Inspect context without an API call

```bash
python tools/project_advisor.py next --dry-run
```

This prints the context as JSON without credentials, network access, or writing output files.
The context includes goals from the README, architecture, project state, decisions,
database documentation, models and migrations, source and test files, Git status,
and the latest 15 commit summaries. Uncommitted source changes and unignored new
files are included. No live database connection is made.

Collection excludes ignored files, environment files, secret/credential-named files,
symlinks, dependency directories, caches, and the generated plan and summary. Only
selected text extensions are included in the reported structure and file contents.
Files larger than 60 KB are omitted; content has a total 180 KB budget with core
documentation prioritized. Omissions are reported to the model. Git summaries are
limited to 12,000 characters. Filename filtering is not a general secret scanner:
review the dry-run context if source files or commit messages contain sensitive data.

## Local validation

```bash
python tools/project_advisor.py check
python -m pytest -q
ruff check tools/project_advisor.py tests/test_project_advisor.py
```

The default command remains `check`. Advisor tests mock the API; they require no
credentials or network connection. A live `next` run requires API credentials,
model access, and network access.

The API integration follows the official
[Structured Outputs documentation](https://developers.openai.com/api/docs/guides/structured-outputs).
