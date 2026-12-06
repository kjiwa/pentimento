#!/bin/sh
# Regenerate demo/pentimento.gif with VHS.
#
# Usage: sh demo/record.sh
#
# Builds a fresh demo/fixture.sh corpus under a sandboxed DEMO_HOME and runs
# the VHS tape against it. The tape itself exports HOME="$DEMO_HOME" inside
# the recorded shell, so pentimento's default ~/.claude/plans resolves to the
# fixture -- the recording never touches a real plans directory, and the reel
# shows the tool running on its own defaults rather than an env override. Runs
# this checkout's `pentimento` through `demo/bin`, not whatever is on PATH.
set -eu

_cleanup() {
  [ -z "${DEMO_HOME:-}" ] || rm -rf "$DEMO_HOME"
}

_require_tools() {
  for _rt_tool in "$@"; do
    if ! command -v "$_rt_tool" >/dev/null 2>&1; then
      printf 'record.sh: %s is required but not installed\n' "$_rt_tool" >&2
      exit 1
    fi
  done
}

_gif_state() {
  _gif_state_path=$1
  if [ -f "$_gif_state_path" ]; then
    stat -c '%Y %s' "$_gif_state_path" 2>/dev/null || stat -f '%m %z' "$_gif_state_path"
  else
    printf 'absent\n'
  fi
}

_init_paths() {
  SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
  readonly SCRIPT_DIR
  REPO_ROOT=$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)
  readonly REPO_ROOT
  readonly VHS="${VHS:-vhs}"
  readonly GIF="$REPO_ROOT/demo/pentimento.gif"
}

_make_demo_home() {
  DEMO_HOME=$(mktemp -d "${TMPDIR:-/tmp}/pentimento-record.XXXXXX")
  readonly DEMO_HOME
  export DEMO_HOME
  sh "$SCRIPT_DIR/fixture.sh" "$DEMO_HOME/.claude/plans"
}

_run_vhs() {
  (
    cd "$REPO_ROOT"
    PATH="$SCRIPT_DIR/bin:$PATH"
    PYTHONPATH="$REPO_ROOT"
    AGENT_SESSIONS_DIR="$DEMO_HOME/.claude/plans/sessions"
    CURSOR_PLANS_DIR=/nonexistent
    ANTIGRAVITY_BRAIN_DIR=/nonexistent
    CURSOR_SESSIONS_DIR=/nonexistent
    export PATH PYTHONPATH AGENT_SESSIONS_DIR CURSOR_PLANS_DIR ANTIGRAVITY_BRAIN_DIR CURSOR_SESSIONS_DIR
    "$VHS" "$SCRIPT_DIR/pentimento.tape"
  )
}

_record() {
  _record_before=$(_gif_state "$GIF")
  _run_vhs
  _record_after=$(_gif_state "$GIF")

  if [ "$_record_before" = "$_record_after" ]; then
    printf 'record.sh: %s was not written; vhs 0.12.0 has a regression\n' "$GIF" >&2
    printf 'where a cancelled context suppresses the ffmpeg render step.\n' >&2
    printf 'Use a working vhs (e.g. 0.11.0) via VHS=/path/to/vhs.\n' >&2
    exit 1
  fi
}

main() {
  _init_paths
  _require_tools "$VHS" ttyd ffmpeg python3
  trap _cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  _make_demo_home
  _record
}

main "$@"
