# Help lists --tmux

## Idea

bull help shows 'bull open [path] [--print-command] [-- <provider args>]' without --tmux, though bull open --help and the memo's command table (docs/outline.md:241) list it. Fix the line in src/bull/Modules/cli/help.py:13 to match the memo.

## Discussion notes

- 2026-12-02: found while reviewing the README. `bull open --help` (argparse) and the memo's
  Commands table list `--tmux`; only `bull help`'s hand-written line (cli/help.py) leaves it out.
  Checked the other `bull help` lines against the Commands table: no other option is missing.
- No journey, screen, contract or interface changes. The provider-neutral `<provider args>` wording
  stays (the memo table's `<claude args>` is the table's own wording).

## Agreed scope

- cli/help.py: the `open` line reads `bull open [path] [--tmux] [--print-command] [-- <provider args>]`
  (option order as in the Commands table).
- A test in tests/cli/test_help.py checks `bull help` mentions `--tmux`.
- Out of scope: generating `bull help` from the argparse definitions (would stop such drift for
  good; a separate idea if wanted).
