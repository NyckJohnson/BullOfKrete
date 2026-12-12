"""notify.json and the bot token file (feature phone-notifications)."""

from __future__ import annotations

from bull.Modules.foundation.Contracts import Files, Layouts


class NotifyStore:
    """Reads and writes `<user config dir>/notify.json` and `notify-token` (0600).

    The memo names the construction only; the code-writer adds its methods.
    """

    def __init__(self, layouts: Layouts, files: Files) -> None:
        self._layouts = layouts
        self._files = files
