"use strict";
// Connections and memory. Loaded after page.js, whose helpers it uses.

function field(label, options = {}) {
  const box = el("label", label), input = el("input");
  Object.assign(input, { autocomplete: "off", ...options });
  box.append(input);
  return { box, input };
}

const settingsError = $("settings-error");

async function change(what, given = {}) {
  settingsError.textContent = "";
  try {
    const answer = await (await post("/api/connect", { what, ...given })).json();
    await refresh(false);
    drawLinks();
    return answer;
  } catch (error) {
    settingsError.textContent = error.message;
    settingsError.scrollIntoView({ block: "nearest" });
    return null;
  }
}

// One part of Settings. It shows only while its tab is chosen.
function section(name, on, status) {
  const box = el("section", "", "pane");
  Object.assign(box.dataset, { name, status, on: on ? "yes" : "" });
  box.append(el("h3", name));
  return box;
}

// Something needed once in a while, closed until the owner opens it.
function fold(name, status = "") {
  const box = el("details", "", "fold"), head = el("summary");
  box.dataset.name = name;
  head.append(el("span", name), el("small", status));
  box.append(head);
  return box;
}

// A press that takes a while says so, and can't be pressed twice.
function act(text, className, work) {
  const b = el("button", text, className);
  b.type = "button";
  b.addEventListener("click", async () => { b.disabled = true; await work(); b.disabled = false; });
  return b;
}

function rows(box, ...nodes) { box.append(...nodes); return box; }

// Google signs the owner in on its own page, so look here until the new account arrives.
let arriving = 0;
function awaitSignIn() {
  const accounts = () => JSON.stringify(state.links.google.accounts), before = accounts(), until = Date.now() + 600_000;
  clearInterval(arriving);
  arriving = setInterval(async () => {
    if (!$("settings").open || Date.now() > until) return clearInterval(arriving);
    await refresh(false);
    if (accounts() === before) return;
    clearInterval(arriving);
    document.querySelectorAll("#links details").forEach((d) => { d.open = false; }); // signed in, so the steps can go
    drawLinks();
  }, 2000);
}

