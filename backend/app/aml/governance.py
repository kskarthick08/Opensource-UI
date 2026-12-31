"""AML Governance — escalation rules, guardrails, access control.

Mirrors NTT_Data_Hackathon_27/backend/app/graph/subgraphs/aml/governance/.
"""
from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger("moa.aml.governance")

# ---------------------------------------------------------------------------
# Escalation rules
# ---------------------------------------------------------------------------

# Rule definitions: (rule_id, description, test_fn)
# test_fn(evidence, analytics, draft) -> bool (True = escalate)
_ESCALATION_RULES: list[tuple[str, str, Any]] = []


def _rule(rule_id: str, desc: str):
    def decorator(fn):
        _ESCALATION_RULES.append((rule_id, desc, fn))
        return fn
    return decorator


@_rule("ESC-001", "Structuring detected")
def _esc001(evidence: dict, analytics: dict, draft: dict) -> bool:
    structuring = (analytics.get("structuring_detection_v1") or {})
    return bool(structuring.get("is_flagged"))


@_rule("ESC-002", "High transaction velocity")
def _esc002(evidence: dict, analytics: dict, draft: dict) -> bool:
    velocity = (analytics.get("velocity_summary_v1") or {})
    daily = float(velocity.get("daily_avg_amount", 0) or 0)
    return daily > 5_00_000  # > 5 lakh INR daily average


@_rule("ESC-003", "Critical or multiple prior alerts")
def _esc003(evidence: dict, analytics: dict, draft: dict) -> bool:
    prior = evidence.get("prior_alert_outcomes") or []
    return len(prior) >= 3


@_rule("ESC-004", "Stale or missing customer profile")
def _esc004(evidence: dict, analytics: dict, draft: dict) -> bool:
    customer = evidence.get("customer") or {}
    return bool(customer.get("profile_stale"))


@_rule("ESC-005", "Draft validation failed")
def _esc005(evidence: dict, analytics: dict, draft: dict) -> bool:
    return bool(draft.get("validation_errors"))


def evaluate_escalation(evidence: dict, analytics: dict, draft: dict) -> list[str]:
    """
    Run all escalation rules and return the list of triggered rule IDs.
    An empty list means no escalation needed.
    """
    triggered = []
    for rule_id, _, fn in _ESCALATION_RULES:
        try:
            if fn(evidence, analytics, draft):
                triggered.append(rule_id)
        except Exception as exc:
            log.warning("escalation_rule_error rule=%s error=%s", rule_id, str(exc)[:100])
    return triggered


# ---------------------------------------------------------------------------
# Guardrails — evidence sanitization for LLM prompts
# ---------------------------------------------------------------------------

_PII_PATTERNS = [
    (re.compile(r'\b\d{10}\b'), "PHONE_REDACTED"),              # 10-digit phone numbers
    (re.compile(r'\b[A-Z]{5}\d{4}[A-Z]\b'), "PAN_REDACTED"),   # PAN card: ABCDE1234F
    (re.compile(r'\b\d{12}\b'), "AADHAAR_REDACTED"),            # Aadhaar: 12 digits
    (re.compile(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', re.IGNORECASE), "EMAIL_REDACTED"),
]

_SENSITIVE_KEYS = {
    "password", "password_hash", "secret", "token", "auth", "key",
    "credential", "ssn", "dob", "date_of_birth",
}


def _redact_string(text: str) -> str:
    for pattern, replacement in _PII_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _sanitize_dict(d: Any, depth: int = 0) -> Any:
    """Recursively sanitize a dict/list for LLM injection."""
    if depth > 6:
        return "[truncated]"
    if isinstance(d, dict):
        result = {}
        for k, v in d.items():
            if str(k).lower() in _SENSITIVE_KEYS:
                result[k] = "[REDACTED]"
            else:
                result[k] = _sanitize_dict(v, depth + 1)
        return result
    elif isinstance(d, list):
        return [_sanitize_dict(item, depth + 1) for item in d[:50]]  # cap list length
    elif isinstance(d, str):
        return _redact_string(d)
    return d


def sanitize_evidence_for_prompt(evidence: dict) -> dict:
    """
    Sanitize evidence dict before injecting into LLM prompts.
    - Removes sensitive keys (password, tokens, etc.)
    - Redacts common PII patterns (PAN, Aadhaar, phone, email)
    - Caps list lengths
    """
    return _sanitize_dict(evidence)


# ---------------------------------------------------------------------------
# Access control — role-based access for AML actions
# ---------------------------------------------------------------------------

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin":      {"investigate", "decision", "audit", "draft", "override"},
    "l2":         {"investigate", "decision", "audit", "draft", "override"},
    "l1":         {"investigate", "audit", "draft"},
    "analyst":    {"audit", "draft"},
    "viewer":     {"audit"},
    "user":       {"investigate"},   # general chat users can trigger investigation
}


def can_perform(role: str, action: str) -> bool:
    """Check if a role may perform an AML action."""
    allowed = ROLE_PERMISSIONS.get(role, set())
    return action in allowed


def assert_can_perform(role: str, action: str) -> None:
    """Raise PermissionError if the role cannot perform the action."""
    if not can_perform(role, action):
        raise PermissionError(f"Role '{role}' is not allowed to perform action '{action}'")
