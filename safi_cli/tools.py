from __future__ import annotations

import fnmatch
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

try:
    import resource as _resource
except ImportError:
    _resource = None  # type: ignore[assignment]

_LIBC = None
_PR_SET_DUMPABLE = 4
if sys.platform.startswith("linux"):
    try:
        import ctypes as _ctypes
        _LIBC = _ctypes.CDLL(None)
    except Exception:
        _LIBC = None


def _harden_child_process() -> None:
    """Apply pre-exec process hardening (disable core dumps / ptrace dumpability)."""
    if _resource is not None:
        try:
            _resource.setrlimit(_resource.RLIMIT_CORE, (0, 0))
        except Exception:
            pass
    if _LIBC is not None:
        try:
            _LIBC.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0)
        except Exception:
            pass

logger = logging.getLogger("safi.tools")

BASH_IDLE_TIMEOUT_SYSADMIN = 120.0
BASH_IDLE_TIMEOUT_DEFAULT = 90.0

FORBIDDEN_NAMES = frozenset({
    ".env", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa",
    "authorized_keys", "known_hosts", "credentials", ".netrc", ".pgpass",
    "secrets.json",
})
FORBIDDEN_DIRS = frozenset({
    ".git", ".ssh", ".aws", ".gnupg", ".kube",
})
FORBIDDEN_SUFFIXES = (
    ".pem", ".key", ".pkcs12", ".pfx", ".p12", ".kdbx", ".jks",
)
ENV_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")
SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", "dist", "build", ".tox", ".eggs",
    ".cache", "cache", "chroot", "iso", "binary", ".build", "auto",
})
BINARY_EXTENSIONS = frozenset({
    ".iso", ".bin", ".img", ".tar", ".gz", ".xz", ".bz2", ".zip", ".7z",
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".pyc", ".pyo", ".so",
    ".dylib", ".dll", ".whl", ".woff", ".woff2", ".ttf", ".eot", ".mp3",
    ".mp4", ".mov", ".db", ".sqlite", ".sqlite3", ".o", ".a", ".class",
})
MAX_GREP_FILE_SIZE = 1_000_000


SOFTWARE_ENGINEER_TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read file contents with 1-indexed line numbers. Path is relative to the repository root. Avoid redundant re-reads; use offset/limit to paginate if a file is long.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to repository root."},
                    "offset": {"type": "integer", "description": "1-indexed starting line number (default 1). Alias: line_start."},
                    "limit": {"type": "integer", "description": "Maximum number of lines to read (default 1000)."},
                    "line_start": {"type": "integer", "description": "1-indexed starting line number."},
                    "line_end": {"type": "integer", "description": "1-indexed ending line number."}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": "Create a brand-new file or overwrite an entire file when a full rewrite is needed. Prefer 'edit' for targeted modifications to existing files. Path is relative to the repository root.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to repository root."},
                    "content": {"type": "string", "description": "New content to write to the file."}
                },
                "required": ["path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": "Modify, fix, or update an existing file by replacing an exact contiguous block of text. MANDATORY for targeted changes to existing files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to repository root."},
                    "target": {"type": "string", "description": "Exact contiguous text sequence to replace."},
                    "replacement": {"type": "string", "description": "Replacement text sequence."}
                },
                "required": ["path", "target", "replacement"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "delete",
            "description": "Delete a file or directory in the repository. Path is relative to the repository root.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File or directory path relative to repository root to delete."}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "grep",
            "description": "Search file contents in the repository using a regular expression.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regular expression pattern to search for."},
                    "path": {"type": "string", "description": "Directory or file path to search in (default '.')."},
                    "include": {"type": "string", "description": "Optional file glob filter, e.g. '*.py'."}
                },
                "required": ["pattern"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "glob",
            "description": "Find files matching a glob pattern (e.g. '**/*.py' or 'src/*').",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern (default '*')."},
                    "path": {"type": "string", "description": "Subdirectory to search in (default '.')."}
                },
                "required": ["pattern"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list",
            "description": "List files and directories in a repository directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path relative to repository root (default '.')."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command (e.g. pytest, git diff, npm test, python3) in the repository.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The exact shell command line to execute."}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "task",
            "description": "Delegate READ-ONLY work to an isolated subagent: multi-file exploration/search ('researcher'), running tests ('tester'), or reviewing code ('code_reviewer'). Subagents CANNOT modify files - never delegate implementation, editing, writing, or any file change; do that yourself with edit/write. Returns synthesized findings without consuming main context tokens.",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "description": "Short 3-5 word summary of the delegated task."},
                    "prompt": {"type": "string", "description": "Detailed goal and instructions for the subagent."},
                    "subagent_type": {
                        "type": "string",
                        "description": "Role for the subagent: 'researcher' (read-only search), 'tester' (test runner), or 'code_reviewer'.",
                        "enum": ["researcher", "tester", "code_reviewer"]
                    }
                },
                "required": ["description", "prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "question",
            "description": "Ask the user a clarifying question ONLY when there is a critical, blocking ambiguity that prevents completing the task. DO NOT use this tool for routine choices, intermediate steps, or to ask permission to continue. Make sensible engineering decisions and execute autonomously.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The specific blocking question to ask the user."},
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of recommended choices for the user to select from."
                    }
                },
                "required": ["question"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "git_status",
            "description": "Get structured git repository status showing branch, staged files, modified files, and untracked files.",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "git_diff",
            "description": "Inspect uncommitted code changes in the repository. Optionally specify 'staged' (boolean) or a specific 'path'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "staged": {"type": "boolean", "description": "If true, shows staged changes (--staged). Default false."},
                    "path": {"type": "string", "description": "Optional file or directory path relative to repository root."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_followup",
            "description": "Schedule an automatic one-shot follow-up check in safi-cli after a delay (e.g. '2m', '5m', '90s') so you automatically check back on a background build, test run, upgrade, or reboot. Never promise to 'check back later' without calling this tool.",
            "parameters": {
                "type": "object",
                "properties": {
                    "delay": {"type": "string", "description": "Delay before running the follow-up (e.g. '90s', '3m', '10m', '1h'). Minimum 15s, maximum 24h."},
                    "instruction": {"type": "string", "description": "The exact follow-up check or task instruction to execute when the timer fires."},
                    "label": {"type": "string", "description": "Optional short label shown in /schedules."}
                },
                "required": ["delay", "instruction"]
            }
        }
    }
]

