> **Archived.** oz continues as [scarecrow](https://github.com/kamachameleon54/scarecrow). Use that repo.

# oz

Skills for building and running a hybrid second brain with Claude Code or Codex. A hybrid second brain is a plain-markdown folder where context (sources, compiled notes, meeting records, decisions) sits beside the work it produced (deliverables, status files), governed by one rules file the agent reads first.

The pattern starts from Andrej Karpathy's [LLM Wiki idea file](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) and adds two parts the gist leaves open: work kept beside its context, and a corrections register with scheduled upkeep.

## What's in it

| Skill | What it does |
|---|---|
| `scarecrow` | Builds a new second brain, or adopts an existing notes folder or Obsidian vault without moving anything: `AGENTS.md` rules with a `CLAUDE.md` pointer, `raw/` sources compiled to `wiki/`, project folders with `received/` and `deliverables/`, `open-questions.md`, a corrections register, and a bundled check script. |
| `handoff` | Drafts a self-contained prompt that carries unfinished work into a new session. In a scarecrow brain it points at each project's `status.md` and `open-questions.md` instead of restating them. |
| `capsule` | Files a compaction document that keeps the reasoning behind finished work, routed by the brain's own rules, so the source chats can be deleted. |

Two more skills, `ingest` and `health-check`, are planned for later releases.

## Install

### Claude Code

```bash
claude plugin marketplace add kamachameleon54/oz
```

```bash
claude plugin install oz@oz
```

Skills run as `/oz:scarecrow`, `/oz:handoff`, and `/oz:capsule`, or trigger on their own when a request matches.

### Codex

```bash
codex plugin marketplace add kamachameleon54/oz
```

```bash
codex plugin add oz@oz
```

Codex reads this repository's Claude-format marketplace and plugin files directly.

### Without the plugin system

Copy a folder from `plugins/oz/skills/` into `~/.claude/skills/` (Claude Code) or `~/.agents/skills/` (Codex).

## Requirements

Python 3 for scarecrow's `check_brain.py`. Any markdown viewer works for reading the brain; Obsidian is optional.

## License

MIT. See [LICENSE](LICENSE).
