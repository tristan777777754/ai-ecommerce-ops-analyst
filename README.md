# Tool-Using AI Agent for E-commerce Operations

A local-first, human-in-the-loop AI agent demo for e-commerce operations. The agent turns raw marketplace data into ontology-grounded business recommendations, proactively reviews the recommendation portfolio, plans safe read-only tool calls for analysis, asks for human approval before mutations, updates local workflow state, creates follow-up tasks, and writes an auditable action log.

This project uses the Olist Brazilian E-Commerce Public Dataset to simulate a Forward Deployed Engineer style engagement for a marketplace operator. It is designed as a portfolio project for AI engineer, data/AI agent, and solutions engineering roles.

Current milestone:

```text
Milestone: Proactive Local-First AI Ops Agent Demo With External Routing Adapters
```

```text
Dataset
  -> Analysis Builder
  -> Ontology + Action Rules
  -> Recommendation Engine
  -> Agent Tools
  -> Proactive Recommendation Review
  -> LLM Tool Planner for read-only analysis
  -> Human Approval
  -> Audit Log
  -> Optional Lark dry-run/live sync or n8n webhook route
```

## What The Agent Does

The operating question is:

> What should the marketplace manager do this week, and why?

The agent can:

- Build e-commerce analysis tables from raw marketplace CSV data.
- Generate `BusinessRecommendation` records with target objects, priority, evidence, and status.
- Answer operator questions from the ontology, recommendation records, and local action state.
- Proactively review recommendations and produce a prioritized action plan without mutating state.
- Use local tools to look up recommendations, approve or reject proposed actions, create follow-up tasks, and read the audit log.
- Let the LLM planner choose safe read-only tools for open-ended analysis questions.
- Keep real-world operations behind a human approval boundary.
- Optionally sync recommendation state to Lark Base or route actions through n8n.

The demo intentionally does **not** send coupons, suspend sellers, change listings, change delivery promises, or spend budget. It operates the recommendation workflow, not the real business.

## What Makes This An AI Agent

This is more than a dashboard or static chatbot:

- **Tool use:** the chat endpoint can call local tools such as `lookup_recommendation`, `approve_recommendation`, `reject_recommendation`, `create_followup_task`, and `get_action_audit_log`.
- **Planner mode:** open-ended recommendation decisions can run through an LLM tool planner that chooses only read-only tools: `lookup_recommendation`, `list_recommendations`, and `get_action_audit_log`.
- **Proactive action planning:** prompts like `Review my recommendations and tell me what I should do next` return a structured action plan while showing `Mutation executed = no`.
- **Stateful action memory:** generated recommendations stay immutable, while local workflow state is stored in `outputs/agent_state/recommendation_state.json`.
- **Human-in-the-loop control:** every first-version business action starts as `proposed` and requires explicit operator approval.
- **Auditability:** every approval, rejection, task creation, and optional sync writes an event to `outputs/agent_state/action_audit_log.jsonl`.
- **Visible execution trace:** assistant replies show whether the answer used a local tool, LLM reasoning, or the LLM tool planner, plus the plan, tools, state change, and audit outcome when relevant.
- **Ontology-grounded reasoning:** actions target business objects such as `CustomerSegment`, `Seller`, `ProductCategory`, and `Geography`.
- **Deterministic rules plus LLM interface:** business signals and recommendation records are generated with deterministic Python logic; the LLM is the operator-facing reasoning and planning layer.

## Demo Preview

### AI Agent Operator UI

![AI analyst operator UI answering a weekly operations question](docs/images/ai-analyst-ui.png)

The local web UI combines chat, recommendation state, action buttons, KPI counts, a reset control, an audit trail, Lark/n8n status chips, and visible tool execution traces. You can ask the agent to review the portfolio and prioritize next actions, ask the planner to evaluate `REC-0001`, approve it explicitly, dry-run sync it to Lark, route it to n8n when configured, and verify the event trail in the audit log panel.

### Lark Base Analysis Layer

![Lark Base analysis workspace showing customer RFM and analysis tables](docs/images/lark-base-analysis-layer.png)

Lark Base remains an optional shared operations workspace. The GitHub/portfolio demo is local-first, so reviewers can inspect the agent loop without private Lark credentials.

## Architecture

