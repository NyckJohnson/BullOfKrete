"""`bull init` and `bull open`."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO

from bull.Modules.adoption.Contracts import Adoption, DetectionReport
from bull.Modules.appinit.Contracts import (
    AppInit,
    AppKind,
    AppRegistry,
    InitResult,
    Tmux,
)
from bull.Modules.claude_code.Contracts import Provider
from bull.Modules.formats.Contracts import Formats
from bull.Modules.foundation.Contracts import (
    AppLayout,
    BullError,
    Files,
    Layouts,
    Runner,
)
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.settings.Contracts import Settings
from bull.Modules.stackflow.Contracts import StackWorkflow
from bull.Modules.status.Contracts import StatusStore

_TRUNK = "main"
_INIT_COMMIT = "chore: bull init"
_ADOPT_COMMIT = "chore: bull init --adopt stack settings"
_STACK_COMMIT = "chore: bull init --stack provider files"
_CONFIG_TEXT = "format = 1\n"
_EMPTY_BACKLOG: dict[str, object] = {"format": 1, "items": []}
_REGISTRY_WARNING = "warning: could not record this app in the app registry: {reason}\n"
_TMUX_MISSING = "tmux is not installed"
_TMUX_FIX = (
    "install tmux (for example `brew install tmux` or `apt install tmux`), "
    "or run `bull open` without `--tmux`"
)
_TMUX_SEMICOLON = "{arg} ends with `;`, which tmux reads as a command separator"
_TMUX_SEMICOLON_FIX = "drop the trailing `;`, or run `bull open` without `--tmux`"
_TMUX_RUNNING = "{name} is already running"
_TMUX_RUNNING_FIX = (
    "type into the running session, or stop it first (`tmux kill-session -t ={name}`)"
)
_TMUX_START_FAILED = "couldn't start the tmux session {name}: {reason}"
_TMUX_START_FIX = "check that tmux works (`tmux new-session`), then try again"


class LiveAppInit(AppInit):
    """Sets up app folders and stack repos, and builds the `bull open` command line.

    `status` and `settings` build the status store and the settings for a given app.
    `out` receives the adoption detection report. Every successful init and open records the
    root in `registry`; a registry failure only prints a warning on `err`. `tmux` and `env`
    (the process environment, for `TMUX`) serve `bull open --tmux`. `runner` runs the
    `tmux new-session -d` of `start_detached`.
    """

    def __init__(
        self,
        *,
        layouts: Layouts,
        git: Git,
        files: Files,
        formats: Formats,
        status: Callable[[AppLayout], StatusStore],
        adoption: Adoption,
        stackflow: StackWorkflow,
        provider: Provider,
        settings: Callable[[AppLayout], Settings],
        version: str,
        out: TextIO,
        registry: AppRegistry,
        tmux: Tmux,
        env: Mapping[str, str],
        err: TextIO,
        runner: Runner,
    ) -> None:
        self._layouts = layouts
        self._git = git
        self._files = files
        self._formats = formats
        self._status = status
        self._adoption = adoption
        self._stackflow = stackflow
        self._provider = provider
        self._settings = settings
        self._version = version
        self._out = out
        self._registry = registry
        self._tmux = tmux
        self._env = env
        self._err = err
        self._runner = runner

    # --- bull init

    def init(self, path: Path, adopt: bool = False) -> InitResult:
        """Create a new app, relink an existing one, or start adopting an existing project.

        Raises:
            BullError: `path` is inside a bull app (below its root); `path` is not empty and
                not a bull app (without `adopt`); with `adopt`, it is not a git repo root on a
                clean tree, or detection reports a blocking issue (after printing the report).
        """
        result = self._init(path.absolute(), adopt)
        self._record(result.root, self._init_kind(result.root))
        return result

    def _init_kind(self, root: Path) -> AppKind:
        """The registry kind for an initialized root: `stack` for a stack repo, else `app`.

        Relink never reads or validates the state files, so an unreadable status file
        counts as an app rather than failing the init.
        """
        try:
            stack_repo = self._is_stack_repo(self._layouts.at(root))
        except (BullError, ValueError):
            return AppKind.APP
        return AppKind.STACK if stack_repo else AppKind.APP

    def _init(self, root: Path, adopt: bool) -> InitResult:
        found = self._layouts.find(root)
        if found is not None:
            if _same(found.root, root):
                return self._relink(found, root)
            raise BullError(
                f"{root} is inside the bull app at {found.root}",
                f"run `bull init .` in the app root {found.root} to relink it, "
                "or pick a folder outside it",
            )
        if self._is_empty_git_repo(root):
            return self._create(root, git_init=False)
        if _has_content(root):
            if not adopt:
                raise BullError(
                    f"{root} is not empty and not a bull app; to bring an existing app "
                    "under bull use `bull init --adopt`",
                    f"bull init --adopt {root}",
                )
            return self._adopt(root)
        return self._create(root)

    def init_stack(self, path: Path) -> InitResult:
        """`bull init --stack`: create a stack repo, then write and commit the provider's files."""
        root = path.absolute()
        self._stackflow.init(root)
        self._write_provider_files(self._layouts.at(root))
        self._git.commit_all(root, _STACK_COMMIT)
        self._record(root, AppKind.STACK)
        return InitResult(root=root, created=True, relinked=False, adopting=False)

    def _is_empty_git_repo(self, root: Path) -> bool:
        """True when `root` holds only `.git` and that repository has no commits yet."""
        if not root.is_dir() or [p.name for p in root.iterdir()] != [".git"]:
            return False
        return self._git.is_repo(root) and self._git.head(root, "HEAD") is None

    def _create(self, root: Path, *, git_init: bool = True) -> InitResult:
        """Set up a new app; `git_init=False` reuses an existing, commit-less repo."""
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise BullError(
                f"cannot create {root}: {error.strerror}", "pick a writable folder"
            ) from error
        if git_init:
            self._git.init(root, _TRUNK)
        self._write_app(self._layouts.at(root))
        self._git.commit_all(root, _INIT_COMMIT)
        return InitResult(root=root, created=True, relinked=False, adopting=False)

    def _relink(self, app: AppLayout, root: Path) -> InitResult:
        changed = self._merge_gitignore(app)
        changed = self._write_provider_files(app) or changed
        if changed:
            self._git.commit_all(app.root, _INIT_COMMIT)
        return InitResult(root=root, created=False, relinked=True, adopting=False)

    def _adopt(self, root: Path) -> InitResult:
        top = self._git.toplevel(root) if self._git.is_repo(root) else None
        if top is None or not _same(top, root):
            raise BullError(
                f"{root} is not the root of a git repository; adoption needs one",
                "run `bull init --adopt` in the repository's top folder"
                if top is not None
                else "put the project under git first (git init, then commit)",
            )
        if not self._git.is_clean(root):
            raise BullError(
                f"{root} has uncommitted changes; adoption needs a clean tree",
                "commit or stash your changes",
            )
        app = self._layouts.at(root)
        self._write_app(app)
        self._git.commit_all(root, _INIT_COMMIT)
        report = self._adoption.detect(root)
        self._out.write(_render_report(report))
        if report.blocked:
            raise BullError(
                "detection found blocking issues; adoption not started",
                "fix the issues above, then run `bull stack detect --apply` "
                "and `bull adopt start`",
            )
        self._adoption.apply(app, report)
        self._git.commit_all(root, _ADOPT_COMMIT)
        self._adoption.start(app)
        return InitResult(root=root, created=False, relinked=False, adopting=True)

    def _write_app(self, app: AppLayout) -> None:
        """Write a new app's state files, `.gitignore` lines and provider files."""
        self._files.write_atomic(app.config_file, _CONFIG_TEXT)
        self._status(app).create()
        self._files.write_json(app.backlog_file, _EMPTY_BACKLOG)
        self._merge_gitignore(app)
        self._write_provider_files(app)

    def _merge_gitignore(self, app: AppLayout) -> bool:
        """Add the missing machine-local lines to `.gitignore`; True when it changed."""
        path = app.root / ".gitignore"
        text = self._files.read_text(path) or ""
        present = set(text.splitlines())
        missing = [
            line
            for line in self._layouts.machine_local_ignores()
            if line not in present
        ]
        if not missing:
            return False
        if text and not text.endswith("\n"):
            text += "\n"
        self._files.write_atomic(path, text + "".join(f"{line}\n" for line in missing))
        return True

    def _write_provider_files(self, app: AppLayout) -> bool:
        """Write the provider's app files whose content differs; True when any changed."""
        changed = False
        for path, text in self._provider.app_files(app).items():
            if self._files.read_text(path) != text:
                self._files.write_atomic(path, text)
                changed = True
        return changed

    # --- bull open

    def open_argv(
        self, path: Path, extra: Sequence[str], tmux: bool = False
    ) -> list[str]:
        """Render the plugin for the app or stack repo at `path` and return the launch argv.

        With `tmux`, return the tmux argv that attaches to the app's session or starts it.

        Raises:
            BullError: `path` is not in a bull app or stack repo; an app's file formats are
                not current (`formats` errors); with `tmux`, tmux is not installed, or
                an element of the launch argv or the app's root path ends with `;`.
        """
        app, stack_repo = self._open_checks(path)
        if not tmux:
            self._record(app.root, AppKind.STACK if stack_repo else AppKind.APP)
            return self._launch_argv(app, extra)
        launch = self._tmux_checks(app, extra)
        self._record(app.root, AppKind.STACK if stack_repo else AppKind.APP)
        return self._tmux_argv(app, launch)

    def start_detached(self, path: Path, extra: Sequence[str]) -> str:
        """Start the app's tmux session detached around the launch argv; return its name.

        Never attaches or switches, inside tmux or not.

        Raises:
            BullError: the refusals of `open_argv` with `tmux`; the session is already
                running; `tmux new-session` exits non-zero (its stderr trimmed, or its
                stdout when stderr is empty).
        """
        app, _ = self._open_checks(path)
        self._tmux_checks(app, extra)
        name = self._tmux.session_name(app.root)
        if self._tmux.running(name):
            raise BullError(
                _TMUX_RUNNING.format(name=name), _TMUX_RUNNING_FIX.format(name=name)
            )
        launch = self._launch_argv(app, extra)
        argv = ["tmux", "new-session", "-d", "-s", name, "-c", str(app.root), *launch]
        result = self._runner.run(argv, app.root)
        if result.returncode != 0:
            reason = result.stderr.strip() or result.stdout.strip()
            raise BullError(
                _TMUX_START_FAILED.format(name=name, reason=reason), _TMUX_START_FIX
            )
        return name

    def _open_checks(self, path: Path) -> tuple[AppLayout, bool]:
        """Find the app or stack repo at `path` and check an app's formats.

        Returns the layout and whether it is a stack repo.
        """
        root = path.absolute()
        app = self._layouts.find(root)
        if app is None:
            raise BullError(
                f"{root} is not a bull app or stack repo",
                "run `bull init` to make it one",
            )
        stack_repo = self._is_stack_repo(app)
        if not stack_repo:
            self._formats.check(app)
        return app, stack_repo

    def _tmux_checks(self, app: AppLayout, extra: Sequence[str]) -> list[str]:
        """Refuse a missing tmux and a trailing `;`; return the provider's launch argv.

        The launch argv is built without rendering, so these checks run before anything is
        rendered or recorded.
        """
        if not self._tmux.available():
            raise BullError(_TMUX_MISSING, _TMUX_FIX)
        launch = self._provider.launch_argv(app, extra)
        _refuse_trailing_semicolon([*launch, str(app.root)])
        return launch

    def _render(self, app: AppLayout) -> None:
        """Render the app's plugin folder."""
        self._provider.render_plugin(app.plugin_dir, self._settings(app), self._version)

    def _launch_argv(self, app: AppLayout, extra: Sequence[str]) -> list[str]:
        """Render the plugin, then return the provider's launch argv."""
        self._render(app)
        return self._provider.launch_argv(app, extra)

    def _tmux_argv(self, app: AppLayout, launch: list[str]) -> list[str]:
        """Attach to the app's tmux session, or start it around the launch argv.

        A running session keeps the plugin it started with, so attaching renders nothing.
        Inside tmux (`TMUX` set), attaching becomes `switch-client`, and a new session starts
        detached and is switched to in the same tmux command.
        `launch` is the provider's launch argv; the plugin is rendered only when a new
        session starts. Callers check `tmux.available()` and trailing `;` first.
        """
        name = self._tmux.session_name(app.root)
        inside = bool(self._env.get("TMUX"))
        if self._tmux.running(name):
            verb = "switch-client" if inside else "attach-session"
            return ["tmux", verb, "-t", f"={name}"]
        self._render(app)
        session = ["-s", name, "-c", str(app.root), *launch]
        if inside:
            return [
                "tmux",
                "new-session",
                "-d",
                *session,
                ";",
                "switch-client",
                "-t",
                f"={name}",
            ]
        return ["tmux", "new-session", *session]

    def _record(self, root: Path, kind: AppKind) -> None:
        """Record `root` in the app registry; a failure only prints a warning on `err`.

        The live registry reports read and write failures as `BullError` or `OSError`;
        the registry must never fail init or open.
        """
        try:
            self._registry.record(root, kind)
        except (BullError, OSError) as error:
            reason = error.message if isinstance(error, BullError) else str(error)
            self._err.write(
                _REGISTRY_WARNING.format(reason=reason or type(error).__name__)
            )

    def _is_stack_repo(self, app: AppLayout) -> bool:
        data = self._files.read_json(app.status_file)
        return isinstance(data, dict) and data.get("kind") == "stack"


def _refuse_trailing_semicolon(args: Sequence[str]) -> None:
    """Raise `BullError` for the first of `args` ending in `;`.

    tmux splits its own argv into separate commands at an argument ending in `;`, so such an
    argument would silently cut the launch command short.
    """
    for arg in args:
        if arg.endswith(";"):
            raise BullError(_TMUX_SEMICOLON.format(arg=arg), _TMUX_SEMICOLON_FIX)


def _same(a: Path, b: Path) -> bool:
    return a.resolve() == b.resolve()


def _has_content(root: Path) -> bool:
    """True when `root` exists and is not an empty folder (a file counts as content)."""
    if not root.exists():
        return False
    if not root.is_dir():
        return True
    return any(root.iterdir())


def _render_report(report: DetectionReport) -> str:
    lines = [f"stack: {report.stack or 'none'}"]
    if report.detection is not None:
        lines.append(f"detected: {report.detection.summary}")
    for issue in report.issues:
        line = f"{issue.level.name.lower()}: {issue.item}"
        if issue.fix:
            line += f" (fix: {issue.fix})"
        lines.append(line)
    return "".join(f"{line}\n" for line in lines)
