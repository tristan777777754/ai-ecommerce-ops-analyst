const messagesEl = document.querySelector("#messages");
const form = document.querySelector("#chatForm");
const input = document.querySelector("#messageInput");
const sendButton = document.querySelector("#sendButton");
const clearButton = document.querySelector("#clearChat");
const statusDot = document.querySelector("#statusDot");
const modelName = document.querySelector("#modelName");
const kpiTotal = document.querySelector("#kpiTotal");
const kpiProposed = document.querySelector("#kpiProposed");
const kpiApproved = document.querySelector("#kpiApproved");
const kpiRejected = document.querySelector("#kpiRejected");
const kpiSynced = document.querySelector("#kpiSynced");
const kpiN8nRouted = document.querySelector("#kpiN8nRouted");
const recommendationList = document.querySelector("#recommendationList");
const auditLog = document.querySelector("#auditLog");
const refreshAgentState = document.querySelector("#refreshAgentState");
const resetDemoState = document.querySelector("#resetDemoState");

let history = [];
let n8nWebhookConfigured = false;
let apiToken = sessionStorage.getItem("opsApiToken") || "";

async function apiFetch(url, options = {}, allowPrompt = true) {
  const headers = new Headers(options.headers || {});
  if (apiToken) headers.set("Authorization", `Bearer ${apiToken}`);
  const response = await fetch(url, { ...options, headers });
  if (response.status !== 401 || !allowPrompt) return response;

  const supplied = window.prompt("This API requires an access token:");
  if (!supplied) return response;
  apiToken = supplied.trim();
  sessionStorage.setItem("opsApiToken", apiToken);
  return apiFetch(url, options, false);
}

