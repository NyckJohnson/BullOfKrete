"""The next step, by priority and stage.

Priority: paused, then waiting for a contract approval, then a blocked unit, then a parked
feature with none active (feature park-and-unpark), then open tweak rounds, then the step
for the current track's stage. While a feature is parked and another is active, the active
feature's text ends with a note naming the parked one. FEATURE and ADOPT texts start
"feature <slug>:" / "adoption:" and use `/bull:feature` / `/bull:adopt` for every stage
command; a stand-alone tweak's feature uses `/bull:tweak` instead of `/bull:feature`. When the
current git branch is known and is neither the base nor the work branch of the module in
progress, the text starts "switch to <branch>, then"; on the base, while that work branch
does not exist yet, it starts "create <branch> from <base>, then".

(Feature reopen-finished-units) At stages 5 and 6 a module in progress is named before the
stage's own text. Its work branch is `refs.work_branch`: the fix branch once the module
was tagged done, else its module branch. A fix branch's merge text also names marking the
module done and its `fixed/<M>/<k>` tag.
"""

from __future__ import annotations

from bull.Modules.status.Contracts import (
    Mode,
    ModuleState,
    ModuleStatus,
    NextStep,
    Refs,
    Status,
    StatusError,
    Track,
    Unit,
    UnitKind,
    UnitState,
)
from bull.Modules.status.transitions import first_unfinished

_APP_STAGE_COMMANDS = {
    0: "/bull:discuss",
    1: "/bull:discuss",
    3: "/bull:skeleton",
    4: "/bull:prototype",
}

_CODE_UNIT_STEPS = {
    UnitState.PENDING: "test-writer",
    UnitState.TESTS: "code-writer, then gates --fast",
    UnitState.CODE: "reviewer",
}

_SWITCH_OVER_STEPS = {
    UnitState.PENDING: "switch-over: legacy-test-scanner, then test-writer for missed cases",
    UnitState.TESTS: "switch-over: code-writer, then test-writer, then gates --fast",
    UnitState.CODE: "switch-over: reviewer",
}


def _track(status: Status, mode: Mode) -> Track:
    if mode == Mode.ADOPT:
        if status.adoption is None:
            raise StatusError("adopt mode without an active adoption in status.json")
        return status.adoption
    if mode == Mode.FEATURE:
        if status.feature is None:
            raise StatusError("feature mode without an active feature in status.json")
        return status.feature.track
    return status.app


def _label(status: Status, mode: Mode) -> str:
    if mode == Mode.FEATURE and status.feature is not None:
        return f"feature {status.feature.slug}: "
    if mode == Mode.ADOPT:
        return "adoption: "
    return ""


def _blocked(status: Status) -> tuple[ModuleStatus, Unit] | None:
    for module in status.modules:
        for unit in module.units:
            if unit.state == UnitState.BLOCKED:
                return module, unit
    return None


def _in_progress(status: Status) -> ModuleStatus | None:
    return next((m for m in status.modules if m.state == ModuleState.IN_PROGRESS), None)


def _feature_command(status: Status) -> str:
    """`/bull:tweak` for a stand-alone tweak's feature, else `/bull:feature`."""
    if status.feature is not None and status.feature.standalone_tweak:
        return "/bull:tweak"
    return "/bull:feature"


def _stage_command(status: Status, track: Track, mode: Mode) -> str:
    """The command for a stage other than 5; once the checkpoint ending stage 2, 3 or 4
    is recorded, the next stage's command."""
    if mode == Mode.FEATURE:
        return f"run {_feature_command(status)}"
    if mode == Mode.ADOPT:
        return "run /bull:adopt"
    if track.stage == 2:
        if "setup" in track.checkpoints:
            return "run /bull:skeleton"
        if "outline-approved" in track.checkpoints:
            return "run /bull:setup"
        return "run /bull:outline"
    if track.stage == 3 and "skeleton" in track.checkpoints:
        return "run /bull:prototype"
    if track.stage == 4 and "ui-approved" in track.checkpoints:
        return "run /bull:build"
    if track.stage >= 6:
        if "app-accepted" in track.checkpoints:
            return "run /bull:feature"
        return "run /bull:verify"
    return f"run {_APP_STAGE_COMMANDS.get(track.stage, '/bull:discuss')}"


