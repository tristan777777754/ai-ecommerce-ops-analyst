#!/usr/bin/env python3
"""Local web UI for the E-commerce Ops Analyst.

Run:
  OPENAI_API_KEY=... python3 webui/server.py

Optional:
  OPENAI_MODEL=gpt-5-mini PORT=8787 python3 webui/server.py
"""

from __future__ import annotations

import json
import hmac
import ipaddress
import os
import sys
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from agent_tools import (
    AgentToolError,
    approve_recommendation,
    create_followup_task,
    find_recommendation_id,
    get_action_audit_log,
    lark_config_status,
    list_recommendations,
    lookup_recommendation,
    n8n_webhook_configured,
    reject_recommendation,
    reset_demo_state,
    route_to_n8n,
    sync_to_lark,
)


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "webui" / "static"
DEFAULT_MODEL = "gpt-5-mini"
DEBUG_RESPONSE_FILE = ROOT / "outputs" / "webui_last_openai_response.json"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
DEFAULT_MAX_REQUEST_BYTES = 1_048_576
TRANSIENT_OPENAI_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504, 520, 522, 524}
RECOMMENDATION_SOURCE = "business_recommendations.csv"
STATE_SOURCE = "recommendation_state.json"
AUDIT_SOURCE = "action_audit_log.jsonl"
READ_ONLY_PLANNER_TOOLS = {
    "lookup_recommendation",
    "list_recommendations",
    "get_action_audit_log",
}


class RequestBodyTooLarge(ValueError):
    """Raised when an HTTP request exceeds the configured body limit."""


def api_auth_token() -> str:
    return os.getenv("OPS_API_TOKEN", "").strip()


def max_request_bytes() -> int:
    raw = os.getenv("MAX_REQUEST_BYTES", str(DEFAULT_MAX_REQUEST_BYTES)).strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_REQUEST_BYTES
    return max(1_024, min(value, 10_485_760))


def is_loopback_host(host: str) -> bool:
    normalized = host.strip().lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def validate_bind_config(host: str, token: str) -> None:
    if not is_loopback_host(host) and not token:
        raise RuntimeError("OPS_API_TOKEN is required when HOST is not a loopback address.")


def bearer_token_is_valid(header: str | None, expected: str) -> bool:
    if not expected:
        return True
    scheme, separator, supplied = (header or "").partition(" ")
    return bool(
        separator
        and scheme.lower() == "bearer"
        and supplied
        and hmac.compare_digest(supplied, expected)
    )


def local_request_is_allowed(host_header: str | None, origin_header: str | None) -> bool:
    if not host_header:
        return False
    request_host = urlparse(f"//{host_header}").hostname or ""
    if not is_loopback_host(request_host):
        return False
    if not origin_header:
        return True
    origin = urlparse(origin_header)
    return (
        origin.scheme in {"http", "https"}
        and is_loopback_host(origin.hostname or "")
        and origin.netloc.lower() == host_header.lower()
    )


CONTEXT_FILES = [
    "agent/ecommerce_ops_analyst_system_prompt.md",
    "docs/AI_AGENT_ARCHITECTURE.md",
    "outputs/business_recommendations/WEEKLY_OPS_BRIEF.md",
    "outputs/business_recommendations/BUSINESS_RECOMMENDATIONS.md",
    "outputs/business_recommendations/business_recommendations.csv",
    "outputs/AI_ANALYST_DEMO_QA.md",
    "ontology/actions.yml",
    "ontology/objects.yml",
    "ontology/links.yml",
    "wiki/ecommerce-ops-ontology/06-ai-analyst-behavior.md",
    "wiki/ecommerce-ops-ontology/07-evals-and-governance.md",
]


def read_text(path: str, limit: int | None = None) -> str:
    full_path = ROOT / path
    if not full_path.exists():
        return f"[missing: {path}]"
    text = full_path.read_text(encoding="utf-8", errors="replace")
    if limit and len(text) > limit:
        return text[:limit] + "\n[truncated]\n"
    return text


def load_context() -> str:
    parts = []
    for path in CONTEXT_FILES:
        parts.append(f"\n\n--- FILE: {path} ---\n{read_text(path)}")
    return "\n".join(parts)


PROJECT_CONTEXT = load_context()


def write_private_debug_response(data: dict[str, Any]) -> None:
    DEBUG_RESPONSE_FILE.parent.mkdir(parents=True, exist_ok=True)
    DEBUG_RESPONSE_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    DEBUG_RESPONSE_FILE.chmod(0o600)


def trace_payload(
    mode: str,
    tool_used: str = "none",
    *,
    state_change: str = "none",
    audit_event: str = "none",
    sources: list[str] | None = None,
    model: str | None = None,
    context: str | None = None,
) -> dict[str, Any]:
    trace: dict[str, Any] = {
        "mode": mode,
        "tool_used": tool_used,
    }
    if model:
        trace["model"] = model
    if context:
        trace["context"] = context
    if state_change:
        trace["state_change"] = state_change
    if audit_event:
        trace["audit_event"] = audit_event
    if sources:
        trace["sources"] = sources
    return trace


def local_trace(
    tool_used: str,
    *,
    state_change: str = "none",
    audit_event: str = "none",
    sources: list[str] | None = None,
) -> dict[str, Any]:
    return trace_payload(
        "Local Tool",
        tool_used,
        state_change=state_change,
        audit_event=audit_event,
        sources=sources or [RECOMMENDATION_SOURCE, STATE_SOURCE],
    )


def lark_sync_trace(result: dict[str, Any]) -> dict[str, Any]:
    trace = local_trace(
        "sync_to_lark",
        state_change=f"external sync status -> {result.get('external_sync_status', 'unknown')}",
        audit_event="written",
        sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
    )
    trace["external_sync_provider"] = "lark"
    trace["external_sync_status"] = result.get("external_sync_status", "unknown")
    trace["external_sync_mode"] = result.get("external_sync_mode", "unknown")
    if result.get("external_record_id") or result.get("lark_record_id"):
        trace["external_record_id"] = result.get("external_record_id") or result.get("lark_record_id")
    return trace


def n8n_routing_trace(result: dict[str, Any]) -> dict[str, Any]:
    trace = local_trace(
        "route_to_n8n",
        state_change=f"n8n routing status -> {result.get('n8n_routing_status', 'unknown')}",
        audit_event="written",
        sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
    )
    trace["n8n_routing_status"] = result.get("n8n_routing_status", "unknown")
    if result.get("n8n_response_status") is not None:
        trace["n8n_response_status"] = result.get("n8n_response_status")
    return trace


def llm_trace(model: str | None = None) -> dict[str, Any]:
    return trace_payload(
        "LLM Reasoning",
        "none",
        model=model or os.getenv("OPENAI_MODEL", DEFAULT_MODEL),
        context="ontology + recommendations + local agent state",
    )


