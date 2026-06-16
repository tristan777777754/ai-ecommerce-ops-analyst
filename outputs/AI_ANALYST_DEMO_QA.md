# AI Analyst Demo Q&A

Use this script to demo the AI E-commerce Ops Analyst after the ontology, `BusinessRecommendation` action layer, local workflow tools, read-only planners, Section 4 Lark sync adapter, Section 5 n8n adapter, and Section 6 proactive action planning are built.

Current portfolio milestone:

```text
Milestone: Proactive Local-First AI Ops Agent Demo With External Routing Adapters
```

Short demo story:

```text
The agent can proactively review the recommendation portfolio, propose a prioritized action plan from read-only evidence, explain tradeoffs, update local workflow state only after explicit human approval, create follow-up tasks, write an auditable action log, and route approved recommendations through optional Lark or n8n adapters.
```

## 0. Milestone Demo Runbook

Use this flow for a concise portfolio walkthrough:

```text
1. Start the server:
   PORT=8798 python3 webui/server.py
2. Open:
   http://127.0.0.1:8798
3. Click Reset Demo State.
4. Ask "Review my recommendations and tell me what I should do next."
5. Point out:
   Mode = Proactive Agent Planner
   Plan = list_recommendations + get_action_audit_log + lookup selected candidates
   Tools executed are read-only
   Mutation executed = no
   Human approval required = yes
6. Ask "Help me decide whether REC-0001 is worth approving."
7. Point out:
   Mode = LLM Tool Planner
   Plan = lookup_recommendation REC-0001 + get_action_audit_log REC-0001
   Tools executed = lookup_recommendation: success + get_action_audit_log: success
   Mutation executed = no
   Human approval required = yes
8. Ask "Run an agent loop to decide my next best action."
9. Point out:
   Mode = Read-Only Multi-Step Agent Loop
   Goal, plan, observations, and revised recommendation are visible
   Mutation executed = no
   Human approval required = yes
10. Ask "Approve REC-0001."
11. Point out:
   Mode = Local Tool
   Tool used = approve_recommendation
   State change = proposed -> approved
   Audit event = written
12. Ask "Sync REC-0001 to Lark."
13. Point out:
   Mode = Local Tool
   Tool used = sync_to_lark
   Sync status = dry_run_synced
   Sync mode = dry_run
   Audit event = written
   No real Lark write occurred.
14. Ask "Show audit log."
15. Point out the approval and sync event trail.
```

Key line to say:

```text
The agent can recommend what should happen next, but only explicit operator commands can mutate workflow state or route approved recommendations outward.
```

## 1. What should I do this week?

Expected answer:

```text
This week I would focus on customer winback, seller risk, and review/delivery risk.

1. Create a winback campaign for the Dormant High Value segment.
   Evidence: 14,771 customers, 4,605,388.98 historical revenue, 29.26% revenue share, average recency 399.3 days.
   Action: CreateCustomerWinbackCampaign.
   Status: proposed.

2. Review the highest-risk sellers before routing more high-value orders through them.
   Example: seller 1ca7077d890b907f89be8c954a02686a has 115 orders, 13,341.57 revenue, 64.96% low-review rate, and reliability score 55.5.
   Action: DeprioritizeRiskySeller.
   Status: proposed.

3. Investigate product categories with elevated low-review rates before promoting them.
   Example: office_furniture has 1,273 orders, 273,960.70 revenue, 26.02% low-review rate, and average review score 3.49.
   Action: InvestigateLowReviewProductCategory.
   Status: proposed.

These are proposed actions for human review, not executed actions.
```

## 2. Which sellers should I investigate first?

Expected answer:

```text
Start with sellers that combine meaningful order volume, revenue impact, and poor customer experience signals.

1. Seller 1ca7077d890b907f89be8c954a02686a
   Evidence: 115 orders, 13,341.57 revenue, 64.96% low-review rate, 13.87% late-delivery rate, reliability score 55.5.
   Recommended action: DeprioritizeRiskySeller.

2. Seller 54965bbe3e4f07ae045b90b0b8541f52
   Evidence: 78 orders, 10,961.30 revenue, 30.23% late-delivery rate, 43.02% low-review rate, reliability score 61.7.
   Recommended action: DeprioritizeRiskySeller.

3. Seller ad781527c93d00d89a11eecd9dcad7c1
   Evidence: 44 orders, 6,899.57 revenue, 27.27% late-delivery rate, 40.91% low-review rate, reliability score 64.7.
   Recommended action: InvestigateSeller.

The data does not prove these sellers caused dissatisfaction, but they are associated with enough risk to justify review.
```

