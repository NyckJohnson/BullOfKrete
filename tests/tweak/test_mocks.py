"""Tests for the tweak mocks other modules' tests rely on."""

from __future__ import annotations

from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.foundation.mocks import sample_layout
from bull.Modules.status.Contracts import TweakRound
from bull.Modules.tweak.Contracts import LookFiles, TweakAccepted, TweakInfo, Tweaks
from bull.Modules.tweak.mocks import (
    MockLookFiles,
    MockTweaks,
    sample_accepted,
    sample_info,
)


def test_mocks_satisfy_their_protocols() -> None:
    look: LookFiles = MockLookFiles()
    tweaks: Tweaks = MockTweaks()
    assert isinstance(look.patterns(sample_layout(), "app"), tuple)
    assert isinstance(tweaks.info(), TweakInfo)


def test_sample_info_is_a_standalone_tweak_with_two_rounds() -> None:
    info = sample_info()
    assert info.standalone is True
    assert [r.what for r in info.rounds] == ["bold title", "wider margins"]
    assert info.rounds[0].before == info.start
    assert info.touched


def test_sample_accepted_reopens_a_unit_and_lists_outside_files() -> None:
    done = sample_accepted()
    assert isinstance(done, TweakAccepted)
    assert done.reopened == {"display": (2,)}
    assert done.outside_modules
    assert set(done.outside_modules) <= set(done.touched)


def test_look_files_patterns_return_the_configured_globs_and_record_the_call() -> None:
    look = MockLookFiles()
    app = sample_layout()
    look.globs = ("**/*.css",)
    assert look.patterns(app, "app") == ("**/*.css",)
    assert look.calls == [("patterns", (app, "app"))]


def test_look_files_match_paths_under_source_dir_by_glob() -> None:
    look = MockLookFiles()
    app = sample_layout()
    assert look.is_look_file(app, Path("src/app/Modules/display/Views/board.fx"), "app")
    assert not look.is_look_file(app, Path("src/app/Modules/display/board.py"), "app")
    assert not look.is_look_file(
        app, Path("other/Modules/display/Views/board.fx"), "app"
    )
    assert [c[0] for c in look.calls] == ["is_look_file"] * 3


def test_look_files_error_is_raised_by_every_method() -> None:
    look = MockLookFiles()
    look.error = BullError("unknown part")
    app = sample_layout()
    with pytest.raises(BullError, match="unknown part"):
        look.patterns(app, "x")
    with pytest.raises(BullError, match="unknown part"):
        look.is_look_file(app, Path("a"), "x")


def test_tweaks_start_with_the_sample_info_and_record_calls() -> None:
    tweaks = MockTweaks()
    assert tweaks.info() == sample_info()
    assert tweaks.calls == [("info", ())]


def test_tweaks_can_start_from_a_given_info_or_none() -> None:
    info = TweakInfo("x", "app", False, "s", (), ())
    assert MockTweaks(info).info() == info


def test_start_opens_empty_rounds_and_records_title_and_part() -> None:
    tweaks = MockTweaks()
    info = tweaks.start("Bolder", "web")
    assert info.part == "web"
    assert info.standalone is True
    assert info.rounds == ()
    assert info.touched == ()
    assert tweaks.info() == info
    assert tweaks.calls[0] == ("start", ("Bolder", "web"))


def test_start_without_a_title_is_not_standalone() -> None:
    info = MockTweaks().start()
    assert info.standalone is False
    assert info.part == sample_info().part


def test_round_appends_a_round_with_what() -> None:
    tweaks = MockTweaks()
    info = tweaks.round("bigger")
    assert info.rounds[-1].what == "bigger"
    assert len(info.rounds) == 3
    assert isinstance(info.rounds[-1], TweakRound)
    assert tweaks.calls == [("round", ("bigger",))]


def test_undo_drops_the_last_round() -> None:
    tweaks = MockTweaks()
    info = tweaks.undo()
    assert [r.what for r in info.rounds] == ["bold title"]
    assert tweaks.info() == info


def test_restart_clears_rounds_and_touched() -> None:
    info = MockTweaks().restart()
    assert info.rounds == ()
    assert info.touched == ()
    assert info.slug == sample_info().slug


def test_accept_returns_the_configured_result_and_closes_the_tweak() -> None:
    tweaks = MockTweaks()
    custom = TweakAccepted("z", (), {}, (), 4)
    tweaks.accepted = custom
    assert tweaks.accept() is custom
    assert tweaks.info() is None


def test_discard_returns_the_slug_and_closes_the_tweak() -> None:
    tweaks = MockTweaks()
    assert tweaks.discard() == sample_info().slug
    assert tweaks.info() is None


def test_commands_work_on_the_sample_when_no_tweak_is_open() -> None:
    tweaks = MockTweaks()
    tweaks.current = None
    assert tweaks.round("x").slug == sample_info().slug


@pytest.mark.parametrize(
    "call",
    [
        lambda t: t.start("T"),
        lambda t: t.round("x"),
        lambda t: t.undo(),
        lambda t: t.restart(),
        lambda t: t.accept(),
        lambda t: t.discard(),
        lambda t: t.info(),
    ],
)
def test_injected_error_is_raised_by_every_command(call: object) -> None:
    tweaks = MockTweaks()
    tweaks.error = BullError("no tweak rounds are open", "bull tweak start")
    with pytest.raises(BullError, match="no tweak rounds are open"):
        call(tweaks)  # type: ignore[operator]
    assert len(tweaks.calls) == 1