def planner_trace(
    *,
    model: str | None = None,
    plan: list[str] | None = None,
    tools_executed: list[dict[str, str]] | None = None,
    human_approval_required: bool = False,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    executed = tools_executed or []
    tool_names = [item.get("name", "") for item in executed if item.get("name")]
    trace = trace_payload(
        "LLM Tool Planner",
        ", ".join(dict.fromkeys(tool_names)) if tool_names else "none",
        model=model or os.getenv("OPENAI_MODEL", DEFAULT_MODEL),
        context="ontology + recommendations + local agent state + planner tool outputs",
        sources=sources or [RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
    )
    trace["plan"] = plan or []
    trace["tools_executed"] = executed
    trace["mutation_executed"] = "no"
    trace["human_approval_required"] = "yes" if human_approval_required else "no"
    return trace


def proactive_planner_trace(
    *,
    plan: list[str],
    tools_executed: list[dict[str, str]],
    sources: list[str] | None = None,
) -> dict[str, Any]:
    tool_names = [item.get("name", "") for item in tools_executed if item.get("name")]
    trace = trace_payload(
        "Proactive Agent Planner",
        ", ".join(dict.fromkeys(tool_names)) if tool_names else "none",
        context="recommendation portfolio + local workflow state + audit history",
        sources=sources or [RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
    )
    trace["plan"] = plan
    trace["tools_executed"] = tools_executed
    trace["mutation_executed"] = "no"
    trace["human_approval_required"] = "yes"
    return trace


def agent_loop_trace(
    *,
    goal: str,
    plan: list[str],
    tools_executed: list[dict[str, str]],
    observations: list[str],
    revision: str,
) -> dict[str, Any]:
    tool_names = [item.get("name", "") for item in tools_executed if item.get("name")]
    trace = trace_payload(
        "Read-Only Multi-Step Agent Loop",
        ", ".join(dict.fromkeys(tool_names)) if tool_names else "none",
        context="goal + plan + read-only observations + revised recommendation",
        sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
    )
    trace["goal"] = goal
    trace["plan"] = plan
    trace["tools_executed"] = tools_executed
    trace["observations"] = observations
    trace["revision"] = revision
    trace["mutation_executed"] = "no"
    trace["human_approval_required"] = "yes"
    return trace


def is_llm_reasoning_question(lowered: str) -> bool:
    reasoning_terms = [
        "why",
        "risk",
        "risks",
        "strategic",
        "important",
        "approval note",
        "write an approval",
        "approving",
        "worth",
        "help me decide",
        "decide whether",
        "should i approve",
        "should i route",
        "should i sync",
        "route to n8n",
        "sync to n8n",
        "compare",
        "prioritize",
        "budget",
        "limited",
    ]
    return any(term in lowered for term in reasoning_terms)


def is_proactive_planning_prompt(lowered: str) -> bool:
    proactive_terms = [
        "review my recommendations",
        "what should i do next",
        "what should i do this week",
        "tell me what i should do next",
        "tell me what i should do",
        "prioritize my week",
        "prioritise my week",
        "build an action plan",
        "make an action plan",
        "recommended action plan",
        "which recommendations should i approve",
    ]
    return any(term in lowered for term in proactive_terms)


def is_agent_loop_prompt(lowered: str) -> bool:
    loop_terms = [
        "run an agent loop",
        "run agent loop",
        "multi-step agent",
        "multi step agent",
        "deep agent review",
        "deep review",
        "agent loop",
        "next best action loop",
    ]
    return any(term in lowered for term in loop_terms)


def compact_record(record: dict[str, Any]) -> dict[str, Any]:
    keys = [
        "rank",
        "recommendation_id",
        "action_type",
        "target_type",
        "target_id",
        "priority",
        "status",
        "reason",
        "evidence_summary",
        "source_view",
        "created_at",
        "orders",
        "revenue",
        "monetary_value",
        "recency_days",
        "low_review_rate",
        "late_delivery_rate",
        "avg_review_score",
        "seller_reliability_score",
        "revenue_share",
        "external_sync_provider",
        "external_sync_status",
        "external_sync_mode",
        "external_record_id",
        "last_sync_attempt_at",
        "last_synced_at",
        "last_sync_error",
        "n8n_routing_status",
        "last_n8n_route_attempt_at",
        "last_n8n_routed_at",
        "last_n8n_route_error",
        "n8n_response_status",
        "tasks",
    ]
    compact: dict[str, Any] = {}
    for key in keys:
        value = record.get(key)
        if value is None or value == "":
            continue
        compact[key] = value
    return compact


def recommendation_line(record: dict[str, Any]) -> str:
    rec_id = record.get("recommendation_id")
    action = record.get("action_type")
    target = f"{record.get('target_type')}:{record.get('target_id')}"
    priority = record.get("priority")
    status = record.get("status")
    evidence = record.get("evidence_summary") or "Evidence is available in the recommendation record."
    return f"- {rec_id} [{priority}, {status}] {action} for {target}. Evidence: {evidence}"


def recommendations_answer(title: str, records: list[dict[str, Any]]) -> str:
    if not records:
        return f"Bottom line: I did not find matching recommendations.\n\nRecommended next step:\n- Rebuild the recommendation layer or adjust the filter."
    lines = [f"Bottom line: {title}", "", "Why it matters:"]
    lines.extend(recommendation_line(record) for record in records[:5])
    lines.extend(
        [
            "",
            "Recommended next step:",
            "- Approve a specific recommendation ID, reject it, or create a follow-up task. Status changes are local demo workflow state only; no real-world action is executed.",
        ]
    )
    return "\n".join(lines)


def numeric_value(record: dict[str, Any], field: str) -> float:
    value = record.get(field)
    if value in (None, ""):
        return 0.0
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return 0.0


def priority_weight(record: dict[str, Any]) -> int:
    priority = str(record.get("priority") or "").lower()
    if priority == "high":
        return 0
    if priority == "medium":
        return 1
    if priority == "low":
        return 2
    return 3


def rank_value(record: dict[str, Any]) -> int:
    rank = numeric_value(record, "rank")
    return int(rank) if rank else 9999


def proactive_theme(record: dict[str, Any]) -> str:
    action_type = str(record.get("action_type") or "")
    target_type = str(record.get("target_type") or "")
    status = str(record.get("status") or "proposed")
    if status == "approved" and record.get("external_sync_status") not in {"dry_run_synced", "synced"}:
        return "approved_unsynced"
    if status == "approved" and record.get("n8n_routing_status") != "routed":
        return "approved_unrouted"
    if action_type == "CreateCustomerWinbackCampaign":
        return "customer_winback"
    if action_type == "SendReactivationOffer":
        return "customer_reactivation"
    if action_type in {"DeprioritizeRiskySeller", "InvestigateSeller"} or target_type == "Seller":
        return "seller_risk"
    if action_type == "InvestigateLowReviewProductCategory":
        return "review_risk"
    if action_type == "MonitorDeliveryRisk":
        return "delivery_risk"
    if action_type == "PromoteHighRevenueCategory":
        return "category_growth"
    return "other"


def proactive_sort_key(record: dict[str, Any]) -> tuple[int, int, int, float]:
    theme_order = {
        "approved_unsynced": 0,
        "approved_unrouted": 1,
        "customer_winback": 2,
        "seller_risk": 3,
        "review_risk": 4,
        "delivery_risk": 5,
        "category_growth": 6,
        "customer_reactivation": 7,
        "other": 8,
    }
    value = max(
        numeric_value(record, "revenue"),
        numeric_value(record, "monetary_value"),
        numeric_value(record, "orders"),
    )
    return (
        theme_order.get(proactive_theme(record), 9),
        priority_weight(record),
        rank_value(record),
        -value,
    )


def select_proactive_records(records: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen_themes: set[str] = set()
    allowed_duplicate_themes = {"approved_unsynced", "approved_unrouted"}
    actionable_statuses = {"proposed", "approved"}
    for record in sorted(records, key=proactive_sort_key):
        if str(record.get("status") or "proposed") not in actionable_statuses:
            continue
        theme = proactive_theme(record)
        if theme in seen_themes and theme not in allowed_duplicate_themes:
            continue
        selected.append(record)
        seen_themes.add(theme)
        if len(selected) >= limit:
            break
    return selected


def action_plan_item(record: dict[str, Any], audit_events: list[dict[str, Any]]) -> dict[str, Any]:
    rec_id = str(record.get("recommendation_id") or "")
    action_type = str(record.get("action_type") or "")
    status = str(record.get("status") or "proposed")
    audit_count = len(
        [
            event
            for event in audit_events
            if str(event.get("recommendation_id") or "").upper() == rec_id.upper()
        ]
    )

    suggested_action = "inspect_more"
    risk_or_blocker = "Needs operator review before changing workflow state."
    requires_confirmation = True

    if status == "approved" and record.get("external_sync_status") not in {"dry_run_synced", "synced"}:
        suggested_action = "sync_to_lark"
        risk_or_blocker = "Approved locally but not yet recorded through the Lark adapter."
    elif status == "approved" and record.get("n8n_routing_status") != "routed":
        if n8n_webhook_configured():
            suggested_action = "route_to_n8n"
            risk_or_blocker = "Webhook routing is optional and still requires an explicit operator command."
        else:
            suggested_action = "hold"
            risk_or_blocker = "N8N_WEBHOOK_URL is not configured, so n8n routing is unavailable."
            requires_confirmation = False
    elif action_type in {"CreateCustomerWinbackCampaign", "PromoteHighRevenueCategory"}:
        suggested_action = "approve"
        risk_or_blocker = "Confirm budget, timing, and owner before approving the workflow change."
    elif action_type in {
        "SendReactivationOffer",
        "DeprioritizeRiskySeller",
        "InvestigateSeller",
        "InvestigateLowReviewProductCategory",
        "MonitorDeliveryRisk",
    }:
        suggested_action = "create_followup_task"
        risk_or_blocker = "Needs operational validation before approval or external routing."

    if audit_count:
        risk_or_blocker = f"{risk_or_blocker} Audit history has {audit_count} prior event(s)."

    return {
        "recommendation_id": rec_id,
        "suggested_action": suggested_action,
        "priority": record.get("priority") or "Medium",
        "reason": record.get("reason") or "Recommendation has enough evidence to review this week.",
        "risk_or_blocker": risk_or_blocker,
        "evidence_summary": record.get("evidence_summary") or "Evidence is available in the source record.",
        "requires_human_confirmation": requires_confirmation,
    }


def suggested_action_label(action: str, rec_id: str) -> str:
    labels = {
        "approve": f"Approve {rec_id}",
        "reject": f"Reject {rec_id}",
        "create_followup_task": f"Create a follow-up task for {rec_id}",
        "sync_to_lark": f"Sync {rec_id} to Lark",
        "route_to_n8n": f"Route {rec_id} to n8n",
        "hold": f"Hold {rec_id}",
        "inspect_more": f"Inspect {rec_id} more closely",
    }
    return labels.get(action, f"Review {rec_id}")


def humanize_reason(reason: str) -> str:
    replacements = {
        "Customer segment has enough dormant or at-risk value to justify a winback campaign proposal.": (
            "This customer group is large enough, and valuable enough, to justify a win-back campaign."
        ),
        "High historical value and long inactivity signal a winback opportunity.": (
            "This customer has strong past value but has been inactive for a long time."
        ),
        "Seller has meaningful order volume and elevated fulfillment or customer dissatisfaction risk.": (
            "This seller has enough order volume to matter, and the customer experience signals look weak."
        ),
        "Category has enough order volume and elevated low-review rate; investigate product, fulfillment, or expectation mismatch before growth actions.": (
            "This category has meaningful volume, but customer review signals are weak enough to investigate before pushing growth."
        ),
        "Customer geography has elevated delivery delay risk and should be monitored before changing promises or logistics rules.": (
            "This region has enough delivery risk to review before changing delivery promises or logistics rules."
        ),
        "Category is revenue-critical and review risk is below the investigation threshold, so it is a candidate for promotion or protection.": (
            "This category is important to revenue and does not currently show review risk above the investigation threshold."
        ),
    }
    return replacements.get(reason, reason)


def humanize_risk(risk: str) -> str:
    return (
        risk.replace("N8N_WEBHOOK_URL is not configured, so n8n routing is unavailable.", "n8n is not configured, so do not route this outward yet.")
        .replace("Approved locally but not yet recorded through the Lark adapter.", "It is already approved locally, but Lark has not been updated yet.")
        .replace("Webhook routing is optional and still requires an explicit operator command.", "n8n routing is optional and still needs your explicit command.")
        .replace("Confirm budget, timing, and owner before approving the workflow change.", "Confirm budget, timing, and owner before approving.")
        .replace("Needs operational validation before approval or external routing.", "Validate the operational details before approval or external routing.")
        .replace("Needs operator review before changing workflow state.", "Review this before changing workflow state.")
        .replace("Audit history has", "Audit log has")
        .replace("prior event(s).", "prior event(s).")
    )


def humanize_evidence(evidence: str) -> str:
    if not evidence:
        return "Evidence is available in the recommendation record."

    labels = {
        "customers": "customers",
        "revenue": "revenue",
        "revenue_share": "revenue share",
        "avg_recency_days": "average inactivity",
        "monetary_value": "past customer value",
        "recency_days": "days inactive",
        "orders": "orders",
        "late_delivery_rate": "late delivery rate",
        "low_review_rate": "low review rate",
        "seller_reliability_score": "seller reliability score",
        "avg_review_score": "average review score",
        "avg_delay_days": "average delivery timing",
        "rfm_segment": "customer segment",
        "cumulative_share": "cumulative revenue share",
    }
    pieces: list[str] = []
    for raw_piece in evidence.split(";"):
        piece = raw_piece.strip()
        if not piece:
            continue
        if "=" not in piece:
            pieces.append(piece)
            continue
        key, value = [part.strip() for part in piece.split("=", 1)]
        label = labels.get(key, key.replace("_", " "))
        if key in {"avg_recency_days", "recency_days"}:
            value = f"{value} days"
        pieces.append(f"{label}: {value}")
    return "; ".join(pieces)


def proactive_action_plan_answer(action_plan: list[dict[str, Any]]) -> str:
    if not action_plan:
        return (
            "Bottom line: I reviewed the recommendation queue and did not find a clear action for this week.\n\n"
            "Action plan:\n"
            "1. Hold\n"
            "   Why: there are no proposed or approved recommendations ready for this workflow.\n\n"
            "I did not change anything. Tell me which recommendation you want to inspect next."
        )

    lines = [
        "Bottom line: I would focus this week on the items below. I have not changed anything yet.",
        "",
        "Action plan:",
    ]
    for index, item in enumerate(action_plan, start=1):
        rec_id = item["recommendation_id"]
        command = suggested_action_label(item["suggested_action"], rec_id)
        confirmation = "Needs your confirmation." if item["requires_human_confirmation"] else "No action needed right now."
        lines.extend(
            [
                f"{index}. {command}",
                f"   Why: {humanize_reason(str(item['reason']))}",
                f"   Evidence: {humanize_evidence(str(item['evidence_summary']))}",
                f"   Watch out: {humanize_risk(str(item['risk_or_blocker']))}",
                f"   {confirmation}",
            ]
        )
    lines.extend(
        [
            "",
            "To execute one, type the exact command, for example:",
            "`Approve REC-0001` or `Create a task for REC-0033`.",
        ]
    )
    return "\n".join(lines)


def proactive_planner_response(question: str) -> dict[str, Any]:
    del question
    plan = [
        "list_recommendations limit=200",
        "get_action_audit_log recent events limit=25",
        "lookup_recommendation for selected action-plan candidates",
        "rank recommendations by business value, readiness, risk, and workflow state",
    ]
    tools_executed: list[dict[str, str]] = []
    records = execute_read_only_planner_tool(
        "list_recommendations",
        {
            "status": "",
            "action_type": "",
            "target_type": "",
            "priority": "",
            "target_id": "",
            "limit": 200,
        },
    )
    tools_executed.append({"name": "list_recommendations", "status": "success"})
    audit_events = execute_read_only_planner_tool(
        "get_action_audit_log",
        {"recommendation_id": "", "limit": 25},
    )
    tools_executed.append({"name": "get_action_audit_log", "status": "success"})

    selected_records = select_proactive_records(records)
    looked_up_records: list[dict[str, Any]] = []
    for record in selected_records:
        looked_up_records.append(
            execute_read_only_planner_tool(
                "lookup_recommendation",
                {"recommendation_id": record.get("recommendation_id")},
            )
        )
        tools_executed.append({"name": "lookup_recommendation", "status": "success"})

    action_plan = [action_plan_item(record, audit_events) for record in looked_up_records]
    return {
        "ok": True,
        "answer": proactive_action_plan_answer(action_plan),
        "action_plan": action_plan,
        "tool_calls": ["list_recommendations", "get_action_audit_log", "lookup_recommendation"],
        "trace": proactive_planner_trace(plan=plan, tools_executed=tools_executed),
    }


def multi_step_agent_loop_response(question: str) -> dict[str, Any]:
    goal = question.strip() or "Decide the next best e-commerce operations action."
    plan = [
        "Clarify the operating goal from the user prompt",
        "list_recommendations limit=200",
        "get_action_audit_log recent events limit=25",
        "lookup_recommendation for the strongest candidates",
        "observe workflow state, evidence, and blockers",
        "revise the recommendation without mutating state",
    ]
    tools_executed: list[dict[str, str]] = []
    records = execute_read_only_planner_tool(
        "list_recommendations",
        {
            "status": "",
            "action_type": "",
            "target_type": "",
            "priority": "",
            "target_id": "",
            "limit": 200,
        },
    )
    tools_executed.append({"name": "list_recommendations", "status": "success"})
    audit_events = execute_read_only_planner_tool(
        "get_action_audit_log",
        {"recommendation_id": "", "limit": 25},
    )
    tools_executed.append({"name": "get_action_audit_log", "status": "success"})

    candidates = select_proactive_records(records, limit=3)
    looked_up_records = []
    for record in candidates:
        looked_up_records.append(
            execute_read_only_planner_tool(
                "lookup_recommendation",
                {"recommendation_id": record.get("recommendation_id")},
            )
        )
        tools_executed.append({"name": "lookup_recommendation", "status": "success"})

    action_plan = [action_plan_item(record, audit_events) for record in looked_up_records]
    observations = []
    for item in action_plan:
        observations.append(
            f"{item['recommendation_id']}: {item['priority']} priority, suggested {item['suggested_action']}. Evidence: {humanize_evidence(str(item['evidence_summary']))}"
        )
    if audit_events:
        observations.append(f"Recent audit history has {len(audit_events)} event(s), so prior workflow state should be considered.")
    else:
        observations.append("No recent audit events were found, so this is a clean review queue.")

    if action_plan:
        first = action_plan[0]
        revision = (
            f"Focus on {first['recommendation_id']} first, but require an explicit operator command before "
            f"{first['suggested_action']} changes workflow state."
        )
    else:
        revision = "No actionable recommendation was found; hold state and inspect the source recommendation layer."

    lines = [
        "Bottom line: I ran a read-only multi-step agent loop and did not change workflow state.",
        "",
        f"Goal: {goal}",
        "",
        "Plan:",
    ]
    lines.extend(f"- {step}" for step in plan)
    lines.extend(["", "Observations:"])
    lines.extend(f"- {observation}" for observation in observations)
    lines.extend(
        [
            "",
            "Revised recommendation:",
            f"- {revision}",
            "",
            "Recommended next step:",
            "- Type the exact approval, task, sync, or route command only after you want to execute a workflow change.",
        ]
    )
    return {
        "ok": True,
        "answer": "\n".join(lines),
        "action_plan": action_plan,
        "tool_calls": ["list_recommendations", "get_action_audit_log", "lookup_recommendation"],
        "trace": agent_loop_trace(
            goal=goal,
            plan=plan,
            tools_executed=tools_executed,
            observations=observations,
            revision=revision,
        ),
    }


def local_state_snapshot() -> str:
    records = list_recommendations({"limit": 12})
    audit = get_action_audit_log(limit=10)
    return json.dumps(
        {
            "top_recommendations": [compact_record(record) for record in records],
            "recent_audit_events": audit,
        },
        ensure_ascii=False,
        indent=2,
    )


def planner_tool_schemas() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "name": "lookup_recommendation",
            "description": "Read one BusinessRecommendation record, including local workflow status and linked tasks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "recommendation_id": {
                        "type": "string",
                        "description": "Recommendation ID in REC-0001 format.",
                    }
                },
                "required": ["recommendation_id"],
                "additionalProperties": False,
            },
            "strict": True,
        },
        {
            "type": "function",
            "name": "list_recommendations",
            "description": "Read matching BusinessRecommendation records. Use empty strings for filters that should not apply.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "description": "Workflow status filter, or empty string."},
                    "action_type": {"type": "string", "description": "Action type filter, or empty string."},
                    "target_type": {"type": "string", "description": "Target type filter, or empty string."},
                    "priority": {"type": "string", "description": "Priority filter, or empty string."},
                    "target_id": {"type": "string", "description": "Target ID filter, or empty string."},
                    "limit": {"type": "integer", "description": "Maximum records to return, usually 3 to 10."},
                },
                "required": ["status", "action_type", "target_type", "priority", "target_id", "limit"],
                "additionalProperties": False,
            },
            "strict": True,
        },
        {
            "type": "function",
            "name": "get_action_audit_log",
            "description": "Read local workflow audit events. Use an empty recommendation_id for recent events across all recommendations.",
            "parameters": {
                "type": "object",
                "properties": {
                    "recommendation_id": {
                        "type": "string",
                        "description": "Recommendation ID in REC-0001 format, or empty string for all recent events.",
                    },
                    "limit": {"type": "integer", "description": "Maximum audit events to return, usually 5 to 10."},
                },
                "required": ["recommendation_id", "limit"],
                "additionalProperties": False,
            },
            "strict": True,
        },
    ]


