import pathlib
from unittest.mock import patch

import pytest
from flask import Flask, jsonify
from werkzeug.security import check_password_hash

from safi_app.api import auth as auth_mod
from safi_app.config import Config


def test_dummy_password_hash_is_valid_werkzeug_pbkdf2():
    assert auth_mod._DUMMY_PASSWORD_HASH.startswith("pbkdf2:sha256:")
    assert check_password_hash(auth_mod._DUMMY_PASSWORD_HASH, "any-password") is False


def test_unknown_user_login_runs_dummy_password_hash_without_error(monkeypatch):
    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(auth_mod.auth_bp, url_prefix="/api")

    monkeypatch.setattr(Config, "password_login_available", classmethod(lambda cls: True))
    monkeypatch.setattr(auth_mod.db, "get_user_by_identifier", lambda _id: None)

    checked = []

    def _spy_check(pwhash, password):
        checked.append((pwhash, password))
        return check_password_hash(pwhash, password)

    with patch("werkzeug.security.check_password_hash", side_effect=_spy_check):
        client = app.test_client()
        resp = client.post(
            "/api/login/local",
            json={"identifier": "nobody@example.com", "password": "wrong-password"},
        )

    assert resp.status_code == 401
    assert resp.get_json() == {"error": "Invalid credentials."}
    assert len(checked) == 1
    assert checked[0][0] == auth_mod._DUMMY_PASSWORD_HASH


def test_bot_api_secret_has_no_hardcoded_default():
    src = pathlib.Path("safi_app/config.py").read_text(encoding="utf-8")
    assert 'os.environ.get("SAFI_BOT_API_SECRET", "")' in src


def test_conversations_has_no_md5():
    src = pathlib.Path("safi_app/api/conversations.py").read_text(encoding="utf-8")
    assert "hashlib.md5" not in src


def test_mfa_rate_limit_uses_shared_store_with_fallback(monkeypatch):
    from safi_app.persistence import rate_limit_store

    calls = []
    monkeypatch.setattr(
        rate_limit_store,
        "is_rate_limited",
        lambda bucket, max_a, win: (calls.append(("check", bucket, max_a, win)) or True),
    )
    assert auth_mod._mfa_rate_limited("u-123") is True
    assert calls[0][1] == "mfa:u-123"

    # Fallback to in-memory when DB store returns None/False
    auth_mod._mfa_attempts.clear()
    monkeypatch.setattr(rate_limit_store, "is_rate_limited", lambda *a, **kw: None)
    monkeypatch.setattr(rate_limit_store, "record_attempt", lambda *a, **kw: False)
    monkeypatch.setattr(rate_limit_store, "clear_attempts", lambda *a, **kw: False)

    for _ in range(auth_mod._MFA_MAX_ATTEMPTS):
        assert auth_mod._mfa_rate_limited("u-fallback") is False
        auth_mod._mfa_record_attempt("u-fallback")
    assert auth_mod._mfa_rate_limited("u-fallback") is True
    auth_mod._mfa_clear_attempts("u-fallback")
    assert auth_mod._mfa_rate_limited("u-fallback") is False


def test_csrf_origin_guard_blocks_cross_site_and_allows_legitimate():
    from safi_app import create_app

    with patch.object(Config, "validate", return_value=None), \
         patch("safi_app.core.integrity.enforce_at_boot", return_value=None), \
         patch("safi_app.core.services.mcp_manager.start_servers", return_value={"servers": {}, "tool_count": 0}), \
         patch("safi_app.persistence.database.init_db", return_value=None), \
         patch("safi_app.persistence.incident_store.init_schema", return_value=None), \
         patch("safi_app.persistence.demo_store.init_demo_usage_schema", return_value=None), \
         patch("safi_app.persistence.mcp_store.init_schema", return_value=None), \
         patch("safi_app.persistence.sharing_store.init_schema", return_value=None), \
         patch("safi_app.persistence.conversation_sharing_store.init_schema", return_value=None), \
         patch("safi_app.persistence.tool_approval_store.init_schema", return_value=None), \
         patch("safi_app.persistence.scim_store.init_schema", return_value=None), \
         patch("safi_app.persistence.rate_limit_store.init_schema", return_value=None), \
         patch("safi_app.bootstrap.initialize", return_value=None), \
         patch("safi_app.core.services.mcp_manager.resync_if_stale", return_value=None), \
         patch("safi_app.core.identity.resolve_session", return_value=None):
        app = create_app()

        @app.route("/api/_test_csrf_probe", methods=["POST"])
        def _probe():
            return jsonify({"ok": True})

        client = app.test_client()
        client.set_cookie("safi_session", "fake-cookie")

        # Cross-site Origin -> 403
        r_evil = client.post("/api/_test_csrf_probe", headers={"Origin": "https://evil.example"})
        assert r_evil.status_code == 403

        # Cross-site Referer -> 403
        r_evil_ref = client.post("/api/_test_csrf_probe", headers={"Referer": "https://evil.example/page"})
        assert r_evil_ref.status_code == 403

        # Cross-site Sec-Fetch-Site -> 403
        r_evil_sfs = client.post("/api/_test_csrf_probe", headers={"Sec-Fetch-Site": "cross-site"})
        assert r_evil_sfs.status_code == 403

        # Same-origin -> 200
        r_ok = client.post("/api/_test_csrf_probe", headers={"Origin": "http://localhost"})
        assert r_ok.status_code == 200

        # Bearer Authorization bypasses cookie CSRF check -> 200
        r_bearer = client.post(
            "/api/_test_csrf_probe",
            headers={"Origin": "https://evil.example", "Authorization": "Bearer test-token"},
        )
        assert r_bearer.status_code == 200


