from __future__ import annotations

from pathlib import Path

from safi_app.core import tool_connectors
from safi_app.core.policies.demo import security_engineer, software_engineer, sysadmin
from safi_cli import scheduler, tools


def test_schedule_followup_schema_and_policy_authorization():
    se_names = {t["function"]["name"] for t in tools.get_tools_for_agent("software_engineer")}
    sa_names = {t["function"]["name"] for t in tools.get_tools_for_agent("sysadmin")}
    assert "schedule_followup" in se_names
    assert "schedule_followup" in sa_names

    for key in ("sysadmin_tools", "software_engineer_tools", "security_engineer_tools"):
        assert "schedule_followup" in tool_connectors.CONNECTOR_TOOLS[key]

    assert "schedule_followup" in sysadmin.POLICY["will_rules"]["allowed_tools"]
    assert "schedule_followup" in software_engineer.POLICY["will_rules"]["allowed_tools"]
    assert "schedule_followup" in security_engineer.POLICY["will_rules"]["allowed_tools"]


def test_schedule_followup_executes_clamps_and_deduplicates(monkeypatch, tmp_path):
    monkeypatch.setattr(scheduler, "SCHEDULES_FILE", tmp_path / "schedules.json")
    pq = scheduler.PromptQueue()
    sched = scheduler.TaskScheduler(pq)
    monkeypatch.setattr(scheduler, "get_scheduler", lambda: sched)

    try:
        # Validation errors
        err_delay = tools.execute_tool("schedule_followup", {"instruction": "check"}, tmp_path, agent="sysadmin")
        assert "Error:" in err_delay
        err_bad = tools.execute_tool(
            "schedule_followup", {"delay": "not-a-time", "instruction": "check"}, tmp_path, agent="sysadmin"
        )
        assert "Error:" in err_bad

        # Schedules once with clamping (5s -> clamped to 15s)
        out1 = tools.execute_tool(
            "schedule_followup",
            {"delay": "5s", "instruction": "Check if apt upgrade finished on JLMMonitor"},
            tmp_path,
            agent="sysadmin",
        )
        assert "Scheduled automatic follow-up task-" in out1
        assert "in 15s" in out1

        tasks = sched.list_active_tasks()
        assert len(tasks) == 1
        assert tasks[0].agent == "sysadmin"
        assert tasks[0].prompt == "Check if apt upgrade finished on JLMMonitor"

        # Deduplicates identical pending follow-up
        out2 = tools.execute_tool(
            "schedule_followup",
            {"delay": "3m", "instruction": "Check if apt upgrade finished on JLMMonitor"},
            tmp_path,
            agent="sysadmin",
        )
        assert "already scheduled" in out2
        assert len(sched.list_active_tasks()) == 1
    finally:
        sched.shutdown()