def clean_planner_filters(args: dict[str, Any]) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    for field in ["status", "action_type", "target_type", "priority", "target_id"]:
        value = args.get(field)
        if value:
            filters[field] = value
    filters["limit"] = args.get("limit") or 5
    return filters


def execute_read_only_planner_tool(name: str, args: dict[str, Any]) -> Any:
    if name not in READ_ONLY_PLANNER_TOOLS:
        raise AgentToolError(f"Planner tool is not allowed: {name}")
    if name == "lookup_recommendation":
        return compact_record(lookup_recommendation(str(args.get("recommendation_id", ""))))
    if name == "list_recommendations":
        return [compact_record(record) for record in list_recommendations(clean_planner_filters(args))]
    if name == "get_action_audit_log":
        rec_id = str(args.get("recommendation_id") or "").strip() or None
        return get_action_audit_log(rec_id, int(args.get("limit") or 10))
    raise AgentToolError(f"Planner tool is not implemented: {name}")


def extract_function_calls(response: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in response.get("output", []) or []
        if isinstance(item, dict) and item.get("type") == "function_call"
    ]


def openai_responses_request(payload: dict[str, Any], timeout: int = 90) -> dict[str, Any]:
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {os.getenv('OPENAI_API_KEY')}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def planner_answer_from_tool_results(question: str, tool_results: list[dict[str, Any]]) -> str:
    rec_result = next((item for item in tool_results if item["name"] == "lookup_recommendation"), None)
    audit_result = next((item for item in tool_results if item["name"] == "get_action_audit_log"), None)
    list_result = next((item for item in tool_results if item["name"] == "list_recommendations"), None)

    if rec_result:
        record = rec_result["result"]
        rec_id = record.get("recommendation_id")
        status = record.get("status", "proposed")
        audit_events = audit_result["result"] if audit_result else []
        approval_required = "approval" in question.lower() or "approve" in question.lower()
        lines = [
            f"Bottom line: {rec_id} is worth considering, but no workflow action has been executed.",
            "",
            "Why it matters:",
            recommendation_line(record),
        ]
        if audit_events:
            lines.append(f"- Local audit history has {len(audit_events)} event(s) for this recommendation.")
        else:
            lines.append("- Local audit history has no prior events for this recommendation.")
        lines.extend(
            [
                f"- Current local workflow status is {status}.",
                "",
                "Recommended next step:",
            ]
        )
        if approval_required and status == "proposed":
            lines.append(f"- Suggested action: approve {rec_id}. Human confirmation is required; say `Approve {rec_id}` to execute it.")
        elif status == "approved":
            lines.append(f"- Create a follow-up task for {rec_id} or inspect the audit log before routing it onward.")
        else:
            lines.append(f"- Review {rec_id} and use an explicit approve, reject, or task command if you want to change local state.")
        return "\n".join(lines)

    records = list_result["result"] if list_result else []
    return recommendations_answer("I used the planner to inspect the current recommendation queue without changing state.", records)


