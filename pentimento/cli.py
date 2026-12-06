"""Command handlers and dispatch."""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
import traceback

from pentimento import archive as archive_module
from pentimento import backfill as backfill_module
from pentimento import check as check_module
from pentimento import columns as columns_module
from pentimento import (
    completion,
    corpus,
    counts,
    formats,
    frontmatter,
    lineage,
    listing,
    pager,
    selection,
    shortid,
    show,
    style,
    table,
)
from pentimento import history as history_module
from pentimento import hook as hook_module
from pentimento import index as index_module
from pentimento import plan as plan_module
from pentimento import record as record_module
from pentimento import sessions as sessions_module
from pentimento import sources as sources_module
from pentimento import tags as tags_module
from pentimento import touches as touches_module
from pentimento import tree as tree_module
from pentimento import vocabulary as vocabulary_module
from pentimento.parser import build_parser, column_spec
from pentimento.usage import UsageError, report

_PROJECT_FORM = "use a single line with no surrounding space, '#', or ': '"


class _Refused(Exception):
    """An edit that is reported on stderr and exits with `code`, not as a usage error."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def _no_such_plan(plans, wanted: str) -> str:
    matches = corpus.ambiguous(plans, wanted)
    if matches:
        return f"ambiguous plan id: '{wanted}'; matches: {style.quoted(matches)}"
    message = f"no such plan: '{wanted}'"
    close = corpus.suggest(plans, wanted)
    if close:
        message += f"; did you mean: {style.quoted(close)}?"
    return message


def _empty_corpus_hint() -> str:
    directories = []
    for source in sources_module.all_sources():
        directories.extend(str(d) for d in source.directories)
    return (
        "no plans found; searched: "
        + ", ".join(directories)
        + "; set AGENT_PLANS_DIR, CURSOR_PLANS_DIR, or ANTIGRAVITY_BRAIN_DIR to search elsewhere"
    )


def _report_if_empty(plans) -> None:
    if not plans:
        report(_empty_corpus_hint())


def _render_table_or_empty(corpus_plans, plans, args, render):
    """Shared `list`/`tree` table-format tail: nothing for an empty corpus, empty-filter
    summary, or `render(on_color, short_ids)` followed by the
    filtered/total summary line."""
    if not corpus_plans:
        return 0
    if not plans:
        on_color = style.enabled(sys.stdout, args.color)
        print(style.paint(counts.summary(0, len(corpus_plans)), style.DIM, on=on_color))
        return 0
    on_color = style.enabled(sys.stdout, args.color)
    short_ids = shortid.shorten(p.id for p in corpus_plans)
    print(render(on_color, short_ids))
    print()
    print(style.paint(counts.summary(len(plans), len(corpus_plans)), style.DIM, on=on_color))
    return 0


def _columns_selection(args):
    """The `--columns` selection, or `PENTIMENTO_COLUMNS` when the flag is
    absent; `UsageError` when the environment variable is invalid."""
    if args.columns is not None:
        return args.columns
    env_value = os.environ.get("PENTIMENTO_COLUMNS")
    if not env_value:
        return None
    try:
        return column_spec(env_value)
    except argparse.ArgumentTypeError as exc:
        raise UsageError(f"PENTIMENTO_COLUMNS: {exc}") from exc


def _selects_finding(columns) -> bool:
    return columns is not None and "finding" in (*(columns.absolute or ()), *columns.add)


def cmd_list(args) -> int:
    if args.columns is not None and args.format != formats.TABLE:
        raise UsageError("--columns only applies to --format table")

    corpus_plans, _, touches = corpus.load_derived()
    _report_if_empty(corpus_plans)
    columns = None if args.format != formats.TABLE else _columns_selection(args)
    if (
        selection.finding_requested(args)
        or args.format != formats.TABLE
        or _selects_finding(columns)
    ):
        selection.attach_findings(corpus_plans, touches)
    plans = selection.apply_filters(corpus_plans, args)
    plans = sorted(
        plans, key=selection.sort_key(args, corpus_plans), reverse=selection.sort_descending(args)
    )
    plans = selection.apply_limit(plans, args)
    if args.format != formats.TABLE:
        formats.emit(
            [record_module.as_dict(p) for p in plans], args.format, sys.stdout, record_module.FIELDS
        )
        return 0

    return _render_table_or_empty(
        corpus_plans,
        plans,
        args,
        lambda on_color, short_ids: listing.render(
            plans, on_color, short_ids=short_ids, selection=columns
        ),
    )


def _resolve_tree_target(plans, wanted):
    """The plan `tree` roots at, or `None` without an id, and the `_no_such_plan`
    message when the id resolves to none."""
    if wanted is None:
        return None, None
    target = corpus.by_id(plans, wanted)
    return target, None if target else _no_such_plan(plans, wanted)


def cmd_tree(args) -> int:
    if args.id is None and args.ancestors:
        raise UsageError("--ancestors requires a plan id")
    corpus_plans, _, touches = corpus.load_derived()
    _report_if_empty(corpus_plans)
    target, error = _resolve_tree_target(corpus_plans, args.id)
    if error is not None:
        report(error)
        return 1
    if selection.finding_requested(args) or args.format != formats.TABLE:
        selection.attach_findings(corpus_plans, touches)
    plans = selection.apply_filters(selection.select_lineage(corpus_plans, target, args), args)
    root_id = target.id if target else None
    key, reverse = selection.sort_key(args, corpus_plans), selection.sort_descending(args)
    if args.format != formats.TABLE:
        records = tree_module.as_records(plans, key=key, reverse=reverse, root_id=root_id)
        if args.format == "tsv":
            records = tree_module.flatten(records)
        formats.emit(records, args.format, sys.stdout, record_module.FIELDS)
        return 0
    return _render_table_or_empty(
        corpus_plans,
        plans,
        args,
        lambda on_color, short_ids: tree_module.render_grouped(
            plans,
            on_color,
            key=key,
            reverse=reverse,
            short_ids=short_ids,
            root_id=root_id,
        ),
    )


def cmd_show(args) -> int:
    plans, _, touches = corpus.load_derived()
    target = corpus.by_id(plans, args.id)
    if target is None:
        report(_no_such_plan(plans, args.id))
        return 1
    found = selection.attach_findings(plans, touches).get(target.id, [])
    if args.format != formats.TABLE:
        record = {**record_module.as_dict(target), "body": target.body}
        formats.emit([record], args.format, sys.stdout, (*record_module.FIELDS, "body"))
        return 0

    on_color = style.enabled(sys.stdout, args.color)
    lines, paged = show.page_lines(target, found, args, on_color=on_color)
    if paged:
        pager.page(lines)
    else:
        for line in lines:
            print(line)
    return 0


def _apply_tag_edit(target, args) -> None:
    """Apply --clear-tags, --remove-tag, --add-tag in order.

    Existing tags are normalized on any edit, so a hand-written `Auth`
    self-heals the next time `set` touches tags.
    """
    if not (args.clear_tags or args.remove_tag or args.add_tag):
        return
    current = set() if args.clear_tags else tags_module.normalized(target.tags)
    current -= set(args.remove_tag or ())
    current |= set(args.add_tag or ())
    if current:
        target.fields["tags"] = tags_module.render(sorted(current))
    else:
        target.fields.pop("tags", None)


_UNQUOTED_FIELDS = ("tags", "pinned")


def _change_value(key: str, value: str, short_ids: dict) -> str:
    """A frontmatter value as `set` and `backfill` print it: quoted, a parent as its short id."""
    if key in _UNQUOTED_FIELDS:
        return value
    if key == "parent":
        value = short_ids.get(value, value)
    return f"'{value}'"


def _describe_field_changes(before: dict, after: dict, short_ids: dict) -> list[str]:
    changes = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if old is None:
            changes.append(f"{key}: set to {_change_value(key, new, short_ids)}")
        elif new is None:
            changes.append(f"{key}: cleared")
        else:
            old_text = _change_value(key, old, short_ids)
            new_text = _change_value(key, new, short_ids)
            changes.append(f"{key}: {old_text} -> {new_text}")
    return changes


def _require_set_changes(args) -> None:
    if args.clear_tags and (args.add_tag or args.remove_tag):
        raise UsageError("--clear-tags cannot be combined with --add-tag or --remove-tag")
    both = sorted(set(args.add_tag or ()) & set(args.remove_tag or ()))
    if both:
        raise UsageError(f"tag '{both[0]}' is in both --add-tag and --remove-tag")
    requested = (
        args.status,
        args.unpin,
        args.intent,
        args.parent,
        args.clear_parent,
        args.project,
        args.clear_project,
        args.add_tag,
        args.remove_tag,
        args.clear_tags,
    )
    if all(value in (None, False) for value in requested):
        raise UsageError("nothing to set; name a field flag such as --status or --add-tag")


def _apply_project_edit(target, args) -> None:
    if args.clear_project:
        target.fields.pop("project", None)
    elif args.project is not None:
        resolved = selection.resolve_project(args.project)
        if not resolved:
            raise UsageError("--project needs a non-empty value; use --clear-project to remove it")
        if not frontmatter.is_valid_value(resolved):
            raise UsageError(f"invalid project: '{resolved}'; {_PROJECT_FORM}")
        target.fields["project"] = resolved


def _apply_parent_edit(targets, plans, args) -> None:
    """Cycles are checked with every target's new parent in place at once."""
    if args.clear_parent:
        for target in targets:
            target.fields.pop("parent", None)
    elif args.parent is not None:
        parent_plan = corpus.by_id(plans, args.parent)
        if parent_plan is None:
            raise _Refused(_no_such_plan(plans, args.parent))
        parent_of = {p.id: p.fields.get("parent") for p in plans}
        parent_of.update({target.id: parent_plan.id for target in targets})
        if any(lineage.in_cycle(target.id, parent_of) for target in targets):
            raise UsageError(f"--parent '{parent_plan.id}' would create a cycle")
        for target in targets:
            target.fields["parent"] = parent_plan.id


