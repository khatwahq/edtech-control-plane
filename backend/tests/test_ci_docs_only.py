"""CI's docs-only skip (.github/workflows/ci.yml, .github/scripts/code-changed.sh): a pull request whose changed files
are ALL documentation (under docs/, or *.md) skips backend, frontend and the dependency audit. The guard tests and
the secret scan always run, and a push to main runs everything. On any doubt the script answers code=true."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / ".github" / "scripts" / "code-changed.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"

pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="only backend/ is mounted here (backend-only container)")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "ci@example.test")
    _git(tmp_path, "config", "user.name", "ci")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "app.py").write_text("x = 1\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "A.md").write_text("a\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def _branch_with(repo: Path, files: dict[str, str]) -> tuple[str, str]:
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-qb", "pr")
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "change")
    return base, _git(repo, "rev-parse", "HEAD")


def _answer(repo: Path, *args: str) -> str:
    result = subprocess.run(["bash", str(SCRIPT), *args], cwd=repo, check=True, capture_output=True, text=True)
    return result.stdout.strip()


@pytest.mark.parametrize(
    "files",
    [
        {"docs/A.md": "changed\n"},
        {"docs/design/new.md": "new\n", "README.md": "readme\n"},
        {"deploy/RUNBOOK.md": "runbook\n"},
        {"docs/diagram.svg": "<svg/>\n"},  # anything under docs/
    ],
)
def test_documentation_only_skips_the_code_jobs(repo, files):
    assert _answer(repo, *_branch_with(repo, files)) == "code=false"


@pytest.mark.parametrize(
    "files",
    [
        {"backend/app.py": "x = 2\n"},
        {"docs/A.md": "changed\n", "backend/app.py": "x = 2\n"},  # one code file is enough
        {".github/workflows/ci.yml": "name: CI\n"},
        {"frontend/package.json": "{}\n"},
        {"docs.py": "x = 1\n"},  # not under docs/
        {"notes.mdx": "x\n"},  # not *.md
    ],
)
def test_any_other_file_runs_everything(repo, files):
    assert _answer(repo, *_branch_with(repo, files)) == "code=true"


@pytest.mark.parametrize(
    ("source", "target"),
    [("backend/app.py", "docs/app.py"), ("backend/app.py", "backend/app.md"), ("backend/app.py", "docs/moved.md")],
)
def test_a_rename_out_of_code_is_a_code_change(repo, source, target):
    """git diff detects renames and would list only the new (documentation) path: --no-renames lists the old one too."""
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-qb", "pr")
    (repo / target).parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "mv", source, target)
    _git(repo, "commit", "-qm", "rename")
    assert _answer(repo, base, _git(repo, "rev-parse", "HEAD")) == "code=true"


def test_a_rename_inside_docs_stays_docs_only(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-qb", "pr")
    _git(repo, "mv", "docs/A.md", "docs/B.md")
    _git(repo, "commit", "-qm", "rename")
    assert _answer(repo, base, _git(repo, "rev-parse", "HEAD")) == "code=false"


def test_on_any_doubt_everything_runs(repo):
    head = _git(repo, "rev-parse", "HEAD")
    assert _answer(repo) == "code=true"  # no shas
    assert _answer(repo, head) == "code=true"  # one sha
    assert _answer(repo, "0" * 40, head) == "code=true"  # an unknown base
    assert _answer(repo, head, head) == "code=true"  # no changed file


def _job(name: str) -> str:
    text = WORKFLOW.read_text()
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [a-z][\w-]*:\n|\Z)", text, re.S | re.M)
    assert match, name
    return match.group(1)


SKIP = "    if: ${{ !cancelled() && needs.changes.outputs.code != 'false' }}\n"


@pytest.mark.parametrize("name", ["backend-tests", "frontend", "dependency-audit"])
def test_the_code_jobs_skip_only_on_an_explicit_false(name):
    body = _job(name)
    assert "    needs: changes\n" in body
    assert SKIP in body


def test_the_backend_check_answers_for_every_shard():
    body = _job("backend")
    assert "    name: backend (ruff, import-linter, tests)\n" in body
    assert "    needs: [changes, backend-tests]\n" in body
    assert SKIP in body
    assert "RESULT: ${{ needs.backend-tests.result }}" in body
    assert 'run: test "$RESULT" = success' in body


def test_the_shards_cover_the_whole_suite():
    body = _job("backend-tests")
    shards = [int(n) for n in re.search(r"^        shard: \[([\d, ]+)\]", body, re.M).group(1).split(",")]
    assert shards == list(range(1, len(shards) + 1))  # no missing shard number
    assert "exclude:" not in body
    assert "include:" not in body
    # N is the job count itself, never a second number to keep in step
    assert "run: pytest --ignore=tests/guards --shard=${{ matrix.shard }}/${{ strategy.job-total }}\n" in body


@pytest.mark.parametrize("name", ["guards", "secret-scan"])
def test_the_guard_tests_and_the_secret_scan_always_run(name):
    body = _job(name)
    assert "needs:" not in body
    assert "\n    if:" not in body


def test_the_classifier_step_does_not_hide_a_failure():
    body = _job("changes")
    # GitHub's explicit bash is -eo pipefail: tee cannot hide the script's exit code
    assert "        shell: bash" in body


def test_a_push_to_main_runs_everything():
    body = _job("changes")
    assert 'if [ "$EVENT" = pull_request ]; then' in body
    assert 'echo "code=true" | tee -a "$GITHUB_OUTPUT"' in body
    text = WORKFLOW.read_text()
    assert "  push:\n    branches: [main]\n" in text
