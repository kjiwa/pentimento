# demo

Scripts that build the README samples, the demo GIF, and the GitHub social
preview from a synthetic plan corpus. `capture.sh` and `record.sh` run this
checkout's `pentimento`, not the one on `PATH`: they put `demo/bin` first on
`PATH`, and its `pentimento` shim runs `python3 -m pentimento` against the
checkout. Neither reads a real plans directory.

- `fixture.sh <dir>` writes the corpus into `<dir>`, with `stamp.py` setting
  its dates. Needs `python3`.
- `capture.sh` splices each command's output against a fresh fixture into
  `README.md`, between each pair of `<!-- sample:NAME -->` /
  `<!-- /sample -->` markers (`splice.awk`), and fails on a missing marker.
  Needs `python3`, `awk`, `sed`, and `mktemp`; see
  [CONTRIBUTING.md](../CONTRIBUTING.md) for when to run it.
- `record.sh` re-records `pentimento.gif` from `pentimento.tape` and writes the
  gitignored `pentimento-tree.png` frame the tape screenshots. Needs `vhs`
  (any version but 0.12.0, which silently drops the GIF; pass
  `VHS=/path/to/vhs` to choose one), `ttyd`, `ffmpeg`, and `python3`.
- `preview.sh [dir]` fits `pentimento-tree.png` to GitHub's 1280x640
  social-preview size, writes `pentimento-preview.png` under `dir` (default
  `$TMPDIR`), and prints the path. Needs `magick` (`MAGICK=/path/to/magick`
  overrides it) and a frame from `record.sh`. The upload to GitHub is manual;
  the PNG is not committed.
