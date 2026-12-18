// The patient's chat page. The conversation lives on the server under a session id; this page
// keeps the id (and what it has shown) in sessionStorage, so a reload continues the same chat.

import { ApiError, sendMessage } from "./api.js";
import { byId, el } from "./dom.js";

type Role = "patient" | "agent" | "error";
interface ShownMessage {
  role: Role;
  text: string;
}

const SESSION_KEY = "clinic-session-id";
const HISTORY_KEY = "clinic-chat-history";
// Shown by the page itself (not sent to the agent). One string per bubble.
const GREETINGS = [
  "Hi, I'm Daniel, your helper for today. What can I do for you?\n" +
    "I can check when a doctor is free, book an appointment, or move an appointment you " +
    "already have. For example: \"Book me with Dr. Cohen next Sunday morning\".",
];

function greet(): void {
  GREETINGS.forEach((text) => show({ role: "agent", text }, false));
}

const messages = byId<HTMLDivElement>("messages");
const form = byId<HTMLFormElement>("chat-form");
const input = byId<HTMLTextAreaElement>("message-input");
const sendButton = byId<HTMLButtonElement>("send-button");
const newChatButton = byId<HTMLButtonElement>("new-chat");

let sessionId: string | null = sessionStorage.getItem(SESSION_KEY);
let history: ShownMessage[] = JSON.parse(sessionStorage.getItem(HISTORY_KEY) ?? "[]");

function show(message: ShownMessage, remember = true): void {
  // dir="auto" lets each bubble go right-to-left for Hebrew and left-to-right for English.
  messages.append(el("div", { className: `bubble ${message.role}`, text: message.text, dir: "auto" }));
  messages.scrollTop = messages.scrollHeight;
  if (remember) {
    history.push(message);
    sessionStorage.setItem(HISTORY_KEY, JSON.stringify(history));
  }
}

function setBusy(busy: boolean): void {
  input.disabled = busy;
  sendButton.disabled = busy;
  document.getElementById("typing")?.remove();
  if (busy) {
    messages.append(el("div", { className: "bubble agent typing", text: "…" }));
    messages.lastElementChild!.id = "typing";
    messages.scrollTop = messages.scrollHeight;
  }
}

async function send(text: string): Promise<void> {
  show({ role: "patient", text });
  setBusy(true);
  try {
    const response = await sendMessage({ message: text, session_id: sessionId });
    sessionId = response.session_id;
    sessionStorage.setItem(SESSION_KEY, sessionId);
    setBusy(false);
    show({ role: "agent", text: response.reply });
  } catch (error) {
    setBusy(false);
    // The server's message already says what to do; only a network failure needs our own.
    const text = error instanceof ApiError
      ? error.message
      : "Can't reach the server. Check your connection and try again.";
    show({ role: "error", text }, false);
  }
  input.focus();
}

function startNewChat(): void {
  sessionId = null;
  history = [];
  sessionStorage.removeItem(SESSION_KEY);
  sessionStorage.removeItem(HISTORY_KEY);
  messages.replaceChildren();
  greet();
  input.focus();
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  void send(text);
});

// Enter sends; Shift+Enter starts a new line.
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

newChatButton.addEventListener("click", startNewChat);

greet();
history.forEach((message) => show(message, false));
input.focus();
