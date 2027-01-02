"use strict";
// The home screen's atom: it stays in place and turns with real depth. Electrons and orbits pass behind the
// centre and come round in front, larger and brighter as they get closer. It rests whenever it can't be seen.
(() => {
  const canvas = document.getElementById("atom"), pen = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)"), dark = matchMedia("(prefers-color-scheme: dark)");
  const TAU = Math.PI * 2, STEPS = 54, NEAR = 3.4, TRAIL = 18;
  const MOODS = { // turn: how fast it all rotates, run: how fast electrons go, tail: how much of a trail they leave
    idle: { turn: 0.32, run: 1.1, tail: 0.5, hue: 0 },
    listening: { turn: 0.5, run: 1.6, tail: 0.5, hue: 1 },
    thinking: { turn: 1.5, run: 5.2, tail: 1.5, hue: 0 },
    speaking: { turn: 0.6, run: 1.8, tail: 0.7, hue: 0 },
  };
  const BLUE = { light: ["#c9f1ff", "#4d8dff", "#1a37b4", [36, 80, 224]], dark: ["#d4f4ff", "#5b98ff", "#1d3fc4", [138, 166, 255]] };
  const RED = { light: ["#ffe1d8", "#ff6a52", "#a31d16", [190, 45, 35]], dark: ["#ffe1d8", "#ff7a63", "#b3261e", [255, 145, 135]] };
  // Three orbits, each tilted its own way.
  const orbits = [0, 1, 2].map((n) => {
    const spin = (n * Math.PI) / 3, lean = 1.18;
    return {
      a: [Math.cos(spin), Math.sin(spin), 0],
      b: [-Math.sin(spin) * Math.cos(lean), Math.cos(spin) * Math.cos(lean), Math.sin(lean)],
      phase: n * 2.4, way: n === 1 ? -1 : 1,
    };
  });
  const now = { ...MOODS.idle, turned: 0.6, ran: 0, level: 0 };
  let last = 0, seen = true, waiting = 0;

  function place(orbit, angle, turned, size) {
    const c = Math.cos(angle), s = Math.sin(angle);
    const x = orbit.a[0] * c + orbit.b[0] * s, y = orbit.a[1] * c + orbit.b[1] * s, z = orbit.a[2] * c + orbit.b[2] * s;
    const cy = Math.cos(turned), sy = Math.sin(turned), tilt = 0.34 + 0.14 * Math.sin(turned * 0.7);
    const x1 = x * cy + z * sy, z1 = z * cy - x * sy;
    const y2 = y * Math.cos(tilt) - z1 * Math.sin(tilt), z2 = y * Math.sin(tilt) + z1 * Math.cos(tilt);
    const scale = (NEAR / (NEAR - z2)) * size * 0.345;
    return { x: size / 2 + x1 * scale, y: size / 2 + y2 * scale, z: z2 };
  }

  function draw(time) {
    const ratio = Math.min(2, devicePixelRatio || 1), size = canvas.clientWidth;
    if (!size) return;
    if (canvas.width !== Math.round(size * ratio) || canvas.height !== canvas.width) canvas.width = canvas.height = Math.round(size * ratio);
    pen.setTransform(ratio, 0, 0, ratio, 0, 0);
    pen.clearRect(0, 0, size, size);
    const [shine, body, shade, ink] = (now.hue > 0.5 ? RED : BLUE)[dark.matches ? "dark" : "light"];
    const colour = (alpha) => `rgba(${ink}, ${alpha})`, near = (z) => (z + 1) / 2;
    const speaking = document.body.dataset.state === "speaking" ? 0.5 + 0.5 * Math.sin(time * 7) : 0;
    const pieces = [];
    for (const orbit of orbits) {
      const points = Array.from({ length: STEPS + 1 }, (_, n) => place(orbit, (n / STEPS) * TAU, now.turned, size));
      for (let n = 0; n < STEPS; n++) {
        const from = points[n], to = points[n + 1], z = (from.z + to.z) / 2;
        pieces.push({ z, draw() {
          pen.strokeStyle = colour(0.1 + 0.42 * near(z));
          pen.lineWidth = size * (0.004 + 0.007 * near(z));
          pen.beginPath(); pen.moveTo(from.x, from.y); pen.lineTo(to.x, to.y); pen.stroke();
        } });
      }
      const angle = orbit.phase + orbit.way * now.ran;
      for (let n = TRAIL; n >= 0; n--) {
        const spot = place(orbit, angle - orbit.way * now.tail * (n / TRAIL), now.turned, size), fade = 1 - n / (TRAIL + 1);
        pieces.push({ z: spot.z + 0.001, draw() {
          const r = size * (0.014 + 0.02 * near(spot.z)) * (n ? fade : 1);
          if (n) pen.fillStyle = colour(0.16 * fade * fade * near(spot.z));
          else {
            const bead = pen.createRadialGradient(spot.x - r * 0.35, spot.y - r * 0.4, 0, spot.x, spot.y, r * 1.1);
            bead.addColorStop(0, shine); bead.addColorStop(0.6, body); bead.addColorStop(1, shade);
            pen.fillStyle = bead;
          }
          pen.globalAlpha = n ? 1 : 0.55 + 0.45 * near(spot.z);
          pen.beginPath(); pen.arc(spot.x, spot.y, r, 0, TAU); pen.fill();
          pen.globalAlpha = 1;
        } });
      }
    }
    const radius = size * (0.15 + 0.07 * now.level + 0.022 * speaking), mid = size / 2;
    pieces.push({ z: 0, draw() {
      const glow = pen.createRadialGradient(mid, mid, radius * 0.6, mid, mid, radius * 2.1);
      glow.addColorStop(0, colour(0.26 + 0.2 * Math.max(now.level, speaking))); glow.addColorStop(1, colour(0));
      pen.fillStyle = glow; pen.beginPath(); pen.arc(mid, mid, radius * 2.1, 0, TAU); pen.fill();
      const ball = pen.createRadialGradient(mid - radius * 0.36, mid - radius * 0.42, radius * 0.05, mid, mid, radius * 1.05);
      ball.addColorStop(0, shine); ball.addColorStop(0.45, body); ball.addColorStop(1, shade);
      pen.fillStyle = ball; pen.beginPath(); pen.arc(mid, mid, radius, 0, TAU); pen.fill();
    } });
    pieces.sort((one, two) => one.z - two.z).forEach((piece) => piece.draw());
  }

  function frame(ms) {
    waiting = 0;
    if (!seen || !canvas.clientWidth) return;
    const step = Math.min(0.1, (ms - last) / 1000), mood = MOODS[document.body.dataset.state] || MOODS.idle;
    last = ms;
    for (const key of ["turn", "run", "tail", "hue"]) now[key] += (mood[key] - now[key]) * Math.min(1, step * 5);
    const level = Number(document.documentElement.style.getPropertyValue("--level")) || 0;
    now.level += (level - now.level) * Math.min(1, step * 14);
    if (still.matches) Object.assign(now, { hue: mood.hue });
    else { now.turned += step * now.turn; now.ran += step * now.run; }
    draw(still.matches ? 0 : ms / 1000);
    if (!still.matches || document.body.dataset.state === "listening") wake();
  }

  // Asking for a frame only when one is due keeps the Mac cool, and an idle atom rests while another app is in front.
  function wake() {
    if (waiting) return;
    const idle = document.body.dataset.state === "idle";
    if (idle && last && !document.hasFocus()) return;
    waiting = setTimeout(() => requestAnimationFrame(frame), idle ? 45 : 28);
  }

  // Hidden windows get no frames from the browser, and a covered home screen gets none from here.
  new IntersectionObserver(([entry]) => { seen = entry.isIntersecting; if (seen) wake(); }).observe(canvas);
  new ResizeObserver(() => draw(still.matches ? 0 : last / 1000)).observe(canvas); // a resting atom keeps its shape too
  new MutationObserver(wake).observe(document.body, { attributeFilter: ["data-state"] });
  window.addEventListener("focus", wake);
  still.addEventListener("change", wake);
  dark.addEventListener("change", wake);
})();
