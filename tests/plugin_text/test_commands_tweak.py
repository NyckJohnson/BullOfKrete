"""Content of commands/tweak.md (feature tweak-flow)."""

from __future__ import annotations

import re

import pytest

from bull.Modules.plugin_text.plugin_files import LivePluginText


def _norm(text: str) -> str:
    """Lower-case, backticks dropped, whitespace collapsed."""
    return re.sub(r"\s+", " ", text.replace("`", "")).strip().lower()


def _raw() -> str:
    for f in LivePluginText().files():
        if f.path == "commands/tweak.md":
            return f.text
    raise AssertionError("no file commands/tweak.md")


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
    assert not missing, f"tweak: missing {missing}"


def in_order(*terms: str) -> None:
    norm = _norm(_body())
    pos = 0
    for t in terms:
        found = norm.find(t.lower(), pos)
        assert found >= 0, f"tweak: {t!r} missing or out of order (after {pos})"
        pos = found + len(t)


def test_frontmatter_has_a_description() -> None:
    assert _frontmatter().get("description", "").strip()


def test_description_says_quick_look_only_rounds() -> None:
    desc = _norm(_frontmatter()["description"])
    assert "look" in desc or "tweak" in desc


def test_says_rounds_are_look_only_with_views_and_styles() -> None:
    has_all("look", "views", "styles", "tweak_glob")


def test_starts_inside_active_feature_at_stage_4_or_6_without_a_title() -> None:
    has_all("bull tweak start", "stage 4", "6", "no title")


def test_first_build_start_is_at_prototype_or_verify_with_no_title_on_the_trunk() -> (
    None
):
    has_all("first build", "prototype", "verify", "no title", "trunk")


def test_first_build_start_is_not_limited_to_an_active_feature() -> None:
    norm = _norm(_body())
    start = norm.find("first build")
    assert start >= 0
    assert "bull tweak start" in norm[max(0, start - 400) : start + 400]


def test_first_build_prototype_accept_continues_prototype() -> None:
    in_order("first build", "prototype", "/bull:prototype")


def _bullet(start: str, end: str) -> str:
    norm = _norm(_body())
    i = norm.find(start)
    assert i >= 0, f"tweak: no {start!r}"
    j = norm.find(end, i + len(start))
    return norm[i : j if j >= 0 else len(norm)]


def test_first_build_verify_accept_keeps_stage_6_and_rebuilds_as_fixing_a_finished_module() -> (
    None
):
    bullet = _bullet("**in the first build**", "**stand-alone**")
    for t in ("verify", "stage 6", "fixing a finished module", "/bull:verify"):
        assert t in bullet, f"missing {t!r}"
    assert bullet.index("fixing a finished module") < bullet.index("/bull:verify")
    assert "back to stage 5" not in bullet
    assert "stage 5 loop" not in bullet


def test_first_build_verify_accept_has_no_gates_all_step() -> None:
    assert "bull gates --all" not in _bullet(
        "**in the first build**", "**stand-alone**"
    )


def test_first_build_verify_accept_names_fix_branch_merge_and_fixed_tag_one_after_another() -> (
    None
):
    bullet = _bullet("**in the first build**", "**stand-alone**")
    assert "one after another" in bullet
    for t in ("fix branch", "merge", "fixed"):
        assert t in bullet, f"missing {t!r}"


def test_first_build_new_file_goes_in_a_new_unit_then_init_modules_replace() -> None:
    has_all("bull status init-modules --replace")
    in_order("first build", "new unit", "bull status init-modules --replace")


def test_standalone_start_takes_a_title_when_no_feature_is_active() -> None:
    has_all('bull tweak start "<Title>"', "no feature")


def test_standalone_is_a_short_feature_without_discuss_outline_or_skeleton() -> None:
    has_all("short feature", "discuss", "outline", "skeleton")


def test_part_flag_is_named_for_apps_with_parts() -> None:
    has_all("--part <name>", "parts")


def test_round_flow_runs_in_order() -> None:
    in_order(
        "describes",
        "screen-builder",
        "MODE: tweak",
        'bull tweak round "<what>"',
        "bull stack setup",
    )


def test_round_commits_and_human_tries_the_app_the_stack_way() -> None:
    has_all("bull stack setup", "tries")


def test_no_gates_of_any_kind_between_rounds() -> None:
    has_all("no gates")


def test_undo_that_runs_bull_tweak_undo() -> None:
    has_all("undo that", "bull tweak undo")


def test_start_over_runs_bull_tweak_restart() -> None:
    has_all("start over", "bull tweak restart")


def test_undo_and_restart_do_not_rewrite_history() -> None:
    has_all("history")


def test_logic_changes_are_out_of_scope_and_offered_as_a_feature() -> None:
    has_all("logic", "out of scope", "bull feature add")


def test_accept_runs_bull_tweak_accept() -> None:
    has_all("bull tweak accept")


def test_refusal_naming_a_new_file_adds_a_unit_plans_and_accepts_again() -> None:
    in_order("new file", "new unit", "| <file>", "bull feature plan", "accept again")


def test_after_accept_inside_a_feature_continues_bull_feature() -> None:
    has_all("/bull:feature", "inside a feature")


def test_inside_feature_at_verify_stage_stays_6_and_modules_are_rebuilt_as_fixing_a_finished_module() -> (
    None
):
    bullet = _bullet("**inside a feature**", "**in the first build**")
    for t in ("verify", "stage 6", "fixing a finished module", "one after another"):
        assert t in bullet, f"missing {t!r}"
    assert "back to stage 5" not in bullet
    assert "fix branch" in bullet and "fixed" in bullet
    assert "merge" in bullet


def test_standalone_runs_stage_5_loop_with_change_slug_and_rounds_as_scope() -> None:
    in_order(
        "stand-alone",
        "stage 5",
        "CHANGE: <slug>",
        "rounds",
        "agreed scope",
    )


def test_standalone_short_verify_runs_in_order() -> None:
    in_order(
        "short verify",
        "bull status stage 6",
        "bull gates --journeys",
        "SCOPE: feature <slug>",
        "bull status checkpoint accepted",
        "Features line",
        "commit",
        "bull feature accept",
    )


def test_short_verify_has_no_hands_on() -> None:
    has_all("no hands-on")


def test_discard_runs_bull_tweak_discard_and_abandons_a_standalone_feature() -> None:
    in_order("bull tweak discard", "abandon")


@pytest.mark.parametrize(
    "cmd",
    ["undo", "restart", "accept", "discard", "round", "start"],
)
def test_every_tweak_subcommand_is_mentioned(cmd: str) -> None:
    has_all(f"bull tweak {cmd}")
