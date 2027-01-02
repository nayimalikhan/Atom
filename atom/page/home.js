"use strict";
// Atom's home: what needs the owner, the day, what Atom is doing and what it uses. Loaded after page.js.

const clock = (at) => new Date(at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });

// What the yes button says. It names the act, so nothing is approved by habit.
const YES = {
  send_draft: "Send", tell_admin_agent: "Send", delete_file: "Delete", add_event: "Add it", change_event: "Change it",
  cancel_event: "Cancel event", answer_invite: "Answer", archive_newsletter: "Archive", save_file: "Save",
};

// One line for each thing that waits. A yes is offered here only when everything it covers can be read here.
function inBrief(thing, card) {
  const row = el("div", "", "need"), words = el("p");
  const opened = () => row.replaceWith(card(thing));
  if (thing.preview) {
    const [title, ...rest] = thing.preview.split("\n"), more = rest.join("\n").trim();
    const small = thing.level !== "confirm" && more.length <= 160 && rest.length <= 3;
    words.append(`${title.replace(/\.$/, "")}?`);
    if (more) words.append(el("small", small ? more : "Open it to read all of it first."));
    row.append(words);
    if (!small) row.append(button("Open", "yes", opened));
    else {
      row.append(button("No", "plain", async () => { await post("/api/reject", { id: thing.id }); refresh(); lookAtDay(); }),
        button(YES[thing.tool] || "Approve", "yes", () => run("/api/approve", { id: thing.id, phrase: "" })));
    }
  } else {
    words.append(thing.to ? `Share something private with ${thing.to}?` : "I didn’t finish this",
      el("small", thing.to ? `Why: ${thing.why}.` : thing.goal.slice(0, 160)));
    row.append(words, button("Open", "yes", opened));
  }
  return row;
}

function timeRow(r, now) {
  const li = el("li", "", r.kind), title = el("div", r.title);
  if (r.note) title.append(el("small", r.note));
  li.append(el("time", r.whole ? "All day" : r.kind === "late" && r.note.startsWith("late since") ? "" : clock(r.at)), el("i"), title);
  if (r.item) title.append(" ", act("Change", "small", () => changeItem(li, { id: r.item, text: r.title })));
  if (r.item) li.append(act("Done", "small", async () => { await post("/api/memory", { what: "finish", id: r.item }).catch(() => {}); refresh(false); lookAtDay(); }));
  if (r.kind === "done" || (r.kind === "event" && !r.whole && r.at < now)) li.classList.add("gone");
  return li;
}

function jobRow(title, note, mark, tag = "div") {
  const row = el(tag, "", "job"), words = el("p", title);
  words.append(el("small", note));
  row.append(mark, words);
  return row;
}

function spinning() {
  const orb = el("span", "", "orb small");
  orb.append(el("i"), el("i"), el("b"));
  return orb;
}

// Putting a line on the list right, or taking it off without doing it.
let changing = false;
function changeItem(li, item) {
  const input = el("input"), row = el("div", "", "row"), error = el("small", "", "error"), before = [...li.childNodes];
  Object.assign(input, { value: item.text, maxLength: 500 });
  input.setAttribute("aria-label", "Change this");
  const close = () => { changing = false; li.classList.remove("changing"); li.replaceChildren(...before); };
  const send = async (given) => {
    try { await post("/api/memory", { id: item.id, ...given }); changing = false; await refresh(false); lookAtDay(); }
    catch (problem) { error.textContent = problem.message; }
  };
  const save = act("Save", "small", () => send({ what: "reword", text: input.value }));
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); if (e.key === "Escape") close(); });
  row.append(save, act("Take it off my list", "small bad", () => send({ what: "drop-item" })), act("Cancel", "small", async () => close()));
  changing = true;
  li.classList.add("changing");
  li.replaceChildren(input, row, error);
  input.focus();
}

// A question each time Atom is opened, at the side. What is being typed stays until it is saved or skipped.
let asking = "";
function drawQuestion() {
  const q = day.question;
  if (!q) { if (!$("question-note").textContent) $("question").hidden = true; return; }
  $("question").hidden = false;
  if (q.key === asking) return;
  asking = q.key;
  $("question-text").textContent = q.text;
  $("question-use").textContent = q.use; // why it is worth answering
  $("question-answer").value = $("question-note").textContent = "";
  $("question").querySelector("form").hidden = false;
}
async function settle(given) {
  const buttons = $("question").querySelectorAll("button");
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const { text } = await (await post("/api/question", { key: asking, ...given })).json();
    asking = $("question-answer").value = "";
    $("question").querySelector("form").hidden = true;
    $("question-note").className = "note";
    $("question-note").textContent = text;
    $("question").hidden = !text;
    refresh(false);
  } catch (problem) { $("question-note").className = "note error"; $("question-note").textContent = problem.message; }
  buttons.forEach((b) => { b.disabled = false; });
}
$("question").querySelector("form").addEventListener("submit", (e) => { e.preventDefault(); if ($("question-answer").value.trim()) settle({ text: $("question-answer").value }); });
$("question-skip").addEventListener("click", () => settle({ skip: true }));