const ADD_GOOGLE = "Add a Google account";
function googleSection(google) {
  const { accounts, files, folders, practice } = google;
  const box = section("Google", accounts.length > 0, accounts.length ? `${accounts.length} signed in` : files.length ? "Ready for sign-in" : "Not set up");
  const start = async (kind, file, side = "") => { const answer = await change("google", { kind, file, side }); if (answer) { awaitSignIn(); location.href = answer.open; } };
  // What Atom may read with this sign-in, and the button that starts it.
  const signIn = (text, file, side) => {
    const ticks = [["calendar", "Calendar"], ["drive", "Drive, Docs and Sheets"]].map(([part, name]) => {
      const label = el("label", "", "check"), input = el("input");
      Object.assign(input, { type: "checkbox", checked: true });
      label.append(input, name);
      return { part, input, label };
    });
    const kind = () => ["mail", ...ticks.filter((t) => t.input.checked).map((t) => t.part)].join("-");
    return [...ticks.map((t) => t.label), act(text, "plain", () => start(kind(), file, side()))];
  };
  box.append(el("p", "Reading only. Google itself stops Atom from sending, deleting or changing anything.", "note"));

  for (const account of accounts) {
    const mail = account.kind === "mail", other = account.side === "Business" ? "Personal" : "Business";
    const reads = mail ? ["Gmail", account.can?.includes("calendar") && "Calendar", account.can?.includes("drive") && "Drive"].filter(Boolean).join(", ") : "YouTube";
    const one = fold(account.name, mail && account.side ? `${account.side} · ${reads}` : reads), row = el("div", "", "row");
    one.dataset.name = `account ${account.id}`;
    if (mail) {
      if (files.some((f) => f.id === account.client)) one.append(el("p", "To change what Atom may read, tick it and sign in again.", "note"), ...signIn("Sign in again", account.client, () => account.side || "Personal"));
      row.append(act(`Make it ${other}`, "plain", () => change("google-side", { id: account.id, side: other })));
      if (files.some((f) => f.id === account.client)) row.append(act("Add a YouTube channel", "plain", () => start("youtube", account.client)));
    }
    row.append(act("Sign out", "plain bad", () => change("google-off", { id: account.id })));
    box.append(rows(one, row));
  }

  // A file only works for the Google account that made it, so one without a mailbox still waits for its sign-in.
  const waiting = files.filter((f) => !accounts.some((a) => a.kind === "mail" && a.client === f.id));
  const add = accounts.length ? fold(ADD_GOOGLE, waiting.length ? "Ready for sign-in" : "") : el("div");
  if (accounts.length) add.classList.add("add");
  for (const file of waiting) {
    const pick = el("label", "This account is"), side = el("select"), taken = accounts.map((a) => a.side), row = el("div", "", "waiting");
    side.append(new Option("Personal"), new Option("Business"));
    side.value = taken.includes("Personal") && !taken.includes("Business") ? "Business" : "Personal";
    pick.append(side);
    add.append(rows(row, el("p", `New file “${file.name}”, ready to sign in`, "title"), pick, ...signIn("Sign in to Gmail and these", file.id, () => side.value),
      act("Only add a YouTube channel", "small", () => start("youtube", file.id))));
  }
  const link = el("a", "Open Google’s setup page", "plain button");
  link.href = "https://console.cloud.google.com/auth/overview/personal?apis=ws&clientType=desktop"; link.target = "_blank"; link.rel = "noreferrer";
  const { box: label, input } = field("Then choose the file here", { type: "file", accept: ".json,application/json" });
  input.addEventListener("change", async () => { if (input.files[0]) change("google-file", { file: await input.files[0].text() }); });
  const steps = waiting.length ? fold("Use another file") : add;
  steps.append(el("p", "Once for each Google account: on Google’s page, sign in with the account Atom should read, create the app and press Download JSON.", "note"), link, label);
  if (steps !== add) add.append(steps);
  box.append(add);

  if (accounts.some((a) => a.can?.includes("drive"))) {
    const drive = fold("Drive folders", folders.length ? `${folders.length} added` : "None yet");
    drive.append(el("p", "I read only these folders and what is inside them.", "note"));
    for (const folder of folders) {
      const row = el("div", "", "account");
      row.append(el("span", folder.name), el("small", accounts.find((a) => a.id === folder.account)?.side || folder.account), act("Remove", "small", () => change("drive-remove", { id: folder.id })));
      drive.append(row);
    }
    const folder = field("Link of a Drive folder", { placeholder: "https://drive.google.com/drive/folders/…" });
    box.append(rows(drive, folder.box, act("Add folder", "plain", () => change("drive-add", { link: folder.input.value }))));
  }
  const skip = field("Addresses or companies, with commas between them", { value: google.leave_out.join(", "), placeholder: "company.com" });
  box.append(rows(fold("Never open", google.leave_out.length ? `${google.leave_out.length} on the list` : "Nobody"), el("p", "I never open anything from or to these.", "note"),
    skip.box, act("Save", "plain", () => change("leave-out", { text: skip.input.value }))));
  if (practice.checked) {
    const { checked, right, enough } = practice;
    box.append(el("p", `I quietly guess what you’ll do with each email from a person. ${enough ? `I was right ${right} times out of ${checked}.` : `${checked} checked so far, too few to judge.`}`, "note foot"));
  }
  return box;
}

function telegramSection(telegram) {
  const box = section("Telegram", telegram.on, telegram.on ? `Connected to @${telegram.bot}` : telegram.link ? "One step left" : "Not set up");
  if (telegram.on) return rows(box, el("p", "Atom answers only you. Private things stay on this Mac.", "note"), act("Disconnect", "plain", () => change("telegram-off")));
  if (telegram.link) {
    const link = el("a", "Open Telegram and press Start", "yes button");
    link.href = telegram.link; link.target = "_blank"; link.rel = "noreferrer";
    const copy = act("Copy the link for my phone", "plain", async () => { await navigator.clipboard.writeText(telegram.link); copy.textContent = "Copied"; });
    const row = el("div", "", "row");
    row.append(link, copy);
    return rows(box, el("p", "This link works once and proves that the phone is yours. Don’t share it.", "note"), row);
  }
  const { box: label, input } = field("Bot token from BotFather", { type: "password" });
  return rows(box, el("p", "In Telegram, open @BotFather, send /newbot and copy the token it gives you.", "note"), label,
    act("Connect", "plain", () => change("telegram", { token: input.value })));
}

