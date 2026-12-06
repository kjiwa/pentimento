"""Error reporting shared by the parser and the command handlers."""

from __future__ import annotations

import sys


class UsageError(Exception):
    """Invalid arguments found after parsing; `main` reports it as a usage error."""


def report(message: str) -> None:
    print(f"pentimento: {message}", file=sys.stderr)