def _apply_status_edit(target, args) -> None:
    for field in ("status", "intent"):
        value = getattr(args, field, None)
        if value is not None:
            target.fields[field] = value
    if args.status is not None:
        target.fields["pinned"] = "true"
    if args.unpin:
        target.fields.pop("pinned", None)


def _resolve_targets(plans, values):
    """The distinct plans `values` name, in order, and the `_no_such_plan`
    message for the first value that resolves to none."""
    targets = {}
    for value in values:
        target = corpus.by_id(plans, value)
        if target is None:
            return [], _no_such_plan(plans, value)
        targets.setdefault(target.id, target)
    return list(targets.values()), None


def _no_tag_notes(targets, args, short_ids) -> list[str]:
    """Why a `--remove-tag` changed nothing: each target lacking a tag it was asked to drop."""
    return [
        f"{short_ids.get(target.id, target.id)} has no tag '{tag}'"
        for target in targets
        for tag in args.remove_tag or ()
        if tag not in tags_module.normalized(target.tags)
    ]


def _no_changes_message(targets, args, short_ids) -> str:
    notes = _no_tag_notes(targets, args, short_ids)
    return "; ".join(["no changes", *notes])


def _print_set_changes(changed, short_ids, args) -> None:
    """One `field: change` line each; with several plans, each block is
    headed by the plan's short id."""
    suffix = " (dry run)" if args.dry_run else ""
    headed = len(args.ids) > 1
    for target, changes in changed:
        if headed:
            print(short_ids.get(target.id, target.id))
        for change in changes:
            print(f"{'  ' if headed else ''}{change}{suffix}")


