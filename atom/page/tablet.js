"use strict";
// Only in Atom's tablet app. It lends the page the tablet's own voice, and leaves the keyboard closed until it's wanted.
if (window.AtomTablet) {
  document.documentElement.classList.add("tablet");
  document.getElementById("text").focus = () => {};

  // A sleeping Mac, a new address or a removed pairing: the app has a screen for each, and finds the way back.
  const ask = window.fetch;
  let missed = 0;
  window.fetch = async (path, options) => {
    try {
      const answer = await ask(path, options);
      if (answer.status === 403 && path === "/api/state") AtomTablet.lost();
      missed = 0;
      return answer;
    } catch (error) {
      if (error instanceof TypeError) {
        if (++missed > 1) AtomTablet.lost();
        else setTimeout(() => window.fetch("/api/state").catch(() => {}), 1500);
      }
      throw error;
    }
  };

  let count = 0;
  const waiting = new Map();
  window.SpeechSynthesisUtterance = class { constructor(text = "") { this.text = text; } };
  Object.defineProperty(window, "speechSynthesis", { value: {
    get speaking() { return waiting.size > 0; },
    get pending() { return waiting.size > 0; },
    getVoices: () => [{ name: "This tablet’s voice", voiceURI: "tablet", lang: "en", localService: true, default: true }],
    speak(words) {
      if (!words.text.trim()) return;
      waiting.set(String(++count), words);
      if (words.pace) AtomTablet.pace?.(words.pace);
      AtomTablet.say(String(count), words.text);
    },
    cancel() { waiting.clear(); AtomTablet.hush(); },
  } });
  // The app calls this when a sentence starts and when it ends.
  window.atomSpoke = (id, what) => {
    const words = waiting.get(id);
    if (!words) return;
    if (what === "end") waiting.delete(id);
    words[what === "end" ? "onend" : "onstart"]?.();
  };
}
