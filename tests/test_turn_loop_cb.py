from pathlib import Path
from unittest.mock import MagicMock, patch

from safi_cli import turn_loop


def test_turn_loop_stops_after_consecutive_blocked_tool_calls(tmp_path):
    client = MagicMock()
    client.get_turn_progress.return_value = {}
    client.send_turn.return_value = {
        "type": "tool_call",
        "tool_name": "bash",
        "parameters": {"command": "git tag -l"},
        "willDecision": "violation",
        "willReason": "Refused: this exact call already appears 2 times in this user turn without progress (circuit breaker limit 2).",
        "messageId": "m-loop",
    }

    with patch.object(turn_loop.ui, "print_user_prompt"), \
         patch.object(turn_loop.ui, "print_tool_proposal"), \
         patch.object(turn_loop.ui, "clear_active_todos"), \
         patch.object(turn_loop.ui, "clear_live_status_tail"), \
         patch.object(turn_loop.ui.console, "print") as mock_print, \
         patch.object(turn_loop.ui.console, "status") as mock_status:
        mock_status.return_value.__enter__.return_value = MagicMock()
        res = turn_loop.run_agent_turn(
            client=client,
            workspace_root=Path(tmp_path),
            conversation_id="conv-1",
            user_id="u-1",
            user_name="Test",
            agent="sysadmin",
            model="safi-local",
            prompt="sign release",
            auto_approve=True,
            max_steps=20,
            echo_prompt=False,
        )

    assert res is not None
    assert client.send_turn.call_count == turn_loop.MAX_CONSECUTIVE_BLOCKED_STEPS
    assert any("without progress" in str(c) for c in mock_print.call_args_list)


def test_turn_loop_resets_blocked_counter_after_approved_call(tmp_path):
    client = MagicMock()
    client.get_turn_progress.return_value = {}
    blocked = {
        "type": "tool_call",
        "tool_name": "bash",
        "parameters": {"command": "git status"},
        "willDecision": "violation",
        "willReason": "Refused: circuit breaker limit 2.",
    }
    approved = {
        "type": "tool_call",
        "tool_name": "read",
        "parameters": {"path": "README.md"},
        "willDecision": "approve",
        "executed_by": "server",
        "result": "ok",
    }
    done = {
        "finalOutput": "All done.",
        "willDecision": "approve",
    }
    client.send_turn.side_effect = [blocked, blocked, approved, blocked, blocked, done]

    with patch.object(turn_loop.ui, "print_user_prompt"), \
         patch.object(turn_loop.ui, "print_tool_proposal"), \
         patch.object(turn_loop.ui, "clear_active_todos"), \
         patch.object(turn_loop.ui, "clear_live_status_tail"), \
         patch.object(turn_loop.ui.console, "print"), \
         patch.object(turn_loop.ui.console, "status") as mock_status:
        mock_status.return_value.__enter__.return_value = MagicMock()
        res = turn_loop.run_agent_turn(
            client=client,
            workspace_root=Path(tmp_path),
            conversation_id="conv-2",
            user_id="u-1",
            user_name="Test",
            agent="sysadmin",
            model="safi-local",
            prompt="check status",
            auto_approve=True,
            max_steps=20,
            echo_prompt=False,
        )

    assert res is not None
    assert res.get("finalOutput") == "All done."
    assert client.send_turn.call_count == 6
