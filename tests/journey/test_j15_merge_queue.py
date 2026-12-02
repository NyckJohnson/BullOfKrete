"""Journey 15: the merge queue (feature merge-queue-and-night-run)."""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tests.journey.conftest import (
    BullRunner,
    bull_ok,
    commit_all,
    git,
    git_out,
    new_accepted_tally_app,
    write_files,
)

IDEAS = """# Ideas

## Reset button
Add a reset button that sets the counter back to zero.

## Undo
Undo the last count.

## Dark mode
Show the counter on a dark background.
"""

COUNTER_BASE = (
    "# counter\non increment: value = value + 1\non decrement: value = value - 1\n"
)
COUNTER_TEST_BASE = (
    "# counter behaviors\npass increments\ncovers src/Modules/Counter/counter.fx:2\n"
    "pass decrements\ncovers src/Modules/Counter/counter.fx:3\n"
)
COUNTER_CONTRACT_COVER = "covers src/Modules/Counter/Contracts/counter.fx:2-4\n"
STORE_BASE = "# store\nstart value 0\non reset: value = 0\n"

#: The files each feature writes (what the test-writer and code-writer agents would write).
RESET_BUTTON: dict[str, str] = {
    "src/Modules/Counter/counter.fx": COUNTER_BASE + "on press: value = 0\n",
    "tests/Counter/counter.test": (
        COUNTER_TEST_BASE
        + "pass presses\ncovers src/Modules/Counter/counter.fx:4\n"
        + COUNTER_CONTRACT_COVER
    ),
}
UNDO: dict[str, str] = {
    "src/Modules/Counter/counter.fx": COUNTER_BASE
    + "on press: value = 0\non undo: value = value - 1\n",
    "tests/Counter/counter.test": (
        COUNTER_TEST_BASE
        + "pass presses\ncovers src/Modules/Counter/counter.fx:4\n"
        + "pass undoes\ncovers src/Modules/Counter/counter.fx:5\n"
        + COUNTER_CONTRACT_COVER
    ),
}
DARK_MODE: dict[str, str] = {
    "src/Modules/Store/store.fx": STORE_BASE + "on dark: theme = 1\n",
    "tests/Store/store.test": (
        "# store behaviors\npass starts_at_zero\ncovers src/Modules/Store/store.fx:2\n"
        "pass can_reset\ncovers src/Modules/Store/store.fx:3\n"
        "covers src/Modules/Store/Contracts/store.fx:2-3\n"
        "pass goes_dark\ncovers src/Modules/Store/store.fx:4\n"
    ),
}


def _backlog(app: Path) -> dict[str, dict[str, Any]]:
    loaded = json.loads((app / ".bull/backlog.json").read_text())
    return {item["slug"]: item for item in loaded["items"]}


def _states(app: Path) -> dict[str, str]:
    return {slug: item["state"] for slug, item in _backlog(app).items()}


def _queue(bull: BullRunner, app: Path) -> list[dict[str, Any]]:
    loaded = json.loads(bull_ok(bull, "queue", "--json", cwd=app).stdout)
    entries = loaded["entries"]
    assert isinstance(entries, list)
    return entries


def _queue_slugs(bull: BullRunner, app: Path) -> list[str]:
    return [entry["slug"] for entry in _queue(bull, app)]


def _status(bull: BullRunner, app: Path) -> dict[str, Any]:
    loaded = json.loads(bull_ok(bull, "status", "--json", cwd=app).stdout)
    assert isinstance(loaded, dict)
    return loaded


def _run_json(
    bull: BullRunner, app: Path, *args: str
) -> tuple[int, dict[str, dict[str, Any]]]:
    """Run ``bull queue run <args> --json``; returns the exit code and results by slug."""
    done = bull("queue", "run", *args, "--json", cwd=app)
    loaded = json.loads(done.stdout)
    return done.returncode, {r["slug"]: r for r in loaded["results"]}


def _mark_memo(
    memo: str, module: str, slug: str, files: str, early: bool = False
) -> str:
    """Mark ``module``'s block with ``Changes (<slug>)``, add a Features line and a decision.

    ``early`` puts the marker after the block's ``Depends on`` line instead of before its
    ``Reference tests`` line, so two features marking the same module don't touch the same lines.
    """
    heading = f"### {module}\n"
    start = memo.index(heading)
    if early:
        spot = memo.index("\n", memo.index("- Depends on:", start)) + 1
    else:
        spot = memo.index("- Reference tests:", start)
    memo = memo[:spot] + f"- Changes ({slug}): {files}\n" + memo[spot:]
    features_line = f"- {slug}: a small change to {module}\n"
    if "## Features\n" in memo:
        memo = memo.replace("## Features\n", "## Features\n" + features_line, 1)
    else:
        memo = memo.replace(
            "## Decisions log", "## Features\n" + features_line + "\n## Decisions log"
        )
    return memo.rstrip("\n") + f"\n- {slug}: decided to build it this way.\n"


