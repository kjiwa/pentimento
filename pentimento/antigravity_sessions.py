"""Read Antigravity conversation transcripts into per-plan sessions.

Antigravity keeps each conversation in `<brain>/<uuid>/`, with the plan next
to a `.system_generated/logs/transcript.jsonl` that records one step per line.
A plan therefore names its own transcript -- no matching is needed. Steps
carry `created_at`; the first `USER_INPUT` holds the prompt inside
`<USER_REQUEST>`; tool calls carry JSON-encoded string args (`Cwd`, `Path`,
`TargetFile`, `AbsolutePath`). `project` comes from the first working directory
outside Antigravity's own `~/.gemini` tree, or, when a transcript has no `Cwd`,
from voting touched non-agent paths against known launch roots and enclosing
`.git` directories.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from pentimento import cache as cache_module
from pentimento import sessions

TRANSCRIPT = Path(".system_generated") / "logs" / "transcript.jsonl"

_PATH_KEYS = ("Path", "TargetFile", "AbsolutePath")


def load(plans) -> dict[str, sessions.Session]:
    plans = [p for p in plans if p.source == "antigravity"]
    if not plans:
        return {}

    parsed_by_path = dict(
        cache_module.memoized(
            "antigravity_sessions",
            [plan.path.parent / TRANSCRIPT for plan in plans],
            _parse_transcript,
        )
    )
    parsed_by_plan = {
        plan.id: parsed_by_path[plan.path.parent / TRANSCRIPT]
        for plan in plans
        if plan.path.parent / TRANSCRIPT in parsed_by_path
    }

    roots = sessions.launch_roots(p["launch"] for p in parsed_by_plan.values())
    return {
        plan_id: sessions.Session(
            slug=plan_id,
            project=_project_for(parsed, roots),
            started=parsed["started"],
            prompt=parsed["prompt"],
            ended=parsed["ended"],
        )
        for plan_id, parsed in parsed_by_plan.items()
    }


def _parse_transcript(log_path: Path) -> dict:
    started = ended = ""
    prompt = None
    launch = None
    paths: list[str] = []
    for record in sessions.read_records(log_path):
        timestamp = record.get("created_at")
        if isinstance(timestamp, str) and timestamp:
            started = min(started or timestamp, timestamp)
            ended = max(ended, timestamp)
        if prompt is None and record.get("type") == "USER_INPUT":
            prompt = sessions.tagged_text(record.get("content"), "USER_REQUEST")
        for args in _tool_args(record):
            cwd = _decode(args.get("Cwd"))
            if launch is None and cwd and os.path.isabs(cwd) and not _is_agent_tree(cwd):
                launch = cwd
            paths.extend(
                path
                for key in _PATH_KEYS
                if (path := _decode(args.get(key))) and _is_home_path(path)
            )
    return {
        "started": started,
        "ended": ended,
        "prompt": prompt or "",
        "launch": launch,
        "paths": paths,
    }


def _tool_args(record: dict):
    for call in record.get("tool_calls") or []:
        args = call.get("args") if isinstance(call, dict) else None
        if isinstance(args, dict):
            yield args


def _decode(value) -> str | None:
    """Antigravity JSON-encodes string args; keep the raw value when it is not."""
    if not isinstance(value, str):
        return None
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        return value
    return decoded if isinstance(decoded, str) else value


def _is_agent_tree(path: str) -> bool:
    return sessions.contains(str(Path.home() / ".gemini"), path)


def _is_home_path(path: str) -> bool:
    return os.path.isabs(path) and sessions.contains(str(Path.home()), path)


def _is_home_dot_tree(path: str) -> bool:
    try:
        rel = Path(path).relative_to(Path.home())
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0].startswith(".")


def _project_for(parsed: dict, roots: set[str]) -> str:
    if parsed["launch"]:
        return sessions.project_name(parsed["launch"], parsed["paths"], roots)
    paths = [p for p in parsed["paths"] if not _is_home_dot_tree(p)]
    if not paths:
        return ""
    return sessions.root_vote(sessions.outermost_root(p, roots) for p in paths) or _git_root_vote(
        paths
    )


def _git_root(path: str) -> str | None:
    home = Path.home()
    current = Path(path)
    for candidate in (current, *current.parents):
        if candidate == home or not sessions.contains(str(home), str(candidate)):
            return None
        try:
            if (candidate / ".git").exists():
                return str(candidate)
        except OSError:
            return None
    return None


def _git_root_vote(paths: list[str]) -> str:
    return sessions.root_vote(_git_root(path) for path in paths)
