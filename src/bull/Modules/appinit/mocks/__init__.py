"""Mocks of the appinit contract, for tests and previews."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from bull.Modules.appinit.Contracts import (
    AppEntry,
    AppInit,
    AppKind,
    AppRegistry,
    Doctor,
    DoctorReport,
    InitResult,
    Tmux,
)
from bull.Modules.foundation.Contracts import BullError
from bull.Modules.stacks.Contracts import CheckItem


class MockAppInit(AppInit):
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        # The `tmux` argument of each `open_argv` call, in order (feature gui).
        self.tmux_flags: list[bool] = []
        # feature auto-resume-after-usage-pause: set to make `start_detached` raise.
        self.start_error: BullError | None = None

    def init(self, path: Path, adopt: bool = False) -> InitResult:
        self.calls.append(("init", (path, adopt)))
        return InitResult(root=path, created=True, relinked=False, adopting=adopt)

    def open_argv(
        self, path: Path, extra: Sequence[str], tmux: bool = False
    ) -> list[str]:
        self.calls.append(("open_argv", (path, tuple(extra))))
        self.tmux_flags.append(tmux)
        launch = ["claude", "--plugin-dir", str(path / ".bull" / "plugin"), *extra]
        if tmux:
            name = f"bull-{path.name}-3f9a2c"
            return ["tmux", "new-session", "-s", name, "-c", str(path), *launch]
        return launch

    def start_detached(self, path: Path, extra: Sequence[str]) -> str:
        """Records the call; returns the session name (feature auto-resume-after-usage-pause).

        Set `start_error` to make it raise.
        """
        self.calls.append(("start_detached", (path, tuple(extra))))
        if self.start_error is not None:
            raise self.start_error
        return f"bull-{path.name}-3f9a2c"


class MockDoctor(Doctor):
    """uv, git and claude found; one stack's toolchain missing."""

    def __init__(self) -> None:
        self.report = DoctorReport(
            items=(
                CheckItem(True, "python 3.12.4", ""),
                CheckItem(True, "uv 0.13.1", ""),
                CheckItem(True, "git 2.47.0", ""),
                CheckItem(True, "claude 2.1.0", ""),
            ),
            stacks=(
                ("python_cli", (CheckItem(True, "uv", ""),)),
                ("go_cli", (CheckItem(False, "go", "install Go: https://go.dev/dl/"),)),
            ),
            optional=(CheckItem(True, "tmux 3.5a", ""),),
        )
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def run(self) -> DoctorReport:
        self.calls.append(("run", ()))
        return self.report


class MockTmux(Tmux):
    """tmux installed; `bull-<folder>-<hash>` names; `running_names` holds the live sessions."""

    def __init__(self) -> None:
        self.is_available = True
        self.running_names: set[str] = {"bull-tally-3f9a2c"}
        # feature auto-resume-after-usage-pause
        self.current: str | None = "bull-tally-3f9a2c"
        self.sent: list[tuple[str, str]] = []
        self.send_error: BullError | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def available(self) -> bool:
        self.calls.append(("available", ()))
        return self.is_available

    def session_name(self, root: Path) -> str:
        self.calls.append(("session_name", (root,)))
        known = {
            "tally": "3f9a2c",
            "recipes": "a71e04",
            "python_cli_stacks": "0c5d9b",
        }
        return f"bull-{root.name}-{known.get(root.name, '9e8d7c')}"

    def running(self, name: str) -> bool:
        self.calls.append(("running", (name,)))
        return self.is_available and name in self.running_names

    def current_session(self) -> str | None:
        """`current` (feature auto-resume-after-usage-pause); None outside tmux."""
        self.calls.append(("current_session", ()))
        return self.current

    def send_line(self, name: str, text: str) -> None:
        """Records `(name, text)` in `sent` (feature auto-resume-after-usage-pause).

        Set `send_error` to make it raise.
        """
        self.calls.append(("send_line", (name, text)))
        if self.send_error is not None:
            raise self.send_error
        self.sent.append((name, text))


class MockAppRegistry(AppRegistry):
    """Three registered folders (two apps, one stack repo; `recipes` is gone), in memory."""

    def __init__(self, tmux: Tmux | None = None) -> None:
        self.tmux = tmux if tmux is not None else MockTmux()
        self.kinds: dict[Path, AppKind] = {
            Path("/Users/sam/code/tally"): AppKind.APP,
            Path("/Users/sam/code/recipes"): AppKind.APP,
            Path("/Users/sam/code/python_cli_stacks"): AppKind.STACK,
        }
        self.missing: set[Path] = {Path("/Users/sam/code/recipes")}
        # feature night-run: each app's unseen night line.
        self.nights: dict[Path, str] = {
            Path("/Users/sam/code/tally"): (
                "Night 2026-12-08: 2 merged, 1 fixed, 1 waiting"
                " — `.bull/run/night/2026-12-08.md`; `bull night seen` when read"
            ),
        }
        self.error: BullError | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def record(self, root: Path, kind: AppKind) -> bool:
        self.calls.append(("record", (root, kind)))
        if self.error is not None:
            raise self.error
        if self.kinds.get(root) is kind:
            return False
        self.kinds[root] = kind
        return True

    def entries(self) -> list[AppEntry]:
        self.calls.append(("entries", ()))
        if self.error is not None:
            raise self.error
        result = []
        for path, kind in self.kinds.items():
            session = self.tmux.session_name(path)
            result.append(
                AppEntry(
                    name=path.name,
                    path=path,
                    kind=kind,
                    exists=path not in self.missing,
                    tmux_session=session,
                    running=self.tmux.running(session),
                    night=self.nights.get(path),
                )
            )
        return sorted(result, key=lambda e: (e.name, str(e.path)))

    def forget(self, path: Path) -> None:
        self.calls.append(("forget", (path,)))
        if self.error is not None:
            raise self.error
        if path not in self.kinds:
            raise BullError(f"{path} is not registered", "see `bull apps`")
        del self.kinds[path]
