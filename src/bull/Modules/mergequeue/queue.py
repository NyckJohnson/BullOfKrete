"""The merge queue: listing, reordering, removing and running queued features."""

from __future__ import annotations

import json

from bull.Modules.features.Contracts import (
    Backlog,
    BacklogItem,
    FeatureCycle,
    ItemState,
)
from bull.Modules.foundation.Contracts import (
    AppLayout,
    BullError,
    Clock,
    FileFormatError,
    Files,
)
from bull.Modules.gates.Contracts import GateMode, GateRequest, GateRun, Gates, Verdict
from bull.Modules.gitrepo.Contracts import Git
from bull.Modules.mergequeue.Contracts import (
    Bookkeeping,
    EntryResult,
    FixResult,
    MergeQueue,
    Outcome,
    QueueEntry,
    QueueLock,
    QueueRun,
    TrunkPusher,
)
from bull.Modules.mergequeue.fix import (
    ACCEPTED_CHECKPOINT,
    fix_queued,
    merge_bookkeeping,
    relative,
)
from bull.Modules.status.Contracts import Refs, StatusStore

_MAX_DETAIL = 10
_EMPTY = "The merge queue is empty."
_LOCK_HOLDER = "queue run"


def _branch(slug: str) -> str:
    return f"feature/{slug}/main"


def _accepted_tag(slug: str) -> str:
    return f"feature/{slug}/accepted"


def _run_order(items: list[BacklogItem]) -> list[BacklogItem]:
    """Queue order, except that an entry whose base is queued runs right after that base.

    For each entry in queue order, its topmost queued base not yet placed is placed, followed
    by that base's queued dependents (depth first, in queue order).
    """
    by_slug = {item.slug: item for item in items}
    dependents: dict[str, list[BacklogItem]] = {}
    for item in items:
        if item.base is not None and item.base in by_slug:
            dependents.setdefault(item.base, []).append(item)
    placed: set[str] = set()
    order: list[BacklogItem] = []

    def place(item: BacklogItem) -> None:
        if item.slug in placed:
            return
        placed.add(item.slug)
        order.append(item)
        for child in dependents.get(item.slug, []):
            place(child)

    for item in items:
        top = item
        seen = {top.slug}
        while top.base is not None and top.base in by_slug and top.base not in seen:
            parent = by_slug[top.base]
            if parent.slug in placed:
                break
            top = parent
            seen.add(top.slug)
        place(top)
    return order


def _with_bases(items: list[BacklogItem], slug: str) -> list[BacklogItem]:
    """The entry `slug` and its bases still in the queue, bases first."""
    by_slug = {item.slug: item for item in items}
    chain = [by_slug[slug]]
    while chain[0].base is not None and chain[0].base in by_slug:
        base = by_slug[chain[0].base]
        if base in chain:
            break
        chain.insert(0, base)
    return chain


def _failure_detail(run: GateRun) -> tuple[str, ...]:
    lines = [
        f"{step.gate.value}: {label}"
        for step in run.steps
        if step.verdict is not Verdict.PASS
        for label in step.labels
    ]
    if not lines:
        aborted = run.verdict is Verdict.ABORTED
        return ("gates aborted" if aborted else "gates failed",)
    if len(lines) > _MAX_DETAIL:
        more = len(lines) - _MAX_DETAIL
        return (*lines[:_MAX_DETAIL], f"… and {more} more")
    return tuple(lines)


def _mark_merged(path: str, text: str, slug: str) -> object:
    """The merged backlog's JSON with `slug`'s item in state `merged`."""
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError as e:
        raise FileFormatError(
            f"{path}: invalid JSON after the merge at line {e.lineno}: {e.msg}"
        ) from e
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise FileFormatError(f"{path}: no `items` list after the merge")
    for item in items:
        if isinstance(item, dict) and item.get("slug") == slug:
            item["state"] = ItemState.MERGED.value
    return data


