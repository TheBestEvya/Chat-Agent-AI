// The clinic's admin dashboard: metrics + activity table, refreshed every 30 seconds
// (and right away when the tab becomes visible again).
// Click a row to see the patient's original message, the agent's reply and the raw JSON.

import { getActivity, getStats } from "./api.js";
import { byId, el } from "./dom.js";
import type { ActionStatus, ActivityRow, Stats } from "./types.js";

const REFRESH_MS = 30_000;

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
}

// Day/month and 24-hour time, in the viewer's time zone (same style as the Details column).
function formatTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function detailsRow(row: ActivityRow): HTMLTableRowElement {
  const block = (title: string, text: string, className = "") =>
    el("div", { className: "detail-block" },
      el("h4", { text: title }),
      el("pre", { className, text, dir: "auto" }));

  return el("tr", { className: "details" },
    Object.assign(el("td", {},
      el("div", { className: "detail-grid" },
        block("Patient's request", row.request ?? "(not from a chat message)"),
        block("Agent's reply", row.reply ?? "(no reply recorded)"),
        block("Sent to the tool", JSON.stringify(row.params, null, 2), "json"),
        block(`Tool result · ${row.duration_ms} ms`, JSON.stringify(row.result, null, 2), "json"))),
      { colSpan: 5 }));
}

function activityRow(row: ActivityRow, isNew: boolean): HTMLTableRowElement {
  const status = el("span", { className: `badge ${row.status}`, text: STATUS_LABELS[row.status] });
  const tr = el("tr", { className: `activity${isNew ? " new" : ""}`, title: "Click for details" },
    el("td", { text: formatTime(row.created_at) }),
    el("td", { text: ACTION_LABELS[row.action_type] ?? row.action_type }),
    el("td", {}, status, row.reason ? el("small", { className: "reason", text: row.reason }) : null),
    el("td", { text: row.details, dir: "auto" }),
    el("td", { className: "request", text: row.request ?? "—", dir: "auto" }));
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
      Object.assign(el("td", { className: "empty", text: "No actions yet. Send a message in the chat." }),
        { colSpan: 5 })));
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
