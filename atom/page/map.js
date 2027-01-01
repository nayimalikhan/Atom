"use strict";
// The memory map: the owner in the middle, kinds of things around, and the things themselves. Loaded after more.js.

let map = null, chosen = 0, again = 0;
const shut = new Set(); // the branches the owner has closed
let sorted = false;

const pen = document.createElement("canvas").getContext("2d");
function wide(text, size, weight) { pen.font = `${weight} ${size}px -apple-system, system-ui, sans-serif`; return pen.measureText(text).width; }

function draw(tag, given, ...inside) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(given)) node.setAttribute(name, value);
  node.append(...inside);
  return node;
}

// Kinds on two sides, the fuller ones spread out first, so that neither side grows much longer.
function branches() {
  const all = Object.entries(map.kinds).map(([kind, name]) => ({ kind, name, things: map.things.filter((t) => t.kind === kind).sort((a, b) => b.notes.length - a.notes.length) }))
    .filter((b) => b.things.length).sort((a, b) => b.things.length - a.things.length);
  const sides = [[], []], tall = [0, 0];
  for (const b of all) {
    const side = tall[0] <= tall[1] ? 0 : 1;
    sides[side].push(b);
    tall[side] += shut.has(b.kind) ? 1.4 : b.things.length + 0.4;
  }
  return sides;
}

// Things belong together when a note says how, or when one note speaks of both.
function related() {
  const pairs = new Map(), key = (a, b) => `${Math.min(a, b)}-${Math.max(a, b)}`;
  for (const t of map.ties) if (!pairs.has(key(t.one, t.two))) pairs.set(key(t.one, t.two), { one: t.one, two: t.two, word: t.word });
  for (const a of map.things) for (const b of map.things) {
    if (a.id < b.id && !pairs.has(key(a.id, b.id)) && a.notes.some((n) => b.notes.includes(n))) pairs.set(key(a.id, b.id), { one: a.id, two: b.id, word: "" });
  }
  return [...pairs.values()];
}

