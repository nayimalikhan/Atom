"use strict";
// Night Shift, a place of its own: hand over big jobs, change their plans, pause them, read the work and ask for changes. Loaded after home.js.

let nightly = null, nextLook = 0;
const BY = { local: "on this Mac", mac: "on this Mac", claude: "by Claude", gpt: "by GPT" }, AIS = { mac: "AI on this Mac", claude: "Claude", gpt: "GPT" };
const onTheHour = (h) => `${String(h).padStart(2, "0")}:00`;
const both = (names) => names.map((n) => AIS[n]).join(" and ");
const counted = (n, thing) => `${n} ${thing}${n === 1 ? "" : "s"}`;
const doneIn = (job) => job.steps.filter((s) => s.done).length;

async function changeNight(body, error = $("night-error")) {
  error.textContent = "";
  try { await post("/api/night", body); } catch (trouble) { error.textContent = trouble.message; return false; }
  await lookAtNight();
  return true;
}

// These buttons work while Atom is answering, so they don't use button(), which waits for a reply to end.
function nightButton(text, className, action) {
  const b = el("button", text, className);
  b.type = "button";
  b.addEventListener("click", action);
  return b;
}

function iconButton(name, words, className, action) {
  const b = nightButton("", `icon ${className}`.trim(), action);
  b.append(icon(name));
  b.title = words;
  b.setAttribute("aria-label", words);
  return b;
}

function nightState(job) {
  const done = doneIn(job), so = done ? `${done} of ${job.steps.length} steps done. ` : "";
  if (job.status === "new") return job.note || "I’m planning it now…";
  if (job.status === "paused") return `Paused. ${so}`;
  if (job.status === "done") return `Finished at ${clock(job.finished)}. ${job.report.check.length ? `${counted(job.report.check.length, "thing")} for you to check.` : "I found nothing you need to check."}`;
  if (job.changing.length) return job.status === "working" ? "Making the changes." : job.note || "I’ll make the changes next.";
  if (job.status === "working") return done < job.steps.length ? `Working on step ${done + 1} of ${job.steps.length}.` : "Every step is written. I’m reading it all through.";
  return so + (job.note || (job.now ? "Starting…" : nightly.night ? "Starts once you’ve stopped using me." : `Starts after ${onTheHour(nightly.hours[0])}, once you’re done for the day.`));
}

function stepRow(job, step, n) {
  const next = job.changing.length ? job.changing[0] : job.steps.findIndex((s) => !s.done);
  const row = el("li"), working = job.status === "working" && n === next;
  const helper = nightly.helpers.includes(step.need) ? step.need : nightly.helpers[0];
  const planned = job.private || !helper || step.need === "mac" ? "" : `${AIS[helper]} helps`;
  row.append(working ? spinning() : step.done ? icon("check") : el("b", String(n + 1)), el("span", step.title), el("small", step.done ? BY[step.by] : planned));
  return row;
}

function jobCard(job) {
  const card = el("section", "", "night-job"), row = el("div", "", "row"), done = doneIn(job), send = (what) => () => changeNight({ what, id: job.id });
  card.append(el("h3", job.title), el("p", nightState(job), "note"));
  if (job.status === "done") {
    row.append(nightButton("Read it", "yes", () => readNight(job)), nightButton("Clear away", "plain", send("cancel")));
    card.append(row);
    return card;
  }
  if (job.steps.length) {
    if (done) {
      const bar = el("progress");
      bar.max = job.steps.length;
      bar.value = done;
      bar.setAttribute("aria-label", "Steps done");
      card.append(bar);
    }
    const steps = el("ol", "", "night-steps");
    steps.append(...job.steps.map((s, n) => stepRow(job, s, n)));
    card.append(steps);
    if (job.guesses.length) card.append(el("p", `I’m assuming: ${job.guesses.join(" ")}`, "note"));
    if (job.status === "working") row.append(nightButton("Pause", "yes", send("pause")));
    else {
      if (job.status === "paused") row.append(nightButton(job.now || nightly.night ? "Carry on" : "Carry on tonight", "yes", send("carry-on")));
      if (!job.now) row.append(nightButton("Start now", job.status === "paused" ? "plain" : "yes", send("now")));
      if (!job.changing.length) row.append(nightButton("Change the plan", "plain", () => editPlan(job)));
      if (job.status === "ready") row.append(nightButton("Pause", "plain", send("pause")));
    }
    if (done) row.append(nightButton("Read so far", "plain", () => readNight(job)));
  }
  row.append(nightButton("Cancel", "plain", send("cancel")));
  card.append(row);
  return card;
}

