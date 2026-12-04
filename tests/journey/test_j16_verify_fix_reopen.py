"""Journey 16: a verify fix reopens a finished unit (feature reopen-finished-units)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tests.journey.conftest import (
    TALLY_MODULE_WORK,
    TALLY_SKELETON,
    BullRunner,
    build_tally_module,
    bull_ok,
    commit_all,
    git,
    git_out,
    new_accepted_tally_app,
    new_tally_app,
    tag_checkpoint,
    write_files,
)

REASON = "reset leaves the count"
FIXED_COUNTER_TEST = (
    TALLY_MODULE_WORK["Counter"]["tests/Counter/counter.test"] + "pass reset_clears\n"
)


def _status(bull: BullRunner, app: Path) -> dict[str, Any]:
    loaded = json.loads(bull_ok(bull, "status", "--json", cwd=app).stdout)
    assert isinstance(loaded, dict)
    return loaded


def _unit(status: dict[str, Any], module: str, number: int) -> dict[str, Any]:
    for mod in status["modules"]:
        if mod["name"] == module:
            for unit in mod["units"]:
                if unit["number"] == number:
                    return unit
    raise AssertionError(f"no unit {module} {number}")


def _module_state(status: dict[str, Any], module: str) -> str:
    return next(m["state"] for m in status["modules"] if m["name"] == module)


def _next(bull: BullRunner, app: Path) -> str:
    return bull_ok(bull, "status", "next", cwd=app).stdout.strip()


def _events(app: Path) -> list[dict[str, Any]]:
    lines = (app / ".bull" / "events.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _shell_call(app: Path, command: str) -> str:
    return json.dumps(
        {
            "cwd": str(app),
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": command},
        }
    )


def _first_build_at_stage_6(
    bull: BullRunner, tmp_path: Path, env: Mapping[str, str]
) -> Path:
    """`tally` with every module done and tagged, at stage 6, not yet accepted."""
    app = new_tally_app(bull, tmp_path, env, stage=5)
    write_files(app, TALLY_SKELETON)
    for module in ("Store", "Counter"):
        bull_ok(bull, "api", module, "--write", cwd=app)
    commit_all(app, env, "chore: skeleton")
    bull_ok(bull, "gates", "--all", cwd=app)
    for module in ("Store", "Counter"):
        build_tally_module(bull, app, env, module)
    bull_ok(bull, "gates", "--all", cwd=app)
    bull_ok(bull, "status", "stage", "6", cwd=app)
    commit_all(app, env, "chore: stage 6")
    return app


def _refused(bull: BullRunner, app: Path, *args: str) -> str:
    done = bull(*args, cwd=app)
    assert done.returncode == 1, f"{args}: {done.stdout}{done.stderr}"
    return done.stdout + done.stderr


def test_a_verify_fix_reopens_a_finished_unit_and_returns_to_verify(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _first_build_at_stage_6(bull, tmp_path, env)
    assert _next(bull, app) == "run /bull:verify"
    before = _status(bull, app)

    # Reopen: unit 1 pending with attempts 1, module in progress, stage 6 kept.
    reopened = bull_ok(bull, "status", "reopen", "Counter", "1", REASON, cwd=app)
    assert "reopened Counter unit 1" in reopened.stdout
    status = _status(bull, app)
    unit = _unit(status, "Counter", 1)
    assert unit["state"] == "pending"
    assert unit["attempts"] == 1
    assert _module_state(status, "Counter") == "in_progress"
    assert _module_state(status, "Store") == "done"
    assert status["stage"] == 6
    assert status["checkpoints"] == before["checkpoints"]
    decisions = [e for e in _events(app) if e["kind"] == "decision"]
    assert any(
        e.get("module") == "Counter" and e.get("note") == REASON for e in decisions
    )

    # The fix branch name and the first next step, on main.
    assert bull_ok(bull, "status", "ref", "fix", "Counter", cwd=app).stdout.strip() == (
        "fix/Counter/1"
    )
    assert "create fix/Counter/1 from main, then" in _next(bull, app)
    assert "test-writer" in _next(bull, app)
    commit_all(app, env, "chore: reopen Counter unit 1")

    # The unit runs the loop on the fix branch.
    git(app, env, "switch", "-c", "fix/Counter/1", "main")
    assert git_out(app, env, "branch", "--show-current") == "fix/Counter/1"
    bull_ok(bull, "status", "unit", "Counter", "1", "tests", cwd=app)
    write_files(app, {"tests/Counter/counter.test": FIXED_COUNTER_TEST})
    commit_all(app, env, "test(Counter): unit 1 tests")
    assert "code-writer" in _next(bull, app)
    bull_ok(bull, "gates", "Counter", "--fast", cwd=app)
    bull_ok(bull, "status", "unit", "Counter", "1", "code", cwd=app)
    bull_ok(bull, "status", "unit", "Counter", "1", "done", cwd=app)
    commit_all(app, env, "feat(Counter): unit 1")
    following = _next(bull, app)
    for part in (
        "coverage triage",
        "full gates",
        "merge fix/Counter/1 into main",
        "bull status module Counter done",
        "tag fixed/Counter/1",
    ):
        assert part in following

    bull_ok(bull, "gates", "Counter", "--coverage-report", cwd=app)

    # Before the full pass the merge is refused; after it, allowed.
    merge = "git merge --no-ff fix/Counter/1"
    git(app, env, "switch", "main")
    refused = bull("hook", "before-shell", cwd=app, stdin=_shell_call(app, merge))
    assert refused.returncode == 2
    assert "fix/Counter/1" in refused.stdout + refused.stderr
    git(app, env, "switch", "fix/Counter/1")
    full = bull_ok(bull, "gates", "Counter", cwd=app)
    assert "recorded" in full.stdout and "not recorded" not in full.stdout
    git(app, env, "switch", "main")
    allowed = bull("hook", "before-shell", cwd=app, stdin=_shell_call(app, merge))
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    git(app, env, "merge", "--no-ff", "-m", "Merge fix/Counter/1", "fix/Counter/1")
    bull_ok(bull, "gates", "--after-merge", "fix/Counter/1", cwd=app)
    bull_ok(bull, "status", "module", "Counter", "done", cwd=app)
    commit_all(app, env, "chore: Counter fixed")
    fixed_tag = bull_ok(
        bull, "status", "ref", "tag", "fixed/Counter/1", cwd=app
    ).stdout.strip()
    assert fixed_tag == "fixed/Counter/1"
    git(app, env, "tag", fixed_tag)

    # Back at verify; both tags listed; the next fix is number 2; the journeys pass.
    assert _next(bull, app) == "run /bull:verify"
    tags = bull_ok(bull, "status", "tags", cwd=app).stdout.split()
    assert "done/Counter" in tags and "fixed/Counter/1" in tags
    assert bull_ok(bull, "status", "ref", "fix", "Counter", cwd=app).stdout.strip() == (
        "fix/Counter/2"
    )
    assert _status(bull, app)["stage"] == 6
    bull_ok(bull, "gates", "--journeys", cwd=app)
    assert "fixed/Counter/1" in json.loads(
        bull_ok(bull, "status", "tags", "--json", cwd=app).stdout
    )


def test_reopen_refusals_leave_the_state_unchanged(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _first_build_at_stage_6(bull, tmp_path, env)
    snapshot = (app / ".bull/status.json").read_text()

    assert "say why" in _refused(bull, app, "status", "reopen", "Counter", "1", "")
    assert "say why" in _refused(bull, app, "status", "reopen", "Counter", "1", "  ")
    assert "unit 9" in _refused(bull, app, "status", "reopen", "Counter", "9", REASON)
    unknown = _refused(bull, app, "status", "reopen", "counter", "1", REASON)
    assert "did you mean `Counter`" in unknown
    assert (app / ".bull/status.json").read_text() == snapshot

    # Reopen once; then a unit that isn't done, and another module, are refused.
    bull_ok(bull, "status", "reopen", "Counter", "1", REASON, cwd=app)
    not_done = _refused(bull, app, "status", "reopen", "Counter", "1", REASON)
    assert "only a done unit can be reopened" in not_done
    other = _refused(bull, app, "status", "reopen", "Store", "1", REASON)
    assert "finish Counter first" in other
    assert _unit(_status(bull, app), "Store", 1)["state"] == "done"

    # The acceptance checkpoint names the module in progress.
    accept = _refused(bull, app, "status", "checkpoint", "app-accepted")
    assert "Counter" in accept
    assert "app-accepted" not in _status(bull, app)["checkpoints"]


def test_reopen_after_acceptance_with_no_feature_points_to_the_feature_command(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    app = new_accepted_tally_app(bull, tmp_path, journey_env)
    snapshot = (app / ".bull/status.json").read_text()

    message = _refused(bull, app, "status", "reopen", "Counter", "1", REASON)
    assert "/bull:feature" in message
    assert (app / ".bull/status.json").read_text() == snapshot
    assert _module_state(_status(bull, app), "Counter") == "done"


def test_a_verify_fix_inside_a_feature_uses_the_feature_prefixed_names(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = new_accepted_tally_app(bull, tmp_path, env)
    bull_ok(bull, "feature", "add", "Reset button: set the counter to zero", cwd=app)
    commit_all(app, env, "chore: queue reset-button")
    bull_ok(bull, "feature", "start", "reset-button", cwd=app)
    base = "feature/reset-button/main"
    assert git_out(app, env, "branch", "--show-current") == base

    # The feature changes Counter and finishes it (module tag), reaching stage 6.
    bull_ok(bull, "status", "stage", "2", cwd=app)
    memo_path = app / "docs/outline.md"
    memo = memo_path.read_text()
    marked = memo.replace(
        "- Reference tests: none\n- Contract: pending\n\n## Decisions log",
        "- Changes (reset-button): counter.fx\n"
        "- Reference tests: none\n- Contract: pending\n\n## Decisions log",
    )
    assert marked != memo
    memo_path.write_text(marked, encoding="utf-8")
    commit_all(app, env, "docs: reset-button memo")
    bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    bull_ok(bull, "feature", "plan", cwd=app)
    commit_all(app, env, "chore: plan reset-button")
    for checkpoint, stage in (("setup", "3"), ("skeleton", "4"), ("ui-approved", "5")):
        bull_ok(bull, "status", "checkpoint", checkpoint, cwd=app)
        bull_ok(bull, "status", "stage", stage, cwd=app)
    bull_ok(bull, "status", "module", "Counter", "in_progress", cwd=app)
    bull_ok(bull, "status", "unit", "Counter", "1", "tests", cwd=app)
    bull_ok(bull, "status", "unit", "Counter", "1", "code", cwd=app)
    bull_ok(bull, "status", "unit", "Counter", "1", "done", cwd=app)
    bull_ok(bull, "status", "module", "Counter", "done", cwd=app)
    commit_all(app, env, "feat(Counter): reset")
    tag_checkpoint(bull, app, env, "done/Counter")
    bull_ok(bull, "status", "stage", "6", cwd=app)
    commit_all(app, env, "chore: stage 6")
    assert _next(bull, app).endswith("run /bull:feature")

    # A reopen of the finished module uses the feature's own names.
    bull_ok(bull, "status", "reopen", "Counter", "1", REASON, cwd=app)
    fix_branch = "feature/reset-button/fix/Counter/1"
    assert bull_ok(bull, "status", "ref", "fix", "Counter", cwd=app).stdout.strip() == (
        fix_branch
    )
    assert f"create {fix_branch} from {base}, then" in _next(bull, app)
    assert _status(bull, app)["stage"] == 6
    commit_all(app, env, "chore: reopen Counter unit 1")

    git(app, env, "switch", "-c", fix_branch, base)
    bull_ok(bull, "status", "unit", "Counter", "1", "tests", cwd=app)
    write_files(app, {"tests/Counter/counter.test": FIXED_COUNTER_TEST})
    commit_all(app, env, "test(Counter): unit 1 tests")
    bull_ok(bull, "gates", "Counter", "--fast", cwd=app)
    bull_ok(bull, "status", "unit", "Counter", "1", "code", cwd=app)
    bull_ok(bull, "status", "unit", "Counter", "1", "done", cwd=app)
    commit_all(app, env, "feat(Counter): unit 1")
    assert "tag feature/reset-button/fixed/Counter/1" in _next(bull, app)

    # The module pass alone allows the merge into the feature branch.
    full = bull_ok(bull, "gates", "Counter", cwd=app)
    assert "module tests only" in full.stdout
    git(app, env, "switch", base)
    allowed = bull(
        "hook",
        "before-shell",
        cwd=app,
        stdin=_shell_call(app, f"git merge --no-ff {fix_branch}"),
    )
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    git(app, env, "merge", "--no-ff", "-m", "Merge fix", fix_branch)
    bull_ok(bull, "gates", "--after-merge", fix_branch, cwd=app)
    bull_ok(bull, "status", "module", "Counter", "done", cwd=app)
    commit_all(app, env, "chore: Counter fixed")
    tag = bull_ok(
        bull, "status", "ref", "tag", "fixed/Counter/1", cwd=app
    ).stdout.strip()
    assert tag == "feature/reset-button/fixed/Counter/1"
    git(app, env, "tag", tag)
    assert _next(bull, app).endswith("run /bull:feature")
    listed = bull_ok(bull, "status", "tags", cwd=app).stdout.split()
    assert tag in listed
    assert (
        bull_ok(bull, "status", "ref", "fix", "Counter", cwd=app).stdout.strip()
        == "feature/reset-button/fix/Counter/2"
    )
