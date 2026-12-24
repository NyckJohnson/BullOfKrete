# Relay waits out Telegram rate limits

## Idea

on a 429 (Too Many Requests) the relay waits Telegram's retry_after, prints one line and carries on instead of stopping

## Discussion notes

- 2026-12-19: seen in use: after two "Telegram unreachable, retrying in 5 s" lines, the relay got
  "Telegram refused getUpdates: Too Many Requests: retry after 5 (error 429)" and exited.
- Cause: telegram.py turns a 429 into a plain `NotifyError`; relay.py retries only
  `NotifyUnreachable`, and a `NotifyError` from the poll (getUpdates) reaches `run()`, which
  stops the relay (exit 1). The memo says "any other NotifyError keeps the relay running", but
  only spells that out for sends and answers, not for the poll.
- Same 429 on a send today removes the notice from the outbox for good (never retried).
- Proposed: a new `NotifyRateLimited` error (a kind of `NotifyUnreachable`, carrying
  `retry_after`), so every caller already treats it as retryable; the relay waits the seconds
  Telegram gives, prints one line, keeps the outbox. Open: whether any other refused poll should
  also retry instead of stopping.
- 2026-12-19: decided: points 1 and 2 (rate-limit error type; the relay waits it out). Point 3
  (retrying any other refused poll) is out of scope.

## Agreed scope

- New contract type `NotifyRateLimited(NotifyUnreachable)` in notify's contracts, with
  `retry_after: int` (seconds). telegram.py raises it for a 429 (HTTP status or `error_code`),
  taking `parameters.retry_after` from Telegram's answer (missing or unreadable → 5).
- The relay, on `NotifyRateLimited` from any call (send, poll, answer): one line
  "Telegram asks to wait <n> s (too many requests)", waits n s, outbox untouched, then carries
  on. It doesn't advance or reset the unreachable backoff.
- Since it is a `NotifyUnreachable`, a rate-limited notice stays in the outbox and an answer is
  not dropped, with no change to replies.py.
- Journey 22 gains a failure path: the stand-in answers a send with 429 (retry_after 1) → the
  relay prints the wait line, the notice stays queued, then is sent.
- Out of scope: any other refused poll still stops the relay (no change); rate limits during
  `bull notify setup`; replies needing tmux (by design).
