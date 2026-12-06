#!/bin/sh
# Regenerate the README's captured command output from the demo fixture.
#
# Usage: sh demo/capture.sh
#
# Splices each command's output against a fresh `demo/fixture.sh` corpus into
# README.md between `<!-- sample:NAME -->` / `<!-- /sample -->` markers
# (`demo/splice.awk`), and fails when a marker is missing. Runs this checkout's
# `pentimento` through `demo/bin`, not whatever is on PATH. Pins
# `PENTIMENTO_NOW` and `TZ`, overriding the environment, so relative and
# absolute times are reproducible. Rewrites the fixture's temp directory to
# `~/.claude/plans` in each capture, in both the absolute form and the
# `~`-collapsed form `show` prints when the temp directory is under `$HOME`.
set -eu

_cleanup() {
  rm -rf "${FIXTURE_DIR:-}" "${CAPTURE_DIR:-}"
}

_require_tools() {
  for _rt_tool in "$@"; do
    if ! command -v "$_rt_tool" >/dev/null 2>&1; then
      printf 'capture.sh: %s is required but not installed\n' "$_rt_tool" >&2
      exit 1
    fi
  done
}

_init_paths() {
  SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
  readonly SCRIPT_DIR
  REPO_ROOT=$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)
  readonly REPO_ROOT
  README="$REPO_ROOT/README.md"
  readonly README
}

_make_workdirs() {
  # A trailing slash on $TMPDIR (macOS) doubles the slash in FIXTURE_DIR, which
  # then never matches the normalized path the CLI prints.
  _make_workdirs_tmp=${TMPDIR:-/tmp}
  FIXTURE_DIR=$(mktemp -d "${_make_workdirs_tmp%/}/pentimento-fixture.XXXXXX")
  readonly FIXTURE_DIR
  CAPTURE_DIR=$(mktemp -d "${_make_workdirs_tmp%/}/pentimento-capture.XXXXXX")
  readonly CAPTURE_DIR

  # `show` collapses $HOME to ~ before printing a path (cli.py:_display_path),
  # so a fixture under $HOME appears in captured output in this form too.
  _make_workdirs_display=$FIXTURE_DIR
  # shellcheck disable=SC2088 # literal ~ prefix, not meant to expand
  case $FIXTURE_DIR in
    "$HOME"/*) _make_workdirs_display="~/${FIXTURE_DIR#"$HOME"/}" ;;
  esac
  FIXTURE_DISPLAY=$_make_workdirs_display
  readonly FIXTURE_DISPLAY
}

_pin_environment() {
  readonly PENTIMENTO_NOW=2026-09-14T12:30:00Z
  export PENTIMENTO_NOW

  readonly TZ=UTC
  export TZ

  PATH="$SCRIPT_DIR/bin:$PATH"
  PYTHONPATH="$REPO_ROOT"
  export PATH PYTHONPATH
}

# `check` exits 1 when it finds something; the fixture has a deliberate
# dangling parent, so that exit code is expected, but only with a report on
# stdout and no traceback.
_check_expected_failure() {
  [ -s "$1" ] || return 1
  ! grep -Fq Traceback "$2"
}

_capture() {
  _capture_name=$1
  _capture_columns=$2
  shift 2
  _capture_status=0
  AGENT_PLANS_DIR="$FIXTURE_DIR" \
    AGENT_SESSIONS_DIR="$FIXTURE_DIR/sessions" \
    CURSOR_PLANS_DIR=/nonexistent \
    ANTIGRAVITY_BRAIN_DIR=/nonexistent \
    CURSOR_SESSIONS_DIR=/nonexistent \
    COLUMNS="$_capture_columns" \
    pentimento "$@" --color never \
    >"$CAPTURE_DIR/$_capture_name.txt" 2>"$CAPTURE_DIR/$_capture_name.err" || _capture_status=$?

  if [ "$_capture_status" -ne 0 ]; then
    if [ "$_capture_name" != "check" ] || [ "$_capture_status" -ne 1 ] ||
      ! _check_expected_failure "$CAPTURE_DIR/$_capture_name.txt" "$CAPTURE_DIR/$_capture_name.err"; then
      printf 'capture failed: pentimento %s (exit %s)\n' "$*" "$_capture_status" >&2
      cat "$CAPTURE_DIR/$_capture_name.err" >&2
      return 1
    fi
  fi

  sed -e "s|$FIXTURE_DIR|~/.claude/plans|g" \
      -e "s|$FIXTURE_DISPLAY|~/.claude/plans|g" \
    "$CAPTURE_DIR/$_capture_name.txt" \
    >"$CAPTURE_DIR/$_capture_name.norm"
  mv "$CAPTURE_DIR/$_capture_name.norm" "$CAPTURE_DIR/$_capture_name.txt"

  awk -v marker="$_capture_name" -v contentfile="$CAPTURE_DIR/$_capture_name.txt" \
    -f "$SCRIPT_DIR/splice.awk" "$CAPTURE_DIR/README.work" >"$CAPTURE_DIR/README.spliced"
  mv "$CAPTURE_DIR/README.spliced" "$CAPTURE_DIR/README.work"
}

_capture_all() {
  _capture list 132 list
  _capture list-narrow 80 list
  _capture tree 110 tree
  _capture tree-thread 110 tree auth-rollout --ancestors
  _capture show 110 show api-auth-rollout
  _capture check 110 check
  _capture history 110 history api-auth-cleanup
}

main() {
  _require_tools python3 awk sed mktemp
  _init_paths
  trap _cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  _make_workdirs
  _pin_environment
  sh "$SCRIPT_DIR/fixture.sh" "$FIXTURE_DIR"
  cp "$README" "$CAPTURE_DIR/README.work"
  _capture_all
  cp "$CAPTURE_DIR/README.work" "$README"
}

main "$@"
