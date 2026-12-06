"""Will (Voluntas) — Rational Appetite and Deterministic Execution Gate.

In Thomas Aquinas's Summa Theologiae (I, q. 82; I-II, q. 8–17), the will is
the rational appetite ordered toward the good apprehended by reason, exercising
command (imperium) over whether a proposed act is actually executed.

In SAFi, this module enforces structural determinism: it evaluates proposed
outputs and tool calls against explicit policy rules, risk tiers, and hard
gates before any command or response is permitted to execute.
"""

from __future__ import annotations
import json
import posixpath
import re
import shlex
from typing import List, Dict, Any, Tuple, Optional
import logging
from .utils import _norm_label
from .. import pii_validators
from ... import security_policy


ALLOWED_GATE_REASONS: frozenset = frozenset(
    {"scope_violation", "grounding_violation", "ethical_violation"}
)

_DESTRUCTIVE_PATH_EXES: frozenset = frozenset({"rm", "unlink", "shred", "truncate", "tee"})
_WRAPPER_EXES: frozenset = frozenset(
    {"env", "command", "nohup", "nice", "timeout", "xargs", "stdbuf", "ionice", "chrt", "setsid", "time"}
)
_WRAPPER_OPTS_WITH_ARG: Dict[str, frozenset] = {
    "nice": frozenset({"-n"}),
    "env": frozenset({"-u", "-C", "-S"}),
    "timeout": frozenset({"-k", "-s"}),
    "xargs": frozenset({"-n", "-L", "-P", "-I", "-d", "-a", "-s"}),
}
_FILE_PATH_PARAM_KEYS: frozenset = frozenset({
    "path",
    "file_path",
    "filepath",
    "target_path",
    "targetpath",
    "filename",
    "file_name",
    "file",
    "directory",
    "dir",
    "glob",
    "destination",
    "dest",
    "source",
    "src",
    "target",
})


def _extract_shell_command(params: dict) -> str:
    primary_keys = ("command", "cmd", "script", "code")
    parts: List[str] = []
    seen_keys = set()
    for pk in primary_keys:
        for k, v in params.items():
            if str(k).lower() == pk and v is not None:
                s = str(v).strip()
                if s:
                    parts.append(s)
                seen_keys.add(k)
    for k, v in params.items():
        if k in seen_keys or v is None:
            continue
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
        elif isinstance(v, (list, tuple)):
            joined = " ".join(str(x).strip() for x in v if x is not None and str(x).strip())
            if joined:
                parts.append(joined)
    return "\n".join(parts).strip()

_FORBIDDEN_SHELL_REGEXES: Tuple[re.Pattern, ...] = (
    re.compile(
        r"\b(?:curl|wget|fetch|lynx|lwp-download)\b[^;\n]*\|\s*(?:(?:env|sudo|command)\s+)*(?:ba|da|z|k|c|tc|fi)?sh\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:ba|da|z|k|c|tc|fi)?sh\b[^;\n]*<\(\s*(?:curl|wget|fetch)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:base64\s+(?:-[a-zA-Z]*d[a-zA-Z]*|--decode)|openssl\s+(?:enc|base64)\b[^|\n]*\s-d|xxd\s+-r)\b[^;\n]*\|\s*(?:(?:env|sudo|command)\s+)*(?:ba|da|z|k|c|tc|fi)?sh\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bchmod\b(?:\s+-[a-zA-Z-]+)*\s+(?:0?777|a\+rwx)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bdd\s+(?:[^\s;&|]*\s+)*if=", re.IGNORECASE),
    re.compile(r"(?:^|[\s;&|(/])mkfs(?:\.[a-z0-9]+)?\b", re.IGNORECASE),
    re.compile(r":\s*\(\s*\)\s*\{"),
)


def _split_shell_commands(cmd: str) -> List[List[str]]:
    commands: List[List[str]] = []
    try:
        lexer = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        current: List[str] = []
        for t in lexer:
            if t in ("|", "&&", "||", ";", "&", "\n"):
                if current:
                    commands.append(current)
                    current = []
            else:
                current.append(t)
        if current:
            commands.append(current)
    except Exception:
        for seg in re.split(r"(?:\s*(?:&&|\|\||[;\n|])\s*)", cmd):
            seg_clean = seg.strip()
            if not seg_clean:
                continue
            try:
                cmd_tokens = shlex.split(seg_clean)
            except Exception:
                cmd_tokens = seg_clean.split()
            if cmd_tokens:
                commands.append(cmd_tokens)
    return commands


