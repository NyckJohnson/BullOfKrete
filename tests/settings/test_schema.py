"""Tests for `bull.Modules.settings.schema` (bull's own settings keys).

Module-internal API under test (defined by these tests):
    BULL_SCHEMA: tuple[Setting, ...]
    find_setting(key: str) -> Setting | None      # also resolves any `models.<agent>`
    parse_value(setting: Setting, raw: str) -> SettingValue   # raises BullError
"""

from __future__ import annotations

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.settings.Contracts import Layer, Setting, SettingType
from bull.Modules.settings.schema import BULL_SCHEMA, find_setting, parse_value

FILE_LAYERS = frozenset({Layer.STACK, Layer.USER, Layer.APP, Layer.PART})
SONNET_AGENTS = (
    "test-writer",
    "reviewer",
    "coverage-analyst",
    "journey-test-writer",
    "surveyor",
    "legacy-test-scanner",
)


def _get(key: str) -> Setting:
    setting = find_setting(key)
    assert setting is not None, key
    return setting


def _file_layers(setting: Setting) -> frozenset[Layer]:
    return setting.layers & FILE_LAYERS


def test_schema_keys_are_unique() -> None:
    keys = [s.key for s in BULL_SCHEMA]
    assert len(keys) == len(set(keys))


def test_schema_entries_have_descriptions() -> None:
    assert all(s.description for s in BULL_SCHEMA)


def test_format_is_not_a_setting() -> None:
    assert find_setting("format") is None
    assert "format" not in [s.key for s in BULL_SCHEMA]


def test_unknown_key_is_not_found() -> None:
    assert find_setting("no_such_key") is None


def test_base_branch_is_a_str_defaulting_to_main_for_user_and_app() -> None:
    s = _get("base_branch")
    assert s.type is SettingType.STR
    assert s.default == "main"
    assert _file_layers(s) == {Layer.USER, Layer.APP}


def test_review_mode_is_a_choice_of_combined_or_split_in_all_layers() -> None:
    s = _get("review_mode")
    assert s.type is SettingType.CHOICE
    assert s.default == "combined"
    assert set(s.choices) == {"combined", "split"}
    assert _file_layers(s) == FILE_LAYERS


@pytest.mark.parametrize(
    ("key", "default"), [("max_attempts", 3), ("max_files_per_unit", 4)]
)
def test_count_settings_are_ints_at_least_one_in_all_layers(
    key: str, default: int
) -> None:
    s = _get(key)
    assert s.type is SettingType.INT
    assert s.default == default
    assert s.minimum == 1
    assert _file_layers(s) == FILE_LAYERS


@pytest.mark.parametrize(
    ("key", "default"), [("usage.pause_5h", 85), ("usage.pause_weekly", 95)]
)
def test_usage_thresholds_are_ints_1_to_100_for_user_and_app(
    key: str, default: int
) -> None:
    s = _get(key)
    assert s.type is SettingType.INT
    assert s.default == default
    assert (s.minimum, s.maximum) == (1, 100)
    assert _file_layers(s) == {Layer.USER, Layer.APP}


def test_coverage_exclude_is_a_list_set_by_stack_app_and_part() -> None:
    s = _get("coverage.exclude")
    assert s.type is SettingType.STR_LIST
    assert s.default is None  # comes from the stack
    assert _file_layers(s) == {Layer.STACK, Layer.APP, Layer.PART}


def test_coverage_exclude_extra_is_an_empty_list_for_app_and_part() -> None:
    s = _get("coverage.exclude_extra")
    assert s.type is SettingType.STR_LIST
    assert s.default == ()
    assert _file_layers(s) == {Layer.APP, Layer.PART}


def test_coverage_auto_approve_defensive_is_a_bool_defaulting_to_true() -> None:
    s = _get("coverage.auto_approve_defensive")
    assert s.type is SettingType.BOOL
    assert s.default is True