def _load_targets(plans, ids) -> list:
    targets, error = _resolve_targets(plans, ids)
    if error is not None:
        raise _Refused(error)
    for target in targets:
        if target.lossy:
            raise _Refused(f"{target.path}: not valid UTF-8; left unchanged")
    return targets


def _apply_edits(targets, plans, args, short_ids) -> list:
    """Apply the requested edits and return (target, changes) for each plan they changed."""
    before = {target.id: dict(target.fields) for target in targets}
    for target in targets:
        _apply_project_edit(target, args)
        _apply_tag_edit(target, args)
        _apply_status_edit(target, args)
    _apply_parent_edit(targets, plans, args)
    return [
        (target, changes)
        for target in targets
        if (changes := _describe_field_changes(before[target.id], target.fields, short_ids))
    ]


def _validate_serializable(changed) -> None:
    try:
        for target, _ in changed:
            frontmatter.serialize(target.fields, target.body, target.extras)
    except ValueError as exc:
        raise _Refused(str(exc), code=2) from exc


def _save_changed(changed) -> None:
    for target, _ in changed:
        plan_module.save(target, keep_mtime=True)


def cmd_set(args) -> int:
    _require_set_changes(args)
    plans = corpus.load_all()
    short_ids = shortid.shorten(p.id for p in plans)
    try:
        targets = _load_targets(plans, args.ids)
        changed = _apply_edits(targets, plans, args, short_ids)
        if not changed:
            print(_no_changes_message(targets, args, short_ids))
            return 0
        _validate_serializable(changed)
    except _Refused as refusal:
        report(str(refusal))
        return refusal.code
    _print_set_changes(changed, short_ids, args)
    if not args.dry_run:
        _save_changed(changed)
    return 0