// One line on the home screen, only while there is something to say.
function drawBrief() {
  const jobs = nightly.jobs, working = jobs.find((j) => j.status === "working"), first = jobs.find((j) => j.status === "done") || working || jobs[0];
  $("tonight").hidden = !first;
  if (!first) return;
  const row = el("div", "", "need"), words = el("p", first.title), more = jobs.length > 1 ? ` And ${jobs.length - 1} more.` : "";
  words.append(el("small", nightState(first) + more));
  if (first === working) row.append(spinning());
  row.append(words, nightButton("Open", "yes", openShift));
  $("night-brief").replaceChildren(row);
}

function drawNight() {
  const { jobs, earlier, hours, usd, helpers } = nightly, waiting = jobs.filter((j) => j.status === "ready" || j.status === "new").length;
  const ready = jobs.filter((j) => j.status === "done").length, parts = [];
  if (jobs.some((j) => j.status === "working")) parts.push("I’m at work.");
  if (ready) parts.push(`${counted(ready, "job")} ready to read.`);
  if (waiting) parts.push(`${counted(waiting, "job")} waiting.`);
  $("shift-now").textContent = parts.join(" ") || (jobs.length ? "Paused." : "Nothing to do. Give me something big.");
  const focused = document.activeElement, pressed = $("night-jobs").contains(focused) ? focused.textContent : "";
  $("night-jobs").replaceChildren(...jobs.map(jobCard));
  if (pressed) [...$("night-jobs").querySelectorAll("button")].find((b) => b.textContent === pressed)?.focus();
  $("night-earlier").hidden = !earlier.length;
  $("night-earlier").querySelector("ul").replaceChildren(...earlier.map((job) => {
    const li = el("li"), words = el("span", job.title);
    words.append(el("small", new Date(job.finished * 1000).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })));
    li.append(words, nightButton("Read", "small", () => readNight(job)), nightButton("Forget", "small bad", () => changeNight({ what: "forget", id: job.id })));
    return li;
  }));
  $("night-hours").hidden = TABLET;
  if (!$("night-hours").open) {
    $("night-from").value = hours[0];
    $("night-until").value = hours[1];
    $("night-usd").value = usd;
  }
  const cost = helpers.length ? ` ${both(helpers)} can cost at most $${usd.toFixed(2)} a night.` : "";
  $("night-note").textContent = `I work from ${onTheHour(hours[0])} to ${onTheHour(hours[1])}, once you’ve stopped. Leave your Mac plugged in with the lid open.${cost} Nothing is sent, published, deleted or bought.`;
  drawBrief();
}

async function lookAtNight() {
  clearTimeout(nextLook);
  try {
    const response = await fetch("/api/night");
    if (response.ok) {
      const said = await response.json(), same = JSON.stringify(said) === JSON.stringify(nightly);
      nightly = said;
      if (!same) drawNight();
    }
  } catch { /* Atom isn't running. page.js says so. */ }
  const soon = nightly?.jobs.some((j) => j.status === "new" || j.status === "working" || (j.now && j.status === "ready"));
  nextLook = setTimeout(() => { if (!document.hidden) lookAtNight(); }, soon ? 4000 : 30000);
}

function openShift() {
  show("shift");
  $("shift").scrollTop = 0;
  $("shift-title").focus();
  lookAtNight();
}

// "Open the night shift" is for this page itself, so no AI is needed.
function wantsShift(text) {
  const wanted = /^\W*(?:(?:atom|please|can|could|you)[\s,]+)*(?:open|show(?: me)?|go to|take me to) (?:the |my )?night ?shift(?: screen)?(?: please)?[.!?]*$/i.test(text);
  if (wanted) openShift();
  return wanted;
}

function openNight(title, ...nodes) {
  $("night-title").textContent = title;
  $("night-text").replaceChildren(...nodes);
  if (!$("night").open) $("night").showModal();
  $("night").scrollTop = 0;
}

// What the owner should know about finished work, before the work itself.
function reportOf(job) {
  const r = job.report, about = el("div", "", "night-report");
  const list = (title, rows) => {
    if (!rows.length) return;
    const ul = el("ul");
    rows.forEach((t) => ul.append(el("li", t)));
    about.append(el("h3", title), ul);
  };
  if (r.summary) about.append(el("p", r.summary));
  list("Please check", r.check);
  list("You could do next", r.next);
  const who = [r.by.local && `${counted(r.by.local, "step")} on this Mac`, r.by.claude && `${r.by.claude} by Claude`, r.by.gpt && `${r.by.gpt} by GPT`].filter(Boolean).join(", ");
  const through = r.reviewed.length ? `${both(r.reviewed)} read it through${r.fixed ? `, and ${counted(r.fixed, "step")} ${r.fixed === 1 ? "was" : "were"} improved after that` : ""}.` : "Only the AI on this Mac checked it, so read it with care.";
  about.append(el("p", [`${who}. ${through}`, r.file ? `Saved as ${r.file} in your Atom folder.` : r.saved, ...r.held].join(" "), "note"));
  return about;
}

