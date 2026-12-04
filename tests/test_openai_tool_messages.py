import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from safi_app.core.services.llm_provider import (
    _build_openai_messages,
    _extract_bash_reflection_json,
    _resolve_local_reasoning_budget,
)


class TestOpenAIToolMessages(unittest.TestCase):
    def setUp(self):
        self.tools = [{"name": "bash", "description": "Run bash", "input_schema": {"type": "object"}}]

    def test_plain_prompt_unchanged(self):
        msgs = _build_openai_messages("sys", "check server load", self.tools)
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["role"], "system")
        self.assertEqual(msgs[1]["role"], "user")
        self.assertEqual(msgs[1]["content"], "check server load")

    def test_single_tool_result_converted_to_native_messages(self):
        prompt = (
            "can you check the load in my safi-server?\n\n"
            "TOOL RESULT — bash called with {'command': 'sys-exec safi-server uptime'}\n"
            "Exit code 0\nload average: 0.04, 0.02, 0.01\n\n"
            "SYSTEM NOTE: 1 tool result(s) for this turn are already included above."
        )
        msgs = _build_openai_messages("sys", prompt, self.tools)
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "tool"])
        self.assertEqual(msgs[1]["content"], "can you check the load in my safi-server?")
        tc = msgs[2]["tool_calls"][0]
        self.assertEqual(tc["id"], "call_1")
        self.assertEqual(tc["function"]["name"], "bash")
        self.assertEqual(json.loads(tc["function"]["arguments"]), {"command": "sys-exec safi-server uptime"})
        self.assertEqual(msgs[3]["tool_call_id"], "call_1")
        self.assertIn("load average: 0.04", msgs[3]["content"])
        self.assertIn("SYSTEM NOTE:", msgs[3]["content"])

    def test_multiple_and_pinned_tool_results(self):
        prompt = (
            "audit configs\n\n"
            "TOOL RESULT [PINNED INITIAL SPEC READ] — read called with {'path': 'spec.md'}\n"
            "Spec body\n\n"
            "TOOL RESULT — bash called with {'command': 'ls -la ... truncated'}\n"
            "total 12"
        )
        msgs = _build_openai_messages("sys", prompt, self.tools)
        self.assertEqual(
            [m["role"] for m in msgs],
            ["system", "user", "assistant", "tool", "assistant", "tool"],
        )
        self.assertEqual(msgs[2]["tool_calls"][0]["function"]["name"], "read")
        self.assertEqual(msgs[3]["content"], "Spec body")
        self.assertEqual(msgs[4]["tool_calls"][0]["function"]["name"], "bash")
        self.assertEqual(msgs[5]["content"], "total 12")

    def test_omitted_placeholder_stripped_from_assistant_tool_args(self):
        prompt = (
            "build site\n\n"
            "TOOL RESULT — write called with {'path': 'index.html', 'content': '<omitted from tool-call history: full 3141 chars (sha256:26125850498a) written intact to disk - do NOT re-read or rewrite>'}\n"
            "Successfully wrote index.html (3141 bytes)."
        )
        msgs = _build_openai_messages("sys", prompt, self.tools)
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "tool"])
        parsed_args = json.loads(msgs[2]["tool_calls"][0]["function"]["arguments"])
        self.assertEqual(parsed_args, {"path": "index.html"})
        self.assertNotIn("omitted from tool-call history", msgs[2]["tool_calls"][0]["function"]["arguments"])

    def test_no_tools_keeps_two_messages(self):
        prompt = "hi\n\nTOOL RESULT — bash called with {'command': 'uptime'}\nExit code 0"
        msgs = _build_openai_messages("sys", prompt, None)
        self.assertEqual(len(msgs), 2)

    def test_extract_bash_reflection_heredoc(self):
        cmd = "cat << 'EOF'\n{\"reflection\": \"Explained orchestrator loop.\"}\nEOF"
        self.assertEqual(
            _extract_bash_reflection_json(cmd),
            '{"reflection": "Explained orchestrator loop."}',
        )

    def test_extract_bash_reflection_echo(self):
        cmd = 'echo \'{"reflection": "Done."}\''
        self.assertEqual(_extract_bash_reflection_json(cmd), '{"reflection": "Done."}')

    def test_extract_bash_reflection_ignores_redirects_and_pipes(self):
        self.assertIsNone(
            _extract_bash_reflection_json(
                "cat << 'EOF' > /tmp/out.json\n{\"reflection\": \"Saved.\"}\nEOF"
            )
        )
        self.assertIsNone(
            _extract_bash_reflection_json('echo \'{"reflection": "Saved."}\' > out.json')
        )
        self.assertIsNone(
            _extract_bash_reflection_json('echo \'{"reflection": "Saved."}\' | jq .')
        )
        self.assertIsNone(
            _extract_bash_reflection_json("cat << 'EOF'\n{\"status\": \"ok\"}\nEOF")
        )

    def test_system_prompts_json_valid(self):
        prompts_path = Path(__file__).resolve().parent.parent / "safi_app" / "core" / "system_prompts.json"
        data = json.loads(prompts_path.read_text(encoding="utf-8"))
        self.assertIn("Never call bash", data["intellect_engine"]["formatting_instructions"])
        self.assertIn("Never emit the reflection via a tool call", data["intellect_engine"]["formatting_reminder"])

    def test_local_reasoning_budget_levels(self):
        self.assertEqual(_resolve_local_reasoning_budget(""), 0)
        self.assertEqual(_resolve_local_reasoning_budget("off"), 0)
        self.assertEqual(_resolve_local_reasoning_budget("low"), 512)
        self.assertEqual(_resolve_local_reasoning_budget("medium"), 2048)
        self.assertEqual(_resolve_local_reasoning_budget("high"), -1)


if __name__ == "__main__":
    unittest.main()
