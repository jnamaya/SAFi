# SAFi v1.6.0 Release Notes

> **Tag:** `v1.6.0` · **Date:** 2026-12-07 · **Tier:** Official release (MINOR)
> **TCB Fingerprint:** `47f21fc978c58e3a5f38648fc17ea0c7b2569741813a0de32419f222c2a0aff0`

v1.6.0 is the release that brings the agentic side of SAFi to the
foreground: a new CLI, three built-in agents, a formal risk schema for
every tool action, and a live observability view of what agents are doing.

## What's new

### SAFi CLI

This release introduces the **SAFi CLI** — the agentic side of SAFi in a
terminal-first workflow. The CLI runs the same governed Core Loop as the
web product: every tool call passes the WillGate, is classified against
the R0–R4 risk schema, and is written to the governance record. Tool
picker cards and authorized tools show R0–R4 badges so you can see the
risk class of any action before it runs.

### Three built-in agents

SAFi now ships three built-in agents, ready out of the box:

- **dev** — software engineering: code, tests, builds, repositories.
- **ops** — systems and infrastructure: deployment, services, automation.
- **cyber** — security work: audit, pen-test-style analysis, hardening.

Each agent starts from a reviewed policy profile with an enforced risk
ceiling; every layer narrows what an agent can do, none widens it.

### R0–R4 risk schema

Agentic work is now governed by a formal risk schema:

| Class | Meaning |
|---|---|
| R0 | Read-only queries |
| R1 | Reversible local modifications |
| R2 | Destructive / high-impact local actions |
| R3 | External side effects (network, publish) |
| R4 | Privileged / forbidden — always hard-blocked |

Every tool call is classified before execution and enforced against the
profile's risk ceiling (default R3). R4 is profile-relative: privileged
profiles can lift specific prohibitions, and the audit trail records
which rule table produced each verdict. The classification is surfaced
in the UI — badges on tools, a "View R0–R4 Risk Classification" modal,
and risk counts throughout the policy screens.

### Policy refinements and the Observability tab

- **Observability tab**: live governance monitoring — end-to-end run
  latency, R1–R4 risk distribution, team adoption metrics, and a
  Recent Blocked Actions table (tool, target, risk class, policy
  reason). Risk counts are clickable and open the underlying policy
  details in themed modals.
- Runtime risk controls aligned across Policy cards, the Policy
  Wizard, and Observability; the per-step risk ceiling selector was
  removed in favor of an enforced ceiling.
- Governance records now decode correctly (decryption fix), so the
  audit trail is readable end to end.

### Local AI model support

SAFi now supports **local AI models** through the OpenAI-compatible
connector: point the connector at any OpenAI-compatible endpoint
(including locally served models) and run the full governed stack
without a hosted provider.

## Security hardening

- `SAFi_ENFORCE_INTERNAL_KEY`: empty/whitespace values are treated as
  unset, malformed values are rejected at boot, and a startup security
  banner reports enforcement state.
- Network-capable commands are formally classified R3; sandbox egress
  behavior is documented.
- TCB release parsing fixed to accept `version`/`released` fields from
  `releases.json`.

## Correctness fixes

- Tool-calling now uses the native OpenAI `assistant(tool_calls)` +
  `role=tool` message format, with guards against models imitating tool
  calls in prose.

## Upgrade notes

- **New TCB Fingerprint.** This is a MINOR release with Core Loop
  changes; expect a new fingerprint. After upgrading, re-run
  `python scripts/verify_integrity.py` and update
  `SAFI_EXPECTED_FINGERPRINT` in `.env` to the value published with
  this release.
- Profiles may set `max_tool_risk_class`; the default ceiling is R3.
- Local model users: configure the OpenAI-compatible connector's base
  URL and model name in settings.

## Registry

Per the release process, append the entry to the official release list
(`https://selfalignmentframework.com/tcb/releases.json`), sign with
`scripts/tcb_sign.py`, and publish `releases.json` +
`releases.json.minisig` together.