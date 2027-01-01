"use strict";
const $ = (id) => document.getElementById(id);
const log = $("log"), open = $("open"), main = $("chat");
let call = null; // the call that is on, if any. See call.js
const TABLET = Boolean(window.AtomTablet); // Atom's tablet app, which shows this same page. See tablet.js
const stayOn = (on) => window.AtomTablet?.awake?.(on); // the tablet's screen, while Atom listens
let discussing = false, busy = false, state = null, shown = 0, waitingFor = "", oldest = 0;

// Everything from Atom is placed on the page as text, never as HTML.
function el(tag, text = "", className = "") {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.append(document.createElementNS("http://www.w3.org/2000/svg", "use"));
  svg.firstChild.setAttribute("href", `#i-${name}`);
  return svg;
}

const mood = (name) => { document.body.dataset.state = name; };

// The right side is the day until a reply needs the space.
function show(view) {
  const chat = view === "chat";
  $("home").hidden = view !== "home";
  $("shift").hidden = view !== "shift";
  $("back").hidden = view === "home";
  main.hidden = !chat;
  $("show-chat").hidden = chat;
  if (chat) main.scrollTop = main.scrollHeight;
  waitingFor = "";
  drawNeeds();
}

// One quiet line under the greeting: the day, or what Atom is doing right now.
let day = null, passing = "";
function tell(text = "", bad = false) {
  passing = text;
  $("hint").textContent = text || day?.brief || "";
  $("hint").className = bad ? "error" : "";
}

function add(node, where = log) {
  const nearEnd = main.scrollHeight - main.scrollTop - main.clientHeight < 120;
  where.append(node);
  if (nearEnd) main.scrollTop = main.scrollHeight;
  return node;
}

function showMessage(m) {
  if (m.role === "note") return add(el("p", m.text, "line bad"));
  if (m.role === "kept") {
    const line = add(el("div", "", "line kept"));
    const said = el("div");
    render(said, m.text);
    line.append(icon("check"), said);
    return line;
  }
  if (m.role === "user") return add(el("div", m.text, "message user"));
  const box = add(el("div", "", "message"));
  render(box, m.text);
  const time = m.first_ms ? `first words in ${(m.first_ms / 1000).toFixed(1)}s` : "";
  const meta = [m.role === "notice" ? new Date(m.at * 1000).toLocaleTimeString([], { timeStyle: "short" }) : doneBy(m.brain), time, m.private ? "kept on this Mac" : ""].filter(Boolean).join(" · ");
  if (meta) box.append(el("div", meta, m.private ? "meta private" : "meta"));
  return box;
}

const VERBS = {
  answer: "Answered, using", save_file: "Save", delete_file: "Delete", read_file: "Read", list_files: "Look in the Atom folder",
  remember: "Remember", forget: "Forget memory", add_to_list: "Add to the list", finish_item: "Tick off", find_email: "Search Gmail", find_in_drive: "Search Drive", read_drive_file: "Read",
  read_email: "Read an email", draft_email: "Draft an email", send_draft: "Send an email", archive_newsletter: "Archive a newsletter",
  see_calendar: "Look at the calendar", add_event: "Add an event", change_event: "Change an event", cancel_event: "Cancel an event",
  answer_invite: "Answer an invitation", see_channels: "Look at YouTube", see_workflows: "Look at n8n", see_failure: "Look at a failed run",
  share: "Share", tell_admin_agent: "Tell the Admin agent", backup: "Back up", night_shift: "Night shift:", discussion: "Discussion between Claude and GPT",
};
const OUTCOMES = { done: "done", waiting: "waiting for you", refused: "not allowed", failed: "failed", unknown: "cut off, please check", started: "started", approved: "approved by you", rejected: "rejected by you" };

