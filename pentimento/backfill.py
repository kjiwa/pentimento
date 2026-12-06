"""Gap-fill intent, created, project, and parent in plan frontmatter, and advance status."""

from __future__ import annotations

import dataclasses

from pentimento import frontmatter, lineage, status, times, vocabulary
from pentimento import plan as plan_module
from pentimento import touches as touches_module


def _created_date(target) -> str:
    return times.local_date(target.created_at) or target.started[:10]


def _derive_project(target, sessions, touches) -> str | None:
    session = sessions.get(touches_module.author(touches.get(target.id, []), target.id))
    if session and session.project:
        return session.project
    return target.fields.get("project")


@dataclasses.dataclass(frozen=True)
class Options:
    rederive: bool = False
    recreate: bool = False
    max_status: str | None = None


def _derive_status(target, fields: dict[str, str], options: Options) -> str | None:
    """The status to write, or None to leave `fields` as they are."""
    existing = fields.get("status")
    derived = status.derive_status(target.body, target.extras)
    if options.max_status and status.rank(derived) > status.rank(options.max_status):
        derived = options.max_status
    if existing is None:
        return derived
    if existing == vocabulary.SUPERSEDED or fields.get("pinned") == "true":
        return None
    if options.rederive or status.rank(derived) > status.rank(existing):
        return derived
    return None


def _derive_project_field(target, fields: dict[str, str], sessions, touches, options) -> None:
    if not (options.rederive or "project" not in fields):
        return
    project = _derive_project(target, sessions, touches)
    if project and frontmatter.is_valid_value(project):
        fields["project"] = project


def _derive_parent_field(target, fields: dict[str, str], candidates, sessions, options) -> None:
    if not (options.rederive or "parent" not in fields):
        return
    parent_id = lineage.derive_parent(target, candidates, sessions, project=fields.get("project"))
    if parent_id:
        fields["parent"] = parent_id
    elif options.rederive:
        fields.pop("parent", None)


def derive_fields(
    target, candidates, sessions, touches, options: Options = Options()
) -> dict[str, str]:
    """Fields to backfill for `target`."""
    fields = dict(target.fields)
    fields.setdefault("intent", vocabulary.DEFAULT_INTENT)
    fields.setdefault("created", _created_date(target))
    if options.recreate:
        fields["created"] = _created_date(target)
    if (derived_status := _derive_status(target, fields, options)) is not None:
        fields["status"] = derived_status
    _derive_project_field(target, fields, sessions, touches, options)
    _derive_parent_field(target, fields, candidates, sessions, options)
    return fields


def derive_all(plans, sessions, touches, options: Options = Options()) -> dict:
    """`derive_fields` for every plan, keyed by path, with parent cycles pruned."""
    fields_by_path = {
        target.path: derive_fields(target, plans, sessions, touches, options) for target in plans
    }
    parent_of = {target.id: fields_by_path[target.path].get("parent") for target in plans}
    for target in plans:
        if parent_of[target.id] and lineage.in_cycle(target.id, parent_of):
            fields_by_path[target.path].pop("parent", None)
            parent_of[target.id] = None
    return fields_by_path


def run(
    plans,
    sessions=None,
    touches=None,
    *,
    options: Options = Options(),
    dry_run: bool = False,
    only=None,
    details: dict | None = None,
) -> list[str]:
    """Backfill frontmatter across `plans`. Returns ids that were changed.

    `details`, when given, receives `id -> (fields before, fields after)` for
    each changed plan.

    `only`, when given, restricts writes to those ids; derivation still spans all `plans`.
    """
    new_fields_by_path = derive_all(plans, sessions or {}, touches or {}, options)

    rendered = {
        target.path: frontmatter.serialize(
            new_fields_by_path[target.path], target.body, target.extras
        )
        for target in plans
        if only is None or target.id in only
    }
    changed = []
    for target in plans:
        if target.lossy or target.path not in rendered or rendered[target.path] == target.text:
            continue
        new_fields = new_fields_by_path[target.path]
        changed.append(target.id)
        if details is not None:
            details[target.id] = (dict(target.fields), new_fields)
        if not dry_run:
            target.fields = new_fields
            plan_module.save(target, keep_mtime=True)
    return changed
