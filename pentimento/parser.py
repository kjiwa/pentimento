"""The argparse tree: every command's flags, help, and argument types."""

from __future__ import annotations

import argparse
import datetime
import importlib.metadata
import re
import sys
import textwrap

from pentimento import columns as columns_module
from pentimento import (
    completion,
    formats,
    listing,
    selection,
    style,
)
from pentimento import (
    sources as sources_module,
)
from pentimento import (
    tags as tags_module,
)
from pentimento import (
    times as times_module,
)
from pentimento import (
    vocabulary as vocabulary_module,
)
from pentimento.usage import report

_DOCS_URL = "https://github.com/kjiwa/pentimento/blob/main/docs"
_ID_HELP = "full id, short id, filename, or path"
_DRY_RUN_HELP = "report what would change, without writing"
_TAG_FORM = "use lowercase letters, digits, and . _ / -, starting with a letter or digit"
_TAG_MATCH_HELP = f"tags match {tags_module.PATTERN}, and matching ignores case"


def _choices_help(text: str, choices, default: str | None = None) -> str:
    listed = f"{text}: {', '.join(choices)}"
    return listed if default is None else f"{listed} (default: {default})"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        report(message)
        sys.exit(2)


def _non_negative_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: '{value}'") from None
    if parsed < 0:
        raise argparse.ArgumentTypeError(f"limit must not be negative: '{value}'")
    return parsed


def _regex(value: str) -> re.Pattern:
    try:
        return re.compile(value, re.IGNORECASE)
    except re.error as exc:
        raise argparse.ArgumentTypeError(f"invalid regex: '{value}'; {exc.msg}") from exc


def _tag(value: str) -> str:
    tag = tags_module.normalize(value)
    if not tags_module.is_valid(tag):
        raise argparse.ArgumentTypeError(f"invalid tag: '{value}'; {_TAG_FORM}")
    return tag


def _when(value: str) -> datetime.date:
    day = times_module.parse_when(value)
    if day is None:
        raise argparse.ArgumentTypeError(
            f"invalid date or age: '{value}'; use YYYY-MM-DD or an age like 14m, 5h, 3d, 2w, 1y"
        )
    return day


def column_spec(value: str) -> columns_module.Selection:
    try:
        return columns_module.parse(value, listing.NAMES)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _add_filter_args(parser):
    group = parser.add_argument_group("filters")
    group.add_argument(
        "--status",
        choices=vocabulary_module.STATUS_ORDER,
        metavar="STATUS",
        help=_choices_help("filter by status", vocabulary_module.STATUS_ORDER),
    )
    group.add_argument(
        "--intent",
        choices=vocabulary_module.INTENT_VALUES,
        metavar="INTENT",
        help=_choices_help("filter by intent", vocabulary_module.INTENT_VALUES),
    )
    group.add_argument(
        "--project", help="filter by project; '.' resolves to the current directory's name"
    )
    group.add_argument(
        "--source",
        choices=sources_module.SOURCE_NAMES,
        metavar="SOURCE",
        help=_choices_help("filter by source", sources_module.SOURCE_NAMES),
    )
    group.add_argument("--starred", action="store_true", help="only active/queued intent")
    group.add_argument(
        "--tag",
        type=_tag,
        action="append",
        help=f"filter by tag; repeatable, every given tag must be present; {_TAG_MATCH_HELP}",
    )
    group.add_argument(
        "--grep",
        metavar="PATTERN",
        type=_regex,
        help="filter by a case-insensitive regex over title and body",
    )
    group.add_argument(
        "--title",
        metavar="PATTERN",
        type=_regex,
        help="filter by a case-insensitive regex over the title",
    )
    group.add_argument(
        "--finding",
        nargs="?",
        metavar="CODE",
        choices=selection.FINDING_CODES,
        const=None,
        default=False,
        help="only plans with a check finding, or with the finding CODE",
    )
    group.add_argument(
        "--since",
        metavar="WHEN",
        type=_when,
        help="only plans on or after WHEN: YYYY-MM-DD or an age (14m, 5h, 3d, 2w, 1y)",
    )
    group.add_argument(
        "--until",
        metavar="WHEN",
        type=_when,
        help="only plans on or before WHEN; same forms as --since",
    )
    group.add_argument(
        "--date",
        choices=selection.DATE_CHOICES,
        metavar="DATE",
        help=_choices_help(
            "which date --since/--until compare", selection.DATE_CHOICES, "modified"
        ),
    )


