"""A shared rig for the night runner's tests (feature night-run).

Real temporary folders hold the apps and the user folders; every other dependency is the module's
mock or a small subclass of it. The queue run (`bull queue run --no-tag --json`) is answered by a
scripted fake runner, which also moves the night branch's head like a real queue run would.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from bull.Modules.foundation.Contracts import (
    AppLayout,
    BullError,
    FileFormatError,
    Files,
    RunResult,
)
from bull.Modules.foundation.mocks import (
    MockClock,
    MockLayouts,
    MockRunner,
    sample_layout,
)
from bull.Modules.gitrepo.Contracts import GitError, Worktree
from bull.Modules.gitrepo.mocks import SAMPLE_SHA, MockGit
from bull.Modules.mergequeue.Contracts import PushResult, TrunkPusher
from bull.Modules.mergequeue.mocks import MockQueueLock, MockTrunkPusher
from bull.Modules.night.Contracts import NightRecord, SessionRun
from bull.Modules.night.mocks import MockHeadlessLauncher, MockNightReports
from bull.Modules.night.record import read_record
from bull.Modules.night.runner import LiveNight
from bull.Modules.settings.Contracts import Layer, Resolved, Setting, Settings
from bull.Modules.stacks.mocks import MockStackOps
from bull.Modules.status.Contracts import (
    Activity,
    SessionState,
    StatusError,
    Track,
)
from bull.Modules.status.mocks import MockSessionStore, MockStatusStore, sample_status
from bull.Modules.usage.mocks import MockUsage

SHA1 = "a1" * 20
SHA2 = "b2" * 20
BULL = ("/opt/bin/bull",)
START = datetime(2026, 12, 8, 3, 0, 0, tzinfo=UTC)


class DiskFiles(Files):
    def read_text(self, path: Path) -> str | None:
        return path.read_text() if path.exists() else None

    def write_atomic(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read_json(self, path: Path) -> object | None:
        if not path.exists():
            return None
        try:
            data: object = json.loads(path.read_text())
            return data
        except json.JSONDecodeError as e:
            raise FileFormatError(f"{path}: invalid JSON: {e.msg}") from e

    def write_json(self, path: Path, data: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def append_line(self, path: Path, line: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(line + "\n")


class RigLayouts(MockLayouts):
    def __init__(self, base: Path) -> None:
        super().__init__(base)
        self.base = base

    def at(self, root: Path) -> AppLayout:
        return sample_layout(root)

    def user_config_dir(self) -> Path:
        return self.base / "config"

    def user_data_dir(self) -> Path:
        return self.base / "data"


class RigSettings(Settings):
    """The night keys and `base_branch`; `error` makes every `get` raise it."""

    def __init__(self, **over: object) -> None:
        self.values: dict[str, object] = {
            "base_branch": "main",
            "night.hour": 1,
            "night.stop_at": 6,
            "night.max_fixes": 3,
            "night.after_merge": "",
        }
        for key, value in over.items():
            self.values[key.replace("__", ".")] = value
        self.error: Exception | None = None
        # keys with no value: `get` raises like the real Settings does for them
        self.unset: set[str] = set()

    def schema(self) -> list[Setting]:
        return []

    def get(
        self, key: str, part: str | None = None
    ) -> int | bool | str | tuple[str, ...]:
        if self.error is not None:
            raise self.error
        if key in self.unset:
            raise BullError(
                f"{key} has no value", f"set it with `bull config set {key} <value>`"
            )
        value = self.values[key]
        assert isinstance(value, (int, bool, str, tuple))
        return value

    def show(self, part: str | None = None) -> list[Resolved]:
        return []

    def set(
        self, key: str, raw: str, layer: Layer = Layer.APP, part: str | None = None
    ) -> Resolved:
        raise NotImplementedError


class RigGit(MockGit):
    """MockGit with a per-folder clean flag."""

    def __init__(self) -> None:
        super().__init__()
        self.clean_paths: dict[Path, bool] = {}
        self.remove_error: GitError | None = None
        self.clean_errors: dict[Path, Exception] = {}
        self.tag_errors: dict[str, GitError] = {}

    def worktree_remove(self, root: Path, path: Path) -> None:
        if self.remove_error is not None:
            self.calls.append(("worktree_remove", (root, path)))
            raise self.remove_error
        super().worktree_remove(root, path)

    def tag(self, root: Path, name: str, ref: str = "HEAD") -> None:
        if name in self.tag_errors:
            self.calls.append(("tag", (root, name, ref)))
            raise self.tag_errors[name]
        super().tag(root, name, ref)

    def is_clean(self, root: Path) -> bool:
        self.calls.append(("is_clean", (root,)))
        if root in self.clean_errors:
            raise self.clean_errors[root]
        return self.clean_paths.get(root, True)

    def dirty_paths(self, root: Path) -> list[str]:
        self.calls.append(("dirty_paths", (root,)))
        return [] if self.clean_paths.get(root, True) else ["changed.txt"]


class RigStore(MockStatusStore):
    """Reading the status of a folder without `.bull/status.json` fails like the real one."""

    def __init__(self, status_file: Path) -> None:
        super().__init__()
        self.status_file = status_file

    def load(self):  # type: ignore[no-untyped-def]
        self.calls.append(("load", ()))
        if not self.status_file.exists():
            raise StatusError(f"{self.status_file} not found: not a bull app")
        return self.status


class EffectLauncher(MockHeadlessLauncher):
    """Snapshots the record the session would find, and applies `effect` to its path."""

    def __init__(self, files: Files) -> None:
        super().__init__()
        self._files = files
        self.effect: Callable[[Path], None] | None = None
        self.snapshots: list[NightRecord] = []
        self.fail_prepare_for: dict[Path, Exception] = {}

    def prepare(self, app: Path, worktree: Path) -> None:
        if app in self.fail_prepare_for:
            raise self.fail_prepare_for[app]
        super().prepare(app, worktree)

    def run(
        self, worktree: Path, command: str, env: Mapping[str, str], timeout: float
    ) -> SessionRun:
        path = Path(env["BULL_NIGHT_RECORD"])
        self.snapshots.append(read_record(self._files, path))
        if self.effect is not None:
            self.effect(path)
        return super().run(worktree, command, env, timeout)


def result(
    slug: str,
    outcome: str,
    sha: str | None = None,
    detail: tuple[str, ...] = (),
) -> dict[str, object]:
    return {
        "slug": slug,
        "outcome": outcome,
        "queue_branch": f"queue/2026-12-08/{slug}",
        "sha": sha,
        "detail": list(detail),
    }


@dataclass
class QueueCall:
    argv: tuple[str, ...]
    cwd: Path
    env: Mapping[str, str]


class RigRunner(MockRunner):
    """Answers the same `bull`'s `queue --json` and `queue run`; anything else is a plain run."""

    def __init__(self, rig: Rig) -> None:
        super().__init__()
        self.rig = rig
        self.queue_script: list[list[dict[str, object]]] = []
        self.queue_calls: list[QueueCall] = []
        self.on_queue_run: Callable[[int], None] | None = None
        self.other: list[tuple[tuple[str, ...], Path]] = []
        self.other_error: Exception | None = None

    def run(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> RunResult:
        args = tuple(argv)
        self.calls.append(("run", (args, cwd, env, timeout)))
        if args[: len(BULL)] == BULL:
            rest = args[len(BULL) :]
            if rest == ("queue", "--json"):
                return self._done(args, json.dumps({"entries": self.rig.entries()}))
            if rest[:2] == ("queue", "run"):
                return self._queue_run(args, cwd, env or {})
        self.other.append((args, cwd))
        if self.other_error is not None:
            raise self.other_error
        if args and args[0] in self.results:
            return self.results[args[0]]
        return RunResult(args, 0, "", "", 0.01)

    def _done(self, args: tuple[str, ...], out: str, code: int = 0) -> RunResult:
        return RunResult(args, code, out, "", 0.01)

    def _queue_run(
        self, args: tuple[str, ...], cwd: Path, env: Mapping[str, str]
    ) -> RunResult:
        n = len(self.queue_calls)
        self.queue_calls.append(QueueCall(args, cwd, dict(env)))
        script = self.queue_script[n] if n < len(self.queue_script) else []
        for item in script:
            sha = item["sha"]
            if item["outcome"] == "merged" and isinstance(sha, str):
                self.rig.git.heads[env["BULL_BASE_BRANCH"]] = sha
        if self.on_queue_run is not None:
            self.on_queue_run(n)
        code = 0 if all(i["outcome"] == "merged" for i in script) else 1
        return self._done(args, json.dumps({"results": script}), code)


class RigPusher(MockTrunkPusher):
    """Notes what had happened in the rig when `push` was called."""

    def __init__(self, rig: Rig) -> None:
        super().__init__()
        self.rig = rig
        self.tags_at_push: list[str] = []
        self.after_merge_runs_at_push: int | None = None

    def push(self, root: Path) -> PushResult:
        self.tags_at_push = [str(c[1]) for c in self.rig.called("tag")]
        self.after_merge_runs_at_push = len(self.rig.runner.other)
        return super().push(root)


class Rig:
    def __init__(self, base: Path, now: datetime = START) -> None:
        self.tmp = base.resolve()
        self.files = DiskFiles()
        self.layouts = RigLayouts(self.tmp)
        self.git = RigGit()
        self.clock = MockClock(now)
        self.runner = RigRunner(self)
        self.usage = MockUsage(now=now)
        self.usages: dict[Path, MockUsage] = {}
        self.stacks = MockStackOps()
        self.lock = MockQueueLock()
        self.launcher = EffectLauncher(self.files)
        self.reports = MockNightReports()
        self.settings: dict[Path, RigSettings] = {}
        self.stores: dict[Path, RigStore] = {}
        self.sessions: dict[Path, MockSessionStore] = {}
        # the status store of each app's night worktree, keyed by `worktree_path(app)`
        self.worktree_stores: dict[Path, MockStatusStore] = {}
        self.items: list[tuple[str, str]] = [("alpha", "accepted")]
        self.apps: list[Path] = []
        self.app = self.make_app("tally")
        self.pusher = RigPusher(self)
        self.pusher_roots: list[Path] = []
        self.night = self._night(None)
        self.git.worktree_list = [Worktree(self.app, SAMPLE_SHA, "main")]
        self.set_queue(self.items)

    def with_pusher(self) -> RigPusher:
        """Rebuild the night so it pushes through `self.pusher` (feature push-after-merge)."""

        def pusher_for(root: Path) -> TrunkPusher:
            self.pusher_roots.append(root)
            return self.pusher

        self.night = self._night(pusher_for)
        return self.pusher

    def _night(self, pusher_for: Callable[[Path], TrunkPusher] | None) -> LiveNight:
        return LiveNight(
            layouts=self.layouts,
            git=self.git,
            files=self.files,
            runner=self.runner,
            clock=self.clock,
            settings_for=lambda p: self.settings[p],
            usage_for=lambda p: self.usages.get(p, self.usage),
            store_for=self._store_for,
            session_for=lambda p: self.sessions[p],
            stacks_for=lambda p: self.stacks,
            lock=self.lock,
            launcher=self.launcher,
            reports=self.reports,
            bull_argv=BULL,
            pusher_for=pusher_for,
        )

    def _store_for(self, path: Path) -> MockStatusStore:
        if path in self.worktree_stores:
            return self.worktree_stores[path]
        return self.stores[path]

    def worktree_store(self, app: Path | None = None) -> MockStatusStore:
        """The status store of the app's night worktree (its own copy of the trunk's status)."""
        return self.worktree_stores[self.worktree_path(app)]

    # building the world

    def make_app(
        self,
        name: str,
        *,
        accepted: bool = True,
        adoption: bool = False,
        bull: bool = True,
        exists: bool = True,
        **settings: object,
    ) -> Path:
        app = self.tmp / "apps" / name
        if exists:
            app.mkdir(parents=True, exist_ok=True)
        if exists and bull:
            self.files.write_atomic(app / ".bull" / "status.json", '{"format": 1}')
        self.settings[app] = RigSettings(**settings)
        store = RigStore(app / ".bull" / "status.json")
        checkpoints: tuple[str, ...] = (
            "outline-approved",
            "setup",
            "skeleton",
            "ui-approved",
        )
        if accepted:
            checkpoints = (*checkpoints, "verified", "app-accepted")
        status = replace(sample_status(), app=Track(6, checkpoints))
        if adoption:
            status = replace(status, adoption=Track(1, ()))
        store.status = status
        self.stores[app] = store
        # the worktree is cut from the trunk, so its status starts like the app's
        wt_store = MockStatusStore()
        wt_store.status = status
        self.worktree_stores[self.worktree_path(app)] = wt_store
        self.sessions[app] = MockSessionStore(SessionState(None, Activity.IDLE, None))
        self.apps.append(app)
        return app

    def set_queue(self, items: list[tuple[str, str]]) -> None:
        """The backlog on the trunk: `(slug, state)` items; accepted ones without a tag queue."""
        self.items = items
        backlog = {
            "format": 1,
            "items": [
                {
                    "slug": slug,
                    "title": slug,
                    "description": "",
                    "state": state,
                    "added": "2026-12-01T09:00:00Z",
                    "brief": f"docs/features/{slug}.md",
                    "base": None,
                    "tweak": False,
                }
                for slug, state in items
            ],
        }
        text = json.dumps(backlog)
        for branch in ("main", "trunk"):
            self.git.files_at[(branch, ".bull/backlog.json")] = text
        for app in self.apps:
            self.files.write_atomic(app / ".bull" / "backlog.json", text)

    def entries(self) -> list[dict[str, object]]:
        queued = [
            slug
            for slug, state in self.items
            if state == "accepted"
            and f"feature/{slug}/accepted" not in self.git.tag_names
        ]
        return [
            {
                "position": i + 1,
                "slug": slug,
                "title": slug,
                "branch": f"feature/{slug}/main",
                "from": None,
            }
            for i, slug in enumerate(queued)
        ]

    def script(self, *runs: list[dict[str, object]]) -> None:
        self.runner.queue_script = list(runs)

    # where things are

    def worktree_path(self, app: Path | None = None) -> Path:
        import hashlib
        import re

        app = app or self.app
        folder = re.sub(r"[^A-Za-z0-9_-]", "-", app.name)
        digest = hashlib.sha256(str(app).encode()).hexdigest()[:6]
        return self.tmp / "data" / "night" / f"{folder}-{digest}"

    def leftover(self, app: Path | None = None, clean: bool = True) -> Path:
        path = self.worktree_path(app)
        path.mkdir(parents=True, exist_ok=True)
        self.git.worktree_list.append(Worktree(path, SAMPLE_SHA, "night/2026-12-07"))
        self.git.clean_paths[path] = clean
        return path

    def record_dir(self, app: Path | None = None) -> Path:
        return (app or self.app) / ".bull" / "run" / "night"

    def on_disk(self, name: str = "2026-12-08", app: Path | None = None) -> NightRecord:
        return read_record(self.files, self.record_dir(app) / f"{name}.json")

    def write_night_list(self, apps: list[Path]) -> None:
        self.files.write_atomic(
            self.tmp / "config" / "night.json",
            json.dumps({"format": 1, "apps": [str(a) for a in apps]}),
        )

    # running

    def run(self, scheduled: bool = False) -> NightRecord:
        records = self.night.run([self.app], scheduled)
        assert len(records) == 1
        return records[0]

    def at(self, hour: int, minute: int = 0) -> None:
        self.clock.time = datetime(2026, 12, 8, hour, minute, 0, tzinfo=UTC)

    def called(self, name: str) -> list[tuple[object, ...]]:
        return [args for (n, args) in self.git.calls if n == name]
