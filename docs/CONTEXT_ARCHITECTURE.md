# SAFi Context Window Architecture

SAFi is designed so long, multi-step agent loops (50+ tool calls) run reliably inside a **64k-token local model context window** without ever dropping or truncating governing policies.

The core principle is strict separation between **untruncated governance instructions** and **independently bounded runtime data**.

---

## 1. Intellect Context Layout (64k Local Default)

```text
┌───────────────────────────────────────────────────────────────────────────┐
│ 1. Governance & System Prompt (UNTRUNCATED — always 100% intact)          │
│    Worldview, org charter, style rules, tool schemas, rubric contracts    │
│    Typical size: ~2–6k tokens                                             │
├───────────────────────────────────────────────────────────────────────────┤
│ 2. Tiered Memory (Bounded)                                                │
│    • Agent Work Memory (projects/tasks/decisions/notes)  12k chars (~3k)  │
│    • Conversation Summary (rolling background notetaker)                  │
│    • Active Workspace Scratchpad (.safi/scratchpad.md)    6k chars (~1.5k)│
├───────────────────────────────────────────────────────────────────────────┤
│ 3. Recent Conversation History (Bounded)                                  │
│    SAFI_HISTORY_TURNS=10 · SAFI_HISTORY_MAX_CHARS=40,000 (~10k tokens)    │
├───────────────────────────────────────────────────────────────────────────┤
│ 4. Active Turn Tool-Loop Budget (Bounded)                                 │
│    SAFI_TOOL_HISTORY_MAX_CHARS=90,000 (~22.5k tokens)                     │
│    • Recent tool results: up to 18k chars; older outputs compacted first  │
│    • Tool arguments bounded per call (SAFI_TOOL_ARG_MAX_CHARS=3,000)      │
│    • Subagent delegation (`task`) isolates noisy codebase exploration     │
├───────────────────────────────────────────────────────────────────────────┤
│ 5. Generation & Reasoning Headroom                                        │
│    ~20–24k tokens reserved for draft answer, reflection, and reasoning    │
└───────────────────────────────────────────────────────────────────────────┘
```

In the worst case (heavy coding/security loop with full history and memory), total prompt size stays around **~40k tokens**, leaving comfortable headroom inside a 64k context window. Typical conversational or strategy turns sit around **~15–18k tokens**.

---

## 2. What Is Never Truncated

Across `safi_app/core/faculties/intellect.py`, `safi_app/core/faculties/conscience.py`, and `safi_app/core/orchestrator.py`, SAFi **never truncates**:

- System prompts and agent style rules
- Governing policy worldviews and organization charters
- Policy value rubrics and scoring guides
- Deterministic `will_rules` and tool schemas

Runtime data (history, tool outputs, scratchpad, retrieved passages) is budgeted independently so it can never crowd out the governing policy.

---

## 3. Exact Bounds & Environment Overrides

| Layer | Default Cap | Env Override / Per-Agent Override | Source |
| :--- | :--- | :--- | :--- |
| **Conversation history depth** | `10` turns | `SAFI_HISTORY_TURNS` (or per-agent `history_turns`) | `safi_app/config.py`, `safi_app/core/orchestrator.py` |
| **Conversation history chars** | `40,000` chars (~10k tok) | `SAFI_HISTORY_MAX_CHARS` (or per-agent `history_max_chars`) | `safi_app/config.py`, `safi_app/core/orchestrator.py` |
| **Agent work memory** | `12,000` chars (~3k tok) | `SAFI_AGENT_MEMORY_MAX_CHARS` | `safi_app/config.py`, `safi_app/core/orchestrator_mixins/tasks.py` |
| **Workspace scratchpad** | `6,000` chars (~1.5k tok) | `SAFI_SCRATCHPAD_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| **Single tool result (recent)** | `18,000` chars | `SAFI_TOOL_RESULT_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| **Single tool result (older)** | `1,200`–`8,000` chars | `SAFI_OLDER_TOOL_RESULT_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| **Tool arguments (in history)** | `3,000` chars | `SAFI_TOOL_ARG_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| **Total in-turn tool history** | `90,000` chars (~22.5k tok) | `SAFI_TOOL_HISTORY_MAX_CHARS` | `safi_app/core/orchestrator.py` |
| **RAG retrieved passages** | Budgeted per chunk | Drops excess chunks with `[CONTEXT TRUNCATED]` notice | `safi_app/core/faculties/intellect.py` |

---

## 4. How Long Tool Loops Stay Grounded

Four mechanisms work together so agents do not lose track mid-task:

1. **Workspace Scratchpad (`.safi/scratchpad.md`):** Immediate working memory for multi-step plans, checklist progress, and intermediate findings, injected at the end of the turn context (up to `6,000` chars).
2. **Progressive Tool-Output Compaction:** Older tool outputs inside a long turn are compacted before newer ones so the most recent observations remain full fidelity while staying inside `SAFI_TOOL_HISTORY_MAX_CHARS`.
3. **Subagent Delegation (`task`):** Noisy repository exploration (`glob`, `grep`, `read`) runs in an isolated subagent loop and returns only a concise summary to the parent agent.
4. **Tiered Memory & Rolling Summary:** Background tasks maintain a rolling conversation summary and per-agent structured work memory (`agent_context_memory`), while `/memory compact` lets CLI operators compact sessions on demand.

---

## 5. Independent Conscience Audit Window

The Conscience auditor (`safi_app/core/faculties/conscience.py`) runs on its own route/model (`SAFI_CONSCIENCE_MODEL`) with a cache-stable system prompt prefix:

- **Never truncated:** Policy worldview, all rubrics, scoring guides, calibration, evidence discipline, and data-boundary instructions.
- **Head+tail bounded inputs:**
  - `recent_history`: `4,000` chars
  - `ai_reflection`: `4,000` chars
  - `retrieved_context`: `12,000` chars
  - `final_output`: `12,000` chars