def _backfill(
    *,
    options: backfill_module.Options | None = None,
    dry_run: bool = False,
    only=None,
    sessions=None,
    plans=None,
    touches=None,
    details=None,
) -> list[str]:
    if plans is None or sessions is None:
        plans, sessions = corpus.load_with_sessions()
    if touches is None:
        touches = touches_module.load()
    return backfill_module.run(
        plans,
        sessions,
        touches,
        options=options or backfill_module.Options(),
        dry_run=dry_run,
        only=only,
        details=details,
    )


def _duplicate_ids_message(plans, advice: str) -> str | None:
    duplicates = sorted({p.id for p in check_module.duplicate_ids(plans)})
    if duplicates:
        return f"duplicate plan id(s): {style.quoted(duplicates)}; {advice}"
    return None


def _with_antigravity_workspace(sessions: dict, plan_id: str, text: str) -> dict:
    existing = sessions.get(plan_id)
    if existing and existing.project:
        return sessions
    workspace = hook_module.antigravity_workspace(text)
    project = os.path.basename(workspace) if workspace else ""
    if not project:
        return sessions
    updated = dict(sessions)
    updated[plan_id] = sessions_module.Session(
        slug=plan_id,
        project=project,
        started=existing.started if existing else "",
        prompt=existing.prompt if existing else "",
        ended=existing.ended if existing else "",
    )
    return updated


def _run_cursor_stop() -> int:
    plans, sessions = corpus.load_with_sessions()
    if message := _duplicate_ids_message(plans, "run `pentimento check`"):
        report(message)
        return 1
    _backfill(sessions=sessions, plans=plans)
    print("{}")
    return 0


def _run_post_tool_use(text: str) -> int:
    # PostToolUse treats exit 2 as blocking and surfaces other non-zero exits, so a
    # crash here would visibly interrupt every session -- fail open and silent instead.
    # Antigravity requires a JSON object on stdout, so it gets `{}` in place of plan ids.
    antigravity = False
    try:
        antigravity = hook_module.is_antigravity(text)
        path = hook_module.touched_plan_path(text)
        if path is None:
            return 0
        plans, sessions = corpus.load_with_sessions()
        target = next((p for p in plans if p.path.resolve() == path.resolve()), None)
        if target is None or target.id in {p.id for p in check_module.duplicate_ids(plans)}:
            return 0  # _backfill filters by id, so a shared id would rewrite the other plan too
        if antigravity:
            sessions = _with_antigravity_workspace(sessions, target.id, text)
        changed = _backfill(
            options=backfill_module.Options(max_status=vocabulary_module.PARTIAL),
            only={target.id},
            sessions=sessions,
            plans=plans,
        )
        for plan_id in () if antigravity else changed:
            print(plan_id)
    except Exception:
        if os.environ.get("PENTIMENTO_DEBUG"):
            traceback.print_exc(file=sys.stderr)
    finally:
        if antigravity:
            print("{}")
    return 0