// The rest of the open list: what has no date yet, or is for another day.
let allListed = false;
function drawList() {
  const shown = new Set(day.rows.map((r) => r.item)), items = (state?.items || []).filter((i) => !shown.has(i.id)), some = allListed ? items : items.slice(0, 5);
  $("listed").hidden = !items.length;
  $("items").replaceChildren(...some.map((i) => {
    const row = el("li"), words = el("span", i.text);
    if (i.due) words.append(el("small", new Date(i.due * 1000).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })));
    if (i.source === "You said you would") words.append(el("small", "You said you would"));
    row.append(words, act("Change", "small", () => changeItem(row, i)), act("Done", "small", async () => { await post("/api/memory", { what: "finish", id: i.id }).catch(() => {}); await refresh(false); lookAtDay(); }));
    return row;
  }));
  if (items.length > some.length) {
    const more = el("li");
    more.append(act(`Show all ${items.length}`, "small", () => { allListed = true; drawList(); }));
    $("items").append(more);
  }
}

// Email that seems to need the owner, and what Atom isn't sure about. Opening one goes to Gmail itself.
function mailRow(m, sorted) {
  const row = el("div", "", "need"), words = el("p", m.from), link = el("a", "Open", "plain button");
  if (m.subject) words.append(el("small", m.subject));
  if (m.why) words.append(el("small", m.why));
  if (m.warning) words.append(el("small", m.warning, "error"));
  link.href = m.url; link.target = "_blank"; link.rel = "noreferrer";
  link.setAttribute("aria-label", `Open the email from ${m.from} in Gmail`);
  const say = (text, said) => act(text, "small", () => teach({ id: m.id, said }));
  const wrong = act(sorted === "needs" ? "Wrong" : "No", "small", () => {
    row.classList.add("why");
    row.replaceChildren(words, ...[["Not important", "unimportant"], ["Irrelevant", "irrelevant"], ["Need some time", "later"], ["Wrong hit", "mistake"]].map(([text, said]) => say(text, said)));
    row.querySelector("button").focus();
  });
  row.append(words);
  if (sorted === "unsure") { // "Needs me" opens the email as well, so it needs no Open of its own
    link.textContent = "Needs me";
    link.setAttribute("aria-label", `It needs me: open the email from ${m.from} in Gmail`);
    link.addEventListener("click", () => teach({ id: m.id, said: "needs" }));
    row.append(wrong);
  }
  if (sorted === "needs") row.append(...(m.agreed ? [say("Done", "handled")] : [say("Right", "right"), wrong]));
  if (sorted === "aside") row.append(say("Needed me", "needs"));
  row.append(link);
  return row;
}
// Each tap answers with what Atom learned from it, and can be undone.
async function teach(given) {
  const said = $("email-said");
  try {
    const { text, undo } = await (await post("/api/mail", given)).json();
    said.replaceChildren(el("p", text), ...(undo ? [act("Undo", "small", () => teach({ undo }))] : []));
  } catch (error) { said.replaceChildren(el("p", error.message, "error")); }
  said.hidden = false;
  await lookAtDay();
  said.scrollIntoView({ block: "nearest" });
}
// At most four small questions a day. Each shows what a yes would have done to last week's email.
function cardRow(card, more) {
  const box = el("div", "", "ask-mail"), row = el("div", "", "row"), pick = (text, said, kind = "plain") => act(text, kind, () => teach({ key: card.key, said }));
  box.append(el("p", card.text));
  if (more) box.firstChild.append(el("small", `${more} more after this`));
  if (card.sample) {
    box.append(...card.sample.map((m) => mailRow(m, "aside")), pick("No, all fine", "none"));
    return box;
  }
  if (card.keep.length) {
    const kept = el("details");
    kept.dataset.name = `keep ${card.key}`;
    kept.append(el("summary", "See what I’d still show you"), ...card.keep.map((m) => mailRow(m, "shut")));
    box.append(kept);
  }
  row.append(pick(card.shut ? "Yes, fold them" : "Yes, set aside", "aside"), ...(card.shut ? [] : [pick("Always show me", "show")]), pick("Leave alone", "leave"));
  box.append(row);
  return box;
}
function foldRow(name, title, rows, sorted, key) {
  const fold = el("details"), list = el("div", "", "needs");
  fold.dataset.name = name;
  list.append(...rows.map((m) => mailRow(m, sorted)));
  fold.append(el("summary", title), list);
  if (key) fold.addEventListener("toggle", () => { if (fold.open && !fold.dataset.was) post("/api/mail", { key, said: "looked" }).catch(() => {}); });
  return fold;
}
// Drawn again every few seconds, so what the owner has open stays open, and nothing moves under their finger.
function keepOpen(box, rows) {
  const open = new Set([...box.querySelectorAll("details[open]")].map((d) => d.dataset.name));
  box.replaceChildren(...rows);
  box.querySelectorAll("details").forEach((d) => { if (open.has(d.dataset.name)) { d.dataset.was = "open"; d.open = true; } });
}
let mailDrawn = "";
// With two accounts, Personal and Business each get their own heading.
const SOME = 5;
const allMail = new Set();
function bySide(all, sorted) {
  const two = new Set(all.map((m) => m.side)).size > 1, nth = {}; // neither account may crowd out the other
  const rows = allMail.has(sorted) ? all : all.filter((m) => (nth[m.side] = (nth[m.side] || 0) + 1) <= (two ? 3 : SOME)), rest = all.length - rows.length;
  const more = act(`Show ${rest} more`, "small", () => { allMail.add(sorted); mailDrawn = ""; drawMail(); });
  return [...listed(rows, sorted), ...(rest ? [more] : [])];
}
function listed(rows, sorted) {
  return rows.flatMap((m, n) => [...(m.side && m.side !== rows[n - 1]?.side ? [el("p", m.side, "side-name")] : []), mailRow(m, sorted)]);
}
const some = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
// Home has one line about email, and everything else is on its own screen.
function drawMailLine(mail) {
  const needs = mail.needs.length, unsure = mail.unsure.length, who = [...new Set(mail.needs.map((m) => m.from))];
  const from = who.length ? `From ${who.length > 2 ? `${who.slice(0, 2).join(", ")} and ${who.length - 2} more` : who.join(" and ")}` : "";
  const line = $("email-line").firstElementChild;
  line.replaceChildren(needs ? `${some(needs, "email")} need${needs === 1 ? "s" : ""} you` : !mail.checked ? "Reading your email for the first time…" : unsure ? `${some(unsure, "email")} to check` : "No email needs you");
  if (mail.trouble) line.append(el("small", mail.trouble, "error"));
  else if (from) line.append(el("small", from));
  else if (unsure) line.append(el("small", "I’m not sure whether they need you"));
}
function drawMail() {
  const mail = day.mail;
  $("email").hidden = $("show-mail").hidden = !mail.on;
  if (!mail.on) { if (!$("mail").hidden) show("home"); return; }
  drawMailLine(mail);
  const needs = mail.needs.length, unsure = mail.unsure.length;
  $("mail-now").className = mail.trouble ? "error" : "";
  $("mail-now").textContent = mail.trouble || (!mail.checked ? "I’m reading your email for the first time. This takes a minute or two."
    : `${needs ? `${some(needs, "email")} need${needs === 1 ? "s" : ""} you` : "No email needs you right now"}${unsure ? `, and ${unsure} I’m not sure about` : ""}. Checked at ${clock(mail.checked)}.`);
  const now = JSON.stringify({ ...mail, checked: Boolean(mail.checked) });
  if (now === mailDrawn) return;
  mailDrawn = now;
  for (const name of ["needs", "unsure"]) {
    $(`email-${name}`).hidden = !mail[name].length;
    $(`email-${name}`).lastElementChild.replaceChildren(...bySide(mail[name], name));
  }
  // One question at a time. The next one comes after a tap.
  $("email-ask").hidden = !mail.cards.length;
  keepOpen($("email-cards"), mail.cards.slice(0, 1).map((c) => cardRow(c, mail.cards.length - 1)));
  const asides = mail.quiet.filter((g) => !g.trial && !g.shut).flatMap((g) => g.rows), folds = [
    ...mail.quiet.filter((g) => g.trial).map((g) => foldRow(g.key, `${g.name}, set aside by your new rule (${g.rows.length})`, g.rows, "aside", g.key)),
    ...(asides.length ? [foldRow("aside", `Newsletters and other automatic email (${asides.length})`, asides, "aside")] : []),
    ...mail.quiet.filter((g) => g.shut).map((g) => foldRow(g.key, `${g.name} (${g.rows.length}). I don’t open these`, g.rows, "shut")),
    ...(mail.shut.length ? [foldRow("shut", `About money or signing in (${mail.shut.length}). I don’t open these, so look yourself`, mail.shut, "shut")] : []),
  ];
  $("email-rest").hidden = !folds.length;
  $("email-rest").firstElementChild.textContent = mail.shut.length || mail.quiet.some((g) => g.shut) ? "The rest" : "Nothing to do here";
  keepOpen($("email-quiet"), folds);
  $("email-note").textContent = mail.checked ? [`This covers the last ${mail.days} days${mail.full ? ", and only the newest 50 in each account" : ""}.`, mail.counts].filter(Boolean).join(" ") : "";
}
function openMail() {
  show("mail");
  $("mail").scrollTop = 0;
  $("mail-title").focus();
  lookAtDay();
}
$("email-line").addEventListener("click", openMail);
$("show-mail").addEventListener("click", openMail);

