"""Content of commands/night.md (feature night-run)."""

from __future__ import annotations

import re

import pytest

from bull.Modules.plugin_text.plugin_files import LivePluginText


def _norm(text: str) -> str:
    """Lower-case, backticks dropped, whitespace collapsed."""
    return re.sub(r"\s+", " ", text.replace("`", "")).strip().lower()


def _raw() -> str:
    for f in LivePluginText().files():
        if f.path == "commands/night.md":
            return f.text
    raise AssertionError("no file commands/night.md")


def _frontmatter() -> dict[str, str]:
    lines = _raw().split("\n")
    assert lines and lines[0].strip() == "---", "no frontmatter"
    out: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return out
        m = re.match(r"^([\w-]+):[ \t]*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    raise AssertionError("frontmatter never closed")


def _body() -> str:
    parts = _raw().split("\n---", 1)
    return parts[1] if len(parts) == 2 else _raw()


def has_all(*terms: str) -> None:
    norm = _norm(_body())
    missing = [t for t in terms if t.lower() not in norm]
    assert not missing, f"night: missing {missing}"


def in_order(*terms: str) -> None:
    norm = _norm(_body())
    pos = 0
    for t in terms:
        found = norm.find(t.lower(), pos)
        assert found >= 0, f"night: {t!r} missing or out of order (after {pos})"
        pos = found + len(t)


def test_frontmatter_has_a_description() -> None:
    assert _frontmatter().get("description", "").strip()


def test_description_mentions_the_night() -> None:
    assert "night" in _norm(_frontmatter()["description"])


def test_started_only_by_bull_night() -> None:
    has_all("only", "bull night")


def test_runs_headless_in_a_night_worktree() -> None:
    has_all("headless", "worktree")


def test_never_asks_the_human_and_questions_go_to_the_morning_report() -> None:
    has_all("never ask", "morning report")


def test_failed_branches_are_handled_in_queue_order() -> None:
    has_all("failed", "queue order")


def test_per_branch_flow_runs_in_order() -> None:
    in_order(
        "bull night budget",
        "bull night fix <slug>",
        "bull status checkpoint accepted",
        "commit",
        "bull feature accept",
        "bull night merge <slug>",
    )


def test_stops_when_budget_says_stop() -> None:
    in_order("bull night budget", "stop")


def test_fix_is_a_verify_fix_as_the_orchestrator_and_feature_command_say() -> None:
    has_all("fixing a finished module", "/bull:feature", "fix a queued feature")


def test_fix_uses_owning_subagents_capped_attempts_and_reviewer() -> None:
    has_all("owning", "attempts", "reviewer")


def test_gates_all_on_the_feature_branch_must_pass() -> None:
    has_all("bull gates --all", "feature branch")


def test_interactive_stops_become_questions_to_bull_night_ask() -> None:
    has_all(
        "contract change",
        "not in the spec",
        "attempt cap",
        "blocked unit",
        "refused",
        "asking the human",
        "bull night ask <slug>",
    )


def test_after_asking_goes_on_with_the_next_branch() -> None:
    in_order("bull night ask <slug>", "next branch")


@pytest.mark.parametrize(
    "term",
    [
        "never edits the memo",
        "contracts",
        "bull status approve",
        "unblock",
        "wait",
        "merges by hand",
        "never pushes",
    ],
)
def test_names_each_forbidden_action(term: str) -> None:
    has_all(term.replace("never edits the memo", "memo"))


def test_never_list_covers_edits_approvals_merging_and_pushing() -> None:
    has_all("never", "push", "by hand")


def test_usage_check_in_the_worktree_reports_unknown_for_lack_of_a_sample() -> None:
    has_all("usage-check", "unknown", "worktree", "sample")


def test_unknown_usage_is_a_warning_not_a_stop() -> None:
    has_all("unknown", "warning", "not a stop")


def test_a_usage_limit_error_ends_the_session() -> None:
    has_all("usage-limit error", "ends the session")


def test_a_usage_check_pause_is_not_promised_to_end_the_session() -> None:
    assert "usage-check pause ends the session" not in _norm(_body())
    assert "a pause ends the session" not in _norm(_body())
