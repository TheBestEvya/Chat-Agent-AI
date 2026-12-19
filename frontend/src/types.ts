// The JSON the API sends and receives. Mirrors app/models.py (Stats, ActivityRow, Doctor,
// ActionEntry, Usage, ScheduleEntry) and the
// ChatRequest / ChatResponse models in app/api/routes.py: change both sides together.

export type ActionStatus = "success" | "failed" | "needs_info" | "error";

export interface Stats {
  requests: number;
  completed_actions: number;
  failed_actions: number;
  needs_info_actions: number;
  cost_usd: number;
  input_tokens: number; // cached ones included
  cache_read_tokens: number;
  output_tokens: number;
}

export interface ActionEntry {
  id: number;
  created_at: string; // ISO 8601, UTC
  action_type: string;
  status: ActionStatus;
  reason: string | null;
  details: string;
  params: Record<string, unknown>;
  result: Record<string, unknown>;
  duration_ms: number;
}

// Tokens and cost of the model calls made to answer one message.
export interface Usage {
  model: string;
  input_tokens: number; // cached ones included
  output_tokens: number; // thinking included
  cache_read_tokens: number;
  cache_write_tokens: number;
  cost_usd: number | null; // null when the model has no known price
}

// One patient message with the actions the agent ran for it (none for plain conversation).
export interface ActivityRow {
  id: number;
  created_at: string; // ISO 8601, UTC
  session_id: string;
  request: string;
  reply: string | null;
  actions: ActionEntry[];
  usage: Usage | null; // null until the reply is saved, or if the model call failed
}

export type SlotStatus = "free" | "booked";

export interface Doctor {
  id: number;
  full_name: string;
  specialty: string;
}

export interface ScheduleEntry {
  id: number;
  start_time: string; // clinic-local, YYYY-MM-DDTHH:MM
  end_time: string;
  status: SlotStatus;
  doctor_id: number;
  doctor: string;
  specialty: string;
  patient_name: string | null;
  patient_phone: string | null;
}

export interface ScheduleFilters {
  date?: string; // YYYY-MM-DD
  doctor_id?: number;
  status?: SlotStatus;
}

export interface ChatRequest {
  message: string;
  session_id: string | null;
}

export interface ChatResponse {
  session_id: string;
  reply: string;
}