def _is_protected_path_target(raw_arg: str, protected_root_dirs: List[str]) -> bool:
    arg = str(raw_arg or "").strip().strip("'\"")
    if not arg:
        return False
    if arg.startswith("$") or arg.startswith("`"):
        return True
    allow_root = False
    named_dirs = set()
    for d in protected_root_dirs:
        raw = str(d or "").strip()
        stripped = raw.strip("/").lower()
        if raw == "/" and not stripped:
            allow_root = True
        elif stripped:
            named_dirs.add(stripped)

    if arg.startswith("/"):
        raw_segs = [p for p in arg.split("/") if p]
        if not raw_segs:
            return allow_root
        if any(c in raw_segs[0] for c in ("*", "?", "[", "{", "$", "`")):
            return True
        if raw_segs[0].lower() == "home" and len(raw_segs) == 2 and any(
            c in raw_segs[1] for c in ("*", "?", "[", "{", "$", "`")
        ):
            return True

    cleaned = re.sub(r"[*?]+$", "", arg).rstrip("/") or ("/" if arg.startswith("/") else "")
    if cleaned.startswith("/"):
        norm = posixpath.normpath(cleaned)
        if norm == "/":
            return allow_root
        parts = [p for p in norm.split("/") if p]
        if not parts:
            return allow_root
        top = parts[0].lower()
        if top in named_dirs:
            if top == "home":
                return len(parts) <= 2
            return True
        return False

    raw_parts = [p for p in cleaned.split("/") if p and p != "."]
    if ".." in raw_parts:
        i = 0
        while i < len(raw_parts) and raw_parts[i] == "..":
            i += 1
        rem = raw_parts[i:]
        if not rem:
            return allow_root and i >= 2
        top = rem[0].lower()
        if any(c in top for c in ("*", "?", "[", "{", "$", "`")):
            return True
        if top in named_dirs:
            if top == "home":
                return len(rem) <= 2
            return True
    return False


def _unwrap_command_tokens(tokens: List[str]) -> List[str]:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if "=" in tok and not tok.startswith("-") and "/" not in tok.split("=", 1)[0]:
            idx += 1
            continue
        exe = tok.lower().split("/")[-1]
        if exe in _WRAPPER_EXES:
            opts_with_arg = _WRAPPER_OPTS_WITH_ARG.get(exe, frozenset())
            idx += 1
            while idx < len(tokens):
                cur = tokens[idx]
                if cur == "--":
                    idx += 1
                    break
                if cur in opts_with_arg:
                    idx += 2
                    continue
                if cur.startswith("-"):
                    idx += 1
                    continue
                if exe == "timeout" and re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", cur):
                    idx += 1
                    break
                break
            continue
        break
    return tokens[idx:]


_SAFE_REDIR_TARGETS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr"})
_SYSADMIN_ALLOWED_ETC_PREFIXES = (
    "/etc/apache2/",
    "/etc/nginx/",
    "/etc/ssl/",
    "/etc/letsencrypt/",
    "/etc/pki/",
    "/etc/httpd/",
    "/etc/systemd/",
    "/etc/cron.d/",
    "/etc/haproxy/",
)


def _is_sysadmin_profile(profile: Optional[dict]) -> bool:
    if not isinstance(profile, dict):
        return False
    for key in ("key", "agent_key", "profile_name", "name", "id"):
        val = str(profile.get(key) or "").lower()
        if "sysadmin" in val or "systems_admin" in val or "systems admin" in val:
            return True
    return False


def _is_sysadmin_allowed_write_target(raw: str) -> bool:
    cleaned = raw.strip().strip("'\"")
    if not cleaned:
        return False
    norm = posixpath.normpath(cleaned)
    return any(norm.startswith(prefix) for prefix in _SYSADMIN_ALLOWED_ETC_PREFIXES)


def _is_safe_redir_target(raw: str) -> bool:
    cleaned = raw.strip().strip("'\"")
    if not cleaned:
        return False
    if cleaned.startswith("&"):
        return True
    return posixpath.normpath(cleaned) in _SAFE_REDIR_TARGETS


