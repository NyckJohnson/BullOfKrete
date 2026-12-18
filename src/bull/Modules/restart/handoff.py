"""Handoffs: `bull restart handoff` and the boundary restart the stop hook starts.

Feature auto-resume-after-usage-pause. `LiveRestarts` (restarter.py) delegates its `handoff`
and `on_stop` behaviors here.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from bull.Modules.foundation.Contracts import Clock, Runner
from bull.Modules.restart.Contracts import (
    Handoff,
    HandoffVerdict,
    PendingRestart,
    RestartKind,
    SessionDriver,
)
from bull.Modules.restart.store import RestartStore
from bull.Modules.settings.Contracts import Settings

_NIGHT_RECORD = "BULL_NIGHT_RECORD"


def in_night_run(env: Mapping[str, str]) -> bool:
    """True inside a night run (the night sets `BULL_NIGHT_RECORD`)."""
    return bool(env.get(_NIGHT_RECORD))


def restart_log(root: Path) -> Path:
    """`<root>/.bull/run/restart.log`, where every `bull restart run` appends its output."""
    return root / ".bull" / "run" / "restart.log"


def record_handoff(
    reason: str,
    root: Path,
    settings: Settings,
    driver: SessionDriver,
    env: Mapping[str, str],
    store: RestartStore,
    clock: Clock,
) -> Handoff:
    """Write a BOUNDARY restart for `reason` and say RESTART, or say STOP and write nothing.

    The refusals are checked in the spec's order; the first that holds is the STOP's reason.
    """
    why = _refusal(root, settings, driver, env)
    if why is not None:
        return Handoff(HandoffVerdict.STOP, why)
    store.write(PendingRestart(RestartKind.BOUNDARY, reason, clock.now(), None))
    return Handoff(HandoffVerdict.RESTART, reason)


def start_boundary_restart(
    root: Path,
    store: RestartStore,
    runner: Runner,
    driver: SessionDriver,
    env: Mapping[str, str],
    bull_script: Path,
) -> bool:
    """The stop hook: start `bull restart run --app <root>` detached for a BOUNDARY restart.

    Returns True when it started one; False with nothing pending, a USAGE restart (its timer
    runs it), inside a night run, or outside the app's tmux session (the restart stays
    pending). The pending restart stays for the run to clear.
    """
    if in_night_run(env):
        return False
    pending = store.read()
    if pending is None or pending.kind is not RestartKind.BOUNDARY:
        return False
    if not driver.inside(root):
        return False
    argv = (str(bull_script), "restart", "run", "--app", str(root))
    runner.spawn(argv, root, None, restart_log(root))
    return True


def _refusal(
    root: Path, settings: Settings, driver: SessionDriver, env: Mapping[str, str]
) -> str | None:
    if settings.get("session.auto_restart") is not True:
        return "automatic restarts are off (`session.auto_restart`)"
    if not driver.available():
        return "tmux is not installed"
    if not driver.inside(root):
        return (
            "this session doesn't run in the app's tmux session "
            "(open it with `bull open --tmux`)"
        )
    if in_night_run(env):
        return "inside a night run"
    return None
