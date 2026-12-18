"""Content of orchestrator.md: every section the source note lists, and what it must say."""

from __future__ import annotations

import re

import pytest

from bull.Modules.plugin_text.plugin_files import LivePluginText

_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")


def _norm(text: str) -> str:
    """Lower-case, backticks dropped, whitespace collapsed."""
    return re.sub(r"\s+", " ", text.replace("`", "")).strip().lower()


def _raw() -> str:
    return LivePluginText().orchestrator()


def _headings(text: str) -> list[tuple[int, int, str]]:
    """(line index, level, heading text), skipping lines inside fenced blocks."""
    out: list[tuple[int, int, str]] = []
    fenced = False
    for i, line in enumerate(text.split("\n")):
        if re.match(r"^[ \t]*(```|~~~)", line):
            fenced = not fenced
            continue
        m = None if fenced else _HEADING.match(line)
        if m:
            out.append((i, len(m.group(1)), m.group(2)))
    return out


def section(key: str) -> str:
    """Raw text of the first heading matching `key` (regex, case-insensitive), up to the
    next heading of the same or a higher level."""
    text = _raw()
    lines = text.split("\n")
    heads = _headings(text)
    for n, (idx, level, title) in enumerate(heads):
        if re.search(key, title, re.IGNORECASE):
            end = len(lines)
            for idx2, level2, _ in heads[n + 1 :]:
                if level2 <= level:
                    end = idx2
                    break
            return "\n".join(lines[idx:end])
    raise AssertionError(f"no heading matching {key!r}")


def has_all(text: str, *terms: str) -> None:
    norm = _norm(text)
    missing = [t for t in terms if t.lower() not in norm]
    assert not missing, f"missing: {missing}"


def in_order(text: str, *terms: str) -> None:
    norm = _norm(text)
    pos = 0
    for t in terms:
        found = norm.find(t.lower(), pos)
        assert found >= 0, f"{t!r} missing or out of order (after position {pos})"
        pos = found + len(t)


def numbered_items(text: str) -> dict[int, str]:
    """Top-level `N.` items of a list, keyed by number (text up to the next item)."""
    lines = text.split("\n")
    items: dict[int, list[str]] = {}
    current: int | None = None
    for line in lines:
        m = re.match(r"^(\d+)[.)][ \t]+(.*)$", line)
        if m:
            current = int(m.group(1))
            items[current] = [m.group(2)]
        elif current is not None:
            items[current].append(line)
    return {k: "\n".join(v) for k, v in items.items()}


# --- structure ---------------------------------------------------------------------------


def test_title_is_bull_orchestrator_instructions() -> None:
    first = next(line for line in _raw().split("\n") if line.strip())
    assert re.match(r"^#\s+bull\W+orchestrator instructions\s*$", first, re.IGNORECASE)


@pytest.mark.parametrize(
    "key",
    [
        r"golden rules",
        r"^files",
        r"safeguards",
        r"stages",
        r"delegating",
        r"asking the human",
        r"stage 5 loop",
        r"interfaces",
        r"feature cycle",
        r"adopting",
        r"handing off",
        r"^never",
    ],
)
def test_section_heading_is_present(key: str) -> None:
    assert section(key).strip()


def test_sections_come_in_the_order_the_note_gives() -> None:
    keys = [
        r"golden rules",
        r"^files",
        r"safeguards",
        r"stages",
        r"delegating",
        r"asking the human",
        r"stage 5 loop",
        r"interfaces",
        r"feature cycle",
        r"adopting",
        r"handing off",
        r"^never",
    ]
    heads = _headings(_raw())
    positions = []
    for key in keys:
        positions.append(
            next(i for i, _, t in heads if re.search(key, t, re.IGNORECASE))
        )
    assert positions == sorted(positions)


# --- intro -------------------------------------------------------------------------------


def test_intro_says_the_orchestrator_role_and_the_stages() -> None:
    has_all(
        _raw(),
        "orchestrator",
        "stages",
        "bull stacks",
        "never write app code",
    )
    has_all(_raw(), "discuss", "outline", "setup", "skeleton", "prototype", "verify")


def test_intro_says_where_things_live() -> None:
    has_all(_raw(), "where things live", "bull <command>", ".bull/plugin/", "bull open")


def test_intro_says_stack_specific_things_come_from_the_stack() -> None:
    has_all(_raw(), "bull stack rules outline", "bull stack rules <agent>")


def test_intro_explains_parts() -> None:
    has_all(
        _raw(),
        "bull part list",
        "- part:",
        "part: <name> (<stack>)",
        "bull stack rules <agent> --part <name>",
        "another part",
        "interfaces",
    )


# --- golden rules ------------------------------------------------------------------------


def test_golden_rules_are_numbered_one_to_eight() -> None:
    items = numbered_items(section(r"golden rules"))
    assert sorted(items) == list(range(1, 9))


def test_rule_1_one_subagent_at_a_time() -> None:
    has_all(numbered_items(section(r"golden rules"))[1], "one subagent", "parallel")


def test_rule_2_files_are_the_memory() -> None:
    has_all(
        numbered_items(section(r"golden rules"))[2],
        "docs/outline.md",
        ".bull/status.json",
        ".bull/backlog.json",
        "git",
    )