def test_coverage_auto_approve_defensive_is_set_by_bull_user_and_app_only() -> None:
    s = _get("coverage.auto_approve_defensive")
    assert s.layers == {Layer.BULL, Layer.USER, Layer.APP}


def test_coverage_auto_approve_defensive_has_its_description() -> None:
    assert _get("coverage.auto_approve_defensive").description == (
        "Coverage triage auto-approves defensive error handling "
        "(logged, listed at acceptance)"
    )


def test_parse_coverage_auto_approve_defensive_accepts_true_and_false() -> None:
    s = _get("coverage.auto_approve_defensive")
    assert parse_value(s, "true") is True
    assert parse_value(s, "false") is False


def test_reference_dir_defaults_to_reference_for_app_only() -> None:
    s = _get("reference_dir")
    assert s.type is SettingType.STR
    assert s.default == "reference"
    assert _file_layers(s) == {Layer.APP}


def test_bookkeeping_paths_default_to_bull_and_docs_for_app_only() -> None:
    s = _get("bookkeeping_paths")
    assert s.type is SettingType.STR_LIST
    assert s.default == (".bull/", "docs/")
    assert _file_layers(s) == {Layer.APP}


def test_stack_is_a_str_without_default_for_app_and_part() -> None:
    s = _get("stack")
    assert s.type is SettingType.STR
    assert s.default is None
    assert _file_layers(s) == {Layer.APP, Layer.PART}


def test_dir_defaults_to_dot_for_part_only() -> None:
    s = _get("dir")
    assert s.type is SettingType.STR
    assert s.default == "."
    assert _file_layers(s) == {Layer.PART}


@pytest.mark.parametrize("agent", SONNET_AGENTS)
def test_sonnet_agents_default_to_sonnet(agent: str) -> None:
    s = _get(f"models.{agent}")
    assert s.type is SettingType.STR
    assert s.default == "sonnet"
    assert _file_layers(s) == {Layer.USER, Layer.APP}


@pytest.mark.parametrize("agent", ["code-writer", "skeleton-builder", "anything-else"])
def test_other_agents_default_to_inherit(agent: str) -> None:
    s = _get(f"models.{agent}")
    assert s.key == f"models.{agent}"
    assert s.type is SettingType.STR
    assert s.default == "inherit"
    assert _file_layers(s) == {Layer.USER, Layer.APP}


def test_bare_models_key_is_not_a_setting() -> None:
    assert find_setting("models.") is None
    assert find_setting("models") is None


# ---- parse_value ----


def test_parse_int_returns_an_int() -> None:
    assert parse_value(_get("max_attempts"), "5") == 5


@pytest.mark.parametrize("raw", ["many", "", "1.5", "0", "-2"])
def test_parse_int_rejects_non_integers_and_below_minimum(raw: str) -> None:
    with pytest.raises(BullError) as err:
        parse_value(_get("max_attempts"), raw)
    assert err.value.message == "max_attempts must be an integer ≥ 1"


def test_parse_int_accepts_the_range_bounds() -> None:
    s = _get("usage.pause_5h")
    assert parse_value(s, "1") == 1
    assert parse_value(s, "100") == 100


@pytest.mark.parametrize("raw", ["0", "101", "abc"])
def test_parse_int_rejects_values_outside_the_range_naming_it(raw: str) -> None:
    with pytest.raises(BullError) as err:
        parse_value(_get("usage.pause_5h"), raw)
    message = err.value.message
    assert "usage.pause_5h" in message
    assert "integer" in message
    assert "1" in message and "100" in message


def test_parse_choice_accepts_a_listed_choice() -> None:
    assert parse_value(_get("review_mode"), "split") == "split"


def test_parse_choice_rejects_others_naming_the_choices() -> None:
    with pytest.raises(BullError) as err:
        parse_value(_get("review_mode"), "both")
    message = err.value.message
    assert "review_mode" in message
    assert "combined" in message and "split" in message


