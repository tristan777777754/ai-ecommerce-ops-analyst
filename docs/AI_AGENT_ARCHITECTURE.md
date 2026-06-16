# AI Agent Architecture

## Summary

The AI E-commerce Ops Analyst is a local-first, tool-using operations agent. It combines deterministic analysis, ontology/action rules, an LLM-facing chat surface, local workflow state, human approval, and an append-only audit log.

The local demo does not require Lark or n8n credentials. Those systems are optional production adapters.

Current milestone:

```text
Milestone: Local-First Tool-Using AI Ops Agent Demo With Lark Sync Adapter
```

```text
Raw marketplace data
  -> analysis tables
  -> ontology objects and action rules
  -> BusinessRecommendation records
  -> local agent tools
  -> LLM read-only tool planner
  -> human approval / rejection / task creation
  -> audit log
  -> optional Lark or n8n sync
```

## Agent Role

The agent acts as an e-commerce operations analyst for a marketplace manager.

Its job is to answer:

> What should the marketplace manager do this week, and why?

The agent may:

- Explain recommendations with evidence.
- Prioritize proposed actions.
- Look up recommendation records.
- Plan safe read-only tool calls for open-ended analysis.
- Approve or reject recommendations after explicit operator intent.
- Create local follow-up tasks.
- Show audit history.
- Optionally sync local status to Lark Base.

The agent may not:

- Send real coupons.
- Suspend sellers.
- Change listings.
- Change delivery promises.
- Spend ad budget.
- Claim a business action was executed when only workflow state changed.

## Tools

The local tool layer lives in `webui/agent_tools.py`.

| Tool | Purpose | Mutates local state |
|---|---|---:|
| `lookup_recommendation(recommendation_id)` | Fetch one recommendation with evidence and current local status. | No |
| `list_recommendations(filters)` | List recommendations by status, target type, action type, or priority. | No |
| `approve_recommendation(recommendation_id, actor, comment)` | Change a proposed recommendation to approved. | Yes |
| `reject_recommendation(recommendation_id, actor, comment)` | Change a proposed or approved recommendation to rejected. | Yes |
| `create_followup_task(recommendation_id, owner, comment)` | Create a local task tied to a recommendation. | Yes |
| `get_action_audit_log(recommendation_id)` | Read audit events. | No |
| `sync_to_lark(recommendation_id)` | Approval-gated adapter that records or performs Lark Base sync. | Local state + optional external |
| `route_to_n8n(recommendation_id)` | Approval-gated webhook adapter for downstream n8n notifications or task orchestration. | Local state + optional external |

The chat endpoint routes explicit operational intents such as `Approve REC-0001` or `Show audit log` directly to these tools. Open-ended questions can still use the LLM with the latest local state snapshot included in context.

## LLM Tool Planner

Section 3 adds a planner mode for open-ended decision questions.

Planner examples:

```text
Help me decide whether REC-0001 is worth approving.
Should I approve REC-0001?
If budget is limited, what should I prioritize?
```

When `OPENAI_API_KEY` is configured, the server uses the OpenAI Responses API with function calling. The planner is only given these read-only tools:

```text
lookup_recommendation
list_recommendations
get_action_audit_log
```

Mutation tools are intentionally not exposed to the planner:

```text
approve_recommendation
reject_recommendation
create_followup_task
sync_to_lark
route_to_n8n
```

If the API key is missing or the planner request fails, the server falls back to a deterministic local planner that performs the same safe read-only pattern. This keeps the milestone demoable offline.

For recommendation-specific analysis, the expected plan is:

```text
1. lookup_recommendation REC-0001
2. get_action_audit_log REC-0001
3. reason over evidence, current local status, and audit history
4. suggest an action if useful, with human confirmation required
```

The UI renders this as an Agent Plan / Tool Execution Trace:

```text
Mode: LLM Tool Planner
Plan: lookup_recommendation + get_action_audit_log
Tools executed: success
Mutation executed: no
Human approval required: yes
```

## Read-Only Multi-Step Agent Loop

The demo also includes a deeper read-only loop for prompts such as:

```text
Run an agent loop to decide my next best action.
```

This loop follows:

```text
goal -> plan -> read-only tool calls -> observations -> revised recommendation -> final next step
```

It may call `list_recommendations`, `get_action_audit_log`, and `lookup_recommendation`, but it never calls mutation tools. Any approval, task creation, Lark sync, or n8n routing still requires an explicit operator command.

## Memory And State

Generated recommendations remain immutable:

```text
outputs/business_recommendations/business_recommendations.csv
```

Mutable local agent state is separated:

```text
outputs/agent_state/recommendation_state.json
outputs/agent_state/action_audit_log.jsonl
```

