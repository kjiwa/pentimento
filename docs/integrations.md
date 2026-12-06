# Integrations

Wiring pentimento into Claude Code, Cursor, and Antigravity, and `check` into CI. Start here
to persist derived fields without running `backfill` by hand, or to let an
agent search past plans on its own. Views derive `project`, `status`, `intent`,
`created`, and `parent` live, so the hooks are optional: they write those
values into frontmatter, which keeps them after Claude Code prunes a
transcript and makes them visible to other tools.

## Claude Code

Two hooks, split by what each field needs to be persisted:

- A `PostToolUse` hook on `Write|Edit` runs `pentimento hook` after every
  plan-file write and persists that plan's derived fields on the spot; what it fills is in
  [reference.md](reference.md#flags).
- A `SessionEnd` hook runs `pentimento backfill` as a full sweep, which
  advances `status` to `complete`. `SessionEnd` supports a `matcher` on the
  exit reason (`clear`, `resume`, `logout`, `prompt_input_exit`, `other`) if
  you want to filter which exits trigger it; leaving it unset runs on every
  exit reason.

Copy [integrations/claude/settings-snippet.json](../integrations/claude/settings-snippet.json)
into `~/.claude/settings.json` (or `.claude/settings.json` in a project, to
scope the hooks to that repo). `pentimento hook` always exits 0, so it never blocks a write, and Claude
Code does not feed the changed ids it prints to the model; `backfill --quiet`
prints nothing; keep each to the one command, and use `backfill --dry-run` from a
terminal to see what a sweep would change before it runs unattended.

Two gaps the hooks don't close: `--rederive` is the correction for a `parent`
that was derived from a transient preamble reference; and a wholesale
re-`Write` of a plan file (as opposed to an edit) replaces the frontmatter
outright, dropping every operator-set field (`intent`, `tags`, `pinned`,
`parent`). The next `backfill` refills only what it derives: `intent` at its
default, `created`, `project`, `parent`, and `status`. Views keep showing
them meanwhile.

Both hooks run the plain, monotonic form of `backfill` — never `--rederive`
— so neither ever sets or clears `pinned`, and both leave a pinned `status`
alone. Pinning and unpinning are operator actions only, via `pentimento set`.

A `/plans` slash command passes `$ARGUMENTS` straight through to
`pentimento` — `/plans` alone runs `pentimento list`, and `/plans tree
--project platform`, `/plans show <id>`, or `/plans set <id> --intent active`
run verbatim; if `pentimento` isn't on `$PATH` it reports that and stops.
Copy [integrations/claude/commands/plans.md](../integrations/claude/commands/plans.md)
to `~/.claude/commands/plans.md`.

### `prior-plans` skill

`/plans` is a command you type; it is marked so Claude never invokes it on
its own. The [`prior-plans` skill](../integrations/claude/skills/prior-plans/SKILL.md)
is the model-invoked counterpart: when Claude is about to plan a change to
CI, deploys, auth, cost, or anything another project may already have
decided, it searches every project's plans with `pentimento list --title` and
`--grep`, reads the best matches with `pentimento show <id> --full`, and cites
them in the new plan. That is how a decision recorded in one project reaches
the plan for another without you remembering to hand it over. It finds plans
by title, so it works on plans you never tagged; tags and an accurate `status`
only sharpen the result.

Install it for every project by copying the directory into your user skills:

```sh
mkdir -p ~/.claude/skills
cp -R integrations/claude/skills/prior-plans ~/.claude/skills/
```

Without a checkout, fetch the one file instead:

```sh
mkdir -p ~/.claude/skills/prior-plans
curl -fsSL -o ~/.claude/skills/prior-plans/SKILL.md \
  https://raw.githubusercontent.com/kjiwa/pentimento/main/integrations/claude/skills/prior-plans/SKILL.md
```

To scope it to one repository, use `.claude/skills/prior-plans/` inside that
repository instead. Claude Code picks the skill up in a new session; ask it to
plan a change to a shared workflow and it should run `pentimento list --title
...` before proposing anything. Like `/plans`, it needs `pentimento` on
`$PATH` and reports that and stops if it is missing.

### Triage nudge

A plan is unfindable later when it has run (`status` is `partial` or
`complete`) but has no `intent` (`unset`) or no `tags`. Neither field can be
derived, and the end of execution is when nobody remembers to set them.
`pentimento check` already names the tag case for a subplan of a tagged
thread (`unadopted-tag`), with the tags to add.

A `PostToolUse` hook on `Write|Edit` can record each plan a session writes,
and a `Stop` hook can check those plans against that rule with `pentimento
list --format tsv` and exit 2, which blocks the stop and returns its stderr
to Claude. Have the message name the plan and ask for a tag and an intent to
propose to you; both are operator-owned, so Claude should not set them
unasked. Drop each id from the record once raised so a plan nags once, which
also keeps the `Stop` hook from re-firing on itself.

This is a pattern to adapt, not a shipped script: the hooks depend on how
your harness names sessions and where it keeps state.

## Cursor

One `stop` hook runs `pentimento hook` when the agent loop ends; it backfills
every plan. Copy
[integrations/cursor/hooks.json](../integrations/cursor/hooks.json) to
`~/.cursor/hooks.json`, or merge its `stop` entry into an existing file;
Cursor reloads hooks on save. The hook prints `{}` because Cursor expects
JSON on stdout. On failure it exits 1 with the error on stderr, and Cursor
shows it in the Hooks output channel. A `hooks.json` that still runs
`pentimento backfill --quiet` keeps working.

Cursor runs the hook with its own `PATH`, so `pentimento` must be on it; a
missing binary appears in that channel. If `status` stops advancing, run
`pentimento check` to diagnose it.

There is no per-edit hook: Cursor's plan writes and Build's todo updates fire
no file-edit hook, so status refreshes when the agent loop ends, not on each
edit. Set `CURSOR_PLANS_DIR` if plans live outside the default directories;
see [reference.md](reference.md#environment-variables).

A Cursor plan's `project` and prompt lineage come from Cursor's agent
transcripts (`CURSOR_SESSIONS_DIR`, default `~/.cursor/projects`). They feed
only those two fields, never `history` or `status-behind-history`.

Matching is by name. Exactly one transcript must name the plan, through a
`CreatePlan` call whose `name` equals the plan's frontmatter `name`, and no
other plan may share that `name`. Otherwise `project` and prompt lineage stay
unset, and `parent` comes only from the body-preamble reference scan.

`project` is the name of the workspace directory: the ancestor of a
tool-call path argument (`path`, `target_directory`, `file_path`) whose
encoding is the transcript's project directory name. The workspace root
itself and paths outside `$HOME` count. A transcript with no such path, or
with several ancestors sharing that encoding, leaves `project` unset.

## Antigravity

Antigravity writes each plan to `~/.gemini/antigravity/brain/<conversation>/<name>.md`
with a `<name>.md.metadata.json` sidecar beside it; both are required for
pentimento to see it. `task.md` and `walkthrough.md`, which Antigravity writes
there too, are not plans. The id is the filename stem, except that
`implementation_plan.md`, the name Antigravity gives every conversation by
default, becomes `implementation_plan-<first 8 of the conversation id>`. Set
`ANTIGRAVITY_BRAIN_DIR` to read another brain directory; see
[reference.md](reference.md#environment-variables).

One `PostToolUse` hook backfills a plan as it is edited. Copy
[integrations/antigravity/hooks.json](../integrations/antigravity/hooks.json) to
`~/.gemini/config/hooks.json`, or merge its `pentimento` entry into an existing
file, and restart Antigravity. The matcher is a regex on the tool name; it limits
the hook to the tools that write files (`write_file`, `edit_file`,
`write_to_file`, `replace_file_content`, and variants of it),
and `pentimento hook` ignores any other path itself. Antigravity requires a JSON
object on stdout, so the hook prints `{}` and never plan ids, and, like the
other hooks, fails open. Like the Claude Code hook, it caps `status` at
`partial`.

Antigravity hooks run with their own `PATH`, so `pentimento` must be on it.
Agent commands run under the terminal sandbox, which sees only the workspace and
system directories, so `pentimento` fails with `operation not permitted` until
Settings > General > Global Permissions grants `read_file` on its executable's
directory and Python environment (`~/.local/bin` and `~/.local/share/uv` for
`uv tool install`), on the source tree for an editable install, and on the plan
directories, plus `write_file` on `~/.cache/pentimento`. The Claude Code and
Cursor transcript directories need no grant, but without one, sandboxed `history`
and fields derived from those transcripts come up empty. If `status` stops
advancing, run `pentimento check`.

A live plan reads its own conversation's transcript, `.system_generated/logs/
transcript.jsonl` in the same directory, so there is no matching rule:

- `project` is the name of the first working directory a command ran in that is
  outside `~/.gemini`. When a transcript has no command `Cwd`, `pentimento hook`
  falls back to the payload's `cwd` or `workspacePaths`, and transcript reads
  vote non-dotfile paths under `$HOME` against known roots and enclosing `.git`
  directories. A tie or no match leaves `project` unset.
- `created` and `modified` come from the earliest and latest step timestamps.
- The first user request (inside `<USER_REQUEST>`) feeds prompt lineage, so
  `Follow-up to schema_plan.md` yields `parent: schema_plan`. Prompt and
  preamble lineage resolves parents across sources (for example, an Antigravity
  plan referencing a Claude Code parent in the same project).

Like Cursor's, these transcripts feed only those fields, never `history`.

Antigravity has no retention setting and conversations can be lost.
`pentimento archive` copies each plan and its sidecar to
`antigravity/<conversation>/` under `AGENT_PLANS_DIR`; no installed hook runs
it. pentimento reads that archive after the brain, so an archived copy appears
once its live plan is gone or unreadable. To restore, clone or sync the plans
directory.

- `archive` deletes nothing, but overwrites any copy that differs from its live
  plan. Keep the plans directory under version control.
- A renamed or deleted live plan leaves its copy, which then appears. Remove the
  copy to drop the plan.
- An archived plan has no transcript. Run `pentimento backfill` before
  `archive`, or `project` stays empty and `created` comes from file times.

## `check` in CI

`check` exits 1 on any finding, so it plugs into CI as a plain step:

```yaml
- run: pentimento check
```

See [docs/troubleshooting.md](troubleshooting.md) for what each finding code
means.
