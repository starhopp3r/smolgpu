# TapeLoop project settings

Written by `/setup-tapeloop`. Edit by hand or ask TapeLoop to switch the process.

## Process

- **Process**: full

Confirm the shared understanding at the end of the design interview. Track work in GitHub Issues, terms in the glossary and hard-to-reverse decisions in architecture decision records (ADRs).

## Project

- **Template**: ihp (digital), PDK ihp-sg13cmos5l. If these settings disagree with `tt_status` or `.tapeloop/project.json`, use those sources.
- **Target shuttle**: ttihp27a, matching GitHub Actions. One tile (a block of chip space) is prepurchased.
- **Tile budget**: at most 1x1. Current size in `info.yaml`: 1x1. Valid sizes: 1x1, 1x2, 2x2, 3x2, 4x2, 6x2, 8x2, 3x4, 4x4, 5x4, 6x4, 8x4. Actual area is known after hardening the design into a physical layout.

## Issue tracker

**GitHub Issues** in `starhopp3r/smolgpu`, through the `gh` CLI. TapeLoop's guard asks the user before every `gh` command that writes (its `gh-write` rule); in print and JSON modes those commands are blocked unless the run passes `--tapeloop-allow gh-write`.

- **Create an issue**: `gh issue create --title "…" --body-file <file>`. Write the body to a temporary file first.
- **Read an issue**: `gh issue view <number> --json number,title,body,labels,comments`.
- **List issues**: `gh issue list --state open --limit 1000 --json number,title,labels` (without `--limit` it stops at 30).
- **Sub-issue of a parent**: put `Part of #<parent>` on the first line of the child's body.
- **Blocking**: put `Blocked by: #<n>, #<n>` on the first line of the body. A ticket is unblocked when every issue it lists is closed.
- **Comment**: `gh issue comment <number> --body-file <file>`.
- **Labels**: `gh issue edit <number> --add-label "<label>"` and `--remove-label "<label>"`, with the label strings from the Triage labels section.
- **Close**: comment with the evidence first, then `gh issue close <number>`.

File issues only in the user's own repository. Before the first `gh issue create` of a session, check the target with `gh repo view --json nameWithOwner` and confirm it with the user when it is not theirs (a fork can default to its parent).

**When a skill says "publish to the issue tracker"**: create a GitHub issue.
**When a skill says "fetch the ticket"**: read it with `gh issue view`.

### Issue workflow

For each issue, start a separate branch from current `main` and commit only the reviewed changes for that issue. Have the user push the branch with `/ship`. Open a pull request against `main` with the test evidence and the issue number. Check CI on the exact head commit before merging; stop on failures or missing approvals. After merge, verify `main`, post the evidence on the issue and confirm it is closed before starting the next dependent issue. Respect TapeLoop's approval prompts at each step.

## Triage labels

| Role | Label in this tracker | Meaning |
|---|---|---|
| `bug` | `bug` | Something is broken |
| `enhancement` | `enhancement` | New behaviour |
| `needs-triage` | `needs-triage` | Waiting for the maintainer to evaluate it |
| `needs-info` | `question` | Waiting for the reporter |
| `ready-for-agent` | `ready-for-agent` | Fully specified; an agent can build it from its brief |
| `ready-for-human` | `ready-for-human` | Needs a person: a judgement call or bench work |
| `wontfix` | `wontfix` | Will not be done |

When a skill names a role, use the label in the second column.

## Documents

- **Specification**: `docs/spec.md`. `/to-spec` writes it and the spec stage reads it. Link relevant ADRs in Decisions and assumptions.
- **Datasheet**: `docs/info.md`. Tiny Tapeout's docs check reads it.
- **Glossary**: `GLOSSARY.md`.
- **ADRs**: `docs/adr/`, numbered `0001-slug.md` upwards.

Read the glossary and the ADRs that touch the area you work in before exploring the design. Use the glossary's terms in everything you write. If a proposal contradicts an ADR, name the ADR and explain why it is worth reopening instead of overriding it.