SYSADMIN_TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run shell and CLI administration commands (e.g. systemctl, journalctl, ssh, sys-exec, docker, ip, df, curl, ps) on the system or remote servers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The exact shell command line to execute."}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read system configuration files, service units, scripts, and logs with 1-indexed line numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to read."},
                    "offset": {"type": "integer", "description": "1-indexed starting line number (default 1). Alias: line_start."},
                    "limit": {"type": "integer", "description": "Maximum number of lines to read (default 1000)."},
                    "line_start": {"type": "integer", "description": "1-indexed starting line number."},
                    "line_end": {"type": "integer", "description": "1-indexed ending line number."}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": "Create a new configuration file, script, or unit file. Prefer 'edit' for targeted changes to existing configs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to create or write."},
                    "content": {"type": "string", "description": "Content to write to the file."}
                },
                "required": ["path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": "Modify, update, or patch an existing configuration file or script by replacing an exact contiguous block of text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to modify."},
                    "target": {"type": "string", "description": "Exact contiguous text sequence to replace."},
                    "replacement": {"type": "string", "description": "Replacement text sequence."}
                },
                "required": ["path", "target", "replacement"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "delete",
            "description": "Delete an obsolete configuration file, temporary file, or directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File or directory path to delete."}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "grep",
            "description": "Search configuration files, scripts, or system logs using regular expressions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regular expression pattern to search for."},
                    "path": {"type": "string", "description": "Directory or file path to search in (default '.')."},
                    "include": {"type": "string", "description": "Optional file glob filter, e.g. '*.conf', '*.service'."}
                },
                "required": ["pattern"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "glob",
            "description": "Find configuration files, service units, or logs matching a glob pattern.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern (default '*')."},
                    "path": {"type": "string", "description": "Subdirectory to search in (default '.')."}
                },
                "required": ["pattern"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list",
            "description": "List files and directories in a directory path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path (default '.')."}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "question",
            "description": "Ask the operator a clarifying question ONLY when there is a critical, blocking operational ambiguity.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The specific blocking question to ask the operator."},
                    "options": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional list of recommended choices."
                    }
                },
                "required": ["question"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "m365_admin",
            "description": "Govern and manage Microsoft 365 and Entra ID (Azure AD): list/get users, reset user passwords, audit licenses, assign/revoke license SKUs, list security groups, and view sign-in audit logs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": "The administrative action to perform.",
                        "enum": [
                            "list_users",
                            "get_user",
                            "reset_password",
                            "list_licenses",
                            "assign_license",
                            "revoke_license",
                            "list_groups",
                            "get_sign_ins"
                        ]
                    },
                    "params": {
                        "type": "object",
                        "description": "Action-specific parameters: 'user_id' (UPN/email), 'temp_password', 'force_change' (bool), 'sku_id', 'query' (search filter), 'limit' (int)."
                    },
                    "tenant": {
                        "type": "string",
                        "description": "Optional tenant alias from cloud config. Defaults to primary tenant."
                    }
                },
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "azure_admin",
            "description": "Govern and operate Azure cloud resources: list resource groups, list virtual machines, check VM status/instanceView, perform VM actions (start, stop, restart, deallocate), and discover cloud resources.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": "The Azure administrative action to perform.",
                        "enum": [
                            "list_resource_groups",
                            "list_vms",
                            "get_vm",
                            "vm_action",
                            "list_resources"
                        ]
                    },
                    "params": {
                        "type": "object",
                        "description": "Action-specific parameters: 'resource_group', 'vm_name', 'action' (start/stop/restart/deallocate), 'resource_type'."
                    },
                    "subscription": {
                        "type": "string",
                        "description": "Optional subscription alias from cloud config. Defaults to primary subscription."
                    }
                },
                "required": ["action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "cloud_status",
            "description": "Inspect the status, connectivity, and configured tenants/subscriptions for Microsoft 365 and Azure environments.",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_followup",
            "description": "Schedule an automatic one-shot follow-up check in safi-cli after a delay (e.g. '2m', '5m', '90s') so you automatically check back on a background upgrade, reboot, or long-running service operation. Never promise to 'check back later' without calling this tool.",
            "parameters": {
                "type": "object",
                "properties": {
                    "delay": {"type": "string", "description": "Delay before running the follow-up (e.g. '90s', '3m', '10m', '1h'). Minimum 15s, maximum 24h."},
                    "instruction": {"type": "string", "description": "The exact follow-up check or task instruction to execute when the timer fires."},
                    "label": {"type": "string", "description": "Optional short label shown in /schedules."}
                },
                "required": ["delay", "instruction"]
            }
        }
    }
]

TOOL_SCHEMAS: List[Dict[str, Any]] = SOFTWARE_ENGINEER_TOOL_SCHEMAS


def _is_sysadmin_agent(agent: Optional[str]) -> bool:
    return bool(agent) and str(agent).strip().lower() == "sysadmin"


def _is_software_engineer_agent(agent: Optional[str]) -> bool:
    return bool(agent) and str(agent).strip().lower() == "software_engineer"


def _get_ssh_auth_sock_paths() -> List[str]:
    raw = (os.environ.get("SSH_AUTH_SOCK") or "").strip()
    if not raw:
        return []
    paths: List[str] = []
    try:
        p = Path(raw)
        if p.exists():
            paths.append(raw)
            resolved = str(p.resolve())
            if resolved not in paths:
                paths.append(resolved)
    except OSError:
        return []
    return paths


def get_tools_for_agent(agent: Optional[str]) -> List[Dict[str, Any]]:
    if not agent:
        return []
    low = agent.lower()
    if low in ("fiduciary", "the_fiduciary", "health_navigator", "socratic_tutor", "bible_scholar", "safi_steward"):
        return []
    if _is_sysadmin_agent(agent):
        return list(SYSADMIN_TOOL_SCHEMAS)
    if (
        "software_engineer" in low
        or "engineer" in low
        or "coding" in low
        or "red_team" in low
        or "security" in low
        or "operator" in low
        or "adversarial" in low
    ):
        return list(SOFTWARE_ENGINEER_TOOL_SCHEMAS)
    return list(SOFTWARE_ENGINEER_TOOL_SCHEMAS)


def _is_secret_name(name: str, agent: Optional[str] = None) -> bool:
    lower = name.lower()
    is_sysadmin = _is_sysadmin_agent(agent)
    if lower == "inventory.json":
        return not is_sysadmin
    if lower in FORBIDDEN_NAMES or any(lower.endswith(s) for s in FORBIDDEN_SUFFIXES):
        return True
    if lower == "terraform.tfstate" or lower.startswith("terraform.tfstate."):
        return True
    if lower.startswith(".env.") and not lower.endswith(ENV_TEMPLATE_SUFFIXES):
        return True
    return False


_SECRET_WALK_SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", "dist", "build", ".tox", ".eggs",
})