class LiveMergeQueue(MergeQueue):
    """The merge queue of the app at `app.root`, over its git repo and backlog.

    Refusals are `BullError`s raised before anything is written; git failures surface as
    `GitError`s. `run` holds the queue lock (`lock`) for its whole length; a held lock raises
    `QueueLockedError` before anything else happens. A tagged run that merged at least one
    entry pushes the trunk through `pusher` when it is enabled; a failed push is reported in
    `QueueRun.push`, never raised.
    """

    def __init__(
        self,
        app: AppLayout,
        git: Git,
        files: Files,
        clock: Clock,
        refs: Refs,
        store: StatusStore,
        backlog: Backlog,
        cycle: FeatureCycle,
        gates: Gates,
        bookkeeping: Bookkeeping,
        lock: QueueLock,
        pusher: TrunkPusher,
    ) -> None:
        self._app = app
        self._git = git
        self._files = files
        self._clock = clock
        self._refs = refs
        self._store = store
        self._backlog = backlog
        self._cycle = cycle
        self._gates = gates
        self._bookkeeping = bookkeeping
        self._lock = lock
        self._pusher = pusher
        # Whether this instance's last run tagged its merged entries; `render` reads it.
        self._tagged = True

    # --- listing and editing ---------------------------------------------------------------

    def entries(self) -> list[QueueEntry]:
        return [
            QueueEntry(n, item.slug, item.title, _branch(item.slug), item.base)
            for n, item in enumerate(self._cycle.merge_queue(), start=1)
        ]

    def move(self, slug: str, position: int) -> None:
        self._require_trunk_and_clean()
        slugs = self._queued(slug)
        if not 1 <= position <= len(slugs):
            raise BullError(
                f"Position {position} is outside the merge queue (1…{len(slugs)}).",
                "see `bull queue`",
            )
        others = [s for s in slugs if s != slug]
        after = others[position - 2] if position > 1 else None
        self._backlog.place(slug, after)
        self._git.commit_all(
            self._app.root, f"docs: merge queue: {slug} to position {position}"
        )

    def remove(self, slug: str) -> list[str]:
        self._require_trunk_and_clean()
        self._queued(slug)
        items = self._cycle.merge_queue()
        gone = {slug}
        held: list[str] = []
        changed = True
        while changed:
            changed = False
            for item in items:
                if item.slug not in gone and item.base in gone:
                    gone.add(item.slug)
                    held.append(item.slug)
                    changed = True
        self._backlog.set_state(slug, ItemState.ABANDONED)
        self._git.commit_all(self._app.root, f"docs: merge queue: remove {slug}")
        return [item.slug for item in items if item.slug in held]

    def _require_trunk_and_clean(self) -> None:
        trunk = self._refs.trunk()
        current = self._git.current_branch(self._app.root)
        if current != trunk:
            raise BullError(
                f"You are on {current or 'a detached HEAD'}; "
                f"the merge queue is edited on {trunk}.",
                f"switch to {trunk} first (`git switch {trunk}`)",
            )
        self._require_clean()

    def _require_clean(self) -> None:
        if not self._git.is_clean(self._app.root):
            raise BullError("The tree has uncommitted changes.", "commit first")

    def _queued(self, slug: str) -> list[str]:
        """The queue's slugs; refuses when `slug` is not one of them."""
        slugs = [item.slug for item in self._cycle.merge_queue()]
        if slug not in slugs:
            raise BullError(f"{slug} is not in the merge queue.", "see `bull queue`")
        return slugs

    # --- run -------------------------------------------------------------------------------

    def run(self, slug: str | None = None, tag: bool = True) -> QueueRun:
        root = self._app.root
        token = self._lock.acquire(root, _LOCK_HOLDER)
        try:
            self._tagged = tag
            return self._run(slug, tag)
        finally:
            self._lock.release(root, token)

    def _run(self, slug: str | None, tag: bool) -> QueueRun:
        """`run` once the queue lock is held; `tag` False leaves merged entries untagged."""
        self._require_clean()
        status = self._store.load()
        if ACCEPTED_CHECKPOINT not in status.app.checkpoints:
            raise BullError(
                "The app is not accepted yet.",
                "finish the first build (`bull status next`)",
            )
        if status.adoption is not None:
            raise BullError("An adoption is in progress.", "finish the adoption first")
        items = self._cycle.merge_queue()
        if slug is not None:
            if slug not in {item.slug for item in items}:
                raise BullError(
                    f"{slug} is not in the merge queue.", "see `bull queue`"
                )
            order = _with_bases(items, slug)
        else:
            order = _run_order(items)
        if not order:
            return QueueRun(())

        root = self._app.root
        trunk = self._refs.trunk()
        start = self._git.current_branch(root) or trunk
        queued = {item.slug for item in items}
        merged_now: set[str] = set()
        results: list[EntryResult] = []
        try:
            for item in order:
                result = self._run_entry(item, trunk, queued, merged_now, tag)
                if result.outcome is Outcome.MERGED:
                    merged_now.add(item.slug)
                results.append(result)
        finally:
            if self._git.current_branch(root) != start:
                self._git.switch(root, start)
        # Back on the starting branch, the lock still held: push only a trunk that moved.
        # The night (tag False) pushes on its own once its trunk moved.
        push = None
        if tag and merged_now and self._pusher.enabled():
            push = self._pusher.push(root)
        return QueueRun(tuple(results), push)

    def _held_reason(
        self, item: BacklogItem, queued: set[str], merged_now: set[str]
    ) -> str | None:
        base = item.base
        if base is None:
            return None
        if base in queued:
            return None if base in merged_now else f"waits for {base}"
        merged = any(
            other.slug == base and other.state is ItemState.MERGED
            for other in self._backlog.items()
        )
        return None if merged else f"its base {base} left the queue"

    def _run_entry(
        self,
        item: BacklogItem,
        trunk: str,
        queued: set[str],
        merged_now: set[str],
        tag: bool,
    ) -> EntryResult:
        slug = item.slug
        reason = self._held_reason(item, queued, merged_now)
        if reason is not None:
            return EntryResult(slug, Outcome.HELD, None, None, (reason,))
        root = self._app.root
        feature = _branch(slug)
        queue_branch: str | None = None
        try:
            if not self._git.branch_exists(root, feature):
                return EntryResult(
                    slug, Outcome.FAILED, None, None, (f"branch {feature} is missing",)
                )
            name = self._new_queue_branch(slug)
            self._git.create_branch(root, name, trunk)
            queue_branch = name
            conflicts = self._merge(slug, name)
            if conflicts:
                return EntryResult(slug, Outcome.CONFLICT, name, None, conflicts)
            run = self._gates.run(self._app, GateRequest(GateMode.ALL))
            if run.verdict is not Verdict.PASS:
                detail = _failure_detail(run)
                return EntryResult(slug, Outcome.FAILED, name, None, detail)
            # The trunk moves only here; nothing after it can leave it half-done.
            self._git.fast_forward(root, trunk, name)
        except BullError as e:
            # An error inside this entry fails only this entry (`_merge` has already aborted
            # any merge in progress); `run` carries on with the next one.
            return EntryResult(slug, Outcome.FAILED, queue_branch, None, (e.message,))
        sha = self._git.head(root, trunk)
        if tag:
            self._git.tag(root, _accepted_tag(slug), trunk)
        return EntryResult(slug, Outcome.MERGED, queue_branch, sha, ())

    def _new_queue_branch(self, slug: str) -> str:
        """`queue/<YYYY-MM-DD>/<slug>`, numbered `-2`, `-3`, … when the name is taken."""
        name = f"queue/{self._clock.now().strftime('%Y-%m-%d')}/{slug}"
        candidate = name
        n = 1
        while self._git.branch_exists(self._app.root, candidate):
            n += 1
            candidate = f"{name}-{n}"
        return candidate

    def _merge(self, slug: str, queue_branch: str) -> tuple[str, ...]:
        """Merge `slug`'s branch into the checked-out queue branch and commit it.

        Returns the conflicted paths (the merge is then aborted); empty when committed. Any
        exception after git's merge aborts the merge before it propagates, so the repo is
        never left mid-merge.
        """
        root = self._app.root
        feature = _branch(slug)
        git_conflicts = self._git.merge(root, feature)
        try:
            texts, book_conflicts = merge_bookkeeping(
                self._app, self._git, self._bookkeeping, queue_branch, feature
            )
            others = [p for p in git_conflicts if p not in texts]
            conflicts = (*others, *book_conflicts)
            if not conflicts:
                backlog_path = relative(self._app, self._app.backlog_file)
                for path, text in texts.items():
                    if path == backlog_path:
                        data = _mark_merged(path, text, slug)
                        self._files.write_json(root / path, data)
                    else:
                        self._files.write_atomic(root / path, text)
                self._git.commit_all(root, f"Merge {feature} (merge queue)")
        except Exception:
            self._git.abort_merge(root)
            raise
        if conflicts:
            self._git.abort_merge(root)
        return conflicts

    # --- fix and render --------------------------------------------------------------------

    def fix(self, slug: str) -> FixResult:
        return fix_queued(
            slug,
            app=self._app,
            git=self._git,
            files=self._files,
            refs=self._refs,
            store=self._store,
            backlog=self._backlog,
            cycle=self._cycle,
            bookkeeping=self._bookkeeping,
        )

    def render(self, run: QueueRun) -> str:
        if not run.results:
            return _EMPTY + "\n"
        lines = [_render_result(result, self._tagged) for result in run.results]
        merged = sum(1 for r in run.results if r.outcome is Outcome.MERGED)
        left = len(run.results) - merged
        if run.push is not None:
            lines.append(self._pusher.render(run.push))
        lines.append(f"{merged} merged, {left} left in the queue")
        return "\n".join(lines) + "\n"


def _render_result(result: EntryResult, tagged: bool) -> str:
    slug = result.slug
    detail = ", ".join(result.detail)
    fix = f"fix with `bull queue fix {slug}`"
    if result.outcome is Outcome.MERGED:
        short = (result.sha or "")[:7]
        tag = f"tag {_accepted_tag(slug)}" if tagged else "not tagged yet"
        return f"merged {slug} ({short}, {tag})"
    if result.outcome is Outcome.FAILED:
        where = f" on {result.queue_branch}" if result.queue_branch else ""
        return f"failed {slug}{where}: {detail}; {fix}"
    if result.outcome is Outcome.CONFLICT:
        return f"conflict {slug}: {detail}; {fix}"
    return f"held {slug}: {detail}"