def local_planner_response(question: str, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    del history
    rec_id = find_recommendation_id(question)
    tool_results: list[dict[str, Any]] = []
    plan: list[str]
    if rec_id:
        plan = [
            f"lookup_recommendation {rec_id}",
            f"get_action_audit_log {rec_id}",
            "reason over evidence, current status, and audit history",
        ]
        for name, args in [
            ("lookup_recommendation", {"recommendation_id": rec_id}),
            ("get_action_audit_log", {"recommendation_id": rec_id, "limit": 10}),
        ]:
            tool_results.append({"name": name, "result": execute_read_only_planner_tool(name, args)})
    else:
        plan = [
            "list_recommendations status=proposed limit=5",
            "reason over highest-priority proposed actions",
        ]
        tool_results.append(
            {
                "name": "list_recommendations",
                "result": execute_read_only_planner_tool(
                    "list_recommendations",
                    {
                        "status": "proposed",
                        "action_type": "",
                        "target_type": "",
                        "priority": "",
                        "target_id": "",
                        "limit": 5,
                    },
                ),
            }
        )
    tools_executed = [{"name": item["name"], "status": "success"} for item in tool_results]
    return {
        "ok": True,
        "answer": planner_answer_from_tool_results(question, tool_results),
        "tool_calls": [item["name"] for item in tool_results],
        "trace": planner_trace(
            plan=plan,
            tools_executed=tools_executed,
            human_approval_required=bool(rec_id and any(term in question.lower() for term in ["approve", "approval", "worth"])),
        ),
    }


def tool_response(question: str) -> dict[str, Any] | None:
    lowered = question.lower()
    rec_id = find_recommendation_id(question)
    actor = "operator"

    if "can you execute" in lowered or "execute these actions" in lowered:
        return {
            "ok": True,
            "answer": (
                "Bottom line: I can operate the recommendation workflow, but I cannot execute real business operations.\n\n"
                "Why it matters:\n"
                "- I can look up recommendations, approve or reject proposed actions, create local follow-up tasks, and write audit events.\n"
                "- I cannot send coupons, suspend sellers, change listings, alter delivery promises, or spend budget.\n\n"
                "Recommended next step:\n"
                "- Use `Approve REC-0001` or `Create a task for REC-0001` to exercise the local human-in-the-loop agent workflow."
            ),
            "tool_calls": ["explain_execution_boundary"],
            "trace": local_trace("explain_execution_boundary", sources=[STATE_SOURCE, AUDIT_SOURCE]),
        }

    question_prefixes = ("should", "could", "can", "would", "why", "what", "when", "how")
    explicit_n8n_route = rec_id and "n8n" in lowered and any(word in lowered for word in ["route", "sync", "send"])
    if explicit_n8n_route and not lowered.lstrip().startswith(question_prefixes):
        result = route_to_n8n(rec_id, actor=actor, comment=f"n8n routing requested from chat: {question}")
        record = result["recommendation"]
        return {
            "ok": True,
            "answer": (
                f"Bottom line: {rec_id} n8n routing status is {result['n8n_routing_status']}.\n\n"
                "Why it matters:\n"
                f"- Local approval status remains {record.get('status')}.\n"
                f"- The webhook returned HTTP {result['n8n_response_status']}.\n"
                f"- Audit event written at {result['audit_event']['timestamp']}.\n\n"
                "Recommended next step:\n"
                "- Use `Show audit log` to verify the local approval and n8n routing event trail."
            ),
            "tool_calls": ["route_to_n8n", "append_audit_event"],
            "trace": n8n_routing_trace(result),
            "recommendation": compact_record(record),
            "audit_event": result["audit_event"],
        }

    explicit_sync = rec_id and "sync" in lowered and ("lark" in lowered or "external" in lowered)
    if explicit_sync and not lowered.lstrip().startswith(question_prefixes):
        result = sync_to_lark(rec_id, actor=actor, comment=f"Lark sync requested from chat: {question}")
        record = result["recommendation"]
        dry_run_note = (
            " No real Lark write was performed."
            if result.get("external_sync_mode") == "dry_run"
            else " Live Lark adapter execution completed."
        )
        return {
            "ok": True,
            "answer": (
                f"Bottom line: {rec_id} external Lark sync status is {result['external_sync_status']}.\n\n"
                "Why it matters:\n"
                f"- Local approval status remains {record.get('status')}.\n"
                f"- Sync mode is {result['external_sync_mode']}.{dry_run_note}\n"
                f"- Audit event written at {result['audit_event']['timestamp']}.\n\n"
                "Recommended next step:\n"
                "- Use `Show audit log` to verify the local approval and external sync event trail."
            ),
            "tool_calls": ["sync_to_lark", "append_audit_event"],
            "trace": lark_sync_trace(result),
            "recommendation": compact_record(record),
            "audit_event": result["audit_event"],
        }

    if is_agent_loop_prompt(lowered):
        return multi_step_agent_loop_response(question)

    if is_proactive_planning_prompt(lowered):
        return proactive_planner_response(question)

    if is_llm_reasoning_question(lowered):
        return None

    if rec_id and any(word in lowered for word in ["approve", "approved", "批准", "同意"]):
        result = approve_recommendation(rec_id, actor=actor, comment=f"Approved from chat: {question}")
        record = result["recommendation"]
        return {
            "ok": True,
            "answer": (
                f"Bottom line: {rec_id} is now approved in local agent state.\n\n"
                f"Why it matters:\n{recommendation_line(record)}\n"
                f"- Audit event written at {result['audit_event']['timestamp']}.\n\n"
                "Recommended next step:\n"
                "- Create a follow-up task, sync the status to Lark, or route it to n8n if you want to exercise an optional operations adapter."
            ),
            "tool_calls": ["approve_recommendation", "append_audit_event"],
            "trace": local_trace(
                "approve_recommendation",
                state_change=f"{result['audit_event']['previous_status']} -> {result['audit_event']['new_status']}",
                audit_event="written",
                sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
            ),
            "recommendation": compact_record(record),
            "audit_event": result["audit_event"],
        }

    if rec_id and any(word in lowered for word in ["reject", "rejected", "拒絕"]):
        result = reject_recommendation(rec_id, actor=actor, comment=f"Rejected from chat: {question}")
        record = result["recommendation"]
        return {
            "ok": True,
            "answer": (
                f"Bottom line: {rec_id} is now rejected in local agent state.\n\n"
                f"Why it matters:\n{recommendation_line(record)}\n"
                f"- Audit event written at {result['audit_event']['timestamp']}.\n\n"
                "Recommended next step:\n"
                "- Review another proposed recommendation or inspect the audit log."
            ),
            "tool_calls": ["reject_recommendation", "append_audit_event"],
            "trace": local_trace(
                "reject_recommendation",
                state_change=f"{result['audit_event']['previous_status']} -> {result['audit_event']['new_status']}",
                audit_event="written",
                sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
            ),
            "recommendation": compact_record(record),
            "audit_event": result["audit_event"],
        }

    if rec_id and "task" in lowered:
        result = create_followup_task(
            rec_id,
            owner=actor,
            comment=f"Follow-up task requested from chat: {question}",
            actor=actor,
        )
        return {
            "ok": True,
            "answer": (
                f"Bottom line: Created {result['task']['task_id']} for {rec_id}.\n\n"
                "Why it matters:\n"
                f"- Owner: {result['task']['owner']}.\n"
                f"- Recommendation status remains {result['recommendation']['status']}.\n"
                f"- Audit event written at {result['audit_event']['timestamp']}.\n\n"
                "Recommended next step:\n"
                "- Use the audit log panel to verify the agent action history."
            ),
            "tool_calls": ["create_followup_task", "append_audit_event"],
            "trace": local_trace(
                "create_followup_task",
                state_change=f"{result['audit_event']['previous_status']} -> {result['audit_event']['new_status']}",
                audit_event="written",
                sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
            ),
            "task": result["task"],
            "audit_event": result["audit_event"],
        }

    if "audit" in lowered or "log" in lowered:
        events = get_action_audit_log(rec_id, limit=10)
        if not events:
            answer = "Bottom line: No audit events are recorded yet.\n\nRecommended next step:\n- Approve, reject, or create a task for a recommendation to generate an auditable event."
        else:
            lines = ["Bottom line: Here are the latest local agent audit events.", "", "Why it matters:"]
            for event in events:
                lines.append(
                    f"- {event.get('timestamp')} {event.get('action')} {event.get('recommendation_id')}: "
                    f"{event.get('previous_status')} -> {event.get('new_status')} by {event.get('actor')}"
                )
            lines.extend(["", "Recommended next step:", "- Use a recommendation ID to inspect or act on a specific item."])
            answer = "\n".join(lines)
        return {
            "ok": True,
            "answer": answer,
            "tool_calls": ["get_action_audit_log"],
            "trace": local_trace("get_action_audit_log", sources=[AUDIT_SOURCE]),
            "audit_log": events,
        }

    if rec_id:
        record = lookup_recommendation(rec_id)
        return {
            "ok": True,
            "answer": recommendations_answer(f"{rec_id} targets {record.get('target_type')}:{record.get('target_id')}.", [record]),
            "tool_calls": ["lookup_recommendation"],
            "trace": local_trace("lookup_recommendation"),
            "recommendation": compact_record(record),
        }

    matching_target = None
    for record in list_recommendations({"limit": 200}):
        target_id = str(record.get("target_id") or "").lower()
        if len(target_id) >= 12 and target_id in lowered:
            matching_target = record
            break
    if matching_target:
        return {
            "ok": True,
            "answer": recommendations_answer(
                f"I recommended this {matching_target.get('target_type')} because it matches an approved action rule.",
                [matching_target],
            ),
            "tool_calls": ["list_recommendations", "lookup_by_target_id"],
            "trace": local_trace("list_recommendations"),
            "recommendation": compact_record(matching_target),
        }

    if "seller" in lowered and any(word in lowered for word in ["which", "investigate", "triage", "first"]):
        records = list_recommendations({"target_type": "Seller", "status": "proposed", "limit": 5})
        return {
            "ok": True,
            "answer": recommendations_answer("Start with proposed seller-risk recommendations that have the strongest evidence.", records),
            "tool_calls": ["list_recommendations"],
            "trace": local_trace("list_recommendations"),
            "recommendations": [compact_record(record) for record in records],
        }

    if "customer" in lowered or "win back" in lowered or "winback" in lowered:
        records = [
            record
            for record in list_recommendations({"status": "proposed", "limit": 80})
            if record.get("action_type") in {"CreateCustomerWinbackCampaign", "SendReactivationOffer"}
        ][:5]
        return {
            "ok": True,
            "answer": recommendations_answer("Use the proposed winback recommendations as the first customer-retention workflow.", records),
            "tool_calls": ["list_recommendations"],
            "trace": local_trace("list_recommendations"),
            "recommendations": [compact_record(record) for record in records],
        }

    if "categor" in lowered or "promote" in lowered:
        records = [
            record
            for record in list_recommendations({"status": "proposed", "limit": 100})
            if record.get("action_type") in {"PromoteHighRevenueCategory", "InvestigateLowReviewProductCategory"}
        ][:5]
        return {
            "ok": True,
            "answer": recommendations_answer("Separate promotable categories from categories that need review-risk investigation.", records),
            "tool_calls": ["list_recommendations"],
            "trace": local_trace("list_recommendations"),
            "recommendations": [compact_record(record) for record in records],
        }

    if "what should" in lowered or "this week" in lowered or "recommendation" in lowered:
        records = list_recommendations({"status": "proposed", "limit": 5})
        return {
            "ok": True,
            "answer": recommendations_answer("Work the highest-priority proposed recommendations first.", records),
            "tool_calls": ["list_recommendations"],
            "trace": local_trace("list_recommendations"),
            "recommendations": [compact_record(record) for record in records],
        }

    return None


def load_env_file() -> None:
    for name in [".env.local", ".env", "webui/.env.local", "webui/.env"]:
        path = ROOT / name
        if not path.exists():
            continue
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def extract_output_text(response: dict[str, Any]) -> str:
    if isinstance(response.get("output_text"), str):
        return response["output_text"]

    chunks: list[str] = []
    for item in response.get("output", []) or []:
        if item.get("type") != "message":
            continue
        for content in item.get("content", []) or []:
            if content.get("type") in {"output_text", "text"} and isinstance(content.get("text"), str):
                chunks.append(content["text"])
    if chunks:
        return "\n".join(chunks).strip()

    # Be tolerant of minor API shape changes: recursively collect text fields
    # from message content only, while avoiding ids, metadata, and tool payloads.
    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("text"), str) and value.get("type") in {"output_text", "text", "message"}:
                chunks.append(value["text"])
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(response.get("output", []))
    return "\n".join(dict.fromkeys(chunk.strip() for chunk in chunks if chunk.strip()))


