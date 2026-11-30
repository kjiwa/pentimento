"""Copy live Antigravity plans into their archive under the plans directory."""

from __future__ import annotations

import dataclasses
import os
import shutil
from pathlib import Path

from pentimento import plan as plan_module
from pentimento import sources


def run(*, dry_run: bool) -> tuple[list[str], list[tuple[Path, OSError]]]:
    """The `<conversation>/<name>.md` keys that changed, and each path that failed."""
    source = sources.antigravity_source()
    brain, archive = source.directories
    changed: list[str] = []
    failures = _unlistable(brain)
    for path in sources.files(dataclasses.replace(source, directories=[brain])):
        key = path.relative_to(brain)
        try:
            if _archive_plan(path, archive / key, dry_run=dry_run):
                changed.append(key.as_posix())
        except OSError as exc:
            failures.append((path, exc))
    return changed, failures


def _unlistable(brain: Path) -> list[tuple[Path, OSError]]:
    """Discovery skips a directory it cannot read, which would pass as nothing to archive."""
    try:
        conversations = sorted(path for path in brain.iterdir() if path.is_dir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        return [(brain, exc)]
    failures = []
    for conversation in conversations:
        try:
            os.listdir(conversation)
        except OSError as exc:
            failures.append((conversation, exc))
    return failures


def _archive_plan(path: Path, target: Path, *, dry_run: bool) -> bool:
    pairs = ((path, target), (sources.sidecar(path), sources.sidecar(target)))
    if all(_same_bytes(origin, copy) for origin, copy in pairs):
        return False
    if not dry_run:
        for origin, copy in pairs:
            _copy(origin, copy)
    return True


def _same_bytes(origin: Path, copy: Path) -> bool:
    content = origin.read_bytes()
    return copy.is_file() and copy.read_bytes() == content


def _copy(origin: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with plan_module.replacing(target) as tmp:
        shutil.copy2(origin, tmp)