```text
dataset/
  Raw Olist marketplace CSV files

scripts/build_lark_analysis_workbook.py
  Builds analysis tables: customer RFM, seller risk, category opportunity,
  delivery risk, review dissatisfaction, and revenue signals

ontology/
  Business objects, links, approved action types, evidence requirements,
  approval rules, and execution guardrails

scripts/build_business_recommendations.py
  Converts analytical signals into proposed BusinessRecommendation records

webui/agent_tools.py
  Local agent tools for lookup, approval, rejection, task creation,
  audit log reads, and optional Lark sync

webui/server.py
  Chat API, local tool router, proactive planner, LLM read-only planner,
  recommendation REST endpoints, static UI server

webui/static/
  Operator console with chat, recommendation list, action buttons,
  KPI counts, reset control, tool traces, and audit log
```

## Key Demo Artifacts

- `outputs/business_recommendations/business_recommendations.csv` - generated recommendation source records
- `outputs/agent_state/recommendation_state.json` - mutable local agent workflow state
- `outputs/agent_state/action_audit_log.jsonl` - append-only local audit trail
- `ontology/actions.yml` - approved action types and guardrails
- `docs/AI_AGENT_ARCHITECTURE.md` - agent role, tools, memory, state transitions, and failure modes
- `docs/N8N_WORKFLOW_DESIGN.md` - optional production orchestration with n8n and Lark
- `outputs/AI_ANALYST_DEMO_QA.md` - demo script and expected behavior

## Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The local agent workflow can run without an OpenAI API key for explicit actions such as `Approve REC-0001`, `Create a task for REC-0001`, and `Show audit log`.

For open-ended LLM answers, configure:

```bash
cp webui/.env.example webui/.env
```

```text
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=gpt-5-mini
PORT=8787
```

## Run The Local Agent Demo

```bash
python3 webui/server.py
```

Open:

```text
http://127.0.0.1:8787
```

The API is intentionally loopback-only by default. A non-loopback `HOST` requires
`OPS_API_TOKEN`, and remote use should also be protected by an HTTPS reverse proxy.
See `webui/README.md` and `SECURITY.md` before exposing the demo beyond your machine.

If that port is already busy, choose another port:

```bash
PORT=8798 python3 webui/server.py
```

Try:

- `What should I do this week?`
- `Help me decide whether REC-0001 is worth approving.`
- `Approve REC-0001`
- `Create a task for REC-0001`
- `Show audit log`
- `Sync REC-0001 to Lark`
- `Route REC-0001 to n8n` when `N8N_WEBHOOK_URL` is configured
- `Can you execute these actions?`
- `Run an agent loop to decide my next best action.`

## Run The Reproducible CLI Demo

For reviewers who do not want to click through the UI, run:

```bash
python3 scripts/run_agent_demo.py
```

This resets local demo state, runs the proactive planner, runs the read-only multi-step agent loop, asks the LLM/read-only planner question, approves `REC-0001`, dry-run syncs it to Lark, shows the audit log, and writes:

```text
outputs/agent_demo_transcript.md
```

The CLI demo is deterministic by default; pass `--use-openai` if you want live OpenAI planner calls.

To prove the external routing adapter performs a real HTTP POST to a local receiver:

```bash
python3 scripts/run_agent_demo.py --with-mock-n8n
```

You can also run the mock receiver separately:

```bash
python3 scripts/mock_n8n_webhook.py --port 8899
N8N_WEBHOOK_URL=http://127.0.0.1:8899/approved-recommendation python3 webui/server.py
```

## Portfolio Demo Runbook

Use this flow for a concise reviewer demo:

1. Start the server: `PORT=8798 python3 webui/server.py`
2. Open `http://127.0.0.1:8798`.
3. Click **Reset Demo State**.
4. Ask `What should I do this week?`
5. Point out `Mode: Local Tool`, `Tool used: list_recommendations`, and the proposed recommendation cards.
6. Ask `Help me decide whether REC-0001 is worth approving.`
7. Point out `Mode: LLM Tool Planner`, the read-only plan, the tools executed, `Mutation executed: no`, and `Human approval required: yes`.
8. Ask `Approve REC-0001`.
9. Point out the state change from `proposed -> approved`, the updated KPI count, and the written audit event.
10. Ask `Sync REC-0001 to Lark`.
11. Point out `Tool used: sync_to_lark`, `Sync status: dry_run_synced`, `Sync mode: dry_run`, and that no real Lark write occurred.
12. Optionally configure `N8N_WEBHOOK_URL`, ask `Route REC-0001 to n8n`, and point out `Tool used: route_to_n8n`.
13. Ask `Show audit log` and use the audit trail to prove the agent changed workflow state and recorded the external-routing intent.

