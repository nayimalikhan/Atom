"use strict";
const $ = (id) => document.getElementById(id);
const log = $("log"), open = $("open"), main = document.querySelector("main");
let busy = false, state = null, shown = 0, waitingFor = "";

// Everything from Atom is placed on the page as text, never as HTML.
function el(tag, text = "", className = "") {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function inline(node, text) {
  for (const part of text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/)) {
    if (part.startsWith("**") && part.length > 4) node.append(el("strong", part.slice(2, -2)));
    else if (part.startsWith("`") && part.length > 2) node.append(el("code", part.slice(1, -1)));
    else node.append(part);
  }
  return node;
}

function render(node, text) {
  node.replaceChildren();
  let list = null, code = null;
  for (const line of text.split("\n")) {
    if (line.startsWith("```")) { code = code ? null : node.appendChild(el("pre")); list = null; continue; }
    if (code) { code.append(line + "\n"); continue; }
    const item = line.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.*)/);
    if (item) {
      const tag = item[1] ? "UL" : "OL";
      if (list?.tagName !== tag) { list = node.appendChild(el(tag)); if (item[2]) list.start = Number(item[2]); }
      list.append(inline(el("li"), item[3]));
    } else if (line.trim()) {
      list = null;
      const heading = line.match(/^#{1,6}\s+(.*)/);
      node.append(inline(el(heading ? "h4" : "p"), heading ? heading[1] : line));
    }
  }
}

function add(node, where = log) {
  const nearEnd = main.scrollHeight - main.scrollTop - main.clientHeight < 120;
  where.append(node);
  if (nearEnd) main.scrollTop = main.scrollHeight;
  return node;
}

function showMessage(m) {
  if (m.role === "user") return add(el("div", m.text, "message user"));
  const box = add(el("div", "", "message"));
  render(box, m.text);
  const by = { claude: "Claude", local: "This Mac", atom: "" }[m.brain] || "";
  const time = m.first_ms ? `first words in ${(m.first_ms / 1000).toFixed(1)}s` : "";
  const meta = [by, time, m.private ? "kept on this Mac" : ""].filter(Boolean).join(" · ");
  if (meta) box.append(el("div", meta, "meta"));
  return box;
}

const VERBS = { save_file: "Save", delete_file: "Delete", read_file: "Read", list_files: "Look in the Atom folder" };
const OUTCOMES = { done: "done", waiting: "waiting for you", refused: "not allowed", failed: "failed", unknown: "cut off, please check", started: "started", approved: "approved by you", rejected: "rejected by you" };

function showAction(e) {
  const what = `${VERBS[e.tool] || e.tool}${e.target ? " " + e.target : ""}`;
  const mark = e.status === "done" ? (e.checked ? "✓ checked: " : "") : "";
  const why = e.status === "refused" || e.status === "failed" ? ` ${e.text}` : "";
  add(el("p", `${mark}${what}, ${OUTCOMES[e.status] || e.status}.${why}`, `line ${e.status === "done" ? "done" : why ? "bad" : ""}`));
}

function button(text, className, action) {
  const b = el("button", text, className);
  b.type = "button";
  b.disabled = busy;
  b.addEventListener("click", action);
  return b;
}

function approvalCard(a) {
  const card = el("div", "", "card");
  const [title, ...rest] = a.preview.split("\n");
  card.append(el("p", `Atom needs your yes: ${title}`));
  if (rest.join("\n").trim()) card.append(el("pre", rest.join("\n").trim()));
  let phrase = null;
  if (a.level === "confirm") {
    const label = el("label", "This one is important. To go ahead, type: Yes, I confirm");
    phrase = el("input");
    phrase.autocomplete = "off";
    label.append(phrase);
    card.append(label);
  }
  const row = el("div", "", "row");
  row.append(
    button("Approve", "yes", () => run("/api/approve", { id: a.id, phrase: phrase?.value || "" })),
    button("Reject", "", async () => { await post("/api/reject", { id: a.id }); refresh(); }),
  );
  card.append(row);
  return card;
}

function taskCard(t) {
  const card = el("div", "", "card");
  card.append(el("p", "I didn’t finish this:"), el("p", t.goal.slice(0, 300), "note"));
  const row = el("div", "", "row");
  row.append(
    button("Carry on", "yes", () => run("/api/chat", { resume: t.id, choice: $("choice").value })),
    button("Leave it", "", async () => { await post("/api/dismiss", { id: t.id }); refresh(); }),
  );
  card.append(row);
  return card;
}

function heldLine(e) {
  const card = el("div", "", "card");
  card.append(el("p", e.text));
  if (state?.claude.key) {
    const b = button("Let Claude see it this once", "", () => { card.remove(); run("/api/chat", { resend: e.message }); });
    b.dataset.wait = "1";
    card.append(b);
  }
  add(card);
}

async function post(path, body) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "Atom said no. Reopen its window from the Mac.");
  return response;
}

function setBusy(on) {
  busy = on;
  document.querySelectorAll("#ask button, #open button, [data-wait]").forEach((b) => { b.disabled = on; });
}

