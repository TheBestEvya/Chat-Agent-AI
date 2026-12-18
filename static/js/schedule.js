// The clinic's calendar for the admin: every slot of one day, who it's booked for.
// Filters: day, doctor, free/booked. Refreshes every 30 seconds, like the dashboard.
import { getDoctors, getSchedule } from "./api.js";
import { byId, el } from "./dom.js";
const REFRESH_MS = 30000;
const dayInput = byId("filter-date");
const doctorSelect = byId("filter-doctor");
const statusSelect = byId("filter-status");
const tableBody = byId("schedule-body");
const summary = byId("schedule-summary");
const errorBanner = byId("error-banner");
// YYYY-MM-DD of a local date (toISOString would shift it to UTC).
function isoDay(day) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}
function shiftDay(days) {
    const day = new Date(`${dayInput.value}T12:00`);
    day.setDate(day.getDate() + days);
    dayInput.value = isoDay(day);
    void refresh();
}
function filters() {
    return {
        date: dayInput.value || undefined,
        doctor_id: doctorSelect.value ? Number(doctorSelect.value) : undefined,
        status: (statusSelect.value || undefined),
    };
}
function render(rows) {
    const booked = rows.filter((row) => row.status === "booked").length;
    summary.textContent = `${rows.length} slots · ${booked} booked · ${rows.length - booked} free`;
    if (rows.length === 0) {
        tableBody.replaceChildren(el("tr", {}, Object.assign(el("td", { className: "empty", text: "No slots for these filters (the clinic is closed Friday and Saturday)." }), { colSpan: 5 })));
        return;
    }
    tableBody.replaceChildren(...rows.map((row) => el("tr", { className: row.status }, el("td", { text: `${row.start_time.slice(11, 16)}–${row.end_time.slice(11, 16)}` }), el("td", {}, row.doctor, el("small", { className: "reason", text: row.specialty })), el("td", {}, el("span", { className: `badge ${row.status}`, text: row.status === "booked" ? "Booked" : "Free" })), el("td", { text: row.patient_name ?? "—", dir: "auto" }), el("td", { text: row.patient_phone ?? "" }))));
}
async function refresh() {
    try {
        render(await getSchedule(filters()));
        errorBanner.hidden = true;
    }
    catch (error) {
        errorBanner.hidden = false;
        errorBanner.textContent = `Can't load the schedule: ${error.message}. Retrying…`;
    }
}
async function poll() {
    if (!document.hidden)
        await refresh();
    setTimeout(() => void poll(), REFRESH_MS);
}
async function start() {
    dayInput.value = isoDay(new Date());
    try {
        for (const doctor of await getDoctors()) {
            doctorSelect.append(Object.assign(el("option", { text: `${doctor.full_name} (${doctor.specialty})` }), { value: String(doctor.id) }));
        }
    }
    catch {
        // the schedule still loads; only the doctor filter stays empty
    }
    for (const control of [dayInput, doctorSelect, statusSelect]) {
        control.addEventListener("change", () => void refresh());
    }
    byId("prev-day").addEventListener("click", () => shiftDay(-1));
    byId("next-day").addEventListener("click", () => shiftDay(1));
    byId("today").addEventListener("click", () => { dayInput.value = isoDay(new Date()); void refresh(); });
    document.addEventListener("visibilitychange", () => { if (!document.hidden)
        void refresh(); });
    void poll();
}
void start();
