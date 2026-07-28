from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
RECOMMENDATIONS_CSV = ROOT / "outputs" / "business_recommendations" / "business_recommendations.csv"
STATE_DIR = ROOT / "outputs" / "agent_state"
STATE_FILE = STATE_DIR / "recommendation_state.json"
AUDIT_LOG = STATE_DIR / "action_audit_log.jsonl"
LARK_CLI = Path(os.environ.get("LARK_CLI", "/Users/tristan/.npm-global/bin/lark-cli"))

FINAL_STATUSES = {"executed", "expired"}
SYNC_STATUSES = {"not_synced", "dry_run_synced", "synced", "failed"}
N8N_ROUTING_STATUSES = {"not_routed", "routed", "failed"}
RECOMMENDATION_ID_RE = re.compile(r"\bREC-\d{4}\b", re.IGNORECASE)


class AgentToolError(ValueError):
    """Raised when an agent tool cannot complete a requested operation."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def ensure_state_dir() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def load_source_recommendations() -> list[dict[str, Any]]:
    if not RECOMMENDATIONS_CSV.exists():
        raise AgentToolError(f"Missing recommendations CSV: {RECOMMENDATIONS_CSV}")
    with RECOMMENDATIONS_CSV.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def load_state() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {"recommendations": {}, "tasks": []}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AgentToolError(f"Invalid agent state JSON: {exc}") from exc
    data.setdefault("recommendations", {})
    data.setdefault("tasks", [])
    return data


def save_state(state: dict[str, Any]) -> None:
    ensure_state_dir()
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATE_FILE.chmod(0o600)


def append_audit_event(event: dict[str, Any]) -> dict[str, Any]:
    ensure_state_dir()
    enriched = {"timestamp": utc_now(), **event}
    with AUDIT_LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(enriched, ensure_ascii=False) + "\n")
    AUDIT_LOG.chmod(0o600)
    return enriched


def read_audit_log(recommendation_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    if not AUDIT_LOG.exists():
        return []
    rec_id = recommendation_id.upper() if recommendation_id else None
    events: list[dict[str, Any]] = []
    for line in AUDIT_LOG.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec_id and str(event.get("recommendation_id", "")).upper() != rec_id:
            continue
        events.append(event)
    return events[-limit:]


def _state_for(record_id: str, state: dict[str, Any]) -> dict[str, Any]:
    return state.setdefault("recommendations", {}).setdefault(record_id, {})


def merge_record(record: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    record_id = str(record.get("recommendation_id", "")).upper()
    local = state.get("recommendations", {}).get(record_id, {})
    merged = {**record, **local}
    merged["recommendation_id"] = record_id
    merged["status"] = local.get("status") or record.get("status") or "proposed"
    merged["external_sync_provider"] = local.get("external_sync_provider") or "lark"
    merged["external_sync_status"] = local.get("external_sync_status") or "not_synced"
    merged["n8n_routing_status"] = local.get("n8n_routing_status") or "not_routed"
    merged["tasks"] = [
        task for task in state.get("tasks", []) if task.get("recommendation_id") == record_id
    ]
    return merged


def all_recommendations() -> list[dict[str, Any]]:
    state = load_state()
    return [merge_record(record, state) for record in load_source_recommendations()]


def lookup_recommendation(recommendation_id: str) -> dict[str, Any]:
    rec_id = recommendation_id.upper()
    for record in all_recommendations():
        if record.get("recommendation_id") == rec_id:
            return record
    raise AgentToolError(f"Recommendation {rec_id} was not found.")


def list_recommendations(filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    filters = filters or {}
    records = all_recommendations()
    for field in ["status", "action_type", "target_type", "priority"]:
        value = filters.get(field)
        if value:
            records = [record for record in records if str(record.get(field, "")).lower() == str(value).lower()]
    target_id = filters.get("target_id")
    if target_id:
        records = [record for record in records if str(record.get("target_id", "")).lower() == str(target_id).lower()]
    limit = int(filters.get("limit") or 50)
    return records[: max(1, min(limit, 200))]


def _set_status(
    recommendation_id: str,
    status: str,
    action: str,
    actor: str = "operator",
    comment: str = "",
) -> dict[str, Any]:
    rec_id = recommendation_id.upper()
    record = lookup_recommendation(rec_id)
    previous_status = str(record.get("status") or "proposed")
    if previous_status in FINAL_STATUSES:
        raise AgentToolError(f"{rec_id} is {previous_status} and cannot be changed.")
    if status == "approved" and previous_status != "proposed":
        raise AgentToolError(f"{rec_id} must be proposed before it can be approved.")
    if status == "rejected" and previous_status not in {"proposed", "approved"}:
        raise AgentToolError(f"{rec_id} cannot be rejected from status {previous_status}.")

    state = load_state()
    local = _state_for(rec_id, state)
    local["status"] = status
    local[f"{status}_at"] = utc_now()
    local[f"{status}_by"] = actor
    if comment:
        local[f"{status}_note"] = comment
    save_state(state)

    event = append_audit_event(
        {
            "actor": actor,
            "action": action,
            "recommendation_id": rec_id,
            "previous_status": previous_status,
            "new_status": status,
            "comment": comment,
        }
    )
    return {"recommendation": lookup_recommendation(rec_id), "audit_event": event}


def approve_recommendation(recommendation_id: str, actor: str = "operator", comment: str = "") -> dict[str, Any]:
    return _set_status(recommendation_id, "approved", "approve", actor, comment)


def reject_recommendation(recommendation_id: str, actor: str = "operator", comment: str = "") -> dict[str, Any]:
    return _set_status(recommendation_id, "rejected", "reject", actor, comment)


def create_followup_task(
    recommendation_id: str,
    owner: str = "operator",
    comment: str = "",
    actor: str = "operator",
) -> dict[str, Any]:
    rec_id = recommendation_id.upper()
    record = lookup_recommendation(rec_id)
    if str(record.get("status")) in FINAL_STATUSES:
        raise AgentToolError(f"{rec_id} is {record.get('status')} and cannot receive a new task.")
    state = load_state()
    task = {
        "task_id": f"TASK-{len(state.get('tasks', [])) + 1:04d}",
        "recommendation_id": rec_id,
        "owner": owner,
        "comment": comment,
        "status": "open",
        "created_at": utc_now(),
    }
    state.setdefault("tasks", []).append(task)
    save_state(state)
    event = append_audit_event(
        {
            "actor": actor,
            "action": "create_task",
            "recommendation_id": rec_id,
            "previous_status": record.get("status"),
            "new_status": record.get("status"),
            "comment": comment or f"Created {task['task_id']} for {owner}",
            "task_id": task["task_id"],
        }
    )
    return {"task": task, "recommendation": lookup_recommendation(rec_id), "audit_event": event}


def get_action_audit_log(recommendation_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    return read_audit_log(recommendation_id, limit)


def reset_demo_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        STATE_FILE.unlink()
    if AUDIT_LOG.exists():
        AUDIT_LOG.unlink()
    if STATE_DIR.exists() and not any(STATE_DIR.iterdir()):
        shutil.rmtree(STATE_DIR)
    return {
        "state_file": str(STATE_FILE),
        "audit_log": str(AUDIT_LOG),
        "reset": True,
    }


def find_recommendation_id(text: str) -> str | None:
    match = RECOMMENDATION_ID_RE.search(text)
    return match.group(0).upper() if match else None


def lark_sync_mode() -> str:
    mode = os.getenv("LARK_SYNC_MODE", "dry_run").strip().lower()
    return "live" if mode == "live" else "dry_run"


def lark_base_token() -> str:
    return os.getenv("LARK_BASE_TOKEN", "").strip()


def lark_table_id() -> str:
    return os.getenv("LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID", "").strip()


def lark_live_config_missing() -> list[str]:
    missing = []
    if not LARK_CLI.exists():
        missing.append("LARK_CLI")
    if not lark_base_token():
        missing.append("LARK_BASE_TOKEN")
    if not lark_table_id():
        missing.append("LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID")
    return missing


def lark_config_status() -> dict[str, Any]:
    mode = lark_sync_mode()
    missing = lark_live_config_missing() if mode == "live" else []
    return {
        "mode": mode,
        "live_ready": not missing,
        "missing": missing,
        "cli_path": str(LARK_CLI),
        "base_token_configured": bool(lark_base_token()),
        "table_id_configured": bool(lark_table_id()),
    }


def n8n_webhook_url() -> str:
    return os.getenv("N8N_WEBHOOK_URL", "").strip()


def n8n_api_key() -> str:
    return os.getenv("N8N_API_KEY", "").strip()


def n8n_webhook_configured() -> bool:
    return bool(n8n_webhook_url())


def n8n_webhook_timeout() -> float:
    raw_timeout = os.getenv("N8N_WEBHOOK_TIMEOUT_SECONDS", "10").strip()
    try:
        timeout = float(raw_timeout)
    except ValueError:
        return 10.0
    return max(1.0, min(timeout, 60.0))


def _update_external_sync_state(
    recommendation_id: str,
    *,
    status: str,
    mode: str,
    external_record_id: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    if status not in SYNC_STATUSES:
        raise AgentToolError(f"Unsupported sync status: {status}")
    rec_id = recommendation_id.upper()
    state = load_state()
    local = _state_for(rec_id, state)
    now = utc_now()
    local["external_sync_provider"] = "lark"
    local["external_sync_status"] = status
    local["external_sync_mode"] = mode
    local["last_sync_attempt_at"] = now
    if status in {"dry_run_synced", "synced"}:
        local["last_synced_at"] = now
        local.pop("last_sync_error", None)
    if external_record_id:
        local["external_record_id"] = external_record_id
    if error:
        local["last_sync_error"] = error
    save_state(state)
    return lookup_recommendation(rec_id)


def _update_n8n_routing_state(
    recommendation_id: str,
    *,
    status: str,
    response_status: int | None = None,
    response_body: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    if status not in N8N_ROUTING_STATUSES:
        raise AgentToolError(f"Unsupported n8n routing status: {status}")
    rec_id = recommendation_id.upper()
    state = load_state()
    local = _state_for(rec_id, state)
    now = utc_now()
    local["n8n_routing_status"] = status
    local["last_n8n_route_attempt_at"] = now
    if status == "routed":
        local["last_n8n_routed_at"] = now
        local.pop("last_n8n_route_error", None)
    if response_status is not None:
        local["n8n_response_status"] = response_status
    if response_body:
        local["n8n_response_body"] = response_body[:1000]
    if error:
        local["last_n8n_route_error"] = error
    save_state(state)
    return lookup_recommendation(rec_id)


def sync_to_lark(recommendation_id: str, actor: str = "operator", comment: str = "") -> dict[str, Any]:
    rec_id = recommendation_id.upper()
    record = lookup_recommendation(rec_id)
    if record.get("status") != "approved":
        raise AgentToolError(f"{rec_id} must be approved before it can sync to Lark.")

    mode = lark_sync_mode()
    if mode == "dry_run":
        synced_record = _update_external_sync_state(rec_id, status="dry_run_synced", mode=mode)
        event = append_audit_event(
            {
                "actor": actor,
                "action": "sync_to_lark",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "external_sync_provider": "lark",
                "external_sync_status": "dry_run_synced",
                "external_sync_mode": mode,
                "comment": comment
                or "Dry-run Lark sync recorded locally; no real Lark write was performed.",
            }
        )
        return {
            "ok": True,
            "recommendation": synced_record,
            "external_sync_status": "dry_run_synced",
            "external_sync_mode": mode,
            "audit_event": event,
        }

    missing_config = lark_live_config_missing()
    if missing_config:
        error = f"Live Lark sync is not configured. Missing: {', '.join(missing_config)}"
        failed_record = _update_external_sync_state(rec_id, status="failed", mode=mode, error=error)
        append_audit_event(
            {
                "actor": actor,
                "action": "sync_to_lark_failed",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "external_sync_provider": "lark",
                "external_sync_status": "failed",
                "external_sync_mode": mode,
                "comment": error,
            }
        )
        raise AgentToolError(f"{error}; sync state recorded as {failed_record['external_sync_status']}.")
    base_token = lark_base_token()
    table_id = lark_table_id()
    search_payload = {
        "keyword": rec_id,
        "search_fields": ["recommendation_id"],
        "select_fields": ["recommendation_id", "status"],
        "limit": 1,
    }
    search = subprocess.run(
        [
            str(LARK_CLI),
            "base",
            "+record-search",
            "--base-token",
            base_token,
            "--table-id",
            table_id,
            "--json",
            json.dumps(search_payload),
            "--format",
            "json",
            "--as",
            "user",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if search.returncode != 0:
        error = search.stderr.strip() or search.stdout.strip() or "Lark record search failed."
        _update_external_sync_state(rec_id, status="failed", mode=mode, error=error)
        append_audit_event(
            {
                "actor": actor,
                "action": "sync_to_lark_failed",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "external_sync_provider": "lark",
                "external_sync_status": "failed",
                "external_sync_mode": mode,
                "comment": error,
            }
        )
        raise AgentToolError(error)
    try:
        search_data = json.loads(search.stdout)
    except json.JSONDecodeError as exc:
        error = f"Lark search returned non-JSON output: {search.stdout[:300]}"
        _update_external_sync_state(rec_id, status="failed", mode=mode, error=error)
        append_audit_event(
            {
                "actor": actor,
                "action": "sync_to_lark_failed",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "external_sync_provider": "lark",
                "external_sync_status": "failed",
                "external_sync_mode": mode,
                "comment": error,
            }
        )
        raise AgentToolError(error) from exc
    records = search_data.get("data", {}).get("records") or search_data.get("data", {}).get("items") or []
    if not records:
        error = f"{rec_id} was not found in Lark Base table {table_id}."
        _update_external_sync_state(rec_id, status="failed", mode=mode, error=error)
        append_audit_event(
            {
                "actor": actor,
                "action": "sync_to_lark_failed",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "external_sync_provider": "lark",
                "external_sync_status": "failed",
                "external_sync_mode": mode,
                "comment": error,
            }
        )
        raise AgentToolError(error)
    record_id = records[0].get("record_id") or records[0].get("id")
    update_payload = {"record_id_list": [record_id], "patch": {"status": record.get("status")}}
    update = subprocess.run(
        [
            str(LARK_CLI),
            "base",
            "+record-batch-update",
            "--base-token",
            base_token,
            "--table-id",
            table_id,
            "--json",
            json.dumps(update_payload),
            "--as",
            "user",
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if update.returncode != 0:
        error = update.stderr.strip() or update.stdout.strip() or "Lark record update failed."
        _update_external_sync_state(rec_id, status="failed", mode=mode, external_record_id=record_id, error=error)
        append_audit_event(
            {
                "actor": actor,
                "action": "sync_to_lark_failed",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "external_sync_provider": "lark",
                "external_sync_status": "failed",
                "external_sync_mode": mode,
                "external_record_id": record_id,
                "comment": error,
            }
        )
        raise AgentToolError(error)
    synced_record = _update_external_sync_state(
        rec_id,
        status="synced",
        mode=mode,
        external_record_id=record_id,
    )
    event = append_audit_event(
        {
            "actor": actor,
            "action": "sync_to_lark",
            "recommendation_id": rec_id,
            "previous_status": record.get("status"),
            "new_status": record.get("status"),
            "external_sync_provider": "lark",
            "external_sync_status": "synced",
            "external_sync_mode": mode,
            "external_record_id": record_id,
            "comment": comment or f"Synced status to Lark record {record_id}",
        }
    )
    return {
        "ok": True,
        "recommendation": synced_record,
        "lark_record_id": record_id,
        "external_record_id": record_id,
        "external_sync_status": "synced",
        "external_sync_mode": mode,
        "audit_event": event,
    }


def route_to_n8n(recommendation_id: str, actor: str = "operator", comment: str = "") -> dict[str, Any]:
    rec_id = recommendation_id.upper()
    record = lookup_recommendation(rec_id)
    if record.get("status") != "approved":
        raise AgentToolError(f"{rec_id} must be approved before it can route to n8n.")

    webhook_url = n8n_webhook_url()
    if not webhook_url:
        raise AgentToolError("N8N_WEBHOOK_URL is not configured; n8n routing is disabled.")

    payload = {
        "event": "approved_recommendation_routed",
        "recommendation_id": rec_id,
        "actor": actor,
        "comment": comment,
        "routed_at": utc_now(),
        "recommendation": record,
    }
    headers = {"Content-Type": "application/json"}
    if n8n_api_key():
        headers["Authorization"] = f"Bearer {n8n_api_key()}"
    request = urllib.request.Request(
        webhook_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=n8n_webhook_timeout()) as response:
            response_body = response.read().decode("utf-8", errors="replace")
            response_status = getattr(response, "status", None)
            if response_status is None:
                response_status = response.getcode()
            response_status = int(response_status)
    except urllib.error.HTTPError as exc:
        response_body = exc.read().decode("utf-8", errors="replace")
        error = f"n8n webhook returned HTTP {exc.code}: {response_body[:500]}"
        failed_record = _update_n8n_routing_state(
            rec_id,
            status="failed",
            response_status=exc.code,
            response_body=response_body,
            error=error,
        )
        append_audit_event(
            {
                "actor": actor,
                "action": "route_to_n8n_failed",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "n8n_routing_status": "failed",
                "comment": error,
            }
        )
        raise AgentToolError(f"{error}; n8n routing state recorded as {failed_record['n8n_routing_status']}.")
    except urllib.error.URLError as exc:
        error = f"n8n webhook request failed: {exc.reason}"
        failed_record = _update_n8n_routing_state(rec_id, status="failed", error=error)
        append_audit_event(
            {
                "actor": actor,
                "action": "route_to_n8n_failed",
                "recommendation_id": rec_id,
                "previous_status": record.get("status"),
                "new_status": record.get("status"),
                "n8n_routing_status": "failed",
                "comment": error,
            }
        )
        raise AgentToolError(f"{error}; n8n routing state recorded as {failed_record['n8n_routing_status']}.") from exc

    routed_record = _update_n8n_routing_state(
        rec_id,
        status="routed",
        response_status=response_status,
        response_body=response_body,
    )
    event = append_audit_event(
        {
            "actor": actor,
            "action": "route_to_n8n",
            "recommendation_id": rec_id,
            "previous_status": record.get("status"),
            "new_status": record.get("status"),
            "n8n_routing_status": "routed",
            "n8n_response_status": response_status,
            "comment": comment or "Approved recommendation routed to n8n webhook.",
        }
    )
    return {
        "ok": True,
        "recommendation": routed_record,
        "n8n_routing_status": "routed",
        "n8n_response_status": response_status,
        "audit_event": event,
    }
