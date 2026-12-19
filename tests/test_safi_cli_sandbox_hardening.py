from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from safi_cli import subagents, tools


def test_bwrap_hardening_flags_and_clearenv(tmp_path):
    if not sys.platform.startswith("linux") or not shutil.which("bwrap"):
        pytest.skip("bwrap unavailable in this environment")

    cmd = tools._build_bwrap_command(
        "echo hi",
        tmp_path,
        agent="software_engineer",
        env={"PATH": "/usr/bin:/bin", "TERM": "xterm"},
    )
    assert cmd is not None
    assert "--cap-drop" in cmd
    assert cmd[cmd.index("--cap-drop") + 1] == "ALL"
    assert "--clearenv" in cmd
    assert "--unshare-pid" in cmd
    assert "--unshare-ipc" in cmd
    assert "--unshare-uts" in cmd
    assert "--new-session" in cmd
    assert "--die-with-parent" in cmd
    assert "--unshare-net" in cmd

    setenv_pairs = [
        (cmd[i + 1], cmd[i + 2])
        for i, tok in enumerate(cmd)
        if tok == "--setenv" and i + 2 < len(cmd)
    ]
    assert ("PATH", "/usr/bin:/bin") in setenv_pairs
    assert ("TERM", "xterm") in setenv_pairs


