// The JSON the API sends and receives. Mirrors app/models.py (Stats, ActivityRow, Doctor,
// ScheduleEntry) and the
// ChatRequest / ChatResponse models in app/api/routes.py: change both sides together.

export type ActionStatus = "success" | "failed" | "needs_info" | "error";

export interface Stats {
  requests: number;
  completed_actions: number;
  failed_actions: number;
  needs_info_actions: number;
}

export interface ActivityRow {
  id: number;
  created_at: string; // ISO 8601, UTC
  action_type: string;
  status: ActionStatus;
  reason: string | null;
  details: string;
  request: string | null;
  reply: string | null;
  params: Record<string, unknown>;
  result: Record<string, unknown>;
  duration_ms: number;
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
