import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from whackiest import readme_gen


def make(files):
    d = tempfile.mkdtemp()
    for rel, text in files.items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(text)
    return d


ML = {"PROBLEM_STATEMENT.md": "Detect fraud with machine learning.", "requirements.txt": "torch\n",
      "data/x.csv": "", "src/train.py": "import torch\n", "src/evaluate.py": "def metrics(): pass\n"}


def titles(d):
    return re.findall(r"^## (.+)$", open(os.path.join(d, "README.md")).read(), re.M)


def run(d, *extra):
    os.environ.pop("GITHUB_OUTPUT", None)
    return readme_gen.main(["--root", d, *extra])


def test_sections_follow_project_type():
    ml = make(ML)
    run(ml)
    t = titles(ml)
    assert "Datasets" in t and "Training" in t and "Evaluation Metrics" in t
    cli = make({"PROBLEM_STATEMENT.md": "A command line tool.", "Cargo.toml": '[package]\nname="x"\n[dependencies]\nclap="4"\n',
                "src/main.rs": "use clap::Parser;\n"})
    run(cli)
    t = titles(cli)
    assert "Commands" in t and "Datasets" not in t


def test_no_placeholder_sections():
    d = make({"PROBLEM_STATEMENT.md": "Detect fraud with machine learning.", "requirements.txt": "torch\n"})
    run(d)
    text = open(os.path.join(d, "README.md")).read()
    assert "Training" not in text and "TODO" not in text  # no evidence -> no section


def test_human_content_preserved_and_idempotent():
    d = make({**ML, "README.md": "# Mine\n\nKeep me.\n\n## Installation\n\nmake setup\n"})
    run(d)
    first = open(os.path.join(d, "README.md")).read()
    assert "Keep me." in first and "make setup" in first and first.count("## Installation") == 1
    run(d)
    assert open(os.path.join(d, "README.md")).read() == first  # unchanged inputs -> no rewrite
    open(os.path.join(d, "data/y.csv"), "w").write("")
    run(d)
    second = open(os.path.join(d, "README.md")).read()
    assert "y.csv" in second and "Keep me." in second and second.count("whack:start id=data") == 1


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
