"""Generate / update a project-specific README from the repo contents + hackathon problem statement.

Pipeline: scan -> profile (category, tech) -> section plan by project type -> generate (LLM, or offline
evidence-only fallback) -> marker-based merge that preserves human-written sections.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from typing import Dict, List, Tuple
from urllib.parse import quote

from . import llm

IGNORE_DIRS = {"node_modules", "venv", "env", "dist", "build", "target", "__pycache__", "vendor", "coverage"}
EXT_LANG = {".py": "Python", ".js": "JavaScript", ".ts": "TypeScript", ".jsx": "JavaScript", ".tsx": "TypeScript",
            ".rs": "Rust", ".go": "Go", ".java": "Java", ".kt": "Kotlin", ".c": "C", ".cpp": "C++", ".h": "C",
            ".cs": "C#", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".dart": "Dart", ".sol": "Solidity",
            ".ino": "Arduino C++", ".ipynb": "Jupyter Notebook", ".html": "HTML", ".css": "CSS", ".vue": "Vue",
            ".svelte": "Svelte"}
MANIFESTS = ["package.json", "requirements.txt", "pyproject.toml", "Cargo.toml", "go.mod", "pom.xml",
             "build.gradle", "pubspec.yaml", "composer.json", "Dockerfile", "docker-compose.yml", ".env.example",
             "Makefile"]
ENTRY = re.compile(r"(^|/)(main|app|index|server|cli|__main__|lib|train|predict|inference|api)\."
                   r"(py|js|ts|jsx|tsx|rs|go|java|kt|c|cpp|dart|ino|sol)$")

TECH = {
    "React": r'"react"', "Next.js": r'"next"', "Vue": r'"vue"', "Svelte": r'"svelte"', "Express": r'"express"',
    "Tailwind CSS": r"tailwind", "FastAPI": r"\bfastapi\b", "Flask": r"\bflask\b", "Django": r"\bdjango\b",
    "PyTorch": r"\btorch\b", "TensorFlow": r"tensorflow", "scikit-learn": r"scikit-learn|sklearn",
    "Transformers": r"\btransformers\b", "Pandas": r"\bpandas\b", "Rust": r"cargo\.toml", "Go": r"go\.mod",
    "Docker": r"dockerfile|docker-compose", "PostgreSQL": r"psycopg|postgres|\"pg\"", "MongoDB": r"mongo",
    "Firebase": r"firebase", "Stripe": r"stripe", "Flutter": r"pubspec\.yaml", "Solidity": r"\.sol\b",
    "MQTT": r"mqtt",
}
CATEGORY = {
    "ai_ml": r"torch|tensorflow|keras|sklearn|scikit-learn|transformers|xgboost|lightgbm|langchain|openai|"
             r"machine learning|neural|\.ipynb|\.onnx|train\w*\.py|dataset|classifier",
    "fintech": r"stripe|razorpay|paypal|plaid|\bupi\b|ledger|transaction|payment|wallet|invoice|\bkyc\b|"
               r"banking|\bloan|fintech",
    "web_app": r"\"react\"|\"next\"|\"vue\"|svelte|\bexpress\b|\bflask\b|\bfastapi\b|\bdjango\b|\.html|\.jsx|\.tsx|"
               r"pages/|components/",
    "dev_tool": r"\bcli\b|command[- ]line|argparse|\bclick\b|typer|\bclap\b|cobra|commander|yargs|pre-commit-hooks|action\.yml|"
                r"\bplugin",
    "iot_embedded": r"arduino|esp32|raspberry|embedded|firmware|mqtt|can bus|\.ino\b|no_std|automotive",
    "mobile": r"flutter|react-native|pubspec|android|kotlin|swift",
    "web3": r"solidity|hardhat|web3|ethers|smart contract|\.sol\b",
}
PLANS: Dict[str, List[Tuple[str, str]]] = {
    "ai_ml": [("problem", "Problem & Approach"), ("data", "Datasets"), ("model", "Model Architecture"),
              ("training", "Training"), ("evaluation", "Evaluation Metrics"), ("inference", "Inference & Usage")],
    "fintech": [("usecase", "Financial Use Case"), ("txflow", "Transaction Workflow"),
                ("security", "Security & Compliance"), ("api", "API & Integrations")],
    "web_app": [("features", "Features"), ("architecture", "Architecture"), ("install", "Installation"),
                ("usage", "Usage")],
    "dev_tool": [("install", "Installation"), ("commands", "Commands"), ("config", "Configuration"),
                 ("integrations", "Integrations")],
    "iot_embedded": [("hardware", "Hardware & Setup"), ("firmware", "Firmware & Architecture"),
                     ("flashing", "Build & Flash"), ("protocols", "Protocols & Data Flow")],
    "mobile": [("features", "Features"), ("architecture", "Architecture"), ("install", "Build & Run")],
    "web3": [("contracts", "Smart Contracts"), ("flow", "On-chain Workflow"), ("security", "Security Considerations"),
             ("deploy", "Deployment")],
    "general": [("features", "Key Features"), ("install", "Installation"), ("usage", "Usage")],
}
COMMON = [("install", "Installation"), ("usage", "Usage")]  # every project needs these
TAIL = [("stack", "Tech Stack"), ("structure", "Project Structure")]
EVIDENCE = {
    "data": r"(^|/)(data|datasets?)/", "model": r"\.(pt|pth|onnx|h5|pkl|safetensors|ckpt)$|(^|/)models?/",
    "training": r"train", "evaluation": r"eval|metric|benchmark", "inference": r"infer|predict|serve",
    "api": r"(^|/)(api|routes?|controllers?)/", "txflow": r"payment|transaction|checkout|ledger|order",
    "security": r"auth|crypto|jwt|secur", "contracts": r"\.sol$", "commands": r"cli|bin/|__main__|main\.(rs|go|py)",
    "config": r"config|\.env\.example|\.toml$|\.ya?ml$", "firmware": r"\.(ino|c|h|rs)$",
    "hardware": r"\.(ino|ino)$|pins|schematic", "deploy": r"deploy|migrations?/",
}
SYSTEM = (
    "You write README sections for a software repository. Use ONLY the JSON context provided. "
    "Never invent metrics, benchmark numbers, features, URLs, screenshots or commands that the context does not support. "
    "If the context has no evidence for a section, return an empty string for it. "
    "Write concise, specific markdown with no section heading (the heading is added for you). "
    "For 'architecture', include one ```mermaid flowchart using only components visible in file_tree. "
    "Respond ONLY with JSON: {\"tagline\": \"<one sentence>\", \"sections\": {\"<id>\": \"<markdown>\"}}"
)
HASH_RE = re.compile(r"\n?<!-- whack:inputs=([0-9a-f]+) -->\n?")


def read(path: str, limit: int = 20000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def scan(root: str, statement_path: str, readme_name: str) -> dict:
    files: List[str] = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in IGNORE_DIRS and not d.startswith("."))
        files += [os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/") for f in sorted(fns)]
        if len(files) >= 3000:
            break
    files = [f for f in files if f.lower() != readme_name.lower()]
    langs = Counter(EXT_LANG[e] for e in (os.path.splitext(f)[1].lower() for f in files) if e in EXT_LANG)
    manifests = {n: read(os.path.join(root, n)) for n in MANIFESTS if os.path.isfile(os.path.join(root, n))}
    entry = sorted((f for f in files if ENTRY.search(f)), key=lambda f: (f.count("/"), f))[:6]
    snippets = {f: read(os.path.join(root, f), 2500) for f in entry}
    return {"files": files, "langs": langs, "manifests": manifests, "snippets": snippets,
            "statement": read(os.path.join(root, statement_path), 8000)}


def detect(sc: dict) -> dict:
    blob = ("\n".join(sc["manifests"].values()) + "\n" + "\n".join(sc["files"]) + "\n"
            + "\n".join(sc["snippets"].values())).lower()
    stmt = sc["statement"].lower()
    manifest_blob = "\n".join(sc["manifests"].values()).lower()  # dependencies are strong evidence: count twice
    scores = {c: len(set(re.findall(p, blob))) + len(set(re.findall(p, manifest_blob)))
              + 2 * len(set(re.findall(p, stmt))) for c, p in CATEGORY.items()}
    top = max(scores.values())
    tags = [c for c, v in sorted(scores.items(), key=lambda kv: -kv[1]) if v >= max(2, top * 0.5)] if top >= 2 else []
    tech = [t for t, p in TECH.items() if re.search(p, blob, re.M)]
    return {"scores": scores, "tags": tags or ["general"], "tech": tech}


def project_name(sc: dict, root: str) -> str:
    pj = sc["manifests"].get("package.json")
    if pj:
        try:
            n = json.loads(pj).get("name")
            if n:
                return n
        except ValueError:
            pass
    for m in ("pyproject.toml", "Cargo.toml"):
        hit = re.search(r'^name\s*=\s*"([^"]+)"', sc["manifests"].get(m, ""), re.M)
        if hit:
            return hit.group(1)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    return repo.split("/")[-1] if repo else os.path.basename(os.path.abspath(root))


def plan_sections(tags: List[str]) -> List[Tuple[str, str]]:
    plan, seen = [("overview", "Overview")], {"overview"}
    for t in tags:
        for sid, title in PLANS.get(t, []):
            if sid not in seen:
                plan.append((sid, title))
                seen.add(sid)
    return plan + [s for s in COMMON + TAIL if s[0] not in seen]


# ---------------- offline (evidence-only) generation ----------------

def install_commands(sc: dict, name: str) -> Tuple[List[str], List[str]]:
    m, install, usage = sc["manifests"], [], []
    if ".env.example" in m:
        install.append("cp .env.example .env   # then fill in the values")
    if "package.json" in m:
        install.append("npm install")
        try:
            scripts = json.loads(m["package.json"]).get("scripts", {})
        except ValueError:
            scripts = {}
        usage += [f"npm run {k}" for k in ("dev", "start", "build", "test") if k in scripts]
    if "requirements.txt" in m:
        install.append("pip install -r requirements.txt")
    elif "pyproject.toml" in m:
        install.append("pip install -e .")
    if "Cargo.toml" in m:
        install.append("cargo build --release")
        usage.append("cargo run --release")
    if "go.mod" in m:
        install.append("go build ./...")
    if "Dockerfile" in m:
        install.append(f"docker build -t {name} .")
    return install, usage


def tree_block(files: List[str]) -> str:
    tops: Dict[str, int] = Counter(f.split("/")[0] + ("/" if "/" in f else "") for f in files)
    return "```\n" + "\n".join(f"{k}" for k in sorted(tops, key=lambda k: (not k.endswith("/"), k))[:40]) + "\n```"


def fallback_body(sid: str, sc: dict, det: dict, name: str) -> str:
    files = sc["files"]
    if sid == "overview":
        return sc["statement"].strip()[:1200]
    if sid == "stack":
        known = {t.lower() for t in det["tech"]}
        langs = [f"{l} ({n} files)" for l, n in sc["langs"].most_common(5) if l.lower() not in known]
        return "\n".join(f"- {t}" for t in det["tech"] + langs)
    if sid == "structure":
        return tree_block(files)
    if sid in ("install", "usage"):
        install, usage = install_commands(sc, name)
        cmds = install if sid == "install" else usage
        return "```bash\n" + "\n".join(cmds) + "\n```" if cmds else ""
    pat = EVIDENCE.get(sid)
    hits = [f for f in files if pat and re.search(pat, f, re.I)][:8]
    return "Relevant files:\n\n" + "\n".join(f"- `{h}`" for h in hits) if hits else ""


# ---------------- generation + merge ----------------

def llm_generate(sc: dict, det: dict, plan, name: str) -> dict:
    ctx = {
        "name": name, "project_categories": det["tags"], "problem_statement": sc["statement"][:4000],
        "tech_detected": det["tech"], "languages": dict(sc["langs"]), "file_tree": sc["files"][:150],
        "manifests": {k: v[:2500] for k, v in sc["manifests"].items() if k != ".env.example"},
        "key_files": sc["snippets"], "sections_to_write": [{"id": i, "title": t} for i, t in plan],
    }
    return llm.complete_json(SYSTEM, llm.redact(json.dumps(ctx)), timeout=90) or {}


def block(sid: str, title: str, body: str) -> str:
    return f"<!-- whack:start id={sid} -->\n## {title}\n\n{body.strip()}\n<!-- whack:end id={sid} -->"


def heading_exists(text: str, sid: str, title: str) -> bool:
    for m in re.finditer(r"^#{1,6}\s+(.+?)\s*$", text, re.M):
        h = m.group(1).lower()
        if title.lower() in h or (len(h) > 3 and h in title.lower()) or sid in h:
            return True
    return False


def badges(tech: List[str]) -> str:
    return " ".join(f"![{t}](https://img.shields.io/badge/{quote(t.replace('-', '--').replace(' ', '_'))}-blue)"
                    for t in tech[:6])


def merge(existing: str, name: str, tagline: str, tech: List[str], blocks, digest: str) -> str:
    tag = f"<!-- whack:inputs={digest} -->"
    if not existing.strip():
        head = f"# {name}\n\n" + (f"{tagline}\n\n" if tagline else "") + (badges(tech) + "\n\n" if tech else "")
        return head + "\n\n".join(block(*b) for b in blocks) + f"\n\n{tag}\n"
    text, appended = existing, []
    for sid, title, body in blocks:
        pat = re.compile(re.escape(f"<!-- whack:start id={sid} -->") + r".*?" + re.escape(f"<!-- whack:end id={sid} -->"), re.S)
        if pat.search(text):  # our own block: refresh it
            text = pat.sub(lambda _m, b=block(sid, title, body): b, text)
        elif not heading_exists(text, sid, title):  # human-written sections stay untouched
            appended.append(block(sid, title, body))
    text = HASH_RE.sub("\n", text).rstrip()
    if appended:
        text += "\n\n" + "\n\n".join(appended)
    return text + f"\n\n{tag}\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="wHACKiest README generator")
    ap.add_argument("--root", default=".")
    ap.add_argument("--problem-statement", default="PROBLEM_STATEMENT.md")
    ap.add_argument("--readme", default="README.md")
    ap.add_argument("--force", action="store_true", help="regenerate even if inputs are unchanged")
    ap.add_argument("--dry-run", action="store_true", help="print the README instead of writing it")
    args = ap.parse_args(argv)

    readme_path = os.path.join(args.root, args.readme)
    sc = scan(args.root, args.problem_statement, os.path.basename(args.readme))
    det = detect(sc)
    name = project_name(sc, args.root)
    plan = plan_sections(det["tags"])

    digest = hashlib.sha256(json.dumps(
        [sc["statement"], sc["files"], sc["manifests"], sc["snippets"]], sort_keys=True).encode()).hexdigest()[:16]
    existing = read(readme_path, 200000)
    prev = HASH_RE.search(existing)
    changed, mode = False, "offline"
    if prev and prev.group(1) == digest and not args.force:
        print("README inputs unchanged; nothing to do.")
    else:
        data = llm_generate(sc, det, plan, name) if llm.available() else {}
        mode = "llm" if data.get("sections") else "offline"
        sections = data.get("sections") or {}
        blocks = []
        for sid, title in plan:
            body = str(sections.get(sid) or "").strip() or fallback_body(sid, sc, det, name)
            if body:  # no evidence -> no section (never ship empty placeholders)
                blocks.append((sid, title, body))
        tagline = str(data.get("tagline") or "").strip() or re.split(r"(?<=[.!?])\s", sc["statement"].strip())[0][:200]
        new = merge(existing, name, tagline, det["tech"], blocks, digest)
        if args.dry_run:
            print(new)
        elif new != existing:
            with open(readme_path, "w", encoding="utf-8") as fh:
                fh.write(new)
            changed = True
    print(f"whack-readme: category={'+'.join(det['tags'])} mode={mode} changed={changed}", file=sys.stderr)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
            fh.write(f"changed={'true' if changed else 'false'}\ncategory={det['tags'][0]}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
