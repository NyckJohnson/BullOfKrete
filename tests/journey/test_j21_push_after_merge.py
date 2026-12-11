"""Journey 21: push after merge (feature push-after-merge)."""
# ruff: noqa: F811

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from tests.journey.conftest import (
    BullRunner,
    bull_executable,
    bull_ok,
    commit_all,
    git,
    git_out,
    new_accepted_tally_app,
    write_files,
)
from tests.journey.test_j15_merge_queue import (
    IDEAS,
    RESET_BUTTON,
    _build_feature,
    _tag_exists,
)
from tests.journey.test_j20_night_run import (  # noqa: F401  (fixtures used by the night variants)
    _night_ready_app,
    _opt_in,
    _record,
    _report,
    _session_start,
    journey_env,
    stand_ins,
)

TAG = "feature/reset-button/accepted"


def _app(bull: BullRunner, tmp_path: Path, env: Mapping[str, str]) -> Path:
    """tally after ``app-accepted`` with ``reset-button`` built and accepted (queued)."""
    app = new_accepted_tally_app(bull, tmp_path, env)
    ideas = tmp_path / "ideas.md"
    ideas.write_text(IDEAS, encoding="utf-8")
    bull_ok(bull, "feature", "import", str(ideas), cwd=app)
    commit_all(app, env, "chore: queue ideas")
    _build_feature(bull, app, env, "reset-button", "Counter", RESET_BUTTON)
    return app


def _add_origin(app: Path, env: Mapping[str, str], tmp_path: Path) -> Path:
    """A bare ``origin`` that ``main`` has been pushed to once with ``-u``."""
    origin = tmp_path / "origin.git"
    git(tmp_path, env, "init", "-q", "--bare", "-b", "main", str(origin))
    git(app, env, "remote", "add", "origin", str(origin))
    git(app, env, "push", "-q", "-u", "origin", "main")
    return origin


def _origin_refs(origin: Path, env: Mapping[str, str]) -> set[str]:
    out = git_out(origin, env, "for-each-ref", "--format=%(refname)")
    return set(out.split())


def _extra_commit_on_origin(
    origin: Path, tmp_path: Path, env: Mapping[str, str]
) -> str:
    """Someone else pushes a commit to origin's main; returns its sha."""
    other = tmp_path / "other-clone"
    git(tmp_path, env, "clone", "-q", str(origin), str(other))
    write_files(other, {"ELSEWHERE.md": "pushed by someone else\n"})
    commit_all(other, env, "elsewhere: a commit the app lacks")
    git(other, env, "push", "-q", "origin", "main")
    return git_out(other, env, "rev-parse", "HEAD")


def _enable_push(bull: BullRunner, app: Path, env: Mapping[str, str]) -> None:
    bull_ok(bull, "config", "set", "push.enabled", "true", cwd=app)
    commit_all(app, env, "chore: push.enabled on")


