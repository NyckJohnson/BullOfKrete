# Windows support

## Idea

Hooks, paths and git behave differently on Windows. v2.0 avoided needless POSIX-only assumptions.

## Discussion notes

- 2026-11-28: survey of what Windows needs (from a look at the code, not yet discussed):
  process-group handling (`killpg`/SIGTERM/SIGKILL in foundation's runner and the stacks'
  `serve.py`) needs a Windows equivalent (new process group plus `taskkill /T`, or a Job Object);
  `.cmd` tools such as npm must be resolved with `shutil.which`, since argument-list `subprocess`
  won't find them; the merge guard parses sh/bash/zsh command strings, so a command it can't parse
  (e.g. PowerShell) must be refused, not allowed; `bull open` uses `os.execvp`, which on Windows
  returns to the shell, so it needs a subprocess that passes the exit code back; user config and
  app registry under `%APPDATA%`; retry atomic replace when another program holds the file;
  contract snapshots safe from git's line-ending conversion; audit `as_posix` uses, drive letters
  and case-insensitive paths. tmux stays WSL-only; the iOS stack stays macOS-only. The suite
  (8,111 tests) has never run on Windows and many fixtures assume POSIX, so this needs Windows CI.
  Interim: document WSL as the Windows route (Linux is already supported).

## Agreed scope