function drawDay() {
  if (!passing && !recorder && !call) tell();
  drawQuestion();
  if (changing) return; // a line is being put right
  $("date").textContent = new Date(day.now * 1000).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  const rows = day.rows.map((r) => timeRow(r, day.now));
  if (rows.length) {
    const line = el("li", "", "now"), at = day.rows.findIndex((r) => !r.whole && r.at > day.now);
    line.append(el("time", clock(day.now)), el("i"), el("span"));
    rows.splice(at < 0 ? rows.length : at, 0, line);
  }
  $("times").replaceChildren(...rows);
  const notes = [];
  if (!day.calendar) notes.push(rows.length ? "Your calendar isn’t connected yet." : `Connect your calendar${TABLET ? " on your Mac" : ""} and your day appears here.`);
  else if (day.trouble) notes.push(day.trouble);
  else if (day.reading && !rows.length) notes.push("Reading your calendar…");
  else if (!rows.length) notes.push("Nothing is planned.");
  $("day-note").replaceChildren(notes.join(" "));
  if (!day.calendar && !TABLET) $("day-note").append(" ", act("Open Settings", "small", () => openSettings("Google")));

  drawList();
  drawMail();

  // What is being done now, or went wrong, is shown. What simply runs is one quiet line.
  const jobs = day.doing.filter((d) => d.state !== "ok").map((d) => {
    const row = jobRow(d.title, d.note, d.state === "working" ? spinning() : icon("close"));
    row.classList.add(d.state);
    return row;
  });
  $("doing").replaceChildren(...jobs);
  const fine = day.doing.filter((d) => d.state === "ok");
  $("watching").hidden = !fine.length;
  $("watching").firstElementChild.textContent = `${some(fine.length, "thing")} running quietly, all fine`;
  $("watching").lastElementChild.replaceChildren(...fine.map((d) => jobRow(d.title, d.note, icon("check"))));
  $("ideas").hidden = day.doing.length > 0;
  $("doing-title").hidden = !jobs.length && fine.length > 0;
  $("doing-title").textContent = day.doing.some((d) => d.state === "trouble") ? "Something needs a look" : jobs.length ? "Atom is on it" : "You could ask";
}

