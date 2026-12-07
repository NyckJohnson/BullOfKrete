"""Tweak rounds: start, round, undo, restart, accept, discard, info (feature tweak-flow).

Every command but `info` checks all of its refusals before it writes anything: the
status, git, the memo and the look files are only touched once nothing can refuse.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from bull.Modules.features.Contracts import Backlog, FeatureCycle, Idea, IdeaReader
from bull.Modules.foundation.Contracts import AppLayout, BullError, Files
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.parts.Contracts import Part, Parts
from bull.Modules.settings.Contracts import Settings
from bull.Modules.status.Contracts import (
    ActiveFeature,
    ModuleStatus,
    Refs,
    Status,
    StatusStore,
    Tweak,
    TweakRound,
)
from bull.Modules.tweak.Contracts import LookFiles, TweakAccepted, TweakInfo, Tweaks
from bull.Modules.tweak.memo_changes import add_changes

_DIRTY = (
    "the working tree has changes: commit the round with `bull tweak round` first",
    'run `bull tweak round "<what>"`, then run the command again',
)


@dataclass(frozen=True)
class _Open:
    """The open rounds and the feature they belong to (None in the first build), once
    the common checks pass."""

    status: Status
    feature: ActiveFeature | None
    tweak: Tweak

    @property
    def slug(self) -> str | None:
        return self.feature.slug if self.feature is not None else None

    @property
    def standalone(self) -> bool:
        return self.feature is not None and self.feature.standalone_tweak

    @property
    def stage(self) -> int:
        """The feature's stage, or in the first build the app's."""
        if self.feature is not None:
            return self.feature.track.stage
        return self.status.app.stage


def _first_build(status: Status) -> bool:
    """No feature active and the app not yet accepted."""
    return status.feature is None and "app-accepted" not in status.app.checkpoints


def _scope(kind: str, slug: str | None) -> str:
    """A commit message prefix: `kind(<slug>)`, or plain `kind` without a slug."""
    return f"{kind}({slug})" if slug is not None else kind


class LiveTweaks(Tweaks):
    """Tweak rounds over the status, git and the look files of a part."""

    def __init__(
        self,
        app: AppLayout,
        git: Git,
        files: Files,
        store: StatusStore,
        refs: Refs,
        backlog: Backlog,
        cycle: FeatureCycle,
        look: LookFiles,
        parts: Parts,
        settings: Settings,
        ideas: IdeaReader,
    ) -> None:
        self.app = app
        self.git = git
        self.files = files
        self.store = store
        self.refs = refs
        self.backlog = backlog
        self.cycle = cycle
        self.look = look
        self.parts = parts
        self.settings = settings
        self.ideas = ideas

    # --- commands ----------------------------------------------------------------------

    def start(self, title: str | None = None, part: str | None = None) -> TweakInfo:
        """Open tweak rounds in the active feature, in the first build (on the trunk),
        or as a new stand-alone tweak."""
        status = self._app_status()
        if status.tweak is not None:
            raise BullError(
                "tweak rounds are already open: accept or discard them first",
                "run `bull tweak accept` or `bull tweak discard`",
            )
        chosen = self._choose_part(part)
        if not self.look.patterns(self.app, chosen.name):
            raise BullError(
                f"the {chosen.stack} stack declares no look files (`tweak_glob`), "
                "so it can't be tweaked",
                "make the change through a feature (`bull feature add`)",
            )
        root = self.app.root
        feature = status.feature
        if feature is not None:
            if title is not None:
                raise BullError(
                    f"a feature is active ({feature.slug}): run `bull tweak start` "
                    "without a title to tweak inside it",
                    "run `bull tweak start` without a title",
                )
            self._require_branch(feature.slug)
            self._require_clean_for_start()
            head = self._head()
            self.store.open_tweak(head, chosen.name)
            slug: str | None = feature.slug
            standalone = feature.standalone_tweak
        elif _first_build(status):
            if title is not None:
                raise BullError(
                    "a stand-alone tweak needs an accepted app",
                    "run `bull tweak start` without a title at the prototype stage (4) "
                    "or verify (6)",
                )
            self._require_trunk()
            self._require_clean_for_start()
            head = self._head()
            self.store.open_tweak(head, chosen.name)
            slug, standalone = None, False
        else:
            if title is None or not title.strip():
                raise BullError(
                    "give a title for a stand-alone tweak",
                    'run `bull tweak start "<Title>"`',
                )
            title = title.strip()
            self._require_trunk()
            self._require_clean_for_start()
            # The slug comes from the features module's rule, over every slug the
            # backlog holds (any state), so a taken name gets its `-2`/`-3` suffix.
            new_slug = self.ideas.slug(title, {i.slug for i in self.backlog.items()})
            if not new_slug:
                raise BullError(
                    "give the tweak a title with letters or digits",
                    'run `bull tweak start "<Title>"` with a title that has letters '
                    "or digits",
                )
            self._require_no_feature_branch(new_slug)
            # Every refusal is checked; now write. The queued item (backlog and brief)
            # is committed first so that `FeatureCycle.start` finds a clean tree.
            # The backlog's own slug wins: the queued item, the feature and the
            # commits all name what `Backlog.add` recorded.
            item = self.backlog.add(Idea(title, "Stand-alone tweak."), False, True)
            slug, standalone = item.slug, True
            self.git.commit_all(root, f"docs: queue feature {item.slug}")
            self.cycle.start(item.slug, None, True)
            # The rounds start at the head on the feature branch, after the start.
            head = self._head()
            self.store.open_tweak(head, chosen.name)
        self.git.commit_all(root, f"{_scope('chore', slug)}: tweak rounds open")
        return TweakInfo(slug, chosen.name, standalone, head, (), ())

    def round(self, what: str) -> TweakInfo:
        """Commit the changed look files as one round named `what`."""
        opened = self._open()
        what = what.strip()
        if not what:
            raise BullError(
                "say what the round changed", 'run `bull tweak round "<what>"`'
            )
        root = self.app.root
        dirty = self.git.dirty_paths(root)
        if not dirty:
            raise BullError(
                "nothing changed since the last round",
                "change a view or style file, then run the round again",
            )
        others = [p for p in dirty if not self._is_look(p, opened.tweak.part)]
        if others:
            raise BullError(
                f"a tweak round holds only view and style files: {', '.join(others)}",
                "commit memo or brief edits first; undo other changes, "
                "or make them in a feature (`bull feature add`)",
            )
        before = self._head()
        rounds = (*opened.tweak.rounds, TweakRound(before, what))
        self.store.set_rounds(rounds)
        self.git.commit_all(root, f"{_scope('tweak', opened.slug)}: {what}")
        return self._info(opened, rounds)

    def undo(self) -> TweakInfo:
        """Put the look files back as before the last round, and drop that round."""
        opened = self._open()
        if not opened.tweak.rounds:
            raise BullError("no round to undo", "run `bull tweak status` to see them")
        self._require_clean()
        last = opened.tweak.rounds[-1]
        self._restore(last.before, opened.tweak.part)
        rounds = opened.tweak.rounds[:-1]
        self.store.set_rounds(rounds)
        self.git.commit_all(
            self.app.root, f"{_scope('tweak', opened.slug)}: undo {last.what}"
        )
        return self._info(opened, rounds)

    def restart(self) -> TweakInfo:
        """Put the look files back as when the rounds opened, and drop every round."""
        opened = self._open()
        if not opened.tweak.rounds:
            raise BullError(
                "nothing to start over", "make a round with `bull tweak round` first"
            )
        self._require_clean()
        self._restore(opened.tweak.start, opened.tweak.part)
        self.store.set_rounds(())
        self.git.commit_all(
            self.app.root, f"{_scope('tweak', opened.slug)}: start over"
        )
        return self._info(opened, ())

    def accept(self) -> TweakAccepted:
        """Reopen the units of the touched look files, record them in the memo (inside
        a feature only), close."""
        opened = self._open()
        self._require_clean()
        touched = self._touched(opened.tweak)
        if not touched:
            raise BullError(
                "nothing changed since the tweak started: run `bull tweak discard`",
                "run `bull tweak discard` to close the rounds",
            )
        by_module, reopened, outside = self._map_to_modules(opened, touched)
        memo_text = None
        if by_module and opened.slug is not None:
            current = self.files.read_text(self.app.memo_file)
            if current is None:
                raise BullError(
                    f"{self.app.memo_file} is missing",
                    "restore docs/outline.md from git, then accept again",
                )
            memo_text = add_changes(current, opened.slug, by_module)
        # Nothing below can refuse: write.
        for name, files in by_module.items():
            self.store.reopen(name, files)
        if memo_text is not None:
            self.files.write_atomic(self.app.memo_file, memo_text)
        self.store.close_tweak()
        stage = opened.stage
        if opened.standalone:
            self.store.checkpoint("ui-approved")
            self.store.set_stage(5)
            stage = 5
        # At stage 6 the stage stays: the reopened modules are rebuilt as fixes and
        # verify continues. At stage 4 it is unchanged too.
        message = (
            f"docs({opened.slug}): tweak accepted"
            if opened.slug is not None
            else "chore: tweak accepted"
        )
        self.git.commit_all(self.app.root, message)
        return TweakAccepted(opened.slug, touched, reopened, outside, stage)

    def discard(self) -> str | None:
        """Put the look files back as at the start and close; a stand-alone tweak is
        abandoned. Returns the slug (None in the first build)."""
        opened = self._open()
        self._require_clean()
        root = self.app.root
        self._restore(opened.tweak.start, opened.tweak.part)
        self.store.close_tweak()
        self.git.commit_all(root, f"{_scope('tweak', opened.slug)}: discard")
        if opened.standalone:
            self.git.switch(root, self.refs.trunk())
            self.cycle.abandon()
            self.git.commit_all(root, f"chore: abandon feature {opened.slug}")
        return opened.slug

    def info(self) -> TweakInfo | None:
        """The open rounds, or None when none are open (also outside a feature, except
        in the first build)."""
        status = self.store.load()
        if status.tweak is None:
            return None
        if status.feature is None and not _first_build(status):
            return None
        opened = _Open(status, status.feature, status.tweak)
        return self._info(opened, status.tweak.rounds)

    # --- checks ------------------------------------------------------------------------

    def _app_status(self) -> Status:
        """The status of an app that is not being adopted (the stage rules are
        `StatusStore.open_tweak`'s)."""
        status = self.store.load()
        if status.adoption is not None:
            raise BullError(
                "tweak rounds can't run during an adoption",
                "finish the adoption first (`bull adopt finish`)",
            )
        return status

    def _open(self) -> _Open:
        """The common checks of every command but `start` and `info`."""
        status = self._app_status()
        first_build = _first_build(status)
        if status.tweak is None or (status.feature is None and not first_build):
            raise BullError("no tweak rounds are open", "run `bull tweak start`")
        if status.feature is not None:
            self._require_branch(status.feature.slug)
        else:
            self._require_trunk()
        return _Open(status, status.feature, status.tweak)

    def _require_branch(self, slug: str) -> None:
        branch = f"feature/{slug}/main"
        if self.git.current_branch(self.app.root) != branch:
            raise BullError(
                f"switch to {branch} first", f"run `git switch {branch}`, then again"
            )

    def _require_trunk(self) -> None:
        trunk = self.refs.trunk()
        if self.git.current_branch(self.app.root) != trunk:
            raise BullError(
                f"switch to {trunk} first", f"run `git switch {trunk}`, then again"
            )

    def _require_no_feature_branch(self, slug: str) -> None:
        branch = f"feature/{slug}/main"
        if self.git.branch_exists(self.app.root, branch):
            raise BullError(
                f"the branch {branch} already exists",
                "give the tweak another title, or remove the old branch",
            )

    def _require_clean(self) -> None:
        if not self.git.is_clean(self.app.root):
            raise BullError(*_DIRTY)

    def _require_clean_for_start(self) -> None:
        if not self.git.is_clean(self.app.root):
            raise BullError(
                "the working tree has uncommitted changes: commit first",
                "commit or stash the changes, then start the tweak again",
            )

    def _choose_part(self, name: str | None) -> Part:
        known = self.parts.all(self.app)
        if name is None:
            if len(known) == 1:
                return known[0]
            raise BullError(
                "this app has several parts: say which part: `--part <name>`",
                f"known parts: {', '.join(p.name for p in known) or 'none'}",
            )
        for candidate in known:
            if candidate.name == name:
                return candidate
        raise BullError(
            f"no part named {name!r} (known parts: "
            f"{', '.join(p.name for p in known) or 'none'})",
            "use one of the known parts (`bull part list`)",
        )

    def _head(self) -> str:
        head = self.git.head(self.app.root)
        if head is None:
            raise BullError(
                "the repository has no commit yet", "commit once, then try again"
            )
        return head

    # --- look files --------------------------------------------------------------------

    def _is_look(self, rel: str, part: str) -> bool:
        return self.look.is_look_file(self.app, Path(rel), part)

    def _touched(self, tweak: Tweak) -> tuple[str, ...]:
        """The part's look files changed since the rounds opened, in git's order."""
        changed = self.git.changed_paths(self.app.root, tweak.start, "HEAD")
        found = [p for p in changed if self._is_look(p, tweak.part)]
        return tuple(dict.fromkeys(found))

    def _info(self, opened: _Open, rounds: tuple[TweakRound, ...]) -> TweakInfo:
        tweak = opened.tweak
        return TweakInfo(
            opened.slug,
            tweak.part,
            opened.standalone,
            tweak.start,
            rounds,
            self._touched(tweak),
        )

    def _restore(self, ref: str, part: str) -> None:
        """Every look file changed since `ref` goes back to its text there, or is deleted."""
        root = self.app.root
        for rel in self.git.changed_paths(root, ref, "HEAD"):
            if not self._is_look(rel, part):
                continue
            text = self.git.show_file(root, ref, rel)
            path = root / rel
            if text is None:
                path.unlink(missing_ok=True)
            else:
                self.files.write_atomic(path, text)

    def _map_to_modules(
        self, opened: _Open, touched: tuple[str, ...]
    ) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[int, ...]], tuple[str, ...]]:
        """Touched files by module (module-relative), the units holding them, and the
        files outside every module.

        Refuses, listing each, a file in a module folder no unit holds, or in a folder
        that is not a module in the status.
        """
        modules_dir = self._modules_dir(opened.tweak.part)
        replan = (
            "run `bull feature plan`"
            if opened.slug is not None
            else "run `bull status init-modules --replace`"
        )
        by_module: dict[str, list[str]] = {}
        units: dict[str, set[int]] = {}
        outside: list[str] = []
        problems: list[str] = []
        for rel in touched:
            path = PurePosixPath(rel)
            if not path.is_relative_to(modules_dir):
                outside.append(rel)
                continue
            inner = path.relative_to(modules_dir).parts
            if len(inner) < 2:
                outside.append(rel)
                continue
            name, file = inner[0], "/".join(inner[1:])
            module = _module(opened.status, name)
            holding = (
                [u.number for u in module.units if file in u.files] if module else []
            )
            if not holding:
                problems.append(
                    f"{rel}: list it in a new unit of {name} in docs/outline.md "
                    f"(`| {file}`), {replan}, then accept again"
                )
                continue
            by_module.setdefault(name, []).append(file)
            units.setdefault(name, set()).update(holding)
        if problems:
            raise BullError(
                "these look files are in no unit:\n" + "\n".join(problems),
                f"add each to a unit in docs/outline.md, {replan}, "
                "then run `bull tweak accept` again",
            )
        return (
            {k: tuple(v) for k, v in by_module.items()},
            {k: tuple(sorted(v)) for k, v in units.items()},
            tuple(outside),
        )

    def _modules_dir(self, part_name: str) -> PurePosixPath:
        """The part's `<source_dir>/Modules`, relative to the app root (POSIX)."""
        part = self._choose_part(part_name)
        base = part.root if part.root.is_absolute() else self.app.root / part.root
        src = (base / part.source_dir).resolve()
        try:
            rel = src.relative_to(self.app.root.resolve())
        except ValueError as e:
            raise BullError(
                f"the {part.name} part's source folder is outside the app",
                "check the part's settings (`bull part list`)",
            ) from e
        return PurePosixPath(rel.as_posix()) / "Modules"


def _module(status: Status, name: str) -> ModuleStatus | None:
    return next((m for m in status.modules if m.name == name), None)
