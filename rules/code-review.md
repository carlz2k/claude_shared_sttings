# Code & design review

A finding is reportable only if ALL hold:
1. It is introduced or exposed by the changed lines. Read surrounding and calling code as needed, but do not report defects that exist only in untouched code.
2. It is in one class: crash or wrong result on a reachable input, data loss or corruption, security flaw (auth, injection, secret exposure), or violation of a requirement you can quote.
3. You can give: `file:line`, a concrete triggering input or sequence, expected vs actual behaviour, and evidence (a failing test or command output you ran, or the exact code path you read).

If a candidate fails 1-3, list it under "Unverified (not blocking)" in one line, at most 3 items. Do not escalate it in later rounds.

Out of scope: style, naming, formatting, alternative designs, inputs no caller produces.

Output: the findings, or exactly "No blocking issues found." An empty result is a successful outcome. Never add findings to fill a response.

## Rounds (state lives in a file, not in memory)

- Ledger: `.claude/review-ledger.md` in the repo (keep it untracked, for example via `.git/info/exclude`). Create it if missing.
- Read the ledger first. Never re-raise an item recorded as `rejected`, `accepted-risk` or `unverified`, unless the code it cites has changed and you can show new evidence.
- Append every finding with: id, `file:line`, verdict (`open`, `fixed`, `rejected`, `accepted-risk`, `unverified`), one-line reason.
- On a follow-up pass, review only the diff since the last ledger entry, plus code it calls or is called by.
- After 2 review-and-fix rounds, stop and summarize the remaining trade-offs for the user. Count rounds from the ledger.

## Why (do not weaken)

- Models asked to find problems over-report: they invent edge cases and "imagined runtime" failures, and repeated stateless passes keep finding new ones (see https://arxiv.org/pdf/2603.00539). Only evidence and external state stop that.
- Self-critique without an external signal does not improve answers (https://arxiv.org/pdf/2310.01798). Tests, command output and the ledger are the external signal.
- Anthropic warns that severity filters like "only report high-severity" are followed literally and drop real findings (https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5). The rule above filters by evidence instead of severity adjectives. For high-stakes reviews, run a coverage-first pass and a separate pass that tries to refute each finding.
