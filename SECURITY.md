# Security

pentimento reads plan markdown files and, for lineage and history enrichment,
Claude Code session transcripts, Cursor agent transcripts, and the Antigravity
transcript beside each plan, on the machine it runs on. It writes frontmatter
into plan files (`set`, `backfill`, `hook`), `INDEX.md` (`index`) and copies of
Antigravity plans (`archive`) into the plans directory, and a cache of
transcript-derived data (working directories, first prompts, project names,
touched paths) under `$XDG_CACHE_HOME/pentimento`. It does not send that data
anywhere — no network access, no telemetry. The directories are listed under
[environment variables](docs/reference.md#environment-variables).

## Reporting a vulnerability

Please use
[GitHub's private vulnerability reporting](https://github.com/kjiwa/pentimento/security/advisories/new)
for this repository rather than opening a public issue.