def test_queue_run_pushes_the_trunk_and_the_accepted_tag(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _app(bull, tmp_path, env)
    origin = _add_origin(app, env, tmp_path)
    _enable_push(bull, app, env)

    done = bull_ok(bull, "queue", "run", cwd=app)

    assert "pushed main and 1 tag(s) to origin" in done.stdout
    assert _tag_exists(app, env, TAG)
    assert git_out(origin, env, "rev-parse", "main") == git_out(
        app, env, "rev-parse", "main"
    )
    assert _origin_refs(origin, env) == {"refs/heads/main", f"refs/tags/{TAG}"}


def test_queue_run_json_reports_the_push(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _app(bull, tmp_path, env)
    origin = _add_origin(app, env, tmp_path)
    _enable_push(bull, app, env)

    done = bull_ok(bull, "queue", "run", "--json", cwd=app)

    push = json.loads(done.stdout)["push"]
    assert push["outcome"] == "pushed"
    assert push["remote"] == "origin"
    assert push["refs"] == ["main", TAG]
    assert _origin_refs(origin, env) == {"refs/heads/main", f"refs/tags/{TAG}"}


def test_queue_run_with_push_disabled_merges_and_tags_without_pushing(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _app(bull, tmp_path, env)
    origin = _add_origin(app, env, tmp_path)
    origin_before = git_out(origin, env, "rev-parse", "main")
    refs_before = _origin_refs(origin, env)

    done = bull_ok(bull, "queue", "run", cwd=app)

    assert "push" not in done.stdout.lower()
    assert _tag_exists(app, env, TAG)
    assert git_out(app, env, "rev-parse", "main") != origin_before
    assert git_out(origin, env, "rev-parse", "main") == origin_before
    assert _origin_refs(origin, env) == refs_before


def test_the_night_run_pushes_the_trunk_and_both_tags(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    origin = _add_origin(app, env, tmp_path)
    _enable_push(bull, app, env)
    _opt_in(bull, app)

    night = bull("night", cwd=app)

    assert night.returncode == 0, night.stdout + night.stderr
    assert _record(app)["push"]["outcome"] == "pushed"
    lines = _report(app).splitlines()
    assert "## Pushed" in lines, _report(app)
    pushed = " ".join(lines[lines.index("## Pushed") + 1 :]).split("## ")[0]
    assert "origin" in pushed and "main" in pushed and "2 tag(s)" in pushed, pushed
    assert git_out(origin, env, "rev-parse", "main") == git_out(
        app, env, "rev-parse", "main"
    )
    assert _origin_refs(origin, env) == {
        "refs/heads/main",
        "refs/tags/feature/reset-button/accepted",
        "refs/tags/feature/dark-mode/accepted",
    }


def test_queue_run_with_no_remote_says_not_pushed_and_still_merges(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _app(bull, tmp_path, env)
    _enable_push(bull, app, env)
    assert git_out(app, env, "remote") == ""

    done = bull("queue", "run", cwd=app)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "not pushed: no remote" in done.stdout
    assert _tag_exists(app, env, TAG)
    assert (
        git(
            app, env, "merge-base", "--is-ancestor", "feature/reset-button/main", "main"
        ).returncode
        == 0
    )


def test_a_rejected_push_exits_1_keeps_everything_local_and_queue_push_retries(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _app(bull, tmp_path, env)
    origin = _add_origin(app, env, tmp_path)
    _enable_push(bull, app, env)
    extra = _extra_commit_on_origin(origin, tmp_path, env)

    done = bull("queue", "run", cwd=app)

    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "push to origin failed: main (rejected:" in out
    assert "`bull queue push` retries" in out
    # Nothing undone: the merge and tag stay local; origin is untouched.
    assert _tag_exists(app, env, TAG)
    assert git_out(origin, env, "rev-parse", "main") == extra
    assert git_out(app, env, "rev-parse", "main") != extra
    # (git pushes the refs that are not rejected, so the tag may already be on origin.)
    assert "refs/heads/feature/reset-button/main" not in _origin_refs(origin, env)

    # Dana pulls the extra commit in by hand; the retry pushes main and the tag left behind.
    git(app, env, "fetch", "-q", "origin")
    git(app, env, "merge", "-q", "--no-edit", "origin/main")
    retry = bull("queue", "push", cwd=app)

    assert retry.returncode == 0, retry.stdout + retry.stderr
    assert "pushed main" in retry.stdout and "to origin" in retry.stdout
    assert git_out(origin, env, "rev-parse", "main") == git_out(
        app, env, "rev-parse", "main"
    )
    assert _origin_refs(origin, env) == {"refs/heads/main", f"refs/tags/{TAG}"}


class _AskForPassword(BaseHTTPRequestHandler):
    """A remote that wants a password for everything."""

    def do_GET(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="journey"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, format: str, *args: object) -> None:
        return


@contextmanager
def _password_remote() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), _AskForPassword)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/tally.git"
    finally:
        server.shutdown()
        server.server_close()


def test_a_remote_that_asks_for_a_password_fails_at_once_instead_of_waiting(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _app(bull, tmp_path, env)
    _enable_push(bull, app, env)

    with _password_remote() as url:
        git(app, env, "remote", "add", "origin", url)
        git(app, env, "config", "branch.main.remote", "origin")
        git(app, env, "config", "branch.main.merge", "refs/heads/main")
        started = time.monotonic()
        # A new session and a hard timeout: a prompt that waited would show up as a timeout.
        done = subprocess.run(
            [bull_executable(), "queue", "run"],
            cwd=app,
            env=dict(env),
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
            start_new_session=True,
        )
        elapsed = time.monotonic() - started

    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "push to origin failed" in out
    assert "prompt" in out.lower() or "authentication" in out.lower(), out
    assert elapsed < 60
    assert _tag_exists(app, env, TAG)


def test_a_night_whose_push_is_rejected_reports_it_and_exits_1(
    bull: BullRunner,
    tmp_path: Path,
    journey_env: dict[str, str],
    stand_ins: dict[str, Path],
) -> None:
    env = journey_env
    app = _night_ready_app(bull, tmp_path, env, failing=False, undo=False)
    origin = _add_origin(app, env, tmp_path)
    _enable_push(bull, app, env)
    _opt_in(bull, app)
    extra = _extra_commit_on_origin(origin, tmp_path, env)

    night = bull("night", cwd=app)

    out = night.stdout + night.stderr
    assert night.returncode == 1, out
    assert ", push failed" in out
    assert "push to origin failed" in _report(app)
    assert "bull queue push" in _report(app)
    assert _record(app)["push"]["outcome"] == "failed"
    assert ", push failed" in _session_start(bull, app)
    # The merge and tags happened and stay local.
    assert _tag_exists(app, env, "feature/reset-button/accepted")
    assert _tag_exists(app, env, "feature/dark-mode/accepted")
    assert git_out(origin, env, "rev-parse", "main") == extra
