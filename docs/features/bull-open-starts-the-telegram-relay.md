# bull open starts the Telegram relay

## Idea

when phone notifications are set up and no relay runs, bull open starts the relay in the background, so it no longer needs starting by hand in its own terminal

## Discussion notes

- 2026-12-24: queued twice (also as open-starts-telegram-session, dropped as a duplicate once
  relay-waits-out-telegram-rate-limits merged).
- Today the relay runs only in the foreground (`bull notify relay`); with no relay, `Outbox.add`
  writes nothing, so notices are lost while nobody started it.
- One relay serves every app (relay.pid is per user), so a second `bull open` finds it running
  and starts nothing.
- Decisions (Nicholas Johnson, 2026-12-24):
  1. A detached background process (own session, no terminal), output appended to
     `<user data dir>/notify/relay.log`. Not a tmux window (open doesn't need tmux).
  2. New `bull notify stop`: stops the running relay (SIGTERM, which already removes relay.pid).
     The relay outlives the Claude session.
  3. No opt-out setting: set up means wanted; `bull notify stop` stops it.
  4. `bull open --print-command` (the GUI's path) starts it too.
  5. A relay that died: `bull notify status` shows it stopped and the log's last line; the next
     `bull open` starts it again. No session-start warning.

## Agreed scope

- `bull open` (plain, `--tmux`, and `--print-command`): when notify is set up and no relay runs,
  starts `bull notify relay` detached, output appended to `<user data dir>/notify/relay.log`,
  prints one line "Telegram relay started (pid <n>)", then carries on as today. Not set up, or a
  relay already runs → nothing printed, nothing started. A start that fails → one warning line,
  and the open carries on.
- `bull notify stop`: stops the running relay (SIGTERM) and waits briefly for relay.pid to go;
  no relay → "no relay is running", exit 0.
- `bull notify status`: with no relay and a relay.log, also shows the log's last line (text and
  `--json`).
- Modules: notify (background start, stop, status), appinit (open calls the start), cli wiring.
  Journey 22 changes (or a new journey for open starting the relay).
- Out of scope: auto-start from the night run or `bull init`; any change to how the relay sends
  or answers; an opt-out setting; a session-start warning.
