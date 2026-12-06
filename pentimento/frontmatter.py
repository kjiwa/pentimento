"""Flat scalar frontmatter: no PyYAML, zero runtime dependencies.

A frontmatter block is recognized only when the file's first three bytes are
literally "---\n" -- never a "---" line anywhere else in the body. Plan
bodies use "---" as a Markdown horizontal rule; treating any mid-body match
as a delimiter would silently corrupt those files.
"""

from __future__ import annotations

import dataclasses
import json
import re

from pentimento import tags as tags_module

DELIMITER = "---"

NAMESPACE = "pentimento"
INDENT = "  "

# Canonical field order for serialization; the reader accepts any order.
FIELD_ORDER = ("status", "pinned", "intent", "tags", "parent", "project", "created")

# Sentinel marking, within `Extras.lines`, where the pentimento block goes.
# Everything else in `Extras.lines` is foreign raw text re-emitted verbatim.
_MARKER = "\x00pentimento-block\x00"


@dataclasses.dataclass
class Extras:
    """Everything in a frontmatter block that isn't a pentimento field.

    `lines` holds the block's raw lines -- foreign top-level blocks (with
    their indented children), comments, and blank lines -- in their original
    order, with `_MARKER` standing in for where the pentimento block goes.
    `newline` is the line ending the source file used, so re-emitting it
    doesn't silently normalize CRLF to LF (or the reverse). `unknown_lines`
    maps each unrecognized top-level key to its original line, re-emitted
    as written so a value that could not be rebuilt from its parsed form
    (`name: Plan: the sequel`) survives. `raw_values` maps each parsed known
    field to its value text as written, so a value that fails
    `is_valid_value` (`"a #b"`) is re-emitted verbatim while it is unchanged.
    `namespaced_lines` holds unrecognized keys found inside the pentimento
    block, re-emitted verbatim after the known fields. `has_block` is true
    when the frontmatter carries a `pentimento:` block.
    """

    lines: list[str]
    newline: str = "\n"
    unknown_lines: dict[str, str] = dataclasses.field(default_factory=dict)
    raw_values: dict[str, str] = dataclasses.field(default_factory=dict)
    namespaced_lines: list[str] = dataclasses.field(default_factory=list)
    has_block: bool = False


def is_valid_value(value: str) -> bool:
    """A value survives round-tripping through a `key: value` line.

    An empty value, a leading quote, leading/trailing whitespace, `#` (starts
    a comment), `: ` (looks like a nested key), and newlines would all corrupt
    a re-emitted line or let a hand-edited value inject one. Same shape of guard as `tags.is_valid`.
    """
    if not value or value != value.strip() or value[0] in ("'", '"'):
        return False
    return not any(bad in value for bad in ("\n", "\r", "#", ": "))


def _is_unchanged(key: str, value: str, extras: Extras | None) -> bool:
    raw = extras.raw_values.get(key) if extras is not None else None
    return raw is not None and clean_value(raw) == value


def _emit_value(key: str, value: str, extras: Extras | None) -> str:
    if is_valid_value(value):
        return value
    if _is_unchanged(key, value, extras):
        return extras.raw_values[key]
    raise ValueError(f"invalid frontmatter value for {key!r}: {value!r}")


def parse(text: str) -> tuple[dict[str, str], str, Extras | None]:
    """Split text into (frontmatter fields, body, extras).

    Returns an empty dict, the whole text unchanged, and no extras if text
    does not begin with a frontmatter block at byte 0.
    """
    if text.startswith(DELIMITER + "\r\n"):
        nl = "\r\n"
    elif text.startswith(DELIMITER + "\n"):
        nl = "\n"
    else:
        return {}, text, None

    lines = text.split(nl)
    closing_index = _find_closing_delimiter(lines)
    if closing_index is None:
        return {}, text, None

    fields, extras = _parse_block(lines[1:closing_index])
    extras.newline = nl
    body = nl.join(lines[closing_index + 1 :])
    return fields, body, extras


def _find_closing_delimiter(lines: list[str]) -> int | None:
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == DELIMITER:
            return index
    return None


# A `#` starts a comment only at the value's start or after whitespace, so
# `url: http://x/#a` keeps its fragment.
_COMMENT = re.compile(r"(?:^|\s)#")


_DOUBLE_QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
_SINGLE_QUOTED = re.compile(r"'(?:[^']|'')*'")


def clean_value(raw: str) -> str:
    value = raw.strip()
    if match := _DOUBLE_QUOTED.match(value):
        try:
            return json.loads(match.group())
        except ValueError:
            return match.group()[1:-1]
    if match := _SINGLE_QUOTED.match(value):
        return match.group()[1:-1].replace("''", "'")
    if value[:1] in ("'", '"'):
        return value[1:].strip()
    return _COMMENT.split(value, maxsplit=1)[0].strip()


def _is_tags_line(line: str | None) -> bool:
    return line is not None and line.partition(":")[0].strip() == "tags"


@dataclasses.dataclass
class _BlockState:
    fields: dict[str, str] = dataclasses.field(default_factory=dict)
    extras: Extras = dataclasses.field(default_factory=lambda: Extras(lines=[]))
    in_namespace: bool = False
    pending_key_line: str | None = None
    block_tags: list[str] = dataclasses.field(default_factory=list)