def response_debug_summary(response: dict[str, Any]) -> str:
    output = response.get("output", []) or []
    output_types = []
    for item in output:
        if not isinstance(item, dict):
            continue
        content_types = [
            content.get("type")
            for content in item.get("content", []) or []
            if isinstance(content, dict)
        ]
        output_types.append({"type": item.get("type"), "content_types": content_types})
    return (
        f"OpenAI returned no final text. status={response.get('status')}; "
        f"incomplete_details={response.get('incomplete_details')}; output={output_types}"
    )


def call_openai(question: str, history: list[dict[str, str]]) -> dict[str, Any]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return {
            "ok": False,
            "error": "OPENAI_API_KEY is not set. Start the server with OPENAI_API_KEY=your_key python3 webui/server.py",
            "trace": llm_trace(),
        }

    model = os.getenv("OPENAI_MODEL", DEFAULT_MODEL)
    history_text = "\n".join(
        f"{message.get('role', 'user').upper()}: {message.get('content', '')}"
        for message in history[-8:]
        if message.get("content")
    )

    instructions = f"""
You are running inside the local E-commerce Ops Analyst web UI.

Follow the analyst system prompt and ontology rules below. Answer as an operator-facing analyst, not as a generic assistant.

Critical behavior:
- Use BusinessRecommendation records as the action memory.
- Treat the LOCAL AGENT STATE as the current workflow truth for status, tasks, and audit events.
- Give direct recommendations with evidence.
- Keep every action status as proposed unless local agent state says otherwise.
- Do not claim real actions were executed.
- Use cautious causal language.
- If asked "what should I do", return the top operating actions, not a table explanation.
- Write for a business operator, not a data engineer.
- Avoid raw field names like low_review_rate, late_delivery_rate, target_id, source_view.
- Translate action types into plain English before showing formal names.
- Always start with "Bottom line:" and end with "Recommended next step:" when explaining a recommendation.
- Prefer 3 prioritized items unless the user asks for more.

PROJECT CONTEXT:
{PROJECT_CONTEXT}

LOCAL AGENT STATE SNAPSHOT:
{local_state_snapshot()}
""".strip()

    input_text = f"""
Conversation so far:
{history_text or "(none)"}

Current user question:
{question}
""".strip()

    payload = {
        "model": model,
        "instructions": instructions,
        "input": input_text,
        "max_output_tokens": 3000,
        "reasoning": {"effort": "minimal"},
        "text": {"verbosity": "medium"},
    }
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    last_error = ""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                data = json.loads(response.read().decode("utf-8"))
            answer = extract_output_text(data)
            if answer:
                return {"ok": True, "answer": answer, "model": model, "trace": llm_trace(model)}
            write_private_debug_response(data)
            return {
                "ok": False,
                "error": response_debug_summary(data),
                "debug_file": str(DEBUG_RESPONSE_FILE),
                "trace": llm_trace(model),
            }
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            last_error = f"OpenAI API error {exc.code}: {body}"
            if exc.code not in TRANSIENT_OPENAI_STATUS_CODES or attempt == 2:
                return {"ok": False, "error": last_error, "trace": llm_trace(model)}
            time.sleep(2**attempt)
        except Exception as exc:  # pragma: no cover - local demo diagnostics
            traceback.print_exc(file=sys.stderr)
            return {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "trace": llm_trace(model),
            }

    return {"ok": False, "error": last_error or "OpenAI API request failed.", "trace": llm_trace(model)}


