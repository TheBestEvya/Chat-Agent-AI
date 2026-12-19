// The clinic's admin dashboard: metrics + activity table, refreshed every 30 seconds
// (and right away when the tab becomes visible again).
// One row per patient message, every one of them, with the actions the agent ran for it.
// Click a row to see the full message, the agent's reply and each action's raw JSON.

import { getActivity, getStats } from "./api.js";
import { byId, el } from "./dom.js";
import type { ActionEntry, ActionStatus, ActivityRow, Stats, Usage } from "./types.js";

const REFRESH_MS = 30_000;
const COLUMNS = 6;

const ACTION_LABELS: Record<string, string> = {
  check_availability: "Check availability",
  schedule_appointment: "Schedule",
  re_schedule_request: "Reschedule",
};

const STATUS_LABELS: Record<ActionStatus, string> = {
  success: "Success",
  failed: "Failed",
  needs_info: "Needs info",
  error: "Error",
};

const tableBody = byId<HTMLTableSectionElement>("activity-body");
const lastUpdated = byId<HTMLSpanElement>("last-updated");
const errorBanner = byId<HTMLDivElement>("error-banner");

const expanded = new Set<number>(); // rows the user opened stay open across refreshes
let knownIds: Set<number> | null = null; // null until the first load, to highlight new rows
let lastSnapshot = "";
let lastRows: ActivityRow[] = [];

function renderStats(stats: Stats): void {
  byId("stat-requests").textContent = String(stats.requests);
  byId("stat-completed").textContent = String(stats.completed_actions);
  byId("stat-failed").textContent = String(stats.failed_actions);
  byId("stat-needs-info").textContent = String(stats.needs_info_actions);
  byId("stat-cost").textContent = formatCost(stats.cost_usd);
  byId("stat-cost-hint").textContent =
    `${formatTokens(stats.input_tokens)} in (${cachedPercent(stats.input_tokens, stats.cache_read_tokens)}` +
    ` cached) · ${formatTokens(stats.output_tokens)} out`;
}

// Fractions of a cent matter here: one message on a small model costs well under $0.01.
function formatCost(usd: number | null): string {
  if (usd === null) return "—";
  if (usd === 0) return "$0";
  return usd < 0.01 ? `$${usd.toFixed(4)}` : `$${usd.toFixed(3)}`;
}

function formatTokens(count: number): string {
  return count >= 1000 ? `${(count / 1000).toFixed(1)}k` : String(count);
}

function cachedPercent(input: number, cached: number): string {
  return input > 0 ? `${Math.round((cached / input) * 100)}%` : "0%";
}

// "$0.0123" over "4.1k in · 85% cached · 320 out".
function costCell(usage: Usage | null): HTMLTableCellElement {
  if (usage === null) return el("td", { className: "muted", text: "—" });
  return el("td", { className: "cost" },
    el("div", { text: formatCost(usage.cost_usd) }),
    el("small", { className: "muted",
                  text: `${formatTokens(usage.input_tokens)} in · ` +
                        `${cachedPercent(usage.input_tokens, usage.cache_read_tokens)} cached · ` +
                        `${formatTokens(usage.output_tokens)} out` }));
}

function usageText(usage: Usage): string {
  const uncached = usage.input_tokens - usage.cache_read_tokens - usage.cache_write_tokens;
  return [
    `Model:               ${usage.model}`,
    `Input tokens:        ${usage.input_tokens}`,
    `  read from cache:   ${usage.cache_read_tokens}`,
    `  written to cache:  ${usage.cache_write_tokens}`,
    `  not cached:        ${uncached}`,
    `Output tokens:       ${usage.output_tokens} (thinking included)`,
    `Cost:                ${usage.cost_usd === null ? "unknown price for this model" : `$${usage.cost_usd.toFixed(5)}`}`,
  ].join("\n");
}

// Day/month and 24-hour time, in the viewer's time zone (same style as the Details column).
function formatTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function actionLabel(action: ActionEntry): string {
  return ACTION_LABELS[action.action_type] ?? action.action_type;
}

