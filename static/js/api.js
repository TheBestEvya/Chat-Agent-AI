// Calls to the backend. The pages are served by the same FastAPI app, so paths are relative.
export class ApiError extends Error {
    constructor(message, status) {
        super(message);
        this.status = status;
    }
}
async function request(path, init) {
    const response = await fetch(path, init);
    if (!response.ok) {
        let message = `${response.status} ${response.statusText}`;
        try {
            const body = await response.json();
            if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
                message = body.detail; // FastAPI puts the error text in "detail"
            }
        }
        catch {
            // not JSON: keep the status line
        }
        throw new ApiError(message, response.status);
    }
    return (await response.json());
}
export function sendMessage(body) {
    return request("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
    });
}
export function getStats() {
    return request("/api/stats");
}
export function getActivity(limit = 50) {
    return request(`/api/activity?limit=${limit}`);
}
export function getDoctors() {
    return request("/api/doctors");
}
export function getSchedule(filters) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) {
        if (value !== undefined && value !== "")
            query.set(key, String(value));
    }
    return request(`/api/schedule?${query}`);
}