def planner_instructions() -> str:
    return f"""
You are running inside the local E-commerce Ops Analyst web UI.

You are the LLM tool planner for a local-first AI operations agent.

Critical behavior:
- Use only the provided read-only tools to inspect BusinessRecommendation records, local workflow state, tasks, and audit events.
- Never claim to approve, reject, create a task, sync to Lark, send coupons, suspend sellers, change listings, alter delivery promises, or spend budget.
- Mutation tools are not available to you. If an action is appropriate, return it as a suggested action that requires explicit human confirmation.
- For recommendation-specific analysis, call lookup_recommendation and get_action_audit_log before answering.
- For queue-level prioritization, call list_recommendations before answering.
- Give direct recommendations with evidence.
- Use cautious causal language.
- Avoid raw field names like low_review_rate, late_delivery_rate, target_id, source_view.
- Always start with "Bottom line:" and end with "Recommended next step:".

PROJECT CONTEXT:
{PROJECT_CONTEXT}
""".strip()


def planner_input_text(question: str, history: list[dict[str, str]]) -> str:
    history_text = "\n".join(
        f"{message.get('role', 'user').upper()}: {message.get('content', '')}"
        for message in history[-8:]
        if message.get("content")
    )
    return f"""
Conversation so far:
{history_text or "(none)"}

Current user question:
{question}
""".strip()


