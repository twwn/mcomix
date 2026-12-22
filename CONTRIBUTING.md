# Contributing

Bug reports, ideas and pull requests are welcome.

## Set up

[Development](docs/development.md#set-up) has the steps: GTK 4, PyGObject, then `pip install -e '.[dev,fileformats]'`.

## Check

All three have to pass, as they do on GitHub ([more](docs/development.md#checks)):

```bash
xvfb-run -a python -m pytest test/ -n auto
python -m flake8 --select=F mcomix/ test/
python -m mypy mcomix
```

## Change

- One change per pull request. A fix comes with a test that fails without it, a new feature with tests of what it does.
- Docs under `docs/` follow the change.
- New strings go into every catalogue: [Translations](docs/development.md#translations).
- Commit subjects start with a type (`fix:`, `feat:`, `perf:`, `refactor:`, `test:`, `docs:`, `i18n:`, `build:`, `chore:`) and say what was wrong.
- Write briefly: one fact per line.

## Clean up, refactor, speed up

Welcome, and a good first pull request. Issues labelled [help wanted](https://github.com/twwn/mcomix/labels/help%20wanted) or [good first issue](https://github.com/twwn/mcomix/labels/good%20first%20issue) name some; others you find are welcome too.

- What fits: code doing by hand what Python, GLib, GTK or `mcomix/tools.py` already does; walks into a widget's internal children; one state kept in several flags that must agree; a function written twice; code nothing reads; a slow path.
- Behaviour stays the same: the same tests pass before and after, none removed.
- Where no test covers the code, first add one that fails when the code is broken, in a commit of its own.
- A speed-up gives its numbers before and after, and how they were taken.
- Code moved unchanged is said to be moved, in the commit message.
- The floors hold: Python 3.12, GTK 4.14, GLib 2.80, PyGObject 3.48.2, pycairo 1.25.1, Pillow 10.2.0 ([Install](docs/install.md)). CI's `floors` job runs them.
- No GTK 3 idioms and no deprecated GTK 4 calls.
- [Finding a clean-up](docs/development.md#finding-a-clean-up) says where earlier ones were found, which tools help, and gives a prompt for an AI assistant.
- [Writing code](docs/development.md#writing-code) lists what earlier refactors taught.

## Ask a question

Ask in [Discussions](https://github.com/twwn/mcomix/discussions), not in an issue.

## Report a bug

Use the [bug form](https://github.com/twwn/mcomix/issues/new/choose).
`-W debug -o mcomix.log` writes the log it asks for: see [Troubleshooting](docs/troubleshooting.md#logs).