// `open`: the owner has just opened Atom, so there is a new question. An answer that is being typed isn’t taken away.
async function lookAtDay(again = false, open = false) {
  try {
    const response = await fetch(`/api/day?${again ? "again=1&" : ""}${open && !$("question-answer").value.trim() ? "opened=1" : ""}`);
    if (!response.ok) return;
    day = await response.json();
  } catch { return; }
  drawDay();
  if (day.reading) setTimeout(() => lookAtDay(), 1500);
  if (!busy) lookAtUsage();
}

// What Atom is using. One quick look every 20 seconds, and every 4 while the panel is open.
const money = (usd) => `$${usd.toFixed(2)}`, whole = (n) => n.toLocaleString("en-US");
let watching = 0;

// The other apps, by kind. Only their names and sizes are known, and only this page shows them.
function restOfMac(u, line) {
  if (!u.others) return [];
  const rows = u.others.flatMap((g) => [line(g.kind, `${g.gb.toFixed(1)} GB`), el("p", g.apps.join(", "), "apps")]);
  if (u.macos_gb >= 0.05) rows.push(line("macOS and files kept ready", `${u.macos_gb.toFixed(1)} GB`));
  if (u.squeezed_gb >= 0.3) rows.push(el("p", "Your Mac squeezes what apps aren’t using, so these add up to more than it has.", "note"));
  return [el("p", "The rest of your Mac", "group"), ...rows];
}

