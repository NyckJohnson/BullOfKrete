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

## Agreed scope