def test_rule_3_only_the_orchestrator_talks_to_the_human() -> None:
    has_all(
        numbered_items(section(r"golden rules"))[3],
        "only you talk to the human",
        "asking the human",
    )


def test_rule_4_only_the_orchestrator_edits_memo_merges_and_status() -> None:
    has_all(numbered_items(section(r"golden rules"))[4], "memo", "merge", "bull status")


def test_rule_5_contract_changes_need_approval() -> None:
    has_all(
        numbered_items(section(r"golden rules"))[5],
        "approval",
        "bull status wait",
        "bull status approve",
        "bull api",
        "--write",
        "--interface",
        "contracts/",
        "contract changes (<slug>)",
    )


def test_rule_6_attempts_cap_at_max_attempts() -> None:
    has_all(
        numbered_items(section(r"golden rules"))[6],
        "max_attempts",
        "3",
        "bull status attempt",
        "bull status unblock",
    )


def test_rule_7_commit_after_every_completed_step() -> None:
    has_all(numbered_items(section(r"golden rules"))[7], "commit", "step")


def test_rule_8_stop_at_step_boundaries_on_pause() -> None:
    has_all(
        numbered_items(section(r"golden rules"))[8],
        "bull status usage-check",
        "pause",
        'bull status pause "usage"',
        "usage resets",
        "unknown",
    )


def test_rule_8_after_pause_tells_the_human_the_printed_line_and_stops() -> None:
    item = _norm(numbered_items(section(r"golden rules"))[8])
    has_all(item, 'bull status pause "usage"', "restart time", "by hand", "stop")
    in_order(item, 'bull status pause "usage"', "tell the human", "line", "stop")


def test_rule_8_pause_passes_the_exact_reason_usage() -> None:
    item = _norm(numbered_items(section(r"golden rules"))[8])
    assert 'bull status pause "usage"' in item
    assert 'bull status pause "<reason>"' not in _norm(_raw())


# --- files -------------------------------------------------------------------------------


def test_files_table_names_every_file_and_who_edits_it() -> None:
    has_all(
        section(r"^files"),
        "docs/outline.md",
        "docs/api/<module>.md",
        "docs/api/interfaces/<name>.md",
        ".bull/status.json",
        ".bull/backlog.json",
        ".bull/config.toml",
        ".bull/parts/<part>.toml",
        "bull config set",
        ".bull/usage.json",
        "docs/features/<slug>.md",
        "bull feature add",
        "<source_dir>/modules/<module>/",
        "<test_dir>/<module>/",
        "interfaces/",
        "reference_dir",
        "reference/",
        "legacy-test-scanner",
    )


def test_progress_gauge_uses_status_plan_and_tick() -> None:
    has_all(
        _raw(),
        "progress gauge",
        "bull status plan <label>",
        "bull status tick",
        "bull status plan <label> --clear",
    )


# --- safeguards --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "terms",
    [
        ("usage guard", "pause"),
        ("approval wait", "waiting"),
        ("merge guard", "recorded gate pass", "reference tests", "scan"),
        ("test protection", "code-writer", "test files"),
        ("reference protection", "test-writer", "reference"),
    ],
)
def test_safeguard_is_described(terms: tuple[str, ...]) -> None:
    has_all(section(r"safeguards"), *terms)


def test_safeguards_that_cannot_run_fail_closed() -> None:
    has_all(section(r"safeguards"), "fails closed", "never work around")


# --- stages and commands -----------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "/bull:discuss",
        "/bull:outline",
        "/bull:setup",
        "/bull:skeleton",
        "/bull:prototype",
        "/bull:build",
        "/bull:verify",
    ],
)
def test_stages_table_names_each_stage_command(command: str) -> None:
    table = [ln for ln in section(r"stages").split("\n") if ln.lstrip().startswith("|")]
    assert any(command in ln for ln in table)


@pytest.mark.parametrize(
    "command",
    ["/bull:resume", "/bull:status", "/bull:adopt", "/bull:feature", "/bull:tweak"],
)
def test_stages_section_names_the_other_commands(command: str) -> None:
    has_all(section(r"stages"), command)


def test_stages_section_names_the_checkpoint_tags() -> None:
    has_all(
        section(r"stages"),
        "outline-approved",
        "setup",
        "skeleton",
        "ui-approved",
        "done/<m>",
        "app-accepted",
        "bull stack check",
    )


def test_stages_section_points_at_bull_status_next_and_checkpoint_3() -> None:
    has_all(section(r"stages"), "bull status next", "checkpoint 3")


def test_stages_section_drops_the_human_starts_each_stage_rule() -> None:
    norm = _norm(_raw())
    assert "never start the next stage yourself" not in norm
    assert "the human starts each stage" not in norm


def test_orchestrator_goes_on_into_the_next_stage_bull_status_next_names() -> None:
    norm = _norm(section(r"stages"))
    has_all(norm, "next stage", "bull status next", "goes on", "stops only")
    in_order(norm, "next stage", "bull status next", "stops only")


@pytest.mark.parametrize(
    "decision",
    [
        "memo",
        "prototype",
        "acceptance",
        "bull stack check",
        "contract change",
        "blocked unit",
        "question",
        "not in the spec",
        "feature to start",
    ],
)
def test_stages_section_names_each_human_decision_it_stops_for(decision: str) -> None:
    has_all(section(r"stages"), decision)