def _add_sort_args(parser):
    group = parser.add_argument_group("sorting")
    group.add_argument(
        "--sort",
        choices=selection.SORT_CHOICES,
        default="modified",
        metavar="SORT",
        help=(
            f"{_choices_help('sort key', selection.SORT_CHOICES, 'modified')}; "
            "status and intent sort by rank "
            "(status: not-started, partial, complete, superseded, unknown; "
            "intent: active, queued, someday, abandoned, unset), then modified; "
            "title ignores case; id sorts by the displayed short id"
        ),
    )
    group.add_argument(
        "--order",
        choices=selection.ORDER_CHOICES,
        default=selection.ORDER_ASC,
        metavar="ORDER",
        help=_choices_help("sort direction", selection.ORDER_CHOICES, selection.ORDER_ASC),
    )
    return group


def _add_format_args(parser):
    group = parser.add_argument_group("output")
    group.add_argument(
        "--format",
        choices=formats.CHOICES,
        default=formats.TABLE,
        metavar="FORMAT",
        help=_choices_help("output format", formats.CHOICES, formats.TABLE),
    )
    group.add_argument(
        "--color",
        choices=style.COLOR_CHOICES,
        default="auto",
        metavar="COLOR",
        help=_choices_help("color policy", style.COLOR_CHOICES, "auto"),
    )
    return group


def _version() -> str:
    try:
        return importlib.metadata.version("pentimento")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


