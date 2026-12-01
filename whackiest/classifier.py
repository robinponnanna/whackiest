"""Rule-based classifier: staged changes -> wHACKiest category (+ offline description)."""
from __future__ import annotations

import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from .diff import SKIP_FILES, FileChange

DOC_EXT = {".md", ".mdx", ".rst", ".txt", ".adoc"}
DOC_NAMES = ("README", "CHANGELOG", "CONTRIBUTING", "LICENSE", "CODE_OF_CONDUCT")
STYLE_EXT = {".css", ".scss", ".sass", ".less", ".styl", ".svg"}
UI_EXT = {".html", ".jsx", ".tsx", ".vue", ".svelte"}
MODEL_EXT = {".pt", ".pth", ".onnx", ".h5", ".pkl", ".joblib", ".safetensors", ".ckpt", ".tflite"}
CODE_EXT = {".py", ".js", ".ts", ".java", ".kt", ".go", ".rs", ".rb", ".php", ".c", ".cc", ".cpp",
            ".h", ".hpp", ".cs", ".swift", ".dart", ".sol", ".ino", ".sh"} | UI_EXT

TEST_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$", re.I)
EXPERIMENT_RE = re.compile(
    r"(^|/)(experiments?|scratch|sandbox|playground|prototypes?|poc|spikes?)/|(^|/)(proto|tmp|spike)[^/]*$", re.I)
ML_IMPORT_RE = re.compile(
    r"\b(import|from|require|use)\b.*\b(torch|tensorflow|keras|sklearn|transformers|xgboost|lightgbm|onnx|"
    r"langchain|openai|anthropic|sentence_transformers|tflite|candle|tch)\b", re.I)
ML_WORD_RE = re.compile(
    r"\b(model\.(fit|predict|train)|epochs?|train_test_split|embeddings?|inference|fine[-_ ]?tun\w*|dataloader|loss\.backward)\b", re.I)
PERF_RE = re.compile(
    r"\b(lru_cache|cache[sd]?|memoi[sz]\w*|batch(ing)?|vectori[sz]\w*|parallel\w*|concurren\w*|lazy|debounce|"
    r"throttle|optimi[sz]\w*|speed ?up|prefetch|perf\w*)\b", re.I)
FIX_RE = re.compile(
    r"\b(fix(es|ed)?|bug|hotfix|workaround|regression|retry|timeout|try|except|catch|raise|throw)\b"
    r"|\bis (not )?None\b|[!=]= null|\?\.", re.I)
NEWDEF_RE = re.compile(
    r"^\s*(def |class |async def |function |export (default )?(async )?(function|class|const) |pub (async )?fn |fn |func |"
    r"@(app|router|bp)\.(get|post|put|delete|route|patch)|(app|router)\.(get|post|put|delete|patch)\()")
STYLE_LINE_RE = re.compile(
    r"className|style=|\bcolor\b|margin|padding|font|flex|grid|tailwind|border|background|:hover|@media|rgba?\(|#[0-9a-f]{3,8}\b", re.I)
SYMBOL_RE = re.compile(r"\b(?:def|class|function|fn|func|struct|interface)\s+([A-Za-z_][A-Za-z0-9_]*)")

BRANCH_HINTS = [
    (re.compile(r"^(fix|bugfix|hotfix)[/-]"), "unbreak"),
    (re.compile(r"^feat(ure)?[/-]"), "whack"),
    (re.compile(r"^docs?[/-]"), "scribble"),
    (re.compile(r"^(refactor|arch)[/-]"), "blueprint"),
    (re.compile(r"^(perf|tune)[/-]"), "tune"),
    (re.compile(r"^tests?[/-]"), "checkpoint"),
    (re.compile(r"^(exp|experiment)[/-]"), "experiment"),
    (re.compile(r"^(ui|ux|style)[/-]"), "polish"),
    (re.compile(r"^(ml|ai|model)[/-]"), "brainwave"),
]

VERBS = {"whack": "add", "unbreak": "fix", "polish": "improve", "brainwave": "add", "experiment": "try",
         "blueprint": "refactor", "scribble": "update", "tune": "optimize", "checkpoint": "add tests for"}


@dataclass
class Classification:
    ranking: List[Tuple[str, float]]
    primary: str
    confidence: float
    ambiguous: bool
    mixed: List[str] = field(default_factory=list)


