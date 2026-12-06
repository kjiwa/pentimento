"""Read harness session transcripts into a slug-keyed index.

Each Claude Code session is recorded as `~/.claude/projects/<encoded-dir>/
<uuid>.jsonl`, one line per event. Lines carry a `slug` (identical to the
plan filename stem this session produced, when it produced one), a `cwd`,
and, for user lines, the prompt text. Absent or unreadable directories yield
an empty index -- pentimento must stay usable without a harness.
"""

from __future__ import annotations

import collections
import dataclasses
import json
import os
import re
from pathlib import Path

from pentimento import cache as cache_module


@dataclasses.dataclass
class Session:
    slug: str
    project: str
    started: str
    prompt: str
    ended: str = ""


def sessions_directory() -> Path:
    return Path(os.environ.get("AGENT_SESSIONS_DIR", str(Path.home() / ".claude" / "projects")))


def load(directory: Path | None = None) -> dict[str, Session]:
    directory = directory or sessions_directory()
    if not directory.is_dir():
        return {}

    try:
        project_dirs = sorted(p for p in directory.iterdir() if p.is_dir())
    except OSError:
        return {}

    by_slug: dict[str, _Partial] = {}
    log_paths = [
        path for project_dir in project_dirs for path in sorted(project_dir.glob("*.jsonl"))
    ]
    for _, partials in cache_module.memoized("sessions", log_paths, _parse_log):
        for slug, partial in partials.items():
            by_slug.setdefault(slug, _Partial()).merge(_Partial(**partial))

    roots = launch_roots(entry.launch for entry in by_slug.values())
    return {
        slug: Session(
            slug=slug,
            project=project_name(entry.launch, entry.cwds + entry.paths, roots),
            started=entry.started or "",
            prompt=entry.prompt or "",
            ended=entry.ended or "",
        )
        for slug, entry in by_slug.items()
    }


@dataclasses.dataclass
class _Partial:
    """What one log, or the merge of several, says about one slug. Serialized
    as a plain dict through the cache."""

    cwds: list[str] = dataclasses.field(default_factory=list)
    paths: list[str] = dataclasses.field(default_factory=list)
    launch: str | None = None
    started: str | None = None
    ended: str | None = None
    prompt: str | None = None
    prompt_ts: str | None = None

    def merge(self, other: _Partial) -> None:
        self.cwds.extend(other.cwds)
        self.paths.extend(other.paths)
        if other.launch and (
            self.launch is None or (other.started and self.started and other.started < self.started)
        ):
            self.launch = other.launch
        if other.started and (self.started is None or other.started < self.started):
            self.started = other.started
        if other.ended and (self.ended is None or other.ended > self.ended):
            self.ended = other.ended
        if other.prompt_ts and (self.prompt_ts is None or other.prompt_ts < self.prompt_ts):
            self.prompt = other.prompt
            self.prompt_ts = other.prompt_ts


def _note_cwd(entry: _Partial, record: dict) -> None:
    cwd = record.get("cwd")
    if cwd:
        entry.cwds.append(cwd)
        if os.path.isabs(cwd):
            entry.launch = entry.launch or cwd


def _note_timestamps(entry: _Partial, timestamp: str | None) -> None:
    if timestamp and (entry.started is None or timestamp < entry.started):
        entry.started = timestamp
    if timestamp and (entry.ended is None or timestamp > entry.ended):
        entry.ended = timestamp


def _note_prompt(entry: _Partial, record: dict, timestamp: str | None) -> None:
    if not (timestamp and record.get("type") == "user"):
        return
    if entry.prompt_ts is not None and timestamp >= entry.prompt_ts:
        return
    text = prompt_text(record)
    if text is not None:
        entry.prompt = text
        entry.prompt_ts = timestamp


def _parse_log(log_path: Path) -> dict[str, dict]:
    partials: dict[str, _Partial] = {}
    for record in read_records(log_path):
        slug = record.get("slug")
        if not slug:
            continue
        entry = partials.setdefault(slug, _Partial())
        timestamp = record.get("timestamp")
        _note_cwd(entry, record)
        _note_timestamps(entry, timestamp)
        _note_prompt(entry, record, timestamp)
        entry.paths.extend(home_paths(record))
    for entry in partials.values():
        if not _is_home_rooted(entry.cwds):
            entry.paths = []
    return {slug: dataclasses.asdict(entry) for slug, entry in partials.items()}


def parse_record(line: str) -> dict | None:
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None


def read_lines(log_path: Path):
    """The non-blank lines of `log_path`; none when it cannot be read."""
    try:
        with log_path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    yield line
    except OSError:
        return


def read_records(log_path: Path):
    for line in read_lines(log_path):
        record = parse_record(line)
        if record is not None:
            yield record


def tagged_text(text, tag: str) -> str | None:
    if not isinstance(text, str):
        return None
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, re.DOTALL)
    return match.group(1) if match else text


def message_content(record: dict):
    message = record.get("message")
    return message.get("content") if isinstance(message, dict) else None


def content_blocks(record: dict) -> list[dict]:
    """The dict blocks of a record's list-valued message content."""
    content = message_content(record)
    return (
        [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    )


def prompt_text(record: dict) -> str | None:
    content = message_content(record)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            b.get("text", "") for b in content_blocks(record) if b.get("type") == "text"
        )
    return None


def _is_home_rooted(cwds) -> bool:
    cwds = [c for c in cwds if os.path.isabs(c)]
    return bool(cwds) and os.path.commonpath(cwds) == str(Path.home())


def home_paths(record: dict) -> list[str]:
    """Absolute paths under home named in a record's tool calls."""
    pattern = re.escape(str(Path.home())) + r"/[^\s\"'\\,;:)`>*]+"
    return [
        path.rstrip(".")
        for block in content_blocks(record)
        if block.get("type") == "tool_use"
        for path in re.findall(pattern, json.dumps(block.get("input", {})))
    ]


def launch_roots(launches) -> set[str]:
    home = Path.home()
    return {
        launch
        for launch in launches
        if launch and contains(str(home), launch) and launch != str(home)
    }


def contains(root: str, path: str) -> bool:
    return path == root or path.startswith(root + os.sep)


def project_name(launch, evidence, roots) -> str:
    if not launch:
        return ""
    if launch == str(Path.home()):
        return _launch_root_name(evidence, roots)
    return os.path.basename(launch)


def _launch_root_name(evidence, roots) -> str:
    """Home is where every terminal opens, so a session rooted there says
    nothing about intent; the launch directory its work lands in does."""
    return root_vote(outermost_root(path, roots) for path in evidence) or Path.home().name


def outermost_root(path: str, roots) -> str | None:
    containing = [r for r in roots if contains(r, path)]
    return min(containing, key=len) if containing else None


def root_vote(voted) -> str:
    """Basename of the root named most often in `voted` (`None` entries are
    abstentions), or `""` when none leads."""
    top = collections.Counter(root for root in voted if root).most_common(2)
    if top and (len(top) == 1 or top[0][1] > top[1][1]):
        return os.path.basename(top[0][0])
    return ""
