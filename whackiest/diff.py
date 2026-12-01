"""Read and parse the staged diff."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from typing import List

SKIP_FILES = re.compile(
    r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|Cargo\.lock|Pipfile\.lock|go\.sum|uv\.lock)$"
    r"|\.(min\.js|map|png|jpe?g|gif|ico|woff2?|pdf|zip)$"
)
SECRET_FILES = re.compile(r"(^|/)\.env(\..*)?$|\.(pem|key|p12|pfx)$")


@dataclass
class FileChange:
    path: str
    old_path: str = ""
    status: str = "M"  # A(dded) M(odified) D(eleted) R(enamed)
    similarity: int = 0
    added: int = 0
    deleted: int = 0
    binary: bool = False
    added_lines: List[str] = field(default_factory=list)
    removed_lines: List[str] = field(default_factory=list)
    patch: str = ""


def git(*args: str) -> str:
    try:
        p = subprocess.run(["git", *args], capture_output=True, text=True, errors="replace")
    except OSError:
        return ""
    return p.stdout


def parse_patch(text: str) -> List[FileChange]:
    files: List[FileChange] = []
    cur = None
    in_hunk = False
    buf: List[str] = []
    for line in text.splitlines():
        if line.startswith("diff --git "):
            if cur is not None:
                cur.patch = "\n".join(buf)
            m = re.match(r"diff --git a/(.*) b/(.*)$", line)
            old, new = (m.group(1), m.group(2)) if m else ("", line[11:])
            cur = FileChange(path=new, old_path=old)
            files.append(cur)
            in_hunk, buf = False, []
            continue
        if cur is None:
            continue
        if line.startswith("@@"):
            in_hunk = True
            buf.append(line)
        elif not in_hunk:  # extended header lines
            if line.startswith("new file mode"):
                cur.status = "A"
            elif line.startswith("deleted file mode"):
                cur.status = "D"
            elif line.startswith("rename from"):
                cur.status = "R"
            elif line.startswith("similarity index"):
                cur.similarity = int(re.sub(r"\D", "", line) or 0)
            elif line.startswith(("Binary files", "GIT binary patch")):
                cur.binary = True
        elif line.startswith("+"):
            cur.added += 1
            cur.added_lines.append(line[1:])
            buf.append(line)
        elif line.startswith("-"):
            cur.deleted += 1
            cur.removed_lines.append(line[1:])
            buf.append(line)
        elif not line.startswith("\\"):
            buf.append(line)
    if cur is not None:
        cur.patch = "\n".join(buf)
    return files


def staged_changes() -> List[FileChange]:
    return parse_patch(
        git("diff", "--cached", "-M", "-U1", "--no-color", "--no-ext-diff",
            "--src-prefix=a/", "--dst-prefix=b/")
    )


def current_branch() -> str:
    return git("rev-parse", "--abbrev-ref", "HEAD").strip()
