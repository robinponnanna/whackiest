# whackiest

Two small tools for the wHACKiest Brownie Challenge. They help you write commit messages in the challenge format, and they can fill in parts of a README from what is already in the repo.

You need Python 3.9 or newer. There are no extra packages to install. A language model is optional: without one, both tools still work from simple rules.

## What it does

**Commit hooks.** When you commit, the tool looks at the files you staged and suggests a message like `unbreak: retry API calls on timeout`. A second hook refuses the commit if the message does not match the format.

**README filler.** `whack-readme` writes a README from the files in a project. It only replaces blocks it owns, marked `<!-- whack:start id=... -->`. Text you wrote yourself is left alone.

### Commit prefixes

Every subject line must look like `<prefix>: <description>` and stay within 72 characters.

| Prefix | Use it for |
|---|---|
| `whack` | New features |
| `unbreak` | Bug fixes |
| `polish` | UI and UX |
| `brainwave` | AI and ML |
| `experiment` | Experiments and prototypes |
| `blueprint` | Architecture and refactoring |
| `scribble` | Documentation |
| `tune` | Performance |
| `checkpoint` | Tests |

`Merge`, `Revert`, `fixup!`, `squash!`, and `amend!` messages are allowed as they are.

## Install

```bash
pip install -e .
```

That adds three commands: `whack-suggest`, `whack-lint`, and `whack-readme`.

## Use the commit hooks

The hooks run inside git, so install them in the repo whose commits you want checked. After `pip install -e .`, add this `.pre-commit-config.yaml` (it calls the commands already on your `PATH`):

```yaml
repos:
  - repo: local
    hooks:
      - id: whack-suggest
        name: wHACKiest commit suggester
        entry: whack-suggest
        language: system
        stages: [prepare-commit-msg]
        always_run: true
      - id: whack-lint
        name: wHACKiest commit lint
        entry: whack-lint
        language: system
        stages: [commit-msg]
        always_run: true
```

Then:

```bash
pre-commit install --hook-type prepare-commit-msg --hook-type commit-msg
git add -p
git commit
```

On `git commit` (with no `-m`), you get a short menu:

```text
  wHACKiest commit suggestion
   [1] unbreak: retry API calls on timeout   <- best match (80%)
   [2] whack: add request retry
   [Enter] accept  [1-2] pick  [e] edit  [s] skip >
```

- **Enter** uses option 1.
- **1–4** picks another suggestion.
- **e** lets you type your own message. It must still match the format.
- **s** leaves the message file untouched.

If the staged files look like more than one kind of change, the menu says so. Split them with `git add -p` and commit each part on its own.

`git commit -m "..."` skips the suggestion (you already wrote the message) but the lint hook still checks the line. A bad message stops the commit. The suggestion hook never stops a commit: if something breaks, it skips itself and git continues.

The file `.pre-commit-config.yaml` in this repo is the version you copy into another project after this package is published on GitHub. Replace `YOUR_USER` and `v0.1.0` with your repo and tag. Until then, use the `repo: local` config above.

## Use the README generator

Preview without writing the file:

```bash
whack-readme --root . --dry-run
```

Write `README.md` in the current project:

```bash
whack-readme --root .
```

| Flag | What it does |
|---|---|
| `--root` | Project folder to read (default `.`) |
| `--readme` | File to update (default `README.md`) |
| `--problem-statement` | Extra context file (default `PROBLEM_STATEMENT.md`) |
| `--dry-run` | Print the result, do not save it |
| `--force` | Regenerate even if nothing changed |

On GitHub, the example workflow in `.github/workflows/readme.yml` runs `readme_action` and opens a pull request when the README changes. Point `uses:` at your published `readme_action` instead of `./readme_action` when you add it to another repo.

## Add a language model (optional)

Without a model, the commit prefix comes from file names, keywords, and the branch name, and the description is a short template. A model reads the diff and writes the description. Keys, `.env` files, and tokens are removed from the text before it is sent.

Pick one:

```bash
# Google Gemini, Groq, or OpenAI: set the key and the provider is chosen for you
export GEMINI_API_KEY=...

# A model running on your machine with Ollama. No key.
export WHACK_LLM_PROVIDER=ollama
export WHACK_LLM_MODEL=gemma3:270m
# only if Ollama is not on the default port:
# export WHACK_LLM_BASE_URL=http://localhost:11434/v1
```

Default models are Gemini `gemini-2.0-flash`, Groq `llama-3.3-70b-versatile`, OpenAI `gpt-4o-mini`, and Ollama `qwen2.5-coder:7b`. Override any of them with `WHACK_LLM_MODEL`.

Other switches:

| Variable | Effect |
|---|---|
| `WHACK_NO_PROMPT=1` | Write the top suggestion and do not ask |
| `WHACK_SKIP=1` | Do not suggest a message |
| `WHACK_DEBUG=1` | Print model errors instead of failing quietly |

If the model is down or its reply is not usable, the hook keeps the rule-based message.

## Tests

```bash
python tests/test_hooks.py && python tests/test_readme.py
```

<!-- whack:start id=config -->
## Configuration

Relevant files:

- `.pre-commit-config.yaml`
- `.pre-commit-hooks.yaml`
- `pyproject.toml`
- `readme_action/action.yml`
<!-- whack:end id=config -->

<!-- whack:start id=stack -->
## Tech Stack

- Python (9 files)
<!-- whack:end id=stack -->

<!-- whack:start id=structure -->
## Project Structure

```
readme_action/
tests/
whackiest/
.pre-commit-config.yaml
.pre-commit-hooks.yaml
LICENSE
pyproject.toml
```
<!-- whack:end id=structure -->

<!-- whack:inputs=5ff8060ea0b858eb -->