def score_file(f: FileChange) -> Dict[str, float]:
    s: Dict[str, float] = defaultdict(float)
    path, base = f.path, os.path.basename(f.path)
    ext = os.path.splitext(path)[1].lower()
    w = min(max(f.added + f.deleted, 1), 150) ** 0.7  # damp very large files
    added = f.added_lines
    body = "\n".join(added)

    if ext in DOC_EXT or path.lower().startswith(("docs/", "doc/")) or base.upper().startswith(DOC_NAMES):
        s["scribble"] += w * 1.5
        return s
    if TEST_RE.search(path):
        s["checkpoint"] += w * 1.5
        return s
    if ext == ".ipynb" or EXPERIMENT_RE.search(path):
        s["experiment"] += w * 1.5
        return s
    if ext in MODEL_EXT:
        s["brainwave"] += max(w, 4) * 1.5
        return s
    if f.status == "R" and f.similarity >= 70:  # pure move/rename -> structure change
        s["blueprint"] += max(w, 4) * 1.5
        return s
    if ext in STYLE_EXT:
        s["polish"] += w * 1.5
        return s
    if ext not in CODE_EXT and f.status == "M":  # config, manifests, CI...
        s["blueprint"] += w * 0.6
        return s

    new_defs = sum(1 for l in added if NEWDEF_RE.match(l))
    if ML_IMPORT_RE.search(body) or ML_WORD_RE.search(body):
        s["brainwave"] += w * 1.2
    if ext in UI_EXT and added:
        hits = sum(1 for l in added if STYLE_LINE_RE.search(l))
        if hits / len(added) >= 0.5 and new_defs == 0:
            s["polish"] += w * 1.3
    if PERF_RE.search(body):
        s["tune"] += w * 0.9
    if f.status == "A":
        s["whack"] += w * 1.2 + 4 * new_defs
    elif f.status == "D":
        s["blueprint"] += w * 0.5
    else:
        s["whack"] += 3 * new_defs
        small = f.added + f.deleted <= 30
        if small and FIX_RE.search(body):
            s["unbreak"] += w * 1.1
        if small and f.added and f.deleted:
            s["unbreak"] += w * 0.4
        if f.added >= 10 and f.deleted >= 10 and 0.6 <= f.added / f.deleted <= 1.6 and new_defs == 0:
            s["blueprint"] += w * 0.6
    return s


def classify(changes: List[FileChange], branch: str = "") -> Classification:
    total: Dict[str, float] = defaultdict(float)
    for f in changes:
        ext = os.path.splitext(f.path)[1].lower()
        if SKIP_FILES.search(f.path) or (f.binary and ext not in MODEL_EXT):
            continue
        for k, v in score_file(f).items():
            total[k] += v
    for pat, cat in BRANCH_HINTS:
        if pat.match(branch.lower()):
            total[cat] += max(3.0, 0.2 * sum(total.values()))
    if not total:  # e.g. lockfile-only commit
        return Classification([("whack", 1.0)], "whack", 0.0, True)
    s = sum(total.values())
    ranking = sorted(((k, v / s) for k, v in total.items()), key=lambda x: -x[1])
    primary, top = ranking[0]
    second = ranking[1][1] if len(ranking) > 1 else 0.0
    ambiguous = top < 0.5 or (second > 0 and top / second < 1.5)
    mixed = [c for c, share in ranking[1:] if share >= 0.2]
    return Classification(ranking, primary, top, ambiguous, mixed)


# ---------- offline description (used when no LLM is reachable) ----------

def humanize(name: str) -> str:
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return re.sub(r"[_\-.]+", " ", name).strip().lower()


def clean_description(desc: str, limit: int = 60) -> str:
    desc = re.sub(r"^\w+(\([^)]*\))?:\s*", "", desc.strip())  # drop accidental "type:" prefix
    desc = desc.rstrip(". ").strip()
    if desc:
        desc = desc[0].lower() + desc[1:]
    if len(desc) > limit:
        desc = desc[:limit].rsplit(" ", 1)[0]
    return desc


def template_description(cat: str, changes: List[FileChange]) -> str:
    files = [f for f in changes if not SKIP_FILES.search(f.path)] or changes
    relevant = [f for f in files if score_file(f).get(cat, 0) > 0]  # only describe files that belong to this category
    files = relevant or files
    symbols: List[str] = []
    for f in files:
        for l in f.added_lines:
            m = SYMBOL_RE.search(l)
            if m and not m.group(1).startswith("__") and m.group(1) not in symbols:
                symbols.append(m.group(1))
    stems: List[str] = []
    for f in files:
        stem = os.path.splitext(os.path.basename(f.path))[0]
        stem = re.sub(r"^test_|_test$|\.test$|\.spec$", "", stem)
        if stem and stem not in stems:
            stems.append(stem)
    pool = symbols if (symbols and cat not in ("checkpoint", "scribble")) else stems
    pool = [humanize(p) for p in pool] or ["project"]
    if len(pool) == 1:
        subject = pool[0]
    elif len(pool) == 2:
        subject = f"{pool[0]} and {pool[1]}"
    else:
        subject = f"{pool[0]} and related changes"
    return clean_description(f"{VERBS[cat]} {subject}")