def _collect_workspace_secret_files(
    workspace_root: Path,
    agent: Optional[str] = None,
) -> List[Path]:
    """Collect regular secret files (and resolved secret targets of symlinks) under workspace_root."""
    if _is_sysadmin_agent(agent):
        return []
    ws_resolved = workspace_root.resolve()
    if not ws_resolved.is_dir():
        return []
    found: set[Path] = set()
    try:
        for dirpath, dirnames, filenames in os.walk(ws_resolved, followlinks=False):
            dirnames[:] = [d for d in dirnames if d not in _SECRET_WALK_SKIP_DIRS]
            for fname in filenames:
                fpath = Path(dirpath) / fname
                try:
                    if fpath.is_symlink():
                        target = fpath.resolve()
                        target_in_forbidden_dir = any(
                            part.lower() in FORBIDDEN_DIRS for part in target.parts
                        )
                        if (
                            _is_secret_name(fname, agent=agent)
                            or _is_secret_name(target.name, agent=agent)
                            or target_in_forbidden_dir
                        ):
                            if target.is_file():
                                found.add(target)
                    elif fpath.is_file() and _is_secret_name(fname, agent=agent):
                        found.add(fpath)
                except OSError:
                    continue
    except OSError:
        return []
    return sorted(found)


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def resolve_safe_path(
    rel_path: str,
    workspace_root: Path,
    *,
    follow_symlinks: bool = True,
    agent: Optional[str] = None,
) -> Path:
    ws_resolved = workspace_root.resolve()
    is_sysadmin = _is_sysadmin_agent(agent)

    expanded_path = os.path.expanduser(rel_path)
    raw_target = Path(expanded_path) if Path(expanded_path).is_absolute() else (workspace_root / rel_path)

    if is_sysadmin and raw_target.name == "inventory.json":
        from safi_cli.config import resolve_inventory_file
        resolved_inv = resolve_inventory_file()
        if resolved_inv.exists():
            raw_target = resolved_inv

    if follow_symlinks:
        target = raw_target.resolve()
    else:
        target = raw_target.parent.resolve() / raw_target.name

    try:
        rel_parts = target.relative_to(ws_resolved).parts
    except ValueError:
        if is_sysadmin and target.name == "inventory.json":
            if target.is_file() and target.stat().st_size > 10:
                return target
            from safi_cli.config import resolve_inventory_file
            resolved_inv = resolve_inventory_file()
            if resolved_inv.is_file():
                return resolved_inv.resolve()
        raise PermissionError(f"Access denied: '{rel_path}' resolves outside the repository root.")

    raw_norm_parts = Path(os.path.normpath(rel_path)).parts
    for part in set(rel_parts) | set(raw_norm_parts):
        if part.lower() in FORBIDDEN_DIRS:
            raise PermissionError(f"Access denied: '{part}' is a protected directory and cannot be accessed directly.")
        if _is_secret_name(part, agent=agent):
            raise PermissionError(f"Access denied: '{part}' is a secret/credential file and cannot be accessed.")

    return target


def _dir_contains_protected(directory: Path, agent: Optional[str] = None) -> Optional[str]:
    for root, dirs, files in os.walk(directory, followlinks=False):
        for d in dirs:
            if d.lower() in FORBIDDEN_DIRS or _is_secret_name(d, agent=agent):
                return d
        for f in files:
            if _is_secret_name(f, agent=agent):
                return f
    return None


def _glob_to_regex(pattern: str) -> re.Pattern:
    i, n = 0, len(pattern)
    out: List[str] = ["^"]
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                    continue
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
            i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        elif ch == "[":
            j = i + 1
            if j < n and pattern[j] in ("!", "^"):
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                out.append(r"\[")
                i += 1
            else:
                stuff = pattern[i + 1 : j].replace("\\", "\\\\")
                if stuff.startswith("!"):
                    stuff = "^" + stuff[1:]
                out.append(f"[{stuff}]")
                i = j + 1
        elif ch == "/" and i + 2 < n and pattern[i + 1 : i + 3] == "**" and (i + 3 == n or pattern[i + 3] == "/"):
            if i + 3 == n:
                out.append("(?:/.*)?")
                i += 3
            else:
                out.append("/(?:.*/)?")
                i += 4
        else:
            out.append(re.escape(ch))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def _glob_match(rel: str, filename: str, pattern: str, compiled: re.Pattern) -> bool:
    if compiled.match(rel):
        return True
    if "/" not in pattern and fnmatch.fnmatch(filename, pattern):
        return True
    return False


_BWRAP_PROBE_RESULT: Optional[bool] = None
_BWRAP_WARNED: bool = False
_NETWORK_HANDSHAKE_WARNED: bool = False


_DEFAULT_NETWORK_SHELL_COMMANDS: tuple[str, ...] = (
    "curl", "wget", "nc", "ncat", "socat", "telnet", "ftp",
    "ssh", "scp", "rsync",
    "ping", "dig", "nslookup", "host",
    "git push", "git pull", "git fetch", "git clone", "git ls-remote",
    "git submodule update",
    "pip install", "pip download",
    "npm install", "npm ci", "npm view", "npm exec", "npx",
    "cargo fetch", "cargo install", "cargo add",
    "gem install", "composer install",
    "apt-get install", "apt-get update", "apt install", "apt update",
    "brew install",
)


def _command_matches_any(cmd: str, commands: Any) -> bool:
    """Word-boundary matcher mirroring safi_app.security_policy.command_matches_any."""
    parts = [
        r"\s+".join(re.escape(part) for part in str(c).strip().split())
        for c in (commands or ())
        if str(c or "").strip()
    ]
    if not parts:
        return False
    return re.search(rf"\b({'|'.join(parts)})\b", cmd, re.IGNORECASE) is not None


def _command_is_network_capable(cmd: str) -> bool:
    """Layer-1/layer-2 handshake.

    Returns True when the command string matches a network-capable command
    (curl, git push, pip install, ...) — i.e. the deterministic gate would
    classify it R3 as a network event. Callers grant network access only in
    that case; everything else for non-sysadmin agents runs with egress
    removed (--unshare-net on Linux, (deny network-outbound) on macOS).

    Mirrors WillGate.classify_tool_risk's word-boundary semantics via
    security_policy.command_matches_any when safi_app is importable, and
    falls back to the built-in _DEFAULT_NETWORK_SHELL_COMMANDS table when
    safi_cli is installed standalone (never failing open).
    """
    global _NETWORK_HANDSHAKE_WARNED
    try:
        from safi_app import security_policy
    except Exception:
        if not _NETWORK_HANDSHAKE_WARNED:
            _NETWORK_HANDSHAKE_WARNED = True
            logger.debug(
                "safi_app.security_policy unavailable — using built-in "
                "network command table for sandbox egress gating."
            )
        try:
            return _command_matches_any(cmd, _DEFAULT_NETWORK_SHELL_COMMANDS)
        except Exception:
            return False
    try:
        commands = security_policy.DEFAULT_TOOL_RISK_RULES.get("network_shell_commands") or _DEFAULT_NETWORK_SHELL_COMMANDS
        return security_policy.command_matches_any(cmd, commands)
    except Exception:
        return False


def _should_allow_network(
    cmd: str,
    *,
    is_sysadmin: bool,
    allow_network: Optional[bool] = None,
) -> bool:
    if is_sysadmin:
        return True
    if allow_network is not None:
        return bool(allow_network)
    return _command_is_network_capable(cmd)


def _bwrap_usable(bwrap_path: str) -> bool:
    global _BWRAP_PROBE_RESULT
    if _BWRAP_PROBE_RESULT is not None:
        return _BWRAP_PROBE_RESULT
    try:
        res = subprocess.run(
            [
                bwrap_path,
                "--ro-bind", "/", "/",
                "--dev", "/dev",
                "--proc", "/proc",
                "--unshare-pid",
                "true",
            ],
            capture_output=True,
            timeout=3,
        )
        _BWRAP_PROBE_RESULT = (res.returncode == 0)
    except Exception:
        _BWRAP_PROBE_RESULT = False
    return _BWRAP_PROBE_RESULT