function n8nSection(n8n) {
  const box = section("n8n", n8n.on, n8n.on ? new URL(n8n.url).host : "Not set up");
  if (!n8n.on) {
    box.append(el("p", "In n8n, open Settings, n8n API, Create an API key. Give it only workflow:list, execution:list and execution:read.", "note"));
    const url = field("n8n address", { placeholder: "https://…app.n8n.cloud" }), key = field("n8n API key", { type: "password" });
    return rows(box, el("p", "Atom only reads your workflows and their runs. It can’t change them.", "note"), url.box, key.box,
      act("Connect", "plain", () => change("n8n", { url: url.input.value, key: key.input.value })));
  }
  if (!n8n.admin) return rows(box, el("p", "Atom only reads your workflows and their runs. It can’t change them.", "note"), act("Disconnect", "plain", () => change("n8n-off")));
  const admin = field("Admin agent’s webhook address", { type: "password", placeholder: n8n.admin ? "Saved" : "https://…/webhook/…" });
  const row = el("div", "", "row");
  row.append(act("Save webhook", "plain", () => change("n8n-admin", { url: admin.input.value })), act("Disconnect", "plain", () => change("n8n-off")));
  return rows(box, el("p", "With a webhook, Atom can pass your instructions to the Admin agent, after your yes each time.", "note"), admin.box, row);
}

let recoveryKey = "";
function backupSection(saved) {
  const box = section("Backups", Boolean(saved.folder), saved.folder ? `Last one ${saved.last}` : "Not set up");
  box.append(el("p", "An encrypted copy each night, tested after it is made. The last 30 are kept.", "note"));
  if (recoveryKey) box.append(el("p", "Your recovery key. Write it down and keep it away from this Mac. Without it, no one can open a backup.", "note"), el("pre", recoveryKey));
  const row = el("div", "", "row");
  const remember = async (what, given) => { const answer = await change(what, given); if (answer) { recoveryKey = answer.key || ""; drawLinks(); } };
  if (saved.folder) {
    row.append(act("Show recovery key", "plain", () => remember("backup-key")), act("Turn off", "plain", () => remember("backup-off")));
    return rows(box, el("p", saved.folder, "note"), row);
  }
  const { box: label, input } = field("Backup drive", { placeholder: "/Volumes/…" });
  row.append(act("Back up now", "plain", () => remember("backup", { folder: input.value })));
  return rows(box, label, row);
}

// While a code is showing, look for the tablet's answer.
let looking = 0;
function tabletSection(tablet) {
  const box = section("Tablet", tablet.on, !tablet.on ? "Off" : tablet.devices.length ? tablet.devices.map((d) => d.name).join(", ") : "On, nothing paired");
  box.append(el("p", "Use Atom from your own tablet on the same Wi-Fi. It’s encrypted, and keys and settings stay on this Mac.", "note"));
  for (const device of tablet.devices) {
    const row = el("div", "", "account");
    row.append(el("span", device.name), el("small", `Paired ${new Date(device.added * 1000).toLocaleDateString([], { dateStyle: "medium" })}`), act("Remove", "small", () => change("tablet-remove", { id: device.id })));
    box.append(row);
  }
  if (tablet.trouble) box.append(el("p", tablet.trouble, "note error"));
  clearTimeout(looking);
  if (tablet.code) {
    box.append(el("p", "Type this code in Atom on your tablet. It works once, for five minutes.", "note"), el("pre", tablet.code, "code"),
      el("p", `If the tablet can’t find this Mac, give it this address: ${tablet.address}`, "note"));
    looking = setTimeout(async () => { if ($("settings").open) { await refresh(false); drawLinks(); } }, 2000);
  }
  const row = el("div", "", "row");
  row.append(act(!tablet.on ? "Turn on and pair" : tablet.code ? "New code" : "Pair a tablet", "plain", () => change("tablet")));
  if (tablet.on) row.append(act("Turn off", "plain", () => change("tablet-off")));
  return rows(box, row);
}

function reportsSection(reports) {
  const box = section("Reports", reports.morning || reports.evening, [reports.morning && "Morning", reports.evening && reports.evening].filter(Boolean).join(" and ") || "Off");
  const label = el("label", "", "check"), morning = el("input");
  Object.assign(morning, { type: "checkbox", checked: reports.morning });
  const asks = el("label", "", "check"), question = el("input");
  Object.assign(question, { type: "checkbox", checked: reports.question });
  asks.append(question, "Ask me a question about me each time I open Atom");
  label.append(morning, "Morning report, when I first use Atom");
  const evening = field("Evening summary at (empty for none)", { type: "time", value: reports.evening });
  return rows(box, label, asks, evening.box, act("Save", "plain", () => change("reports", { morning: morning.checked, evening: evening.input.value, question: question.checked })));
}