function showAction(e) {
  const what = `${VERBS[e.tool] || e.tool}${e.target ? " " + e.target : ""}`;
  const mark = e.status === "done" ? (e.checked ? " and checked" : "") : "";
  const why = e.status === "refused" || e.status === "failed" ? ` ${e.text}` : "";
  const line = el("p", "", `line ${e.status === "done" ? "done" : why ? "bad" : ""}`);
  line.append(icon(e.status === "done" ? "check" : why ? "close" : "dot"), el("span", `${what}, ${OUTCOMES[e.status] || e.status}${mark}.${why}`));
  add(line);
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
  card.append(el("p", `${title.replace(/\.$/, "")}?`, "title"), el("p", "I need your yes before I do this.", "note"));
  if (rest.join("\n").trim()) card.append(el("pre", rest.join("\n").trim()));
  let phrase = null;
  if (a.level === "confirm") {
    const label = el("label", "This one is important. To go ahead, type “Yes, I confirm”.");
    phrase = el("input");
    phrase.autocomplete = "off";
    label.append(phrase);
    card.append(label);
  }
  const row = el("div", "", "row");
  const approve = button("Approve", phrase ? "yes danger" : "yes", () => run("/api/approve", { id: a.id, phrase: phrase?.value || "" }));
  row.append(
    approve,
    button("Reject", "plain", async () => { await post("/api/reject", { id: a.id }); refresh(); }),
  );
  card.append(row);
  return card;
}

function taskCard(t) {
  const card = el("div", "", "card");
  card.append(el("p", "I didn’t finish this", "title"), el("p", t.goal.slice(0, 300), "note"));
  const row = el("div", "", "row");
  row.append(
    button("Carry on", "yes", () => run("/api/chat", { resume: t.id, choice: choice() })),
    button("Leave it", "plain", async () => { await post("/api/dismiss", { id: t.id }); refresh(); }),
  );
  card.append(row);
  return card;
}

// Atom is always the one speaking. A quiet line under each reply says who helped.
const CLOUD = { claude: "Claude", gpt: "GPT" };
function doneBy(brain) {
  if (brain === "both") return "Atom, with Claude and GPT together";
  const [worker, checker] = (brain || "").split("+"); // "gpt+claude": GPT did it and Claude checked it
  if (!CLOUD[worker]) return worker === "local" ? "Atom, on this Mac" : "Atom";
  return `Atom, with ${CLOUD[worker]}’s help${CLOUD[checker] ? `, checked by ${CLOUD[checker]}` : ""}`;
}

const choice = () => ($("mac-only").checked ? "local" : "auto");

// Before a cloud AI sees anything private, the owner sees exactly the same thing here first.
function shareCard(s) {
  const card = el("div", "", "card");
  card.append(el("p", `Share this with ${s.to}?`, "title"), el("p", `Why: ${s.why}. It leaves this Mac only if you say yes, and only this once.`, "note"));
  for (const part of s.parts) card.append(el("p", part.from, "note"), el("pre", part.text));
  const row = el("div", "", "row");
  row.append(
    button("Share once", "yes", () => run("/api/chat", { share: s.id })),
    button("Keep it on this Mac", "plain", async () => { await post("/api/keep", { id: s.id }); refresh(); }),
  );
  card.append(row);
  return card;
}

async function post(path, body) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "Atom said no. Reopen its window from the Mac.");
  return response;
}

function setBusy(on) {
  busy = on;
  document.querySelectorAll("#ask button, #open button, #open-here button, [data-wait]").forEach((b) => { b.disabled = on && !(call && b.matches("[data-talk]")); }); // a call can always be ended
}

async function read(path, body, each) {
  const reader = (await post(path, body)).body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    for (const line of lines) each(JSON.parse(line));
  }
}

// Keeps up with an answer, but a long one stays at its beginning, where reading starts.
function follow() {
  const asked = [...log.querySelectorAll(".message.user")].at(-1);
  const start = asked ? asked.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop - 12 : Infinity;
  main.scrollTop = Math.min(main.scrollHeight, start);
}

