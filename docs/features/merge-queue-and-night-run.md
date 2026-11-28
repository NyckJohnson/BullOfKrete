# Merge queue and night run

## Idea

Accepted features wait in a queue instead of merging straight away; `bull queue run` and a scheduled
`/bull:night` test, fix and merge them; `bull feature start --from` starts a feature from a queued
branch. Split off from faster-gates-for-low-risk-changes (2026-11-28).

## Discussion notes

Carried over from faster-gates-for-low-risk-changes (decided there by the human, 2026-11-28; confirm
at this feature's discuss):

- Use case: an accepted feature isn't merged with a full run; every waiting branch is tested and
  merged overnight, with a report in the morning. Full runs take ~11 min here, 1–2 hours in the
  human's larger apps.
- **The queue.** Accepting a feature queues its branch instead of merging it; a new feature can
  start while branches wait. `bull queue` lists it; subcommands reorder and remove entries.
  `bull queue run [<slug>]` tests and merges now (plain bull, no AI); a failure is reported and the
  branch stays queued.
- **Bookkeeping merges.** Queued branches always clash in `.bull/status.json`, `.bull/backlog.json`,
  the memo's decisions log and Features section; bull merges those files itself.
- **Dependent features via git ancestry.** `bull feature start --from <queued slug>` (default: the
  trunk). At start the orchestrator compares the idea with the queued features and suggests
  `--from` when one looks related (same files, a contract the queued branch changes, spec relying on
  its new behavior); the human decides. The queue merges a queued branch that another contains first;
  descendants of a branch that fails or leaves the queue are held, and the report asks the human.
- **The night run (`/bull:night`).** A launchd job (`bull queue schedule on|off`, hour from a
  setting, default 01:00) starts a headless Claude session; it can also be started by hand; the Mac
  must be awake. Per queued branch, in order: merge onto a temporary `queue/<date>` branch made from
  the trunk, run `bull gates --all`; on a pass, fast-forward the trunk (never reset) and tag
  `feature/<slug>/accepted`.
- **Night fixes.** On a failure or code conflict, fix through the normal subagents (attempts capped,
  reviewer checks the fix); a fix within the feature's spec and contracts merges automatically;
  anything needing a decision (contract change, not in spec, attempt cap) leaves the branch queued
  with the question written up as for the human.
- Stops at a usage PAUSE; never uses extra usage. A missed night (Mac asleep) is reported.
- A dated morning report, shown at the next session start and in `/bull:status`.
- Pushing to the remote after merges was moved to its own feature, push-after-merge.
- Out of scope: waking the Mac from sleep; phone notifications (its own queued feature);
  risk-based full-suite skipping.

## Agreed scope
