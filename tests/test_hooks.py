import io
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from whackiest import lint
from whackiest.classifier import classify, template_description
from whackiest.diff import FileChange, parse_patch
from whackiest.suggest import build_options, review


def fc(path, added=(), removed=(), status="M", sim=0):
    return FileChange(path=path, status=status, similarity=sim, added=len(added), deleted=len(removed),
                      added_lines=list(added), removed_lines=list(removed))


def test_docs_only():
    r = classify([fc("README.md", ["line"] * 10)])
    assert r.primary == "scribble" and not r.ambiguous


def test_tests_only():
    assert classify([fc("tests/test_api.py", ["assert x"] * 8, status="A")]).primary == "checkpoint"


def test_new_feature():
    lines = ["@app.get('/login')", "def login():", "    return 1"] * 4
    assert classify([fc("app/routes.py", lines, status="A")]).primary == "whack"


def test_small_fix():
    r = classify([fc("api/client.py", ["    if resp is None:", "        return retry()"], ["    return resp"])])
    assert r.primary == "unbreak"


def test_ml():
    assert classify([fc("train.py", ["import torch", "model.fit(x)"], status="A")]).primary == "brainwave"


def test_css_polish():
    assert classify([fc("styles/dash.css", [".a{margin:0}"] * 6, [".a{margin:4px}"] * 6)]).primary == "polish"


def test_rename_blueprint():
    assert classify([fc("src/core/db.py", status="R", sim=100)]).primary == "blueprint"


def test_branch_hint_breaks_tie():
    lines = ["x = 1"] * 4
    assert classify([fc("util.py", lines, ["x = 0"] * 4)], branch="fix/login-crash").primary == "unbreak"


def test_mixed_changes_flagged():
    doc = fc("docs/guide.md", ["text"] * 20)
    feat = fc("app/routes.py", ["@app.get('/x')", "def x():", "    return 1"] * 4, status="A")
    r = classify([doc, feat])
    assert r.mixed == ["scribble"], r


def test_lockfile_only_is_ambiguous_not_crash():
    assert classify([fc("package-lock.json", ["x"] * 50)]).ambiguous


def test_description_is_short_and_lowercase():
    d = template_description("whack", [fc("a.py", ["def handle_google_login():"], status="A")])
    assert d == "add handle google login" and len(d) <= 60


def test_parse_patch_handles_dashes_in_content():
    patch = ("diff --git a/a.sql b/a.sql\nnew file mode 100644\n--- /dev/null\n+++ b/a.sql\n@@ -0,0 +1,2 @@\n"
             "+-- comment\n+select 1;\n")
    f = parse_patch(patch)[0]
    assert f.status == "A" and f.added == 2 and f.path == "a.sql"


def test_lint():
    assert lint.check("whack: add google login\n\n# comment") is None
    assert lint.check("Merge branch 'x'") is None
    assert lint.check("added stuff") is not None
    assert lint.check("whack:nospace") is not None
    assert lint.check("# only comments\nunbreak(api): fix timeout") is None
    assert lint.check("whack: " + "x" * 80) is not None


def test_review_flow():
    ch = [fc("docs/guide.md", ["t"] * 20), fc("app/routes.py", ["@app.get('/x')", "def x():", "    return 1"] * 4, status="A")]
    res = classify(ch)
    opts = build_options(ch, res, None)
    assert len(opts) >= 2
    assert [c for c, _ in opts][:2] == ["whack", "scribble"]
    assert "route" not in opts[1][1], opts  # docs option must not mention code files
    out = io.StringIO()
    assert review(opts, res, io.StringIO("\n"), out) == f"{opts[0][0]}: {opts[0][1]}"
    assert "git add -p" in out.getvalue()
    assert review(opts, res, io.StringIO("2\n"), io.StringIO()) == f"{opts[1][0]}: {opts[1][1]}"
    assert review(opts, res, io.StringIO("e\nbad msg\ne\npolish: tidy nav\n"), io.StringIO()) == "polish: tidy nav"
    assert review(opts, res, io.StringIO("s\n"), io.StringIO()) is None


def test_hook_end_to_end_no_tty():
    env = {**os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), ".."), "WHACK_NO_PROMPT": "1"}
    env.pop("GEMINI_API_KEY", None)
    with tempfile.TemporaryDirectory() as d:
        def sh(*a, **kw):
            return subprocess.run(a, cwd=d, env=env, capture_output=True, text=True, **kw)
        sh("git", "init", "-q")
        sh("git", "config", "user.email", "a@b.c")
        sh("git", "config", "user.name", "t")
        open(os.path.join(d, "app.py"), "w").write("def a():\n    return 1\n")
        sh("git", "add", ".")
        sh("git", "commit", "-qm", "init")
        open(os.path.join(d, "app.py"), "a").write("\ndef export_report():\n    return 2\n")
        open(os.path.join(d, "README.md"), "w").write("hi\n")
        sh("git", "add", ".")
        msg = os.path.join(d, "MSG")
        open(msg, "w").write("# Please enter the commit message\n")
        p = sh(sys.executable, "-m", "whackiest.suggest", msg)
        assert p.returncode == 0, p.stderr
        first = open(msg).read().splitlines()[0]
        assert lint.check(first) is None, first
        # -m commits are left untouched
        open(msg, "w").write("mine\n")
        sh(sys.executable, "-m", "whackiest.suggest", msg, "message")
        assert open(msg).read() == "mine\n"


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print("FAIL", name, repr(e))
    sys.exit(1 if fails else 0)
