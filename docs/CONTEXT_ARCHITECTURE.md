# SAFi Context Window Architecture

SAFi structures every model call into separate, bounded sections so long multi-step agent runs fit comfortably inside a 64k-token local model context window.

---

## 1. Intellect Context Layout (64k Local Default)

```text
+---------------------------------------------------------------------------+
| 1. System Prompt & Policy                                       ~2-6k tok |
|    Worldview, org charter, style rules, tool schemas, rubric contracts    |
+---------------------------------------------------------------------------+
| 2. Tiered Memory                                                ~3-4k tok |
|    - Agent Work Memory (projects/tasks/decisions/notes)  12k chars (~3k)  |
|    - Conversation Summary (rolling background notetaker)                  |
|    - Workspace Scratchpad (.safi/scratchpad.md)           6k chars (~1.5k)|
+---------------------------------------------------------------------------+
| 3. Recent Conversation History                                  <=10k tok |
|    SAFI_HISTORY_TURNS=10, SAFI_HISTORY_MAX_CHARS=40,000                   |
+---------------------------------------------------------------------------+
| 4. Active Turn Tool-Loop Budget                                <=22.5k tok|
|    SAFI_TOOL_HISTORY_MAX_CHARS=90,000                                     |
|    - Recent tool results: up to 18k chars; older outputs compacted first  |
|    - Tool arguments capped per call (SAFI_TOOL_ARG_MAX_CHARS=3,000)       |
|    - Subagent delegation (`task`) isolates codebase exploration           |
+---------------------------------------------------------------------------+
| 5. Generation & Reasoning Headroom                             ~20-24k tok|
|    Draft answer, reflection, and reasoning tokens                         |
+---------------------------------------------------------------------------+
```

During heavy multi-step coding or security runs, total prompt size stays around 40k tokens, leaving room inside a 64k window for generation and reasoning. Typical conversational turns sit around 15-18k tokens.

---

## 2. Default Caps & Environment Overrides

| Layer | Default Cap | Env / Per-Agent Override | Source |
| :--- | :--- | :--- | :--- |
| Conversation history depth | `10` turns | `SAFI_HISTORY_TURNS` (or per-agent `history_turns`) | `safi_app/config.py`, `safi_app/core/orchestrator.py` |
| Conversation history size | `40,000` chars (~10k tok) | `SAFI_HISTORY_MAX_CHARS` (or per-agent `history_max_chars`) | `safi_app/config.py`, `safi_app/core/orchestrator.py` |
| Agent work memory | `12,000` chars (~3k tok) | `SAFI_AGENT_MEMORY_MAX_CHARS` | `safi_app/config.py`, `safi_app/core/orchestrator_mixins/tasks.py` |
| Workspace scratchpad | `6,000` chars (~1.5k tok) | `SAFI_SCRATCHPAD_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| Single tool result (recent) | `18,000` chars | `SAFI_TOOL_RESULT_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| Single tool result (older) | `1,200` to `8,000` chars | `SAFI_OLDER_TOOL_RESULT_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| Tool arguments in history | `3,000` chars | `SAFI_TOOL_ARG_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| Total in-turn tool history | `90,000` chars (~22.5k tok) | `SAFI_TOOL_HISTORY_MAX_CHARS` | `safi_app/core/orchestrator.py` |

---

## 3. How Long Tool Loops Stay on Track

1. Workspace scratchpad (`.safi/scratchpad.md`): holds the active plan, checklist, and intermediate notes for the current task (up to `6,000` chars).
2. Progressive tool-output compaction: older tool outputs inside a long turn are compacted before newer ones so recent results stay detailed within `SAFI_TOOL_HISTORY_MAX_CHARS`.
3. Subagent delegation (`task`): file discovery and read-only exploration run in a separate subagent loop and return a short summary to the parent agent.
4. Rolling summary and work memory: background tasks maintain a conversation summary and per-agent structured memory (`agent_context_memory`), and CLI users can run `/memory compact` on demand.

---

## 4. Conscience Audit Window

The Conscience auditor (`safi_app/core/faculties/conscience.py`) runs on its own route (`SAFI_CONSCIENCE_MODEL`) with a cache-stable system prompt containing the policy worldview, rubrics, scoring guides, calibration, evidence discipline, and data-boundary rules.

Audit inputs are bounded per call:
- `recent_history`: `4,000` chars
- `ai_reflection`: `4,000` chars
- `retrieved_context`: `12,000` chars
- `final_output`: `12,000` chars