function addMessage(role, content, trace = null) {
  const article = document.createElement("article");
  article.className = `message ${role}`;

  const avatar = document.createElement("div");
  avatar.className = "avatar";
  avatar.textContent = role === "user" ? "YOU" : "AI";

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.innerHTML = renderText(content);
  if (role === "assistant" && trace) {
    bubble.append(renderTrace(trace));
  }

  article.append(avatar, bubble);
  messagesEl.append(article);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function renderText(text) {
  const escaped = escapeHtml(text);
  return escaped
    .replace(/^### (.*)$/gm, "<h3>$1</h3>")
    .replace(/^## (.*)$/gm, "<h2>$1</h2>")
    .replace(/^# (.*)$/gm, "<h2>$1</h2>")
    .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
    .replace(/\n/g, "<br>");
}

function formatTraceValue(value) {
  if (Array.isArray(value)) {
    return value
      .map((item, index) => {
        if (typeof item === "object" && item !== null) {
          const name = item.name || item.tool || `step ${index + 1}`;
          const status = item.status ? `: ${item.status}` : "";
          return `${name}${status}`;
        }
        return `${index + 1}. ${item}`;
      })
      .join("\n");
  }
  if (typeof value === "object" && value !== null) {
    return JSON.stringify(value);
  }
  return String(value);
}

function renderTrace(trace) {
  const panel = document.createElement("div");
  panel.className = "tool-trace";

  const rows = [];
  if (trace.mode) rows.push(["Mode", trace.mode]);
  if (trace.tool_used) rows.push(["Tool used", trace.tool_used]);
  if (trace.model) rows.push(["Model", trace.model]);
  if (trace.goal) rows.push(["Goal", trace.goal]);
  if (trace.plan?.length) rows.push(["Plan", trace.plan]);
  if (trace.tools_executed?.length) rows.push(["Tools executed", trace.tools_executed]);
  if (trace.observations?.length) rows.push(["Observations", trace.observations]);
  if (trace.revision) rows.push(["Revision", trace.revision]);
  if (trace.state_change) rows.push(["State change", trace.state_change]);
  if (trace.audit_event) rows.push(["Audit event", trace.audit_event]);
  if (trace.external_sync_provider) rows.push(["External sync", trace.external_sync_provider]);
  if (trace.external_sync_status) rows.push(["Sync status", trace.external_sync_status]);
  if (trace.external_sync_mode) rows.push(["Sync mode", trace.external_sync_mode]);
  if (trace.external_record_id) rows.push(["External record", trace.external_record_id]);
  if (trace.n8n_routing_status) rows.push(["n8n routing", trace.n8n_routing_status]);
  if (trace.n8n_response_status) rows.push(["n8n response", trace.n8n_response_status]);
  if (trace.mutation_executed) rows.push(["Mutation executed", trace.mutation_executed]);
  if (trace.human_approval_required) rows.push(["Human approval required", trace.human_approval_required]);
  if (trace.sources?.length) rows.push(["Source", trace.sources.join(" + ")]);
  if (trace.context) rows.push(["Context", trace.context]);
  if (trace.planner_fallback) rows.push(["Planner fallback", trace.planner_fallback]);

  panel.innerHTML = `
    <div class="trace-title">${trace.mode?.includes("Planner") ? "Agent Plan / Tool Execution Trace" : "Tool Call Trace"}</div>
    <dl>
      ${rows
        .map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(formatTraceValue(value))}</dd></div>`)
        .join("")}
    </dl>
  `;
  return panel;
}

async function refreshStatus() {
  try {
    const response = await apiFetch("/api/status");
    const data = await response.json();
    statusDot.className = `status-dot ${data.has_api_key ? "ok" : "warn"}`;
    const larkMode = data.lark?.mode || "dry_run";
    const larkNote =
      larkMode === "live" && !data.lark?.live_ready
        ? `; Lark live missing ${data.lark?.missing?.join(", ") || "config"}`
        : `; Lark ${larkMode}`;
    modelName.textContent = `Model: ${data.model}${data.has_api_key ? "" : " (missing API key)"}${larkNote}`;
    kpiTotal.textContent = data.recommendations ?? "--";
    kpiProposed.textContent = data.proposed ?? "--";
    kpiApproved.textContent = data.approved ?? "--";
    kpiRejected.textContent = data.rejected ?? "--";
    kpiSynced.textContent = data.externally_synced ?? "--";
    kpiN8nRouted.textContent = data.n8n_routed ?? "--";
    n8nWebhookConfigured = Boolean(data.n8n_webhook_configured);
  } catch {
    statusDot.className = "status-dot warn";
    modelName.textContent = "Model: status unavailable";
    n8nWebhookConfigured = false;
  }
}

function statusClass(status) {
  return `status-chip ${String(status || "proposed").toLowerCase()}`;
}

function syncClass(status) {
  return `sync-chip ${String(status || "not_synced").toLowerCase()}`;
}

function n8nClass(status) {
  return `n8n-chip ${String(status || "not_routed").toLowerCase()}`;
}

function renderRecommendation(record) {
  const id = escapeHtml(record.recommendation_id || "");
  const target = escapeHtml(`${record.target_type || ""}:${record.target_id || ""}`);
  const action = escapeHtml(record.action_type || "");
  const evidence = escapeHtml(record.evidence_summary || "Evidence available in source record.");
  const status = escapeHtml(record.status || "proposed");
  const syncStatus = escapeHtml(record.external_sync_status || "not_synced");
  const syncMode = escapeHtml(record.external_sync_mode || "dry_run");
  const syncDisabled = status !== "approved" ? "disabled" : "";
  const n8nStatus = escapeHtml(record.n8n_routing_status || "not_routed");
  const n8nDisabled = status !== "approved" || !n8nWebhookConfigured ? "disabled" : "";
  const priority = escapeHtml(record.priority || "");
  return `
    <article class="recommendation-item">
      <div class="recommendation-topline">
        <strong>${id}</strong>
        <div class="chip-row">
          <span class="${statusClass(status)}">${status}</span>
          <span class="${syncClass(syncStatus)}" title="Lark sync mode: ${syncMode}">Lark: ${syncStatus}</span>
          <span class="${n8nClass(n8nStatus)}" title="${n8nWebhookConfigured ? "n8n webhook configured" : "N8N_WEBHOOK_URL is not configured"}">n8n: ${n8nStatus}</span>
        </div>
      </div>
      <p class="recommendation-action">${action}</p>
      <p class="recommendation-target">${target}</p>
      <p class="recommendation-evidence">${evidence}</p>
      <div class="recommendation-meta">
        <span>${priority}</span>
        <span>${escapeHtml(record.source_view || "")}</span>
      </div>
      <div class="recommendation-actions">
        <button data-action="approve" data-id="${id}">Approve</button>
        <button data-action="reject" data-id="${id}">Reject</button>
        <button data-action="create_task" data-id="${id}">Task</button>
        <button data-action="sync_to_lark" data-id="${id}" ${syncDisabled}>Sync</button>
        <button data-action="route_to_n8n" data-id="${id}" ${n8nDisabled}>n8n</button>
      </div>
    </article>
  `;
}

function renderAuditEvent(event) {
  const action = escapeHtml(event.action || "");
  const id = escapeHtml(event.recommendation_id || "");
  const from = escapeHtml(event.previous_status || "");
  const to = escapeHtml(event.new_status || "");
  const actor = escapeHtml(event.actor || "");
  const timestamp = escapeHtml(event.timestamp || "");
  const comment = escapeHtml(event.comment || "");
  return `
    <article class="audit-event">
      <strong>${action} ${id}</strong>
      <span>${from} → ${to}</span>
      <small>${timestamp} · ${actor}</small>
      ${comment ? `<p>${comment}</p>` : ""}
    </article>
  `;
}

async function refreshRecommendations() {
  try {
    const response = await apiFetch("/api/recommendations?limit=12");
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || "Unable to load recommendations");
    recommendationList.innerHTML = data.recommendations.map(renderRecommendation).join("");
  } catch (error) {
    recommendationList.innerHTML = `<p class="empty-state">Error: ${escapeHtml(error.message)}</p>`;
  }
}

async function refreshAuditLog() {
  try {
    const response = await apiFetch("/api/audit-log?limit=12");
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || "Unable to load audit log");
    auditLog.innerHTML = data.audit_log.length
      ? data.audit_log.map(renderAuditEvent).join("")
      : `<p class="empty-state">No agent events yet. Approve, reject, or create a task to generate an audit trail.</p>`;
  } catch (error) {
    auditLog.innerHTML = `<p class="empty-state">Error: ${escapeHtml(error.message)}</p>`;
  }
}

async function refreshAgentPanels() {
  await refreshStatus();
  await Promise.all([refreshRecommendations(), refreshAuditLog()]);
}

async function runRecommendationAction(id, action) {
  const labels = {
    approve: "Approved from UI",
    reject: "Rejected from UI",
    create_task: "Follow-up task created from UI",
    sync_to_lark: "Route approved recommendation outward from UI",
    route_to_n8n: "Route approved recommendation to n8n from UI",
  };
  try {
    const response = await apiFetch(`/api/recommendations/${encodeURIComponent(id)}/action`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action,
        actor: "operator",
        owner: "operator",
        comment: labels[action] || "Updated from UI",
      }),
    });
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || "Action failed");
    const outcome =
      action === "create_task"
        ? "received a follow-up task"
        : action === "sync_to_lark"
          ? `has Lark sync status ${data.external_sync_status || data.recommendation?.external_sync_status || "updated"}`
        : action === "route_to_n8n"
          ? `has n8n routing status ${data.n8n_routing_status || data.recommendation?.n8n_routing_status || "updated"}`
        : action === "approve"
          ? "is now approved"
          : "is now rejected";
    addMessage(
      "assistant",
      `Bottom line: ${id} ${outcome}.\n\nRecommended next step:\n- Check the recommendation list and audit log panels for the updated local and external workflow state.`,
      data.trace
    );
  } catch (error) {
    addMessage("assistant", `Error: ${error.message}`);
  } finally {
    refreshAgentPanels();
  }
}

async function sendMessage(message) {
  addMessage("user", message);
  history.push({ role: "user", content: message });
  sendButton.disabled = true;
  sendButton.textContent = "Wait";

  try {
    const response = await apiFetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, history }),
    });
    const data = await response.json();
    if (!data.ok) {
      addMessage("assistant", `Error: ${data.error || "Unknown error"}`, data.trace);
      return;
    }
    addMessage("assistant", data.answer, data.trace);
    history.push({ role: "assistant", content: data.answer });
    refreshAgentPanels();
  } catch (error) {
    addMessage("assistant", `Error: ${error.message}`);
  } finally {
    sendButton.disabled = false;
    sendButton.textContent = "Send";
    input.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  sendMessage(message);
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
    form.requestSubmit();
  }
});

document.querySelectorAll(".prompt").forEach((button) => {
  button.addEventListener("click", () => {
    input.value = button.textContent.trim();
    form.requestSubmit();
  });
});

clearButton.addEventListener("click", () => {
  history = [];
  messagesEl.innerHTML = "";
  addMessage(
    "assistant",
    "Ask me what the marketplace manager should do this week, or approve a recommendation to see the local agent workflow update state and write an audit event."
  );
});

recommendationList.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  runRecommendationAction(button.dataset.id, button.dataset.action);
});

refreshAgentState.addEventListener("click", () => {
  refreshAgentPanels();
});

resetDemoState.addEventListener("click", async () => {
  const confirmed = window.confirm("Reset local demo state and clear the audit log?");
  if (!confirmed) return;
  resetDemoState.disabled = true;
  resetDemoState.textContent = "Resetting";
  try {
    const response = await apiFetch("/api/demo-state/reset", { method: "POST" });
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || "Reset failed");
    addMessage(
      "assistant",
      "Bottom line: Demo state has been reset.\n\nRecommended next step:\n- Start the workflow again with `What should I do this week?` or `Approve REC-0001`.",
      {
        mode: "Local Tool",
        tool_used: "reset_demo_state",
        state_change: "all recommendations return to proposed",
        audit_event: "cleared",
        sources: ["recommendation_state.json", "action_audit_log.jsonl"],
      }
    );
    refreshAgentPanels();
  } catch (error) {
    addMessage("assistant", `Error: ${error.message}`);
  } finally {
    resetDemoState.disabled = false;
    resetDemoState.textContent = "Reset Demo State";
  }
});

refreshAgentPanels();
