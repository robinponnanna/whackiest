"""prepare-commit-msg hook: classify staged changes, suggest a message, let the dev review it."""
from __future__ import annotations

import os
import sys
from typing import List, Optional, Tuple

from . import CATEGORIES, lint, llm
from .classifier import Classification, classify, clean_description, template_description
from .diff import SECRET_FILES, SKIP_FILES, FileChange, current_branch, git, staged_changes

SYSTEM = (
    "You classify git diffs for a commit-message tool. Types: "
    + ", ".join(f"{k} ({v})" for k, v in CATEGORIES.items())
    + ". Return ONLY JSON: {\"type\": \"...\", \"confidence\": 0-1, \"description\": \"<=60 chars, imperative, lowercase\", "
    "\"alternatives\": [{\"type\": \"...\", \"description\": \"...\"}]}. "
    "Describe what actually changed (behaviour), not file names. Never include secrets."
)


def llm_suggest(changes: List[FileChange], result: Classification, branch: str) -> Optional[dict]:
    if not llm.available():
        return None
    parts, budget = [], 6000
    for f in changes:
        head = f"# {f.status} {f.path} (+{f.added} -{f.deleted})"
        if SKIP_FILES.search(f.path) or SECRET_FILES.search(f.path) or f.binary:
            parts.append(head + " [content omitted]")
            continue
        chunk = head + "\n" + f.patch[:1200]
        if budget - len(chunk) < 0:
            parts.append(head + " [truncated]")
            continue
        budget -= len(chunk)
        parts.append(chunk)
    hints = ", ".join(f"{c} {share:.0%}" for c, share in result.ranking[:3])
    user = f"Branch: {branch or 'unknown'}\nHeuristic guess: {hints}\n\n" + llm.redact("\n\n".join(parts))
    return llm.complete_json(SYSTEM, user)


def build_options(changes: List[FileChange], result: Classification, data: Optional[dict]) -> List[Tuple[str, str]]:
    options: List[Tuple[str, str]] = []

    def add(cat, desc):
        desc = clean_description(desc or "")
        if cat in CATEGORIES and desc and all(c != cat for c, _ in options):
            options.append((cat, desc))

    ltype = (data or {}).get("type")
    ldesc = (data or {}).get("description", "")
    if ltype in CATEGORIES and (result.ambiguous or ltype == result.primary):
        add(ltype, ldesc)  # LLM breaks ties
    add(result.primary, ldesc if ltype == result.primary else template_description(result.primary, changes))
    if ltype in CATEGORIES:
        add(ltype, ldesc)
    for alt in ((data or {}).get("alternatives") or [])[:2]:
        if isinstance(alt, dict):
            add(alt.get("type"), alt.get("description"))
    for cat, share in result.ranking[1:3]:
        if share >= 0.15:
            add(cat, template_description(cat, changes))
    return options[:4]


def open_tty():
    """Hooks have no stdin; talk to the terminal directly. Returns (in, out) or None (IDE / CI / no terminal)."""
    try:
        if os.name == "nt":
            return open("CONIN$"), open("CONOUT$", "w")
        return open("/dev/tty"), open("/dev/tty", "w")
    except OSError:
        return None


def review(options, result: Classification, inp, out) -> Optional[str]:
    def say(text):
        out.write(text)
        out.flush()

    say("\n  wHACKiest commit suggestion\n")
    for i, (cat, desc) in enumerate(options, 1):
        tag = f"   <- best match ({result.confidence:.0%})" if i == 1 and result.confidence else ""
        say(f"   [{i}] {cat}: {desc}{tag}\n")
    if result.mixed:
        cats = ", ".join([result.primary] + result.mixed)
        say(f"   ! Mixed changes ({cats}). Consider splitting with `git add -p`.\n")
    while True:
        say("   [Enter] accept  [1-%d] pick  [e] edit  [s] skip > " % len(options))
        ans = inp.readline()
        if ans == "":
            return None
        ans = ans.strip().lower()
        if ans == "":
            return f"{options[0][0]}: {options[0][1]}"
        if ans.isdigit() and 1 <= int(ans) <= len(options):
            c, d = options[int(ans) - 1]
            return f"{c}: {d}"
        if ans == "s":
            return None
        if ans == "e":
            say("   message> ")
            line = inp.readline().strip()
            err = lint.check(line)
            if err:
                say(f"   x {err}\n")
                continue
            return line


def write_message(path: str, message: str) -> None:
    try:
        with open(path, encoding="utf-8") as fh:
            original = fh.read()
    except OSError:
        original = ""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(message + "\n\n" + original if original.strip() else message + "\n")


def _in_rebase() -> bool:
    for d in ("rebase-merge", "rebase-apply"):
        p = git("rev-parse", "--git-path", d).strip()
        if p and os.path.isdir(p):
            return True
    return False


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return 0
    msg_file = argv[0]
    source = os.environ.get("PRE_COMMIT_COMMIT_MSG_SOURCE") or (argv[1] if len(argv) > 1 else "")
    if source in {"message", "merge", "squash", "commit"} or os.environ.get("WHACK_SKIP") or _in_rebase():
        return 0  # user wrote -m / merge / amend / rebase: leave it alone
    try:
        changes = staged_changes()
        if not changes:
            return 0
        branch = current_branch()
        result = classify(changes, branch)
        options = build_options(changes, result, llm_suggest(changes, result, branch))
        message = f"{options[0][0]}: {options[0][1]}"
        tty = None if (os.environ.get("CI") or os.environ.get("WHACK_NO_PROMPT")) else open_tty()
        if tty:
            try:
                chosen = review(options, result, *tty)
            finally:
                for fh in set(tty):
                    fh.close()
            if chosen is None:
                return 0
            message = chosen
        write_message(msg_file, message)
    except Exception as exc:  # noqa: BLE001 - a broken hook makes people use --no-verify
        if os.environ.get("WHACK_DEBUG"):
            raise
        print(f"whack-suggest: skipped ({exc})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
