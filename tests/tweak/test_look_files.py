"""Tests for `bull.Modules.tweak.look_files` (feature tweak-flow)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from bull.Modules.foundation.Contracts import AppLayout, BullError
from bull.Modules.foundation.mocks import sample_layout
from bull.Modules.parts.Contracts import Part
from bull.Modules.parts.mocks import MockParts, sample_part
from bull.Modules.settings.mocks import MockSettings
from bull.Modules.stacks.mocks import MockStackRegistry, sample_manifest
from bull.Modules.tweak.look_files import LiveLookFiles

GLOB = ("Modules/*/Views/*.fx", "Styles/**/*.css")


def _registry(**globs: tuple[str, ...]) -> MockStackRegistry:
    reg = MockStackRegistry()
    for name, glob in globs.items():
        reg.stacks[name] = replace(
            reg.stacks.get(name, reg.stacks["fixture"]),
            manifest=sample_manifest(name, tweak_glob=glob),
        )
    return reg


def _make(
    tmp_path: Path, glob: tuple[str, ...] = GLOB
) -> tuple[LiveLookFiles, AppLayout]:
    app = sample_layout(tmp_path)
    parts = MockParts()
    parts.parts = [sample_part(tmp_path)]
    return LiveLookFiles(_registry(fixture=glob), parts, MockSettings()), app


def _src(app: AppLayout) -> Path:
    return app.root / "src" / "fx"


def test_patterns_are_the_stacks_tweak_glob(tmp_path: Path) -> None:
    look, app = _make(tmp_path)
    assert look.patterns(app, "app") == GLOB


def test_patterns_empty_for_stack_without_tweak_glob(tmp_path: Path) -> None:
    look, app = _make(tmp_path, glob=())
    assert look.patterns(app, "app") == ()


def test_patterns_unknown_part_names_the_known_parts(tmp_path: Path) -> None:
    look, app = _make(tmp_path)
    with pytest.raises(BullError, match="app"):
        look.patterns(app, "nope")


def test_is_look_file_unknown_part_is_an_error(tmp_path: Path) -> None:
    look, app = _make(tmp_path)
    with pytest.raises(BullError):
        look.is_look_file(app, _src(app) / "Modules/a/Views/b.fx", "nope")


@pytest.mark.parametrize(
    ("rel", "expected"),
    [
        ("Modules/display/Views/board.fx", True),
        ("Modules/display/Views/board.css", False),
        ("Modules/display/Views/sub/board.fx", False),  # `*` stays in one segment
        ("Modules/Views/board.fx", False),  # `*` needs one segment
        ("Modules/display/views/board.fx", False),  # case-sensitive
        ("Modules/display/Views/Board.FX", False),
        ("Styles/main.css", True),  # `**` matches no segments
        ("Styles/a/main.css", True),
        ("Styles/a/b/c/main.css", True),
        ("Styles/a/b/main.fx", False),
        ("Other/main.css", False),
        ("counter.fx", False),
    ],
)
def test_matches_patterns_relative_to_source_dir(
    tmp_path: Path, rel: str, expected: bool
) -> None:
    look, app = _make(tmp_path)
    assert look.is_look_file(app, _src(app) / rel, "app") is expected
    assert look.is_look_file(app, Path("src/fx") / rel, "app") is expected


def test_app_relative_path_is_resolved_against_app_root(tmp_path: Path) -> None:
    look, app = _make(tmp_path)
    assert look.is_look_file(app, Path("src/fx/Styles/a.css"), "app")


def test_double_star_in_the_middle_matches_any_depth(tmp_path: Path) -> None:
    look, app = _make(tmp_path, glob=("Modules/**/Views/*.fx",))
    for rel in ("Modules/Views/a.fx", "Modules/x/Views/a.fx", "Modules/x/y/Views/a.fx"):
        assert look.is_look_file(app, _src(app) / rel, "app"), rel
    assert not look.is_look_file(app, _src(app) / "Modules/x/Other/a.fx", "app")


def test_star_matches_within_a_segment_only(tmp_path: Path) -> None:
    look, app = _make(tmp_path, glob=("Views/b*d.fx",))
    assert look.is_look_file(app, _src(app) / "Views/board.fx", "app")
    assert look.is_look_file(app, _src(app) / "Views/bd.fx", "app")
    assert not look.is_look_file(app, _src(app) / "Views/b/d.fx", "app")


def test_dotdot_is_resolved_before_matching(tmp_path: Path) -> None:
    look, app = _make(tmp_path)
    inside = _src(app) / "Modules/a/Other/../Views/b.fx"
    assert look.is_look_file(app, inside, "app")
    escaping = _src(app) / "Modules/a/Views/../../../../../outside/Styles/x.css"
    assert not look.is_look_file(app, escaping, "app")
    sneaky = Path("src/fx/Modules/a/Views/../../../Modules/b/Views/c.fx")
    assert look.is_look_file(app, sneaky, "app")


def test_dotdot_out_of_source_dir_is_false(tmp_path: Path) -> None:
    look, app = _make(tmp_path)
    assert not look.is_look_file(app, Path("src/fx/../Styles/a.css"), "app")


def test_path_outside_the_app_is_false(tmp_path: Path) -> None:
    look, app = _make(tmp_path)
    assert not look.is_look_file(app, Path("/elsewhere/src/fx/Styles/a.css"), "app")


def test_path_outside_source_dir_is_false_even_if_pattern_fits(
    tmp_path: Path,
) -> None:
    look, app = _make(tmp_path)
    assert not look.is_look_file(app, app.root / "Styles/a.css", "app")
    assert not look.is_look_file(app, app.root / "src/other/Styles/a.css", "app")


def test_no_patterns_means_no_look_files(tmp_path: Path) -> None:
    look, app = _make(tmp_path, glob=())
    assert not look.is_look_file(app, _src(app) / "Styles/a.css", "app")


def _multi(tmp_path: Path) -> tuple[LiveLookFiles, AppLayout]:
    app = sample_layout(tmp_path)
    parts = MockParts()
    web = Part(
        name="web",
        stack="webstack",
        dir="web",
        root=tmp_path / "web",
        source_dir=Path("ui"),
        test_dir=Path("tests"),
    )
    parts.parts = [sample_part(tmp_path, name="core"), web]
    reg = _registry(fixture=("Core/*.fx",), webstack=("pages/*.html",))
    return LiveLookFiles(reg, parts, MockSettings()), app


def test_multi_part_patterns_come_from_each_parts_own_stack(tmp_path: Path) -> None:
    look, app = _multi(tmp_path)
    assert look.patterns(app, "core") == ("Core/*.fx",)
    assert look.patterns(app, "web") == ("pages/*.html",)


def test_multi_part_unknown_part_names_known_parts(tmp_path: Path) -> None:
    look, app = _multi(tmp_path)
    with pytest.raises(BullError) as err:
        look.patterns(app, "nope")
    assert "core" in str(err.value)
    assert "web" in str(err.value)


def test_multi_part_uses_the_parts_own_source_dir_and_patterns(
    tmp_path: Path,
) -> None:
    look, app = _multi(tmp_path)
    page = tmp_path / "web" / "ui" / "pages" / "home.html"
    assert look.is_look_file(app, page, "web")
    assert not look.is_look_file(app, page, "core")
    core = tmp_path / "src" / "fx" / "Core" / "a.fx"
    assert look.is_look_file(app, core, "core")
    assert not look.is_look_file(app, core, "web")
    assert look.is_look_file(app, Path("web/ui/pages/home.html"), "web")
    assert not look.is_look_file(app, tmp_path / "web" / "pages" / "home.html", "web")