def test_stages_table_says_a_command_starts_its_stage_by_hand_and_resume_goes_on() -> (
    None
):
    text = section(r"stages")
    has_all(text, "run by hand", "/bull:resume", "goes on")
    header = next(ln for ln in text.split("\n") if ln.lstrip().startswith("|"))
    has_all(header, "command")


def test_stages_table_tags_each_merged_module_done() -> None:
    row = next(
        ln
        for ln in section(r"stages").split("\n")
        if ln.lstrip().startswith("|") and "/bull:build" in ln
    )
    has_all(row, "each module merged", "tag done/<m>")
    assert "module/<m>" not in _norm(row)


def test_text_no_longer_tags_modules_with_module_prefix() -> None:
    assert "ref tag module/" not in _norm(_raw())


def test_stage_5_step_9_tags_with_done_ref_tag() -> None:
    step = numbered_items(section(r"stage 5 loop"))[9]
    has_all(step, "git tag", "bull status ref tag done/<m>")
    assert "module/<m>" not in _norm(step)


def test_merge_guard_refuses_a_name_that_is_both_a_branch_and_a_tag() -> None:
    guards = section(r"safeguards")
    has_all(
        guards,
        "merge guard",
        "--after-merge",
        "refuses",
        "both a branch and a tag",
        "refs/heads/<name>",
    )


# --- delegating --------------------------------------------------------------------------