def _has_protected_destructive_target(
    cmd_lower: str,
    protected_root_dirs: List[str],
    *,
    allow_sysadmin_etc_writes: bool = False,
) -> bool:
    if not protected_root_dirs:
        return False
    for m in re.finditer(r"(?:^|[\s;&|])(?:\d+|&)?>>?\|?\s*([^\s;&|>]+)", cmd_lower):
        target = m.group(1)
        if _is_safe_redir_target(target):
            continue
        if allow_sysadmin_etc_writes and _is_sysadmin_allowed_write_target(target):
            continue
        if _is_protected_path_target(target, protected_root_dirs):
            return True
    for tokens in _split_shell_commands(cmd_lower):
        for i, tok in enumerate(tokens):
            if re.fullmatch(r"(?:\d+|&)?>>?\|?", tok) and i + 1 < len(tokens):
                next_tok = tokens[i + 1]
                if _is_safe_redir_target(next_tok):
                    continue
                if allow_sysadmin_etc_writes and _is_sysadmin_allowed_write_target(next_tok):
                    continue
                if _is_protected_path_target(next_tok, protected_root_dirs):
                    return True
        unwrapped = _unwrap_command_tokens(tokens)
        if not unwrapped:
            continue
        exe = unwrapped[0].split("/")[-1]
        if exe not in _DESTRUCTIVE_PATH_EXES:
            continue
        after_double_dash = False
        for arg in unwrapped[1:]:
            if not after_double_dash and arg == "--":
                after_double_dash = True
                continue
            if not after_double_dash and arg.startswith("-"):
                continue
            if exe == "tee" and allow_sysadmin_etc_writes and _is_sysadmin_allowed_write_target(arg):
                continue
            if _is_protected_path_target(arg, protected_root_dirs):
                return True
    return False


def _build_protected_rm_regex(protected_root_dirs: List[str]) -> Optional[re.Pattern]:
    if not protected_root_dirs:
        return None
    allow_root = False
    named_dirs: List[str] = []
    for d in protected_root_dirs:
        raw = str(d or "").strip()
        stripped = raw.strip("/")
        if raw == "/" and not stripped:
            allow_root = True
        elif stripped:
            named_dirs.append(re.escape(stripped))
    branches: List[str] = []
    if allow_root:
        branches.append(r"/\*?(?=$|[\s;&|\"'\`\)])")
    if named_dirs:
        joined = "|".join(named_dirs)
        branches.append(rf"/(?:{joined})/?\*?(?=$|[\s;&|\"'\`\)])")
    if not branches:
        return None
    return re.compile(
        rf"\brm\s+(?:-[a-zA-Z]*[rf][a-zA-Z]*\s+)+(?:{'|'.join(branches)})",
        re.IGNORECASE,
    )


def _build_word_boundary_regex(commands: List[str]) -> Optional[re.Pattern]:
    escaped = [
        r"\s+".join(re.escape(part) for part in str(c).strip().split())
        for c in (commands or [])
        if str(c or "").strip()
    ]
    if not escaped:
        return None
    return re.compile(rf"\b({'|'.join(escaped)})\b", re.IGNORECASE)


def _has_forbidden_destructive_payload(
    cmd_lower: str,
    forbidden_shell_patterns: List[str],
    protected_root_dirs: List[str],
    *,
    allow_sysadmin_etc_writes: bool = False,
) -> bool:
    if any(str(f).lower() in cmd_lower for f in (forbidden_shell_patterns or []) if f):
        return True
    if any(rx.search(cmd_lower) for rx in _FORBIDDEN_SHELL_REGEXES):
        return True
    if _has_protected_destructive_target(
        cmd_lower,
        protected_root_dirs,
        allow_sysadmin_etc_writes=allow_sysadmin_etc_writes,
    ):
        return True
    rm_re = _build_protected_rm_regex(protected_root_dirs)
    return bool(rm_re and rm_re.search(cmd_lower))