def _build_bwrap_command(
    cmd: str,
    workspace_root: Path,
    agent: Optional[str] = None,
    *,
    env: Optional[Dict[str, str]] = None,
    allow_network: Optional[bool] = None,
) -> Optional[List[str]]:
    global _BWRAP_WARNED
    bwrap_path = shutil.which("bwrap")
    if not bwrap_path:
        if not _BWRAP_WARNED:
            _BWRAP_WARNED = True
            logger.warning(
                "Bubblewrap (bwrap) binary not found on PATH. Commands will execute unconfined on the host."
            )
        return None
    if not _bwrap_usable(bwrap_path):
        if not _BWRAP_WARNED:
            _BWRAP_WARNED = True
            logger.warning(
                "Bubblewrap (bwrap) cannot create user namespaces on this kernel (e.g. WSL1 or restricted AppArmor). "
                "Commands will execute unconfined on the host."
            )
        return None

    ws_resolved = workspace_root.resolve()
    ws = str(ws_resolved)
    bwrap_cmd = [
        bwrap_path,
        "--ro-bind", "/", "/",
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--new-session",
        "--die-with-parent",
    ]

    home = Path.home().resolve()
    is_sysadmin = _is_sysadmin_agent(agent)

    if not is_sysadmin:
        bwrap_cmd.extend(["--cap-drop", "ALL"])
        if env is not None:
            bwrap_cmd.append("--clearenv")
            for k, v in env.items():
                bwrap_cmd.extend(["--setenv", str(k), str(v)])

    if not _should_allow_network(cmd, is_sysadmin=is_sysadmin, allow_network=allow_network):
        bwrap_cmd.append("--unshare-net")

    if not is_sysadmin:
        bwrap_cmd.extend(["--tmpfs", "/root"])
        bwrap_cmd.extend(["--tmpfs", "/run"])
        if Path("/var/run").exists() and not Path("/var/run").is_symlink():
            bwrap_cmd.extend(["--tmpfs", "/var/run"])
        for dns_dir in ("/run/systemd/resolve", "/run/resolvconf"):
            if Path(dns_dir).is_dir():
                bwrap_cmd.extend(["--ro-bind-try", dns_dir, dns_dir])

        if ws_resolved != Path("/home") and ws_resolved != Path("/"):
            bwrap_cmd.extend(["--tmpfs", "/home"])

        sensitive_dirs = [
            home / ".ssh",
            home / ".config" / "safi",
            home / ".config" / "gh",
            home / ".aws",
            home / ".azure",
            home / ".gnupg",
            home / ".kube",
            home / ".docker",
            home / ".local" / "share" / "keyrings",
        ]
        for sdir in sensitive_dirs:
            if sdir.exists() and sdir.is_dir():
                bwrap_cmd.extend(["--tmpfs", str(sdir)])

        sensitive_files = [
            home / ".config" / "safi" / "config.json",
            home / ".config" / "safi" / "inventory.json",
            home / ".bash_history",
            home / ".zsh_history",
            home / ".netrc",
            home / ".git-credentials",
            home / ".npmrc",
            home / ".pypirc",
        ]
        for sfile in sensitive_files:
            if sfile.exists():
                bwrap_cmd.extend(["--ro-bind-try", "/dev/null", str(sfile)])

        if (home / ".gitconfig").is_file():
            bwrap_cmd.extend(["--ro-bind-try", str(home / ".gitconfig"), str(home / ".gitconfig")])
        if (home / ".local" / "bin").is_dir():
            bwrap_cmd.extend(["--ro-bind-try", str(home / ".local" / "bin"), str(home / ".local" / "bin")])

        ssh_dir = home / ".ssh"
        if ssh_dir.exists() and ssh_dir.is_dir():
            bwrap_cmd.extend([
                "--ro-bind-try", str(ssh_dir / "known_hosts"), str(ssh_dir / "known_hosts"),
                "--ro-bind-try", str(ssh_dir / "known_hosts.old"), str(ssh_dir / "known_hosts.old"),
                "--ro-bind-try", str(ssh_dir / "config"), str(ssh_dir / "config"),
            ])

        if _is_software_engineer_agent(agent):
            for sock_path in _get_ssh_auth_sock_paths():
                bwrap_cmd.extend(["--ro-bind-try", sock_path, sock_path])

    bwrap_cmd.extend([
        "--bind", ws, ws,
        "--chdir", ws,
    ])

    if not is_sysadmin:
        for secret_file in _collect_workspace_secret_files(ws_resolved, agent=agent):
            bwrap_cmd.extend(["--ro-bind-try", "/dev/null", str(secret_file)])

    bwrap_cmd.extend(["bash", "-c", cmd])
    return bwrap_cmd


_MACOS_SANDBOX_PROBE_RESULT: Optional[bool] = None
_MACOS_SANDBOX_WARNED: bool = False


def _sb_quote(value: str) -> str:
    cleaned = value.replace("\x00", "").replace("\r", "").replace("\n", "")
    return '"' + cleaned.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _macos_sandbox_usable(sandbox_exec_path: str) -> bool:
    global _MACOS_SANDBOX_PROBE_RESULT
    if _MACOS_SANDBOX_PROBE_RESULT is not None:
        return _MACOS_SANDBOX_PROBE_RESULT
    try:
        res = subprocess.run(
            [sandbox_exec_path, "-p", "(version 1)(allow default)", "/usr/bin/true"],
            capture_output=True,
            timeout=3,
        )
        _MACOS_SANDBOX_PROBE_RESULT = (res.returncode == 0)
    except Exception:
        _MACOS_SANDBOX_PROBE_RESULT = False
    return _MACOS_SANDBOX_PROBE_RESULT