async function run(path, body) {
  if (busy) return;
  setBusy(true);
  const waiting = add(el("p", "", "line"));
  let box = null, text = "";
  try {
    const reader = (await post(path, body)).body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      const lines = (rest + value).split("\n");
      rest = lines.pop();
      for (const line of lines) {
        const e = JSON.parse(line);
        if (e.type === "ack") waiting.textContent = e.text;
        else if (e.type === "brain") waiting.textContent = e.name === "claude" ? "Claude is thinking…" : "Thinking on this Mac…";
        else if (e.type === "text") {
          if (!box) { box = add(el("div", "", "message")); text = ""; }
          text += e.text;
          render(box, text);
          main.scrollTop = main.scrollHeight;
        } else {
          if (e.type === "plan") {
            const plan = el("div", "", "line plan"), steps = el("ol");
            e.steps.forEach((s) => steps.append(el("li", s)));
            plan.append("The plan:", steps);
            add(plan);
          } else if (e.type === "action") showAction(e);
          else if (e.type === "held") heldLine(e);
          else if (e.type === "note") add(el("p", e.text, "line"));
          else if (e.type === "error" || e.type === "stopped") add(el("p", e.text, "line bad"));
          if (e.type !== "done" && e.type !== "approval") box = null;
        }
      }
    }
  } catch (error) {
    add(el("p", error instanceof TypeError ? "I lost touch with Atom. Is it still running?" : error.message, "line bad"));
  }
  waiting.remove();
  setBusy(false);
  await refresh(false);
  $("text").focus();
}

async function refresh(redraw = true) {
  let response;
  try { response = await fetch("/api/state"); } catch { $("status").textContent = "Atom isn’t running"; return; }
  if (!response.ok) { $("status").textContent = "Open Atom again from the Mac"; return; }
  state = await response.json();
  // Another window may have carried on the chat, so draw it again when this one is behind.
  const newest = state.messages.at(-1)?.id || 0;
  if (redraw && newest !== shown && !busy) {
    log.replaceChildren();
    state.messages.forEach(showMessage);
    main.scrollTop = main.scrollHeight;
  }
  shown = newest;
  const claude = !state.claude.key ? "Claude not set up" : state.spending.stop > 0 ? "Claude ready" : "Claude needs a monthly limit in Settings";
  $("status").textContent = `${claude} · ${state.local ? "Local AI ready" : "No local chat model ready"} · ₹${state.spending.month.toFixed(2)} this month`;
  $("banner").hidden = !state.stopped && !state.spending.warning;
  $("banner").textContent = state.stopped ? "Everything is stopped. Nothing will run until you turn Atom back on." : "This month’s spending has passed your warning amount.";
  $("stop").textContent = state.stopped ? "Turn back on" : "Stop everything";
  const cards = JSON.stringify([state.approvals, state.tasks]);
  if (cards !== waitingFor) {
    waitingFor = cards;
    open.replaceChildren(...state.approvals.map(approvalCard), ...state.tasks.map(taskCard));
    if (open.children.length) main.scrollTop = main.scrollHeight;
  }
  if (state.busy && !busy) { setBusy(true); setTimeout(async () => { setBusy(false); await refresh(); }, 2000); }
}

$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text || busy) return;
  showMessage({ role: "user", text });
  $("text").value = "";
  main.scrollTop = main.scrollHeight;
  run("/api/chat", { text, choice: $("choice").value });
});
$("text").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("ask").requestSubmit(); }
});
$("stop").addEventListener("click", async () => { await post("/api/stop", { on: !state?.stopped }); refresh(); });

$("new-chat").addEventListener("click", async () => {
  try { await post("/api/new-chat", {}); log.replaceChildren(); await refresh(); }
  catch (error) { add(el("p", error.message, "line bad")); }
  $("text").focus();
});
window.addEventListener("focus", () => { if (!busy) refresh(); });

$("show-settings").addEventListener("click", () => {
  $("name").value = state.name;
  $("warn").value = state.spending.warn;
  $("limit").value = state.spending.stop;
  $("key").value = $("settings-error").textContent = "";
  $("claude-state").textContent = state.claude.key ? "A key is saved. Leave the box empty to keep it." : "No key yet. Atom uses only the local AI.";
  $("settings").showModal();
});
$("settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = { name: $("name").value.trim(), limits: { warn: Number($("warn").value), stop: Number($("limit").value) } };
  if ($("key").value.trim()) body.key = $("key").value.trim();
  try { await post("/api/settings", body); $("settings").close(); refresh(); }
  catch (error) { $("settings-error").textContent = error.message; }
});
$("settings-close").addEventListener("click", () => $("settings").close());

$("show-activity").addEventListener("click", async () => {
  await refresh();
  $("activity-list").replaceChildren(...state.activity.map((a) => {
    const detail = JSON.parse(a.detail);
    const when = new Date(a.at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    return el("li", `${when} · ${VERBS[a.action] || a.action} ${detail.name || ""} · ${OUTCOMES[a.status] || a.status}${detail.why ? ` (${detail.why})` : ""}`);
  }));
  $("activity").showModal();
});
$("activity-close").addEventListener("click", () => $("activity").close());

refresh();