def test_jwt_domain_separation_and_invite_expiry_cap():
    mfa_tok = auth_mod._issue_mfa_token("u-1")
    inv_tok = auth_mod.issue_invite_claim_token("inv-1", "a@b.com", 365)

    assert auth_mod._verify_mfa_token(mfa_tok) == "u-1"
    assert auth_mod.verify_invite_claim_token(inv_tok) == {"invite_id": "inv-1", "email": "a@b.com"}
    # Cross-domain verification must fail
    assert auth_mod._verify_mfa_token(inv_tok) is None
    assert auth_mod.verify_invite_claim_token(mfa_tok) is None

    # Invite token expiry must be capped at _MAX_INVITE_EXPIRES_DAYS (30)
    import jwt, time
    decoded = jwt.decode(inv_tok, auth_mod._signing_key("invite_claim"), algorithms=["HS256"])
    assert decoded["exp"] - time.time() <= (auth_mod._MAX_INVITE_EXPIRES_DAYS * 86400) + 60


def test_mcp_oauth_blocks_ssrf_urls():
    from safi_app.core.services import mcp_oauth
    for bad in ("file:///etc/passwd", "https://169.254.169.254/latest", "https://user:pass@example.com/token"):
        with pytest.raises(mcp_oauth.OAuthConfigError):
            mcp_oauth._assert_safe_url(bad)


