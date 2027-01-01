"use strict";
// The night shift on the home screen: hand over a big job, see the plan, and read the finished work. Loaded after home.js.

let nightJobs = [], nightly = { hours: [23, 8], usd: 0, helpers: [] }, nextLook = 0;
const openPlans = new Set(), AI = { local: "on this Mac", claude: "with Claude", gpt: "with GPT" };

const onTheHour = (h) => `${String(h).padStart(2, "0")}:00`;
const both = (names) => names.map((n) => (n === "gpt" ? "GPT" : "Claude")).join(" and ");

async function changeNight(body) {
  $("night-error").textContent = "";
  try { await post("/api/night", body); } catch (error) { $("night-error").textContent = error.message; return false; }
  await lookAtNight();
  return true;
}

function nightState(job) {
  const done = job.steps.filter((s) => s.done).length;
  if (job.status === "new") return job.note || "I’m planning it now…";
  if (job.status === "working") return done < job.steps.length ? `Working on step ${done + 1} of ${job.steps.length}: ${job.steps[done].title}` : "Every step is written. I’m reading it all through.";
  if (job.status === "done") {
    const check = job.report.check.length;
    return `Finished at ${clock(job.finished)}. ${check ? `${check} thing${check > 1 ? "s" : ""} for you to check.` : "I found nothing you need to check."}`;
  }
  return `${done ? `${done} of ${job.steps.length} steps done. ` : ""}${job.note || (job.now ? "Starting…" : `Starts after ${onTheHour(nightly.hours[0])}, once you’re done for the day.`)}`;
}

function planOf(job) {
  const box = el("div", "", "night-plan"), steps = el("ol");
  for (const s of job.steps) {
    const li = el("li", s.title, s.done ? "gone" : "");
    if (s.done) li.append(el("small", AI[s.by] || ""));
    else if (s.help && !job.private && nightly.helpers.length) li.append(el("small", "a hard one, with help"));
    steps.append(li);
  }
  box.append(steps);
  if (job.guesses.length) box.append(el("p", `I’m assuming: ${job.guesses.join(" ")}`, "note"));
  return box;
}

// These buttons work while Atom is answering, so they don't use button(), which waits for a reply to end.
function nightButton(text, className, action) {
  const b = el("button", text, className);
  b.type = "button";
  b.addEventListener("click", action);
  return b;
}

function nightRow(job) {
  const item = el("div", "", "night-job"), row = el("div", "", "need"), words = el("p", job.title);
  words.append(el("small", nightState(job)));
  if (job.status === "working") row.append(spinning());
  row.append(words);
  const end = (text) => nightButton(text, "plain", () => changeNight({ what: "cancel", id: job.id }));
  if (job.status === "done") row.append(end("Clear"), nightButton("Read it", "yes", () => readNight(job)));
  else {
    row.append(end("Cancel"));
    if (!job.now && job.steps.length) row.append(nightButton("Start now", "yes", () => changeNight({ what: "now", id: job.id })));
  }
  item.append(row);
  if (job.status !== "done" && job.steps.length) {
    const opened = openPlans.has(job.id);
    const more = nightButton(opened ? "Hide the plan" : "See the plan", "small", () => { if (opened) openPlans.delete(job.id); else openPlans.add(job.id); drawNight(); });
    more.setAttribute("aria-expanded", String(opened));
    item.append(more);
    if (opened) item.append(planOf(job));
  }
  return item;
}

function drawNight() {
  $("night-jobs").replaceChildren(...nightJobs.map(nightRow));
  $("night-jobs").hidden = !nightJobs.length;
  const cost = nightly.helpers.length ? ` ${both(nightly.helpers)} can cost at most $${nightly.usd.toFixed(2)} a night.` : "";
  $("night-note").textContent = `I work from ${onTheHour(nightly.hours[0])} to ${onTheHour(nightly.hours[1])}, once you’ve stopped. Leave your Mac plugged in with the lid open.${cost} Nothing is sent, published, deleted or bought.`;
}

async function lookAtNight() {
  clearTimeout(nextLook);
  try {
    const response = await fetch("/api/night");
    if (response.ok) {
      const said = await response.json(), same = JSON.stringify(said) === JSON.stringify(nightly);
      nightly = said;
      nightJobs = said.jobs;
      if (!same) drawNight();
    }
  } catch { /* Atom isn't running. page.js says so. */ }
  const soon = nightJobs.some((j) => j.status === "new" || j.status === "working" || (j.now && j.status === "ready"));
  nextLook = setTimeout(() => { if (!document.hidden) lookAtNight(); }, soon ? 4000 : 30000);
}

// The finished work: first what the owner should know, then the text itself.
async function readNight(job) {
  let text;
  try { ({ text } = await (await fetch(`/api/night?id=${encodeURIComponent(job.id)}`)).json()); } catch { return; }
  const r = job.report, about = el("div", "", "night-report"), body = el("div", "", "message");
  const list = (title, rows) => {
    if (!rows.length) return;
    const ul = el("ul");
    rows.forEach((t) => ul.append(el("li", t)));
    about.append(el("h3", title), ul);
  };
  if (r.summary) about.append(el("p", r.summary));
  list("Please check", r.check);
  list("You could do next", r.next);
  const count = (n) => `${n} step${n === 1 ? "" : "s"}`;
  const who = [r.by.local && `${count(r.by.local)} on this Mac`, r.by.claude && `${r.by.claude} by Claude`, r.by.gpt && `${r.by.gpt} by GPT`].filter(Boolean).join(", ");
  const through = r.reviewed.length ? `${both(r.reviewed)} read it through${r.fixed ? `, and ${count(r.fixed)} ${r.fixed === 1 ? "was" : "were"} improved after that` : ""}.` : "Only the AI on this Mac checked it, so read it with care.";
  about.append(el("p", [`${who}. ${through}`, r.file ? `Saved as ${r.file} in your Atom folder.` : r.saved, ...r.held].join(" "), "note"));
  render(body, text);
  $("night-title").textContent = job.title;
  $("night-text").replaceChildren(about, body);
  $("night").showModal();
  $("night").scrollTop = 0;
}

$("night-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("night-goal").value.trim();
  if (text && await changeNight({ what: "add", text, private: $("night-private").checked })) { $("night-goal").value = ""; $("night-private").checked = false; }
});
$("night-goal").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("night-form").requestSubmit(); }
});
$("night-close").addEventListener("click", () => $("night").close());
window.addEventListener("focus", lookAtNight);
document.addEventListener("visibilitychange", () => { if (!document.hidden) lookAtNight(); });
lookAtNight();
