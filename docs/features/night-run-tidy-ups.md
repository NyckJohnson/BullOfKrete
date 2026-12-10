# Night-run tidy-ups

## Idea

one reader for night.json instead of three (runner, schedule, report); night report --json's path field holds a real path; night's runner tells an unset night.after_merge apart without matching the settings error text (or a settings test pins that wording)

From the first real night run (2026-12-10):
- the morning report shows an empty "Fixed" heading above "Fix sessions used: 1";
- a line of the session's last message is repeated after "Session: finished";
- `bull queue fix` printed "feature night-run is still active" although it had done its work;
- `bull night ask` left the reopened unit (status commit) and the fix branch on the feature branch,
  instead of putting the branch back unchanged.
Also: `describe_error` is duplicated in cli, hooks and appinit.

## Discussion notes

## Agreed scope
