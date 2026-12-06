"""Page rendering for `show`: title, grouped frontmatter, findings, body, paging, clip."""

from __future__ import annotations

import sys
from pathlib import Path

from pentimento import check as check_module
from pentimento import markdown, style, table
from pentimento import plan as plan_module
from pentimento import tags as tags_module
from pentimento import times as times_module


def display_path(path: Path) -> str:
    """Renders path with $HOME collapsed to ~, else the plain string."""
    if path.is_relative_to(Path.home()):
        return f"~/{path.relative_to(Path.home())}"
    return str(path)


FIELD_GUTTER = 3

_HEADER_GROUPS = (
    ("identity", ("id",)),
    ("location", ("path",)),
    ("state", ("status", "intent", "tags")),
    ("lineage", ("parent", "project")),
    ("provenance", ("created", "source", "modified")),
)


_FIELD_CODES = {"status": style.STATUS_CODES, "intent": style.INTENT_CODES}


def _header_values(target) -> dict[str, str]:
    """Frontmatter with the effective `status`, `intent`, `created`, `parent`, `project`, `tags`."""
    values = {k: v for k, v in target.fields.items() if k not in ("tags", "parent", "project")}
    values.update(
        id=target.id,
        path=display_path(target.path),
        status=target.status,
        intent=target.intent,
        source=target.source,
        modified=times_module.local_stamp(target.modified),
    )
    if target.created:
        values["created"] = target.created
    for key in ("parent", "project"):
        if value := getattr(target, key):
            values[key] = value
    if target.tags:
        values["tags"] = tags_module.render(target.tags)
    return values


def _field_groups(target):
    """Lists of (key, value, codes) per semantic group, skipping empty groups."""
    values = _header_values(target)
    grouped_keys = {key for _, keys in _HEADER_GROUPS for key in keys}
    key_groups = [[key for key in keys if key in values] for _, keys in _HEADER_GROUPS]
    key_groups.append([key for key in values if key not in grouped_keys])
    return [
        [(key, values[key], _FIELD_CODES.get(key, {}).get(values[key], ())) for key in keys]
        for keys in key_groups
        if keys
    ]


def _flow_pairs(pairs: list[tuple[str, str]], width: int) -> list[str]:
    """Greedy-pack (plain, painted) `pairs` from one group onto lines.

    Pairs are joined by `FIELD_GUTTER` spaces. A pair wider than `width` gets
    its own line and is never truncated -- the `id` and `parent` values must
    stay copy-pasteable.
    """
    lines: list[str] = []
    line_painted: list[str] = []
    line_width = 0
    gutter = " " * FIELD_GUTTER
    for plain, painted in pairs:
        cell_width = style.display_width(plain)
        if line_painted and line_width + FIELD_GUTTER + cell_width > width:
            lines.append(gutter.join(line_painted))
            line_painted, line_width = [], 0
        if line_painted:
            line_width += FIELD_GUTTER
        line_painted.append(painted)
        line_width += cell_width
    if line_painted:
        lines.append(gutter.join(line_painted))
    return lines


def _header(target, width: int, *, on_color: bool) -> list[str]:
    title = style.wrap(f"# {target.title}", width)
    lines = [style.paint(line, style.BOLD, on=on_color) for line in title] + [""]
    for group in _field_groups(target):
        pairs = []
        for key, value, codes in group:
            cells = [(f"{key}:", (style.DIM,)), (value, codes)]
            plain, painted = style.render_cells(cells, " ", on_color=on_color)
            if key == "path" and style.display_width(plain) > width:
                lines.append(style.paint(f"{key}:", style.DIM, on=on_color))
                lines.append(style.paint(value, *codes, on=on_color))
            else:
                pairs.append((plain, painted))
        lines.extend(_flow_pairs(pairs, width))
    lines.append("")
    return lines


def _paint_leading(lines: list[str], length: int, *codes: str, on_color: bool) -> list[str]:
    """Paint the first `length` characters of `lines`, which may span several."""
    painted = []
    for line in lines:
        count = min(length, len(line))
        length -= count
        painted.append(style.paint(line[:count], *codes, on=on_color) + line[count:])
    return painted


def _findings(found, width: int, on_color: bool) -> list[str]:
    lines = []
    for finding in found:
        wrapped = style.wrap(f"{finding.code}: {finding.message}", width)
        lines.extend(_paint_leading(wrapped, len(finding.code), style.RED, on_color=on_color))
        hint = style.wrap(check_module.show_hint(finding.code), width - len(table.STACK_INDENT))
        lines.extend(style.paint(table.STACK_INDENT + h, style.DIM, on=on_color) for h in hint)
    if lines:
        lines.append("")
    return lines


def _should_page(args, line_count: int) -> bool:
    return (
        args.full
        and not args.no_pager
        and sys.stdout.isatty()
        and line_count > style.terminal_height()
    )


def _clip_limit(args, header_lines: int) -> int | None:
    if sys.stdout.isatty() and not args.full:
        return max(style.terminal_height() - header_lines - 2, markdown.MIN_BODY_LINES)
    return None


def page_lines(target, found, args, *, on_color: bool) -> tuple[list[str], bool]:
    """The page for `target` and whether it goes through the pager; clipped to
    the terminal unless `--full`."""
    width = min(style.terminal_width() or markdown.MAX_WIDTH, markdown.MAX_WIDTH)
    header = _header(target, width, on_color=on_color) + _findings(found, width, on_color)
    body = markdown.render(
        plan_module.body_below_title(target.body), on_color=on_color, width=width
    )
    if _should_page(args, len(header) + len(body)):
        return header + body, True
    hint = f"pentimento show {args.id} --full"
    clipped = markdown.clip(body, _clip_limit(args, len(header)), hint, on_color=on_color)
    return header + clipped, False
