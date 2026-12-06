"""Which plans a command acts on, and in what order: filters, date window, sort, lineage."""

from __future__ import annotations

import datetime
from pathlib import Path

from pentimento import check as check_module
from pentimento import shortid
from pentimento import tags as tags_module
from pentimento import times as times_module
from pentimento import tree as tree_module
from pentimento import vocabulary as vocabulary_module
from pentimento.usage import UsageError

_MIN_INSTANT = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
_MIN_DATE = datetime.date.min


def _rank(value: str, order: tuple[str, ...]) -> int:
    try:
        return order.index(value)
    except ValueError:
        return len(order)


SORT_KEYS = {
    "modified": lambda p, short_ids: (p.modified, p.id),
    "created": lambda p, short_ids: (
        p.created_date or _MIN_DATE,
        p.created_at or _MIN_INSTANT,
        p.id,
    ),
    "id": lambda p, short_ids: (short_ids[p.id], p.id),
    "status": lambda p, short_ids: (
        _rank(p.status, vocabulary_module.STATUS_ORDER),
        p.modified,
        p.id,
    ),
    "intent": lambda p, short_ids: (
        _rank(p.intent, vocabulary_module.INTENT_VALUES),
        p.modified,
        p.id,
    ),
    "title": lambda p, short_ids: (p.title.casefold(), p.id),
}
SORT_CHOICES = tuple(SORT_KEYS)

FINDING_CODES = tuple(code for code in check_module.HINTS if code != "unreadable-file")

ORDER_ASC, ORDER_DESC = "asc", "desc"
ORDER_CHOICES = (ORDER_ASC, ORDER_DESC)

DATE_CHOICES = ("created", "modified")


def sort_key(args, corpus_plans):
    """Total-order key for `--sort`; `id` sorts by the short id the tables display."""
    short_ids = shortid.shorten(p.id for p in corpus_plans)
    key = SORT_KEYS[args.sort]
    return lambda p: key(p, short_ids)


def sort_descending(args) -> bool:
    return args.order == ORDER_DESC


def resolve_project(value: str) -> str:
    """`.` resolves to the current directory's name -- exactly how `backfill`
    derives `project` from a session's `cwd`."""
    return Path.cwd().name if value == "." else value


def _plan_day(plan, which: str):
    if which == "created":
        return plan.created_date
    return times_module.local_day(plan.modified)


def _require_valid_dates(args) -> None:
    if args.date is not None and args.since is None and args.until is None:
        raise UsageError("--date requires --since or --until")
    if args.since is not None and args.until is not None and args.since > args.until:
        raise UsageError(f"--since '{args.since}' is after --until '{args.until}'")


def _within_dates(plans, args):
    which = args.date or "modified"
    kept = []
    for plan in plans:
        day = _plan_day(plan, which)
        if day is None:
            continue
        if args.since is not None and day < args.since:
            continue
        if args.until is not None and day > args.until:
            continue
        kept.append(plan)
    return kept


def finding_requested(args) -> bool:
    """`--finding` is `False` when absent and `None` when bare: argparse checks
    a string `const` against `choices` on some Python versions."""
    return args.finding is not False


def _has_finding(plan, code: str | None) -> bool:
    return bool(plan.findings) if code is None else code in plan.findings


def _findings_by_id(plans, touches) -> dict[str, list[check_module.Finding]]:
    by_id: dict[str, list[check_module.Finding]] = {}
    for finding in check_module.run(plans, touches):
        by_id.setdefault(finding.id, []).append(finding)
    return by_id


def attach_findings(plans, touches) -> dict[str, list[check_module.Finding]]:
    """Set each plan's `findings` from a check over `plans`, which must be
    the whole corpus so lineage findings stay correct."""
    by_id = _findings_by_id(plans, touches)
    for p in plans:
        p.findings = sorted({f.code for f in by_id.get(p.id, [])})
    return by_id


def _attribute_predicates(args) -> list:
    predicates = []
    if args.status:
        predicates.append(lambda p: p.status == args.status)
    if args.intent:
        predicates.append(lambda p: p.intent == args.intent)
    if args.project is not None:
        project = resolve_project(args.project)
        predicates.append(lambda p: p.project == project)
    if args.source:
        predicates.append(lambda p: p.source == args.source)
    if args.starred:
        predicates.append(lambda p: p.intent in vocabulary_module.STARRED_INTENTS)
    return predicates


def _text_predicates(args) -> list:
    predicates = []
    if args.tag:
        wanted = set(args.tag)
        predicates.append(lambda p: wanted <= tags_module.normalized(p.tags))
    if args.grep is not None:
        predicates.append(lambda p: args.grep.search(p.title + "\n" + p.body))
    if args.title is not None:
        predicates.append(lambda p: args.title.search(p.title))
    if finding_requested(args):
        predicates.append(lambda p: _has_finding(p, args.finding))
    return predicates


def apply_filters(plans, args):
    _require_valid_dates(args)
    predicates = [*_attribute_predicates(args), *_text_predicates(args)]
    kept = [p for p in plans if all(predicate(p) for predicate in predicates)]
    if args.since is not None or args.until is not None:
        kept = _within_dates(kept, args)
    return kept


def select_lineage(corpus_plans, target, args):
    """`target` plus its descendants, and with `--ancestors` the path down
    from its topmost ancestor. The whole corpus when there is no target."""
    if target is None:
        return corpus_plans
    selected = tree_module.subtree(corpus_plans, target)
    if args.ancestors:
        below = {p.id for p in selected}
        selected = [
            p for p in tree_module.spine(corpus_plans, target) if p.id not in below
        ] + selected
    return selected


def apply_limit(plans, args):
    """Keep the N highest-sorting rows, in the chosen order: the tail under `--order asc`,
    the head under `desc`."""
    if args.limit is None:
        return plans
    if args.limit == 0:
        return []
    return plans[: args.limit] if sort_descending(args) else plans[-args.limit :]