// What each side of a discussion thinks, as it goes.
function talkLine(e) {
  const line = el("div", "", "line plan"), what = e.who === "goal" ? "The goal" : CLOUD[e.who] || `Round ${e.number}`;
  line.append(el("strong", what));
  for (const doubt of e.doubts || []) line.append(el("p", doubt));
  line.append(el("p", e.text));
  for (const [name, value] of [["Target", e.target], ["By", e.by], ["Limits", e.limits]]) if (value) line.append(el("p", `${name}: ${value}`));
  if (e.good) line.append(el("p", `A good answer: ${e.good}`));
  if (e.facts?.length) line.append(el("p", `What I told them about you: ${e.facts.join(" ")}`));
  if (e.habits?.length) line.append(el("p", `How you usually choose: ${e.habits.join(" ")}`));
  return line;
}

// While GPT and Claude discuss something, the box stays open so the owner can steer them.
function letIn(on) {
  if (on === discussing) return;
  discussing = on;
  $("text").dataset.usual ??= $("text").placeholder;
  $("text").placeholder = on ? "Add something, and I’ll pass it on" : $("text").dataset.usual;
  const send = document.querySelector("#ask [type=submit]");
  if (send) send.disabled = on ? false : busy;
}

async function stepIn(text) {
  $("text").value = "";
  add(el("p", `You added: ${text}`, "line"));
  try { await post("/api/step-in", { text }); }
  catch (error) { add(el("p", error.message, "line bad")); $("text").value = text; }
}

async function run(path, body) {
  if (busy) return;
  setBusy(true);
  tell();
  show("chat");
  const waiting = add(el("p", "", "line wait")), waitingText = el("span");
  const small = el("span", "", "orb small");
  small.append(el("i"), el("i"), el("b"));
  waiting.append(small, waitingText);
  mood("thinking");
  let box = null, text = "", needsYes = false, by = "atom";
  const boxes = [];
  startSpeaking();
  try {
    await read(path, body, (e) => {
      if (e.type === "ack") waitingText.textContent = e.text;
      else if (e.type === "brain") { by = e.name; waitingText.textContent = by === "both" ? "Claude and GPT are working on it…" : CLOUD[by] ? `I’m on it, with ${CLOUD[by]}’s help…` : "Thinking on this Mac…"; }
      else if (e.type === "checking") waitingText.textContent = `${CLOUD[e.name]} is checking it…`, speakAlong(text, true);
      else if (e.type === "checked") by += `+${e.name}`;
      else if (e.type === "text") {
        if (!box) { box = add(el("div", "", "message")); boxes.push(box); text = ""; speaker.done = 0; }
        text += e.text;
        render(box, text);
        speakAlong(text);
        follow();
      } else {
        if (e.type === "plan") {
          const plan = el("div", "", "line plan"), steps = el("ol");
          e.steps.forEach((s) => steps.append(el("li", s)));
          plan.append("The plan:", steps);
          add(plan);
        } else if (e.type === "talk") add(talkLine(e));
        else if (e.type === "discussing") letIn(e.on);
        else if (e.type === "action") showAction(e);
        else if (e.type === "redo") { boxes.splice(0).forEach((b) => b.remove()); if (e.better) speaker.room = 0; else startSpeaking(); } // a better version isn’t read out again
        else if (e.type === "note") add(el("p", e.text, "line"));
        else if (e.type === "error" || e.type === "stopped") { add(el("p", e.text, "line bad")); if (call) say(e.text); }
        if (e.type === "approval") needsYes = true;
        else if (e.type !== "done" && e.type !== "held") box = null;
      }
    });
  } catch (error) {
    const trouble = error instanceof TypeError ? "I lost touch with Atom. Is it still running?" : error.message;
    add(el("p", trouble, "line bad"));
    if (call) say(trouble);
  }
  if (boxes.length) boxes.at(-1).append(el("div", doneBy(by), "meta"));
  speakAlong(text, true);
  if (needsYes && speaker.on()) say("I need your yes on the screen.");
  waiting.remove();
  letIn(false);
  if (document.body.dataset.state === "thinking") mood("idle");
  setBusy(false);
  await refresh(false);
  lookAtDay(true);
  if (!call) $("text").focus();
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
    oldest = state.messages[0]?.id || newest + 1;
    state.messages.forEach(showMessage);
    main.scrollTop = main.scrollHeight;
  }
  shown = newest;
  const key = state.claude.key || state.gpt.key, cloud = key && state.spending.stop > 0, local = state.local || state.local_asleep;
  $("status").textContent = cloud && local ? "" : cloud ? "No AI on this Mac yet, so private things must wait"
    : key ? "Claude and GPT need a monthly limit in Settings" : local ? "" : "No AI is ready yet. Open Settings to add one.";
  const hour = new Date().getHours(), part = hour < 5 ? "evening" : hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening";
  $("hello").textContent = `Good ${part}${state.name ? `, ${state.name}` : ""}.`;
  $("banner").hidden = !state.stopped && !state.spending.warning;
  $("banner").textContent = state.stopped ? "Everything is stopped. Nothing will run until you turn Atom back on." : "This month’s spending has passed your warning amount.";
  $("stop").textContent = state.stopped ? "Turn back on" : "Stop everything";
  drawNeeds();
  if (state.busy && !busy) { setBusy(true); setTimeout(async () => { setBusy(false); await refresh(); }, 2000); }
}