def test_parse_str_returns_the_raw_text() -> None:
    assert parse_value(_get("base_branch"), "develop") == "develop"


def test_parse_list_splits_on_commas_and_strips_spaces() -> None:
    assert parse_value(_get("coverage.exclude"), "*/mocks/*, build/*,x") == (
        "*/mocks/*",
        "build/*",
        "x",
    )


def test_parse_list_single_item() -> None:
    assert parse_value(_get("bookkeeping_paths"), "docs/") == ("docs/",)


def test_parse_list_empty_text_is_the_empty_tuple() -> None:
    assert parse_value(_get("coverage.exclude_extra"), "") == ()


def test_parse_bool_accepts_true_and_false() -> None:
    flag = Setting(key="flag", type=SettingType.BOOL, default=False, description="d")
    assert parse_value(flag, "true") is True
    assert parse_value(flag, "false") is False


@pytest.mark.parametrize("raw", ["yes", "1", "", "TRUE-ish"])
def test_parse_bool_rejects_other_text(raw: str) -> None:
    flag = Setting(key="flag", type=SettingType.BOOL, default=False, description="d")
    with pytest.raises(BullError) as err:
        parse_value(flag, raw)
    assert "flag" in err.value.message
    assert "true" in err.value.message and "false" in err.value.message


def test_parse_works_for_a_stack_declared_setting() -> None:
    s = Setting(key="source_dir", type=SettingType.STR, default="src", description="d")
    assert parse_value(s, "lib") == "lib"


def test_parse_int_with_only_a_maximum_names_the_upper_bound() -> None:
    setting = Setting("n", SettingType.INT, 1, "n", maximum=9)
    with pytest.raises(BullError) as info:
        parse_value(setting, "10")
    assert "must be an integer ≤ 9" in info.value.message


def test_parse_int_without_bounds_says_must_be_an_integer() -> None:
    setting = Setting("n", SettingType.INT, 1, "n")
    with pytest.raises(BullError) as info:
        parse_value(setting, "abc")
    assert info.value.message == "n must be an integer"


def test_night_hour_is_an_int_0_to_23_defaulting_to_1_in_the_user_file_only() -> None:
    s = _get("night.hour")
    assert s.type is SettingType.INT
    assert s.default == 1
    assert (s.minimum, s.maximum) == (0, 23)
    assert _file_layers(s) == {Layer.USER}
    assert s.description == "Hour the night run starts (launchd job, machine-wide)"


def test_night_stop_at_is_an_int_0_to_23_defaulting_to_6_for_user_and_app() -> None:
    s = _get("night.stop_at")
    assert s.type is SettingType.INT
    assert s.default == 6
    assert (s.minimum, s.maximum) == (0, 23)
    assert _file_layers(s) == {Layer.USER, Layer.APP}
    assert s.description == "No new night work starts at or after this hour"


def test_night_max_fixes_is_an_int_from_0_defaulting_to_3_for_user_and_app() -> None:
    s = _get("night.max_fixes")
    assert s.type is SettingType.INT
    assert s.default == 3
    assert s.minimum == 0
    assert s.maximum is None
    assert _file_layers(s) == {Layer.USER, Layer.APP}
    assert s.description == "Failed branches the night session may fix per app"


def test_night_after_merge_is_a_str_without_default_in_the_app_file_only() -> None:
    s = _get("night.after_merge")
    assert s.type is SettingType.STR
    assert s.default is None
    assert _file_layers(s) == {Layer.APP}
    assert s.description == "Command run once after a night moved the trunk"


@pytest.mark.parametrize("key", ["night.hour", "night.stop_at"])
def test_night_hours_accept_the_bounds_0_and_23(key: str) -> None:
    assert parse_value(_get(key), "0") == 0
    assert parse_value(_get(key), "23") == 23