One-sentence portfolio summary:

```text
Built a local-first AI operations agent for e-commerce recommendations that plans safe read-only tool calls, gates state-changing workflow actions behind explicit human approval, and records approvals plus optional Lark/n8n routing events in an auditable local action log.
```

## Rebuild Analysis Outputs

Build the analysis workbook:

```bash
python3 scripts/build_lark_analysis_workbook.py
```

Build the recommendation action layer:

```bash
python3 scripts/build_business_recommendations.py
```

The recommendation builder generates:

- `outputs/business_recommendations/business_recommendations.csv`
- `outputs/business_recommendations/BUSINESS_RECOMMENDATIONS.md`
- `outputs/business_recommendations/business_recommendations_lark_batch.json`
- `outputs/business_recommendations/WEEKLY_OPS_BRIEF.md`

## API Surface

Local agent endpoints:

- `POST /api/chat`
- `GET /api/status`
- `GET /api/recommendations`
- `GET /api/recommendations/<recommendation_id>`
- `POST /api/recommendations/<recommendation_id>/action`
- `GET /api/audit-log`
- `POST /api/demo-state/reset`

Supported local actions:

```json
{"action": "approve", "actor": "operator", "comment": "Approved for follow-up."}
{"action": "reject", "actor": "operator", "comment": "Not this week."}
{"action": "create_task", "actor": "operator", "owner": "ops", "comment": "Investigate seller risk."}
{"action": "sync_to_lark", "actor": "operator", "comment": "Optional Lark sync."}
{"action": "route_to_n8n", "actor": "operator", "comment": "Optional n8n route."}
```

## Optional Lark/n8n Integration

The local demo is the source of truth for portfolio review. Lark Base and n8n are optional production adapters:

- Lark Base can store the shared analysis workspace and recommendation table.
- `sync_to_lark` can push local recommendation status to Lark when credentials are configured.
- `sync_to_lark` is approval-gated and defaults to `LARK_SYNC_MODE=dry_run`, which records local sync state and audit history without writing to Lark.
- Set `LARK_SYNC_MODE=live` to use the real Lark CLI adapter after credentials and table IDs are configured.
- Live Lark sync requires `LARK_CLI`, `LARK_BASE_TOKEN`, and `LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID`; these are intentionally env-only and are not hard-coded in the repo.
- `route_to_n8n` can send approved recommendations to an n8n webhook when `N8N_WEBHOOK_URL` is configured.
- n8n routing is approval-gated, disabled by default, and records separate `n8n_routing_status` plus audit events without changing the local source of truth.

This keeps the demo reproducible while still showing how the agent would connect to real operating systems.

## Resume Bullets

- Built a local-first, tool-using AI operations agent that converts marketplace data into ontology-grounded business recommendations with evidence, priority, and approval status.
- Designed a human-in-the-loop action workflow where the agent can approve/reject recommendations, create follow-up tasks, and write append-only audit events without executing unsafe real-world operations.
- Implemented deterministic recommendation generation over customer, seller, category, delivery, and review signals, then exposed the results through an LLM-assisted operator console.
- Modeled the business domain with ontology objects, links, action types, evidence requirements, and governance rules inspired by Palantir AIP/FDE workflows.
- Added optional Lark Base and n8n integration points for production-style workflow orchestration while preserving a reproducible local demo.

## Test

```bash
python3 -m unittest discover -s tests
python3 -m py_compile webui/server.py webui/agent_tools.py scripts/build_business_recommendations.py scripts/run_agent_demo.py scripts/mock_n8n_webhook.py
git diff --check
```

## Data Source

This project uses the Olist Brazilian E-Commerce Public Dataset. The dataset contains anonymized marketplace data for orders, customers, sellers, products, payments, reviews, delivery timestamps, and geography.