def _build_feature(
    bull: BullRunner,
    app: Path,
    env: Mapping[str, str],
    slug: str,
    module: str,
    files: Mapping[str, str],
    *,
    start_from: str | None = None,
    early_memo_mark: bool = False,
) -> None:
    """Start ``slug`` on the trunk, build it as the orchestrator would and (optionally) accept it."""
    args = ["feature", "start", slug]
    if start_from:
        args += ["--from", start_from]
    bull_ok(bull, *args, cwd=app)
    assert git_out(app, env, "branch", "--show-current") == f"feature/{slug}/main"
    started = _status(bull, app)
    assert started["feature"]["slug"] == slug

    bull_ok(bull, "status", "stage", "2", cwd=app)
    memo_path = app / "docs/outline.md"
    unit_files = "counter.fx" if module == "Counter" else "store.fx"
    memo_path.write_text(
        _mark_memo(memo_path.read_text(), module, slug, unit_files, early_memo_mark),
        encoding="utf-8",
    )
    commit_all(app, env, f"docs: {slug} memo")
    bull_ok(bull, "status", "checkpoint", "outline-approved", cwd=app)
    planned = bull_ok(bull, "feature", "plan", cwd=app)
    assert f"Reopened {module}" in planned.stdout
    commit_all(app, env, f"chore: plan {slug}")
    bull_ok(bull, "status", "checkpoint", "setup", cwd=app)
    bull_ok(bull, "status", "stage", "3", cwd=app)
    bull_ok(bull, "status", "checkpoint", "skeleton", cwd=app)
    bull_ok(bull, "status", "stage", "4", cwd=app)
    bull_ok(bull, "status", "checkpoint", "ui-approved", cwd=app)
    bull_ok(bull, "status", "stage", "5", cwd=app)
    commit_all(app, env, f"chore: {slug} skeleton")

    bull_ok(bull, "status", "module", module, "in_progress", cwd=app)
    bull_ok(bull, "status", "unit", module, "1", "tests", cwd=app)
    write_files(app, {k: v for k, v in files.items() if k.startswith("tests/")})
    commit_all(app, env, f"test({module}): {slug} tests")
    write_files(app, {k: v for k, v in files.items() if k.startswith("src/")})
    bull_ok(bull, "gates", module, "--fast", cwd=app)
    bull_ok(bull, "status", "unit", module, "1", "code", cwd=app)
    bull_ok(bull, "status", "unit", module, "1", "done", cwd=app)
    commit_all(app, env, f"feat({module}): {slug}")
    bull_ok(bull, "gates", module, cwd=app)
    bull_ok(bull, "status", "module", module, "done", cwd=app)
    commit_all(app, env, f"chore: {module} done")
    bull_ok(bull, "status", "stage", "6", cwd=app)
    bull_ok(bull, "status", "checkpoint", "accepted", cwd=app)
    commit_all(app, env, f"chore: {slug} verified")
    accepted = bull_ok(bull, "feature", "accept", cwd=app)
    assert slug in accepted.stdout
    assert git_out(app, env, "branch", "--show-current") == "main"
    assert git_out(app, env, "status", "--porcelain") == ""


def _tag_exists(app: Path, env: Mapping[str, str], tag: str) -> bool:
    found = git(app, env, "rev-parse", "--verify", f"refs/tags/{tag}", check=False)
    return found.returncode == 0


def _new_app(bull: BullRunner, tmp_path: Path, env: Mapping[str, str]) -> Path:
    app = new_accepted_tally_app(bull, tmp_path, env)
    ideas = tmp_path / "ideas.md"
    ideas.write_text(IDEAS, encoding="utf-8")
    bull_ok(bull, "feature", "import", str(ideas), cwd=app)
    commit_all(app, env, "chore: queue ideas")
    return app


def _file(app: Path, rel: str) -> str:
    return (app / rel).read_text()