@pytest.mark.parametrize("key", ["night.hour", "night.stop_at"])
@pytest.mark.parametrize("raw", ["-1", "24", "abc"])
def test_night_hours_reject_values_outside_0_to_23(key: str, raw: str) -> None:
    with pytest.raises(BullError) as err:
        parse_value(_get(key), raw)
    assert key in err.value.message
    assert "0" in err.value.message and "23" in err.value.message


def test_night_max_fixes_accepts_zero_and_rejects_negative() -> None:
    s = _get("night.max_fixes")
    assert parse_value(s, "0") == 0
    with pytest.raises(BullError) as err:
        parse_value(s, "-1")
    assert err.value.message == "night.max_fixes must be an integer ≥ 0"


def test_night_after_merge_parses_as_plain_text() -> None:
    s = _get("night.after_merge")
    assert parse_value(s, "uv tool install --reinstall .") == (
        "uv tool install --reinstall ."
    )


def test_push_enabled_is_a_bool_defaulting_to_false_for_user_and_app() -> None:
    s = _get("push.enabled")
    assert s.type is SettingType.BOOL
    assert s.default is False
    assert _file_layers(s) == {Layer.USER, Layer.APP}
    assert s.description == (
        "Push the trunk and its accepted tags after a queue or night run moved it"
    )


def test_push_enabled_parses_true_and_false() -> None:
    s = _get("push.enabled")
    assert parse_value(s, "true") is True
    assert parse_value(s, "false") is False


def test_push_enabled_rejects_other_text() -> None:
    with pytest.raises(BullError):
        parse_value(_get("push.enabled"), "maybe")


@pytest.mark.parametrize(
    ("key", "description"),
    [
        (
            "usage.auto_resume",
            "Restart the session by itself after a usage pause",
        ),
        (
            "session.auto_restart",
            "Restart the session at each boundary the orchestrator hands off at",
        ),
    ],
)
def test_auto_restart_flags_are_bools_defaulting_to_true_for_user_and_app(
    key: str, description: str
) -> None:
    s = _get(key)
    assert s.type is SettingType.BOOL
    assert s.default is True
    assert _file_layers(s) == {Layer.USER, Layer.APP}
    assert s.description == description


@pytest.mark.parametrize("key", ["usage.auto_resume", "session.auto_restart"])
def test_auto_restart_flags_parse_true_and_false_and_reject_other_text(
    key: str,
) -> None:
    s = _get(key)
    assert parse_value(s, "true") is True
    assert parse_value(s, "false") is False
    with pytest.raises(BullError):
        parse_value(s, "maybe")


@pytest.mark.parametrize("key", ["usage.auto_resume", "session.auto_restart"])
@pytest.mark.parametrize("layer", [Layer.STACK, Layer.PART])
def test_auto_restart_flags_are_not_allowed_in_stack_or_part_layers(
    key: str, layer: Layer
) -> None:
    assert layer not in _get(key).layers


def test_usage_resume_delay_minutes_is_an_int_0_to_60_defaulting_to_1() -> None:
    s = _get("usage.resume_delay_minutes")
    assert s.type is SettingType.INT
    assert s.default == 1
    assert (s.minimum, s.maximum) == (0, 60)
    assert _file_layers(s) == {Layer.USER, Layer.APP}
    assert s.description == "Minutes after the usage reset before the restart"


def test_usage_resume_delay_minutes_accepts_the_range_bounds() -> None:
    s = _get("usage.resume_delay_minutes")
    assert parse_value(s, "0") == 0
    assert parse_value(s, "60") == 60


@pytest.mark.parametrize("raw", ["61", "-1", "abc", "", "1.5"])
def test_usage_resume_delay_minutes_rejects_values_outside_the_range(
    raw: str,
) -> None:
    with pytest.raises(BullError) as err:
        parse_value(_get("usage.resume_delay_minutes"), raw)
    message = err.value.message
    assert "usage.resume_delay_minutes" in message
    assert "integer" in message
    assert "0" in message and "60" in message
