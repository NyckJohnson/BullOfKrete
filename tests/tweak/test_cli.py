"""Tests for `bull.Modules.tweak.cli` (`bull tweak ...`, feature tweak-flow).

Shapes (following the features module's `cli.py` convention): `register(commands, tweaks)` with
one zero-argument provider, called only when a command runs; every leaf sets
`run(args, out) -> int`; refusals (`BullError`) are raised, never printed.
"""

from __future__ import annotations

import argparse
import io
import json
from dataclasses import replace
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import BullError
from bull.Modules.status.Contracts import TweakRound
from bull.Modules.tweak.Contracts import Tweaks
from bull.Modules.tweak.mocks import (
    SAMPLE_START,
    MockTweaks,
    sample_accepted,
    sample_info,
)


class Rig:
    def __init__(self, tweaks: MockTweaks) -> None:
        from bull.Modules.tweak.cli import register

        self.tweaks = tweaks
        self.provided = 0
        self.parser = argparse.ArgumentParser(prog="bull")
        commands = self.parser.add_subparsers(dest="command")
        register(commands, self._provide)

    def _provide(self) -> Tweaks:
        self.provided += 1
        return self.tweaks

    def run(self, *argv: str) -> tuple[int, str]:
        args = self.parser.parse_args(["tweak", *argv])
        out = io.StringIO()
        code = args.run(args, out)
        return code, out.getvalue()


@pytest.fixture
def rig() -> Rig:
    return Rig(MockTweaks())


@pytest.fixture
def closed() -> Rig:
    return Rig(MockTweaks(open=False))


def names(tweaks: MockTweaks) -> list[str]:
    return [name for name, _ in tweaks.calls]


# --- registration ------------------------------------------------------------------------


def test_register_does_not_call_the_provider(rig: Rig) -> None:
    for argv in (
        ["start"],
        ["start", "Title", "--part", "app"],
        ["round", "x"],
        ["undo"],
        ["restart"],
        ["accept"],
        ["discard"],
        ["status"],
        ["status", "--json"],
    ):
        rig.parser.parse_args(["tweak", *argv])
    assert rig.provided == 0


def test_tweak_without_a_subcommand_fails(rig: Rig) -> None:
    with pytest.raises(SystemExit) as caught:
        rig.parser.parse_args(["tweak"])
    assert caught.value.code != 0
    assert rig.provided == 0


def test_a_command_calls_the_provider_once(rig: Rig) -> None:
    rig.run("undo")
    assert rig.provided == 1


# --- start -------------------------------------------------------------------------------


def test_start_with_a_title_starts_a_standalone_tweak(closed: Rig) -> None:
    code, text = closed.run("start", "Bolder board")
    assert code == 0
    assert closed.tweaks.calls == [("start", ("Bolder board", None))]
    assert "bolder-board" in text
    assert "feature/bolder-board/main" in text
    assert "app" in text


def test_start_without_a_title_passes_none(closed: Rig) -> None:
    code, _ = closed.run("start")
    assert code == 0
    assert closed.tweaks.calls == [("start", (None, None))]


def test_start_passes_the_part(closed: Rig) -> None:
    _, text = closed.run("start", "Bolder board", "--part", "web")
    assert closed.tweaks.calls == [("start", ("Bolder board", "web"))]
    assert "web" in text


def test_start_refusal_is_raised(rig: Rig) -> None:
    with pytest.raises(BullError, match="already open"):
        rig.run("start")


# --- round, undo, restart ---------------------------------------------------------------


def test_round_passes_the_what_and_prints_the_count_and_touched_files(rig: Rig) -> None:
    code, text = rig.run("round", "bold title")
    assert code == 0
    assert ("round", ("bold title",)) in rig.tweaks.calls
    assert "3" in text
    for path in sample_info().touched:
        assert path in text


def test_undo_prints_the_count_and_touched_files(rig: Rig) -> None:
    code, text = rig.run("undo")
    assert code == 0
    assert names(rig.tweaks) == ["undo"]
    assert "1" in text
    for path in sample_info().touched:
        assert path in text


