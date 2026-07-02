# E-commerce Ops Analyst Agent Console

Local web UI for the ontology-aware, tool-using AI operations agent.

The console includes:

- Chat for operator questions.
- Recommendation list with current local status.
- Action buttons for approve, reject, and task creation.
- Audit log panel for local agent events.
- Weekly Focus KPI counts.
- Reset Demo State control.
- Tool Call Trace and Agent Plan / Tool Execution Trace panels.

Explicit workflow commands such as `Approve REC-0001`, `Create a task for REC-0001`, and `Show audit log` work without an OpenAI API key because they are handled by local agent tools.

Proactive planning prompts such as `Review my recommendations and tell me what I should do next` and `Prioritize my week` use the local read-only proactive planner. The response includes a structured action plan and the trace shows `Mode = Proactive Agent Planner`, `Mutation executed = no`, and `Human approval required = yes`.

Open-ended decision questions such as `Help me decide whether REC-0001 is worth approving` use the LLM tool planner when `OPENAI_API_KEY` is configured. The planner only receives read-only tools, and the server falls back to a deterministic read-only planner when the API key is missing or the planner request fails.

## Run

Option A: local-only workflow demo:

```bash
python3 webui/server.py
```

Option B: environment variable for open-ended LLM answers:

```bash
OPENAI_API_KEY=your_key python3 webui/server.py
```

Option C: local `.env` file:

```bash
cp webui/.env.example webui/.env
```

Edit `webui/.env`, then run:

```bash
python3 webui/server.py
```

Then open:

```text
http://127.0.0.1:8787
```

If `8787` is occupied:

```bash
PORT=8798 python3 webui/server.py
```

Optional:

```bash
OPENAI_MODEL=gpt-5-mini PORT=8787 OPENAI_API_KEY=your_key python3 webui/server.py
```

The server is loopback-only by default. If another machine or a container must connect,
set a random bearer token; startup fails closed if a non-loopback host has no token:

```bash
HOST=0.0.0.0 OPS_API_TOKEN=YOUR_RANDOM_TOKEN python3 webui/server.py
```

The browser prompts for the token on its first API request and keeps it only in
`sessionStorage`. For command-line requests, add
`Authorization: Bearer YOUR_RANDOM_TOKEN`. Use an HTTPS reverse proxy for any traffic
that leaves the local machine.

## What It Uses

The server uses local files as action memory and context:

- `agent/ecommerce_ops_analyst_system_prompt.md`
- `docs/AI_AGENT_ARCHITECTURE.md`
- `outputs/business_recommendations/WEEKLY_OPS_BRIEF.md`
- `outputs/business_recommendations/BUSINESS_RECOMMENDATIONS.md`
- `outputs/business_recommendations/business_recommendations.csv`
- `outputs/agent_state/recommendation_state.json`
- `outputs/agent_state/action_audit_log.jsonl`
- `outputs/AI_ANALYST_DEMO_QA.md`
- `ontology/actions.yml`
- `ontology/objects.yml`
- `ontology/links.yml`
- `wiki/ecommerce-ops-ontology/06-ai-analyst-behavior.md`
- `wiki/ecommerce-ops-ontology/07-evals-and-governance.md`

For explicit local workflow actions, the server calls `webui/agent_tools.py` directly. For open-ended questions, the server sends the analyst prompt and local project context to the OpenAI Responses API when `OPENAI_API_KEY` is configured.

The API key is read only by the local Python server. It is not sent to the browser.

## Demo Runbook

Use this path for the current portfolio milestone:

```text
1. Click Reset Demo State.
2. Ask "Review my recommendations and tell me what I should do next."
3. Point out Mode = Proactive Agent Planner, read-only tools executed, Mutation executed = no, and Human approval required = yes.
4. Ask "Run an agent loop to decide my next best action."
5. Point out Mode = Read-Only Multi-Step Agent Loop, goal, plan, observations, revised recommendation, Mutation executed = no, and Human approval required = yes.
6. Ask "Help me decide whether REC-0001 is worth approving."
7. Point out Mode = LLM Tool Planner, read-only plan, tools executed, Mutation executed = no, and Human approval required = yes.
8. Ask "Approve REC-0001."
9. Point out Mode = Local Tool, Tool used = approve_recommendation, State change = proposed -> approved, and Audit event = written.
10. Ask "Sync REC-0001 to Lark."
11. Point out Mode = Local Tool, Tool used = sync_to_lark, Sync status = dry_run_synced, Sync mode = dry_run, and Audit event = written.
12. Ask "Show audit log."
13. Point out the approval and sync events in the audit trail.
```

This demonstrates the core boundary: the proactive planner can inspect, prioritize, and recommend, but only explicit operator commands can mutate local workflow state or route approved recommendations outward.

## Local Agent API

```text
POST /api/chat
GET  /api/status
GET  /api/recommendations
GET  /api/recommendations/<recommendation_id>
POST /api/recommendations/<recommendation_id>/action
GET  /api/audit-log
POST /api/demo-state/reset
```

Example:

```bash
curl -X POST http://127.0.0.1:8787/api/recommendations/REC-0001/action \
  -H 'Content-Type: application/json' \
  -d '{"action":"approve","actor":"operator","comment":"Approved for follow-up."}'
```

Add `-H 'Authorization: Bearer YOUR_RANDOM_TOKEN'` when `OPS_API_TOKEN` is configured.

Section 4 Lark sync:

```bash
curl -X POST http://127.0.0.1:8787/api/recommendations/REC-0001/action \
  -H 'Content-Type: application/json' \
  -d '{"action":"sync_to_lark","actor":"operator","comment":"Route approved recommendation outward."}'
```

`sync_to_lark` only works after local approval. By default it uses `LARK_SYNC_MODE=dry_run`, records `external_sync_status=dry_run_synced`, and writes an audit event without changing Lark. Set `LARK_SYNC_MODE=live` to enable the real Lark CLI adapter.

Live Lark sync requires all of these env vars:

```bash
LARK_CLI=/Users/tristan/.npm-global/bin/lark-cli
LARK_BASE_TOKEN=your_base_token
LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID=your_table_id
```

The server reports missing live config at startup and through `GET /api/status`.

Section 5 n8n routing:

```bash
N8N_WEBHOOK_URL=http://127.0.0.1:5678/webhook/approved-recommendation PORT=8787 python3 webui/server.py

curl -X POST http://127.0.0.1:8787/api/recommendations/REC-0001/action \
  -H 'Content-Type: application/json' \
  -d '{"action":"route_to_n8n","actor":"operator","comment":"Route approved recommendation to n8n."}'
```

`route_to_n8n` only works after local approval and only when `N8N_WEBHOOK_URL` is configured. It records separate `n8n_routing_status` and audit events, and the LLM planner is not allowed to trigger it directly.

For a reproducible local adapter demo without real n8n:

```bash
python3 scripts/run_agent_demo.py --with-mock-n8n
```
