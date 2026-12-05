# claude_shared_sttings

Generic Claude Code preferences and subagent definitions, shared so they can be restored on a new machine.

## Contents

| Path | Purpose |
|---|---|
| `CLAUDE.md` | Global preferences: terse answers that lead with the result, with exact names, commands and code, and a rule to load the `jira-cli` skill for Jira work. |
| `agents/Explore.md` | Read-only codebase exploration on Haiku. Overrides the built-in `Explore`, which otherwise runs on Opus with a Claude subscription or Console account. |
| `agents/analyst.md` | Deep analysis and root-cause work. Proposes fixes and does not apply them unless asked. Inherits the main model. |
| `rules/tool-choice.md` | Global rule: read files once, re-read from disk when output is lossy-compressed, delegate to subagents only for context-flooding work. |
| `rules/prefer-otb.md` | Global rule: prefer an off-the-shelf library or tool over hand-rolled code when it meets the requirement; reject it only after a test shows a real failure; required "OTB check" block for any hand-rolled component. |
| `rules/code-review.md` | Global rule: review reports only evidence-backed defects introduced by the diff; "No blocking issues found." is valid; a `.claude/review-ledger.md` file carries rejected items and the 2-round cap so repeated runs stop looping. |
| `agents/researcher.md` | Read-only research that must ground every claim in code or commands it ran. Runs on Sonnet. |
| `skills/jira-cli/SKILL.md` | Skill for reading, searching and (only when asked) writing Jira tickets with `jira-cli`. Covers loading shell credentials, JQL pitfalls and safe write rules. |
| `skills/agentic-sota-radar/` | Skill for a daily (default) or weekly agentic-engineering radar and one-source teardowns: `/agentic-sota-radar [today|week|<N>d|teardown <url>]`. A feed scanner (`feedparser`) skips links already reported or dropped, flags stale feeds and gaps since the last run; offline tests, a source list, a report template and eval cases are included. Maps findings to your own pipeline through a private map at `~/.config/agentic-sota-radar/pipeline-map.md` (template in `references/`). Needs `uv`. |
| `examples/settings.example.json` | Keys to merge into `~/.claude/settings.json`: `CLAUDE_CODE_SUBAGENT_MODEL=sonnet`, `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=60` (auto-compact at 60% of the context window), default model, a `UserPromptSubmit` hook that reminds Claude to load `jira-cli` when a prompt names a ticket key, JQL or Jira, and the caveman and context-mode plugins. |
| `examples/zshrc-headroom.sh` | Shell snippet: route `claude` through the Headroom proxy, protect `Read` results from lossy compression, and turn on Headroom output shaping (`HEADROOM_OUTPUT_SHAPER=1`, 10% holdout). |
| `examples/CLAUDE.local.md.example` | Template for a per-project, untracked `CLAUDE.local.md` with the model-delegation, complete-implementation, tools-over-prompts, propose-first, open-research (design from first principles), no-regex-checks, shared-skill reference, log-read and exhaust-research rules. |
| `scripts/restart-headroom-proxy.sh` | Restart the shared Headroom proxy so a changed `HEADROOM_*` variable takes effect. Has `--dry-run`. |
| `scripts/verify.sh` | Checks that the setup below is active on this machine. Exit code is the number of failed checks. |

## Install

Global preferences go in `~/.claude/`, rules in `~/.claude/rules/`, and subagents in `~/.claude/agents/`:

```sh
git clone https://github.com/carlz2k/claude_shared_sttings.git
cd claude_shared_sttings
cp CLAUDE.md ~/.claude/
mkdir -p ~/.claude/agents
cp agents/*.md ~/.claude/agents/
mkdir -p ~/.claude/rules
cp rules/*.md ~/.claude/rules/
mkdir -p ~/.claude/skills
cp -R skills/* ~/.claude/skills/
```

Back up any existing `~/.claude/CLAUDE.md` first, because `cp` overwrites it.

## Optimized stack (Headroom, context-mode, caveman)

Do these after the Install section, in order. `scripts/verify.sh` checks the result.

1. **Headroom.** Install Headroom, add `examples/zshrc-headroom.sh` to `~/.zshrc`, and start a new shell. `HEADROOM_PROTECT_TOOL_RESULTS=Read` stops `Read` output being compressed into `[N words compressed to M ...]` with garbled headings. Headroom reads it only when the proxy starts, and `headroom wrap claude` reuses an already-running proxy, so after changing it run `scripts/restart-headroom-proxy.sh`. The restart drops the connection of every other session on that proxy for a few seconds.
2. **Settings.** Merge `examples/settings.example.json` into `~/.claude/settings.json`. Do not overwrite the file: it also holds your hooks and permissions. Then install the `caveman` and `context-mode` plugins through `/plugin`.
3. **Verify.** Run `scripts/verify.sh`. Then `Read` a file of 100+ lines and confirm there is no `words compressed` marker.

Notes:

- `CLAUDE_CODE_SUBAGENT_MODEL=sonnet` makes any subagent call that omits `model` run on Sonnet. The rule in `rules/tool-choice.md` therefore says to always pass `model` explicitly, and to use `sonnet` for analysis.
- With context-mode installed, `WebFetch` is hook-redirected to `ctx_fetch_and_index` plus `ctx_search`, and `ctx_search` is throttled. Batch questions into one `queries` array.
- Caveman is stated in `CLAUDE.md` and also injected by the plugin's hooks. This is redundant but harmless.
- `HEADROOM_PROTECT_TOOL_RESULTS` is not a live-syncable Headroom knob, so a proxy restart is the only way to apply it. `HEADROOM_OUTPUT_SHAPER` and `HEADROOM_OUTPUT_HOLDOUT` also come from the proxy's environment, so restart the proxy after changing them too.
- RTK (a command-output filter that rewrites Bash commands to `rtk <cmd>`) is not part of this stack. Headroom 0.41.0 removed its own RTK integration and `headroom wrap` uninstalls leftover RTK hooks. Headroom already compresses Bash tool results at the proxy, with a recovery path for compressed content, so a second lossy filter in front of it is redundant. On the machine this was written on, RTK saved 0.84M tokens between 2026-10-25 and 2026-11-03, and Headroom saved 65.0M tokens in 30 days (`rtk gain`, `headroom savings`).
- Versions this was verified on: Headroom 0.41.0, Claude Code 2.1.312, macOS.

## Model choice

- Subagent model order: the per-call `model` parameter, then the agent's `model` frontmatter, then `CLAUDE_CODE_SUBAGENT_MODEL`, then the main conversation's model. Verified: a `general-purpose` subagent with `model` omitted ran on Haiku when `CLAUDE_CODE_SUBAGENT_MODEL=haiku` was set, and on Sonnet when `model: "sonnet"` was passed.
- Cheap, context-flooding work such as searches goes to Haiku through `Explore`. Single reads and small edits stay in the main session, because a subagent starts with a cold prompt cache.
- Avoid switching the main session model mid-task. Each model has its own prompt cache.

See the official docs: <https://code.claude.com/docs/en/sub-agents.md> and <https://code.claude.com/docs/en/costs.md>.

## Not included

Project-specific rules, settings and memory notes stay private. So do agents and skills that are symlinks into an employer repository, scripts tied to one repository's build or CI, and work-process skills.
