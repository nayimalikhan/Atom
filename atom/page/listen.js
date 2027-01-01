"use strict";
// Hears when the owner starts and stops talking, by loudness alone. Runs beside the sound itself, so it never falls behind.

class Turns {
  static STEP = 0.02; // seconds in one look
  constructor(rate, pause = 1.1) {
    this.size = Math.round(rate * Turns.STEP);
    this.ends = Math.round(pause / Turns.STEP);
    this.part = new Float32Array(this.size);
    this.filled = 0;
    this.recent = []; // loudness over the last 3 seconds. Its quietest moment is the room itself
    this.again();
  }

  again() { this.kept = []; this.loud = []; this.talking = false; this.still = 0; this.spoken = 0; }

  // One look. Gives back everything said once the owner has stopped, otherwise null.
  look(part) {
    const level = Math.sqrt(part.reduce((sum, v) => sum + v * v, 0) / part.length);
    this.level = level;
    this.recent.push(level);
    if (this.recent.length > 150) this.recent.shift();
    const room = Math.min(0.05, Math.min(...this.recent)), bar = Math.max(0.006, room * 3);
    this.kept.push(part.slice());
    if (!this.talking) {
      this.loud.push(level > bar);
      if (this.loud.length > 10) this.loud.shift();
      if (this.kept.length > 25) this.kept.shift(); // the half second before, so no first word is cut
      const heard = this.loud.filter(Boolean).length;
      if (heard >= 6) { this.talking = true; this.still = 0; this.spoken = heard; }
      return null;
    }
    if (level > bar * 0.6) { this.still = 0; this.spoken++; } else this.still++;
    return this.still >= this.ends || this.kept.length >= 120 / Turns.STEP ? this.finish() : null;
  }

  // A cough or a click is too short to be words.
  finish() {
    const { kept, spoken } = this;
    this.again();
    if (spoken < 12) return null;
    const all = new Float32Array(kept.length * this.size);
    kept.forEach((p, n) => all.set(p, n * this.size));
    return all;
  }

  feed(sound) {
    let said = null;
    for (const v of sound) {
      this.part[this.filled++] = v;
      if (this.filled === this.size) { this.filled = 0; said = this.look(this.part) || said; }
    }
    return said;
  }
}

if (typeof registerProcessor === "function") {
  registerProcessor("turns", class extends AudioWorkletProcessor {
    constructor() {
      super();
      this.turns = new Turns(sampleRate);
      this.hearing = false;
      this.count = 0;
      this.port.onmessage = ({ data }) => {
        if (data === "finish") this.send(this.turns.finish());
        else { this.hearing = data === "hear"; this.turns.again(); }
      };
    }
    send(said) { if (said) this.port.postMessage({ said, rate: sampleRate }, [said.buffer]); }
    process([input]) {
      if (input[0] && this.hearing) this.send(this.turns.feed(input[0]));
      if (++this.count % 24 === 0) this.port.postMessage({ level: this.hearing ? this.turns.level || 0 : 0, talking: this.turns.talking });
      return true;
    }
  });
}
