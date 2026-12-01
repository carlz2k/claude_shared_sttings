# Pipeline map (template)

Copy this file to `~/.config/agentic-sota-radar/pipeline-map.md` and fill it in.
It stays on your machine, outside the skill, because it names private code.

The map only says where to look. The pipeline's own README and code own the
facts, and the radar reads them on every run.

## Target

- Name: <the agent pipeline the radar maps findings to>
- Root: <absolute path to the code>
- Overview doc: <path to the README that lists the steps>

## Where to read

| What | Path (relative to root) |
|------|-------------------------|
| Step order / orchestration | <file> |
| Research or planning agents | <dir> |
| Code-generation agents | <dir> |
| Tool definitions and schemas | <dir> |
| Sandbox or live execution | <dir> |
| Human gates and retries | <file> |
| Resume / session state | <file> |
| Evals and validation | <dir> |
| Prompts and bundled skills | <dir> |

## Primitive-to-area hints

- Context engineering -> <research steps, prompts, skills>
- Tool-calling protocol, MCP, tool schemas -> <agent construction, tool code>
- Sandboxing -> <execution step>
- Deterministic vs agentic control loop -> <orchestrator, gates, retries>
- Session state, branching -> <resume logic>
- Trajectory-level evals -> <validation, benchmarks>