// Everything that waits is at home, one line each. Only what a reply has just asked for appears under it, in full.
const atHome = new Set();
function drawNeeds() {
  if (!state) return;
  const home = main.hidden, cards = JSON.stringify([home, state.approvals, state.shares, state.tasks]);
  if (cards === waitingFor) return;
  waitingFor = cards;
  const every = [...state.approvals.map((a) => [a, approvalCard]), ...state.shares.map((s) => [s, shareCard]), ...state.tasks.map((t) => [t, taskCard])];
  const full = home ? every : every.filter(([thing]) => !atHome.has(thing.id));
  if (home) every.forEach(([thing]) => atHome.add(thing.id));
  const nodes = full.map(([thing, card]) => (home ? inBrief(thing, card) : card(thing)));
  open.replaceChildren(...(home ? nodes : []));
  $("open-here").replaceChildren(...(home ? [] : nodes));
  $("needs").hidden = !every.length;
  $("needs-count").textContent = every.length;
  if (!home && full.length) main.scrollTop = main.scrollHeight;
}

// "Speak faster" is for this page itself, so no AI is needed.
function wantsPace(text) {
  const wanted = text.match(/^\W*(?:(?:atom|please|can|could|you)[\s,]+)*(?:speak|talk)(?: to me)?(?: a (?:bit|little)| much| even)? (faster|quicker|slower)(?: please)?[.!?]*$/i);
  if (wanted) { changePace(/slower/i.test(wanted[1]) ? -1 : 1); main.scrollTop = main.scrollHeight; }
  return Boolean(wanted);
}

$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("text").value.trim();
  if (text && discussing) { stepIn(text); return; }
  if (!text || busy) return;
  showMessage({ role: "user", text });
  $("text").value = "";
  show("chat");
  if (wantsPace(text) || wantsShift(text)) return;
  main.scrollTop = main.scrollHeight;
  run("/api/chat", { text, choice: choice() });
  $("mac-only").checked = false;
});
$("text").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); $("ask").requestSubmit(); }
});
$("stop").addEventListener("click", async () => { quiet(); await post("/api/stop", { on: !state?.stopped }); await refresh(); lookAtDay(); });

// Speaking: the Mac's own voices read the start of a reply. Nothing is sent anywhere, and nothing extra is loaded.
const speech = window.speechSynthesis;
const speaker = { room: 0, done: 0, on: () => Boolean(speech) && ($("speak").checked || Boolean(call)) };