def _read_hook_payload() -> str:
    try:
        return sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        return ""


def cmd_hook(_args) -> int:
    text = _read_hook_payload()
    if hook_module.is_cursor_stop(text):
        return _run_cursor_stop()
    return _run_post_tool_use(text)


def cmd_backfill(args) -> int:
    plans, sessions = corpus.load_with_sessions()
    _report_if_empty(plans)
    advice = "run `pentimento check` and resolve before backfilling"
    if message := _duplicate_ids_message(plans, advice):
        report(message)
        return 1

    only = None
    if args.only:
        targets, error = _resolve_targets(plans, args.only)
        if error is not None:
            report(error)
            return 1
        only = {target.id for target in targets}

    details = {}
    changed = _backfill(
        options=backfill_module.Options(rederive=args.rederive, recreate=args.recreate),
        dry_run=args.dry_run,
        only=only,
        sessions=sessions,
        plans=plans,
        details=details,
    )
    if not args.quiet:
        short_ids = shortid.shorten(p.id for p in plans)
        for plan_id in changed:
            print(plan_id)
            for change in _describe_field_changes(*details[plan_id], short_ids):
                print(f"  {change}")
        if not changed:
            print("no changes")
        elif args.dry_run:
            print(f"{counts.plural(len(changed), 'plan')} would change (dry run)")
        else:
            print(f"{counts.plural(len(changed), 'plan')} updated")
    return 0


def cmd_index(_args) -> int:
    plans, _, _ = corpus.load_derived()
    _report_if_empty(plans)
    index_module.write(plans, corpus.plans_directory())
    print(f"{counts.plural(len(plans), 'plan')} indexed")
    return 0


def _nothing_to_archive() -> str:
    brain = sources_module.antigravity_brain()
    if brain.exists():
        return "no changes"
    return f"no changes; no Antigravity brain at {show.display_path(brain)}"


def cmd_archive(args) -> int:
    changed, failures = archive_module.run(dry_run=args.dry_run)
    for key in changed:
        print(key)
    if not changed:
        if not failures:
            print(_nothing_to_archive())
    elif args.dry_run:
        print(f"{counts.plural(len(changed), 'plan')} would be archived (dry run)")
    else:
        destination = show.display_path(sources_module.antigravity_archive())
        print(f"{counts.plural(len(changed), 'plan')} archived to {destination}")
    for path, error in failures:
        report(f"cannot archive {path}: {error}")
    return 1 if failures else 0


def _render_check_table(findings, plans, *, on_color: bool) -> str:
    columns = (
        table.Column("CODE"),
        table.Column("PLAN"),
        table.Column("MESSAGE", fit=table.WRAP, floor=20),
    )
    short = shortid.shorten(p.id for p in plans)
    rows = [
        ((f.code, (style.RED,)), (short.get(f.id, f.id), ()), (f.message, ())) for f in findings
    ]
    return table.render(columns, rows, on_color=on_color, width=style.terminal_width())


def _narrow_code(codes: list[str]) -> str:
    """The code to narrow by: the one present, or a placeholder when several are."""
    return codes[0] if len(codes) == 1 and codes[0] in selection.FINDING_CODES else "<code>"


def _wrap_hint(text: str, width: int | None) -> list[str]:
    """`text` wrapped to `width`, continuation lines indented two spaces."""
    if width is None:
        return [text]
    first = style.wrap(text, width)[0]
    rest = text[len(first) :].strip()
    if not rest:
        return [first]
    return [first, *(f"  {line}" for line in style.wrap(rest, width - 2))]