This split lets the analysis/recommendation builders rerun without destroying the local approval and task history.

Section 4 adds external sync metadata to the same local state record:

```text
external_sync_provider = lark
external_sync_status = not_synced | dry_run_synced | synced | failed
external_sync_mode = dry_run | live
```

Local approval and external sync are separate. `status=approved` means the operator approved the recommendation locally; `external_sync_status` says whether it has been routed outward.

Section 5 adds n8n routing metadata separately from Lark sync:

```text
n8n_routing_status = not_routed | routed | failed
last_n8n_route_attempt_at
last_n8n_routed_at
last_n8n_route_error
```

n8n routing is disabled unless `N8N_WEBHOOK_URL` is configured, and it is still blocked unless the recommendation is approved.

Live Lark sync requires env-only configuration:

```text
LARK_CLI
LARK_BASE_TOKEN
LARK_BUSINESS_RECOMMENDATIONS_TABLE_ID
```

The portfolio demo defaults to `LARK_SYNC_MODE=dry_run`, so no private Lark credential is needed.

## State Transitions

Allowed first-version statuses:

```text
proposed -> approved
proposed -> rejected
approved -> rejected
approved -> executed   (reserved for future downstream adapters)
proposed/approved -> expired   (reserved for future lifecycle logic)
```

Current local demo behavior:

- `approve` is allowed only from `proposed`.
- `reject` is allowed from `proposed` or `approved`.
- `create_task` keeps the recommendation status unchanged.
- `executed` and `expired` are treated as final statuses and cannot be changed locally.

## Approval Policy

All first-version business actions require human approval.

Approval means:

- The operator has accepted the recommendation for follow-up.
- Local recommendation status changes to `approved`.
- An audit event is written.

Approval does not mean:

- A coupon was sent.
- A seller was suspended.
- Budget was spent.
- A real operational system was changed.

Real execution requires a future CRM, marketplace, Lark, or n8n adapter.

## Demo Runbook

Use this flow for the current portfolio-ready milestone:

```text
1. Reset Demo State.
2. Ask "What should I do this week?"
3. Confirm the answer uses Local Tool mode and list_recommendations.
4. Ask "Help me decide whether REC-0001 is worth approving."
5. Confirm the planner used only read-only tools and Mutation executed = no.
6. Ask "Approve REC-0001."
7. Confirm the explicit command changed local state from proposed to approved.
8. Ask "Sync REC-0001 to Lark."
9. Confirm the default dry-run adapter records external_sync_status=dry_run_synced without a real Lark write.
10. Ask "Show audit log."
11. Confirm the approval and sync events are present.
```

## Audit Schema

Each mutating tool writes one JSONL event:

```json
{
  "timestamp": "2026-06-09T10:00:00Z",
  "actor": "operator",
  "action": "approve",
  "recommendation_id": "REC-0001",
  "previous_status": "proposed",
  "new_status": "approved",
  "comment": "Approved from chat."
}
```

Task events also include `task_id`.

## API Surface

Local web UI endpoints:

- `POST /api/chat`
- `GET /api/status`
- `GET /api/recommendations`
- `GET /api/recommendations/<recommendation_id>`
- `POST /api/recommendations/<recommendation_id>/action`
- `GET /api/audit-log`
- `POST /api/demo-state/reset`

Action request body:

```json
{
  "action": "approve",
  "actor": "operator",
  "comment": "Approved for seller review."
}
```

Supported actions:

- `approve`
- `reject`
- `create_task`
- `sync_to_lark`
- `route_to_n8n`

## Failure Modes

The agent fails closed:

- Unknown recommendation IDs return an error and do not write state.
- Invalid state transitions are blocked.
- `sync_to_lark` is blocked unless the recommendation is already approved.
- Dry-run Lark sync does not require credentials and writes only local sync state.
- Live Lark sync failures record `external_sync_status=failed` and an audit event.
- `route_to_n8n` is blocked unless the recommendation is already approved and `N8N_WEBHOOK_URL` is configured.
- n8n webhook failures record `n8n_routing_status=failed` and an audit event.
- Local recommendations can still be reviewed and acted on when OpenAI API credentials are missing.
- Planner failures fall back to deterministic read-only planning.
- Every state mutation must write an audit event before being presented as successful.

## Portfolio Talking Points

- The LLM planner is not trusted with mutations. It can only operate approved read-only tools and must respect action guardrails.
- Generated analytics and mutable workflow state are intentionally separated.
- Human approval is a first-class part of the agent design, not a UI afterthought.
- The local demo is reproducible; external systems are adapters.
- The UI makes agent behavior explainable with visible mode, plan, tool execution, state-change, and audit fields.