// Only voices that run on this Mac. Some browsers also list online ones.
const voices = () => (speech?.getVoices() || []).filter((v) => v.localService && v.lang.startsWith("en"));

function bestVoice() {
  const all = voices(), grade = (v) => (/premium/i.test(v.name) ? 3 : /enhanced/i.test(v.name) ? 2 : v.default ? 1 : 0);
  return all.find((v) => v.voiceURI === localStorage.getItem("voice")) || all.sort((a, b) => grade(b) - grade(a))[0];
}

// How fast Atom speaks: 1 is a calm reading voice, 2 is twice as fast.
const PACES = [1, 1.5, 2, 2.5, 3];
const pace = () => PACES.find((p) => p === Number(localStorage.getItem("pace"))) || 2;
// The browser's own number for each, measured on a Mac. Its scale isn't even: 1.4 is already twice as fast, and 2 about four times.
const MAC_RATE = { 1: 1, 1.5: 1.17, 2: 1.4, 2.5: 1.5, 3: 1.67 };

function changePace(step) {
  const next = PACES[Math.min(PACES.length - 1, Math.max(0, PACES.indexOf(pace()) + step))], same = next === pace();
  localStorage.setItem("pace", next);
  quiet();
  const words = same ? `This is as ${step > 0 ? "fast" : "slow"} as I go.` : `I’ll speak ${step > 0 ? "faster" : "slower"} from now on. How is this?`;
  showMessage({ role: "atom", text: words, brain: "atom", at: Date.now() / 1000 });
  if (speaker.on()) say(words);
}

function say(text) {
  const voice = bestVoice();
  if (!voice || !text) return;
  const words = new SpeechSynthesisUtterance(text);
  words.voice = voice;
  words.lang = voice.lang;
  words.pace = pace();
  words.rate = MAC_RATE[words.pace];
  words.onstart = () => { if (!recorder) mood("speaking"); };
  words.onend = () => { if (document.body.dataset.state === "speaking" && !speech.pending) mood(busy ? "thinking" : "idle"); };
  speech.speak(words);
}

function quiet() { speech?.cancel(); speaker.room = speaker.done = 0; }

// About the same time out loud at any speed. On a call there is no screen to look at, so more is said.
const room = () => (call ? 600 : 260) * pace();

function startSpeaking() {
  quiet();
  if (!speaker.on()) return;
  speech.speak(new SpeechSynthesisUtterance("")); // browsers allow speech only if it begins with a click
  speaker.room = room();
}

// Speaks whole sentences as they arrive, then leaves the rest to the screen.
function speakAlong(text, last = false) {
  if (!speaker.on() || !speaker.room) return;
  const plain = aloud(text);
  const ends = [...plain.matchAll(/[.!?](?=\s)|\n/g)].map((m) => m.index + 1);
  if (last) ends.push(plain.length);
  for (const end of ends) {
    if (end <= speaker.done) continue;
    const part = plain.slice(speaker.done, end).trim();
    speaker.done = end;
    if (!part) continue;
    if (part.length > speaker.room && speaker.room < room()) { speaker.room = 0; say("The rest is on the screen."); return; }
    say(part);
    speaker.room = Math.max(1, speaker.room - part.length);
  }
}

$("speak").checked = localStorage.getItem("speak") !== "off";
$("speak").addEventListener("change", () => {
  localStorage.setItem("speak", $("speak").checked ? "on" : "off");
  if (!$("speak").checked) quiet();
});

// Talking: the sound goes only to Atom on this Mac, which sends back the words.
let recorder = null;

async function samples(blob) {
  const context = new AudioContext();
  const sound = await context.decodeAudioData(await blob.arrayBuffer()).finally(() => context.close());
  const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil(sound.duration * 16000)), 16000);
  const source = offline.createBufferSource();
  source.buffer = sound;
  source.connect(offline.destination);
  source.start();
  const floats = (await offline.startRendering()).getChannelData(0);
  return Int16Array.from(floats, (v) => Math.max(-1, Math.min(1, v)) * 32767);
}