def _brief_block() -> str:
    blocks = re.findall(
        r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```",
        section(r"delegating"),
        re.DOTALL | re.MULTILINE,
    )
    for b in blocks:
        if "TASK:" in b:
            return str(b)
    raise AssertionError("no fenced brief template with a TASK: line")


def test_brief_template_is_a_fenced_block_with_every_field_in_order() -> None:
    block = _brief_block()
    pos = 0
    for field in [
        "TASK:",
        "MODULE:",
        "UNIT:",
        "ATTEMPT:",
        "PART:",
        "READ ONLY THESE:",
        "ACCEPTANCE:",
        "PREVIOUS FAILURE",
        "RETURN:",
    ]:
        found = block.find(field, pos)
        assert found >= 0, f"{field} missing or out of order"
        pos = found + len(field)


def test_brief_template_reads_only_memo_sections_and_dependency_contracts() -> None:
    block = _brief_block()
    assert "docs/outline.md" in block
    assert "docs/api/" in block
    assert "max_attempts" in block


def test_optional_brief_lines_are_listed() -> None:
    delegating = section(r"delegating")
    for term in [
        "CHANGE: <slug>",
        "ADOPT:",
        "LEGACY FILES",
        "CALLERS",
        "MODE:",
        "SCOPE:",
        "CATEGORIES:",
    ]:
        assert term in delegating, term


def test_brief_is_the_boundary_and_reference_folder_is_never_listed() -> None:
    has_all(
        section(r"delegating"),
        "the brief is the boundary",
        "reviewer checks for leaks",
        "reference",
        "test-writer",
        "code-writer",
        "bull blocks",
    )


def test_units_and_context_partial_reports() -> None:
    has_all(
        section(r"delegating"),
        "max_files_per_unit",
        "status: partial",
        "done",
        "remaining",
        "no attempt used",
        "blocked",
        "question:",
        "ask",
        "why",
        "options",
        "recommend",
    )


# --- asking the human --------------------------------------------------------------------


def test_asking_the_human_lists_the_six_parts_in_order() -> None:
    in_order(
        section(r"asking the human"),
        "where we are",
        "what happened",
        "why it needs you",
        "options",
        "recommendation",
        "what happens next",
    )


def test_asking_the_human_says_what_to_quote_and_which_rule() -> None:
    has_all(
        section(r"asking the human"),
        "file:line",
        "one line per attempt",
        "rule",
        "two to four",
        "cost",
    )


def test_asking_the_human_rules_on_wording_and_approvals() -> None:
    has_all(
        section(r"asking the human"),
        "plain words",
        "first time",
        "one decision per question",
        "number",
        "multiple-choice",
        "approvals",
        "what changed",
        "decisions log",
    )


# --- stage 5 loop ------------------------------------------------------------------------


def test_stage_5_loop_runs_its_steps_in_the_documented_order() -> None:
    in_order(
        section(r"stage 5 loop"),
        "git switch -c",
        "bull status module",
        "in_progress",
        "test-writer",
        "bull status unit <m> <n> tests",
        "code-writer",
        "bull gates <m> --fast",
        "bull status attempt",
        "bull status unit <m> <n> code",
        "reviewer",
        "bull status unit <m> <n> done",
        "bull status refscan",
        "--coverage-report",
        "git merge --no-ff",
        "--after-merge",
        "bull api",
        "--write",
        "git tag",
        "bull status module <m> done",
        "bull gates --all",
    )


def test_stage_5_loop_names_branches_and_tags_from_status_ref() -> None:
    has_all(
        section(r"stage 5 loop"),
        "bull status ref",
        "base_branch",
        "feature/<slug>/main",
        "adopt/main",
        "bull status ref tag done/<m>",
    )


def test_stage_5_loop_commit_messages_for_tests_and_unit() -> None:
    has_all(
        section(r"stage 5 loop"),
        "test(<m>): unit <n> tests",
        "feat(<m>): unit <n>",
    )


def test_stage_5_loop_handles_partial_failed_gates_and_review_modes() -> None:
    has_all(
        section(r"stage 5 loop"),
        "partial",
        "remaining",
        "cannot edit tests",
        "bull gates --failed",
        "golden rule 5",
        "review_mode",
        "combined",
        "split",
        "scope:",
        "blocker",
    )


def test_reference_test_scan_follows_the_reviewed_units() -> None:
    text = section(r"stage 5 loop")
    has_all(
        text,
        "reference tests:",
        "bull status next",
        "legacy-test-scanner",
        "mode: reference",
        "covered",
        "missed",
        "contradicts",
        "not-in-spec",
        "from the spec",
        "never the old test",
        "decisions log",
        "--covered",
        "--missed",
        "--contradicts",
        "--not-in-spec",
        "merge guard",
    )


def test_coverage_triage_classifications() -> None:
    has_all(
        section(r"stage 5 loop"),
        "coverage triage",
        "coverage-analyst",
        "missed",
        "exempt",
        "coverage-exempt",
        "coverage-exempt-file",
        "reviewer",
        "not-in-spec",
        "repeat until clean",
    )


def _triage_step() -> str:
    """Normalized text of the loop's coverage-triage step (up to the full-gates step)."""
    norm = _norm(section(r"stage 5 loop"))
    start = norm.index("coverage triage.")
    end = re.compile(r"bull gates <m>(?! --)").search(norm, start)
    assert end is not None
    return norm[start : end.start()]


def _refscan_step() -> str:
    norm = _norm(section(r"stage 5 loop"))
    start = norm.index("reference-test scan.")
    return norm[start : norm.index("coverage triage.", start)]


def test_triage_names_defensive_as_a_coverage_analyst_class() -> None:
    step = _triage_step()
    has_all(step, "coverage-analyst", "missed", "exempt", "defensive", "not-in-spec")


def test_triage_reads_the_auto_approve_setting_with_config_show() -> None:
    has_all(
        _triage_step(),
        "coverage.auto_approve_defensive",
        "bull config show",
        "true",
    )


def test_triage_adds_defensive_case_to_spec_tests_it_and_logs_it() -> None:
    step = _triage_step()
    has_all(
        step,
        "behavior spec",
        "test-writer",
        "from the spec",
        "decisions log",
        "auto-approved (defensive)",
    )
    in_order(step, "defensive", "behavior spec", "test-writer", "decisions log")


def test_triage_does_not_ask_the_human_for_an_approved_defensive_case() -> None:
    assert re.search(
        r"(without asking|no question|not ask|without a question)", _triage_step()
    )


def _defensive_bullet() -> str:
    """Normalized text of the `defensive` bullet alone (up to the `not-in-spec` bullet)."""
    lines = section(r"stage 5 loop").split("\n")
    bullet = re.compile(r"^\s*[-*]\s+[*_]*`?{}`?")
    start = next(
        i
        for i, ln in enumerate(lines)
        if re.match(bullet.pattern.format("defensive"), ln)
    )
    end = next(
        i
        for i in range(start + 1, len(lines))
        if re.match(bullet.pattern.format("not-in-spec"), lines[i])
    )
    return _norm("\n".join(lines[start:end]))


def test_triage_reviewer_confirms_the_five_rules_for_defensive_cases() -> None:
    has_all(_defensive_bullet(), "reviewer", "five", "rules")


def test_triage_reviewer_confirms_before_spec_test_and_log() -> None:
    bullet = _defensive_bullet()
    in_order(
        bullet, "reviewer", "behavior spec", "test-writer", "auto-approved (defensive)"
    )


def test_triage_sends_rejected_or_setting_off_defensive_cases_to_the_human() -> None:
    bullet = _defensive_bullet()
    has_all(bullet, "false", "goes to the human", "not-in-spec")
    assert re.search(r"(fails|rejects|rejected|does not meet)", bullet)


def test_triage_reviewer_brief_lists_the_defensive_cases_and_scope() -> None:
    bullet = _defensive_bullet()
    has_all(bullet, "brief", "scope:")
    assert re.search(
        r"(lists|listing|names|naming) (the |each )?(defensive )?cases", bullet
    )


def test_triage_a_rejection_uses_no_attempt() -> None:
    assert re.search(
        r"(uses no attempt|no attempt|not an attempt|does not use an attempt)",
        _defensive_bullet(),
    )


def test_triage_not_in_spec_still_asks_the_human() -> None:
    has_all(_triage_step(), "not-in-spec", "ask the human", "remove the code")


def test_defensive_rule_lives_in_triage_not_in_the_reference_scan() -> None:
    scan = _refscan_step()
    assert "defensive" not in scan
    assert "auto_approve_defensive" not in scan
    assert "auto-approved" not in scan


def test_reference_scan_not_in_spec_still_goes_to_the_human() -> None:
    has_all(_refscan_step(), "contradicts", "not-in-spec", "ask the human")


def test_full_gates_run_sits_between_coverage_triage_and_the_merge() -> None:
    norm = _norm(section(r"stage 5 loop"))
    start = norm.index("--coverage-report") + len("--coverage-report")
    end = norm.index("git merge --no-ff")
    assert re.search(r"bull gates <[^>]+>(?!\s*--)", norm[start:end])
    has_all(section(r"stage 5 loop"), "records the pass", "clean tree")


def _full_gates_step() -> str:
    """Normalized text between the end of coverage triage and the merge command."""
    norm = _norm(section(r"stage 5 loop"))
    start = norm.index("repeat until clean")
    return norm[start : norm.index("git merge --no-ff", start)]


def test_merge_guard_needs_a_recorded_pass_and_a_full_one_for_the_trunk() -> None:
    guards = _norm(section(r"safeguards"))
    start = guards.index("merge guard")
    has_all(
        guards[start:],
        "recorded gate pass for the branch's head",
        "a full one",
        "bull gates --all",
        "first-build",
        "bull gates <m>",
        "trunk",
    )


def test_step_5_runs_the_whole_suite_plus_coverage_in_the_first_build() -> None:
    step = _full_gates_step()
    has_all(step, "whole suite", "coverage", "first build")


def test_step_5_runs_only_the_modules_own_tests_during_a_feature() -> None:
    step = _full_gates_step()
    has_all(step, "during a feature", "module's own tests", "coverage")


def test_step_5_adoption_keeps_its_scoped_run_with_journeys() -> None:
    has_all(_full_gates_step(), "adoption", "scoped run", "journeys")


def test_step_5_run_records_the_pass_the_merge_needs() -> None:
    has_all(_full_gates_step(), "records the pass", "merge needs", "clean tree")


def test_merge_is_a_no_ff_merge_of_the_module_branch_into_the_base() -> None:
    has_all(
        section(r"stage 5 loop"),
        "git switch <base> && git merge --no-ff <branch>",
        "bull gates --after-merge <branch>",
    )


def test_snapshot_step_updates_the_memo_contract_line() -> None:
    has_all(
        section(r"stage 5 loop"),
        "bull api <m> --write",
        "contract:",
        "docs/api/<m>.md",
        "commit",
    )


def test_after_the_last_module_the_whole_suite_runs_on_the_base() -> None:
    has_all(
        section(r"stage 5 loop"),
        "after the stage's last module",
        "bull gates --all",
        "owning module",
    )


# --- interfaces --------------------------------------------------------------------------


def test_interfaces_section_explains_interface_files_as_contracts() -> None:
    has_all(
        section(r"interfaces"),
        "## interfaces",
        "interfaces/<file>",
        "provider",
        "consumer",
        "bull api --interface <name> --write",
        "golden rule 5",
    )


def test_interfaces_are_gated_per_side_and_journeys_start_providers() -> None:
    has_all(
        section(r"interfaces"),
        "interface",
        "gate",
        "own stack",
        "before its provider exists",
        "journeys",
        "provider parts",
    )


def test_modules_never_import_another_parts_code() -> None:
    has_all(section(r"interfaces"), "never let a module import", "propose an interface")


# --- feature cycle -----------------------------------------------------------------------


def test_feature_cycle_queues_ideas_in_the_backlog() -> None:
    has_all(
        section(r"feature cycle"),
        "app-accepted",
        "/bull:feature",
        ".bull/backlog.json",
        "docs/features/",
        "one active at a time",
        "feature/<slug>/main",
        "human accepts",
    )


def test_feature_cycle_stage_and_checkpoints_belong_to_the_feature() -> None:
    has_all(
        section(r"feature cycle"),
        "bull status stage",
        "checkpoint",
        "feature/<slug>/",
    )


def test_feature_cycle_memo_marks_the_change() -> None:
    has_all(
        section(r"feature cycle"),
        "changes (<slug>): <files>",
        "contract changes (<slug>)",
        "bull feature plan",
        "new modules",
        "reopens",
    )


def test_feature_cycle_reopened_units_run_the_loop_with_change_brief() -> None:
    has_all(
        section(r"feature cycle"),
        "stage 5 loop",
        "change: <slug>",
        "agreed scope",
        "test-writer",
        "code-writer",
        "reviewer",
        "unchanged behavior still holds",
    )


def test_feature_cycle_verify_and_abandon() -> None:
    has_all(
        section(r"feature cycle"),
        "verify",
        "journey tests",
        "new and changed journeys",
        "runs all",
        "diff",
        "abandon",
        "untouched",
    )


def test_feature_cycle_module_merges_need_only_the_modules_own_pass() -> None:
    has_all(
        section(r"feature cycle"),
        "module merges inside a feature",
        "module's own pass",
    )


def test_feature_cycle_acceptance_queues_the_branch_instead_of_merging() -> None:
    has_all(
        section(r"feature cycle"),
        "acceptance",
        "merge queue",
        "instead of merging",
    )


def test_feature_cycle_new_feature_can_start_while_branches_wait() -> None:
    has_all(section(r"feature cycle"), "new feature can start", "while", "wait")


def test_feature_cycle_queue_run_merges_each_branch_on_a_queue_branch() -> None:
    has_all(
        section(r"feature cycle"),
        "bull queue run",
        "queue/<date>/<slug>",
        "from the trunk",
        "bull gates --all",
        "fast-forward",
        "feature/<slug>/accepted",
        "bookkeeping files",
    )


def test_feature_cycle_full_suite_runs_in_the_merge_queue_not_at_acceptance() -> None:
    text = section(r"feature cycle")
    has_all(text, "full suite", "in the merge queue", "not at acceptance")
    assert "once, at acceptance" not in _norm(text)


def test_feature_cycle_failed_branch_stays_queued_and_queue_fix_reopens_it() -> None:
    has_all(
        section(r"feature cycle"),
        "failed",
        "conflict",
        "stays queued",
        "bull queue fix <slug>",
        "reopens",
        "verify",
    )


def test_feature_cycle_queue_subcommands_run_on_the_trunk_with_a_clean_tree() -> None:
    has_all(
        section(r"feature cycle"),
        "bull queue move",
        "remove",
        "run",
        "fix",
        "on the trunk",
        "clean tree",
    )


def test_files_table_or_feature_cycle_mentions_the_merge_queue_in_the_files() -> None:
    has_all(_raw(), "bull queue")


def test_never_merge_a_feature_branch_into_the_trunk_by_hand() -> None:
    has_all(
        section(r"^never"),
        "never merge a feature branch into the trunk by hand",
        "bull queue run",
    )


# --- tweaks (feature tweak-flow) ---------------------------------------------------------


def test_stages_table_names_the_tweak_command() -> None:
    table = [ln for ln in section(r"stages").split("\n") if ln.lstrip().startswith("|")]
    assert any("/bull:tweak" in ln for ln in table)


def test_feature_cycle_tweaks_describe_a_round_and_both_ways_to_start() -> None:
    text = section(r"feature cycle")
    has_all(
        text,
        "tweak",
        "round",
        "look",
        "no gates",
        "bull tweak start",
        'bull tweak start "<title>"',
        "stand-alone",
        "inside",
    )


def test_feature_cycle_tweak_accept_reopens_the_touched_files_units() -> None:
    has_all(
        section(r"feature cycle"),
        "bull tweak accept",
        "reopens",
        "units",
        "stage 5 loop",
    )


def test_tweaks_paragraph_names_the_first_build_as_a_way_to_start() -> None:
    text = section(r"feature cycle")
    i = text.lower().find("**tweaks.**")
    assert i >= 0, "no Tweaks paragraph"
    para = text[i : i + 1500]
    has_all(para, "first build", "stage 4", "stage 6", "bull tweak start")


def test_tweaks_paragraph_says_at_verify_each_reopened_module_is_rebuilt_as_fixing_a_finished_module() -> (
    None
):
    text = section(r"feature cycle")
    i = text.lower().find("**tweaks.**")
    assert i >= 0, "no Tweaks paragraph"
    end = text.find("\n\n", i)
    para = text[i : end if end >= 0 else len(text)]
    has_all(para, "verify", "fixing a finished module")


def test_safeguards_name_the_look_file_hook() -> None:
    has_all(
        section(r"safeguards"),
        "look files",
        "tweak",
        "rounds are open",
        "blocked",
        "memo",
        "feature briefs",
    )


def test_never_run_a_gate_between_tweak_rounds() -> None:
    has_all(section(r"^never"), "never run a gate between tweak rounds")


def test_never_tweak_logic() -> None:
    has_all(section(r"^never"), "never tweak logic")


# --- adopting ----------------------------------------------------------------------------


def test_adoption_branch_prefix_and_finish() -> None:
    has_all(
        section(r"adopting"),
        "adopt/main",
        "adopt/",
        "adopted",
        "bull adopt finish",
    )


def test_adoption_stages_and_checkpoints() -> None:
    has_all(
        section(r"adopting"),
        "detect and discuss",
        "survey and memo",
        "baseline",
        "scaffold",
        "adopt modules",
        "legacy check",
        "outline-approved",
        "setup",
        "app-accepted",
    )


def test_adoption_memo_describes_the_app_as_it_is() -> None:
    has_all(
        section(r"adopting"),
        "as it is",
        "legacy files:",
        "legacy tests:",
        "callers to repoint:",
        "## legacy code",
        "app shell:",
        "app shell tests:",
        "legacy folders:",
        "renames:",
    )


def test_adoption_legacy_code_stays_until_replaced_and_gates_scope() -> None:
    has_all(
        section(r"adopting"),
        "legacy code stays",
        "bull gates <m>",
        "journeys",
        "build and pass its tests",
    )


def test_adoption_briefs_carry_adopt_unit_and_legacy_files() -> None:
    has_all(
        section(r"adopting"),
        "adopt: unit",
        "legacy files",
        "code-writer may read them",
        "test-writer never does",
    )


def test_adoption_switch_over_steps_in_order() -> None:
    in_order(
        section(r"adopting"),
        "switch-over",
        "bull status next",
        "legacy-test-scanner",
        "mode: adopt",
        "contradicts",
        "not-in-spec",
        "missed",
        "adopt: legacy cases",
        "bull status unit <m> <n> tests",
        "adopt: switch-over",
        "callers",
        "legacy files",
        "bull gates <m> --fast",
        "bull status unit <m> <n> code",
        "scope: switch-over <m>",
        "bull status unit <m> <n> done",
    )


def test_adoption_features_wait_and_it_is_for_one_part_apps() -> None:
    has_all(
        section(r"adopting"),
        "queued during an adoption",
        "after it finishes",
        "one-part",
    )


# --- handing off and never ---------------------------------------------------------------


def test_handing_off_points_at_resume_in_a_fresh_session() -> None:
    has_all(
        section(r"handing off"),
        "fresh session",
        "/bull:resume",
        "memo",
        "bull status",
        "git log",
    )


def test_handing_off_names_each_boundary() -> None:
    text = section(r"handing off")
    has_all(
        text,
        "boundary",
        "merge",
        "tag",
        "fix",
        "stage",
    )


def test_handing_off_commits_then_runs_restart_handoff() -> None:
    text = section(r"handing off")
    has_all(text, 'bull restart handoff "<what just finished>"')
    in_order(text, "commit", 'bull restart handoff "<what just finished>"')


def test_handing_off_on_restart_ends_the_turn_at_once_with_one_line() -> None:
    text = section(r"handing off")
    has_all(text, "restart", "end the turn", "at once", "one line", "what finished")
    in_order(text, "restart", "end the turn", "one line")


def test_handing_off_on_stop_tells_the_human_the_printed_line_and_stops() -> None:
    text = section(r"handing off")
    has_all(text, "stop", "tell the human", "prints")
    in_order(text, "stop", "tell the human", "prints")


def test_handing_off_keeps_the_fresh_session_message() -> None:
    has_all(
        section(r"handing off"),
        "good point to start a fresh session; run /bull:resume there.",
    )


def test_handing_off_also_runs_when_context_is_getting_long() -> None:
    has_all(
        section(r"handing off"),
        "context is getting long",
        "step boundary",
        "bull restart handoff",
    )


@pytest.mark.parametrize(
    "terms",
    [
        ("extra usage", "api key", "pay-as-you-go"),
        ("delete branches", "reset", "force-push"),
        ("start a feature", "app-accepted", "adoption"),
        ("improvise gates", "bull stacks"),
        ("edit tests to make code pass", "code to make tests pass"),
        ("mark anything", "passed its gates"),
        ("hand-edit", ".bull/status.json", ".bull/backlog.json"),
    ],
)
def test_never_section_lists_the_prohibition(terms: tuple[str, ...]) -> None:
    has_all(section(r"^never"), *terms)


# --- asking state (feature gui) ----------------------------------------------------------


def test_asking_the_human_runs_status_asking_before_asking() -> None:
    text = section(r"asking the human")
    has_all(text, 'bull status asking "<')
    assert re.search(r"before\s+(you\s+)?ask", _norm(text))


def test_asking_state_covers_questions_approvals_blocked_units_and_pauses() -> None:
    has_all(
        section(r"asking the human"),
        "bull status asking",
        "question",
        "approval",
        "blocked",
        "pause",
        "decision",
    )


def test_asking_state_is_cleared_by_the_reply_hook_by_itself() -> None:
    norm = _norm(section(r"asking the human"))
    has_all(norm, "hook")
    assert re.search(r"(clears? it|clears? itself|cleared)", norm)
    assert re.search(r"(nothing to clear|no need to clear|not clear it)", norm)


def test_status_wait_for_contract_approvals_is_still_run() -> None:
    has_all(numbered_items(section(r"golden rules"))[5], "bull status wait")


# --- fixing a finished module (feature reopen-finished-units) ------------------------------


def test_fixing_a_finished_module_section_exists() -> None:
    assert section(r"fixing a finished module")


def test_fixing_says_problems_go_back_through_the_owning_unit_like_a_failed_attempt() -> (
    None
):
    has_all(
        section(r"fixing a finished module"),
        "owning unit",
        "failed attempt",
    )


def test_fixing_says_the_stage_never_moves() -> None:
    norm = _norm(section(r"fixing a finished module"))
    assert re.search(r"stage (never|does not|doesn't) (moves?|change)", norm)


def test_fixing_says_a_spec_change_is_decided_by_the_human_and_logged_first() -> None:
    text = section(r"fixing a finished module")
    has_all(text, "human", "decisions log")
    in_order(text, "decisions log", "bull status reopen")


def test_fixing_reopens_with_status_reopen_and_a_reason() -> None:
    has_all(
        section(r"fixing a finished module"), 'bull status reopen <m> <n> "<reason>"'
    )


def test_fixing_uses_the_fix_branch_cut_from_the_base() -> None:
    text = section(r"fixing a finished module")
    has_all(text, "bull status ref fix <m>", "git switch -c", "<base>")
    in_order(text, "bull status reopen", "bull status ref fix", "git switch -c")


def test_fixing_never_uses_the_old_module_branch() -> None:
    norm = _norm(section(r"fixing a finished module"))
    assert re.search(
        r"never (on |use |reuse )?(the )?old module branch", norm
    ) or re.search(r"not (on )?the old module branch", norm)


def test_fixing_runs_the_stage_5_loop_from_test_writer() -> None:
    has_all(section(r"fixing a finished module"), "stage 5 loop", "test-writer")


def test_fixing_names_the_finishing_steps_in_order() -> None:
    in_order(
        section(r"fixing a finished module"),
        "coverage triage",
        "bull gates <m>",
        "merge",
        "bull gates --after-merge",
        "bull api <m> --write",
        "bull status module <m> done",
        "commit",
        "bull status ref tag fixed/<m>/<k>",
    )


def test_fixing_commits_the_reopen_on_the_base_before_cutting_the_fix_branch() -> None:
    text = section(r"fixing a finished module")
    in_order(text, "bull status reopen", "commit", "git switch -c")
    has_all(text, "memo")


def test_fixing_runs_the_units_step_with_no_new_module_branch_or_reference_scan() -> (
    None
):
    text = section(r"fixing a finished module")
    has_all(text, "units step", "no new module branch", "no reference-test scan")


def test_fixing_writes_the_api_snapshot_when_a_contract_changed() -> None:
    text = section(r"fixing a finished module")
    has_all(text, "bull api <m> --write", "contract")


def test_fixing_says_done_tag_stays_and_next_names_each_step() -> None:
    text = section(r"fixing a finished module")
    has_all(text, "done/<m>", "bull status next")


def test_fixing_allowed_only_while_a_stage_runs_after_acceptance_is_a_feature() -> None:
    text = section(r"fixing a finished module")
    has_all(text, "acceptance", "feature")
    assert re.search(r"while a stage", _norm(text))


def test_stage_5_step_9_mentions_the_fixed_tag() -> None:
    has_all(numbered_items(section(r"stage 5 loop"))[9], "fixed/<m>/<k>")


def test_files_and_tags_text_mentions_the_fix_tag() -> None:
    assert "fixed/<m>/<k>" in _norm(_raw().split("## Stage 5 loop")[0])


def test_fixing_says_the_fixed_tag_must_exist_before_the_module_is_reopened_again() -> (
    None
):
    text = section(r"fixing a finished module")
    has_all(
        text,
        "fixed tag must exist before that module is reopened again",
        "next fix number comes from the fixed/<m>/<k> tags",
    )


# --- night run (feature night-run) ---------------------------------------------------------


def _night_paragraph() -> str:
    text = section(r"feature cycle")
    m = re.search(r"\*\*Night run\.?\*\*.*?(?:\n\s*\n|\Z)", text, re.DOTALL)
    assert m, "no **Night run** paragraph in the Feature cycle section"
    return m.group(0)


def test_night_run_paragraph_follows_the_merge_queue_text() -> None:
    text = _norm(section(r"feature cycle"))
    in_order(text, "the merge queue.", "bull queue fix <slug>", "night run")


def test_night_run_says_queue_schedule_opts_in_or_out_with_night_settings() -> None:
    has_all(
        _night_paragraph(),
        "bull queue schedule on|off",
        "night run",
        "night.*",
    )


def test_night_run_says_it_tests_and_merges_the_queue_in_its_own_worktree() -> None:
    has_all(_night_paragraph(), "worktree", "merges")


def test_night_run_says_failed_branches_are_fixed_through_bull_night() -> None:
    has_all(_night_paragraph(), "failed", "/bull:night")


def test_night_run_says_it_leaves_a_report_the_session_start_shows() -> None:
    has_all(_night_paragraph(), "report", "session start")


def test_night_run_tells_the_human_about_an_unseen_night_line_first() -> None:
    text = _night_paragraph()
    has_all(text, "unseen", "before anything else")
    in_order(text, "unseen", "tell the human", "before anything else")


def test_night_run_takes_questions_to_the_human_as_asking_the_human_says() -> None:
    has_all(_night_paragraph(), "questions", "**asking the human**")


def test_night_run_says_to_run_bull_night_seen_once_the_human_has_read_it() -> None:
    has_all(_night_paragraph(), "bull night seen", "read")


def test_night_run_says_queue_run_on_the_trunk_finishes_when_trunk_not_moved() -> None:
    text = _night_paragraph()
    has_all(text, "trunk", "bull queue run")
    in_order(text, "trunk", "wasn't moved", "bull queue run")


@pytest.mark.parametrize("sub", ["budget", "fix", "merge", "ask"])
def test_never_list_forbids_each_night_subcommand_outside_a_night(sub: str) -> None:
    lines = [_norm(x) for x in section(r"^never").split("\n")]
    assert any(
        "never run" in x
        and "bull night" in x
        and re.search(rf"\b{sub}\b", x)
        and "outside a night" in x
        for x in lines
    ), f"no Never line forbids bull night {sub} outside a night"


# --- push after merge (feature push-after-merge) -----------------------------------------


def test_feature_cycle_says_push_is_opt_in_via_push_enabled() -> None:
    text = _norm(section(r"feature cycle"))
    has_all(text, "push.enabled", "off by default", "bull config set push.enabled true")


def test_feature_cycle_says_a_moved_trunk_is_pushed_with_accepted_tags_never_forced() -> (
    None
):
    text = _norm(section(r"feature cycle"))
    has_all(
        text,
        "bull queue run",
        "night run",
        "moved the trunk",
        "feature/<slug>/accepted",
        "remote",
        "never forced",
    )
    in_order(text, "push.enabled", "moved the trunk", "accepted", "never forced")


def test_feature_cycle_says_a_failed_push_is_reported_and_queue_push_retries() -> None:
    text = _norm(section(r"feature cycle"))
    has_all(
        text,
        "failed push is reported",
        "nothing is undone",
        "bull queue push",
        "retries",
    )
    in_order(text, "failed push", "nothing is undone", "bull queue push", "retries")


def test_night_run_says_the_report_says_whether_the_push_went() -> None:
    text = _night_paragraph()
    has_all(text, "report", "push")