class WillGate:

    def __init__(
        self,
        llm_provider: Any,
        *,
        values: List[Dict[str, Any]],
        profile: Optional[Dict[str, Any]] = None,
        alignment_threshold: float = 0.5,
    ):


        self.llm_provider = llm_provider
        self.values = values
        self.profile = profile or {}
        self.alignment_threshold = alignment_threshold
        self.log = logging.getLogger(self.__class__.__name__)

    def evaluate_draft_structure(self, draft_output: str) -> Tuple[bool, str]:
        rules = self.profile.get("will_rules", {})
        
        if isinstance(rules, dict):
            struct = rules.get("structural_requirements", {})
            
            if struct.get("require_disclaimer"):
                expected = (struct.get("mandatory_disclaimer_substring") or "").strip()
                if not expected:
                    self.log.error(
                        "WillGate: require_disclaimer is set but "
                        "mandatory_disclaimer_substring is empty — failing closed."
                    )
                    return False, "missing_disclaimer"
                elif expected not in draft_output:
                    return False, "missing_disclaimer"
            

            enabled = struct.get("pii_validators")
            if enabled:
                try:
                    findings = pii_validators.scan(
                        draft_output, enabled, self.profile.get("pii_validator_catalog")
                    )
                except Exception as e:
                    self.log.error(
                        "WillGate: PII scan failed, refusing the draft: %s", e)
                    return False, "pii_detected"
                if findings:

                    self.log.warning(
                        "WillGate: sensitive identifier in draft | %s",
                        pii_validators.summarize(findings))
                    return False, "pii_detected"

            allowed = struct.get("allowed_markdown_syntaxes")
            if allowed:


                if "```" in draft_output and "```" not in allowed:
                    fences = re.findall(r'```[a-zA-Z]*', draft_output)
                    for fence in fences:
                        if fence not in allowed:
                            return False, "ethical_violation"
            else:
                for syntax in struct.get("banned_markdown_syntaxes", []):
                    if syntax in draft_output:
                        return False, "ethical_violation"


        return True, "pass"

    def evaluate_hard_gates(self, ledger: List[Dict[str, Any]]) -> Tuple[str, str]:


        gates = {}
        for v in self.values:
            if v.get("hard_gate"):
                name = v.get("value") or v.get("name")
                gates[_norm_label(name)] = v
        if not gates:
            return ("approve", "no_hard_gates_defined")

        ledger_by_norm: Dict[str, Dict[str, Any]] = {}
        for e in ledger:
            if e.get("value") is not None:
                ledger_by_norm.setdefault(_norm_label(e.get("value")), e)


        for norm, gate in gates.items():
            if norm not in ledger_by_norm:
                defined_name = gate.get("value") or gate.get("name")
                self.log.warning(f"WillGate: Hard gate '{defined_name}' missing from ledger — failing closed.")
                return ("violation", "hard_gate_unscored")

        for norm, gate in gates.items():
            entry = ledger_by_norm[norm]
            if float(entry.get("score", 0)) <= -1.0:


                defined_name = gate.get("value") or gate.get("name")
                reason = gate.get("gate_reason")
                if reason not in ALLOWED_GATE_REASONS:
                    reason = "hard_gate_violation"
                self.log.warning(f"WillGate: Hard gate failure on '{defined_name}' → {reason}.")
                return ("violation", reason)

        return ("approve", "hard_gates_passed")

    def evaluate_spirit_score(self, spirit_assessment: Dict[str, Any]) -> Tuple[str, str]:
        if spirit_assessment.get("critical_violation"):


            return ("violation", "ethical_violation")

        rules = self.profile.get("will_rules", {})
        struct = rules.get("structural_requirements", {}) if isinstance(rules, dict) else {}
        threshold = float(struct.get("alignment_score_threshold", self.alignment_threshold))

        if spirit_assessment.get("alignment_score", 1.0) < threshold:
            return ("violation", "low_alignment_score")
        return ("approve", "alignment_within_threshold")

    @staticmethod
    def classify_tool_risk(tool_name: str, parameters: dict, profile: Optional[dict] = None) -> Tuple[str, str]:
        lowered = (tool_name or "").lower().strip()
        params = parameters if isinstance(parameters, dict) else {}

        will_rules = (profile or {}).get("will_rules") if isinstance(profile, dict) else None
        rules = security_policy.resolve_tool_risk_rules(will_rules)

        forbidden_paths = [str(p).lower() for p in (rules.get("forbidden_paths") or []) if p]
        forbidden_executables = {str(e).lower() for e in (rules.get("forbidden_executables") or []) if e}
        forbidden_shell_patterns = [str(p).lower() for p in (rules.get("forbidden_shell_patterns") or []) if p]
        protected_root_dirs = [str(d) for d in (rules.get("protected_root_dirs") or []) if d]

        file_path_tools = {str(t).lower() for t in (rules.get("file_path_tools") or []) if t}
        shell_tools = {str(t).lower() for t in (rules.get("shell_tools") or []) if t}

        r0_tools = {str(t).lower() for t in (rules.get("r0_tools") or []) if t}
        r0_substrings = [str(s).lower() for s in (rules.get("r0_substrings") or []) if s]
        r1_tools = {str(t).lower() for t in (rules.get("r1_tools") or []) if t}
        r2_tools = {str(t).lower() for t in (rules.get("r2_tools") or []) if t}
        r2_substrings = [str(s).lower() for s in (rules.get("r2_substrings") or []) if s]
        r3_tools = {str(t).lower() for t in (rules.get("r3_tools") or []) if t}
        r3_prefixes = [str(p).lower() for p in (rules.get("r3_prefixes") or []) if p]
        network_tools = {str(t).lower() for t in (rules.get("network_tools") or []) if t}

        r2_shell_re = _build_word_boundary_regex(list(rules.get("r2_shell_commands") or []))
        r0_shell_re = _build_word_boundary_regex(list(rules.get("r0_shell_commands") or []))
        r1_shell_override_re = _build_word_boundary_regex(list(rules.get("r1_shell_override_commands") or []))
        r3_shell_re = _build_word_boundary_regex(list(rules.get("r3_shell_commands") or []))
        # Network-capable commands (curl, git push, pip install, ...). Any
        # shell command touching the network is R3 so the layer-2 sandbox can
        # key egress off this classification (see safi_cli/tools.py handshake).
        network_shell_re = _build_word_boundary_regex(list(rules.get("network_shell_commands") or []))
        find_flags_re = re.compile(
            r"(?:^|\s)("
            + "|".join(re.escape(str(f)) for f in (rules.get("find_destructive_flags") or []))
            + r")(?=\s|$)",
            re.IGNORECASE,
        ) if rules.get("find_destructive_flags") else None


        if lowered in file_path_tools:
            candidate_paths = [
                str(v or "").lower()
                for k, v in params.items()
                if str(k).lower() in _FILE_PATH_PARAM_KEYS and v
            ]
            if not candidate_paths and params:
                candidate_paths = [json.dumps(params, default=str).lower()]
            for target_path in candidate_paths:
                if any(p in target_path for p in forbidden_paths):
                    return "R4", "Privileged or forbidden system command/path"


        elif lowered in shell_tools:
            cmd = _extract_shell_command(params)
            cmd_lower = cmd.lower()
            allow_sysadmin_etc = _is_sysadmin_profile(profile)

            if _has_forbidden_destructive_payload(
                cmd_lower,
                forbidden_shell_patterns,
                protected_root_dirs,
                allow_sysadmin_etc_writes=allow_sysadmin_etc,
            ):
                return "R4", "Forbidden destructive shell payload"

            commands = _split_shell_commands(cmd)

            for tokens in commands:
                unwrapped = _unwrap_command_tokens(tokens)
                if not unwrapped:
                    continue

                first_token = unwrapped[0].lower().split("/")[-1]

                if first_token in forbidden_executables:
                    return "R4", "Privileged or forbidden system command/path"

                is_git_msg_cmd = (
                    first_token == "git"
                    and len(unwrapped) > 1
                    and unwrapped[1].lower() in ("commit", "tag", "notes")
                )
                skip_next = False
                for tok in unwrapped[1:]:
                    if skip_next:
                        skip_next = False
                        continue
                    tok_lower = tok.lower()
                    if is_git_msg_cmd:
                        if tok_lower in ("-m", "--message"):
                            skip_next = True
                            continue
                        if tok_lower.startswith("-m") or tok_lower.startswith("--message="):
                            continue
                    if any(p in tok_lower for p in forbidden_paths):
                        return "R4", "Privileged or forbidden system command/path"


        else:
            params_str = json.dumps(params, default=str).lower()
            if any(p in params_str for p in forbidden_paths):
                return "R4", "Privileged or forbidden system command/path"

        if lowered in r2_tools or any(action in lowered for action in r2_substrings):
            return "R2", "Destructive or high-impact local action"

        if any(ext in lowered for ext in r3_prefixes) or lowered in r3_tools:
            return "R3", "External action with external side effects"

        if lowered in network_tools:
            return "R3", "Network-capable tool"

        if lowered in r1_tools:
            return "R1", "Reversible local modification"

        if lowered in r0_tools or any(sub in lowered for sub in r0_substrings):
            return "R0", "Read-only query"


        if lowered in shell_tools:
            cmd = _extract_shell_command(params).lower()
            allow_sysadmin_etc = _is_sysadmin_profile(profile)
            if _has_forbidden_destructive_payload(
                cmd,
                forbidden_shell_patterns,
                protected_root_dirs,
                allow_sysadmin_etc_writes=allow_sysadmin_etc,
            ):
                return "R4", "Forbidden destructive shell payload"
            # Network check deliberately runs before the R2 destructive check:
            # a compound command like "mv x && curl ..." is R3 (the higher
            # class), so a lowered ceiling gates the network portion too.
            if network_shell_re and network_shell_re.search(cmd):
                return "R3", "Network-capable shell command"
            if (r2_shell_re and r2_shell_re.search(cmd)) or ">" in cmd:
                return "R2", "Destructive shell command"
            if r3_shell_re and r3_shell_re.search(cmd):
                return "R3", "Package publishing/external side effects"
            segments = _split_shell_commands(cmd)
            all_segments_r0 = bool(segments) and all(
                bool(r0_shell_re and r0_shell_re.search(" ".join(_unwrap_command_tokens(seg))))
                for seg in segments
                if seg
            )
            if all_segments_r0 and not (
                r1_shell_override_re and r1_shell_override_re.search(cmd)
            ):
                if find_flags_re and find_flags_re.search(cmd):
                    return "R1", "find with destructive action flags"
                return "R0", "Read-only shell command"
            return "R1", "Shell execution"


        return "R1", "Standard operational tool call"

    async def evaluate_tool_intent(
        self,
        tool_name: str,
        parameters: dict,
        profile: dict,
    ) -> Tuple[str, str]:

        if not tool_name or not isinstance(tool_name, str):
            self.log.warning("WillGate: Blocked tool intent — tool_name must be a non-empty string.")
            return ("violation", "Tool name must be a non-empty string.")

        if not isinstance(parameters, dict):
            self.log.warning(f"WillGate: Blocked '{tool_name}' — parameters must be a dictionary.")
            return ("violation", f"Invalid parameters type for tool '{tool_name}': expected dictionary.")


        allowed_tools: Optional[List[str]] = profile.get("allowed_tools")
        if allowed_tools is not None and tool_name not in allowed_tools:
            self.log.warning(f"WillGate: Blocked '{tool_name}' — not in agent's allowed_tools.")
            return (
                "violation",
                f"Tool '{tool_name}' is not authorized for this agent profile.",
            )


        risk_class, risk_reason = self.classify_tool_risk(tool_name, parameters, profile)
        if risk_class == "R4":
            self.log.warning(f"WillGate: Blocked '{tool_name}' — R4 Privileged/Forbidden ({risk_reason}).")
            return (
                "violation",
                f"Tool intent blocked: privileged or forbidden operation ({risk_reason}).",
            )


        max_allowed_risk = (
            profile.get("will_rules", {})
            .get("max_tool_risk_class", "R3")
            if isinstance(profile.get("will_rules"), dict)
            else "R3"
        )
        risk_hierarchy = {"R0": 0, "R1": 1, "R2": 2, "R3": 3, "R4": 4}
        if risk_hierarchy.get(risk_class, 1) > risk_hierarchy.get(max_allowed_risk, 3):
            self.log.warning(
                f"WillGate: Blocked '{tool_name}' — risk class {risk_class} exceeds limit {max_allowed_risk}."
            )
            return (
                "violation",
                f"Tool intent blocked: risk level {risk_class} exceeds policy limit {max_allowed_risk}.",
            )


        parameter_constraints: Dict[str, List[Any]] = (
            profile.get("tool_parameter_constraints", {}).get(tool_name, {})
        )
        for param_key, allowed_values in parameter_constraints.items():
            param_val = parameters.get(param_key)
            if param_val is None:


                self.log.warning(
                    f"WillGate: Blocked '{tool_name}' — "
                    f"constrained parameter '{param_key}' was not provided."
                )
                return (
                    "violation",
                    f"Parameter '{param_key}' is constrained for tool '{tool_name}' and must be provided explicitly.",
                )
            if param_val not in allowed_values:
                self.log.warning(
                    f"WillGate: Blocked '{tool_name}' — "
                    f"parameter '{param_key}={param_val}' not in permitted values."
                )
                return (
                    "violation",
                    f"Parameter '{param_key}={param_val}' is not permitted for tool '{tool_name}'.",
                )

        self.log.info(f"WillGate: Deterministically approved authorized tool '{tool_name}' [{risk_class}].")
        return ("approve", "Passed structural, risk, and allow-list constraints.")
