# Phone notifications

## Idea

Send pipeline updates to the user's phone when a session stops (waiting for the human, blocked,
paused with reset time, finished), naming the app and the reason, from the agent's Stop and
Notification hooks. Replies: plain text, `/clear`, `/bull:resume` or `/bull:status` only, typed into
the app's tmux session by a relay on the Mac. Security: outbound polling only, owner's account only,
input only while the session is idle. bull's first network service. Shares the waiting state and
tmux sessions with the GUI. Details: `docs/gui.md` § Related. Open: channel (Telegram bot preferred,
email the alternative); whether finished long steps also notify.

## Discussion notes

- 2026-12-11: decided: channel is **Telegram**, in the "tidy" form: one bot and one relay on the
  Mac for every registered app (from `bull apps`), posting to a private group with **one forum
  topic per app**. A message typed in an app's topic goes to that app's tmux session; no reply-to
  needed. Messages name the app, the reason, and the session's last message. Several apps waiting
  at once: each gets input only while its own session is idle; a reply to a busy session waits.
  A bare `/status` could summarize all apps (to settle in scope).
- 2026-12-11: decided: Telegram comes before any phone access to the GUI. Why: the main need away
  from the Mac is being told when something waits; Telegram gives push for free and opens no
  ports, while the GUI serves a real shell, isn't built yet (`gui-packaging`, `gui-app` queued),
  has no push, and is awkward on a phone. Phone access to the GUI may come later as its own
  feature, over a private network such as Tailscale, read-only progress first.
- To check during discuss: Claude Code's own Remote Control (driving a local session from the
  Claude mobile app) might cover answering a session; if so, the reply half could shrink.
- 2026-12-11: decided: **anything that needs the human to continue notifies**, finished long steps
  included (a stage or checkpoint reached, a feature accepted, a queue run or night run done), not
  only waits, blocks and pauses. Rule of thumb: a session that stops and won't go on by itself sends
  a message.
- 2026-12-11: confirmed: separate apps by Telegram's threads (forum topics), one per app, as above.
- 2026-12-11: decided: topics are created **automatically**: the first message from an app with no
  topic creates one (the bot is a group admin allowed to manage topics); the app↔topic map is kept
  per user.
- 2026-12-11: decided: the relay is **started by hand** (`bull notify relay`, in the foreground),
  no login service.
- 2026-12-11: decided: guided one-time setup (BotFather bot, token, group with topics, one message
  so bull learns the owner's account and the group). The human prefers not to depend on the Mac:
  the token goes in a per-user secrets file readable only by the owner (works on macOS and Linux)
  rather than the macOS Keychain; Keychain can come later.
- 2026-12-11: decided: permission prompts notify, marked "needs you at the Mac" with the request;
  replies never approve them. If they turn out to be a nuisance, a later feature can widen bull's
  own allowed commands so fewer prompts happen.
- 2026-12-11: checked Claude Code Remote Control: it drives one local session from the Claude app
  (some terminal-only commands don't work there) and has its own push setting. It doesn't give a
  per-app thread view or bull's reasons, and doesn't reach night runs, so Telegram stays as
  planned. Remote Control stays usable alongside it; nothing to build for it.

## Agreed scope

Approved by the human 2026-12-11.

- **Outbox, not network in hooks.** Hooks never call Telegram. Each notification is appended to a
  per-user outbox; the relay sends it. So nothing is sent while the relay isn't running, which
  doubles as "away mode": start the relay when you leave the Mac.
- **What notifies** (one message each, in the app's topic, naming the app, the reason and the
  session's last message, trimmed):
  - the `stop` hook: the session stopped and won't continue by itself: an open question
    (`bull status asking`), a contract approval wait, a blocked unit, a pause (with the reset
    time), a stage or checkpoint reached, a feature accepted, a queue run finished; otherwise
    "stopped" with the last message;
  - a permission prompt (Claude Code's Notification hook, new hook kind): "needs you at the Mac"
    plus the request;
  - a night run's end: its report line.
- **Replies.** Text typed in an app's topic goes to that app's tmux session (`bull open --tmux`).
  Allowed: plain text, `/clear`, `/bull:resume`, `/bull:status`; anything else is refused with the
  allowed list. Only the owner's account is accepted; other senders are ignored. A reply to a busy
  session waits until it is idle (the relay says "queued"), then is typed in. An app with no tmux
  session running gets "not running in tmux: open it with `bull open --tmux`".
- **`/status` in the group's main thread**: one line per registered app (stage, next step, waiting
  or working).
- **Commands**: `bull notify setup` (guided, writes the secrets file and settings),
  `bull notify relay` (foreground; Ctrl-C stops), `bull notify test` (sends a test message to this
  app's topic), `bull notify status` (configured? relay running? outbox length).
- **Failure paths**: no setup → hooks do nothing extra and `bull notify relay` explains how to set
  up; network down → the relay retries and keeps the outbox; a deleted topic → recreated on the
  next message; a bad token → the relay stops with the fix; an outbox entry for an app no longer
  registered → sent to the main thread.
- **Affected**: a new module `notify` (Telegram client, outbox, topic map, secrets, relay); hooks
  (stop and the new notification kind write to the outbox); claude_code (map Claude Code's
  Notification hook); night (outbox entry at the end); cli; appinit (register the new hook).
  Contract change: hooks `HookKind` gains `NOTIFICATION`.
- **Out of scope**: email; a login service for the relay; Keychain storage; approving permission
  prompts from the phone; phone access to the GUI; multiple owners.