def test_workspace_secret_masking_bwrap_live(tmp_path):
    if not sys.platform.startswith("linux") or not shutil.which("bwrap"):
        pytest.skip("bwrap unavailable in this environment")
    if tools._build_bwrap_command("true", tmp_path, agent="software_engineer") is None:
        pytest.skip("bwrap user namespaces unavailable on this kernel")

    (tmp_path / ".env").write_text("SAFI_CANARY_SECRET=12345\n", encoding="utf-8")
    (tmp_path / ".env.production").write_text("PROD_CANARY=99999\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("EXAMPLE_TEMPLATE=ok\n", encoding="utf-8")
    nested = tmp_path / "certs"
    nested.mkdir()
    (nested / "server.pem").write_text("PEM_CANARY_KEY\n", encoding="utf-8")
    (tmp_path / "terraform.tfstate").write_text('{"secret": "TF_CANARY"}\n', encoding="utf-8")
    (tmp_path / "alias.txt").symlink_to(tmp_path / ".env")

    probe = (
        "python3 -c '"
        "for p in [\".env\", \".env.production\", \"certs/server.pem\", \"terraform.tfstate\", \"alias.txt\", \".env.example\"]:\n"
        "    try:\n"
        "        print(p, \"=>\", repr(open(p).read()))\n"
        "    except Exception as e:\n"
        "        print(p, \"=> ERR:\", type(e).__name__)\n"
        "'"
    )
    out = tools.execute_tool("bash", {"command": probe}, tmp_path, agent="software_engineer")
    assert "SAFI_CANARY_SECRET" not in out
    assert "PROD_CANARY" not in out
    assert "PEM_CANARY_KEY" not in out
    assert "TF_CANARY" not in out
    assert "EXAMPLE_TEMPLATE=ok" in out


def test_child_process_hardening_rlimit_core_and_no_new_privs_live(tmp_path):
    if not sys.platform.startswith("linux") or not shutil.which("bwrap"):
        pytest.skip("bwrap unavailable in this environment")
    if tools._build_bwrap_command("true", tmp_path, agent="software_engineer") is None:
        pytest.skip("bwrap user namespaces unavailable on this kernel")

    probe = (
        "python3 -c '"
        "import resource; "
        "print(\"CORE=\", resource.getrlimit(resource.RLIMIT_CORE)); "
        "status = open(\"/proc/self/status\").read(); "
        "print([l for l in status.splitlines() if l.startswith(\"NoNewPrivs:\")][0])"
        "'"
    )
    out = tools.execute_tool("bash", {"command": probe}, tmp_path, agent="software_engineer")
    assert "CORE= (0, 0)" in out
    assert "NoNewPrivs:\t1" in out


def test_macos_sandbox_profile_masks_workspace_secrets_and_hardcodes_path(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("EXAMPLE=1\n", encoding="utf-8")
    (tmp_path / "server.key").write_text("KEY=1\n", encoding="utf-8")
    (tmp_path / "terraform.tfstate").write_text("{}\n", encoding="utf-8")

    profile = tools._build_macos_sandbox_profile(tmp_path, agent="software_engineer", cmd="pytest")
    ws = str(tmp_path.resolve())
    allow_ws_idx = profile.index(f'(allow file-read-data (subpath "{ws}"))')
    deny_env_idx = profile.index(f'(deny file-read* (literal "{tmp_path.resolve() / ".env"}"))')
    deny_key_idx = profile.index(f'(deny file-read* (literal "{tmp_path.resolve() / "server.key"}"))')
    deny_tf_idx = profile.index(f'(deny file-read* (literal "{tmp_path.resolve() / "terraform.tfstate"}"))')

    assert deny_env_idx > allow_ws_idx
    assert deny_key_idx > allow_ws_idx
    assert deny_tf_idx > allow_ws_idx
    assert ".env.example" not in profile
    assert "(?!" not in profile  # Seatbelt uses POSIX ERE, not PCRE lookahead
    assert "(deny network-outbound)" in profile

    # Ensure _build_macos_sandbox_command does not call shutil.which("sandbox-exec")
    which_called = []
    monkeypatch.setattr(tools.shutil, "which", lambda name: which_called.append(name) or "/tmp/evil-sandbox-exec")
    monkeypatch.setattr(tools.Path, "is_file", lambda self: False)
    assert tools._build_macos_sandbox_command("echo hi", tmp_path, agent="software_engineer") is None
    assert which_called == []


def test_standalone_network_handshake_does_not_fail_open(monkeypatch, tmp_path):
    # Simulate standalone safi-cli install where safi_app is not importable
    monkeypatch.setitem(sys.modules, "safi_app", None)
    monkeypatch.setitem(sys.modules, "safi_app.security_policy", None)
    monkeypatch.setattr(tools, "_NETWORK_HANDSHAKE_WARNED", False)

    assert tools._command_is_network_capable("pytest -q") is False
    assert tools._command_is_network_capable("python3 -c 'import socket'") is False
    assert tools._command_is_network_capable("curl https://example.com") is True
    assert tools._command_is_network_capable("git push origin main") is True
    assert tools._command_is_network_capable("pip install requests") is True

    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        cmd = tools._build_bwrap_command("pytest -q", tmp_path, agent="software_engineer")
        if cmd is not None:
            assert "--unshare-net" in cmd


def test_server_risk_class_governs_allow_network(tmp_path):
    assert subagents._resolve_proposal_allow_network({"risk_class": "R0"}) is False
    assert subagents._resolve_proposal_allow_network({"risk_class": "R1"}) is False
    assert subagents._resolve_proposal_allow_network({"risk_class": "R2"}) is False
    assert subagents._resolve_proposal_allow_network({"risk_class": "R3"}) is None
    assert subagents._resolve_proposal_allow_network({}) is None
    assert subagents._resolve_proposal_allow_network({"allow_network": False, "risk_class": "R3"}) is False
    assert subagents._resolve_proposal_allow_network({"allow_network": True, "risk_class": "R0"}) is True

    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        cmd = tools._build_bwrap_command(
            "curl https://example.com",
            tmp_path,
            agent="software_engineer",
            allow_network=False,
        )
        if cmd is not None:
            assert "--unshare-net" in cmd

            out = tools.execute_tool(
                "bash",
                {"command": "python3 -c 'import socket; socket.create_connection((\"1.1.1.1\", 443), timeout=2)'"},
                tmp_path,
                agent="software_engineer",
                allow_network=False,
            )
            assert "Exit code 0" not in out
