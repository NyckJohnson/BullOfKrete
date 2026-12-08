"""Mocks of the features contract, for tests and previews."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import UTC, datetime

from bull.Modules.features.Contracts import (
    Backlog,
    BacklogItem,
    FeatureCycle,
    FeatureParker,
    FeaturePlan,
    FeatureResumer,
    Idea,
    IdeaReader,
    ItemState,
    ParkResult,
    ResumeResult,
)

SAMPLE_TIME = datetime(2026, 11, 7, 12, 0, 0, tzinfo=UTC)


def sample_item(slug: str = "reset-button", title: str = "Reset button") -> BacklogItem:
    return BacklogItem(
        slug=slug,
        title=title,
        description="A button that sets the counter back to zero.",
        state=ItemState.QUEUED,
        added=SAMPLE_TIME,
        brief=f"docs/features/{slug}.md",
    )


def _slug(title: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in title.lower()).split())[
        :40
    ]


class MockBacklog(Backlog):
    def __init__(self) -> None:
        self.backlog: list[BacklogItem] = [
            sample_item("reset-button", "Reset button"),
            sample_item("dark-mode", "Dark mode"),
        ]
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def items(self) -> list[BacklogItem]:
        self.calls.append(("items", ()))
        return list(self.backlog)

    def add(self, idea: Idea, top: bool = False, tweak: bool = False) -> BacklogItem:
        # Recorded as (idea, top) unless `tweak` (feature tweak-flow) is set.
        self.calls.append(("add", (idea, top, True) if tweak else (idea, top)))
        item = replace(
            sample_item(_slug(idea.title), idea.title),
            description=idea.description,
            tweak=tweak,
        )
        if top:
            self.backlog.insert(0, item)
        else:
            self.backlog.append(item)
        return item

    def import_ideas(self, ideas: Sequence[Idea]) -> list[BacklogItem]:
        self.calls.append(("import_ideas", (tuple(ideas),)))
        taken = {item.slug for item in self.backlog}
        added: list[BacklogItem] = []
        for idea in ideas:
            if _slug(idea.title) not in taken:
                added.append(self.add(idea))
        return added

    def move(self, slug: str, position: int) -> None:
        self.calls.append(("move", (slug, position)))
        item = next(i for i in self.backlog if i.slug == slug)
        self.backlog.remove(item)
        self.backlog.insert(position - 1, item)

    def drop(self, slug: str) -> None:
        self.calls.append(("drop", (slug,)))
        self.backlog = [
            replace(i, state=ItemState.DROPPED) if i.slug == slug else i
            for i in self.backlog
        ]

    # feature merge-queue-and-night-run:
    def set_state(
        self, slug: str, state: ItemState, base: str | None = None
    ) -> BacklogItem:
        self.calls.append(("set_state", (slug, state, base)))
        index = next(n for n, i in enumerate(self.backlog) if i.slug == slug)
        item = self.backlog[index]
        item = replace(item, state=state, base=item.base if base is None else base)
        self.backlog[index] = item
        return item

    def place(self, slug: str, after: str | None) -> None:
        self.calls.append(("place", (slug, after)))
        item = next(i for i in self.backlog if i.slug == slug)
        self.backlog.remove(item)
        at = (
            0
            if after is None
            else 1 + next(n for n, i in enumerate(self.backlog) if i.slug == after)
        )
        self.backlog.insert(at, item)


class MockIdeaReader(IdeaReader):
    def __init__(self) -> None:
        self.ideas: list[Idea] = [
            Idea("Reset button", "A button that sets the counter back to zero."),
            Idea("Dark mode", "A darker theme."),
            Idea("Export", "Write the counts to a CSV file."),
        ]
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def read(self, text: str, section: str | None = None) -> list[Idea]:
        self.calls.append(("read", (text, section)))
        return list(self.ideas)

    def slug(self, title: str, taken: Collection[str]) -> str:
        self.calls.append(("slug", (title, tuple(taken))))
        base = _slug(title)
        slug, n = base, 2
        while slug in taken:
            slug, n = f"{base}-{n}", n + 1
        return slug


class MockFeatureCycle(FeatureCycle):
    def __init__(self) -> None:
        self.item = sample_item()
        self.feature_plan = FeaturePlan(
            reopened={"Counter": (1,)},
            new_modules=(),
            contract_changes=("Counter",),
            skeleton_needed=True,
        )
        self.queue: list[BacklogItem] = [
            replace(
                sample_item("reset-button", "Reset button"), state=ItemState.ACCEPTED
            ),
            replace(
                sample_item("dark-mode", "Dark mode"),
                state=ItemState.ACCEPTED,
                base="reset-button",
            ),
        ]
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def start(
        self, slug: str | None = None, base: str | None = None, tweak: bool = False
    ) -> BacklogItem:
        # Recorded as (slug,) without a base, as before the merge queue; with
        # `tweak` (feature tweak-flow) as (slug, base, True).
        if tweak:
            self.calls.append(("start", (slug, base, True)))
        else:
            self.calls.append(("start", (slug,) if base is None else (slug, base)))
        self.item = replace(self.item, state=ItemState.ACTIVE)
        if base is not None:
            self.item = replace(self.item, base=base)
        if tweak:
            self.item = replace(self.item, tweak=True)
        return self.item

    def plan(self) -> FeaturePlan:
        self.calls.append(("plan", ()))
        return self.feature_plan

    def accept(self) -> BacklogItem:
        self.calls.append(("accept", ()))
        self.item = replace(self.item, state=ItemState.ACCEPTED)
        return self.item

    def abandon(self) -> BacklogItem:
        self.calls.append(("abandon", ()))
        self.item = replace(self.item, state=ItemState.ABANDONED)
        return self.item

    def merge_queue(self) -> list[BacklogItem]:
        self.calls.append(("merge_queue", ()))
        return list(self.queue)


class MockFeatureResumer(FeatureResumer):
    """Resumes any slug at stage 6 on its feature branch; set `result` or `error`."""

    def __init__(self) -> None:
        self.result: ResumeResult | None = None
        self.error: Exception | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def resume(self, slug: str) -> ResumeResult:
        self.calls.append(("resume", (slug,)))
        if self.error is not None:
            raise self.error
        if self.result is not None:
            return self.result
        return ResumeResult(
            slug=slug, branch=f"feature/{slug}/main", stage=6, conflicts=()
        )


class MockFeatureParker(FeatureParker):
    """Parks `dark-mode` from its Counter module branch at stage 5; set `result` or `error`."""

    def __init__(self) -> None:
        self.result: ParkResult | None = None
        self.error: Exception | None = None
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def _answer(self, stash: str | None) -> ParkResult:
        if self.error is not None:
            raise self.error
        if self.result is not None:
            return self.result
        return ParkResult(
            slug="dark-mode",
            branch="feature/dark-mode/module/Counter",
            stage=5,
            stash=stash,
        )

    def park(self) -> ParkResult:
        self.calls.append(("park", ()))
        return self._answer("bull park dark-mode")

    def unpark(self, without_stash: bool = False) -> ParkResult:
        self.calls.append(("unpark", (without_stash,)))
        return self._answer(None if without_stash else "bull park dark-mode")
