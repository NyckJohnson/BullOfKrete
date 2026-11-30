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

Decided at this feature's discuss (human, 2026-11-29):

- The carried-over notes above are confirmed as they stand.
- **Split in two.** This feature keeps the merge queue (plain bull, no unattended AI). The night run
  (`/bull:night`, the launchd schedule, the headless session, night fixes, the morning report) moves
  to its own feature, `night-run`, queued directly after this one; its brief carries those notes.
- **No `--merge-now` on `bull feature accept`.** To merge one accepted feature straight away, run
  `bull queue run <slug>` after accepting.
- Open for the outline: how a branch that fails `bull queue run` gets fixed by day (which branch the
  fix goes on, and how that fits "one active feature at a time"); the queue's command names next to
  the backlog's existing "queued" state.

Decided at the outline (human, 2026-11-30):

- **Fixing a failed queued branch: reopen it.** `bull queue fix <slug>` makes the failed feature the
  active feature again at stage 6 (verify), switches to `feature/<slug>/main` and merges the trunk
  into it; the fix goes through the owning module as a verify fix; accepting again puts it back in
  the merge queue. Refused while another feature is active.
- **Names: `bull queue`.** `bull queue` (list), `queue move <slug> <pos>`, `queue remove <slug>`,
  `queue run [<slug>]`, `queue fix <slug>`. A feature waiting to merge stays `accepted` in the
  backlog; a new item state `merged` marks it once it is on the trunk. The merge queue's order is the
  order of the `accepted` items in the backlog (no new file). Docs say "the backlog" for ideas and
  "the merge queue" for branches.
- (Orchestrator, not objected) `bull feature accept` also commits on the trunk, ending the feature
  there and adding it to the merge queue, since the trunk recorded the feature as active at start.

## Agreed scope

1. **Accepting queues instead of merging.** `bull feature accept` ends the feature and adds its
   branch to the merge queue; it no longer runs the full suite or merges to the trunk. A new
   feature can start while branches wait.
2. **`bull queue`** lists the merge queue in order, with subcommands to reorder and remove entries.
3. **`bull queue run [<slug>]`** (plain bull, no AI): for each queued branch in order (or the one
   named), merge it onto a temporary `queue/<date>` branch made from the trunk, run `bull gates --all`,
   and on a pass fast-forward the trunk (never reset) and tag `feature/<slug>/accepted`. A failure
   or code conflict is reported and the branch stays queued.
4. **Bookkeeping merges.** bull resolves the clashes queued branches always have in
   `.bull/status.json`, `.bull/backlog.json`, and the memo's decisions log and Features section.
5. **Dependent features.** `bull feature start --from <queued slug>` (default: the trunk). At start
   the orchestrator compares the idea with the queued features and suggests `--from` when one looks
   related; the human decides. The queue merges a branch's queued ancestor first; descendants of a
   branch that fails or leaves the queue are held and reported.
6. **Out of scope:** the night run (its own feature, `night-run`), pushing (`push-after-merge`),
   phone notifications, waking the Mac, risk-based full-suite skipping, a `--merge-now` flag.
