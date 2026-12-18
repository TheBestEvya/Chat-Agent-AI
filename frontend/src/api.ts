// Calls to the backend. The pages are served by the same FastAPI app, so paths are relative.

import type {
  ActivityRow, ChatRequest, ChatResponse, Doctor, ScheduleEntry, ScheduleFilters, Stats,
} from "./types.js";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
        message = body.detail; // FastAPI puts the error text in "detail"
      }
    } catch {
      // not JSON: keep the status line
    }
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as T;
}

export function sendMessage(body: ChatRequest): Promise<ChatResponse> {
  return request<ChatResponse>("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getStats(): Promise<Stats> {
  return request<Stats>("/api/stats");
}

export function getActivity(limit = 50): Promise<ActivityRow[]> {
  return request<ActivityRow[]>(`/api/activity?limit=${limit}`);
}

export function getDoctors(): Promise<Doctor[]> {
  return request<Doctor[]>("/api/doctors");
}

export function getSchedule(filters: ScheduleFilters): Promise<ScheduleEntry[]> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  return request<ScheduleEntry[]>(`/api/schedule?${query}`);
}