// The atom swells with the voice, so it is clear that the microphone works.
function showLevel(mic) {
  const context = new AudioContext(), meter = context.createAnalyser(), wave = new Uint8Array(256);
  meter.fftSize = 256;
  context.createMediaStreamSource(mic).connect(meter);
  const draw = () => {
    if (!recorder) { context.close(); document.documentElement.style.setProperty("--level", 0); return; }
    meter.getByteTimeDomainData(wave);
    const loud = Math.sqrt(wave.reduce((sum, v) => sum + (v - 128) ** 2, 0) / wave.length) / 40;
    document.documentElement.style.setProperty("--level", Math.min(1, loud).toFixed(2));
    requestAnimationFrame(draw);
  };
  draw();
}

function recordButton(on) {
  mood(on ? "listening" : "idle");
  tell(on ? `Listening. Press the microphone again when you’ve finished${TABLET ? "" : ", or Esc to cancel"}.` : "");
  stayOn(on);
  $("record").setAttribute("aria-pressed", String(on));
  $("record").firstChild.firstChild.setAttribute("href", on ? "#i-check" : "#i-mic");
}

async function setUpSpeech() {
  if (TABLET) { tell("I can’t hear you yet. Press Call Atom on your Mac once, and it sets that up.", true); return; }
  show("chat");
  const card = add(el("div", "", "card"));
  card.append(el("p", `To hear you, I need a one-time ${state.speech.size_mb} MB download. After that, your speech is turned into text on this Mac and never leaves it.`));
  const row = card.appendChild(el("div", "", "row"));
  row.append(
    button("Download", "yes", async () => {
      row.remove();
      const line = card.appendChild(el("p", "Starting the download…", "note"));
      setBusy(true);
      try {
        await read("/api/get-speech", {}, (e) => {
          if (e.type === "progress") line.textContent = e.percent < 95 ? `Downloading… ${e.percent}%` : "Unpacking…";
          else line.textContent = e.type === "ready" ? "Ready. Call me, or press the microphone to dictate." : e.text;
        });
      } catch (error) { line.textContent = error.message; }
      setBusy(false);
      refresh(false);
    }),
    button("Not now", "plain", () => card.remove()),
  );
}

// What came back for a stretch of sound: the words, or what went wrong.
async function hear(sound, path = "/api/hear") {
  try {
    const response = await fetch(path, { method: "POST", body: sound }), answer = await response.json();
    return response.ok ? { text: answer.text || "" } : { text: "", problem: answer.error };
  } catch { return { text: "", problem: "I couldn’t read that recording. Please try again." }; }
}

async function microphone(wishes) {
  try { return await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, ...wishes } }); }
  catch { tell(`I can’t use the microphone. Allow it for Atom in ${TABLET ? "this tablet’s Settings, Apps, Atom, Permissions" : "System Settings, Privacy & Security, Microphone"}.`, true); return null; }
}

