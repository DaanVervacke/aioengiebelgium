# Contributing to aioengiebelgium

Thanks for your interest in contributing. This project is an async Python client
for ENGIE Belgium's reverse-engineered consumer API, targeting Python >= 3.14.

## Setup

Use [uv](https://docs.astral.sh/uv/) (>= 0.12.21) to install the
environment:

```bash
uv sync --all-groups
```

The `--all-groups` flag also installs the `docs` group, which the
documentation build needs.

## Running the checks

Before opening a pull request, run the full gate:

```bash
uv run python -m scripts.check
```

This is the canonical check. It stops at the first failure and runs exactly:

```text
ruff format --check .
ruff check .
mypy src tests scripts
python -m scripts.check_bruno_drift
coverage run -m pytest
coverage report
uv build
uv audit --locked --preview-features audit-command
```

Coverage measures branches in `src/` and requires 98%. `uv audit` needs network
access. Your pull request must pass this gate completely.

CI also builds the documentation and fails on any Sphinx warning. Run the same
build locally when you change docstrings or files under `docs/`:

```bash
uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

## Adding an endpoint

An endpoint change is complete only when all of the following are present:

1. A frozen `Endpoint` row in `src/aioengiebelgium/_endpoints.py` with the
   complete wire contract.
2. A typed `EngieBeClient` getter.
3. A captured real payload under `tests/fixtures/`. Do not guess fixture
   shapes. Replace personal data with placeholders. An endpoint that returns a
   file or changes something at ENGIE needs no captured payload.
4. A Bruno mirror whose request and docs satisfy `scripts.check_bruno_drift`.
5. A conventional commit subject, which git-cliff renders into `CHANGELOG.md`.

## Changelog

`CHANGELOG.md` is generated with git-cliff from conventional commit subjects.
Never rewrite entries by hand. Features, bug fixes, documentation, and
maintenance chores reach the changelog through their `feat:`, `fix:`, `docs:`,
and `chore:` subjects.

## Release process

Release Drafter owns the release notes and the next version. On every push to
main it rebuilds the draft release from the merged pull request labels and
resolves the version from them: the `breaking-change` and `new-feature`
labels resolve a minor bump, every other label resolves a patch, matching
the 0.x policy. Nobody writes
release notes, and nobody creates a release or a tag; the draft is published
as is.

Releasing a version:

1. Read the resolved version from the draft release name:
   `gh api repos/DaanVervacke/aioengiebelgium/releases --jq '.[] | select(.draft) | .name'`.
2. Regenerate the unreleased changelog section with
   `git-cliff --unreleased --prepend CHANGELOG.md`, rename the Unreleased
   heading to `## [X.Y.Z] - YYYY-MM-DD`, add the `[X.Y.Z]:` compare link at
   the bottom of the file, and point the `[Unreleased]:` link at the new tag.
3. `uv version X.Y.Z`, commit as `chore: release X.Y.Z`, push main.
4. Publish the draft: `gh release edit vX.Y.Z --draft=false`. Publishing
   creates the tag at the release commit. The release workflow then runs the
   gate, checks that the tag matches the package version and publishes the
   build to PyPI.

## Commit style

One conventional-commit subject line, no body. Write the description as a
humanized sentence, for example: `feat: add the EPEX day-ahead endpoint`. Do
not mention the plan or issue number in the subject.

## Deprecation policy

- While the project is on 0.x: breaking changes are allowed in minor releases,
  provided their pull request carries the `breaking-change` label and their
  commit subject marks them breaking (`feat!:` or `fix!:`).
- From 1.0 onwards: deprecated APIs emit a `DeprecationWarning` for at least
  one minor release before being removed in a major release.

## Pull requests

Every pull request must carry one of the repository labels `breaking-change`,
`new-feature`, `enhancement`, `bugfix`, `maintenance`, `documentation` or
`dependencies`. CI fails otherwise. Dependabot pull requests
are labeled `dependencies` automatically.