function drawLinks() {
  const open = new Set([...document.querySelectorAll("#links details[open]")].map((d) => d.dataset.name));
  const { google, telegram, n8n, tablet, backup, reports, trouble } = state.links;
  $("links").replaceChildren(googleSection(google), telegramSection(telegram), n8nSection(n8n), tabletSection(tablet), backupSection(backup), reportsSection(reports));
  for (const [name, text] of Object.entries(trouble)) {
    const pane = paneOf(name === "n8n" ? "n8n" : "Google");
    pane.dataset.trouble = "yes";
    pane.querySelector("h3").after(el("p", text, "note error"));
  }
  document.querySelectorAll("#links details").forEach((d) => { d.open = open.has(d.dataset.name); });
  drawTabs();
}

// The list on the left. One part shows at a time, and Settings opens where the owner left it.
let tab = "General";
const panes = () => [...document.querySelectorAll("#panes .pane")];
const paneOf = (name) => panes().find((p) => p.dataset.name === name);
function drawTabs() {
  const ready = [state.claude.key && "Claude", state.gpt.key && "GPT"].filter(Boolean);
  Object.assign(paneOf("General").dataset, { status: "Name and voice" });
  Object.assign(paneOf("Cloud AI").dataset, { status: ready.join(" and ") || "No key yet", on: ready.length ? "yes" : "" });
  const focused = $("tabs").contains(document.activeElement);
  $("tabs").replaceChildren(...panes().map((pane, n) => {
    const { name, status, on, trouble } = pane.dataset, chosen = name === tab, b = el("button");
    b.type = "button"; b.addEventListener("click", () => openTab(name));
    b.append(el("span", name), el("small", trouble ? "Needs a look" : status, trouble ? "error" : on ? "on" : ""));
    b.id = `tab-${n}`; b.tabIndex = chosen ? 0 : -1; pane.id = `pane-${n}`; pane.hidden = !chosen;
    for (const [key, value] of [["role", "tab"], ["aria-selected", chosen], ["aria-controls", pane.id]]) b.setAttribute(key, value);
    pane.setAttribute("role", "tabpanel"); pane.setAttribute("aria-labelledby", b.id);
    return b;
  }));
  const now = $("tabs").querySelector("[aria-selected=true]");
  if (focused) now.focus();
  now.scrollIntoView({ block: "nearest", inline: "nearest" });
}
function openTab(name) {
  tab = name;
  settingsError.textContent = "";
  drawTabs();
  $("panes").scrollTop = 0;
}
$("tabs").addEventListener("keydown", (event) => {
  const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key], names = panes().map((p) => p.dataset.name);
  if (!step) return;
  event.preventDefault();
  openTab(names.at((names.indexOf(tab) + step) % names.length));
});

function fillCloud() {
  const { warn, stop, month } = state.spending;
  $("warn").value = warn; $("limit").value = stop;
  $("claude-memory").checked = state.memory_claude;
  $("spent").value = stop ? Math.min(1, month / stop) : 0;
  $("spent-text").textContent = `$${month.toFixed(2)} spent this month, before tax.`;
  for (const [id, input, saved, name] of [["claude", "key", state.claude.key, "Claude API key"], ["gpt", "gpt-key", state.gpt.key, "GPT key, from OpenAI"]]) {
    $(input).value = "";
    $(`${id}-state`).textContent = saved ? "Key saved" : "No key yet";
    $(`${id}-state`).className = saved ? "on" : "";
    $(`${id}-label`).textContent = saved ? "New key, to replace the saved one" : name;
    $(`${id}-fold`).open = false;
  }
}
function openSettings(name = tab) {
  if (!state) return;
  tab = name;
  recoveryKey = settingsError.textContent = "";
  document.querySelectorAll("#settings .saved").forEach((p) => { p.textContent = ""; });
  $("name").value = state.name;
  $("voice").replaceChildren(...voices().map((v) => new Option(`${v.name} (${v.lang})`, v.voiceURI, false, v === bestVoice())));
  $("pace").value = pace();
  fillCloud();
  document.querySelectorAll("#links details").forEach((d) => { d.open = false; });
  drawLinks();
  $("settings").showModal();
  $("tabs").querySelector("[aria-selected=true]").focus();
}
$("show-settings").addEventListener("click", () => openSettings());
$("settings-close").addEventListener("click", () => $("settings").close());
$("settings").addEventListener("close", () => { recoveryKey = ""; });

