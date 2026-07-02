from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "webui"))

import agent_tools  # noqa: E402


class AgentToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.recs = self.tmp_path / "business_recommendations.csv"
        self.state_dir = self.tmp_path / "agent_state"
        with self.recs.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "recommendation_id",
                    "action_type",
                    "target_type",
                    "target_id",
                    "priority",
                    "status",
                    "reason",
                    "evidence_summary",
                    "source_view",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "recommendation_id": "REC-0001",
                    "action_type": "InvestigateSeller",
                    "target_type": "Seller",
                    "target_id": "seller-1",
                    "priority": "High",
                    "status": "proposed",
                    "reason": "Seller risk is elevated.",
                    "evidence_summary": "orders=115; low_review_rate=64.96%",
                    "source_view": "seller_risk_watchlist",
                }
            )

        self.original_csv = agent_tools.RECOMMENDATIONS_CSV
        self.original_state_dir = agent_tools.STATE_DIR
        self.original_state_file = agent_tools.STATE_FILE
        self.original_audit_log = agent_tools.AUDIT_LOG
        self.original_lark_cli = agent_tools.LARK_CLI
        self.original_lark_sync_mode = os.environ.get("LARK_SYNC_MODE")
        self.original_lark_base_token = os.environ.get("LARK_BASE_TOKEN")
        self.original_lark_table_id = os.environ.get("LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID")
        self.original_n8n_webhook_url = os.environ.get("N8N_WEBHOOK_URL")
        self.original_n8n_api_key = os.environ.get("N8N_API_KEY")
        agent_tools.RECOMMENDATIONS_CSV = self.recs
        agent_tools.STATE_DIR = self.state_dir
        agent_tools.STATE_FILE = self.state_dir / "recommendation_state.json"
        agent_tools.AUDIT_LOG = self.state_dir / "action_audit_log.jsonl"
        agent_tools.LARK_CLI = self.tmp_path / "missing-lark-cli"
        os.environ.pop("LARK_SYNC_MODE", None)
        os.environ.pop("LARK_BASE_TOKEN", None)
        os.environ.pop("LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID", None)
        os.environ.pop("N8N_WEBHOOK_URL", None)
        os.environ.pop("N8N_API_KEY", None)

    def tearDown(self) -> None:
        agent_tools.RECOMMENDATIONS_CSV = self.original_csv
        agent_tools.STATE_DIR = self.original_state_dir
        agent_tools.STATE_FILE = self.original_state_file
        agent_tools.AUDIT_LOG = self.original_audit_log
        agent_tools.LARK_CLI = self.original_lark_cli
        if self.original_lark_sync_mode is None:
            os.environ.pop("LARK_SYNC_MODE", None)
        else:
            os.environ["LARK_SYNC_MODE"] = self.original_lark_sync_mode
        if self.original_lark_base_token is None:
            os.environ.pop("LARK_BASE_TOKEN", None)
        else:
            os.environ["LARK_BASE_TOKEN"] = self.original_lark_base_token
        if self.original_lark_table_id is None:
            os.environ.pop("LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID", None)
        else:
            os.environ["LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID"] = self.original_lark_table_id
        if self.original_n8n_webhook_url is None:
            os.environ.pop("N8N_WEBHOOK_URL", None)
        else:
            os.environ["N8N_WEBHOOK_URL"] = self.original_n8n_webhook_url
        if self.original_n8n_api_key is None:
            os.environ.pop("N8N_API_KEY", None)
        else:
            os.environ["N8N_API_KEY"] = self.original_n8n_api_key
        self.tmp.cleanup()

    def test_lookup_known_recommendation_returns_evidence_and_status(self) -> None:
        record = agent_tools.lookup_recommendation("REC-0001")
        self.assertEqual(record["status"], "proposed")
        self.assertIn("orders=115", record["evidence_summary"])

    def test_approve_changes_status_and_writes_audit_event(self) -> None:
        result = agent_tools.approve_recommendation("REC-0001", actor="tester", comment="Looks valid")
        self.assertEqual(result["recommendation"]["status"], "approved")
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "approve")
        self.assertEqual(events[0]["previous_status"], "proposed")
        self.assertEqual(events[0]["new_status"], "approved")

    def test_reject_changes_status_and_writes_audit_event(self) -> None:
        result = agent_tools.reject_recommendation("REC-0001", actor="tester", comment="Not this week")
        self.assertEqual(result["recommendation"]["status"], "rejected")
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "reject")

    def test_approving_unknown_recommendation_fails_cleanly(self) -> None:
        with self.assertRaises(agent_tools.AgentToolError):
            agent_tools.approve_recommendation("REC-9999", actor="tester")

    def test_approving_rejected_recommendation_is_blocked(self) -> None:
        agent_tools.reject_recommendation("REC-0001", actor="tester")
        with self.assertRaises(agent_tools.AgentToolError):
            agent_tools.approve_recommendation("REC-0001", actor="tester")

    def test_create_followup_task_keeps_status_and_writes_audit_event(self) -> None:
        result = agent_tools.create_followup_task("REC-0001", owner="ops", comment="Investigate")
        self.assertEqual(result["task"]["task_id"], "TASK-0001")
        self.assertEqual(result["recommendation"]["status"], "proposed")
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "create_task")

    def test_proposed_recommendation_cannot_sync_to_lark(self) -> None:
        with self.assertRaises(agent_tools.AgentToolError):
            agent_tools.sync_to_lark("REC-0001", actor="tester")

    def test_rejected_recommendation_cannot_sync_to_lark(self) -> None:
        agent_tools.reject_recommendation("REC-0001", actor="tester")

        with self.assertRaises(agent_tools.AgentToolError):
            agent_tools.sync_to_lark("REC-0001", actor="tester")

    def test_approved_recommendation_dry_run_syncs_without_lark_cli(self) -> None:
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        result = agent_tools.sync_to_lark("REC-0001", actor="tester", comment="Route outward")

        self.assertTrue(result["ok"])
        self.assertEqual(result["external_sync_status"], "dry_run_synced")
        self.assertEqual(result["external_sync_mode"], "dry_run")
        self.assertEqual(result["recommendation"]["status"], "approved")
        self.assertEqual(result["recommendation"]["external_sync_status"], "dry_run_synced")
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(events[-1]["action"], "sync_to_lark")
        self.assertEqual(events[-1]["external_sync_status"], "dry_run_synced")

    def test_live_sync_missing_config_records_failed_sync_state(self) -> None:
        os.environ["LARK_SYNC_MODE"] = "live"
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        with self.assertRaises(agent_tools.AgentToolError):
            agent_tools.sync_to_lark("REC-0001", actor="tester")

        record = agent_tools.lookup_recommendation("REC-0001")
        self.assertEqual(record["status"], "approved")
        self.assertEqual(record["external_sync_status"], "failed")
        self.assertEqual(record["external_sync_mode"], "live")
        self.assertIn("Live Lark sync is not configured", record["last_sync_error"])
        self.assertIn("LARK_BASE_TOKEN", record["last_sync_error"])
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(events[-1]["action"], "sync_to_lark_failed")
        self.assertEqual(events[-1]["external_sync_status"], "failed")

    def test_lark_config_status_uses_env_without_secret_defaults(self) -> None:
        self.assertFalse(agent_tools.lark_config_status()["base_token_configured"])
        self.assertFalse(agent_tools.lark_config_status()["table_id_configured"])
        os.environ["LARK_BASE_TOKEN"] = "token-from-env"
        os.environ["LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID"] = "table-from-env"

        status = agent_tools.lark_config_status()

        self.assertTrue(status["base_token_configured"])
        self.assertTrue(status["table_id_configured"])

    def test_proposed_recommendation_cannot_route_to_n8n(self) -> None:
        os.environ["N8N_WEBHOOK_URL"] = "http://127.0.0.1:9/webhook"

        with self.assertRaises(agent_tools.AgentToolError):
            agent_tools.route_to_n8n("REC-0001", actor="tester")

    def test_approved_recommendation_requires_n8n_webhook_url(self) -> None:
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        with self.assertRaises(agent_tools.AgentToolError) as raised:
            agent_tools.route_to_n8n("REC-0001", actor="tester")

        self.assertIn("N8N_WEBHOOK_URL", str(raised.exception))
        self.assertEqual(agent_tools.lookup_recommendation("REC-0001")["n8n_routing_status"], "not_routed")

    def test_approved_recommendation_routes_to_n8n_webhook(self) -> None:
        class FakeResponse:
            status = 202

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def read(self) -> bytes:
                return b'{"workflow":"accepted"}'

        os.environ["N8N_WEBHOOK_URL"] = "http://n8n.local/webhook"
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        with patch("agent_tools.urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            result = agent_tools.route_to_n8n("REC-0001", actor="tester", comment="Notify ops")

        self.assertTrue(result["ok"])
        self.assertEqual(result["n8n_routing_status"], "routed")
        self.assertEqual(result["n8n_response_status"], 202)
        self.assertEqual(result["recommendation"]["n8n_routing_status"], "routed")
        self.assertEqual(urlopen.call_count, 1)
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(events[-1]["action"], "route_to_n8n")
        self.assertEqual(events[-1]["n8n_routing_status"], "routed")

    def test_n8n_webhook_uses_bearer_token_when_configured(self) -> None:
        class FakeResponse:
            status = 202

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def read(self) -> bytes:
                return b'{"ok":true}'

        os.environ["N8N_WEBHOOK_URL"] = "https://n8n.example/webhook"
        os.environ["N8N_API_KEY"] = "test-webhook-secret"
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        with patch("agent_tools.urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            agent_tools.route_to_n8n("REC-0001", actor="tester")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-webhook-secret")

    def test_approved_recommendation_routes_to_local_mock_webhook(self) -> None:
        received: dict[str, object] = {}

        class MockWebhook(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                received["path"] = self.path
                received["payload"] = json.loads(body.decode("utf-8"))
                self.send_response(202)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true,"receiver":"mock"}')

            def log_message(self, format: str, *args: object) -> None:
                return

        webhook = ThreadingHTTPServer(("127.0.0.1", 0), MockWebhook)
        thread = threading.Thread(target=webhook.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(webhook.server_close)
        self.addCleanup(webhook.shutdown)

        os.environ["N8N_WEBHOOK_URL"] = f"http://127.0.0.1:{webhook.server_port}/approved-recommendation"
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        result = agent_tools.route_to_n8n("REC-0001", actor="tester", comment="Notify ops")

        self.assertTrue(result["ok"])
        self.assertEqual(result["n8n_routing_status"], "routed")
        self.assertEqual(result["n8n_response_status"], 202)
        self.assertEqual(received["path"], "/approved-recommendation")
        payload = received["payload"]
        self.assertEqual(payload["event"], "approved_recommendation_routed")
        self.assertEqual(payload["recommendation_id"], "REC-0001")
        self.assertEqual(payload["recommendation"]["status"], "approved")
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(events[-1]["action"], "route_to_n8n")
        self.assertEqual(events[-1]["n8n_response_status"], 202)

    def test_n8n_webhook_failure_records_failed_routing_state(self) -> None:
        os.environ["N8N_WEBHOOK_URL"] = "http://n8n.local/webhook"
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        with patch(
            "agent_tools.urllib.request.urlopen",
            side_effect=urllib.error.URLError("connection refused"),
        ):
            with self.assertRaises(agent_tools.AgentToolError):
                agent_tools.route_to_n8n("REC-0001", actor="tester")

        record = agent_tools.lookup_recommendation("REC-0001")
        self.assertEqual(record["status"], "approved")
        self.assertEqual(record["n8n_routing_status"], "failed")
        self.assertIn("connection refused", record["last_n8n_route_error"])
        events = agent_tools.get_action_audit_log("REC-0001")
        self.assertEqual(events[-1]["action"], "route_to_n8n_failed")
        self.assertEqual(events[-1]["n8n_routing_status"], "failed")


if __name__ == "__main__":
    unittest.main()
