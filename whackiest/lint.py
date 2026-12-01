"""commit-msg hook: enforce `<prefix>: <description>`."""
from __future__ import annotations

import re
import sys
from typing import Optional

from . import CATEGORIES

PATTERN = re.compile(r"^(%s)(\([\w./-]+\))?: \S.*$" % "|".join(CATEGORIES))
EXEMPT = ("Merge ", "Revert ", "fixup!", "squash!", "amend!")


def check(message: str) -> Optional[str]:
    """Return an error string, or None if the message is valid."""
    first = next((l for l in message.splitlines() if l.strip() and not l.startswith("#")), "")
    if first.startswith(EXEMPT):
        return None
    if not PATTERN.match(first):
        types = ", ".join(CATEGORIES)
        return (f"Commit message must look like '<prefix>: <description>'.\n"
                f"  prefixes: {types}\n"
                f"  example : unbreak: resolve API timeout issue\n"
                f"  tip     : run `git commit` without -m to get a suggested message")
    if len(first) > 72:
        return f"Subject line is {len(first)} chars; keep it to 72 or fewer."
    return None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return 0
    with open(argv[0], encoding="utf-8", errors="replace") as fh:
        err = check(fh.read())
    if err:
        print(f"\nwhack-lint: {err}\n", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