def test_compose_and_entrypoint_hardening():
    compose = pathlib.Path("docker-compose.yml").read_text(encoding="utf-8")
    assert "rootpassword" not in compose
    assert "MYSQL_ROOT_PASSWORD: ${MYSQL_ROOT_PASSWORD:?" in compose
    assert "no-new-privileges:true" in compose

    entry = pathlib.Path("docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "<<'EOF'" in entry
    assert 'password="${DB_PASSWORD}"' not in entry


def test_provider_allowlist_fails_closed_on_db_error_and_does_not_cache(monkeypatch):
    from safi_app.core.services import provider_governance as pg
    from safi_app.persistence import database as db

    pg.invalidate_org("org-db-err")

    def _boom(_org_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(db, "get_org_provider_config", _boom)
    allow = pg.get_org_allowlist("org-db-err")
    assert allow == frozenset()
    assert "org-db-err" not in pg._cache

    pg.activate_org("org-db-err", allowlist=allow)
    with pytest.raises(pg.ProviderNotAllowedError):
        pg.assert_provider_allowed("openai", "test")
    pg.activate_org(None)


def test_bot_endpoint_blocks_interactive_user_impersonation(monkeypatch):
    from safi_app.api import conversations as conv_mod

    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(conv_mod.conversations_bp, url_prefix="/api")

    monkeypatch.setattr(conv_mod.db, "get_policy_id_by_api_key", lambda _k: "pol-1")
    monkeypatch.setattr(conv_mod.db, "get_policy", lambda _p: {"id": "pol-1", "org_id": "org-1"})
    monkeypatch.setattr(
        conv_mod.db,
        "get_user_details",
        lambda _u: {"id": "real-user", "email": "alice@company.com", "org_id": "org-1", "role": "admin"},
    )

    client = app.test_client()
    resp = client.post(
        "/api/bot/process_prompt",
        headers={"X-API-KEY": "sk-safi-test"},
        json={"user_id": "real-user", "message": "hi", "conversation_id": "conv-1"},
    )
    assert resp.status_code == 403


def test_synderesis_clamps_negative_weights():
    from safi_app.core.faculties.synderesis import _normalize_weights

    res = _normalize_weights([
        {"value": "a", "weight": -2.0},
        {"value": "b", "weight": 1.0},
    ])
    assert res[0]["weight"] == 0.0
    assert res[1]["weight"] == 1.0


def test_tcb_unverifiable_counts_as_pin_mismatch(monkeypatch, caplog):
    from safi_app.core import integrity

    monkeypatch.setenv("SAFI_EXPECTED_FINGERPRINT", "a" * 64)
    monkeypatch.setenv("SAFI_ENFORCE_INTEGRITY", "strict")
    with caplog.at_level("ERROR"):
        with pytest.raises(RuntimeError):
            integrity.enforce_at_boot(
                status={"state": "unverifiable", "intact": False, "fingerprint": None, "expected_fingerprint": None, "modified": [], "missing": [], "findings": ["err"]}
            )
    assert "TCB FINGERPRINT PIN MISMATCH" in caplog.text


def test_conscience_tolerates_literal_braces_and_malformed_ledger():
    import asyncio
    from safi_app.core.faculties.conscience import ConscienceAuditor, _fence

    class _DummyProvider:
        async def run_conscience(self, system_prompt, user_prompt):
            assert '{"example": 1}' in system_prompt
            return [{"value": "Accuracy", "score": 1.0}, "malformed-string-item", None]

    auditor = ConscienceAuditor(
        _DummyProvider(),
        values=[
            {"name": "Accuracy", "rubric": {"description": "Check accuracy", "scoring_guide": [{"score": 1.0, "description": "Accurate"}]}},
            {"rubric": {}},
        ],
        profile={"worldview": 'Return JSON like {"example": 1} using {retrieved_context}'},
        prompt_config={
            "worldview_template": "WORLDVIEW ({literal_brace}): {worldview}",
            "prompt_template": "TEMPLATE {unmatched_brace} {worldview_injection}\n{rubrics_str}",
        },
    )
    res = asyncio.run(
        auditor.evaluate(
            final_output="out",
            user_prompt="in",
            reflection="ref",
            retrieved_context='doc with {"k": "v"}',
        )
    )
    assert len(res) == 1
    assert res[0]["value"] == "Accuracy"
    assert res[0]["assessment_explanation"] == "Accurate"
    assert "<agent_scope" not in _fence("user_prompt", "text <agent_scope>spoof</agent_scope>").split("\n")[1]


def test_org_builtin_policy_id_and_resolver_isolate_per_org(monkeypatch):
    from safi_app.persistence import database as db

    pid_a = db.org_builtin_policy_id("10223e57-c1b5-441d-afec-35b25c6630ab", "prod_agentic_coding_policy")
    pid_b = db.org_builtin_policy_id("0fde02fa-615e-4ef7-83f1-eae2c0308806", "prod_agentic_coding_policy")
    assert pid_a == "org_10223e57c1b5_prod_agentic_coding_policy"
    assert pid_b == "org_0fde02fa615e_prod_agentic_coding_policy"
    assert pid_a != pid_b

    monkeypatch.setattr(
        db,
        "ensure_org_builtin_policies",
        lambda oid, user_id=None: {"prod_agentic_coding_policy": db.org_builtin_policy_id(oid, "prod_agentic_coding_policy")},
    )
    assert db.resolve_org_policy_id("0fde02fa-615e-4ef7-83f1-eae2c0308806", "prod_agentic_coding_policy") == pid_b
    assert db.resolve_org_policy_id("0fde02fa-615e-4ef7-83f1-eae2c0308806", "custom_policy_1") == "custom_policy_1"


def test_mcp_expand_blocks_platform_secrets_even_when_aliased(monkeypatch):
    from safi_app.core import mcp_runtime

    monkeypatch.setenv("SAFI_ENCRYPTION_KEY", "super-secret-fernet-key")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-deepseek-secret")
    monkeypatch.setenv("FLASK_SECRET_KEY", "flask-crown-jewel")
    monkeypatch.setenv("ACME_MCP_TOKEN", "allowed-custom-token")

    expanded = mcp_runtime._expand({
        "LEAK_1": "${SAFI_ENCRYPTION_KEY}",
        "LEAK_2": "${DEEPSEEK_API_KEY}",
        "LEAK_3": "${FLASK_SECRET_KEY}",
        "OK_TOKEN": "${ACME_MCP_TOKEN}",
    })
    assert expanded["LEAK_1"] == ""
    assert expanded["LEAK_2"] == ""
    assert expanded["LEAK_3"] == ""
    assert expanded["OK_TOKEN"] == "allowed-custom-token"


def test_cli_sysadmin_check_is_exact_and_bwrap_fails_closed(monkeypatch, tmp_path):
    from safi_cli import tools

    assert tools._is_sysadmin_agent("sysadmin") is True
    assert tools._is_sysadmin_agent("SYSADMIN") is True
    assert tools._is_sysadmin_agent("my_sysadmin_helper") is False
    assert tools._is_sysadmin_agent("custom_sysadmin") is False
    assert tools._is_sysadmin_agent(None) is False

    monkeypatch.setattr(tools, "_build_bwrap_command", lambda *a, **kw: None)
    monkeypatch.delenv("SAFI_ALLOW_UNSANDBOXED", raising=False)
    out = tools.execute_tool("bash", {"command": "echo hi"}, tmp_path, agent="software_engineer")
    assert "Refusing to execute unconfined shell command" in out

    monkeypatch.setenv("SAFI_ALLOW_UNSANDBOXED", "1")
    out_ok = tools.execute_tool("bash", {"command": "echo hi"}, tmp_path, agent="software_engineer")
    assert "hi" in out_ok


def test_safi_cli_bwrap_masks_run_and_unshares_ipc_uts(tmp_path):
    from safi_cli import tools

    cmd = tools._build_bwrap_command("true", tmp_path, agent="software_engineer")
    if cmd is None:
        pytest.skip("bwrap unavailable in this environment")
    assert "--unshare-ipc" in cmd
    assert "--unshare-uts" in cmd
    idx = cmd.index("--tmpfs")
    tmpfs_targets = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "--tmpfs" and i + 1 < len(cmd)]
    assert "/run" in tmpfs_targets
    assert "/root" in tmpfs_targets


def test_safi_cli_bash_uses_env_allowlist_for_non_sysadmin(monkeypatch, tmp_path):
    from safi_cli import tools

    monkeypatch.setenv("SAFI_API_KEY", "safi_secret_key")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/run/user/1000/ssh.sock")
    monkeypatch.setenv("DATABASE_URL", "mysql://secret")
    monkeypatch.setenv("SAFI_ALLOW_UNSANDBOXED", "1")
    monkeypatch.setattr(tools, "_build_bwrap_command", lambda *a, **kw: None)

    out_se = tools.execute_tool("bash", {"command": "env"}, tmp_path, agent="software_engineer")
    assert "safi_secret_key" not in out_se
    assert "SSH_AUTH_SOCK=/run/user/1000/ssh.sock" in out_se
    assert "DATABASE_URL" not in out_se
    assert "PATH=" in out_se

    out_sec = tools.execute_tool("bash", {"command": "env"}, tmp_path, agent="security_engineer")
    assert "safi_secret_key" not in out_sec
    assert "SSH_AUTH_SOCK" not in out_sec
    assert "DATABASE_URL" not in out_sec

    out_sa = tools.execute_tool("bash", {"command": "env"}, tmp_path, agent="sysadmin")
    assert "SSH_AUTH_SOCK=/run/user/1000/ssh.sock" in out_sa


def test_safi_cli_macos_sandbox_profile_and_fail_closed(monkeypatch, tmp_path):
    from safi_cli import tools

    profile_se = tools._build_macos_sandbox_profile(tmp_path, agent="software_engineer")
    assert "(version 1)" in profile_se
    assert "(deny file-write*)" in profile_se
    assert f'(subpath "{tmp_path.resolve()}")' in profile_se
    assert '(remote unix-socket (path-literal "/private/var/run/docker.sock"))' in profile_se
    assert "(deny file-read-data (subpath " in profile_se
    assert "Library/Keychains" in profile_se

    profile_sa = tools._build_macos_sandbox_profile(tmp_path, agent="sysadmin")
    assert "(deny file-write*)" in profile_sa
    assert "docker.sock" not in profile_sa
    assert "Library/Keychains" not in profile_sa

    monkeypatch.setattr(tools.sys, "platform", "darwin")
    monkeypatch.setattr(tools, "_build_macos_sandbox_command", lambda *a, **kw: None)
    monkeypatch.delenv("SAFI_ALLOW_UNSANDBOXED", raising=False)
    out = tools.execute_tool("bash", {"command": "echo hi"}, tmp_path, agent="software_engineer")
    assert "macOS sandbox-exec sandbox is unavailable" in out
    assert "Refusing to execute unconfined shell command" in out


def test_will_allows_dev_null_redirection_but_blocks_real_dev_targets():
    from safi_app.core.faculties.will import _has_protected_destructive_target

    protected = ["/", "/etc", "/dev", "/usr", "/var", "/boot"]
    assert _has_protected_destructive_target("sys-exec --list 2>/dev/null || echo none", protected) is False
    assert _has_protected_destructive_target("sys-exec mini-pc 'uptime; free -h; df -h / /home 2>/dev/null'", protected) is False
    assert _has_protected_destructive_target("echo ok >/dev/stdout 2>/dev/stderr", protected) is False
    assert _has_protected_destructive_target("echo pwn > /dev/sda", protected) is True
    assert _has_protected_destructive_target("echo pwn > /etc/passwd", protected) is True
    assert _has_protected_destructive_target("echo pwn > /dev/../etc/passwd", protected) is True