def _keep_outside_namespace(state: _BlockState, line: str) -> None:
    if not state.in_namespace:
        state.extras.lines.append(line)


def _flush_left_item(state: _BlockState, line: str) -> None:
    state.in_namespace = False
    state.extras.lines.append(line)


def _namespace_item(state: _BlockState, line: str, stripped: str) -> None:
    if _is_tags_line(state.pending_key_line) and stripped.startswith("- "):
        state.block_tags.append(stripped[2:].strip())
        rendered = tags_module.render(tags_module.parse(",".join(state.block_tags)))
        state.fields["tags"] = state.extras.raw_values["tags"] = rendered
        return
    if state.pending_key_line is not None:
        state.extras.namespaced_lines.append(state.pending_key_line)
        state.pending_key_line = None
    state.extras.namespaced_lines.append(line)


def _open_namespace(state: _BlockState) -> None:
    state.in_namespace = True
    if not state.extras.has_block:
        state.extras.lines.append(_MARKER)
        state.extras.has_block = True


def _namespaced_key(state: _BlockState, line: str, key: str, value: str, raw_value: str) -> None:
    state.pending_key_line = None
    if key not in FIELD_ORDER:
        state.extras.namespaced_lines.append(line)
    elif value:
        state.fields[key] = value
        state.extras.raw_values[key] = raw_value.strip()
    else:
        state.pending_key_line = line
        state.block_tags = []


def _top_level_key(state: _BlockState, line: str, key: str, value: str, raw_value: str) -> None:
    state.in_namespace = False
    state.pending_key_line = None
    if not value:
        state.extras.lines.append(line)
        return
    state.fields[key] = value
    if key in FIELD_ORDER:
        state.extras.raw_values[key] = raw_value.strip()
    else:
        state.extras.unknown_lines[key] = line


def _key_line(state: _BlockState, line: str, indented: bool) -> None:
    key, _, raw_value = line.partition(":")
    key = key.strip()
    value = clean_value(raw_value)
    if not indented and key == NAMESPACE and not value:
        _open_namespace(state)
    elif not indented:
        _top_level_key(state, line, key, value, raw_value)
    elif state.in_namespace:
        _namespaced_key(state, line, key, value, raw_value)
    else:
        state.extras.lines.append(line)


def _handle_line(state: _BlockState, line: str) -> None:
    stripped = line.strip()
    indented = line[:1] in (" ", "\t")
    if not stripped or stripped.startswith("#"):
        _keep_outside_namespace(state, line)
    elif not indented and line.startswith("- "):
        _flush_left_item(state, line)
    elif state.in_namespace and indented and (":" not in line or stripped.startswith("- ")):
        _namespace_item(state, line, stripped)
    elif ":" not in line:
        _keep_outside_namespace(state, line)
    else:
        _key_line(state, line, indented)


def _parse_block(lines: list[str]) -> tuple[dict[str, str], Extras]:
    """Parse pentimento fields while capturing everything else verbatim.

    A comment or blank line inside the pentimento block is dropped (there is
    nowhere to re-anchor it once fields are re-emitted in canonical order).
    Everywhere else -- outside the block, or inside a foreign sibling block
    -- comments, blank lines, and unrecognized content are preserved in
    `extras` so they survive a re-emit unchanged.
    """
    state = _BlockState()
    for line in lines:
        _handle_line(state, line)
    if not state.extras.has_block:
        state.extras.lines.insert(0, _MARKER)
    return state.fields, state.extras


def serialize(fields: dict[str, str], body: str, extras: Extras | None = None) -> str:
    """Render fields plus body back into text, in FIELD_ORDER.

    Known fields (`FIELD_ORDER`) are emitted nested under a `pentimento:`
    opener, indented, in canonical order. Fields absent from `fields` are
    omitted. Unknown keys are emitted unindented after the block, outside
    the namespace, so parse reads them back as top-level fields. Body bytes
    are never touched. `extras`, when given, restores foreign blocks,
    comments, and blank lines to their original position, and the source
    file's line ending.
    """
    unknown_lines = extras.unknown_lines if extras is not None else {}

    known = set(FIELD_ORDER)
    namespaced = [key for key in FIELD_ORDER if key in fields]
    unknown = [key for key in fields if key not in known]

    pentimento_block: list[str] = []
    foreign = extras.namespaced_lines if extras is not None else []
    if namespaced or foreign:
        pentimento_block.append(f"{NAMESPACE}:")
        for key in namespaced:
            pentimento_block.append(f"{INDENT}{key}: {_emit_value(key, fields[key], extras)}")
        pentimento_block.extend(foreign)
    for key in unknown:
        pentimento_block.append(
            unknown_lines.get(key) or f"{key}: {_emit_value(key, fields[key], None)}"
        )

    raw_lines = list(extras.lines) if extras is not None else [_MARKER]
    if _MARKER not in raw_lines:
        raw_lines = [_MARKER, *raw_lines]
    if not pentimento_block and raw_lines == [_MARKER]:
        return body

    lines = [DELIMITER]
    for raw_line in raw_lines:
        if raw_line == _MARKER:
            lines.extend(pentimento_block)
        else:
            lines.append(raw_line)
    lines.append(DELIMITER)

    nl = extras.newline if extras is not None else "\n"
    return nl.join(lines) + nl + body