const ROW = 42, GAP = 16, TALL = 32;
function drawMap() {
  const holder = $("map"), had = holder.contains(document.activeElement) ? document.activeElement.dataset.id : "";
  $("map-note").textContent = map.waiting ? `I’m still sorting ${map.waiting} ${map.waiting === 1 ? "memory" : "memories"} onto the map…`
    : map.things.length ? `${TABLET ? "Tap" : "Click"} a branch to open or close it, or a topic to see what I know and ask about it.` : "";
  if (!map.things.length) { holder.replaceChildren(el("p", map.waiting ? "" : "Your map starts here. Tell me about your people, projects and plans, and they grow around you.", "empty")); return; }
  const me = state.name || "You", half = wide(me, 17, 600) / 2 + 26, ties = related(), near = new Set();
  for (const t of ties) if (chosen && (t.one === chosen || t.two === chosen)) { near.add(t.one); near.add(t.two); }
  const places = new Map(), lines = [], marks = [], nodes = [];
  let top = 0, bottom = 0, left = -half, right = half;
  const press = (node, id, name, action, more = {}) => {
    for (const [k, v] of Object.entries({ role: "button", tabindex: 0, "aria-label": name, ...more })) node.setAttribute(k, v);
    node.dataset.id = id;
    node.addEventListener("click", action);
    node.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); action(); } });
    nodes.push(node);
  };
  const curve = (x1, y1, x2, y2) => `M${x1} ${y1}C${(x1 + x2) / 2} ${y1} ${(x1 + x2) / 2} ${y2} ${x2} ${y2}`;

  branches().forEach((side, n) => {
    const way = n ? -1 : 1, height = side.reduce((sum, b) => sum + (shut.has(b.kind) ? 1 : b.things.length) * ROW + GAP, -GAP);
    const across = Math.max(0, ...side.map((b) => wide(b.name, 14, 600))) + 62, start = half + 54;
    let y = -height / 2;
    top = Math.min(top, y); bottom = Math.max(bottom, -y);
    for (const b of side) {
      const open = !shut.has(b.kind), rows = open ? b.things.length : 1, middle = y + (rows * ROW) / 2, size = wide(b.name, 14, 600) + 62;
      const x = way * start, from = way > 0 ? x : x - size;
      lines.push(draw("path", { d: curve(way * half, 0, x, middle), class: "branch" }));
      const sign = way > 0 ? from + size - 17 : from + 17, words = way > 0 ? from + 16 : from + size - 16;
      const g = draw("g", { class: "kind" }, draw("rect", { x: from, y: middle - 18, width: size, height: 36, rx: 18 }),
        draw("text", { x: words, y: middle + 5, "text-anchor": way > 0 ? "start" : "end" }, b.name),
        draw("circle", { cx: sign, cy: middle, r: 11 }),
        open ? draw("path", { d: `M${sign + way * 2} ${middle - 4}l${-way * 4} 4l${way * 4} 4`, class: "fold" }) : draw("text", { x: sign, y: middle + 4, class: "count", "text-anchor": "middle" }, String(b.things.length)));
      press(g, `kind-${b.kind}`, `${b.name}, ${b.things.length}`, () => { open ? shut.add(b.kind) : shut.delete(b.kind); drawMap(); }, { "aria-expanded": open });
      right = Math.max(right, from + size); left = Math.min(left, from);
      if (open) b.things.forEach((t, i) => {
        const ty = y + i * ROW + ROW / 2, name = t.name.length > 30 ? `${t.name.slice(0, 29)}…` : t.name, many = t.notes.length > 1;
        const w = wide(name, 14, 400) + 28 + (many ? 20 : 0), tx = way * (start + across + 40), at = way > 0 ? tx : tx - w;
        lines.push(draw("path", { d: curve(way > 0 ? from + size : from, middle, tx, ty), class: "branch" }));
        const pill = draw("g", { class: `thing${t.id === chosen ? " chosen" : near.has(t.id) ? " near" : chosen ? " far" : ""}` },
          draw("rect", { x: at, y: ty - TALL / 2, width: w, height: TALL, rx: TALL / 2 }), draw("text", { x: at + 14, y: ty + 5 }, name));
        if (many) pill.append(draw("text", { x: at + w - 12, y: ty + 4, class: "count", "text-anchor": "end" }, String(t.notes.length)));
        press(pill, `thing-${t.id}`, t.name, () => choose(t.id === chosen ? 0 : t.id));
        places.set(t.id, { y: ty, out: way > 0 ? at + w : at, way });
        right = Math.max(right, at + w); left = Math.min(left, at);
      });
      y += rows * ROW + GAP;
    }
  });

  for (const t of ties) {
    const a = places.get(t.one), b = places.get(t.two);
    if (!a || !b) continue;
    const on = chosen && (t.one === chosen || t.two === chosen), same = a.way === b.way, bow = 36 + Math.min(70, Math.abs(a.y - b.y) * 0.22);
    // On one side the line bows around the outside. Across the map it goes over the top or under the bottom.
    const lid = a.y + b.y < 0 ? Math.min(a.y, b.y) - 130 : Math.max(a.y, b.y) + 130;
    const d = same ? `M${a.out} ${a.y}C${Math.max(a.way * a.out, b.way * b.out) * a.way + a.way * bow} ${a.y} ${Math.max(a.way * a.out, b.way * b.out) * a.way + a.way * bow} ${b.y} ${b.out} ${b.y}`
      : `M${a.out} ${a.y}C${a.out + a.way * 90} ${lid} ${b.out + b.way * 90} ${lid} ${b.out} ${b.y}`;
    marks.push(draw("path", { d, class: `tie${on ? " on" : chosen ? " off" : ""}` }));
    if (same) { right = Math.max(right, a.way > 0 ? a.out + bow : right); left = Math.min(left, a.way < 0 ? a.out - bow : left); }
    else { top = Math.min(top, lid * 0.8); bottom = Math.max(bottom, lid * 0.8); }
  }
  const box = [left - 30, top - 30, right - left + 60, bottom - top + 60];
  const svg = draw("svg", { viewBox: box.join(" "), role: "group", "aria-label": "Map of what Atom remembers" },
    ...marks, ...lines, draw("g", { class: "me" }, draw("rect", { x: -half, y: -24, width: half * 2, height: 48, rx: 24 }), draw("text", { x: 0, y: 6, "text-anchor": "middle" }, me)), ...nodes);
  const first = !holder.querySelector("svg"), stay = [holder.scrollLeft, holder.scrollTop];
  holder.replaceChildren(svg);
  // It shrinks to fit, but never so far that words can't be read.
  const fit = Math.min(1, Math.max(0.72, Math.min((holder.clientWidth - 8) / box[2], (holder.clientHeight - 8) / box[3])));
  svg.style.width = `${box[2] * fit}px`;
  svg.style.height = `${box[3] * fit}px`;
  if (first) { holder.scrollLeft = (-box[0]) * fit - holder.clientWidth / 2; holder.scrollTop = (-box[1]) * fit - holder.clientHeight / 2; }
  else [holder.scrollLeft, holder.scrollTop] = stay;
  if (had) nodes.find((g) => g.dataset.id === had)?.focus();
}

