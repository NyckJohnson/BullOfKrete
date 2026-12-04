"""Tests for the tweak contract: frozen result models and the two Protocols."""

from __future__ import annotations

import dataclasses
import inspect
from pathlib import Path
from typing import Any

import pytest

from bull.Modules.foundation.Contracts import AppLayout
from bull.Modules.status.Contracts import TweakRound
from bull.Modules.tweak.Contracts import LookFiles, TweakAccepted, TweakInfo, Tweaks


def _info() -> TweakInfo:
    return TweakInfo("s", "app", True, "abc", (TweakRound("abc", "x"),), ("a.fx",))


def _accepted() -> TweakAccepted:
    return TweakAccepted("s", ("a.fx",), {"display": (1,)}, (), 5)


def test_tweak_info_fields_are_in_the_memo_order() -> None:
    names = [f.name for f in dataclasses.fields(TweakInfo)]
    assert names == ["slug", "part", "standalone", "start", "rounds", "touched"]


def test_tweak_accepted_fields_are_in_the_memo_order() -> None:
    names = [f.name for f in dataclasses.fields(TweakAccepted)]
    assert names == ["slug", "touched", "reopened", "outside_modules", "stage"]


def test_tweak_info_holds_its_values() -> None:
    info = _info()
    assert info.slug == "s"
    assert info.part == "app"
    assert info.standalone is True
    assert info.start == "abc"
    assert info.rounds == (TweakRound("abc", "x"),)
    assert info.touched == ("a.fx",)


def test_tweak_accepted_holds_its_values() -> None:
    done = _accepted()
    assert done.slug == "s"
    assert done.touched == ("a.fx",)
    assert done.reopened == {"display": (1,)}
    assert done.outside_modules == ()
    assert done.stage == 5


@pytest.mark.parametrize("instance", [_info(), _accepted()])
def test_result_models_are_frozen(instance: Any) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        instance.slug = "other"


def _public(cls: type) -> set[str]:
    return {
        n
        for n, _ in inspect.getmembers(cls, inspect.isfunction)
        if not n.startswith("_")
    }


def _params(cls: type, name: str) -> list[str]:
    return list(inspect.signature(getattr(cls, name)).parameters)


def test_look_files_declares_exactly_patterns_and_is_look_file() -> None:
    assert _public(LookFiles) == {"patterns", "is_look_file"}
    assert _params(LookFiles, "patterns") == ["self", "app", "part"]
    assert _params(LookFiles, "is_look_file") == ["self", "app", "path", "part"]


def test_tweaks_declares_exactly_the_seven_commands() -> None:
    expected = {"start", "round", "undo", "restart", "accept", "discard", "info"}
    assert _public(Tweaks) == expected


def test_tweaks_signatures_match_the_memo() -> None:
    assert _params(Tweaks, "start") == ["self", "title", "part"]
    sig = inspect.signature(Tweaks.start)
    assert sig.parameters["title"].default is None
    assert sig.parameters["part"].default is None
    assert _params(Tweaks, "round") == ["self", "what"]
    for name in ("undo", "restart", "accept", "discard", "info"):
        assert _params(Tweaks, name) == ["self"]


def test_look_files_annotations_use_the_contract_types() -> None:
    hints = inspect.signature(LookFiles.is_look_file).parameters
    assert hints["app"].annotation in (AppLayout, "AppLayout")
    assert hints["path"].annotation in (Path, "Path")


def test_tweak_info_can_be_built_without_a_slug() -> None:
    info = TweakInfo(None, "app", True, "abc", (), ())
    assert info.slug is None


def test_tweak_accepted_can_be_built_without_a_slug() -> None:
    done = TweakAccepted(None, (), {}, (), 5)
    assert done.slug is None


def _ann(obj: Any) -> str:
    return str(obj).replace("typing.Optional[str]", "str | None")


def test_slug_fields_are_optional_strings() -> None:
    for cls in (TweakInfo, TweakAccepted):
        slug = next(f for f in dataclasses.fields(cls) if f.name == "slug")
        assert _ann(slug.type).replace(" ", "") == "str|None"


def test_discard_returns_an_optional_slug() -> None:
    ret = inspect.signature(Tweaks.discard).return_annotation
    assert _ann(ret).replace(" ", "") == "str|None"