def test_restart_prints_the_count(rig: Rig) -> None:
    code, text = rig.run("restart")
    assert code == 0
    assert names(rig.tweaks) == ["restart"]
    assert "0" in text


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (("round", "x"), "no tweak rounds are open"),
        (("undo",), "no tweak rounds are open"),
        (("restart",), "no tweak rounds are open"),
        (("accept",), "no tweak rounds are open"),
        (("discard",), "no tweak rounds are open"),
    ],
)
def test_refusals_are_raised_with_the_reason(
    closed: Rig, argv: tuple[str, ...], message: str
) -> None:
    with pytest.raises(BullError) as caught:
        closed.run(*argv)
    assert message in caught.value.message
    assert "bull tweak start" in caught.value.fix


def test_undo_without_a_round_is_refused() -> None:
    rig = Rig(MockTweaks(replace(sample_info(), rounds=())))
    with pytest.raises(BullError, match="no round to undo"):
        rig.run("undo")


def test_a_refusal_from_the_provider_is_raised() -> None:
    tweaks = MockTweaks()
    tweaks.error = BullError("switch to feature/x/main first")
    with pytest.raises(BullError, match="switch to"):
        Rig(tweaks).run("round", "x")


# --- accept ------------------------------------------------------------------------------


def test_accept_prints_the_touched_files_and_the_reopened_units(rig: Rig) -> None:
    code, text = rig.run("accept")
    assert code == 0
    assert names(rig.tweaks) == ["accept"]
    accepted = sample_accepted()
    for path in accepted.touched:
        assert path in text
    assert "display: unit 2" in text
    for path in accepted.outside_modules:
        assert path in text


def test_accept_prints_each_reopened_unit_of_each_module() -> None:
    tweaks = MockTweaks()
    tweaks.accepted = replace(
        sample_accepted(), reopened={"display": (1, 2), "counter": (3,)}
    )
    _, text = Rig(tweaks).run("accept")
    lines = text.splitlines()
    display = next(line for line in lines if "display:" in line)
    assert "1" in display
    assert "2" in display
    assert any("counter: unit 3" in line for line in lines)


def test_accept_with_only_outside_files_reopens_no_units() -> None:
    tweaks = MockTweaks()
    outside = "src/app/Assets/colors.fx"
    tweaks.accepted = replace(
        sample_accepted(), touched=(outside,), reopened={}, outside_modules=(outside,)
    )
    code, text = Rig(tweaks).run("accept")
    assert code == 0
    assert outside in text
    assert "unit" not in text.lower().replace("reopened: none", "")


def test_accept_without_touched_files_is_refused() -> None:
    rig = Rig(MockTweaks(replace(sample_info(), touched=())))
    with pytest.raises(BullError, match="nothing changed since the tweak started"):
        rig.run("accept")


# --- discard -----------------------------------------------------------------------------


def test_discard_prints_the_slug(rig: Rig) -> None:
    code, text = rig.run("discard")
    assert code == 0
    assert names(rig.tweaks) == ["discard"]
    assert "bolder-board" in text


# --- status ------------------------------------------------------------------------------


def test_status_prints_slug_part_short_start_rounds_and_touched(rig: Rig) -> None:
    code, text = rig.run("status")
    assert code == 0
    assert names(rig.tweaks) == ["info"]
    assert "bolder-board" in text
    assert "app" in text
    assert SAMPLE_START[:7] in text
    assert "1. bold title" in text
    assert "2. wider margins" in text
    for path in sample_info().touched:
        assert path in text


def test_status_of_a_tweak_with_no_rounds_and_nothing_touched() -> None:
    tweaks = MockTweaks(replace(sample_info(), rounds=(), touched=()))
    code, text = Rig(tweaks).run("status")
    assert code == 0
    assert "bolder-board" in text
    assert SAMPLE_START[:7] in text
    assert not [line for line in text.splitlines() if line.strip()[:2] == "1."]
    assert "none" in text.lower()
    assert "Views/" not in text