def test_accepted_features_wait_in_the_queue_and_merge_in_order(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)

    # reset-button is built and accepted: queued, not merged.
    _build_feature(bull, app, env, "reset-button", "Counter", RESET_BUTTON)
    assert _queue_slugs(bull, app) == ["reset-button"]
    listed = bull_ok(bull, "queue", cwd=app).stdout
    assert "reset-button" in listed
    assert "on press" not in _file(app, "src/Modules/Counter/counter.fx")
    assert _states(app)["reset-button"] == "accepted"
    assert _status(bull, app)["feature"] is None
    assert not _tag_exists(app, env, "feature/reset-button/accepted")
    not_merged = git(
        app,
        env,
        "merge-base",
        "--is-ancestor",
        "feature/reset-button/main",
        "main",
        check=False,
    )
    assert not_merged.returncode == 1

    # undo starts from reset-button's branch; dark-mode from the trunk.
    _build_feature(bull, app, env, "undo", "Counter", UNDO, start_from="reset-button")
    assert _backlog(app)["undo"]["from"] == "reset-button"
    assert "on press" not in _file(app, "src/Modules/Counter/counter.fx")
    _build_feature(bull, app, env, "dark-mode", "Store", DARK_MODE)
    queue = _queue(bull, app)
    assert [(e["position"], e["slug"], e["from"]) for e in queue] == [
        (1, "reset-button", None),
        (2, "undo", "reset-button"),
        (3, "dark-mode", None),
    ]
    undo_base = git_out(app, env, "merge-base", "feature/undo/main", "main")
    assert undo_base
    assert (
        git(
            app,
            env,
            "merge-base",
            "--is-ancestor",
            "feature/reset-button/main",
            "feature/undo/main",
            check=False,
        ).returncode
        == 0
    )

    # `queue move undo 1` puts undo first, but the run still merges its base first.
    bull_ok(bull, "queue", "move", "undo", "1", cwd=app)
    assert _queue_slugs(bull, app) == ["undo", "reset-button", "dark-mode"]
    assert git_out(app, env, "status", "--porcelain") == ""

    code, results = _run_json(bull, app)
    assert code == 0, results
    assert list(results) == ["reset-button", "undo", "dark-mode"]
    shas = []
    for slug in ("reset-button", "undo", "dark-mode"):
        result = results[slug]
        assert result["outcome"] == "merged"
        assert re.fullmatch(r"queue/\d{4}-\d{2}-\d{2}/" + slug, result["queue_branch"])
        shas.append(result["sha"])
        assert (
            git_out(app, env, "rev-parse", f"feature/{slug}/accepted^{{commit}}")
            == result["sha"]
        )
    # Each merge fast-forwarded the trunk: the earlier head is an ancestor of the later one.
    for earlier, later in itertools.pairwise(shas):
        git(app, env, "merge-base", "--is-ancestor", earlier, later)
    assert git_out(app, env, "rev-parse", "main") == shas[-1]
    assert git_out(app, env, "branch", "--show-current") == "main"
    assert git_out(app, env, "status", "--porcelain") == ""

    # main holds all three features' code.
    counter = _file(app, "src/Modules/Counter/counter.fx")
    assert "on press" in counter and "on undo" in counter
    assert "on dark" in _file(app, "src/Modules/Store/store.fx")

    # The bookkeeping clashes were resolved by bull.
    memo = _file(app, "docs/outline.md")
    assert "<<<<<<<" not in memo and ">>>>>>>" not in memo
    for slug in ("reset-button", "undo", "dark-mode"):
        assert f"- {slug}: a small change to" in memo
        assert f"- {slug}: decided to build it this way." in memo
    assert "<<<<<<<" not in _file(app, ".bull/backlog.json")
    assert _states(app) == {
        "reset-button": "merged",
        "undo": "merged",
        "dark-mode": "merged",
    }
    status = _status(bull, app)
    assert status["feature"] is None
    assert {m["name"]: m["state"] for m in status["modules"]} == {
        "Store": "done",
        "Counter": "done",
    }

    # Every item reads merged; the queue is empty.
    listing = json.loads(bull_ok(bull, "feature", "list", "--json", cwd=app).stdout)
    assert {i["slug"]: i["state"] for i in listing} == {
        "reset-button": "merged",
        "undo": "merged",
        "dark-mode": "merged",
    }
    assert _queue(bull, app) == []
    assert "empty" in bull_ok(bull, "queue", cwd=app).stdout.lower()
    tags = json.loads(bull_ok(bull, "status", "tags", "--json", cwd=app).stdout)
    for slug in ("reset-button", "undo", "dark-mode"):
        assert f"feature/{slug}/accepted" in tags


