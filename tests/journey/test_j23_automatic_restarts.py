"""Journey 23: automatic session restarts (feature auto-resume-after-usage-pause).

Dana's `tally` app runs in its tmux session (here running ``cat``, so the pane shows what bull
types). Stand-ins for ``launchctl`` and ``claude`` come first on ``PATH`` and record their
arguments. tmux runs on a private socket folder (``TMUX_TMPDIR``), so the developer's own tmux
sessions are never touched. The tmux journeys skip with a reason when tmux isn't installed.
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.journey.conftest import (
    BullRunner,
    bull_executable,
    bull_ok,
    commit_all,
    git,
    new_tally_app,
    tag_checkpoint,
)

NEEDS_TMUX = "tmux is not installed"
RESUME_HINT = "resume by hand with `/bull:resume`"
FRESH_SESSION = "Good point to start a fresh session; run `/bull:resume` there."


def wait_for(
    check: Callable[[], bool], what: str, timeout: float = 30.0, interval: float = 0.1
) -> None:
    """Poll ``check`` until true; fail with ``what`` after ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(interval)
    assert check(), f"timed out after {timeout}s waiting for {what}"


def _executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_text(moment: datetime) -> str:
    """How bull shows a restart time: local ``HH:MM``, with the date when not today."""
    local = moment.astimezone()
    if local.date() == datetime.now().astimezone().date():
        return local.strftime("%H:%M")
    return local.strftime("%Y-%m-%d %H:%M")