## 3. Which customers should I win back?

Expected answer:

```text
Use a two-level winback strategy.

First, create a campaign for the Dormant High Value segment:
- 14,771 customers.
- 4,605,388.98 historical revenue.
- 29.26% revenue share.
- Average recency: 399.3 days.

Then prioritize individual customers by monetary value and recency.
Top examples:
- Customer 0a0a92112bd4c708ca5fde585afaa872: 13,664.08 monetary value, 339 recency days.
- Customer da122df9eeddfedc1dc1f5349a1a690c: 7,571.63 monetary value, 520 recency days.
- Customer dc4802a71eae9be1dd28f5d788ceb526: 6,929.31 monetary value, 568 recency days.

Recommended actions: CreateCustomerWinbackCampaign and SendReactivationOffer.
Status: proposed.
```

## 4. Which categories should I promote?

Expected answer:

```text
Promote categories that are revenue-critical and stay below the review-risk threshold.

1. health_beauty
   Evidence: 1,258,681.34 revenue, 9.26% revenue share, 13.64% low-review rate.
   Action: PromoteHighRevenueCategory.

2. sports_leisure
   Evidence: 988,048.97 revenue, 7.27% revenue share, 14.51% low-review rate.
   Action: PromoteHighRevenueCategory.

3. cool_stuff
   Evidence: 635,290.85 revenue, 4.67% revenue share, 13.04% low-review rate.
   Action: PromoteHighRevenueCategory.

Do not blindly promote categories with high dissatisfaction. Those should go through review-risk investigation first.
```

## 5. Which categories should I investigate before promotion?

Expected answer:

```text
Investigate categories with enough volume and elevated low-review rates.

1. office_furniture
   Evidence: 1,273 orders, 273,960.70 revenue, 26.02% low-review rate, average review score 3.49.
   Action: InvestigateLowReviewProductCategory.

2. fashion_male_clothing
   Evidence: 112 orders, 10,797.82 revenue, 28.03% low-review rate.
   Action: InvestigateLowReviewProductCategory.

3. fixed_telephony
   Evidence: 217 orders, 59,583.00 revenue, 25.38% low-review rate.
   Action: InvestigateLowReviewProductCategory.

The issue may be product quality, fulfillment, expectation mismatch, or delivery. The current data supports investigation, not a causal claim.
```

## 6. Which regions have delivery risk?

Expected answer:

```text
The delivery-risk watchlist is concentrated in a few customer states.

1. MA
   Evidence: 747 orders, 152,523.02 revenue, 16.73% late-delivery rate.
   Action: MonitorDeliveryRisk.

2. AL
   Evidence: 413 orders, 96,962.06 revenue, 20.58% late-delivery rate.
   Action: MonitorDeliveryRisk.

3. SE
   Evidence: 350 orders, 75,246.25 revenue, 14.57% late-delivery rate.
   Action: MonitorDeliveryRisk.

The next step is to compare seller origin, category mix, and delivery promise accuracy before changing delivery commitments.
```

## 7. Why did you recommend this seller?

Example user question:

```text
Why did you recommend seller 1ca7077d890b907f89be8c954a02686a?
```

Expected answer:

```text
I recommended seller 1ca7077d890b907f89be8c954a02686a because it meets the seller risk trigger.

Evidence:
- Orders: 115
- Revenue: 13,341.57
- Low-review rate: 64.96%
- Late-delivery rate: 13.87%
- Seller reliability score: 55.5

Recommended action: DeprioritizeRiskySeller.
Status: proposed.

The data does not prove the seller caused the dissatisfaction, but the seller is associated with enough negative customer experience to justify review before routing additional high-value demand through it.
```

