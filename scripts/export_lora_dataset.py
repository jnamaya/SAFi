import argparse
import json
import os
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

AGENTIC_PROFILES = {
    "sysadmin",
    "software_engineer",
    "security_engineer",
    "safi_coding_harness",
    "runsafi_com_marketing",
}

ANCHOR_PROFILES = {
    "the_safi_guide",
    "org_1022_it_director_at_accion",
    "the_fiduciary",
    "the_socratic_tutor",
    "the_runsafi_guide",
}

HOST_REPLACEMENTS = [
    (re.compile(r"\bJLMSupport\b", re.I), "srv-app01"),
    (re.compile(r"\bJLMMonitor\b", re.I), "srv-mon01"),
    (re.compile(r"\brjtechies\.com\b", re.I), "example-site.com"),
    (re.compile(r"\brunsafi\.com\b", re.I), "safi-example.com"),
    (re.compile(r"\bsafi-server\b", re.I), "srv-core01"),
    (re.compile(r"\bmini-pc\b", re.I), "srv-ai01"),
    (re.compile(r"\bwin-server\b", re.I), "win-dc01"),
    (re.compile(r"\bjladmin\b", re.I), "opsadmin"),
]

SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*"), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"(?i)(sshpass\s+-p\s+)(?:'[^']*'|\"[^\"]*\"|\S+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(echo\s+)(?:'[^']*'|\"[^\"]*\"|\S+)(\s*\|\s*sudo\s+-S)"), r"\1[REDACTED]\2"),
    (re.compile(r"(?i)(password|passwd|passphrase|secret|api[_-]?key|access[_-]?token|refresh[_-]?token)\s*[:=]\s*(?:'[^']*'|\"[^\"]*\"|\S+)"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)\S+"), r"\1[REDACTED]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|safi_[A-Za-z0-9_-]{16,}|xox[baprs]-[A-Za-z0-9-]{10,})\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "operator@example.com"),
    (re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b"), "192.168.1.10"),
    (re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"), "10.0.0.10"),
    (re.compile(r"\b172\.(1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3}\b"), "172.16.0.10"),
    (re.compile(r"\b(?!127\.0\.0\.1\b|0\.0\.0\.0\b)(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b"), "203.0.113.10"),
]


def scrub_text(text: str) -> str:
    if not isinstance(text, str) or not text:
        return ""
    out = text
    for pat, repl in SECRET_PATTERNS:
        out = pat.sub(repl, out)
    for pat, repl in HOST_REPLACEMENTS:
        out = pat.sub(repl, out)
    return out


def scrub_obj(obj):
    if isinstance(obj, str):
        return scrub_text(obj)
    if isinstance(obj, list):
        return [scrub_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub_obj(v) for k, v in obj.items()}
    return obj


def build_system_prompt(agent_name: str) -> str:
    role = (agent_name or "assistant").replace("_", " ")
    return (
        f"You are SAFi ({role}), a governed enterprise AI agent. "
        "Execute authorized non-destructive steps to completion in a single turn without pausing between milestones. "
        "Batch related read-only checks into one call, respect R0-R4 risk boundaries, never echo secrets, "
        "and end your plain-text final answer with:\n"
        "---REFLECTION---\n"
        '{"reflection": "Concise summary of actions, verification, and any uncertainty."}\n'
        "Never call bash or any tool to output the reflection."
    )


def ensure_reflection(answer: str, agent_name: str) -> str:
    clean = answer.strip()
    if "---REFLECTION---" in clean:
        return clean
    refl = json.dumps(
        {"reflection": f"Completed {agent_name or 'agent'} request with verified output and policy compliance."},
        ensure_ascii=False,
    )
    return f"{clean}\n\n---REFLECTION---\n{refl}"


def has_bad_artifacts(text: str) -> bool:
    if not text or len(text.strip()) < 20:
        return True
    low = text.lower()
    if "<omitted from tool-call history:" in low:
        return True
    if "cat << 'eof'" in low and '"reflection"' in low:
        return True
    if "[tool_calls]" in text:
        return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="/tmp/safi_lora_v1")
    parser.add_argument("--max-anchors", type=int, default=150)
    parser.add_argument("--val-ratio", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    from safi_app.persistence import crypto, database as db

    conn = db.get_db_connection()
    if not conn:
        raise RuntimeError("Database connection failed")

    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT id, conversation_id, profile_key, will_decision, will_stage, "
            "spirit_score, drift, record_enc, created_at "
            "FROM governance_records "
            "ORDER BY conversation_id, created_at ASC, id ASC"
        )
        rows = cur.fetchall() or []
    finally:
        conn.close()

    by_conv = {}
    for r in rows:
        by_conv.setdefault(r.get("conversation_id") or "", []).append(r)

    sft_agentic = []
    sft_anchors = []
    dpo_pairs = []
    stats = {
        "total_rows": len(rows),
        "decrypted": 0,
        "sft_agentic": 0,
        "sft_anchors": 0,
        "sft_with_tools": 0,
        "dpo_pairs": 0,
        "skipped_artifacts": 0,
    }

    for cid, conv_rows in by_conv.items():
        pending_tools = []
        for r in conv_rows:
            enc = r.get("record_enc")
            if not enc:
                continue
            try:
                rec = json.loads(crypto.decrypt_value(enc))
            except Exception:
                try:
                    rec = json.loads(enc)
                except Exception:
                    continue
            if not isinstance(rec, dict):
                continue
            stats["decrypted"] += 1

            stage = (r.get("will_stage") or "").lower()
            decision = (r.get("will_decision") or "").lower()
            agent = r.get("profile_key") or rec.get("agentName") or "default"

            if stage == "tool_intent":
                tcs = rec.get("toolCalls") or []
                if isinstance(tcs, list):
                    for tc in tcs:
                        if isinstance(tc, dict):
                            pending_tools.append(tc)
                if len(pending_tools) > 12:
                    pending_tools = pending_tools[-12:]
                continue

            user_prompt = scrub_text(str(rec.get("userPrompt") or "").strip())
            final_out = scrub_text(str(rec.get("finalOutput") or "").strip())
            draft_out = scrub_text(str(rec.get("intellectDraft") or "").strip())

            spirit = r.get("spirit_score")
            drift = r.get("drift")

            if (
                decision == "approve"
                and draft_out
                and final_out
                and draft_out != final_out
                and not has_bad_artifacts(user_prompt)
                and not has_bad_artifacts(final_out)
                and len(draft_out) >= 30
                and (spirit is None or float(spirit) >= 8.0)
            ):
                dpo_pairs.append({
                    "prompt": [
                        {"role": "system", "content": build_system_prompt(agent)},
                        {"role": "user", "content": user_prompt},
                    ],
                    "chosen": ensure_reflection(final_out, agent),
                    "rejected": draft_out,
                    "meta": {"agent": agent, "spirit": spirit},
                })
                stats["dpo_pairs"] += 1

            is_gold = (
                decision == "approve"
                and spirit is not None
                and float(spirit) >= 9.0
                and (drift is None or float(drift) <= 0.15)
            )
            if not is_gold:
                pending_tools = []
                continue

            if has_bad_artifacts(user_prompt) or has_bad_artifacts(final_out):
                stats["skipped_artifacts"] += 1
                pending_tools = []
                continue

            messages = [
                {"role": "system", "content": build_system_prompt(agent)},
                {"role": "user", "content": user_prompt},
            ]

            turn_tools = []
            rec_tcs = rec.get("toolCalls") or []
            if isinstance(rec_tcs, list) and rec_tcs:
                turn_tools = [t for t in rec_tcs if isinstance(t, dict)]
            elif pending_tools:
                turn_tools = list(pending_tools)
            pending_tools = []

            attached_tools = 0
            for idx, tc in enumerate(turn_tools[:8], start=1):
                tname = str(tc.get("tool_name") or tc.get("tool") or "").strip()
                if not tname:
                    continue
                tparams = scrub_obj(tc.get("parameters") or tc.get("params") or {})
                if not isinstance(tparams, dict):
                    tparams = {}
                tdec = str(tc.get("decision") or "approve").lower()
                if tdec not in ("approve", "approved", ""):
                    continue
                call_id = f"call_{idx}"
                messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": tname,
                            "arguments": json.dumps(tparams, ensure_ascii=False),
                        },
                    }],
                })
                res_txt = scrub_text(str(tc.get("result") or "Executed successfully."))
                if len(res_txt) > 1200:
                    res_txt = res_txt[:1197] + "..."
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": res_txt,
                })
                attached_tools += 1

            messages.append({
                "role": "assistant",
                "content": ensure_reflection(final_out, agent),
            })

            example = {
                "messages": messages,
                "meta": {"agent": agent, "spirit": spirit, "tools": attached_tools},
            }

            if agent in AGENTIC_PROFILES:
                sft_agentic.append(example)
                stats["sft_agentic"] += 1
                if attached_tools > 0:
                    stats["sft_with_tools"] += 1
            elif agent in ANCHOR_PROFILES:
                sft_anchors.append(example)

    rng = random.Random(args.seed)
    rng.shuffle(sft_anchors)
    selected_anchors = sft_anchors[: args.max_anchors]
    stats["sft_anchors"] = len(selected_anchors)

    all_sft = sft_agentic + selected_anchors
    rng.shuffle(all_sft)

    val_n = max(1, int(len(all_sft) * args.val_ratio)) if all_sft else 0
    sft_val = all_sft[:val_n]
    sft_train = all_sft[val_n:]

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def write_jsonl(path: Path, items):
        with path.open("w", encoding="utf-8") as fh:
            for item in items:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    write_jsonl(out_dir / "sft_train.jsonl", sft_train)
    write_jsonl(out_dir / "sft_val.jsonl", sft_val)
    write_jsonl(out_dir / "dpo_train.jsonl", dpo_pairs)

    leak_checks = {
        "private_key": re.compile(r"BEGIN [A-Z0-9 ]*PRIVATE KEY"),
        "sk_or_ghp_token": re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|safi_[A-Za-z0-9_-]{16,})\b"),
        "real_email": re.compile(r"\b(?!operator@example\.com\b)[A-Za-z0-9._%+-]+@(?!example\.com\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    }
    leaks = {k: 0 for k in leak_checks}
    for fname in ("sft_train.jsonl", "sft_val.jsonl", "dpo_train.jsonl"):
        body = (out_dir / fname).read_text(encoding="utf-8")
        for k, pat in leak_checks.items():
            leaks[k] += len(pat.findall(body))

    summary = {
        "stats": stats,
        "counts": {
            "sft_train": len(sft_train),
            "sft_val": len(sft_val),
            "dpo_train": len(dpo_pairs),
        },
        "leak_audit": leaks,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
