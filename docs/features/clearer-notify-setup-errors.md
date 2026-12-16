# Clearer notify setup errors

## Idea

bull notify setup ignores group messages it can't use without saying why, then times out with 'no message reached the bot in 5 minutes'. Seen 2026-12-16: the bot received a message from an ordinary group (Topics off, chat type 'group'), which setup skipped silently. Setup should name the real cause when it sees an unusable message, e.g. 'your group BullOfKrete doesn't have Topics on: open the group, Edit, turn on Topics (on some apps it appears only after setting Chat history for new members to Visible), then send another message', and keep waiting rather than timing out. Also: a message from a bot or a private chat with the bot gets its own hint; the setup steps should mention that commands needing typed input (the token) must run in a terminal, not from Claude Code's ! prompt.

## Discussion notes

## Agreed scope