// Each part saves only its own things, and says so.
function saves(form, given, after) {
  const said = form.querySelector(".saved"), button = form.querySelector("[type=submit]");
  form.addEventListener("input", () => { said.textContent = ""; });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    settingsError.textContent = said.textContent = "";
    button.disabled = true;
    try { await post("/api/settings", given()); after(); await refresh(false); if (form.id === "cloud-form") fillCloud(); drawTabs(); said.textContent = "Saved"; }
    catch (error) { settingsError.textContent = error.message; }
    button.disabled = false;
  });
}
saves($("general-form"), () => ({ name: $("name").value.trim() }), () => {
  if ($("voice").value) localStorage.setItem("voice", $("voice").value);
  localStorage.setItem("pace", $("pace").value);
});
saves($("cloud-form"), () => {
  const key = $("key").value.trim(), gpt = $("gpt-key").value.trim();
  return { monthly_usd: { warn: Number($("warn").value), stop: Number($("limit").value) }, memory: { claude: $("claude-memory").checked }, ...(key && { key }), ...(gpt && { gpt_key: gpt }) };
}, () => {});

// Memory
async function edit(given) {
  $("memory-error").textContent = "";
  try { await post("/api/memory", given); await refresh(false); await lookAtMap(); return true; }
  catch (error) { $("memory-error").textContent = error.message; }
}

function memoryRow(m) {
  const row = el("li"), tools = el("div", "", "actions");
  row.append(el("span", m.text));
  if (m.why && !m.text.includes(m.why)) row.append(el("small", `Why: ${m.why}`));
  if (m.flip && !m.text.includes(m.flip)) row.append(el("small", `Would change my mind: ${m.flip}`));
  if (m.outcome) row.append(el("small", `How it turned out: ${m.outcome}`));
  row.append(el("small", `${m.kind === "habit" ? "How I behave · " : m.kind === "decision" ? "Decision · " : ""}${m.source} · ${new Date(m.at * 1000).toLocaleDateString([], { dateStyle: "medium" })}${m.days > 1 ? ` · said on ${m.days} days` : ""}${m.until ? ` · until ${new Date(m.until * 1000 - 1).toLocaleDateString([], { dateStyle: "medium" })}` : ""}${m.private ? " · stays on this Mac" : ""}`), tools);
  const page = (name, what, label) => act(name, "small", () => {
    const { box, input } = field(label, { value: m[what], maxLength: 500 });
    const save = act("Save", "small", () => edit({ what, id: m.id, text: input.value }));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); });
    row.replaceChildren(box, save, act("Cancel", "small", drawTopic));
    input.focus();
  });
  if (m.kind === "decision") tools.append(page("Reason", "why", "Why you decided this"), page("Change my mind", "flip", "What would change your mind"), page("Outcome", "outcome", "How it turned out"));
  tools.append(
    act("Correct", "small", () => {
      const { box, input } = field("Correct this memory", { value: m.text, maxLength: 500 });
      const save = act("Save", "small", () => edit({ what: "correct", id: m.id, text: input.value }));
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); });
      row.replaceChildren(box, save, act("Cancel", "small", drawTopic));
      input.focus();
    }),
    act("Forget", "small bad", () => {
      tools.replaceChildren(el("small", "Forget this for good?"), act("Yes, forget it", "small bad", () => edit({ what: "forget", id: m.id })), act("Keep", "small", drawTopic));
    }),
  );
  return row;
}

$("show-memory").addEventListener("click", async () => { await refresh(false); if (state) { $("memory").showModal(); openMap(); } });
$("memory-close").addEventListener("click", () => $("memory").close());

// The Mac app says whether macOS lets Atom show notifications.
const mac = window.webkit?.messageHandlers?.atom;
function notifications(allowed) { $("muted").hidden = !mac || allowed; }
$("unmute").addEventListener("click", () => mac?.postMessage("notifications"));

// The owner is here: the first time each day, this brings the morning report.
const hello = () => post("/api/hello", {}).catch(() => {});
hello();
window.addEventListener("focus", hello);
setInterval(() => { if (!document.hidden && !busy && !recorder && !call?.working) { refresh(); lookAtDay(); } }, 20_000);
