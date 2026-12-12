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
- Still open: how topics are created for new apps.

## Agreed scope