def _module_step(module: ModuleStatus, refs: Refs, work: str) -> str:
    """The step for the module in progress, whose work branch is `work`."""
    unit = first_unfinished(module)
    if unit is not None:
        steps = (
            _SWITCH_OVER_STEPS
            if unit.kind == UnitKind.SWITCH_OVER
            else _CODE_UNIT_STEPS
        )
        return f"{module.name} unit {unit.number}: {steps[unit.state]}"
    if module.reference_tests and module.scan is None:
        return f"reference-test scan for {module.name}"
    text = (
        f"{module.name}: coverage triage, full gates, merge {work} into {refs.base()}"
    )
    if work != refs.module_branch(module.name):
        # A fix branch `<prefix>fix/<M>/<k>` is tagged `<prefix>fixed/<M>/<k>`.
        number = work.rsplit("/", 1)[-1]
        fixed = refs.tag(f"fixed/{module.name}/{number}")
        text += f", `bull status module {module.name} done`, tag {fixed}"
    return text


def _start_step(status: Status, mode: Mode, refs: Refs) -> str:
    """The step when no module is in progress."""
    done = {m.name for m in status.modules if m.state == ModuleState.DONE}
    if len(done) == len(status.modules):
        final = {
            Mode.APP: "/bull:verify",
            Mode.FEATURE: _feature_command(status),
            Mode.ADOPT: "/bull:adopt",
        }[mode]
        return f"`bull gates --all`, then {final}"
    for module in status.modules:
        if module.state == ModuleState.PENDING and all(
            d in done for d in module.depends
        ):
            return f"start {module.name} on {refs.module_branch(module.name)}"
    stuck = ", ".join(m.name for m in status.modules if m.name not in done)
    return f"no module can start (not done: {stuck}): ask the human"


def next_step(
    status: Status,
    mode: Mode,
    refs: Refs,
    branch: str | None,
    *,
    work_branch_exists: bool = True,
) -> NextStep:
    """The next step for `status` in `mode`; `branch` is the current git branch, None
    when unknown; `work_branch_exists` tells whether the work branch of the module in
    progress exists yet (False → on the base, the text says to create it)."""
    label = _label(status, mode)
    if status.pause is not None:
        return NextStep(
            f"{label}paused ({status.pause.reason}): run /bull:resume", mode
        )
    if status.waiting is not None:
        return NextStep(
            f"{label}waiting for the human to approve the "
            f"{status.waiting.module} contract change",
            mode,
        )
    blocked = _blocked(status)
    if blocked is not None:
        stuck, unit = blocked
        return NextStep(
            f"{label}{stuck.name} unit {unit.number} is blocked: ask the human", mode
        )

    parked = status.parked
    if parked is not None and status.feature is None:
        return NextStep(
            f"feature {parked.feature.slug} is parked (on {parked.branch}): "
            "run `bull feature unpark` to bring it back, "
            "or `bull feature start` to start another feature",
            mode,
        )
    step = _track_step(status, mode, refs, branch, work_branch_exists, label)
    if parked is not None and status.feature is not None:
        step = NextStep(
            f"{step.text} (feature {parked.feature.slug} is parked: "
            f"`bull feature unpark` brings it back once {status.feature.slug} "
            "is accepted or abandoned)",
            step.mode,
        )
    return step


def _track_step(
    status: Status,
    mode: Mode,
    refs: Refs,
    branch: str | None,
    work_branch_exists: bool,
    label: str,
) -> NextStep:
    """The step after the paused, waiting, blocked and parked checks: open tweak rounds,
    else the step for the current track's stage."""
    if status.tweak is not None:
        rounds = len(status.tweak.rounds)
        return NextStep(
            f"{label}tweak rounds open ({rounds} rounds): continue /bull:tweak "
            "(accept or discard them to go on)",
            mode,
        )

    track = _track(status, mode)
    base = refs.base()
    target = base
    module = _in_progress(status) if track.stage in (5, 6) else None
    if module is not None:
        target = refs.work_branch(module.name)
        text = _module_step(module, refs, target)
    elif track.stage == 5:
        text = _start_step(status, mode, refs)
    else:
        text = _stage_command(status, track, mode)

    lead = ""
    if branch is None or branch == target:
        lead = ""
    elif branch == base:
        if module is not None and not work_branch_exists:
            lead = f"create {target} from {base}, then "
    else:
        lead = f"switch to {target}, then "
    return NextStep(f"{lead}{label}{text}", mode)
