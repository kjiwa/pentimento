#!/bin/sh
# Build pentimento-preview.png for GitHub's social-preview slot.
#
# Usage: sh demo/preview.sh [output-dir]
#
# Fits demo/pentimento-tree.png -- a screenshot taken by the VHS tape -- to
# GitHub's 1280x640 social-preview size. Writes to $1, or ${TMPDIR:-/tmp} by
# default, and prints the path. The PNG is not committed -- GitHub stores the
# uploaded copy, and record.sh does not commit intermediates either.
set -eu

_require_tools() {
  for _rt_tool in "$@"; do
    if ! command -v "$_rt_tool" >/dev/null 2>&1; then
      printf 'preview.sh: %s is required but not installed\n' "$_rt_tool" >&2
      exit 1
    fi
  done
}

_require_frame() {
  if [ ! -f "$1" ]; then
    printf 'preview.sh: %s is missing; run sh demo/record.sh first\n' "$1" >&2
    exit 1
  fi
}

_build_preview() {
  "$MAGICK" "$FRAME" -fuzz 8% -trim +repage \
    -bordercolor black -border 34 \
    -resize 1280x640 -background black -gravity center -extent 1280x640 \
    "$OUT"
}

main() {
  _main_script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
  _main_out_dir=${1:-${TMPDIR:-/tmp}}
  readonly MAGICK="${MAGICK:-magick}"
  readonly FRAME="$_main_script_dir/pentimento-tree.png"
  readonly OUT="${_main_out_dir%/}/pentimento-preview.png"

  _require_tools "$MAGICK"
  _require_frame "$FRAME"
  _build_preview
  printf '%s\n' "$OUT"
}

main "$@"