def _build_macos_sandbox_profile(
    workspace_root: Path,
    agent: Optional[str] = None,
    cmd: str = "",
    *,
    allow_network: Optional[bool] = None,
) -> str:
    ws_resolved = workspace_root.resolve()
    ws = str(ws_resolved)
    home = Path.home().resolve()
    home_str = str(home)
    is_sysadmin = _is_sysadmin_agent(agent)

    rules: List[str] = [
        "(version 1)",
        "(allow default)",
        *(
            []
            if _should_allow_network(cmd, is_sysadmin=is_sysadmin, allow_network=allow_network)
            else ["(deny network-outbound)"]
        ),
        "(deny file-write*)",
        "(allow file-write*"
        f" (subpath {_sb_quote(ws)})"
        ' (subpath "/tmp")'
        ' (subpath "/private/tmp")'
        ' (subpath "/var/folders")'
        ' (subpath "/private/var/folders")'
        ' (literal "/dev/null")'
        ' (literal "/dev/zero")'
        ' (literal "/dev/random")'
        ' (literal "/dev/urandom")'
        ' (literal "/dev/tty")'
        ' (literal "/dev/dtracehelper")'
        ' (regex #"^/dev/fd/"))',
    ]

    if not is_sysadmin:
        rules.append(
            '(deny file-read* (literal "/var/run/docker.sock") (literal "/private/var/run/docker.sock"))'
        )
        rules.append(
            "(deny network-outbound"
            ' (remote unix-socket (path-literal "/var/run/docker.sock"))'
            ' (remote unix-socket (path-literal "/private/var/run/docker.sock"))'
            f" (remote unix-socket (subpath {_sb_quote(home_str)})))"
        )
        if _is_software_engineer_agent(agent):
            for sock_path in _get_ssh_auth_sock_paths():
                rules.append(f"(allow network-outbound (remote unix-socket (path-literal {_sb_quote(sock_path)})))")

        if ws_resolved != home and ws_resolved != Path("/"):
            rules.append(f"(deny file-read-data (subpath {_sb_quote(home_str)}))")

        sensitive_dirs = [
            home / ".ssh",
            home / ".config" / "safi",
            home / ".config" / "gh",
            home / ".aws",
            home / ".azure",
            home / ".gnupg",
            home / ".kube",
            home / ".docker",
            home / "Library" / "Keychains",
        ]
        for sdir in sensitive_dirs:
            rules.append(f"(deny file-read-data (subpath {_sb_quote(str(sdir))}))")

        sensitive_files = [
            home / ".config" / "safi" / "config.json",
            home / ".config" / "safi" / "inventory.json",
            home / ".bash_history",
            home / ".zsh_history",
            home / ".netrc",
            home / ".git-credentials",
            home / ".npmrc",
            home / ".pypirc",
        ]
        for sfile in sensitive_files:
            rules.append(f"(deny file-read-data (literal {_sb_quote(str(sfile))}))")

        rules.append(f"(allow file-read-data (subpath {_sb_quote(ws)}))")
        rules.append(f"(allow file-read-data (literal {_sb_quote(str(home / '.gitconfig'))}))")
        rules.append(f"(allow file-read-data (subpath {_sb_quote(str(home / '.local' / 'bin'))}))")
        for ssh_allow in ("known_hosts", "known_hosts.old", "config"):
            rules.append(f"(allow file-read-data (literal {_sb_quote(str(home / '.ssh' / ssh_allow))}))")

        # Workspace secret masking (placed after workspace allow so Seatbelt last-match-wins denies reads).
        ws_re = re.escape(ws)
        for secret_file in _collect_workspace_secret_files(ws_resolved, agent=agent):
            rules.append(f"(deny file-read* (literal {_sb_quote(str(secret_file))}))")
        for pat in (
            rf"^{ws_re}(/.+)?/\.env$",
            rf"^{ws_re}(/.+)?/[^/]+\.(pem|key|p12|pfx|pkcs12|kdbx|jks)$",
            rf"^{ws_re}(/.+)?/(secrets\.json|terraform\.tfstate(\.[^/]+)?)$",
        ):
            rules.append(f"(deny file-read* (regex #{_sb_quote(pat)}))")

    return "\n".join(rules)


def _build_macos_sandbox_command(
    cmd: str,
    workspace_root: Path,
    agent: Optional[str] = None,
    *,
    allow_network: Optional[bool] = None,
) -> Optional[List[str]]:
    global _MACOS_SANDBOX_WARNED
    sandbox_exec_path = (
        "/usr/bin/sandbox-exec" if Path("/usr/bin/sandbox-exec").is_file() else None
    )
    if not sandbox_exec_path:
        if not _MACOS_SANDBOX_WARNED:
            _MACOS_SANDBOX_WARNED = True
            logger.warning(
                "macOS sandbox-exec binary not found at /usr/bin/sandbox-exec. Commands will execute unconfined on the host."
            )
        return None
    if not _macos_sandbox_usable(sandbox_exec_path):
        if not _MACOS_SANDBOX_WARNED:
            _MACOS_SANDBOX_WARNED = True
            logger.warning(
                "macOS sandbox-exec probe failed. Commands will execute unconfined on the host."
            )
        return None

    profile = _build_macos_sandbox_profile(
        workspace_root, agent=agent, cmd=cmd, allow_network=allow_network
    )
    return [sandbox_exec_path, "-p", profile, "/bin/bash", "-c", cmd]


