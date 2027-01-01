"use strict";
// How an answer looks and how it sounds. Everything is placed on the page as text, never as HTML.

const TOKENS = /(`[^`\n]+`|\*\*(?:[^*\n]|\*(?!\*))+\*\*|\[[^\]\n]+\]\(https:\/\/[^\s)]+\)|https:\/\/[^\s<>)\]]*[^\s<>)\].,;:!?'"*_]|(?<![\w*])\*[^\s*](?:[^*\n]*[^\s*])?\*(?![\w*])|(?<![\w_])_[^\s_](?:[^_\n]*[^\s_])?_(?![\w_])|<br\s*\/?>)/;

// A link always shows where it really goes.
function link(words, address) {
  const a = el("a", words), host = new URL(address).host.replace(/^www\./, "");
  a.href = address; a.target = "_blank"; a.rel = "noreferrer"; a.title = address;
  return words === address ? [Object.assign(a, { textContent: address.replace(/^https:\/\/(www\.)?/, "").replace(/\/$/, "").slice(0, 60) })]
    : words.includes(host) ? [a] : [a, el("small", ` ${host}`, "host")];
}

function inline(node, text) {
  for (const part of text.split(TOKENS)) {
    if (!part) continue;
    const named = part.match(/^\[([^\]]+)\]\((https:.+)\)$/);
    if (/^`.+`$/.test(part)) node.append(el("code", part.slice(1, -1)));
    else if (/^\*\*.+\*\*$/.test(part)) node.append(inline(el("strong"), part.slice(2, -2)));
    else if (named && URL.canParse(named[2])) node.append(...link(named[1], named[2]));
    else if (/^https:\/\//.test(part) && URL.canParse(part)) node.append(...link(part, part));
    else if (/^(\*[^*]+\*|_[^_]+_)$/.test(part)) node.append(inline(el("em"), part.slice(1, -1)));
    else if (/^<br/.test(part)) node.append(el("br"));
    else node.append(part);
  }
  return node;
}

const cells = (line) => line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map((c) => c.trim().replaceAll("\\|", "|"));
const isBar = (line = "") => line.includes("|") && /^[\s|:-]+$/.test(line) && line.includes("-");
const isNumber = (text) => /^[~<>≈+\-−]?\s?[$₹€£]?\s?[\d.,]+\s?(%|k|m|x|GB|MB|h|min|s)?$/i.test(text);

function table(lines) {
  const headed = isBar(lines[1]), rows = lines.filter((l) => !isBar(l)).map(cells);
  const wide = Math.max(...rows.map((r) => r.length)), body = headed ? rows.slice(1) : rows;
  const numbers = Array.from({ length: wide }, (_, n) => body.some((r) => r[n]) && body.every((r) => !r[n] || isNumber(r[n])));
  const box = el("div", "", "table"), sheet = box.appendChild(el("table"));
  const row = (words, tag) => {
    const line = el("tr");
    for (let n = 0; n < wide; n++) line.append(inline(el(tag, "", numbers[n] ? "number" : ""), words[n] || ""));
    return line;
  };
  if (headed) sheet.appendChild(el("thead")).append(row(rows[0], "th"));
  sheet.appendChild(el("tbody")).append(...body.map((r) => row(r, "td")));
  box.tabIndex = 0; // so a wide one can be scrolled with the keyboard
  return box;
}

function render(node, text) {
  node.replaceChildren();
  const lines = text.split("\n");
  let lists = [], words = null, quote = null; // the open lists from the outside in, the open paragraph and the open quote
  const fresh = () => { lists = []; words = quote = null; };
  for (let n = 0; n < lines.length; n++) {
    const line = lines[n];
    if (/^\s*```/.test(line)) {
      const code = [];
      while (++n < lines.length && !/^\s*```/.test(lines[n])) code.push(lines[n]);
      node.append(el("pre", code.join("\n")));
      fresh();
      continue;
    }
    if (/^\s*\|/.test(line) || (line.includes("|") && isBar(lines[n + 1]))) {
      const rows = [line];
      while (n + 1 < lines.length && lines[n + 1].includes("|")) rows.push(lines[++n]);
      if (rows.some((r) => !isBar(r))) node.append(table(rows));
      fresh();
      continue;
    }
    if (!line.trim()) { words = quote = null; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { node.append(el("hr")); fresh(); continue; }
    const heading = line.match(/^\s*(#{1,6})\s+(.*?)\s*#*$/) || line.match(/^()\*\*([^*]+)\*\*:?\s*$/);
    if (heading) {
      fresh();
      node.append(inline(el(heading[1].length && heading[1].length < 3 ? "h3" : "h4"), heading[2].replace(/^\*\*(.*)\*\*$/, "$1")));
      continue;
    }
    const item = line.match(/^(\s*)(?:([-*•+])|(\d+)[.)])\s+(.*)/);
    if (item) {
      const deep = item[1].replaceAll("\t", "    ").length, tag = item[2] ? "UL" : "OL";
      while (lists.length && deep < lists.at(-1).deep - 1) lists.pop();
      let list = lists.at(-1);
      if (!list || deep > list.deep + 1) {
        const where = list ? list.node.lastChild : node;
        list = { deep, node: where.appendChild(el(tag)) };
        if (item[3]) list.node.start = Number(item[3]);
        lists.push(list);
      } else if (list.node.tagName !== tag) {
        list.node = list.node.parentNode.appendChild(el(tag));
        if (item[3]) list.node.start = Number(item[3]);
      }
      const li = list.node.appendChild(el("li")), box = item[4].match(/^\[([ xX])\]\s+(.*)/);
      if (box) li.className = box[1] === " " ? "todo" : "todo ticked";
      inline(li, box ? box[2] : item[4]);
      words = quote = null;
      continue;
    }
    if (lists.length && /^\s{2,}\S/.test(line)) { lists.at(-1).node.lastChild.append(inline(el("p"), line.trim())); continue; }
    lists = [];
    const said = line.match(/^\s*>\s?(.*)/);
    if (said) {
      quote ||= node.appendChild(el("blockquote"));
      if (said[1].trim()) quote.append(inline(el("p"), said[1]));
      words = null;
      continue;
    }
    quote = null;
    if (words) words.append(el("br"));
    else words = node.appendChild(el("p"));
    inline(words, line.trim());
  }
}

// The same words for the ear: no symbols, and nothing that only makes sense to the eye.
function aloud(text) {
  return text.replace(/```[\s\S]*?(```|$)/g, " ")
    .replace(/(?:^[ \t]*\|.*(?:\n|$))+/gm, "There’s a table on the screen.\n")
    .replace(/^\s*([-*_])(\s*\1){2,}\s*$/gm, "")
    .replace(/^[ \t]*(#+|[-*•+]|\d+[.)]|>)[ \t]+(\[[ xX]\][ \t]+)?/gm, "")
    .replace(/\[([^\]\n]+)\]\(https?:[^\s)]*\)?/g, "$1").replace(/https?:\/\/\S+/g, "the link")
    .replace(/<br\s*\/?>/g, ", ").replace(/[*`#]/g, "").replace(/(?<!\w)_|_(?!\w)/g, "");
}
