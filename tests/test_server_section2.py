from __future__ import annotations

import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "webui"))

import agent_tools  # noqa: E402
import server  # noqa: E402


class ServerSection2Test(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.recs = self.tmp_path / "business_recommendations.csv"
        self.state_dir = self.tmp_path / "agent_state"
        with self.recs.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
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
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "rank": "1",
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
            writer.writerow(
                {
                    "rank": "2",
                    "recommendation_id": "REC-0002",
                    "action_type": "CreateCustomerWinbackCampaign",
                    "target_type": "CustomerSegment",
                    "target_id": "Dormant High Value",
                    "priority": "High",
                    "status": "proposed",
                    "reason": "Dormant high-value segment is large enough for a winback campaign.",
                    "evidence_summary": "customers=14771; revenue=4,605,388.98",
                    "source_view": "rfm_segment_summary",
                }
            )
            writer.writerow(
                {
                    "rank": "3",
                    "recommendation_id": "REC-0003",
                    "action_type": "SendReactivationOffer",
                    "target_type": "Customer",
                    "target_id": "customer-1",
                    "priority": "High",
                    "status": "proposed",
                    "reason": "Individual customer has high historical value and long inactivity.",
                    "evidence_summary": "monetary_value=13,664.08; recency_days=339",
                    "source_view": "dormant_high_value",
                }
            )
            writer.writerow(
                {
                    "rank": "4",
                    "recommendation_id": "REC-0004",
                    "action_type": "InvestigateLowReviewProductCategory",
                    "target_type": "ProductCategory",
                    "target_id": "office_furniture",
                    "priority": "High",
                    "status": "proposed",
                    "reason": "Category has enough volume and elevated low-review rate.",
                    "evidence_summary": "orders=1273; revenue=273,960.70; low_review_rate=26.02%",
                    "source_view": "review_risk_by_category",
                }
            )
            writer.writerow(
                {
                    "rank": "5",
                    "recommendation_id": "REC-0005",
                    "action_type": "MonitorDeliveryRisk",
                    "target_type": "Geography",
                    "target_id": "MA",
                    "priority": "High",
                    "status": "proposed",
                    "reason": "Region has elevated delivery delay risk.",
                    "evidence_summary": "orders=747; revenue=152,523.02; late_delivery_rate=16.73%",
                    "source_view": "delivery_risk_by_state",
                }
            )
            writer.writerow(
                {
                    "rank": "6",
                    "recommendation_id": "REC-0006",
                    "action_type": "PromoteHighRevenueCategory",
                    "target_type": "ProductCategory",
                    "target_id": "health_beauty",
                    "priority": "High",
                    "status": "proposed",
                    "reason": "Category is revenue-critical and below the review-risk threshold.",
                    "evidence_summary": "revenue=1,258,681.34; revenue_share=9.26%; low_review_rate=13.64%",
                    "source_view": "category_opportunity",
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
        self.original_openai_api_key = os.environ.get("OPENAI_API_KEY")
        agent_tools.RECOMMENDATIONS_CSV = self.recs
        agent_tools.STATE_DIR = self.state_dir
        agent_tools.STATE_FILE = self.state_dir / "recommendation_state.json"
        agent_tools.AUDIT_LOG = self.state_dir / "action_audit_log.jsonl"
        agent_tools.LARK_CLI = self.tmp_path / "missing-lark-cli"
        os.environ.pop("LARK_SYNC_MODE", None)
        os.environ.pop("LARK_BASE_TOKEN", None)
        os.environ.pop("LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID", None)
        os.environ.pop("N8N_WEBHOOK_URL", None)
        os.environ.pop("OPENAI_API_KEY", None)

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
        if self.original_openai_api_key is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = self.original_openai_api_key
        self.tmp.cleanup()

    def test_local_tool_response_includes_trace(self) -> None:
        result = server.tool_response("Approve REC-0001")

        self.assertTrue(result["ok"])
        self.assertEqual(result["trace"]["mode"], "Local Tool")
        self.assertEqual(result["trace"]["tool_used"], "approve_recommendation")
        self.assertEqual(result["trace"]["state_change"], "proposed -> approved")
        self.assertEqual(result["trace"]["audit_event"], "written")

    def test_reasoning_question_with_recommendation_id_routes_to_llm(self) -> None:
        result = server.tool_response("What are the risks of approving REC-0001?")

        self.assertIsNone(result)

    def test_why_question_routes_to_llm_before_target_lookup(self) -> None:
        result = server.tool_response("Why did you recommend seller seller-1?")

        self.assertIsNone(result)

    def test_decision_question_routes_to_planner_before_target_lookup(self) -> None:
        result = server.tool_response("Help me decide whether REC-0001 is worth approving.")

        self.assertIsNone(result)

    def test_local_planner_uses_read_only_tools_without_mutating_state(self) -> None:
        result = server.local_planner_response("Help me decide whether REC-0001 is worth approving.")

        self.assertTrue(result["ok"])
        self.assertEqual(result["trace"]["mode"], "LLM Tool Planner")
        self.assertEqual(result["trace"]["mutation_executed"], "no")
        self.assertEqual(result["trace"]["human_approval_required"], "yes")
        self.assertIn("lookup_recommendation", result["tool_calls"])
        self.assertIn("get_action_audit_log", result["tool_calls"])
        self.assertEqual(agent_tools.lookup_recommendation("REC-0001")["status"], "proposed")
        self.assertEqual(agent_tools.get_action_audit_log(), [])

    def test_explicit_approval_still_executes_mutation_after_planner_gate(self) -> None:
        planner_result = server.local_planner_response("Should I approve REC-0001?")
        approval_result = server.tool_response("Approve REC-0001")

        self.assertEqual(planner_result["trace"]["mutation_executed"], "no")
        self.assertTrue(approval_result["ok"])
        self.assertEqual(agent_tools.lookup_recommendation("REC-0001")["status"], "approved")
        self.assertEqual(approval_result["trace"]["tool_used"], "approve_recommendation")

    def test_reset_demo_state_clears_local_state_and_audit_log(self) -> None:
        agent_tools.approve_recommendation("REC-0001", actor="tester")

        result = agent_tools.reset_demo_state()

        self.assertTrue(result["reset"])
        self.assertFalse(agent_tools.STATE_FILE.exists())
        self.assertFalse(agent_tools.AUDIT_LOG.exists())
        self.assertEqual(agent_tools.lookup_recommendation("REC-0001")["status"], "proposed")
        self.assertEqual(agent_tools.get_action_audit_log(), [])

    def test_chat_sync_command_fails_before_approval(self) -> None:
        with self.assertRaises(agent_tools.AgentToolError):
            server.tool_response("Sync REC-0001 to Lark")

    def test_chat_sync_command_after_approval_returns_lark_trace(self) -> None:
        server.tool_response("Approve REC-0001")

        result = server.tool_response("Sync REC-0001 to Lark")

        self.assertTrue(result["ok"])
        self.assertEqual(result["trace"]["tool_used"], "sync_to_lark")
        self.assertEqual(result["trace"]["external_sync_status"], "dry_run_synced")
        self.assertEqual(result["trace"]["external_sync_mode"], "dry_run")
        self.assertEqual(agent_tools.lookup_recommendation("REC-0001")["status"], "approved")
        self.assertEqual(
            agent_tools.lookup_recommendation("REC-0001")["external_sync_status"],
            "dry_run_synced",
        )

    def test_planner_sync_question_does_not_mutate_or_sync(self) -> None:
        result = server.local_planner_response("Should I sync REC-0001 to Lark?")

        self.assertTrue(result["ok"])
        self.assertEqual(result["trace"]["mutation_executed"], "no")
        self.assertIn("lookup_recommendation", result["tool_calls"])
        record = agent_tools.lookup_recommendation("REC-0001")
        self.assertEqual(record["status"], "proposed")
        self.assertEqual(record["external_sync_status"], "not_synced")
        self.assertEqual(agent_tools.get_action_audit_log(), [])

    def test_proactive_prompt_routes_to_proactive_planner(self) -> None:
        result = server.tool_response("Review my recommendations and tell me what I should do next.")

        self.assertTrue(result["ok"])
        self.assertEqual(result["trace"]["mode"], "Proactive Agent Planner")
        self.assertEqual(result["trace"]["mutation_executed"], "no")
        self.assertEqual(result["trace"]["human_approval_required"], "yes")
        self.assertIn("Action plan:", result["answer"])
        self.assertIn("I have not changed anything yet.", result["answer"])

    def test_proactive_planner_returns_structured_action_plan(self) -> None:
        result = server.tool_response("Prioritize my week.")

        self.assertTrue(result["ok"])
        self.assertGreaterEqual(len(result["action_plan"]), 3)
        required_fields = {
            "recommendation_id",
            "suggested_action",
            "priority",
            "reason",
            "risk_or_blocker",
            "evidence_summary",
            "requires_human_confirmation",
        }
        for item in result["action_plan"]:
            self.assertEqual(set(item), required_fields)
            self.assertRegex(item["recommendation_id"], r"^REC-\d{4}$")

    def test_proactive_planner_uses_only_read_only_tools_without_mutating(self) -> None:
        before_statuses = {
            record["recommendation_id"]: record["status"]
            for record in agent_tools.list_recommendations({"limit": 20})
        }

        result = server.tool_response("Which recommendations should I approve?")

        self.assertTrue(result["ok"])
        self.assertLessEqual(
            set(result["tool_calls"]),
            {"list_recommendations", "lookup_recommendation", "get_action_audit_log"},
        )
        after_statuses = {
            record["recommendation_id"]: record["status"]
            for record in agent_tools.list_recommendations({"limit": 20})
        }
        self.assertEqual(after_statuses, before_statuses)
        self.assertEqual(agent_tools.get_action_audit_log(), [])

    def test_proactive_planner_prioritizes_approved_unsynced_without_syncing(self) -> None:
        agent_tools.approve_recommendation("REC-0001", actor="tester")
        before_events = agent_tools.get_action_audit_log()

        result = server.tool_response("Build an action plan from the current recommendations.")

        self.assertTrue(result["ok"])
        self.assertEqual(result["action_plan"][0]["recommendation_id"], "REC-0001")
        self.assertEqual(result["action_plan"][0]["suggested_action"], "sync_to_lark")
        record = agent_tools.lookup_recommendation("REC-0001")
        self.assertEqual(record["status"], "approved")
        self.assertEqual(record["external_sync_status"], "not_synced")
        self.assertEqual(agent_tools.get_action_audit_log(), before_events)

    def test_explicit_approval_still_executes_after_proactive_plan(self) -> None:
        proactive_result = server.tool_response("Review my recommendations and tell me what I should do next.")
        approval_result = server.tool_response("Approve REC-0002")

        self.assertEqual(proactive_result["trace"]["mutation_executed"], "no")
        self.assertTrue(approval_result["ok"])
        self.assertEqual(agent_tools.lookup_recommendation("REC-0002")["status"], "approved")
        self.assertEqual(approval_result["trace"]["tool_used"], "approve_recommendation")

    def test_chat_n8n_route_command_requires_approval(self) -> None:
        os.environ["N8N_WEBHOOK_URL"] = "http://n8n.local/webhook"

        with self.assertRaises(agent_tools.AgentToolError):
            server.tool_response("Route REC-0001 to n8n")

    def test_chat_n8n_route_command_after_approval_returns_trace(self) -> None:
        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def read(self) -> bytes:
                return b'{"ok":true}'

        os.environ["N8N_WEBHOOK_URL"] = "http://n8n.local/webhook"
        server.tool_response("Approve REC-0001")

        with patch("agent_tools.urllib.request.urlopen", return_value=FakeResponse()):
            result = server.tool_response("Route REC-0001 to n8n")

        self.assertTrue(result["ok"])
        self.assertEqual(result["trace"]["tool_used"], "route_to_n8n")
        self.assertEqual(result["trace"]["n8n_routing_status"], "routed")
        self.assertEqual(result["trace"]["n8n_response_status"], 200)
        self.assertEqual(agent_tools.lookup_recommendation("REC-0001")["n8n_routing_status"], "routed")

    def test_n8n_question_routes_to_planner_instead_of_mutating(self) -> None:
        os.environ["N8N_WEBHOOK_URL"] = "http://n8n.local/webhook"

        result = server.tool_response("Should I route REC-0001 to n8n?")

        self.assertIsNone(result)
        record = agent_tools.lookup_recommendation("REC-0001")
        self.assertEqual(record["status"], "proposed")
        self.assertEqual(record["n8n_routing_status"], "not_routed")

    def test_multi_step_agent_loop_uses_read_only_tools_and_keeps_state(self) -> None:
        before_statuses = {
            record["recommendation_id"]: record["status"]
            for record in agent_tools.list_recommendations({"limit": 20})
        }

        result = server.tool_response("Run an agent loop to decide my next best action.")

        self.assertTrue(result["ok"])
        self.assertEqual(result["trace"]["mode"], "Read-Only Multi-Step Agent Loop")
        self.assertEqual(result["trace"]["mutation_executed"], "no")
        self.assertEqual(result["trace"]["human_approval_required"], "yes")
        self.assertLessEqual(
            set(result["tool_calls"]),
            {"list_recommendations", "lookup_recommendation", "get_action_audit_log"},
        )
        self.assertIn("Evidence:", result["answer"])
        after_statuses = {
            record["recommendation_id"]: record["status"]
            for record in agent_tools.list_recommendations({"limit": 20})
        }
        self.assertEqual(after_statuses, before_statuses)
        self.assertEqual(agent_tools.get_action_audit_log(), [])

    def test_recommendation_answers_include_evidence(self) -> None:
        result = server.tool_response("Which customers should I win back?")

        self.assertTrue(result["ok"])
        self.assertIn("Evidence:", result["answer"])
        self.assertIn("customers=14771", result["answer"])


if __name__ == "__main__":
    unittest.main()