def execute_tool(
    name: str,
    args: Dict[str, Any],
    workspace_root: Path,
    agent: Optional[str] = None,
    on_output: Optional[Callable[[str], None]] = None,
    allow_network: Optional[bool] = None,
) -> str:
    try:
        if agent:
            allowed_tools = {t["function"]["name"] for t in get_tools_for_agent(agent)}
            if allowed_tools and name not in allowed_tools:
                return f"Error: Tool '{name}' is not authorized for agent '{agent}'."

        if name == "read":
            path_str = args.get("path") or args.get("filePath") or args.get("file_path") or ""
            if not path_str.strip():
                return "Error: 'path' parameter is required for read."
            target = resolve_safe_path(path_str, workspace_root, agent=agent)
            if not target.exists():
                return f"Error: No such file: {path_str}"
            if target.is_dir():
                return f"Error: {path_str} is a directory. Use list instead."

            raw_start = args.get("offset") or args.get("line_start") or args.get("start_line") or args.get("startLine")
            raw_end = args.get("line_end") or args.get("end_line") or args.get("endLine")
            raw_limit = args.get("limit")

            offset = max(1, _safe_int(raw_start, 1))
            if raw_end is not None:
                calc_limit = max(1, _safe_int(raw_end, offset) - offset + 1)
                limit = min(calc_limit, 2000)
            elif raw_limit is not None:
                limit = max(1, min(_safe_int(raw_limit, 1000), 2000))
            else:
                limit = 1000

            with target.open("r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()

            total = len(lines)
            if total == 0:
                return "(empty file)"
            if offset > total:
                return f"Error: offset {offset} is past end of file ({total} lines total)."

            slice_lines = lines[offset - 1 : offset - 1 + limit]
            max_read_chars = 18_000
            rendered_lines: List[str] = []
            used_chars = 0
            for i, line in enumerate(slice_lines):
                entry = f"{offset + i}: {line}"
                if rendered_lines and used_chars + len(entry) > max_read_chars:
                    break
                rendered_lines.append(entry)
                used_chars += len(entry)
            body = "".join(rendered_lines)
            last_line = offset - 1 + len(rendered_lines)
            truncated = last_line < total
            note = (
                f"\n... [file truncated at line {last_line} of {total} lines total. "
                f"Use read(path='{path_str}', offset={last_line + 1}, limit=300) or grep if you need lines after {last_line}.]"
                if truncated else ""
            )
            return body + note

        elif name == "write":
            path_str = args.get("path") or args.get("filePath") or args.get("file_path") or ""
            if not path_str.strip():
                return "Error: 'path' parameter is required for write."
            content = str(args.get("content") if args.get("content") is not None else "")
            if path_str.endswith("scratchpad.md") and "\\n" in content and "\n" not in content:
                content = content.replace("\\n", "\n")
            target = resolve_safe_path(path_str, workspace_root, agent=agent)
            if target == workspace_root.resolve() or target.is_dir():
                return f"Error: Cannot write to directory '{path_str}'. Specify a target file path."
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return f"Successfully wrote {len(content)} characters to {path_str}."

        elif name == "edit":
            path_str = args.get("path") or args.get("filePath") or args.get("file_path") or ""
            if not path_str.strip():
                return "Error: 'path' parameter is required for edit."
            target_str = (
                args.get("target")
                or args.get("oldString")
                or args.get("old_string")
                or args.get("old_str")
                or args.get("oldText")
                or ""
            )
            replacement_str = (
                args.get("replacement")
                or args.get("newString")
                or args.get("new_string")
                or args.get("new_str")
                or args.get("newText")
                or ""
            )
            if not target_str:
                return f"Error: 'target' text is required for edit. Use 'write' to create or rewrite {path_str}."
            target = resolve_safe_path(path_str, workspace_root, agent=agent)
            if not target.exists():
                return f"Error: No such file: {path_str}"

            text = target.read_text(encoding="utf-8", errors="replace")
            count = text.count(target_str)
            if count == 0:
                normalized_text = text.replace("\r\n", "\n")
                normalized_target = target_str.replace("\r\n", "\n")
                normalized_replacement = replacement_str.replace("\r\n", "\n")
                if normalized_target in normalized_text and normalized_text.count(normalized_target) == 1:
                    new_text = normalized_text.replace(normalized_target, normalized_replacement, 1)
                    target.write_text(new_text, encoding="utf-8")
                    return f"Successfully applied edit to {path_str}."
                if "\\n" in normalized_target and "\n" not in normalized_target:
                    unescaped_target = normalized_target.replace("\\n", "\n")
                    unescaped_replacement = normalized_replacement.replace("\\n", "\n")
                    if unescaped_target in normalized_text and normalized_text.count(unescaped_target) == 1:
                        new_text = normalized_text.replace(unescaped_target, unescaped_replacement, 1)
                        target.write_text(new_text, encoding="utf-8")
                        return f"Successfully applied edit to {path_str}."
                return f"Error: Target text block not found in {path_str}. Verify whitespace and indentation, or use 'write' to rewrite the full file."
            if count > 1:
                return f"Error: Target text occurs {count} times in {path_str}. Provide more surrounding lines for uniqueness, or use 'write' to rewrite the full file."

            new_text = text.replace(target_str, replacement_str, 1)
            target.write_text(new_text, encoding="utf-8")
            return f"Successfully applied edit to {path_str}."

        elif name in ("delete", "remove"):
            path_str = args.get("path") or args.get("filePath") or args.get("file_path") or ""
            if not path_str.strip():
                return "Error: 'path' parameter is required for delete."
            target = resolve_safe_path(path_str, workspace_root, follow_symlinks=False, agent=agent)
            if not target.exists() and not target.is_symlink():
                norm_p = path_str.replace("\\", "/").strip("/")
                if norm_p == ".safi/scratchpad.md" or norm_p.endswith("/.safi/scratchpad.md"):
                    return f"Already absent: {path_str}"
                return f"Error: No such file or directory: {path_str}"
            if target == workspace_root.resolve():
                return "Error: Cannot delete the repository root directory."
            if target.is_symlink() or target.is_file():
                target.unlink()
                return f"Successfully deleted file: {path_str}"
            elif target.is_dir():
                protected_item = _dir_contains_protected(target, agent=agent)
                if protected_item:
                    raise PermissionError(
                        f"Access denied: Cannot delete directory '{path_str}' because it contains protected item '{protected_item}'."
                    )
                shutil.rmtree(target)
                return f"Successfully deleted directory: {path_str}"
            return f"Error: Cannot delete '{path_str}'."

        elif name == "grep":
            pattern = args.get("pattern") or ""
            sub_path = args.get("path") or "."
            include = args.get("include")
            search_dir = resolve_safe_path(sub_path, workspace_root, agent=agent)
            if not search_dir.exists():
                return f"Error: Path does not exist: {sub_path}"

            max_matches = 100

            if (workspace_root / ".git").is_dir():
                try:
                    cmd = ["git", "grep", "--untracked", "-n", "-I", "-E", "-e", pattern, "--"]
                    base = "" if sub_path in (".", "./", "") else sub_path.rstrip("/")
                    if include:
                        glob_pat = include if any(c in include for c in "*?[") else f"*{include}"
                        cmd.append(f":(glob){base + '/' if base else ''}**/{glob_pat}")
                    elif base:
                        cmd.append(base)
                    proc = subprocess.run(
                        cmd,
                        cwd=str(workspace_root),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=5,
                    )
                    if proc.returncode == 0:
                        lines = [
                            l for l in proc.stdout.splitlines()
                            if l.strip() and not _is_secret_name(Path(l.split(":", 1)[0]).name, agent=agent)
                        ]
                        if not lines:
                            return f"No matches found for pattern: '{pattern}'"
                        if len(lines) > max_matches:
                            return "\n".join(lines[:max_matches]) + f"\n... [reached {max_matches} match limit]"
                        return "\n".join(lines)
                    elif proc.returncode == 1:
                        return f"No matches found for pattern: '{pattern}'"
                except Exception as exc:
                    logger.warning("ripgrep fallback failed for pattern %r: %s", pattern, exc)

            try:
                regex = re.compile(pattern, re.IGNORECASE)
            except re.error:
                regex = None
            matches: List[str] = []

            for dirpath, dirnames, filenames in os.walk(search_dir):
                dirnames[:] = [
                    d for d in sorted(dirnames)
                    if d not in SKIP_DIRS and d.lower() not in FORBIDDEN_DIRS and not d.startswith(".")
                ]
                for f in sorted(filenames):
                    if f.startswith(".") or _is_secret_name(f, agent=agent):
                        continue
                    if any(f.lower().endswith(ext) for ext in BINARY_EXTENSIONS):
                        continue
                    if include and not fnmatch.fnmatch(f, include):
                        continue
                    file_path = Path(dirpath) / f
                    try:
                        if file_path.stat().st_size > MAX_GREP_FILE_SIZE:
                            continue
                        rel = file_path.relative_to(workspace_root.resolve()).as_posix()
                        with file_path.open("r", encoding="utf-8", errors="replace") as fh:
                            for idx, line in enumerate(fh, start=1):
                                matched = regex.search(line) if regex else (pattern.lower() in line.lower())
                                if matched:
                                    matches.append(f"{rel}:{idx}: {line.strip()[:200]}")
                                    if len(matches) >= max_matches:
                                        return "\n".join(matches) + f"\n... [reached {max_matches} match limit]"
                    except (OSError, PermissionError):
                        continue

            if not matches:
                return f"No matches found for pattern: '{pattern}'"
            return "\n".join(matches)

        elif name == "glob":
            pattern = (args.get("pattern") or "*").replace("\\", "/")
            if pattern.startswith("./"):
                pattern = pattern[2:]
            sub_path = args.get("path") or "."
            search_dir = resolve_safe_path(sub_path, workspace_root, agent=agent)
            if not search_dir.exists():
                return f"Error: Path does not exist: {sub_path}"

            compiled_glob = _glob_to_regex(pattern)
            explicit_dot_dirs = {
                seg for seg in pattern.split("/")
                if seg.startswith(".")
                and seg not in (".", "..")
                and seg not in SKIP_DIRS
                and seg.lower() not in FORBIDDEN_DIRS
            }

            matched_files: List[str] = []
            for dirpath, dirnames, filenames in os.walk(search_dir):
                dirnames[:] = [
                    d for d in sorted(dirnames)
                    if d not in SKIP_DIRS
                    and d.lower() not in FORBIDDEN_DIRS
                    and (not d.startswith(".") or d in explicit_dot_dirs)
                ]
                for f in sorted(filenames):
                    if f.startswith(".") or _is_secret_name(f, agent=agent):
                        continue
                    if any(f.lower().endswith(ext) for ext in BINARY_EXTENSIONS):
                        continue
                    file_path = Path(dirpath) / f
                    try:
                        rel = file_path.relative_to(workspace_root.resolve()).as_posix()
                        if _glob_match(rel, f, pattern, compiled_glob):
                            matched_files.append(rel)
                            if len(matched_files) >= 200:
                                return "\n".join(matched_files) + "\n... [limit reached]"
                    except (OSError, PermissionError):
                        continue
            return "\n".join(matched_files) if matched_files else "No files matched."

        elif name == "list":
            sub_path = args.get("path") or "."
            target = resolve_safe_path(sub_path, workspace_root, agent=agent)
            if not target.exists():
                return f"Error: Path does not exist: {sub_path}"
            if not target.is_dir():
                return f"Error: {sub_path} is a file, not a directory."

            entries = []
            for item in sorted(target.iterdir()):
                if (
                    item.name.startswith(".")
                    or item.name in SKIP_DIRS
                    or item.name.lower() in FORBIDDEN_DIRS
                    or _is_secret_name(item.name, agent=agent)
                ):
                    continue
                suffix = "/" if item.is_dir() else ""
                entries.append(f"{item.name}{suffix}")
            return "\n".join(entries) if entries else "(empty directory)"

        elif name == "bash":
            cmd = args.get("command") or ""
            is_sysadmin = _is_sysadmin_agent(agent)
            if not is_sysadmin:
                if re.search(r"\b(sys-exec)\b", cmd) or "inventory.json" in cmd:
                    return (
                        "Error: Access denied. 'sys-exec' and the infrastructure inventory (inventory.json) "
                        "are restricted exclusively to the Systems Administrator agent."
                    )
            bash_timeout = 420 if is_sysadmin else 120
            idle_timeout = BASH_IDLE_TIMEOUT_SYSADMIN if is_sysadmin else BASH_IDLE_TIMEOUT_DEFAULT
            if is_sysadmin:
                clean_env = os.environ.copy()
            else:
                _allowed_env_keys = {
                    "PATH",
                    "HOME",
                    "USER",
                    "LOGNAME",
                    "SHELL",
                    "LANG",
                    "LANGUAGE",
                    "TERM",
                    "COLORTERM",
                    "TMPDIR",
                    "TZ",
                    "EDITOR",
                    "VISUAL",
                    "PAGER",
                    "VIRTUAL_ENV",
                    "CONDA_DEFAULT_ENV",
                    "CONDA_PREFIX",
                    "PYTHONPATH",
                    "NODE_PATH",
                    "GOPATH",
                    "CARGO_HOME",
                    "RUSTUP_HOME",
                    "NVM_DIR",
                    "PYENV_ROOT",
                    "HTTP_PROXY",
                    "HTTPS_PROXY",
                    "NO_PROXY",
                    "http_proxy",
                    "https_proxy",
                    "no_proxy",
                    "SSL_CERT_FILE",
                    "SSL_CERT_DIR",
                    "REQUESTS_CA_BUNDLE",
                    "CURL_CA_BUNDLE",
                    "CI",
                    "NO_COLOR",
                    "FORCE_COLOR",
                    "CLICOLOR",
                    "CLICOLOR_FORCE",
                    "COLUMNS",
                    "LINES",
                }
                clean_env = {
                    k: v
                    for k, v in os.environ.items()
                    if k in _allowed_env_keys or k.startswith("LC_")
                }
                if _is_software_engineer_agent(agent) and os.environ.get("SSH_AUTH_SOCK"):
                    clean_env["SSH_AUTH_SOCK"] = os.environ["SSH_AUTH_SOCK"]
            home_bin = str(Path.home() / ".local" / "bin")
            cur_path = clean_env.get("PATH", "")
            path_parts = cur_path.split(os.pathsep) if cur_path else []
            for bp in (home_bin, "/usr/local/bin", "/usr/bin", "/bin"):
                if bp not in path_parts:
                    path_parts.insert(0, bp)
            clean_env["PATH"] = os.pathsep.join(path_parts)

            allow_unsandboxed = os.environ.get("SAFI_ALLOW_UNSANDBOXED", "").strip().lower() in ("1", "true", "yes")
            sandbox_cmd: Optional[List[str]] = None
            if sys.platform == "darwin":
                sandbox_cmd = _build_macos_sandbox_command(
                    cmd, workspace_root, agent=agent, allow_network=allow_network
                )
                if sandbox_cmd is None and not allow_unsandboxed:
                    return (
                        "Error: macOS sandbox-exec sandbox is unavailable on this host. "
                        "Refusing to execute unconfined shell command. Set "
                        "SAFI_ALLOW_UNSANDBOXED=1 to explicitly allow unsandboxed execution."
                    )
            elif sys.platform.startswith("linux"):
                sandbox_cmd = _build_bwrap_command(
                    cmd, workspace_root, agent=agent, env=clean_env, allow_network=allow_network
                )
                if sandbox_cmd is None and not allow_unsandboxed:
                    return (
                        "Error: Bubblewrap (bwrap) sandbox is unavailable on this Linux/WSL host. "
                        "Refusing to execute unconfined shell command. Install bubblewrap or set "
                        "SAFI_ALLOW_UNSANDBOXED=1 to explicitly allow unsandboxed execution."
                    )
            popen_args: Any = sandbox_cmd if sandbox_cmd else cmd
            use_shell = not bool(sandbox_cmd)

            output_lines: List[str] = []
            last_progress_msg: Optional[str] = None
            started_at = time.monotonic()
            last_output_at = [started_at]
            popen_kwargs: Dict[str, Any] = {
                "shell": use_shell,
                "cwd": str(workspace_root),
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "text": True,
                "bufsize": 1,
                "env": clean_env,
                "start_new_session": True,
            }
            if os.name == "posix":
                popen_kwargs["preexec_fn"] = _harden_child_process
            proc = subprocess.Popen(popen_args, **popen_kwargs)

            def _read_stdout() -> None:
                nonlocal last_progress_msg
                if not proc.stdout:
                    return
                try:
                    for raw_line in iter(proc.stdout.readline, ""):
                        last_output_at[0] = time.monotonic()
                        stripped = raw_line.strip()
                        if stripped.startswith("[SAFI_PROGRESS]"):
                            prog = stripped[len("[SAFI_PROGRESS]") :].strip()
                            if prog:
                                last_progress_msg = prog
                                if on_output:
                                    try:
                                        on_output(prog)
                                    except Exception as exc:
                                        logger.debug("Progress callback error: %s", exc)
                            continue
                        output_lines.append(raw_line)
                        if stripped and on_output:
                            try:
                                on_output(stripped)
                            except Exception as exc:
                                logger.debug("Output callback error: %s", exc)
                except Exception as exc:
                    logger.warning("bash stdout reader thread aborted: %s", exc)

            reader_thread = threading.Thread(target=_read_stdout, daemon=True)
            reader_thread.start()

            timed_out_reason: Optional[str] = None
            try:
                while True:
                    now = time.monotonic()
                    remaining_total = bash_timeout - (now - started_at)
                    remaining_idle = idle_timeout - (now - last_output_at[0])
                    if remaining_total <= 0:
                        timed_out_reason = "total"
                        raise subprocess.TimeoutExpired(cmd, bash_timeout)
                    if remaining_idle <= 0:
                        timed_out_reason = "idle"
                        raise subprocess.TimeoutExpired(cmd, idle_timeout)
                    step = min(0.25, remaining_total, remaining_idle)
                    try:
                        returncode = proc.wait(timeout=step)
                        break
                    except subprocess.TimeoutExpired:
                        continue
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except Exception as exc:
                    logger.debug("killpg SIGTERM failed for pid %s: %s", proc.pid, exc)
                    try:
                        proc.terminate()
                    except Exception as exc2:
                        logger.debug("terminate failed for pid %s: %s", proc.pid, exc2)
                try:
                    proc.wait(timeout=2)
                except Exception as exc:
                    logger.debug("bash process %s did not exit after SIGTERM: %s", proc.pid, exc)
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except Exception as exc2:
                        logger.debug("killpg SIGKILL failed for pid %s: %s", proc.pid, exc2)
                        try:
                            proc.kill()
                        except Exception as exc3:
                            logger.warning("Could not kill timed-out bash process %s: %s", proc.pid, exc3)
                reader_thread.join(timeout=1.0)
                partial_out = "".join(output_lines).strip()
                if len(partial_out) > 4000:
                    partial_out = "... [earlier output truncated]\n" + partial_out[-4000:]
                if timed_out_reason == "idle":
                    msg_parts = [
                        f"Error: 'bash' produced no output for {int(idle_timeout)}s and was terminated "
                        "(likely waiting for interactive input such as a password prompt or a hung remote command). "
                        "Use non-interactive flags (e.g. -passin, BatchMode=yes, -y) or ask the user for required input first."
                    ]
                else:
                    msg_parts = [f"Error: 'bash' timed out after {bash_timeout}s."]
                if last_progress_msg:
                    msg_parts.append(f"Last reported progress: {last_progress_msg}")
                if partial_out:
                    msg_parts.append(f"Partial output captured before timeout:\n{partial_out}")
                cmd_lower = cmd.lower()
                is_remote_or_service = is_sysadmin or any(
                    tok in cmd_lower
                    for tok in (
                        "sys-exec",
                        "ssh ",
                        "install-windowsfeature",
                        "install-adds",
                        "restart-computer",
                        "reboot",
                        "apt ",
                        "apt-get",
                        "dnf ",
                        "yum ",
                        "systemctl",
                    )
                )
                if is_remote_or_service:
                    msg_parts.append(
                        "IMPORTANT: Remote installations, domain promotions, or reboots may still be "
                        "completing in the background on the target host. Before re-running this command, "
                        "inspect the current remote state (e.g. Get-WindowsFeature, Get-Service, "
                        "Get-Process TiWorker, ps aux, or uptime) to check if the operation already "
                        "succeeded or is still running."
                    )
                else:
                    msg_parts.append("Narrow the command or run it in smaller steps.")
                return "\n".join(msg_parts)

            reader_thread.join(timeout=1.0)
            out = "".join(output_lines)
            if len(out) > 20000:
                out = out[:20000] + f"\n... [output truncated, {len(out)} chars total]"
            return f"Exit code {returncode}\n{out}".strip()

        elif name in ("task", "delegate_subagent"):
            desc = args.get("description", "")
            return f"Subagent task '{desc}' processed."

        elif name in ("question", "ask_user"):
            q_text = args.get("question") or ""
            return f"Clarification requested: {q_text}"

        elif name == "git_status":
            proc = subprocess.run(
                ["git", "status", "--short", "--branch"],
                cwd=str(workspace_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=30,
            )
            out = proc.stdout.strip() if proc.stdout else "(clean working tree)"
            return f"Git Status:\n{out}"

        elif name == "git_diff":
            staged = bool(args.get("staged", False))
            path_arg = (args.get("path") or "").strip()
            diff_cmd = ["git", "diff"]
            if staged:
                diff_cmd.append("--staged")
            if path_arg:
                resolve_safe_path(path_arg, workspace_root, agent=agent)
                diff_cmd.extend(["--", path_arg])
            proc = subprocess.run(
                diff_cmd,
                cwd=str(workspace_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=60,
            )
            out = proc.stdout.strip() if proc.stdout else "(no diff)"
            if len(out) > 20000:
                out = out[:20000] + f"\n... [diff truncated, {len(out)} chars total]"
            return out

        elif name == "m365_admin":
            from . import cloud
            action = str(args.get("action") or "").strip()
            params = args.get("params") or {}
            for k in ("user_id", "upn", "email", "temp_password", "force_change", "sku_id", "query", "search", "limit"):
                if k in args and k not in params:
                    params[k] = args[k]
            tenant = args.get("tenant")
            return cloud.execute_m365_admin(action=action, params=params, tenant_alias=tenant)

        elif name == "azure_admin":
            from . import cloud
            action = str(args.get("action") or "").strip()
            params = args.get("params") or {}
            for k in ("resource_group", "vm_name", "name", "action", "resource_type"):
                if k in args and k not in params:
                    params[k] = args[k]
            subscription = args.get("subscription")
            return cloud.execute_azure_admin(action=action, params=params, subscription_alias=subscription)

        elif name == "cloud_status":
            from . import cloud
            return cloud.execute_cloud_status()

        elif name == "schedule_followup":
            from . import scheduler
            delay_raw = str(args.get("delay") or args.get("in") or args.get("after") or "").strip()
            instruction = str(
                args.get("instruction") or args.get("prompt") or args.get("task") or ""
            ).strip()
            label = str(args.get("label") or "").strip()
            if not delay_raw:
                return "Error: 'delay' parameter is required for schedule_followup (e.g. '3m', '90s')."
            if not instruction:
                return "Error: 'instruction' parameter is required for schedule_followup."
            delay_sec = scheduler.parse_time_offset(delay_raw)
            if delay_sec is None:
                return f"Error: Could not parse delay '{delay_raw}'. Use formats like '30s', '3m', '1h'."
            delay_sec = max(15.0, min(86400.0, delay_sec))
            sched = scheduler.get_scheduler()
            for existing in sched.list_active_tasks():
                if (
                    existing.status == "pending"
                    and existing.prompt.strip().lower() == instruction.lower()
                    and (existing.agent or "") == (agent or "")
                ):
                    rem = scheduler.format_remaining_time(existing.remaining_seconds)
                    return (
                        f"Follow-up already scheduled ({existing.id}, runs in {rem}): "
                        f"'{existing.prompt}'. Cancel with /schedule cancel {existing.id}."
                    )
            task = sched.schedule_once(
                delay_seconds=delay_sec,
                prompt=instruction,
                label=label,
                agent=agent,
            )
            fmt_delay = scheduler.format_remaining_time(delay_sec)
            return (
                f"Scheduled automatic follow-up {task.id} in {fmt_delay}: '{task.prompt}'. "
                f"(Runs automatically while this safi-cli session stays open; manage with /schedules or /schedule cancel {task.id}.)"
            )

        else:
            return f"Unknown tool: '{name}'"

    except subprocess.TimeoutExpired as exc:
        return f"Error: '{name}' timed out after {exc.timeout:.0f}s. Narrow the command or run it in smaller steps."
    except PermissionError as exc:
        return f"Error: {exc}"
    except Exception as exc:
        return f"Tool execution error: {exc}"