class _HelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Refills description paragraphs to the terminal width; indented lines
    (Examples) stay verbatim so they remain copy-pasteable."""

    def _split_lines(self, text, width):
        return textwrap.wrap(" ".join(text.split()), width, break_on_hyphens=False)

    def _fill_text(self, text, width, indent):
        lines = []
        paragraph: list[str] = []

        def flush():
            if paragraph:
                filled = textwrap.fill(
                    " ".join(paragraph),
                    width,
                    initial_indent=indent,
                    subsequent_indent=indent,
                    break_long_words=False,
                    break_on_hyphens=False,
                )
                lines.append(filled)
                paragraph.clear()

        for line in text.splitlines():
            if not line.strip():
                flush()
                lines.append("")
            elif line[0] == " ":
                flush()
                lines.append(indent + line)
            else:
                paragraph.append(line.strip())
        flush()
        return "\n".join(lines) + "\n"


def _add_command(sub, name, help, description=None, epilog=None):
    command_parser = sub.add_parser(
        name,
        help=help,
        description=description or help,
        epilog=epilog,
        formatter_class=_HelpFormatter,
    )
    command_parser.set_defaults(command_parser=command_parser)
    return command_parser


def _add_list_command(sub) -> None:
    p_list = _add_command(
        sub,
        "list",
        "flat table of plans",
        description=(
            "One row per plan; by default the row nearest the prompt is the most\n"
            "recent. TAGS and CREATED appear only when a listed plan has them.\n"
            "When the terminal is too narrow for the table, each plan prints as a\n"
            "short record, its title truncated to the width; see\n"
            "docs/reference.md#columns."
        ),
        epilog=(
            "Examples:\n"
            "  pentimento list --starred\n"
            "  pentimento list --project . --status partial\n"
            "  pentimento list --grep auth -n 3\n"
            "  pentimento list --title 'github actions|\\bGHA\\b'\n"
            "  pentimento list --since 1w --status complete\n"
            "  pentimento list --columns status,title,created"
        ),
    )
    _add_filter_args(p_list)
    format_group = _add_format_args(p_list)
    format_group.add_argument(
        "--columns",
        type=column_spec,
        metavar="SPEC",
        help=(
            "which table columns to show and in what order: an absolute, comma-"
            "separated list (e.g. status,title); +name/-name to add/remove from the "
            "default set (write -name as --columns=-name); or 'all'. Names are the "
            f"record fields: {', '.join(listing.NAMES)}. "
            "Table format only; defaults to PENTIMENTO_COLUMNS"
        ),
    )
    sort_group = _add_sort_args(p_list)
    sort_group.add_argument(
        "-n",
        "--limit",
        metavar="N",
        type=_non_negative_int,
        help=(
            "keep only the N highest-sorting rows, by default the N most recent, displayed "
            "in the chosen order (before rendering or emitting); 0 means none"
        ),
    )


def _add_tree_command(sub) -> None:
    p_tree = _add_command(
        sub,
        "tree",
        "lineage tree, grouped by project",
        description=(
            "Plans nested under their parents, grouped by project. <id> is\n"
            "resolved against the whole corpus, so --project is unnecessary; it\n"
            "selects a lineage thread whatever its subplans are tagged."
        ),
        epilog=(
            "Examples:\n  pentimento tree --project .\n  pentimento tree --starred\n"
            "  pentimento tree auth-redesign\n  pentimento tree auth-redesign --ancestors"
        ),
    )
    p_tree.add_argument(
        "id",
        nargs="?",
        help=f"{_ID_HELP}; roots the tree at that plan and every plan beneath it",
    )
    p_tree.add_argument(
        "--ancestors",
        action="store_true",
        help="also show the path down from this plan's topmost ancestor",
    )
    _add_filter_args(p_tree)
    _add_format_args(p_tree)
    _add_sort_args(p_tree)


def _add_show_command(sub) -> None:
    p_show = _add_command(
        sub,
        "show",
        "H1, frontmatter, and the rendered body",
        description=(
            "One plan's H1, frontmatter, and body. On a tty the body clips to\n"
            "the terminal height; --full prints it whole, through $PAGER if it\n"
            "is longer than the terminal."
        ),
        epilog=(
            "Examples:\n  pentimento show api-auth-rollout --full\n"
            "  pentimento show api-auth-rollout --full --no-pager"
        ),
    )
    p_show.add_argument("id", help=_ID_HELP)
    p_show.add_argument("--full", action="store_true", help="print the whole body, unclipped")
    p_show.add_argument("--no-pager", action="store_true", help="with --full, never use a pager")
    _add_format_args(p_show)


def _add_set_command(sub) -> None:
    p_set = _add_command(
        sub,
        "set",
        "rewrite frontmatter in place",
        description=(
            "Rewrite the named plans' frontmatter in place. Only the fields you\n"
            "name change. Every id is resolved before anything is written."
        ),
        epilog=(
            "Examples:\n"
            "  pentimento set api-auth-rollout --intent active\n"
            "  pentimento set api-auth-rollout --status complete --add-tag auth\n"
            "  pentimento set api-auth-rollout --clear-parent\n"
            "  pentimento set auth-cleanup auth-docs --intent someday"
        ),
    )
    p_set.add_argument("ids", nargs="+", metavar="id", help=f"{_ID_HELP}; one or more")
    pin_group = p_set.add_mutually_exclusive_group()
    pin_group.add_argument(
        "--status",
        choices=vocabulary_module.STATUS_ORDER,
        metavar="STATUS",
        help=_choices_help("new status", vocabulary_module.STATUS_ORDER)
        + "; pins it against derivation",
    )
    pin_group.add_argument(
        "--unpin", action="store_true", help="release a pinned status back to derivation"
    )
    p_set.add_argument(
        "--intent",
        choices=vocabulary_module.INTENT_VALUES,
        metavar="INTENT",
        help=_choices_help("new intent", vocabulary_module.INTENT_VALUES),
    )
    parent_group = p_set.add_mutually_exclusive_group()
    parent_group.add_argument(
        "--parent",
        metavar="ID",
        help=f"new parent: {_ID_HELP}; rejected if it would create a cycle",
    )
    parent_group.add_argument("--clear-parent", action="store_true", help="clear parent")
    project_group = p_set.add_mutually_exclusive_group()
    project_group.add_argument(
        "--project", help="new project; '.' resolves to the current directory's name"
    )
    project_group.add_argument("--clear-project", action="store_true", help="clear project")
    p_set.add_argument(
        "--add-tag",
        metavar="TAG",
        type=_tag,
        action="append",
        help=f"add a tag; repeatable; {_TAG_MATCH_HELP}",
    )
    p_set.add_argument(
        "--remove-tag",
        metavar="TAG",
        type=_tag,
        action="append",
        help=f"remove a tag; repeatable; {_TAG_MATCH_HELP}",
    )
    p_set.add_argument(
        "--clear-tags",
        action="store_true",
        help="remove all tags; not combinable with --add-tag or --remove-tag",
    )
    p_set.add_argument("--dry-run", action="store_true", help=_DRY_RUN_HELP)


def _add_backfill_command(sub) -> None:
    p_backfill = _add_command(
        sub,
        "backfill",
        "gap-fill intent/created/project/parent; advance status",
        description=(
            "Gap-fill intent, created, project, and parent for plans missing\n"
            "them, advance status when '## Progress', Cursor todos, or body\n"
            "checkboxes are ahead of it, and write the frontmatter block. To fix\n"
            "one plan, use --only or `pentimento set`; --rederive recomputes\n"
            "derived fields across the whole corpus and cannot change a pinned\n"
            "status."
        ),
        epilog="Examples:\n  pentimento backfill --dry-run",
    )
    p_backfill.add_argument("--dry-run", action="store_true", help=_DRY_RUN_HELP)
    p_backfill.add_argument(
        "--quiet", action="store_true", help="suppress changed-id and field-change output"
    )
    p_backfill.add_argument(
        "--only",
        metavar="ID",
        action="append",
        help=f"{_ID_HELP}; repeatable, restricts writes to the named plans",
    )
    p_backfill.add_argument(
        "--rederive",
        action="store_true",
        help="recompute derived fields across the whole corpus; cannot change a pinned status",
    )
    p_backfill.add_argument(
        "--recreate",
        action="store_true",
        help="recompute created, which is otherwise set once",
    )


def _add_hook_command(sub) -> None:
    _add_command(
        sub,
        "hook",
        "run as a PostToolUse or Cursor stop hook; reads the payload on stdin",
        description=(
            "Read a hook payload on stdin. A PostToolUse payload backfills\n"
            "frontmatter for the plan just written, deriving status capped at\n"
            "partial. Cursor's stop payload backfills every plan and prints {}.\n"
            f"Wiring:\n{_DOCS_URL}/integrations.md"
        ),
        epilog=(
            "Examples:\n"
            '  echo \'{"tool_input": {"file_path": "~/.claude/plans/api-auth.md"}}\' \\\n'
            "    | pentimento hook"
        ),
    )


def _add_index_command(sub) -> None:
    _add_command(
        sub,
        "index",
        "write INDEX.md into the plans directory",
        description=(
            "Write INDEX.md into the plans directory: one linked row per plan,\ngrouped by status."
        ),
        epilog="Examples:\n  pentimento index",
    )


def _add_archive_command(sub) -> None:
    p_archive = _add_command(
        sub,
        "archive",
        "copy Antigravity plans into the plans directory",
        description=(
            "Copy each new or changed Antigravity plan and its sidecar into\n"
            "antigravity/ in the plans directory, because the brain directory can\n"
            "be lost. An archived plan is read when its live copy is gone. Nothing\n"
            "is deleted."
        ),
        epilog="Examples:\n  pentimento archive\n  pentimento archive --dry-run",
    )
    p_archive.add_argument("--dry-run", action="store_true", help=_DRY_RUN_HELP)


def _add_check_command(sub) -> None:
    p_check = _add_command(
        sub,
        "check",
        "validate lineage, vocabulary, status, and tags; exits 1 on any finding",
        description=(
            "Validate lineage, vocabulary, status, and tags across the corpus.\n"
            "Exits 1 when anything is found; finding codes are in\n"
            f"{_DOCS_URL}/troubleshooting.md"
        ),
        epilog=(
            "Examples:\n"
            "  pentimento check\n"
            "  pentimento check --format json\n"
            "  pentimento check --color never"
        ),
    )
    _add_format_args(p_check)


def _add_history_command(sub) -> None:
    p_history = _add_command(
        sub,
        "history",
        "session-touch history for a plan",
        description="Every session that touched one plan, oldest first.",
        epilog="Examples:\n  pentimento history api-auth-cleanup --format json",
    )
    p_history.add_argument("id", help=_ID_HELP)
    _add_format_args(p_history)


def _add_completion_command(sub) -> None:
    p_completion = _add_command(
        sub,
        "completion",
        "print a shell integration script",
        description=(
            "Print an integration script for SHELL to stdout. Source it, or\n"
            "eval its output, to get tab completion for subcommands, flags, and\n"
            "plan ids."
        ),
        epilog=("Examples:\n  pentimento completion bash\n  pentimento completion zsh"),
    )
    p_completion.add_argument(
        "shell", choices=completion.SHELLS, metavar="shell", help=", ".join(completion.SHELLS)
    )


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="pentimento",
        description=(
            "Status, intent, and lineage for Claude Code, Cursor, and Antigravity plan files."
        ),
        epilog=(
            "Plans are read from AGENT_PLANS_DIR (default: ~/.claude/plans),\n"
            "CURSOR_PLANS_DIR, ANTIGRAVITY_BRAIN_DIR (default:\n"
            "~/.gemini/antigravity/brain), and the antigravity/ archive under\n"
            "AGENT_PLANS_DIR; session transcripts from AGENT_SESSIONS_DIR (default:\n"
            "~/.claude/projects) and CURSOR_SESSIONS_DIR (default:\n"
            "~/.cursor/projects). A live Antigravity plan carries its own transcript.\n\n"
            "Run `pentimento <command> --help` for a command's flags."
        ),
        formatter_class=_HelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"pentimento {_version()}")
    sub = parser.add_subparsers(
        dest="command", required=True, title="commands", metavar="<command>"
    )
    _add_list_command(sub)
    _add_tree_command(sub)
    _add_show_command(sub)
    _add_set_command(sub)
    _add_backfill_command(sub)
    _add_hook_command(sub)
    _add_index_command(sub)
    _add_archive_command(sub)
    _add_check_command(sub)
    _add_history_command(sub)
    _add_completion_command(sub)
    return parser