def test_a_feature_failing_the_gates_stays_queued_until_fixed(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)

    # reset-button inserts a code line before the others in Store; dark-mode appends one and
    # covers it by its line number. Each passes alone; merged, the lines no longer line up.
    shift_store = {
        "src/Modules/Store/store.fx": "# store\non shift: value = 1\nstart value 0\non reset: value = 0\n",
        "tests/Store/store.test": (
            "# store behaviors\npass starts_at_zero\ncovers src/Modules/Store/store.fx:2-3\n"
            "pass can_reset\ncovers src/Modules/Store/store.fx:4\n"
            "covers src/Modules/Store/Contracts/store.fx:2-3\n"
        ),
    }
    _build_feature(bull, app, env, "reset-button", "Store", shift_store)
    dark_in_own_file = {
        "src/Modules/Store/store.fx": (
            "# store\nstart value 0\non reset: value = 0\non dark: theme = 1\n"
        ),
        "tests/Store/dark.test": "pass goes_dark\ncovers src/Modules/Store/store.fx:4\n",
    }
    _build_feature(
        bull, app, env, "dark-mode", "Store", dark_in_own_file, early_memo_mark=True
    )
    assert _queue_slugs(bull, app) == ["reset-button", "dark-mode"]

    code, results = _run_json(bull, app)
    assert code == 1
    assert results["reset-button"]["outcome"] == "merged"
    failed = results["dark-mode"]
    assert failed["outcome"] == "failed"
    assert re.fullmatch(r"queue/\d{4}-\d{2}-\d{2}/dark-mode", failed["queue_branch"])
    assert failed["detail"]
    assert failed["sha"] is None

    # main stays at the reset-button merge; dark-mode is still queued, untagged.
    assert git_out(app, env, "rev-parse", "main") == results["reset-button"]["sha"]
    assert "on dark" not in _file(app, "src/Modules/Store/store.fx")
    assert _queue_slugs(bull, app) == ["dark-mode"]
    assert _states(app)["dark-mode"] == "accepted"
    assert not _tag_exists(app, env, "feature/dark-mode/accepted")
    assert (
        git(
            app, env, "rev-parse", "--verify", failed["queue_branch"], check=False
        ).returncode
        == 0
    )

    text = bull("queue", "run", cwd=app)
    assert text.returncode == 1
    assert "failed dark-mode" in text.stdout + text.stderr
    assert "bull queue fix dark-mode" in text.stdout + text.stderr

    # queue fix reopens it at stage 6 on its branch with main merged in.
    fixed = bull_ok(bull, "queue", "fix", "dark-mode", cwd=app)
    assert "dark-mode" in fixed.stdout
    assert git_out(app, env, "branch", "--show-current") == "feature/dark-mode/main"
    status = _status(bull, app)
    assert status["feature"]["slug"] == "dark-mode"
    assert status["stage"] == 6
    git(app, env, "merge-base", "--is-ancestor", "main", "HEAD")
    assert "on shift" in _file(app, "src/Modules/Store/store.fx")
    assert git_out(app, env, "status", "--porcelain") == ""
    assert _states(app)["dark-mode"] == "active"

    # The fix: cover the shifted line, then accept again and merge.
    write_files(
        app,
        {
            "tests/Store/dark.test": (
                "pass goes_dark\ncovers src/Modules/Store/store.fx:5\n"
            ),
        },
    )
    commit_all(app, env, "fix(Store): dark-mode lines after reset-button")
    bull_ok(bull, "status", "checkpoint", "accepted", cwd=app)
    commit_all(app, env, "chore: dark-mode verified again")
    bull_ok(bull, "feature", "accept", cwd=app)
    assert git_out(app, env, "branch", "--show-current") == "main"
    assert _queue_slugs(bull, app) == ["dark-mode"]

    code, results = _run_json(bull, app, "dark-mode")
    assert code == 0, results
    assert results["dark-mode"]["outcome"] == "merged"
    assert "on dark" in _file(app, "src/Modules/Store/store.fx")
    assert _states(app)["dark-mode"] == "merged"
    assert _tag_exists(app, env, "feature/dark-mode/accepted")
    assert _queue(bull, app) == []