async function readNight(job) {
  let parts;
  try { ({ parts } = await (await fetch(`/api/night?id=${encodeURIComponent(job.id)}`)).json()); } catch { return; }
  const error = el("p", "", "error"), finished = Boolean(job.report);
  error.setAttribute("role", "alert");
  const shown = parts.map((part) => {
    const box = el("section", "", "night-part"), top = el("div", "", "about"), text = el("div", "", "message"), name = el("h3", part.title);
    name.append(el("small", ` ${BY[part.by]}${part.keep ? "" : ", working notes, not in the file"}`));
    top.append(name);
    render(text, part.text);
    box.append(top, text);
    if (!finished) return box;
    const form = el("form"), words = el("textarea"), ask = el("button", "Change it", "yes");
    words.rows = 1;
    words.maxLength = 1000;
    words.placeholder = "What should be different?";
    words.setAttribute("aria-label", `What should be different in ${part.title}?`);
    form.hidden = true;
    form.append(words, ask);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (words.value.trim() && await changeNight({ what: "change", id: job.id, step: part.step, text: words.value }, error)) { $("night").close(); openShift(); }
    });
    top.append(nightButton("Change this", "small", () => { form.hidden = !form.hidden; if (!form.hidden) words.focus(); }));
    box.append(form);
    return box;
  });
  openNight(job.title, error, ...(finished ? [reportOf(job)] : []), ...shown);
}

// The owner's own version of the plan. Nothing changes until Save.
function editPlan(job) {
  let rows = job.steps.map((s, n) => ({ was: n, title: s.title, do: s.do, need: s.need }));
  const list = el("div"), error = el("p", "", "error"), buttons = el("div", "", "row");
  error.setAttribute("role", "alert");
  const field = (node, row, name, words, more) => {
    Object.assign(node, { value: row[name], ...more });
    node.setAttribute("aria-label", words);
    node.addEventListener("input", () => { row[name] = node.value; });
    return node;
  };
  const draw = (focus = -1) => {
    list.replaceChildren(...rows.map((row, n) => {
      const box = el("div", "", "night-edit"), top = el("div"), who = el("select");
      const choices = job.private ? ["mac"] : ["mac", ...new Set([...nightly.helpers, ...(row.need === "mac" ? [] : [row.need])])];
      who.append(...choices.map((c) => new Option(AIS[c], c)));
      top.append(field(el("input"), row, "title", `Heading of step ${n + 1}`, { maxLength: 100, placeholder: "Heading" }), field(who, row, "need", `Who does step ${n + 1}`));
      if (n) top.append(iconButton("back", `Move step ${n + 1} up`, "up", () => { [rows[n - 1], rows[n]] = [rows[n], rows[n - 1]]; draw(n - 1); }));
      if (rows.length > 1) top.append(iconButton("close", `Remove step ${n + 1}`, "", () => { rows = rows.filter((r) => r !== row); draw(Math.min(n, rows.length - 1)); }));
      box.append(top, field(el("textarea"), row, "do", `What step ${n + 1} writes`, { rows: 2, maxLength: 2000, placeholder: "What should this step write? You can name a file or an earlier step." }));
      return box;
    }));
    if (focus >= 0) list.children[focus].querySelector("input").focus();
  };
  draw();
  buttons.append(nightButton("Save the plan", "yes", async () => { if (await changeNight({ what: "plan", id: job.id, steps: rows }, error)) $("night").close(); }),
    nightButton("Add a step", "plain", () => { if (rows.length < 16) { rows.push({ was: null, title: "", do: "", need: "mac" }); draw(rows.length - 1); } }),
    nightButton("Leave it as it was", "plain", () => $("night").close()));
  openNight(`Plan: ${job.title}`, el("p", doneIn(job) ? "Steps you don’t change keep what is already written." : "Each step is one short piece of work.", "note"), list, error, buttons);
}

for (const id of ["night-from", "night-until"]) $(id).append(...Array.from({ length: 24 }, (_, h) => new Option(onTheHour(h), h)));
$("night-hours").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (await changeNight({ what: "hours", hours: [Number($("night-from").value), Number($("night-until").value)], usd: Number($("night-usd").value) })) $("night-hours").open = false;
});
$("night-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("night-goal").value.trim();
  if (text && await changeNight({ what: "add", text, private: $("night-private").checked })) { $("night-goal").value = ""; $("night-private").checked = false; }
});
$("night-goal").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("night-form").requestSubmit(); }
});
$("show-shift").addEventListener("click", openShift);
$("night-close").addEventListener("click", () => $("night").close());
window.addEventListener("focus", lookAtNight);
document.addEventListener("visibilitychange", () => { if (!document.hidden) lookAtNight(); });
lookAtNight();