// One block per action: "Schedule [Needs info] missing_fields", the tool's real name, and what
// the tool answered (its message), so the row shows the outcome without opening it.
function actionLine(action: ActionEntry): HTMLDivElement {
  const message = typeof action.result.message === "string" ? action.result.message : null;
  return el("div", { className: "action-item" },
    el("div", { className: "action-line" },
      el("span", { className: "action-name", text: actionLabel(action) }),
      el("span", { className: `badge ${action.status}`, text: STATUS_LABELS[action.status] }),
      action.reason ? el("small", { className: "reason", text: action.reason }) : null),
    el("code", { className: "tool-name", text: action.action_type }),
    message ? el("div", { className: "tool-message", text: `→ ${message}`, dir: "auto" }) : null);
}

function block(title: string, text: string, className = ""): HTMLDivElement {
  return el("div", { className: "detail-block" },
    el("h4", { text: title }),
    el("pre", { className, text, dir: "auto" }));
}

function detailsRow(row: ActivityRow): HTMLTableRowElement {
  const actionBlocks = row.actions.flatMap((action, index) => [
    el("h3", { className: "detail-action-title",
               text: `Action ${index + 1}: ${action.action_type} · ${STATUS_LABELS[action.status]}` }),
    el("div", { className: "detail-grid" },
      block("Sent to the tool", JSON.stringify(action.params, null, 2), "json"),
      block(`Tool result · ${action.duration_ms} ms`, JSON.stringify(action.result, null, 2), "json")),
  ]);

  return el("tr", { className: "details" },
    Object.assign(el("td", {},
      el("div", { className: "detail-grid" },
        block("Patient's request", row.request),
        block("Agent's reply", row.reply ?? "(no reply recorded)")),
      row.usage ? block("Model usage for this message", usageText(row.usage), "json") : null,
      el("p", { className: "muted small session", text: `Conversation ${row.session_id}` }),
      ...(actionBlocks.length > 0
        ? actionBlocks
        : [el("p", { className: "muted small", text: "The agent answered without running an action." })])),
      { colSpan: COLUMNS }));
}

function activityRow(row: ActivityRow, isNew: boolean): HTMLTableRowElement {
  const actions = row.actions.length > 0
    ? row.actions.map(actionLine)
    : [el("span", { className: "muted small", text: "No action" })];
  const details = row.actions
    .filter((action) => action.details && action.details !== "—")
    .map((action) => el("div", { text: action.details, dir: "auto" }));

  const tr = el("tr", { className: `activity${isNew ? " new" : ""}`, title: "Click for details" },
    el("td", { text: formatTime(row.created_at) }),
    el("td", { className: "request", text: row.request, dir: "auto" }),
    el("td", {}, ...actions),
    el("td", {}, ...(details.length > 0 ? details : ["—"])),
    el("td", { className: "request", text: row.reply ?? "—", dir: "auto" }),
    costCell(row.usage));
  tr.addEventListener("click", () => {
    if (expanded.has(row.id)) expanded.delete(row.id);
    else expanded.add(row.id);
    lastSnapshot = ""; // force a re-render with the rows already loaded
    renderActivity(lastRows);
  });
  return tr;
}

function renderActivity(rows: ActivityRow[]): void {
  const snapshot = JSON.stringify(rows);
  if (snapshot === lastSnapshot) return; // nothing changed: leave the table (and scroll) alone
  lastSnapshot = snapshot;
  lastRows = rows;

  if (rows.length === 0) {
    tableBody.replaceChildren(el("tr", {},
      Object.assign(el("td", { className: "empty", text: "No messages yet. Send one in the chat." }),
        { colSpan: COLUMNS })));
    knownIds = new Set();
    return;
  }

  const fresh = rows.flatMap((row) => {
    const tr = activityRow(row, knownIds !== null && !knownIds.has(row.id));
    return expanded.has(row.id) ? [tr, detailsRow(row)] : [tr];
  });
  tableBody.replaceChildren(...fresh);
  knownIds = new Set(rows.map((row) => row.id));
}

async function refresh(): Promise<void> {
  try {
    const [stats, rows] = await Promise.all([getStats(), getActivity(50)]);
    renderStats(stats);
    renderActivity(rows);
    errorBanner.hidden = true;
    lastUpdated.textContent = `Updated ${new Date().toLocaleTimeString()}`;
  } catch (error) {
    errorBanner.hidden = false;
    errorBanner.textContent = `Can't load the dashboard: ${(error as Error).message}. Retrying…`;
  }
}

// Poll: wait for each refresh to finish before scheduling the next, and pause in hidden tabs.
async function poll(): Promise<void> {
  if (!document.hidden) await refresh();
  setTimeout(() => void poll(), REFRESH_MS);
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) void refresh();
});

void poll();
