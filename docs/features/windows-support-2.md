# Windows support

## Idea

run bull natively on Windows. Replace process-group handling (killpg/SIGTERM/SIGKILL in foundation's runner and the stacks' serve.py) with a Windows equivalent; resolve .cmd tools such as npm through shutil.which; make the merge guard refuse shell commands it cannot parse (fail closed); bull open without os.execvp; user config and app registry under %APPDATA%; retry atomic replace on locked files; contract snapshots safe from line-ending conversion. tmux stays WSL-only; the iOS stack stays macOS-only. Needs Windows CI to verify. Interim: document WSL as the Windows route.

## Discussion notes

## Agreed scope
