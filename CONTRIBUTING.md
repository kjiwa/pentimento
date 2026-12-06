# Contributing

## Setup and checks

```sh
python3 -m unittest discover
uv run --only-group dev ruff check
uv run --only-group dev ruff format --check
```

The shell tests skip when `shellcheck`, `dash`, `zsh`, or `fish` is not
installed; install them to run those checks.

CI runs the suite on Python 3.9, the supported minimum, and 3.14. To check 3.9 locally:

```sh
uv run --python 3.9 --no-project python -m unittest discover
```

CI also regenerates the README's sample blocks and fails if they drift:

```sh
sh demo/capture.sh && git diff --exit-code README.md
```

Run it when a change could alter what a sample shows, and commit the result.
It runs this checkout, so it needs no install; [demo/README.md](demo/README.md)
lists its tools. The GIF is not checked in CI: re-record it with
`demo/record.sh` only when a command its tape runs renders differently.

A separate CI job drives the real Claude Code CLI against a scripted local
endpoint to check the shipped hooks; the script header lists its requirements.
The pinned CLI installs from `tests/e2e/package.json`, which Dependabot updates:

```sh
npm ci --prefix tests/e2e
sh tests/e2e/claude.sh
```

Run it when a change touches `pentimento hook`, `backfill`, or
`integrations/claude/`.

User-visible output must satisfy `tests/test_invariants.py`. A defect found in
review is fixed with a test for its class, not only its instance.

## Releasing

```sh
gh extension install kjiwa/gh-cut
gh cut [--dry-run] <version>
```

`<version>` is bare (`0.1.32`, not `v0.1.32`). Run it on a clean, synced `main`.
[gh-cut](https://github.com/kjiwa/gh-cut) reads the version, bump, and checks from
`scripts/release-hooks.sh`. It runs the unit tests and the ruff checks (not the rest of CI), opens a `release-<version>` PR with
the `pyproject.toml` bump, waits for its checks, and squash-merges it. GitHub
signs the squash commit, so the release shows as Verified. It then tags the
merged commit and creates the GitHub release from the matching `CHANGELOG.md`
section — the version needs a `## <version>` heading there before you run it.
The section lists user-visible changes only, one `Added:`, `Changed:`, or
`Fixed:` paragraph each.
If the bump is already on `main`, it skips the PR and only tags and releases,
so a run that stopped after the merge can be repeated. `--dry-run` runs every
check and prints each mutating command instead of running it.

The release event triggers `publish.yml`, which re-runs
`gh cut check` (the tag, its title, and the `CHANGELOG.md`
heading must all agree) before building and publishing to PyPI, so a
hand-cut release that skips `gh cut` still gets caught.

## Scope

pentimento is a single-maintainer project and single-operator by design; see
the README's
[Scope](https://github.com/kjiwa/pentimento/blob/main/README.md#scope). It
stays stdlib-only, with zero runtime dependencies, and does one job: status,
intent, and lineage over plan files. PRs that add a runtime dependency, a new
plan-file format, or scope beyond that are declined. Bug reports and fixes are
welcome.