def test_status_prints_the_short_start_not_the_full_one(rig: Rig) -> None:
    _, text = rig.run("status")
    assert SAMPLE_START not in text


def test_status_without_open_rounds(closed: Rig) -> None:
    code, text = closed.run("status")
    assert code == 0
    assert "No tweak rounds are open." in text


def test_status_json_of_open_rounds(rig: Rig) -> None:
    code, text = rig.run("status", "--json")
    assert code == 0
    data: dict[str, Any] = json.loads(text)
    info = sample_info()
    assert data == {
        "open": True,
        "slug": info.slug,
        "part": info.part,
        "standalone": True,
        "start": info.start,
        "rounds": [{"before": r.before, "what": r.what} for r in info.rounds],
        "touched": list(info.touched),
    }


def test_status_json_of_a_tweak_inside_a_feature() -> None:
    tweaks = MockTweaks(replace(sample_info(), standalone=False, rounds=()))
    _, text = Rig(tweaks).run("status", "--json")
    data = json.loads(text)
    assert data["standalone"] is False
    assert data["rounds"] == []


def test_status_json_when_not_open(closed: Rig) -> None:
    code, text = closed.run("status", "--json")
    assert code == 0
    assert json.loads(text) == {
        "open": False,
        "slug": None,
        "part": None,
        "standalone": None,
        "start": None,
        "rounds": None,
        "touched": None,
    }


def test_status_json_rounds_keep_their_order() -> None:
    rounds = (TweakRound("a" * 40, "one"), TweakRound("b" * 40, "two"))
    _, text = Rig(MockTweaks(replace(sample_info(), rounds=rounds))).run(
        "status", "--json"
    )
    assert [r["what"] for r in json.loads(text)["rounds"]] == ["one", "two"]


# --- the first build (slug None) ---------------------------------------------------------


class FirstBuildTweaks(MockTweaks):
    """A mock whose rounds belong to the first build: no slug, not stand-alone."""

    def start(self, title: str | None = None, part: str | None = None) -> Any:
        super().start(title, part)
        self.current = replace(
            self.current,
            slug=None,
            standalone=False,  # type: ignore[type-var]
        )
        return self.current

    def discard(self) -> str | None:
        super().discard()
        return None


def test_start_in_the_first_build_prints_the_first_build_and_the_trunk() -> None:
    first = Rig(FirstBuildTweaks(open=False))
    code, text = first.run("start")
    assert code == 0
    assert "the first build" in text
    assert "bolder-board" not in text
    assert "feature/" not in text
    assert "app" in text
    assert "main" in text or "trunk" in text.lower()


def test_status_json_in_the_first_build_has_a_null_slug() -> None:
    info = replace(sample_info(), slug=None, standalone=False)
    code, text = Rig(MockTweaks(info)).run("status", "--json")
    assert code == 0
    data = json.loads(text)
    assert data["open"] is True
    assert data["slug"] is None
    assert data["standalone"] is False
    assert data["part"] == info.part


def test_status_text_in_the_first_build_prints_the_rounds() -> None:
    info = replace(sample_info(), slug=None, standalone=False)
    code, text = Rig(MockTweaks(info)).run("status")
    assert code == 0
    assert "1. bold title" in text
    assert SAMPLE_START[:7] in text


def test_discard_in_the_first_build_succeeds_without_a_slug() -> None:
    info = replace(sample_info(), slug=None, standalone=False)
    first = Rig(FirstBuildTweaks(info))
    code, _ = first.run("discard")
    assert code == 0
    assert names(first.tweaks) == ["discard"]


def test_accept_in_the_first_build_prints_the_touched_files() -> None:
    tweaks = MockTweaks(replace(sample_info(), slug=None, standalone=False))
    tweaks.accepted = replace(sample_accepted(), slug=None)
    code, text = Rig(tweaks).run("accept")
    assert code == 0
    for path in sample_accepted().touched:
        assert path in text