// Record: the words land in the box, for the owner to check, change and send.
async function record() {
  if (recorder) { recorder.stop(); return; }
  quiet();
  if (busy || !state || call) return;
  if (!state.speech.ready) { setUpSpeech(); return; }
  const mic = await microphone();
  if (!mic) return;
  const parts = [];
  recorder = new MediaRecorder(mic);
  const limit = setTimeout(() => recorder?.stop(), 290_000);
  recorder.ondataavailable = (e) => parts.push(e.data);
  recorder.onstop = async () => {
    const type = recorder.mimeType, cancelled = recorder.cancelled;
    recorder = null;
    clearTimeout(limit);
    mic.getTracks().forEach((t) => t.stop());
    recordButton(false);
    if (cancelled) return;
    tell("Writing down what you said…");
    setBusy(true);
    const { text, problem } = await samples(new Blob(parts, { type })).then((sound) => hear(sound), () => ({ text: "", problem: "I couldn’t read that recording. Please try again." }));
    setBusy(false);
    if (!text) { tell(problem || "I didn’t catch any words. Please try again.", true); return; }
    tell(`Check it, then press ${TABLET ? "the arrow" : "Enter"} to send.`);
    const box = $("text"), before = box.value.slice(0, box.selectionStart).trimEnd(), after = box.value.slice(box.selectionEnd).trimStart();
    box.value = [before, text, after].filter(Boolean).join(" ");
    box.focus();
    box.selectionStart = box.selectionEnd = before.length + text.length + (before ? 1 : 0);
  };
  recorder.start();
  recordButton(true);
  showLevel(mic);
  post("/api/listen", {}).catch(() => {});
}
$("record").addEventListener("click", record);
for (const idea of ["Make a packing list for a weekend trip and save it", "What’s in my Atom folder?", "Help me think through a decision"]) {
  $("ideas").append(button(idea, "", () => { $("text").value = idea; $("ask").requestSubmit(); }));
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && recorder) { recorder.cancelled = true; recorder.stop(); } });

$("new-chat").addEventListener("click", async () => {
  try { await post("/api/new-chat", {}); log.replaceChildren(); await refresh(); show("chat"); }
  catch (error) { tell(error.message, true); }
  $("text").focus();
});
window.addEventListener("focus", () => { if (!busy) refresh(); });

$("show-settings").addEventListener("click", () => {
  $("name").value = state.name;
  $("warn").value = state.spending.warn;
  $("limit").value = state.spending.stop;
  $("key").value = $("gpt-key").value = $("settings-error").textContent = "";
  $("claude-state").textContent = state.claude.key ? "A Claude key is saved. Leave the box empty to keep it." : "No Claude key yet.";
  $("gpt-state").textContent = state.gpt.key ? "A GPT key is saved. Leave the box empty to keep it." : "No GPT key yet.";
  $("spent").value = state.spending.stop ? Math.min(1, state.spending.month / state.spending.stop) : 0;
  $("spent-text").textContent = `$${state.spending.month.toFixed(2)} spent this month, before tax.`;
  $("voice").replaceChildren(...voices().map((v) => new Option(`${v.name} (${v.lang})`, v.voiceURI, false, v === bestVoice())));
  $("pace").value = pace();
  $("settings").showModal();
});
$("settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = { name: $("name").value.trim(), monthly_usd: { warn: Number($("warn").value), stop: Number($("limit").value) } };
  if ($("key").value.trim()) body.key = $("key").value.trim();
  if ($("gpt-key").value.trim()) body.gpt_key = $("gpt-key").value.trim();
  try { await post("/api/settings", body); if ($("voice").value) localStorage.setItem("voice", $("voice").value); localStorage.setItem("pace", $("pace").value); $("settings").close(); refresh(); }
  catch (error) { $("settings-error").textContent = error.message; }
});
$("try-voice").addEventListener("click", () => {
  const kept = ["voice", "pace"].map((k) => [k, localStorage.getItem(k)]);
  quiet();
  for (const k of ["voice", "pace"]) localStorage.setItem(k, $(k).value);
  say("Good to see you. This is how fast I’ll read my answers to you.");
  for (const [k, v] of kept) v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v);
});
$("settings-close").addEventListener("click", () => $("settings").close());

$("show-activity").addEventListener("click", async () => {
  await refresh();
  $("activity-list").replaceChildren(...state.activity.map((a) => {
    const detail = JSON.parse(a.detail);
    const when = new Date(a.at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    const item = el("li", `${VERBS[a.action] || a.action} ${detail.name || ""}`);
    item.append(el("small", `${when} · ${OUTCOMES[a.status] || a.status}${detail.why ? ` (${detail.why})` : ""}`));
    return item;
  }));
  $("activity").showModal();
});
$("activity-close").addEventListener("click", () => $("activity").close());

refresh().then(() => lookAtDay());