class World:
    """Everything the restart journeys need, cleaned up by the fixture."""

    def __init__(
        self,
        bull: BullRunner,
        tmp_path: Path,
        base_env: dict[str, str],
        tmux: str | None,
        socket_dir: str,
    ) -> None:
        self.bull = bull
        self.tmp_path = tmp_path
        self.tmux = tmux
        self.home = Path(base_env["HOME"])
        self.data_home = tmp_path / "xdg-data"
        self.data_home.mkdir()
        self.claude_log = tmp_path / "claude-calls.log"
        self.launchctl_log = tmp_path / "launchctl-calls.log"
        stand_ins = tmp_path / "stand-ins"
        _executable(
            stand_ins / "claude",
            f"""#!/bin/sh
if [ "$1" = "--version" ]; then echo "claude 9.9.9-journey"; exit 0; fi
echo "$*" >> '{self.claude_log}'
exec sleep 600
""",
        )
        _executable(
            stand_ins / "launchctl",
            f"""#!/bin/sh
echo "$*" >> '{self.launchctl_log}'
exit 0
""",
        )
        path_dirs = [str(stand_ins), *base_env["PATH"].split(os.pathsep)]
        if tmux is not None:
            tools = tmp_path / "tmux-bin"
            tools.mkdir()
            (tools / "tmux").symlink_to(tmux)
            path_dirs.insert(0, str(tools))
        self.env = {
            **base_env,
            "PATH": os.pathsep.join(path_dirs),
            "XDG_DATA_HOME": str(self.data_home),
            "TMUX_TMPDIR": socket_dir,
        }
        self.env.pop("TMUX", None)
        self.env.pop("BULL_NIGHT_RECORD", None)
        self.inside_env: dict[str, str] = dict(self.env)
        self.app = tmp_path / "tally"
        self.root = str(self.app.resolve())
        self.session = ""
        self.procs: list[subprocess.Popen[str]] = []

    # -- bull ----------------------------------------------------------------------------

    def run(
        self,
        *args: str,
        inside: bool = True,
        stdin: str | None = None,
        cwd: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = self.inside_env if inside else self.env
        return self.bull(*args, cwd=cwd or self.app, stdin=stdin, env=env)

    def run_ok(
        self, *args: str, inside: bool = True
    ) -> subprocess.CompletedProcess[str]:
        done = self.run(*args, inside=inside)
        assert done.returncode == 0, (
            f"bull {' '.join(args)}: {done.stdout}{done.stderr}"
        )
        return done

    def hook(self, name: str, payload: dict[str, Any]) -> None:
        body = {"cwd": str(self.app), "session_id": "s1", **payload}
        done = self.run("hook", name, stdin=json.dumps(body))
        assert done.returncode == 0, f"bull hook {name}: {done.stdout}{done.stderr}"

    def stop(self) -> None:
        self.hook(
            "stop",
            {"hook_event_name": "Stop", "last_assistant_message": "Counter is merged."},
        )

    def session_start(self) -> None:
        self.hook(
            "session-start", {"hook_event_name": "SessionStart", "source": "clear"}
        )

    def pending(self) -> dict[str, Any] | None:
        shown = json.loads(self.run_ok("restart", "--json").stdout)["pending"]
        assert shown is None or isinstance(shown, dict)
        return shown

    # -- the app -------------------------------------------------------------------------

    def make_app(self, counter_done: bool = False) -> None:
        """tally at stage 5 with Store done and Counter unit 1 in progress (or done and tagged)."""
        app = new_tally_app(self.bull, self.tmp_path, self.env, stage=5)
        assert app == self.app
        bull_ok(self.bull, "status", "module", "Store", "in_progress", cwd=app)
        for state in ("tests", "code", "done"):
            bull_ok(self.bull, "status", "unit", "Store", "1", state, cwd=app)
        bull_ok(self.bull, "status", "module", "Store", "done", cwd=app)
        git(app, self.env, "switch", "-c", "module/Counter")
        bull_ok(self.bull, "status", "module", "Counter", "in_progress", cwd=app)
        bull_ok(self.bull, "status", "unit", "Counter", "1", "tests", cwd=app)
        if counter_done:
            for state in ("code", "done"):
                bull_ok(self.bull, "status", "unit", "Counter", "1", state, cwd=app)
            commit_all(app, self.env, "feat(Counter): unit 1")
            git(app, self.env, "switch", "main")
            git(
                app,
                self.env,
                "merge",
                "--no-ff",
                "-m",
                "Merge Counter",
                "module/Counter",
            )
            bull_ok(self.bull, "status", "module", "Counter", "done", cwd=app)
            commit_all(app, self.env, "chore: Counter done")
            tag_checkpoint(self.bull, app, self.env, "done/Counter")
        else:
            commit_all(app, self.env, "test(Counter): unit 1 tests")
        apps = json.loads(self.run_ok("apps", "--json", inside=False).stdout)["apps"]
        entry = next(a for a in apps if a["path"] == self.root)
        self.session = str(entry["tmux_session"])

    def mark_relay_running(self) -> Path:
        """relay.pid names a live process (this test), so notices are written to the outbox."""
        notify = self.data_home / "bull" / "notify"
        notify.mkdir(parents=True, exist_ok=True)
        (notify / "relay.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        return notify / "outbox"

    def outbox(self) -> list[dict[str, Any]]:
        folder = self.data_home / "bull" / "notify" / "outbox"
        if not folder.exists():
            return []
        return [json.loads(f.read_text()) for f in sorted(folder.glob("*.json"))]

    # -- usage and the timer -------------------------------------------------------------

    def write_usage(
        self,
        five_hour: float | None = None,
        five_resets: datetime | None = None,
        weekly: float | None = 20.0,
        weekly_resets: datetime | None = None,
    ) -> None:
        sample = {
            "format": 1,
            "time": _utc_text(datetime.now(UTC)),
            "five_hour": five_hour,
            "weekly": weekly,
            "five_hour_resets": _utc_text(five_resets) if five_resets else None,
            "weekly_resets": _utc_text(weekly_resets) if weekly_resets else None,
            "context": None,
        }
        (self.app / ".bull" / "usage.json").write_text(json.dumps(sample))

    def reset_in(self, minutes: float) -> datetime:
        return (datetime.now(UTC) + timedelta(minutes=minutes)).replace(microsecond=0)

    def plist_path(self) -> Path:
        return (
            self.home
            / "Library"
            / "LaunchAgents"
            / f"bull.restart.{self.session}.plist"
        )

    def launchctl_calls(self) -> list[str]:
        if not self.launchctl_log.exists():
            return []
        return self.launchctl_log.read_text().splitlines()

    def claude_calls(self) -> list[str]:
        if not self.claude_log.exists():
            return []
        return self.claude_log.read_text().splitlines()

    def pause_for_usage(self, reset: datetime) -> subprocess.CompletedProcess[str]:
        """Sample at 92% resetting at ``reset``, then ``bull status pause "usage"``."""
        self.write_usage(five_hour=92.0, five_resets=reset)
        commit_all(self.app, self.env, "chore: before the pause")
        return self.run_ok("status", "pause", "usage")

    def assert_job_at(self, fires: datetime) -> None:
        """The plist runs ``<bull> restart run --app <root>`` at ``fires`` (local clock)."""
        plist = plistlib.loads(self.plist_path().read_bytes())
        assert plist["Label"] == f"bull.restart.{self.session}"
        argv = plist["ProgramArguments"]
        assert Path(argv[0]).is_absolute()
        assert Path(argv[0]).name == "bull"
        assert argv[1:] == ["restart", "run", "--app", self.root]
        local = fires.astimezone()
        when = plist["StartCalendarInterval"]
        assert (when["Month"], when["Day"], when["Hour"], when["Minute"]) == (
            local.month,
            local.day,
            local.hour,
            local.minute,
        )

    # -- tmux ----------------------------------------------------------------------------

    def require_tmux(self) -> str:
        if self.tmux is None:
            pytest.skip(NEEDS_TMUX)
        return self.tmux

    def tmux_run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.require_tmux(), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def start_session(self) -> None:
        """Start the app's tmux session running ``cat`` and run later commands inside its pane."""
        started = self.tmux_run(
            "new-session", "-d", "-s", self.session, "-c", str(self.app), "cat"
        )
        assert started.returncode == 0, started.stderr
        shown = self.tmux_run(
            "display-message",
            "-p",
            "-t",
            f"={self.session}:",
            "#{socket_path},#{pid},#{session_id}|#{pane_id}",
        ).stdout.strip()
        triple, pane = shown.split("|")
        socket_path, server_pid, session_id = triple.split(",")
        self.inside_env = {
            **self.env,
            "TMUX": f"{socket_path},{server_pid},{session_id.lstrip('$')}",
            "TMUX_PANE": pane,
        }

    def stop_session(self) -> None:
        self.tmux_run("kill-session", "-t", f"={self.session}")
        self.inside_env = dict(self.env)

    def pane(self) -> str:
        return self.tmux_run("capture-pane", "-p", "-t", f"={self.session}:").stdout

    def is_running(self) -> bool:
        return self.tmux_run("has-session", "-t", f"={self.session}").returncode == 0

    def start_restart_run(self) -> subprocess.Popen[str]:
        """``bull restart run --app <root>`` as launchd would run it (outside the pane)."""
        proc = subprocess.Popen(
            [bull_executable(), "restart", "run", "--app", self.root],
            cwd=self.tmp_path,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.procs.append(proc)
        return proc

    def finish(self, proc: subprocess.Popen[str]) -> tuple[int, str, str]:
        out, err = proc.communicate(timeout=60)
        return proc.returncode, out, err

    def close(self) -> None:
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        if self.tmux is not None:
            subprocess.run(
                [self.tmux, "kill-server"],
                env=self.env,
                capture_output=True,
                check=False,
            )


@pytest.fixture
def world(
    bull: BullRunner, tmp_path: Path, journey_env: dict[str, str]
) -> Iterator[World]:
    # Socket paths are length-limited, so keep the tmux folder short.
    socket_dir = tempfile.mkdtemp(prefix="bj23")
    built = World(bull, tmp_path, journey_env, shutil.which("tmux"), socket_dir)
    try:
        yield built
    finally:
        built.close()
        shutil.rmtree(socket_dir, ignore_errors=True)


@pytest.fixture
def tmux_world(world: World) -> World:
    """A world with tally mid-build and its tmux session running ``cat``."""
    world.require_tmux()
    world.make_app()
    world.start_session()
    return world


# --------------------------------------------------------------------------------------------
# Journey 23
# --------------------------------------------------------------------------------------------


def test_boundary_restart_clears_then_resumes_and_notifies(world: World) -> None:
    world.require_tmux()
    world.make_app(counter_done=True)
    world.start_session()
    world.mark_relay_running()

    handoff = world.run_ok("restart", "handoff", "Counter merged")
    assert "RESTART: Counter merged" in handoff.stdout
    pending = world.pending()
    assert pending is not None
    assert pending["kind"] == "boundary"
    assert pending["reason"] == "Counter merged"

    # The turn ends: the stop hook starts the restart in the background.
    world.stop()
    wait_for(lambda: "/clear" in world.pane(), "/clear in the tmux pane")
    assert "/bull:resume" not in world.pane()

    # The cleared session starts: the restart then types /bull:resume.
    world.session_start()
    wait_for(lambda: "/bull:resume" in world.pane(), "/bull:resume in the tmux pane")
    wait_for(lambda: world.pending() is None, "the pending restart to clear")

    # One `restarted` notice, no `stopped` notice for that turn.
    wait_for(lambda: len(world.outbox()) >= 1, "the restarted notice")
    notices = world.outbox()
    assert [n["kind"] for n in notices] == ["restarted"]
    assert notices[0]["reason"] == "restarted: Counter merged"


def test_usage_restart_types_clear_then_resume_and_removes_the_job(
    tmux_world: World,
) -> None:
    world = tmux_world
    reset = world.reset_in(4)
    fires = reset + timedelta(minutes=1)

    paused = world.pause_for_usage(reset)
    assert f"restarts by itself at {_local_text(fires)}" in paused.stdout
    assert world.plist_path().exists()
    world.assert_job_at(fires)
    calls = world.launchctl_calls()
    assert len([c for c in calls if c.startswith("bootstrap")]) == 1
    assert calls[-1].startswith("bootstrap gui/")
    assert calls[-1].endswith(str(world.plist_path()))
    pending = world.pending()
    assert pending is not None
    assert pending["kind"] == "usage"

    # The session sits idle at its prompt, then launchd fires after the reset.
    world.stop()
    world.write_usage(five_hour=92.0, five_resets=world.reset_in(-2))
    proc = world.start_restart_run()
    wait_for(lambda: "/clear" in world.pane(), "/clear in the tmux pane")
    assert "/bull:resume" not in world.pane()
    world.session_start()
    wait_for(lambda: "/bull:resume" in world.pane(), "/bull:resume in the tmux pane")
    code, out, err = world.finish(proc)
    assert code == 0, out + err
    assert out.startswith("restarted tally")

    assert not world.plist_path().exists()
    assert any(c.startswith("bootout") for c in world.launchctl_calls())
    assert world.pending() is None


def test_usage_restart_starts_the_stopped_session_detached_with_resume(
    world: World,
) -> None:
    world.require_tmux()
    world.make_app()
    world.start_session()
    world.pause_for_usage(world.reset_in(4))
    assert world.plist_path().exists()

    world.stop_session()
    wait_for(lambda: not world.is_running(), "the tmux session to stop")
    assert world.claude_calls() == []

    world.write_usage(five_hour=92.0, five_resets=world.reset_in(-2))
    done = world.run(
        "restart", "run", "--app", world.root, inside=False, cwd=world.tmp_path
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.startswith("restarted tally")

    wait_for(lambda: len(world.claude_calls()) == 1, "the stand-in claude to start")
    assert "/bull:resume" in world.claude_calls()[0]
    assert world.is_running()
    apps = json.loads(world.run_ok("apps", "--json", inside=False).stdout)["apps"]
    entry = next(a for a in apps if a["path"] == world.root)
    assert entry["running"] is True
    assert not world.plist_path().exists()
    assert world.pending() is None


def test_resume_before_the_reset_removes_the_job_and_a_later_restart_does_nothing(
    tmux_world: World,
) -> None:
    world = tmux_world
    world.pause_for_usage(world.reset_in(4))
    assert world.plist_path().exists()
    assert world.pending() is not None

    world.run_ok("status", "resume")
    assert not world.plist_path().exists()
    assert any(c.startswith("bootout") for c in world.launchctl_calls())
    assert world.pending() is None

    later = world.run(
        "restart", "run", "--app", world.root, inside=False, cwd=world.tmp_path
    )
    assert later.returncode == 0, later.stdout + later.stderr
    assert "nothing to restart" in later.stdout
    assert "/clear" not in world.pane()
    assert "/bull:resume" not in world.pane()


def test_usage_restart_still_over_a_limit_reschedules_itself(
    tmux_world: World,
) -> None:
    world = tmux_world
    world.pause_for_usage(world.reset_in(4))
    world.stop()

    # The 5-hour window has reset, but the weekly limit is over too, resetting at W.
    weekly_reset = world.reset_in(120)
    world.write_usage(
        five_hour=92.0,
        five_resets=world.reset_in(-2),
        weekly=99.0,
        weekly_resets=weekly_reset,
    )
    fires = weekly_reset + timedelta(minutes=1)
    done = world.run(
        "restart", "run", "--app", world.root, inside=False, cwd=world.tmp_path
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"still over a limit: restarts at {_local_text(fires)}" in done.stdout

    assert "/clear" not in world.pane()
    assert "/bull:resume" not in world.pane()
    assert world.plist_path().exists()
    world.assert_job_at(fires)
    pending = world.pending()
    assert pending is not None
    assert pending["kind"] == "usage"


def test_handoff_with_auto_restart_off_stops_and_nothing_is_typed(
    tmux_world: World,
) -> None:
    world = tmux_world
    bull_ok(world.bull, "config", "set", "session.auto_restart", "false", cwd=world.app)

    handoff = world.run_ok("restart", "handoff", "Counter merged")
    assert "STOP:" in handoff.stdout
    assert "session.auto_restart" in handoff.stdout
    assert FRESH_SESSION in handoff.stdout
    assert world.pending() is None

    world.stop()
    assert "/clear" not in world.pane()
    assert world.pending() is None


def test_handoff_outside_the_apps_tmux_session_stops_and_nothing_is_typed(
    tmux_world: World,
) -> None:
    world = tmux_world

    handoff = world.run_ok("restart", "handoff", "Counter merged", inside=False)
    assert "STOP:" in handoff.stdout
    assert "bull open --tmux" in handoff.stdout
    assert FRESH_SESSION in handoff.stdout
    assert world.pending() is None

    world.stop()
    assert "/clear" not in world.pane()
    assert world.pending() is None


def test_usage_pause_with_no_reset_time_schedules_nothing(tmux_world: World) -> None:
    world = tmux_world
    world.write_usage(five_hour=92.0, five_resets=None)
    commit_all(world.app, world.env, "chore: before the pause")

    paused = world.run_ok("status", "pause", "usage")
    assert f"no reset time known: {RESUME_HINT}" in paused.stdout
    assert not world.plist_path().exists()
    assert not any(c.startswith("bootstrap") for c in world.launchctl_calls())
    assert world.pending() is None


def test_usage_pause_with_auto_resume_off_schedules_nothing(tmux_world: World) -> None:
    world = tmux_world
    bull_ok(world.bull, "config", "set", "usage.auto_resume", "false", cwd=world.app)
    world.write_usage(five_hour=92.0, five_resets=world.reset_in(4))
    commit_all(world.app, world.env, "chore: before the pause")

    paused = world.run_ok("status", "pause", "usage")
    assert "automatic resume is off" in paused.stdout
    assert not world.plist_path().exists()
    assert not any(c.startswith("bootstrap") for c in world.launchctl_calls())
    assert world.pending() is None


def test_without_tmux_handoff_stops_and_a_usage_pause_schedules_nothing(
    world: World, tmp_path: Path
) -> None:
    world.make_app()
    # A PATH that holds no tmux, whatever the machine has (the stand-ins stay first).
    plain = tmp_path / "no-tmux-bin"
    plain.mkdir()
    for tool in ("sh", "env", "sleep"):
        real = shutil.which(tool, path="/usr/bin:/bin")
        if real:
            (plain / tool).symlink_to(real)
    kept = [
        d
        for d in world.env["PATH"].split(os.pathsep)
        if d not in ("/usr/bin", "/bin") and not d.endswith("tmux-bin")
    ]
    world.env["PATH"] = os.pathsep.join([*kept, str(plain)])
    world.inside_env = dict(world.env)
    assert shutil.which("tmux", path=world.env["PATH"]) is None

    handoff = world.run_ok("restart", "handoff", "Counter merged")
    assert "STOP: tmux is not installed" in handoff.stdout
    assert FRESH_SESSION in handoff.stdout
    assert world.pending() is None

    world.write_usage(five_hour=92.0, five_resets=world.reset_in(4))
    commit_all(world.app, world.env, "chore: before the pause")
    paused = world.run_ok("status", "pause", "usage")
    assert f"tmux is not installed: {RESUME_HINT}" in paused.stdout
    assert not world.plist_path().exists()
    assert not any(c.startswith("bootstrap") for c in world.launchctl_calls())
    assert world.pending() is None