function choose(id) { chosen = id; drawMap(); drawTopic(); }

// Beside the map: one topic, what Atom knows about it, and a way to ask.
function drawTopic() {
  const thing = map?.things.find((t) => t.id === chosen);
  $("topic").hidden = !thing;
  $("all-notes").hidden = Boolean(thing);
  if (!thing) { chosen = 0; return; }
  const top = el("div", "", "about"), tools = el("div", "", "row"), name = el("h3", thing.name);
  const ask = (text) => { $("memory").close(); $("text").value = text; $("ask").requestSubmit(); };
  const back = act("All memories", "small back", () => choose(0));
  back.prepend(icon("back"));
  top.append(name, el("small", map.kinds[thing.kind]));
  const question = `Tell me what you know about ${thing.name}, and what belongs with it.`;
  tools.append(button("Ask about this", "yes", () => ask(question)),
    act("Rename", "small", () => {
      const { box, input } = field("New name. Use the name of another topic to join the two.", { value: thing.name, maxLength: 40 });
      const save = act("Save", "small", async () => {
        const name = input.value.trim().toLowerCase();
        if (await edit({ what: "rename", id: thing.id, text: input.value })) choose((map.things.find((t) => t.name.toLowerCase() === name) || {}).id || 0);
      });
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); });
      tools.replaceChildren(box, save, act("Cancel", "small", drawTopic));
      input.focus();
    }),
    act("Take off the map", "small bad", () => edit({ what: "drop", id: thing.id })));
  const others = related().filter((t) => t.one === chosen || t.two === chosen).map((t) => {
    const other = map.things.find((o) => o.id === (t.one === chosen ? t.two : t.one)), first = map.things.find((o) => o.id === t.one);
    const b = button(t.word ? `${first.name} ${t.word} ${map.things.find((o) => o.id === t.two).name}` : other.name, "link-to", () => { shut.delete(other.kind); choose(other.id); });
    return b;
  });
  const notes = el("ul", "", "list");
  notes.append(...state.memories.filter((m) => thing.notes.includes(m.id)).map(memoryRow));
  $("topic").replaceChildren(back, top, tools, ...(others.length ? [el("h4", "Belongs with"), Object.assign(el("div", "", "others"))] : []), el("h4", "What I remember"), notes);
  $("topic").querySelector(".others")?.append(...others);
}

async function lookAtMap() {
  clearTimeout(again);
  try {
    const response = await fetch("/api/map");
    if (!response.ok) return;
    map = await response.json();
  } catch { return; }
  if (!sorted && map.things.length > 30) { sorted = true; for (const kind of Object.keys(map.kinds)) shut.add(kind); } // a big map opens tidy
  if (!$("memory").open) return;
  drawMap();
  drawTopic();
  if (map.waiting) again = setTimeout(async () => { await refresh(false); if ($("memory").open) lookAtMap(); }, 3000);
}

function openMap() { chosen = 0; $("topic").hidden = true; $("all-notes").hidden = false; $("map").replaceChildren(); return lookAtMap(); }
$("memory").addEventListener("close", () => clearTimeout(again));
window.addEventListener("resize", () => { if (map && $("memory").open) drawMap(); });