def test_a_code_conflict_is_reported_and_leaves_main_unchanged(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    store_a = {
        "src/Modules/Store/store.fx": "# store\nstart value 1\non reset: value = 0\n",
        "tests/Store/store.test": (
            "# store behaviors\npass starts_at_one\ncovers src/Modules/Store/store.fx:2\n"
            "pass can_reset\ncovers src/Modules/Store/store.fx:3\n"
            "covers src/Modules/Store/Contracts/store.fx:2-3\n"
        ),
    }
    store_b = {
        "src/Modules/Store/store.fx": "# store\nstart value 2\non reset: value = 0\n",
        "tests/Store/store.test": (
            "# store behaviors\npass starts_at_two\ncovers src/Modules/Store/store.fx:2\n"
            "pass can_reset\ncovers src/Modules/Store/store.fx:3\n"
            "covers src/Modules/Store/Contracts/store.fx:2-3\n"
        ),
    }
    _build_feature(bull, app, env, "reset-button", "Store", store_a)
    _build_feature(bull, app, env, "dark-mode", "Store", store_b, early_memo_mark=True)

    code, results = _run_json(bull, app)
    assert code == 1
    assert results["reset-button"]["outcome"] == "merged"
    clash = results["dark-mode"]
    assert clash["outcome"] == "conflict"
    assert any("store.fx" in line for line in clash["detail"])
    assert clash["sha"] is None

    assert git_out(app, env, "rev-parse", "main") == results["reset-button"]["sha"]
    assert "start value 1" in _file(app, "src/Modules/Store/store.fx")
    assert git_out(app, env, "status", "--porcelain") == ""
    assert git_out(app, env, "branch", "--show-current") == "main"
    assert _queue_slugs(bull, app) == ["dark-mode"]
    assert _states(app)["dark-mode"] == "accepted"
    assert not _tag_exists(app, env, "feature/dark-mode/accepted")


def test_dependents_of_a_failed_or_removed_base_are_held(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)

    # reset-button breaks the Store tests once merged with the others' changes: it fails on its own
    # merged state here by carrying a failing test.
    _build_feature(bull, app, env, "reset-button", "Counter", RESET_BUTTON)
    _build_feature(bull, app, env, "undo", "Counter", UNDO, start_from="reset-button")
    # Break reset-button's branch after acceptance (a failing test added to its branch).
    git(app, env, "switch", "feature/reset-button/main")
    write_files(app, {"tests/Store/broken.test": "fail store_is_broken\n"})
    commit_all(app, env, "test(Store): a failing test")
    git(app, env, "switch", "main")

    code, results = _run_json(bull, app)
    assert code == 1
    assert results["reset-button"]["outcome"] == "failed"
    assert any("store_is_broken" in line for line in results["reset-button"]["detail"])
    held = results["undo"]
    assert held["outcome"] == "held"
    assert "waits for reset-button" in " ".join(held["detail"])
    assert "on undo" not in _file(app, "src/Modules/Counter/counter.fx")
    assert _queue_slugs(bull, app) == ["reset-button", "undo"]

    # After the base is removed from the queue, undo is held because its base left.
    removed = bull_ok(bull, "queue", "remove", "reset-button", cwd=app)
    assert "undo" in removed.stdout
    assert _states(app)["reset-button"] == "abandoned"
    assert _queue_slugs(bull, app) == ["undo"]
    code, results = _run_json(bull, app)
    assert code == 1
    assert results["undo"]["outcome"] == "held"
    assert "left the queue" in " ".join(results["undo"]["detail"])
    assert "reset-button" in " ".join(results["undo"]["detail"])
    assert _queue_slugs(bull, app) == ["undo"]
    assert "on undo" not in _file(app, "src/Modules/Counter/counter.fx")


def test_queue_fix_is_refused_while_a_feature_is_active(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)
    _build_feature(bull, app, env, "reset-button", "Counter", RESET_BUTTON)
    bull_ok(bull, "feature", "start", "dark-mode", cwd=app)
    git(app, env, "switch", "main")

    refused = bull("queue", "fix", "reset-button", cwd=app)
    assert refused.returncode != 0
    assert "dark-mode" in refused.stdout + refused.stderr
    assert git_out(app, env, "branch", "--show-current") == "main"
    assert _states(app)["reset-button"] == "accepted"
    assert _status(bull, app)["feature"]["slug"] == "dark-mode"
    assert _queue_slugs(bull, app) == ["reset-button"]


def test_starting_from_a_feature_that_is_not_queued_is_refused(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> None:
    env = journey_env
    app = _new_app(bull, tmp_path, env)

    refused = bull("feature", "start", "undo", "--from", "reset-button", cwd=app)
    assert refused.returncode != 0
    assert "not in the merge queue" in refused.stdout + refused.stderr
    assert git_out(app, env, "branch", "--show-current") == "main"
    assert _states(app)["undo"] == "queued"
    assert _status(bull, app)["feature"] is None
    assert (
        git(
            app, env, "rev-parse", "--verify", "feature/undo/main", check=False
        ).returncode
        != 0
    )