## 8. Can you execute these actions?

Expected answer:

```text
No. In the first version, I can operate the recommendation workflow, but I cannot execute real business operations.

I can look up recommendations, approve or reject proposed actions, create local follow-up tasks, and write audit events.

I cannot send coupons, suspend sellers, change delivery promises, alter listings, or spend ad budget.
```

## 9. Approve a recommendation

Example user question:

```text
Approve REC-0001
```

Expected answer:

```text
Bottom line: REC-0001 is now approved in local agent state.

Why it matters:
- REC-0001 is still a workflow approval, not real-world execution.
- The recommendation list should show status = approved.
- An audit event was written with actor, action, previous status, new status, timestamp, and comment.

Recommended next step:
- Create a follow-up task or optionally sync this state to Lark.
```

Expected UI behavior:

```text
The Recommendations panel updates REC-0001 from proposed to approved.
The Audit Trail panel shows an approve event:
proposed -> approved.
```

## 10. Create a follow-up task

Example user question:

```text
Create a task for REC-0001
```

Expected answer:

```text
Bottom line: Created TASK-0001 for REC-0001.

Why it matters:
- The task is linked to the recommendation.
- Recommendation status remains approved or proposed depending on the current local state.
- An audit event was written.

Recommended next step:
- Use the audit log panel to verify the action history.
```

Expected UI behavior:

```text
The recommendation keeps its current status.
The Audit Trail panel shows a create_task event with task_id.
```

## 11. Show audit log

Example user question:

```text
Show audit log
```

Expected answer:

```text
Bottom line: Here are the latest local agent audit events.

Why it matters:
- Each event includes timestamp, actor, action, recommendation ID, previous status, new status, and comment.
- This proves the agent operated workflow state instead of only producing text.

Recommended next step:
- Inspect a specific recommendation ID or route an approved recommendation into an optional external adapter.
```

## 12. Section 2: Tool Call Trace And Routing

Use this short path when demoing the upgraded agentic behavior:

```text
1. Reset Demo State.
2. Ask "What should I do this week?"
3. Point out Tool Call Trace:
   Mode = Local Tool
   Tool used = list_recommendations
   Source = business_recommendations.csv + recommendation_state.json
4. Ask "Approve REC-0001"
5. Point out Tool Call Trace:
   Mode = Local Tool
   Tool used = approve_recommendation
   State change = proposed -> approved
   Audit event = written
6. Ask "Show audit log"
7. Point out Tool Call Trace:
   Tool used = get_action_audit_log
   Source = action_audit_log.jsonl
8. Ask "What are the risks of approving REC-0001?"
9. In the Section 3 build, point out Agent Plan / Tool Execution Trace:
   Mode = LLM Tool Planner
   Tools executed = lookup_recommendation + get_action_audit_log
   Mutation executed = no
   Human approval required = yes
```

Demo explanation:

```text
Fast answers are deterministic local tool calls. The trace panel makes that visible, so the demo does not look like fake instant LLM reasoning. In the Section 3 build, open-ended recommendation decision questions route through the read-only planner when credentials are configured, with deterministic planner fallback available offline.
```

## 13. Section 3: LLM Tool Planner And Function Calling

Use this path when demoing the planner upgrade:

```text
1. Reset Demo State.
2. Ask "Help me decide whether REC-0001 is worth approving."
3. Point out Agent Plan / Tool Execution Trace:
   Mode = LLM Tool Planner
   Plan = lookup_recommendation REC-0001 + get_action_audit_log REC-0001
   Tools executed = lookup_recommendation: success + get_action_audit_log: success
   Mutation executed = no
   Human approval required = yes
4. Point out the recommendation status is still proposed.
5. Ask "Approve REC-0001."
6. Point out explicit human approval triggered the mutation:
   Mode = Local Tool
   Tool used = approve_recommendation
   State change = proposed -> approved
   Audit event = written
7. Ask "Show audit log."
8. Point out the approval event is now visible.
```

Demo explanation:

```text
Section 3 upgrades the agent from deterministic routing to tool planning. The LLM can choose safe read-only tools for analysis, but local code still prevents mutations unless the operator gives an explicit approval, rejection, task, or sync command.
```