async function lookAtUsage() {
  let u;
  try {
    const response = await fetch("/api/usage");
    if (!response.ok) return;
    u = await response.json();
  } catch { return; }
  const known = u.atom_gb !== undefined, memory = known ? u.atom_gb + u.local_gb : 0, work = known ? u.atom_cpu + u.local_cpu : 0;
  const part = (number, words) => { const span = el("span"); span.append(el("b", number), ` ${words}`); return span; };
  $("usage").replaceChildren(...(known ? [part(memory.toFixed(1), "GB memory"), part(`${Math.round(work)}%`, "processor")] : []), part(money(u.cloud.month), "this month"));
  if ($("using").hidden) return;
  const line = (name, value, big) => { const row = el("div", "", big ? "big" : ""); row.append(el("span", name), el("b", value)); return row; };
  const bar = (value, max) => { const node = el("progress"); node.max = max || 1; node.value = Math.min(value, max || 1); return node; };
  const stop = state?.spending.stop || 0, c = u.cloud;
  $("using").replaceChildren(el("h3", "What Atom is using"),
    ...(known ? [
      ...(u.free_gb === undefined ? [line("Memory", `${memory.toFixed(1)} of ${u.mac_gb} GB`, true), bar(memory, u.mac_gb)]
        : [line("Free now", `${u.free_gb.toFixed(1)} of ${u.mac_gb} GB`, true), bar(u.mac_gb - u.free_gb, u.mac_gb),
          ...(u.parked_gb >= 1 ? [el("p", `Your apps want more than ${u.mac_gb} GB, so your Mac has moved ${u.parked_gb.toFixed(1)} GB to its disk.`, "note")] : [])]),
      line("AI on this Mac", `${u.local_gb.toFixed(1)} GB`), line("Atom itself", `${u.atom_gb.toFixed(1)} GB`),
      ...restOfMac(u, line),
      line("Processor", `${Math.round(work)}%`, true), bar(work, 100),
      el("p", "The AI on this Mac mostly uses the graphics chip, which isn’t counted here.", "note")] : [el("p", "I couldn’t measure memory and processor.", "note")]),
    line("Claude and GPT this month", stop ? `${money(c.month)} of ${money(stop)}` : money(c.month), true), bar(c.month, stop),
    line("Claude", money(c.each.claude)), line("GPT", state?.gpt.key || c.each.gpt ? money(c.each.gpt) : "No key yet"),
    line("Tokens read", whole(c.read)), line("Tokens written", whole(c.written)),
    line("Today", `${money(c.today)}, ${c.requests} request${c.requests === 1 ? "" : "s"}`),
    el("p", `Dollars are before tax.${c.uncounted ? ` Tokens leave out ${c.uncounted} request${c.uncounted === 1 ? "" : "s"} from before I counted them.` : ""}`, "note"));
}

function using(on) {
  $("using").hidden = !on;
  $("usage").setAttribute("aria-expanded", String(on));
  clearInterval(watching);
  if (on) { lookAtUsage(); watching = setInterval(() => { if (!document.hidden) lookAtUsage(); }, 4000); }
}
$("usage").addEventListener("click", () => using($("using").hidden));
document.addEventListener("click", (e) => { if (!$("using").hidden && !e.target.closest("#using, #usage")) using(false); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") using(false); });

$("back").addEventListener("click", () => { show("home"); lookAtDay(); });
$("show-chat").addEventListener("click", () => show("chat"));
$("earlier").addEventListener("click", async () => {
  const { messages } = await (await fetch(`/api/earlier?before=${oldest || 0}`)).json();
  if (!messages.length) { $("earlier").textContent = "That’s everything"; $("earlier").disabled = true; return; }
  oldest = messages[0].id;
  const now = [...log.children], height = main.scrollHeight;
  log.replaceChildren();
  messages.forEach(showMessage);
  log.append(...now);
  main.scrollTop = main.scrollHeight - height;
});

// Coming back after a while starts at home again.
let left = 0;
window.addEventListener("blur", () => { left = Date.now(); });
window.addEventListener("focus", () => {
  if (busy || recorder || call) return;
  if (left && Date.now() - left > 600_000 && !$("text").value) show("home");
  lookAtDay(false, left && Date.now() - left > 60_000);
});
