"""Tests for the tweak mocks other modules' tests rely on."""

from __future__ import annotations

from collections.abc import Callable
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


def test_tweaks_can_start_from_a_given_info() -> None:
    info = TweakInfo("x", "app", False, "s", (), ())
    assert MockTweaks(info).info() == info


def test_tweaks_can_be_built_with_no_tweak_open() -> None:
    tweaks = MockTweaks(open=False)
    assert tweaks.info() is None


@pytest.mark.parametrize(
    "call",
    [
        lambda t: t.round("x"),
        lambda t: t.undo(),
        lambda t: t.restart(),
        lambda t: t.accept(),
        lambda t: t.discard(),
    ],
)
def test_commands_refuse_when_no_tweak_is_open(
    call: Callable[[MockTweaks], object],
) -> None:
    tweaks = MockTweaks(open=False)
    with pytest.raises(BullError, match="no tweak rounds are open") as exc:
        call(tweaks)
    assert "bull tweak start" in exc.value.fix


def test_start_refuses_while_rounds_are_open() -> None:
    tweaks = MockTweaks()
    with pytest.raises(
        BullError, match="tweak rounds are already open: accept or discard them first"
    ):
        tweaks.start("T")


def test_undo_refuses_with_no_rounds() -> None:
    tweaks = MockTweaks(TweakInfo("x", "app", True, "s", (), ("a.fx",)))
    with pytest.raises(BullError, match="no round to undo"):
        tweaks.undo()


def test_restart_refuses_with_no_rounds() -> None:
    tweaks = MockTweaks(TweakInfo("x", "app", True, "s", (), ("a.fx",)))
    with pytest.raises(BullError, match="nothing to start over"):
        tweaks.restart()


def test_accept_refuses_when_nothing_was_touched() -> None:
    tweaks = MockTweaks(TweakInfo("x", "app", True, "s", (TweakRound("s", "r"),), ()))
    with pytest.raises(
        BullError,
        match="nothing changed since the tweak started: run `bull tweak discard`",
    ):
        tweaks.accept()


def test_start_opens_empty_rounds_and_records_title_and_part() -> None:
    tweaks = MockTweaks(open=False)
    info = tweaks.start("Bolder", "web")
    assert info.part == "web"
    assert info.standalone is True
    assert info.rounds == ()
    assert info.touched == ()
    assert tweaks.info() == info
    assert tweaks.calls[0] == ("start", ("Bolder", "web"))


def test_start_without_a_title_is_not_standalone() -> None:
    info = MockTweaks(open=False).start()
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


@pytest.mark.parametrize(
    ("glob", "path", "expected"),
    [
        ("Modules/*/Views/*.fx", "src/app/Modules/a/Views/x.fx", True),
        ("Modules/*/Views/*.fx", "src/app/Modules/a/b/Views/x/y.fx", False),
        ("Modules/*/Views/*.fx", "src/app/Modules/a/Views/x/y.fx", False),
        ("Modules/**/*.fx", "src/app/Modules/x.fx", True),
        ("Modules/**/*.fx", "src/app/Modules/a/b/c/x.fx", True),
        ("Modules/**/*.fx", "src/app/Other/x.fx", False),
        ("**/*.css", "src/app/x.css", True),
        ("**/*.css", "src/app/a/b/x.css", True),
        ("*.css", "src/app/a/x.css", False),
        ("Modules/*/Views/*.fx", "src/app/Modules/a/Views/X.FX", False),
    ],
)
def test_is_look_file_matches_segment_by_segment(
    glob: str, path: str, expected: bool
) -> None:
    look = MockLookFiles()
    look.globs = (glob,)
    assert look.is_look_file(sample_layout(), Path(path), "app") is expected


def test_is_look_file_is_false_with_no_patterns() -> None:
    look = MockLookFiles()
    look.globs = ()
    path = Path("src/app/Modules/a/Views/x.fx")
    assert look.is_look_file(sample_layout(), path, "app") is False


def test_is_look_file_is_false_outside_source_dir() -> None:
    look = MockLookFiles()
    look.globs = ("**/*.fx",)
    assert look.is_look_file(sample_layout(), Path("elsewhere/x.fx"), "app") is False


@pytest.mark.parametrize(
    "call",
    [
        lambda t: t.round("x"),
        lambda t: t.undo(),
        lambda t: t.restart(),
        lambda t: t.accept(),
        lambda t: t.discard(),
        lambda t: t.info(),
    ],
)
def test_injected_error_is_raised_by_every_command(
    call: Callable[[MockTweaks], object],
) -> None:
    tweaks = MockTweaks()
    tweaks.error = BullError("boom", "fix it")
    with pytest.raises(BullError, match="boom"):
        call(tweaks)
    assert len(tweaks.calls) == 1


def test_injected_error_is_raised_by_start() -> None:
    tweaks = MockTweaks(open=False)
    tweaks.error = BullError("boom", "fix it")
    with pytest.raises(BullError, match="boom"):
        tweaks.start("T")


def test_is_look_file_gives_the_same_answer_for_absolute_and_relative_paths() -> None:
    look = MockLookFiles()
    app = sample_layout()
    rel = Path("src/app/Modules/a/Views/x.fx")
    assert look.is_look_file(app, rel, "app") is True
    assert look.is_look_file(app, app.root / rel, "app") is True
    other = Path("src/app/Modules/a/x.py")
    assert look.is_look_file(app, app.root / other, "app") is False


def test_is_look_file_resolves_dotdot_against_the_app_root() -> None:
    look = MockLookFiles()
    app = sample_layout()
    assert (
        look.is_look_file(app, Path("src/x/../app/Modules/a/Views/x.fx"), "app") is True
    )
    assert look.is_look_file(app, Path("src/app/Modules/../../x/y.fx"), "app") is False
    assert (
        look.is_look_file(app, Path("../outside/src/app/Modules/a/Views/x.fx"), "app")
        is False
    )


def test_is_look_file_is_false_for_an_absolute_path_outside_the_app() -> None:
    look = MockLookFiles()
    app = sample_layout()
    outside = app.root.parent / "elsewhere" / "src/app/Modules/a/Views/x.fx"
    assert look.is_look_file(app, outside, "app") is False