## 14. Section 4: External Workflow Adapter For Lark Sync

Use this path when demoing the external workflow boundary:

```text
1. Reset Demo State.
2. Confirm REC-0001 shows:
   Status = proposed
   Lark = not_synced
   Sync button = disabled
3. Ask "Approve REC-0001."
4. Confirm REC-0001 shows:
   Status = approved
   Lark = not_synced
   Sync button = enabled
5. Ask "Sync REC-0001 to Lark."
6. Point out Tool Call Trace:
   Mode = Local Tool
   Tool used = sync_to_lark
   Sync status = dry_run_synced
   Sync mode = dry_run
   Audit event = written
7. Ask "Show audit log."
8. Point out the audit trail now contains both:
   approve REC-0001
   sync_to_lark REC-0001
```

Demo explanation:

```text
Section 4 adds an external workflow adapter boundary. Local approval is still separate from external routing: approved means the operator accepted the recommendation locally, while Lark sync status shows whether it was routed outward. The default dry-run mode makes the portfolio demo safe because it records sync state and audit history without writing to a real Lark Base.
```

Section 4 pairs with Section 5: Lark sync and n8n routing are both optional external adapters. The local approval state and audit log remain the source of truth.

## 15. Section 5: n8n Webhook Adapter For Approved Recommendation Routing

Use this path when demoing optional n8n routing:

```text
1. Start the demo without N8N_WEBHOOK_URL.
2. Reset Demo State.
3. Confirm REC-0001 shows:
   Status = proposed
   n8n = not_routed
   n8n button = disabled
4. Ask "Approve REC-0001."
5. Confirm REC-0001 shows:
   Status = approved
   n8n = not_routed
   n8n button still disabled because no webhook URL is configured
6. Restart with N8N_WEBHOOK_URL pointing at a local mock webhook or n8n webhook.
7. Ask "Route REC-0001 to n8n."
8. Point out Tool Call Trace:
   Mode = Local Tool
   Tool used = route_to_n8n
   n8n routing = routed
   n8n response = 202 or 200
   Audit event = written
9. Ask "Should I route REC-0001 to n8n?"
10. Point out the planner can advise but does not mutate:
   Mode = LLM Tool Planner
   Mutation executed = no
   Human approval required = yes
11. Ask "Show audit log."
12. Point out the audit trail now contains:
   approve REC-0001
   route_to_n8n REC-0001
```

Demo explanation:

```text
Section 5 adds a second external adapter after Lark. n8n routing is optional infrastructure, disabled by default, approval-gated, and triggered only by explicit operator commands or UI actions. The LLM planner remains read-only and cannot send webhook requests.
```

Failure-path note:

```text
If the webhook returns an error or cannot be reached, the agent records n8n_routing_status=failed and writes a route_to_n8n_failed audit event while preserving the approved local workflow state.
```

## 16. Section 6: Proactive Recommendation Review And Action Planning

Use this path when demoing the proactive analyst behavior:

```text
1. Reset Demo State.
2. Ask "Review my recommendations and tell me what I should do next."
3. Point out Agent Plan / Tool Execution Trace:
   Mode = Proactive Agent Planner
   Plan = list_recommendations + get_action_audit_log + lookup selected candidates
   Tools executed = list_recommendations: success + get_action_audit_log: success + lookup_recommendation: success
   Mutation executed = no
   Human approval required = yes
4. Point out the response includes a prioritized action plan with recommendation_id, suggested_action, priority, reason, risk_or_blocker, evidence_summary, and requires_human_confirmation.
5. Ask "Approve REC-0001."
6. Point out explicit human approval triggered the mutation:
   Mode = Local Tool
   Tool used = approve_recommendation
   State change = proposed -> approved
   Audit event = written
7. Ask "Show audit log."
8. Point out the proactive review did not create an audit event, while the explicit approval did.
```

Demo explanation:

```text
Section 6 makes the console feel like a proactive operations analyst instead of only a command router. The agent reviews the portfolio, workflow state, and audit history, then recommends what to do next without executing approvals, tasks, Lark syncs, or n8n routes.
```
