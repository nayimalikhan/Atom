"use strict";
// A call: talk, pause, and Atom answers out loud, then listens again. No button in between. Loaded after page.js.

const GOODBYE = /^\W*(?:(?:ok(?:ay)?|alright|all right|great|thanks?|thank you|atom|please|you can|now)[\s,.!]+)*(?:hang up|(?:end|stop|finish) (?:the |this |our )?call|(?:good)?bye(?:[\s,-]*bye)?|talk (?:to you )?later|that['’]?s (?:all|it)(?: for (?:now|today))?)(?:[\s,.!]+(?:now|for now|thanks?|thank you|atom|please|bye|goodbye))*\W*$/i;
const ONLY_A_SOUND = /^\W*(?:(?:u+h+|u+m+|h+m+|m+|mm-?hmm|ah+|oh)\W*)+$/i;
const CUT_IN = `${TABLET ? "Tap" : "Click"} the atom to cut in.`;
const SILENCE = 90; // seconds without a word before the call ends by itself

async function startCall() {
  if (call || recorder || busy || !state) return;
  if (!state.speech.ready) { setUpSpeech(); return; }
  quiet();
  const mine = call = { hearing: false, last: performance.now(), spoke: 0, failed: 0, working: false }; // also keeps a second press out
  drawCall();
  tell("Calling…");
  speech?.speak(new SpeechSynthesisUtterance("")); // browsers allow speech only if it begins with a click
  // Without echo removal the Mac doesn't turn its own sound down, and Atom doesn't listen while it speaks anyway.
  const mic = await microphone({ echoCancellation: false, noiseSuppression: true, autoGainControl: true });
  if (!mic || call !== mine) { mic?.getTracks().forEach((t) => t.stop()); if (call === mine) endCall(null); return; }
  mine.mic = mic;
  try {
    mine.sound = new AudioContext();
    await mine.sound.audioWorklet.addModule("/listen.js");
    await mine.sound.resume();
    mine.ear = new AudioWorkletNode(mine.sound, "turns", { numberOfOutputs: 1 });
    mine.sound.createMediaStreamSource(mic).connect(mine.ear).connect(mine.sound.destination); // it gives out silence, and keeps running
  } catch { if (call === mine) endCall("I couldn’t start the call. Please try again."); return; }
  if (call !== mine) return;
  mine.ear.port.onmessage = ({ data }) => { if (call === mine) (data.said ? heard(data) : beat(data)); };
  mic.getTracks()[0].onended = () => { if (call === mine) endCall("The microphone went away, so the call ended."); };
  warm();
  show("chat");
}

// Keeps the speech model ready while the call is on.
function warm() { call.warmed = performance.now(); post("/api/listen", {}).catch(() => {}); }

const speaking = () => Boolean(speech && (speech.speaking || speech.pending));

// Comes from the sound itself many times a second, so it also works while Atom is behind other windows.
function beat({ level, talking }) {
  const now = performance.now();
  if (speaking()) call.spoke = now;
  const free = !busy && !call.working && now - call.spoke > 250;
  if (free !== call.hearing) {
    call.hearing = free;
    call.ear.port.postMessage(free ? "hear" : "wait");
    if (free) { call.last = now; mood("listening"); }
    tell(free ? "I’m listening. I’ll answer when you pause." : speaking() ? CUT_IN : "One moment…");
    drawCall();
  } else if (!free && speaking() && passing !== CUT_IN) tell(CUT_IN);
  document.documentElement.style.setProperty("--level", free ? Math.min(1, level * 9).toFixed(2) : 0);
  if (!free) return;
  if (talking) call.last = now;
  else if (now - call.last > SILENCE * 1000) endCall("I didn’t hear anything for a while, so I ended the call.");
  if (now - call.warmed > 40_000) warm();
}

async function heard({ said, rate }) {
  const mine = call;
  if (mine.working || busy) return;
  mine.working = true;
  mood("thinking");
  const { text, problem } = await hear(await smaller(said, rate), "/api/hear?call=1");
  if (call !== mine) return;
  mine.working = false;
  if (problem) {
    if (++mine.failed > 2) { endCall(problem); return; }
    say(problem);
    return;
  }
  mine.failed = 0;
  if (!text || ONLY_A_SOUND.test(text)) return;
  if (GOODBYE.test(text)) { endCall(); say("Talk soon."); return; }
  showMessage({ role: "user", text });
  show("chat");
  if (wantsPace(text)) return;
  await run("/api/chat", { text, choice: choice(), call: true });
}

// The same sound at the speed the speech model wants.
async function smaller(sound, rate) {
  const offline = new OfflineAudioContext(1, Math.max(1, Math.ceil((sound.length * 16000) / rate)), 16000);
  const source = offline.createBufferSource(), buffer = offline.createBuffer(1, sound.length, rate);
  buffer.copyToChannel(sound, 0);
  source.buffer = buffer;
  source.connect(offline.destination);
  source.start();
  return Int16Array.from((await offline.startRendering()).getChannelData(0), (v) => Math.max(-1, Math.min(1, v)) * 32767);
}

function endCall(why = "") {
  const over = call;
  if (!over) return;
  call = null;
  over.mic?.getTracks().forEach((t) => { t.onended = null; t.stop(); });
  over.sound?.close().catch(() => {});
  quiet();
  document.documentElement.style.setProperty("--level", 0);
  mood(busy ? "thinking" : "idle");
  if (why !== null) tell(why);
  drawCall();
  setBusy(busy);
}

function drawCall() {
  stayOn(Boolean(call));
  $("talk").lastChild.textContent = call ? "End call" : "Call Atom";
  $("talk").setAttribute("aria-pressed", String(Boolean(call)));
  document.body.classList.toggle("calling", Boolean(call));
  document.querySelector(".hero").setAttribute("aria-label", !call ? "Call Atom" : call.hearing ? "Send what I said" : "Cut in");
}

// On a call, the atom itself cuts in while Atom speaks, and sends at once while the owner speaks.
function cutIn() {
  if (!call) { startCall(); return; }
  if (speaking()) { quiet(); call.spoke = 0; }
  else if (call.hearing) call.ear.port.postMessage("finish");
}

$("talk").addEventListener("click", () => (call ? endCall() : startCall()));
document.querySelector(".hero").addEventListener("click", cutIn);
document.addEventListener("keydown", (e) => {
  if (!call || document.querySelector("dialog[open]")) return;
  if (e.key === "Escape") endCall();
  else if (e.key === " " && !e.target.closest("input, textarea, button, select")) { e.preventDefault(); cutIn(); }
});