def plan_step_from_call(name: str, args: dict[str, Any]) -> str:
    if name == "lookup_recommendation":
        return f"lookup_recommendation {args.get('recommendation_id', '')}".strip()
    if name == "get_action_audit_log":
        rec_id = args.get("recommendation_id") or "recent events"
        return f"get_action_audit_log {rec_id}".strip()
    if name == "list_recommendations":
        filters = clean_planner_filters(args)
        compact_filters = ", ".join(f"{key}={value}" for key, value in filters.items() if value)
        return f"list_recommendations {compact_filters}".strip()
    return name


def call_llm_tool_planner(question: str, history: list[dict[str, str]]) -> dict[str, Any]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return local_planner_response(question, history)

    model = os.getenv("OPENAI_MODEL", DEFAULT_MODEL)
    input_items: list[dict[str, Any]] = [{"role": "user", "content": planner_input_text(question, history)}]
    tools_executed: list[dict[str, str]] = []
    plan: list[str] = []
    last_error = ""

    for attempt in range(3):
        try:
            for _round in range(4):
                payload = {
                    "model": model,
                    "instructions": planner_instructions(),
                    "input": input_items,
                    "tools": planner_tool_schemas(),
                    "tool_choice": "auto",
                    "parallel_tool_calls": False,
                    "max_output_tokens": 3000,
                    "reasoning": {"effort": "minimal"},
                    "text": {"verbosity": "medium"},
                }
                response = openai_responses_request(payload)
                function_calls = extract_function_calls(response)
                if not function_calls:
                    answer = extract_output_text(response)
                    if answer:
                        return {
                            "ok": True,
                            "answer": answer,
                            "model": model,
                            "tool_calls": [item["name"] for item in tools_executed],
                            "trace": planner_trace(
                                model=model,
                                plan=plan or ["model answered without read-only tool calls"],
                                tools_executed=tools_executed,
                                human_approval_required=any(
                                    term in question.lower()
                                    for term in ["approve", "approval", "reject", "task", "sync", "worth"]
                                ),
                            ),
                        }
                    write_private_debug_response(response)
                    fallback = local_planner_response(question, history)
                    fallback["trace"]["model"] = model
                    fallback["trace"]["planner_fallback"] = response_debug_summary(response)
                    return fallback

                input_items.extend(response.get("output", []) or [])
                for call in function_calls:
                    name = str(call.get("name") or "")
                    call_id = str(call.get("call_id") or "")
                    try:
                        args = json.loads(call.get("arguments") or "{}")
                        if not isinstance(args, dict):
                            raise AgentToolError("Tool arguments must be a JSON object.")
                        plan.append(plan_step_from_call(name, args))
                        result = execute_read_only_planner_tool(name, args)
                        tools_executed.append({"name": name, "status": "success"})
                        output = {"ok": True, "result": result}
                    except Exception as exc:
                        tools_executed.append({"name": name or "unknown", "status": "error"})
                        output = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                    input_items.append(
                        {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": json.dumps(output, ensure_ascii=False),
                        }
                    )

            fallback = local_planner_response(question, history)
            fallback["trace"]["model"] = model
            fallback["trace"]["planner_fallback"] = "Planner exceeded the maximum read-only tool rounds."
            return fallback
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            last_error = f"OpenAI API error {exc.code}: {body}"
            if exc.code not in TRANSIENT_OPENAI_STATUS_CODES or attempt == 2:
                fallback = local_planner_response(question, history)
                fallback["trace"]["model"] = model
                fallback["trace"]["planner_fallback"] = last_error
                return fallback
            time.sleep(2**attempt)
        except Exception as exc:  # pragma: no cover - local demo diagnostics
            traceback.print_exc(file=sys.stderr)
            fallback = local_planner_response(question, history)
            fallback["trace"]["model"] = model
            fallback["trace"]["planner_fallback"] = f"{type(exc).__name__}: {exc}"
            return fallback

    fallback = local_planner_response(question, history)
    fallback["trace"]["model"] = model
    fallback["trace"]["planner_fallback"] = last_error or "OpenAI planner request failed."
    return fallback


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        super().end_headers()

    def require_api_access(self) -> bool:
        token = api_auth_token()
        if token and bearer_token_is_valid(self.headers.get("Authorization"), token):
            return True
        if not token and local_request_is_allowed(
            self.headers.get("Host"), self.headers.get("Origin")
        ):
            return True
        status = 401 if token else 403
        error = "Authentication required." if token else "Cross-origin or non-local request denied."
        self.send_response(status)
        if token:
            self.send_header("WWW-Authenticate", 'Bearer realm="ecommerce-ops-analyst"')
        body = json.dumps({"ok": False, "error": error}).encode("utf-8")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return False

    def read_json_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Invalid Content-Length header.") from exc
        if length <= 0:
            return {}
        if length > max_request_bytes():
            raise RequestBodyTooLarge(f"Request body exceeds {max_request_bytes()} bytes.")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            path = "/index.html"
        if path.startswith("/api/") and not self.require_api_access():
            return
        if path == "/api/status":
            records = list_recommendations({"limit": 200})
            synced = [
                record
                for record in records
                if record.get("external_sync_status") in {"dry_run_synced", "synced"}
            ]
            n8n_routed = [
                record
                for record in records
                if record.get("n8n_routing_status") == "routed"
            ]
            self.send_json(
                {
                    "ok": True,
                    "model": os.getenv("OPENAI_MODEL", DEFAULT_MODEL),
                    "has_api_key": bool(os.getenv("OPENAI_API_KEY")),
                    "recommendations": len(records),
                    "proposed": len([record for record in records if record.get("status") == "proposed"]),
                    "approved": len([record for record in records if record.get("status") == "approved"]),
                    "rejected": len([record for record in records if record.get("status") == "rejected"]),
                    "externally_synced": len(synced),
                    "n8n_routed": len(n8n_routed),
                    "n8n_webhook_configured": n8n_webhook_configured(),
                    "lark": {
                        key: value
                        for key, value in lark_config_status().items()
                        if key != "cli_path"
                    },
                }
            )
            return
        if path == "/api/recommendations":
            params = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
            records = list_recommendations(params)
            self.send_json({"ok": True, "recommendations": [compact_record(record) for record in records]})
            return
        if path.startswith("/api/recommendations/"):
            rec_id = unquote(path.rsplit("/", 1)[-1]).upper()
            try:
                record = lookup_recommendation(rec_id)
                self.send_json({"ok": True, "recommendation": compact_record(record)})
            except AgentToolError as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=404)
            return
        if path == "/api/audit-log":
            params = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
            rec_id = params.get("recommendation_id")
            limit = int(params.get("limit") or 50)
            self.send_json({"ok": True, "audit_log": get_action_audit_log(rec_id, limit)})
            return

        file_path = (STATIC / path.lstrip("/")).resolve()
        if not file_path.is_relative_to(STATIC.resolve()) or not file_path.is_file():
            self.send_error(404)
            return

        content_type = "text/plain"
        if file_path.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif file_path.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif file_path.suffix == ".js":
            content_type = "application/javascript; charset=utf-8"

        body = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/") and not self.require_api_access():
            return
        if path == "/api/demo-state/reset":
            result = reset_demo_state()
            self.send_json({"ok": True, "message": "Demo state reset.", **result})
            return

        if path.startswith("/api/recommendations/") and path.endswith("/action"):
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                self.send_error(404)
                return
            rec_id = unquote(parts[2]).upper()
            try:
                payload = self.read_json_body()
                action = str(payload.get("action", "")).strip().lower()
                actor = str(payload.get("actor") or "operator")
                comment = str(payload.get("comment") or "")
                if action == "approve":
                    result = approve_recommendation(rec_id, actor=actor, comment=comment)
                    trace = local_trace(
                        "approve_recommendation",
                        state_change=f"{result['audit_event']['previous_status']} -> {result['audit_event']['new_status']}",
                        audit_event="written",
                        sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
                    )
                elif action == "reject":
                    result = reject_recommendation(rec_id, actor=actor, comment=comment)
                    trace = local_trace(
                        "reject_recommendation",
                        state_change=f"{result['audit_event']['previous_status']} -> {result['audit_event']['new_status']}",
                        audit_event="written",
                        sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
                    )
                elif action == "create_task":
                    result = create_followup_task(
                        rec_id,
                        owner=str(payload.get("owner") or actor),
                        comment=comment,
                        actor=actor,
                    )
                    trace = local_trace(
                        "create_followup_task",
                        state_change=f"{result['audit_event']['previous_status']} -> {result['audit_event']['new_status']}",
                        audit_event="written",
                        sources=[RECOMMENDATION_SOURCE, STATE_SOURCE, AUDIT_SOURCE],
                    )
                elif action == "sync_to_lark":
                    result = sync_to_lark(rec_id, actor=actor, comment=comment)
                    trace = lark_sync_trace(result)
                elif action == "route_to_n8n":
                    result = route_to_n8n(rec_id, actor=actor, comment=comment)
                    trace = n8n_routing_trace(result)
                else:
                    self.send_json({"ok": False, "error": f"Unsupported action: {action}"}, status=400)
                    return
                self.send_json({"ok": True, **result, "trace": trace})
            except RequestBodyTooLarge as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=413)
            except AgentToolError as exc:
                self.send_json({"ok": False, "error": str(exc)}, status=400)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                self.send_json({"ok": False, "error": "Internal server error."}, status=500)
            return

        if path != "/api/chat":
            self.send_error(404)
            return
        try:
            payload = self.read_json_body()
            question = str(payload.get("message", "")).strip()
            history = payload.get("history", [])
            if not question:
                self.send_json({"ok": False, "error": "Message is required."}, status=400)
                return
            if not isinstance(history, list):
                history = []
            result = tool_response(question) or call_llm_tool_planner(question, history)
            self.send_json(result, status=200 if result.get("ok") else 500)
        except RequestBodyTooLarge as exc:
            self.send_json({"ok": False, "error": str(exc)}, status=413)
        except AgentToolError as exc:
            self.send_json({"ok": False, "error": str(exc)}, status=400)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            self.send_json({"ok": False, "error": "Internal server error."}, status=500)


def main() -> None:
    load_env_file()
    host = os.getenv("HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    try:
        port = int(os.getenv("PORT", str(DEFAULT_PORT)))
    except ValueError as exc:
        raise RuntimeError("PORT must be an integer.") from exc
    validate_bind_config(host, api_auth_token())
    lark_status = lark_config_status()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"E-commerce Ops Analyst UI: http://{host}:{port}")
    print(f"API authentication: {'enabled' if api_auth_token() else 'disabled (loopback only)'}")
    print(f"Model: {os.getenv('OPENAI_MODEL', DEFAULT_MODEL)}")
    if not os.getenv("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set; explicit local tools and deterministic planners still work.")
    if lark_status["mode"] == "live" and not lark_status["live_ready"]:
        print(f"Live Lark sync disabled; missing: {', '.join(lark_status['missing'])}")
    elif lark_status["mode"] == "dry_run":
        print("Lark sync mode: dry_run (no real Lark writes).")
    server.serve_forever()


if __name__ == "__main__":
    main()