def _print_check_table(findings, plans, args) -> None:
    on_color = style.enabled(sys.stdout, args.color)
    if findings:
        print(_render_check_table(findings, plans, on_color=on_color))
        print()
    plan_count = counts.plural(len(plans), "plan")
    finding_count = counts.plural(len(findings), "finding")
    print(style.paint(f"{plan_count} checked, {finding_count}", style.DIM, on=on_color))
    codes = sorted({f.code for f in findings})
    hints = [f"{code}: {check_module.HINTS[code]}" for code in codes]
    if findings:
        hints.append(f"narrow with: pentimento list --finding {_narrow_code(codes)}")
    width = style.terminal_width()
    for hint in hints:
        for line in _wrap_hint(hint, width):
            print(style.paint(line, style.DIM, on=on_color))


def cmd_check(args) -> int:
    skips = []
    plans, _, touches = corpus.load_derived(skips)
    _report_if_empty(plans)
    findings = check_module.run(plans, touches, skips=skips)
    if args.format == formats.TABLE:
        _print_check_table(findings, plans, args)
    else:
        columns = tuple(f.name for f in dataclasses.fields(check_module.Finding))
        formats.emit([dataclasses.asdict(f) for f in findings], args.format, sys.stdout, columns)
    return 1 if findings else 0


def cmd_history(args) -> int:
    plans = corpus.load_all()
    target = corpus.by_id(plans, args.id)
    if target is None:
        report(_no_such_plan(plans, args.id))
        return 1

    plan_touches = touches_module.load().get(target.id, [])
    if args.format != formats.TABLE:
        formats.emit(
            history_module.as_records(target.id, plan_touches),
            args.format,
            sys.stdout,
            history_module.FIELDS,
        )
        return 0
    if not plan_touches:
        report(
            history_module.EMPTY_MESSAGE.format(
                plan_id=target.id, directory=sessions_module.sessions_directory()
            )
        )
        return 0
    on_color = style.enabled(sys.stdout, args.color)
    short_ids = shortid.shorten(p.id for p in plans)
    print(history_module.render(target.id, plan_touches, on_color, short_ids))
    return 0


def cmd_completion(args) -> int:
    sys.stdout.write(completion.script(args.shell))
    return 0


COMMANDS = {
    "list": cmd_list,
    "tree": cmd_tree,
    "show": cmd_show,
    "set": cmd_set,
    "backfill": cmd_backfill,
    "hook": cmd_hook,
    "index": cmd_index,
    "archive": cmd_archive,
    "check": cmd_check,
    "history": cmd_history,
    "completion": cmd_completion,
}


def _silence_stdout() -> None:
    """Point stdout at devnull so the interpreter's exit-time flush of a broken pipe stays quiet."""
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, sys.stdout.fileno())
    os.close(devnull)


def _dispatch(argv) -> int:
    if argv and argv[0] == "__complete":
        code = completion.complete(argv[1:])
    else:
        parser = build_parser()
        args, extra = parser.parse_known_args(argv)
        if extra:
            args.command_parser.error(f"unrecognized arguments: {' '.join(extra)}")
        try:
            code = COMMANDS[args.command](args)
        except (UsageError, columns_module.EmptySelectionError) as exc:
            args.command_parser.error(str(exc))
    sys.stdout.flush()
    return code


def _describe_os_error(exc: OSError) -> str:
    if exc.filename and exc.strerror:
        return f"{exc.filename}: {exc.strerror}"
    return str(exc)


def _replace_unencodable_output() -> None:
    """Print `?` for characters the stdout encoding lacks instead of raising."""
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="replace")


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    _replace_unencodable_output()
    try:
        return _dispatch(argv)
    except BrokenPipeError:
        _silence_stdout()
        return 141
    except OSError as exc:
        report(_describe_os_error(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
