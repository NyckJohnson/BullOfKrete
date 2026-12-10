# Leaner context

## Idea

cut what the orchestrator loads and reads — archive old decisions-log entries out of the memo, trim module blocks (old Changes lines, long specs), a way to read one memo section instead of the whole memo, and move adoption/interfaces/night text out of orchestrator.md into the commands that use it

## Discussion notes

- Measured 2026-12-10: orchestrator.md 28.5 KB (~7k tokens, every session); docs/outline.md 453 KB
  (~113k tokens): Modules 278 KB (largest blocks: status 32 KB, plugin_text 23 KB, gates 22 KB,
  night 19 KB, mergequeue 18 KB, features 17 KB), Decisions log 101 KB, User journeys 32 KB.

## Agreed scope
