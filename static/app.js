"use strict";
/* Wordle Coach - page logic. The thinking happens in Python (wordle_coach/engine.py);
   this file only collects your guesses and displays what the server says. */

const $ = (id) => document.getElementById(id);
const COLOUR_CHAR = ["-", "y", "g"];                 // 0 grey, 1 yellow, 2 green
const MAX_GUESSES = 6;

let history = [];                                     // [{word: "slate", pattern: "g-y--"}]
let entry = { word: "", colours: [0, 0, 0, 0, 0] };   // the guess currently being typed
let adding = false;                                   // true while a new guess is being worked out (stops a second click doing it twice)
let analysisSeq = 0;                                  // ignore out-of-date server replies

// ---------------------------------------------------------------- helpers
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
function patternString(colours) { return colours.map((c) => COLOUR_CHAR[c]).join(""); }
function fmt(x, digits = 2) { return Number(x).toFixed(digits); }
function say(node, text, isError = false) { node.textContent = text; node.classList.toggle("error", isError); }

function saveSettings() {
  try {
    localStorage.setItem("wc-settings", JSON.stringify({
      hard: $("hardMode").checked, used: $("usedMode").value, topN: $("topN").value, wide: $("widePool").checked,
      real: $("realOnly").checked, opener: $("openerGoal").value, newWords: $("newWords").checked }));
  } catch (e) { /* storage unavailable: settings just won't be remembered */ }
}
function loadSettings() {
  try {
    const s = JSON.parse(localStorage.getItem("wc-settings") || "{}");
    $("hardMode").checked = !!s.hard; if (s.used !== undefined && ["0.1", "1", "0"].includes(String(s.used))) $("usedMode").value = String(s.used); $("widePool").checked = !!s.wide;
    $("realOnly").checked = !!s.real;
    if (typeof s.newWords === "boolean") $("newWords").checked = s.newWords;
    if (["tested", "safest", "information"].includes(s.opener)) $("openerGoal").value = s.opener;
    if (["10", "20", "50"].includes(String(s.topN))) $("topN").value = String(s.topN);
  } catch (e) { /* ignore */ }
}
function settings() {
  return { hard_mode: $("hardMode").checked, used_weight: Number($("usedMode").value), used_by_age: $("usedMode").value === "0.1",
           pool: $("widePool").checked ? "all" : "answers", real_only: $("realOnly").checked,
           opener: $("openerGoal").value, new_words: $("newWords").checked };
}
function saveGame() {
  try { localStorage.setItem("wc-game", JSON.stringify(history)); } catch (e) { /* storage unavailable */ }
}
function loadGame() {
  try {
    const saved = JSON.parse(localStorage.getItem("wc-game") || "[]");
    if (Array.isArray(saved)) {
      history = saved.filter((g) => g && typeof g.word === "string" && /^[a-z]{5}$/.test(g.word) &&
                                    typeof g.pattern === "string" && /^[gy-]{5}$/.test(g.pattern)).slice(0, MAX_GUESSES);
    }
  } catch (e) { /* ignore a damaged saved game */ }
}
function refreshCompare() {
  if ($("compareInput").value.trim().length === 5) doCompare(true); else hideCompare();
}

async function api(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                                  body: JSON.stringify(body || {}) });
  let data = {};
  try { data = await res.json(); } catch (e) { /* non-JSON error page */ }
  if (!res.ok) { const err = new Error(data.error || `The server returned an error (${res.status}).`); err.status = res.status; throw err; }
  return data;
}

// ---------------------------------------------------------------- board
function makeTile(letter, state, { clickable, onClick, label }) {
  const t = el(clickable ? "button" : "div", "tile" + (letter ? " filled" : " empty"));
  if (letter) { t.textContent = letter; t.dataset.s = state; }
  if (clickable) {
    t.type = "button";
    t.setAttribute("aria-label", label);
    t.addEventListener("click", onClick);
  }
  return t;
}
const STATE_NAME = ["grey (not in the word)", "yellow (wrong place)", "green (right place)"];

function renderBoard() {
  const board = $("board");
  $("randomCard").hidden = history.length > 0;          // a random starting word is only for the first guess
  clear(board);
  for (let r = 0; r < MAX_GUESSES; r++) {
    const row = el("div", "row");
    if (r < history.length) {
      const g = history[r];
      for (let i = 0; i < 5; i++) {
        const s = COLOUR_CHAR.indexOf(g.pattern[i]);
        row.appendChild(makeTile(g.word[i], s, {
          clickable: true, label: `${g.word[i]}, ${STATE_NAME[s]}. Click to change the colour.`,
          onClick: () => { cycleHistoryTile(r, i); } }));
      }
    } else if (r === history.length && !isSolved()) {
      row.classList.add("pending");
      for (let i = 0; i < 5; i++) {
        const letter = entry.word[i] || "";
        row.appendChild(makeTile(letter, entry.colours[i], {
          clickable: !!letter, label: `${letter}, ${STATE_NAME[entry.colours[i]]}. Click to change the colour.`,
          onClick: () => { entry.colours[i] = (entry.colours[i] + 1) % 3; syncEntry(); } }));
      }
    } else {
      for (let i = 0; i < 5; i++) row.appendChild(makeTile("", 0, { clickable: false }));
    }
    board.appendChild(row);
  }
  $("undoBtn").disabled = history.length === 0;
  $("addBtn").disabled = entry.word.length !== 5 || isSolved() || history.length >= MAX_GUESSES || adding;
}
function isSolved() { return history.length > 0 && history[history.length - 1].pattern === "ggggg"; }

function syncEntry() {
  $("wordInput").value = entry.word.toUpperCase();
  $("patternInput").value = patternString(entry.colours);
  renderBoard();
}

async function cycleHistoryTile(row, pos) {
  const g = history[row];
  const chars = g.pattern.split("");
  chars[pos] = COLOUR_CHAR[(COLOUR_CHAR.indexOf(chars[pos]) + 1) % 3];
  const trial = history.map((h, i) => (i === row ? { word: h.word, pattern: chars.join("") } : h));
  history = trial;
  saveGame();
  renderBoard();
  await runAnalysis();
  refreshCompare();
}

$("wordInput").addEventListener("input", (e) => {
  entry.word = e.target.value.replace(/[^a-zA-Z]/g, "").toLowerCase().slice(0, 5);
  say($("entryMsg"), "");
  syncEntry();
});
$("patternInput").addEventListener("input", (e) => {
  const map = { g: 2, y: 1, "-": 0, ".": 0, x: 0, b: 0 };
  const chars = e.target.value.toLowerCase().split("").filter((c) => c in map);
  entry.colours = [0, 0, 0, 0, 0].map((_, i) => (i < chars.length ? map[chars[i]] : 0));
  e.target.value = chars.slice(0, 5).join("");
  renderBoard();
});
$("wordInput").addEventListener("keydown", (e) => { if (e.key === "Enter") addGuess(); });
$("addBtn").addEventListener("click", addGuess);
$("undoBtn").addEventListener("click", () => {
  focusWord = null; history.pop(); saveGame(); say($("entryMsg"), ""); renderBoard(); runAnalysis(); refreshCompare();
});
$("resetBtn").addEventListener("click", () => {
  focusWord = null; history = []; saveGame(); entry = { word: "", colours: [0, 0, 0, 0, 0] }; say($("entryMsg"), ""); syncEntry();
  runAnalysis(); refreshCompare();
});

// "Working out the best next guess..." note: shown if the coach takes more than a moment, for any analysis (adding or
// undoing a guess, changing a setting, ...), so you can tell that the click worked and the coach is thinking.
let pendingAnalyses = 0;
let busyTimer = null;
const BUSY_DELAY_MS = 250;
function setBusy(on) {
  pendingAnalyses = Math.max(0, pendingAnalyses + (on ? 1 : -1));
  const card = $("suggestCard"), note = $("busyNote");
  if (pendingAnalyses > 0) {
    if (!busyTimer && note.hidden) {
      busyTimer = setTimeout(() => {
        busyTimer = null;
        note.hidden = false; card.classList.add("busy"); card.setAttribute("aria-busy", "true");
      }, BUSY_DELAY_MS);
    }
  } else {
    clearTimeout(busyTimer); busyTimer = null;
    note.hidden = true; card.classList.remove("busy"); card.removeAttribute("aria-busy");
  }
}

async function addGuess() {
  if (adding) return;
  if (entry.word.length !== 5) return;
  if (isSolved()) { say($("entryMsg"), "You've already solved it. Press New game to start again.", true); return; }
  if (history.length >= MAX_GUESSES) { say($("entryMsg"), "That's all six guesses. Press New game to start again.", true); return; }
  const trial = history.concat([{ word: entry.word, pattern: patternString(entry.colours) }]);
  adding = true;
  $("addBtn").textContent = "Adding\u2026";
  renderBoard();
  try {
    const keepFocus = focusWord; focusWord = null;
    try { await runAnalysis(trial, true); }            // throws if the word is unknown etc.
    catch (err) { focusWord = keepFocus; throw err; }
    history = trial;
    saveGame();
    randomWordWasPlayed();
    entry = { word: "", colours: [0, 0, 0, 0, 0] };
    say($("entryMsg"), "");
    syncEntry();
    refreshCompare();
  } catch (e) {
    say($("entryMsg"), e.message, true);
  } finally {
    adding = false;
    $("addBtn").textContent = "Add guess";
    renderBoard();
  }
}

// ---------------------------------------------------------------- analysis display
let focusWord = null;                 // a word picked from the top list, explained instead of the coach's pick

function setFocus(word) { focusWord = word ? word.toLowerCase() : null; runAnalysis(); }

async function runAnalysis(h = history, strict = false) {
  const mine = ++analysisSeq;
  let data;
  setBusy(true);
  try {
    data = await api("/api/analyse", { history: h, top: Number($("topN").value) || 10, focus: focusWord || "", ...settings() });
  } catch (e) {
    if (strict) throw e;
    renderError(e.message);
    refreshLetters(h);
    return;
  } finally {
    setBusy(false);
  }
  if (mine !== analysisSeq && !strict) return;
  if (focusWord && !data.focus) focusWord = null;     // no longer legal or no longer different: back to the coach's pick
  renderAnalysis(data, h);
  refreshOpeners(h);
  refreshLetters(h);
}

// ---------------------------------------------------------------- letters left
// A card for players who want to think of the word themselves: the letters still possible, most common first.
// While it is ticked the Best next guess card is hidden.
const PLACE_NAME = ["1st letter", "2nd letter", "3rd letter", "4th letter", "5th letter"];
let lettersSeq = 0;                                   // ignore out-of-date server replies
function lettersOn() { return $("lettersOnly").checked; }
const SURE = 1 - 1e-9;                                // a share this close to 1 counts as every word
function wordsText(n) { return n === 1 ? "1 word" : `${n.toLocaleString("en-AU")} words`; }
function pctText(share) {
  const p = share * 100;
  return share >= SURE ? "100%" : p < 1 ? "<1%" : `${Math.min(99, Math.round(p))}%`;
}
function saveLetters() {
  try { localStorage.setItem("wc-letters", JSON.stringify({ on: lettersOn() })); } catch (e) { /* storage unavailable */ }
}
function loadLetters() {
  try { $("lettersOnly").checked = !!JSON.parse(localStorage.getItem("wc-letters") || "{}").on; } catch (e) { /* ignore */ }
  $("suggestCard").hidden = lettersOn();
}
function renderLetters(d, h) {
  const out = $("lettersOut"); clear(out);
  out.hidden = false;
  if (h.length && h[h.length - 1].pattern === "ggggg") { out.appendChild(el("p", "hint", `Solved in ${h.length}! Press New game to start again.`)); return; }
  if (!d.n) { out.appendChild(el("p", "hint", "No word fits those colours. Check the colours you entered for each guess.")); return; }
  if (d.note) out.appendChild(el("p", "notice", d.note));
  out.appendChild(el("p", "hint", `Each letter shows the share of the ${wordsText(d.n)} still possible that contain it. ` +
    "Words count for more or less the way the coach weighs them (answers used before count for less, for example), so these are likelihoods, not plain counts. " +
    "A letter counts once per word, so think about repeated letters yourself. Green and yellow letters are marked as on your board."));
  const chips = el("div", "lchips");
  d.letters.forEach((x) => {
    const c = el("span", "lchip");
    const st = d.found[x.letter];
    if (st) c.dataset.s = String(st);
    c.setAttribute("aria-label", `${x.letter}, ${pctText(x.share)}${st === 2 ? ", green on your board" : st === 1 ? ", yellow on your board" : ""}`);
    c.appendChild(el("b", "", x.letter));
    c.appendChild(document.createTextNode(pctText(x.share)));
    chips.appendChild(c);
  });
  out.appendChild(chips);
  const fold = el("details", "help");
  fold.appendChild(el("summary", "", "Where in the word?"));
  const first = d.positions.map((p, i) => ({ x: p[0], i })).find((e) => e.x);
  if (first) fold.appendChild(el("p", "hint", `Each column is one place in the word, and the table shows the 8 most common letters for that place. ` +
    `For example, ${first.x.letter} ${pctText(first.x.share)} under ${PLACE_NAME[first.i]} means ${pctText(first.x.share)} of the ` +
    `${wordsText(d.n)} still possible have ${first.x.letter} as their ${PLACE_NAME[first.i]}. ` +
    "This is a different count from the list above, which counts a letter wherever it sits."));
  const table = el("table", "ltable");
  const head = el("tr");
  PLACE_NAME.forEach((name) => head.appendChild(el("th", "", name)));
  table.appendChild(head);
  const rows = Math.max(...d.positions.map((p) => p.length));
  for (let r = 0; r < rows; r++) {
    const tr = el("tr");
    d.positions.forEach((place) => {
      const x = place[r];
      const td = el("td", "lcell", x ? `${x.letter} ${pctText(x.share)}` : "");
      if (x && place.length === 1 && x.share >= SURE && d.found[x.letter] === 2) td.dataset.s = "2";
      tr.appendChild(td);
    });
    table.appendChild(tr);
  }
  fold.appendChild(table);
  out.appendChild(fold);
}
async function refreshLetters(h = history) {
  const mine = ++lettersSeq;
  $("suggestCard").hidden = lettersOn();
  if (lettersOn()) $("optionsCard").hidden = true;
  if (!lettersOn()) { $("lettersOut").hidden = true; return; }
  const box = $("lettersOut");
  if (box.hidden) { clear(box); box.hidden = false; box.appendChild(el("p", "hint", "Working out the letters\u2026")); }
  let d;
  try { d = await api("/api/letters", { history: h.map((g) => ({ word: g.word, pattern: g.pattern })), ...settings() }); }
  catch (e) { if (mine === lettersSeq) { const out = $("lettersOut"); clear(out); out.hidden = false; out.appendChild(el("p", "msg error", e.message)); } return; }
  if (mine === lettersSeq) renderLetters(d, h);
}
$("lettersOnly").addEventListener("change", () => {
  saveLetters();
  refreshLetters();
  if (!lettersOn()) runAnalysis();                     // unticked: bring the Best next guess and Real guess or filler panels back
});

// ---------------------------------------------------------------- click-to-sort headings (the opener table)
// A first click sorts a column best-first, a second click reverses it, a third returns to the usual order.
// `rows` arrive in the usual order and keep it for ties.
function nextSort(state, col, firstDir) {
  if (!state || state.col !== col) return { col, dir: firstDir };
  return state.dir === firstDir ? { col, dir: -firstDir } : null;
}
function sortRows(rows, cols, state) {
  if (!state) return rows.slice();
  const value = cols[state.col].value;
  return rows.map((r, k) => [r, k]).sort((a, b) => {
    const x = value(a[0]), y = value(b[0]);
    const blankX = x === null || x === undefined, blankY = y === null || y === undefined;
    if (blankX || blankY) return blankX && blankY ? a[1] - b[1] : (blankX ? 1 : -1);      // blanks always last
    const c = typeof x === "string" ? x.localeCompare(y) : x - y;
    return c ? c * state.dir : a[1] - b[1];
  }).map((p) => p[0]);
}
function sortableTable(table, cols, rows, buildRow) {
  let state = null;
  function draw(focusCol) {
    clear(table);
    const head = el("tr");
    cols.forEach((c, i) => {
      const th = el("th", (c.num ? "num " : "") + "sortable");
      const on = !!state && state.col === i;
      th.setAttribute("aria-sort", on ? (state.dir > 0 ? "ascending" : "descending") : "none");
      const btn = el("button", "sortbtn", c.label);
      btn.type = "button";
      btn.title = "Click to sort by this column; click again to reverse, and once more for the usual order";
      if (on) btn.appendChild(el("span", "sort-arrow", state.dir > 0 ? " \u25B2" : " \u25BC"));
      btn.addEventListener("click", () => { state = nextSort(state, i, c.first); draw(i); });
      th.appendChild(btn);
      head.appendChild(th);
    });
    table.appendChild(head);
    sortRows(rows, cols, state).forEach((r) => table.appendChild(buildRow(r)));
    if (focusCol !== undefined) head.children[focusCol].querySelector("button").focus();
  }
  draw();
}

// ---------------------------------------------------------------- tested starting words (blank board only)
// One table from the saved replay for the mode in use of every answer (tools/opener_replay.py --record).
let openerSeq = 0;
async function refreshOpeners(h = history) {
  const mine = ++openerSeq, card = $("openerCard");
  if (h.length) { card.hidden = true; return; }
  let d;
  try { d = await api("/api/openers", settings()); } catch (e) { card.hidden = true; return; }
  if (mine !== openerSeq || history.length) return;
  if (!d.available) { card.hidden = true; return; }
  card.hidden = false;
  renderOpeners(d);
}

function breakdownText(dist) {
  if (!dist) return "";
  return Object.keys(dist).map(Number).sort((a, b) => a - b)
    .map((k) => `${k} ${k === 1 ? "guess" : "guesses"}: ${dist[String(k)].toLocaleString()} answers`).join("; ");
}

function renderOpeners(d) {
  const weights = d.knowledge === "off" ? "every answer counted the same and new words were ignored"
                                       : "answers used before counted as less likely, as in the default settings";
  const hasWin2 = d.rows.some((x) => typeof x.win2 === "number");
  const hasLost = d.rows.some((x) => typeof x.lost === "number");
  $("openerHint").textContent =
    `Each word below was played as the first guess against all ${d.n.toLocaleString()} answers the coach counted on ${d.date}, in ${d.run_hard ? "Hard Mode" : "normal mode"}. ` +
    `Best average: ${d.best}.${d.safest ? ` Safest: ${d.safest}.` : ""} ` +
    (d.fallback ? "You are in normal mode, but only a Hard Mode test has been saved, so the coach uses the best Hard Mode average as your opening word. " : "") +
    "Hover over a word to see how many guesses its games took, and click a heading to sort the table.";
  const help = [
    `How the replay was set up: ${weights}${d.bot_list ? ", and the WordleBot's own answer list was included" : ""}. ` +
      (d.exact ? "Once few words were left, the coach played by average guesses to finish." : "Every later guess was picked by information only."),
    `"Average number of guesses" counts each answer by how likely the coach thinks it is. "Games lost" (needed more than 6 guesses) and "Longest game" are plain counts of answers.`,
  ];
  if (hasWin2) {
    help.push(`"Win by guess 2" is the chance of finishing in two guesses or fewer: the opener could be the answer, or the second guess is the most likely answer left. ` +
      `It is shown two ways. "Answers equal" counts every answer the same (the figure usually quoted, where the word with the most different colour patterns wins). ` +
      `"Coach's weights" counts answers used recently as less likely, so the words that split the likelier answers best come out ahead.` +
      (d.win2_n !== d.n ? ` These two columns are worked out on today's ${d.win2_n.toLocaleString()} answers.` : ""));
  }
  help.push("This is a snapshot, and only these words were tested.");
  const helpBody = $("openerHelpBody"); clear(helpBody);
  help.forEach((t) => helpBody.appendChild(el("p", "hint", t)));
  const cols = [
    { label: "Opener", first: 1, value: (x) => x.word },
    { label: "Average number of guesses", first: 1, num: true, value: (x) => x.avg },
    { label: "Behind the best average", first: 1, num: true, value: (x) => x.gap },
  ];
  if (hasLost) {
    cols.push({ label: "Games lost", first: 1, num: true, value: (x) => x.lost });
    cols.push({ label: "Longest game (turns)", first: 1, num: true, value: (x) => x.worst });
  }
  if (hasWin2) {
    cols.push({ label: "Win by guess 2 (answers equal)", first: -1, num: true, value: (x) => x.win2_equal });
    cols.push({ label: "Win by guess 2 (coach's weights)", first: -1, num: true, value: (x) => x.win2 });
  }
  sortableTable($("openerTable"), cols, d.rows, (row) => {
    const tr = el("tr");
    const w = el("td", "word", row.word);
    if (row.word === d.best) w.appendChild(el("span", "dim", "  best average"));
    if (row.word === d.safest) w.appendChild(el("span", "dim", "  safest"));
    const tip = breakdownText(row.dist);
    if (tip) tr.title = tip;
    tr.appendChild(w);
    tr.appendChild(el("td", "num", fmt(row.avg, 3)));
    tr.appendChild(el("td", "num", row.word === d.best ? "" : `+${fmt(row.gap, 3)}`));
    if (hasLost) {
      [row.lost, row.worst].forEach((v) => tr.appendChild(el("td", "num", typeof v === "number" ? String(v) : "\u2013")));
    }
    if (hasWin2) {
      [row.win2_equal, row.win2].forEach((v) => tr.appendChild(el("td", "num", typeof v === "number" ? `${fmt(v * 100, 2)}%` : "\u2013")));
    }
    return tr;
  });
}

const COLOUR_NAME = { g: "green", y: "yellow", "-": "grey" };
function renderError(msg, fixes) {
  const box = $("suggestOut"); clear(box);
  box.appendChild(el("div", "notice", msg));
  if (fixes && fixes.length) {
    box.appendChild(el("p", "hint", "If one tile was clicked the wrong colour, one of these may be what Wordle showed:"));
    const ul = el("ul", "why");
    fixes.forEach((f) => {
      const li = el("li");
      li.append(`Guess ${f.guess + 1} (${f.word}), letter ${f.position + 1} (${f.letter}): ${COLOUR_NAME[f.was]} \u2192 ${COLOUR_NAME[f.now]} ` +
                `\u2013 leaves ${f.examples.join(", ")}${f.count > f.examples.length ? ` and ${f.count - f.examples.length} more` : ""}. `);
      const b = el("button", "linklike", "Apply");
      b.addEventListener("click", () => {
        const g = history[f.guess]; if (!g) return;
        const chars = g.pattern.split(""); chars[f.position] = f.now;
        history = history.map((x, i) => (i === f.guess ? { word: x.word, pattern: chars.join("") } : x));
        focusWord = null; saveGame(); renderBoard(); runAnalysis(); refreshCompare();
      });
      li.appendChild(b); ul.appendChild(li);
    });
    box.appendChild(ul);
  }
  $("outcomeCard").hidden = true; $("topCard").hidden = true; $("candCard").hidden = true; $("optionsCard").hidden = true;
}

function chip(label, value) {
  const c = el("span", "chip"); c.append(label + " "); c.appendChild(el("b", "", value)); return c;
}

function renderAnalysis(d, h) {
  const box = $("suggestOut"); clear(box);
  $("candCard").hidden = false; $("candCount").textContent = d.n.toLocaleString();
  renderCandidates(d.likelihood);

  if (h.length && h[h.length - 1].pattern === "ggggg") {
    const n = h.length;
    box.appendChild(el("p", "bigword win", `Solved in ${n}!`));
    box.appendChild(el("p", "hint", "Press “New game” to start another."));
    $("outcomeCard").hidden = true; $("topCard").hidden = true; $("optionsCard").hidden = true;
    return;
  }
  if (d.contradiction) { renderError(d.note, d.fixes); return; }
  if (h.length >= MAX_GUESSES) {
    box.appendChild(el("p", "bigword", "Out of guesses"));
    box.appendChild(el("p", "hint", "All six guesses are used and the word is still unsolved. " +
      "Press “New game” to start another, or fix a colour above if you mis-clicked."));
    $("outcomeCard").hidden = true; $("topCard").hidden = true; $("optionsCard").hidden = true;
    return;
  }
  if (d.note) box.appendChild(el("div", "notice", d.note));
  renderTrap(box, d.trap);

  const best = d.focus ? d.focus.stats : d.best;
  if (d.focus) {
    const banner = el("div", "notice focus");
    banner.append(`You're looking at ${best.word}` + (best.rank ? ` (ranked #${best.rank} for information)` : "") +
                  `. The coach's pick is ${d.focus.pick}. `);
    const back = el("button", "linklike", `Back to ${d.focus.pick}`);
    back.addEventListener("click", () => setFocus(null));
    banner.appendChild(back);
    box.appendChild(banner);
  }
  box.appendChild(el("p", "bigword", best.word));
  const chips = el("div", "chips");
  chips.appendChild(chip("Information", `${fmt(best.entropy)} bits`));
  chips.appendChild(chip("Typically leaves", fmt(best.expected_remaining, 1)));
  chips.appendChild(chip("Worst case", String(best.worst_case)));
  chips.appendChild(chip("Type", best.is_candidate && !isLongShot(best) ? "Real guess" : "Filler"));
  box.appendChild(chips);
  renderProfile(box, d.profile, best);
  renderOdds(box, d.odds, best);

  const why = el("ul", "why");
  d.explain.simple.forEach((line) => why.appendChild(el("li", "", line)));
  box.appendChild(why);

  const use = el("button", "", `Use ${best.word}`);
  use.addEventListener("click", () => useWord(best.word));
  box.appendChild(use);

  box.appendChild(meaningDetails(best.word));
  box.appendChild(anagramDetails(best.word));

  const tech = el("details", "tech");
  tech.appendChild(el("summary", "", "More technical detail"));
  const ul = el("ul");
  d.explain.technical.forEach((line) => ul.appendChild(el("li", "", line)));
  tech.appendChild(ul);
  box.appendChild(tech);

  renderOptions(d.options, d.n);
  renderOutcomes(d.outcomes, best.word, d.n);
  renderTop(d.top, d.n, best.word);
  resetPlayout(!!d.playout_available);
}

// How common the suggested word is, and where it stands with the NYT.
function renderProfile(box, pr, best) {
  if (!pr) return;
  const bits = [];
  if (pr.band && pr.zipf > 0) bits.push(`In everyday English: ${pr.band} (score ${pr.zipf} of about 7)`);
  else if (pr.zipf === 0) bits.push("In everyday English: very rare or not in the word list");
  const status = { bot: "Not on the NYT's lists, but the WordleBot counts it as a real answer", listed: usedKnown ? "On the NYT's answer list, not used yet" : "On the NYT's answer list (download past answers to see if it was used)", used: `Used before${pr.last_used ? " (last " + niceDay(pr.last_used) + ")" : ""}`,
                   new: best && best.is_candidate ? "Not on any NYT list (a brand-new word)" : "Not on the NYT's answer list (only a valid guess)" }[pr.status];
  if (status) bits.push(status);
  if (!bits.length) return;
  box.appendChild(el("p", "hint profile", bits.join(" \u00b7 ")));
  const p = el("p", "hint profile", "How the ranking uses this: words are ranked by how much they tell you plus their chance of being the answer (when few words are left, by how many guesses they need to finish on average). "
    + "Everyday commonness only counts for words that are not on any NYT list, where a more familiar word is judged more likely to be the answer. "
    + "For words on the NYT lists it is shown for information only. If you would rather play a word you know, pick any row in the top guesses table below.");
  p.title = "The everyday-English score comes from the wordfreq package (a general word-frequency list). It is a hint, not a probability.";
  box.appendChild(p);
}

function pct(p) {
  if (p >= 0.995) return "over 99%";
  if (p < 0.005) return "under 1%";
  return `${Math.round(p * 100)}%`;
}
// Odds of winning: this guess now, and finishing by each later guess if you then follow the coach.
function renderOdds(box, odds, best) {
  if (!odds) return;
  const wrap = el("div", "odds");
  const rows = [];
  if (best.is_candidate) rows.push(["Win with this guess", pct(odds.win_now)]);
  Object.keys(odds.by).map(Number).sort((a, b) => a - b).forEach((t) => {
    if (t > odds.turn || (t === odds.turn && !best.is_candidate)) rows.push([`Finish by guess ${t}`, pct(odds.by[t])]);
  });
  if (best.is_candidate && odds.win_now >= 0.995) rows.length = 1;      // already near-certain: the later rows could only repeat it
  if (odds.lost >= 0.005) rows.push(["Needs more than 6", pct(odds.lost)]);
  rows.forEach(([k, v]) => { const r = el("div", "odds-row"); r.appendChild(el("span", "", k)); r.appendChild(el("strong", "", v)); wrap.appendChild(r); });
  const note = odds.coverage < 0.995
    ? "An estimate by the coach's own weights (new words are guesses), not an official figure."
    : "By the coach's own weights, if you follow its advice after this guess. Not an official figure.";
  wrap.appendChild(el("p", "hint", note));
  box.appendChild(wrap);
}

const LONG_SHOT = 0.001;                      // under this chance a "possible answer" counts as a filler (matches explain.py)
const isLongShot = (s) => s.is_candidate && s.p_win < LONG_SHOT;
function chanceText(p, n) {
  if (p && p < LONG_SHOT) return "under 1 in 1,000";
  if (!p) return `1 in ${n}`;
  return p >= 0.5 ? `about ${Math.round(p * 100)}%` : `about 1 in ${Math.max(1, Math.round(1 / p))}`;
}

// A warning when many likely answers differ in one letter (EIGHT, FIGHT, MIGHT ...), with the way out.
function renderTrap(box, t) {
  if (!t) return;
  const card = el("div", "trap " + t.level);
  card.appendChild(el("p", "trap-title", "Warning: " + t.title));
  t.lines.forEach((line) => card.appendChild(el("p", "", line)));
  if (t.tip) card.appendChild(el("p", "trap-tip", t.tip));
  box.appendChild(card);
}

function renderOptions(o, n) {
  const card = $("optionsCard");
  if (!o || lettersOn()) { card.hidden = true; return; }       // (the letters-only tickbox hides this panel too: it names the coach's picks)
  card.hidden = false;
  const box = $("optionsOut"); clear(box);
  const grid = el("div", "options");
  [["Best real guess", o.guess, "guess"], ["Best filler", o.filler, "filler"]].forEach(([title, st, kind]) => {
    if (!st) return;
    const pick = o.explain.pick === kind;
    const close = !!o.explain.close;          // neither word is clearly better: no coach's pick
    const b = el("div", "opt" + (pick ? " pick" : "") + (close ? " close" : ""));
    b.appendChild(el("div", "opt-title", title + (pick ? " \u2013 coach's pick" : "")));
    if (close) b.appendChild(el("div", "opt-flag", "Too close to call"));
    b.appendChild(el("div", "opt-word", st.word));
    b.appendChild(el("p", "strong", st.is_candidate && !isLongShot(st) ? `Could win now (${chanceText(st.p_win, n)})` : (st.is_candidate ? `Almost certainly not the answer (${chanceText(st.p_win, n)})` : "Can't win this turn")));
    if (!st.is_candidate && st.status && st.status !== "new") {      // a filler can be an ordinary word: the clues rule it out
      b.appendChild(el("p", "opt-note", "A real word, but your clues rule it out as the answer"));
    } else if (!st.is_candidate) {
      b.appendChild(el("p", "opt-note", "Your clues rule it out as the answer (not on the NYT answer list either)"));
    }
    b.appendChild(el("p", "", `${fmt(st.entropy)} bits \u00b7 typically leaves ${fmt(st.expected_remaining, 1)} \u00b7 worst case ${st.worst_case}`));
    // the same figure the explanation text quotes: the listed-words one when the ordering used it
    if (o.expected_known && o.expected_known[st.word] !== undefined) {
      const q = el("p", "strong", `Finishes in about ${fmt(o.expected_known[st.word], 2)} guesses`);
      q.title = "Counting only the words on the NYT lists, as the official WordleBot does.";
      b.appendChild(q);
      b.appendChild(el("p", "", "(listed words only)"));
    } else if (o.expected && o.expected[st.word] !== undefined) {
      b.appendChild(el("p", "strong", `Finishes in about ${fmt(o.expected[st.word], 2)} guesses`));
    }
    const use = el("button", "", `Use ${st.word}`);
    use.addEventListener("click", () => useWord(st.word));
    b.appendChild(use);
    grid.appendChild(b);
  });
  box.appendChild(grid);
  box.appendChild(el("p", "optverdict", o.explain.verdict));
  o.explain.lines.forEach((line) => box.appendChild(el("p", "hint", line)));
}

function wordSpans(entries) {
  const p = el("p", "words");
  entries.forEach((e) => {
    const sp = el("span", "", e.word);
    if (e.zipf !== null) sp.title = `everyday-English score ${e.zipf} (about 7 = "the", 4 = everyday, 1 = very rare)`;
    p.appendChild(sp);
  });
  return p;
}

function renderCandidates(lk) {
  const box = $("candGroups"); clear(box);
  const c = lk.counts;
  box.appendChild(el("p", "hint", `${c.likely.toLocaleString()} likely \u00b7 ${c.used.toLocaleString()} used before \u00b7 ${c.unlikely.toLocaleString()} new words`));
  const sections = [
    ["likely", "Likely answers", "In the answer list and not used by the NYT yet. The NYT says new words are still more common than repeats."],
    ["used", "Used before", "The NYT has used these already. It has been reusing old answers since February 2026, so they can still come up, but less often than new words. (Hidden only if 'Answers used before' is set to rule them out.)"],
    ["unlikely", "New words: not on any NYT list", "Valid words that are not on any of the NYT lists. The NYT has started using brand-new words, so these are possible but each is far less likely than a listed word. They appear once the colours leave few listed words, or if nothing on the lists fits."],
  ];
  sections.forEach(([key, title, desc]) => {
    const entries = lk.groups[key];
    if (!c[key]) return;
    const wrap = el("div", "candgroup");
    wrap.appendChild(el("h3", "", `${title} (${c[key].toLocaleString()})`));
    wrap.appendChild(el("p", "desc", desc));
    if (key === "likely" && lk.familiarity_available) {
      [["common", "Common everyday words"], ["fairly common", "Fairly common"], ["less common", "Less common (more unusual words)"]].forEach(([band, label]) => {
        const part = entries.filter((e) => e.band === band);
        if (!part.length) return;
        wrap.appendChild(el("h4", "", `${label} (${part.length})`));
        wrap.appendChild(wordSpans(part));
      });
    } else {
      wrap.appendChild(wordSpans(entries));
    }
    if (entries.length < c[key]) wrap.appendChild(el("p", "desc", `\u2026and ${c[key] - entries.length} more not shown.`));
    box.appendChild(wrap);
  });
  if (c.likely && !lk.familiarity_available) {
    box.appendChild(el("p", "desc", "Tip: install the optional 'wordfreq' package to see how common each word is (see the README)."));
  }
}

function useWord(word) {
  entry.word = word.toLowerCase();
  entry.colours = [0, 0, 0, 0, 0];
  syncEntry();
  $("wordInput").focus();
}

function renderOutcomes(out, word, n, targetTable = $("outcomeTable"), hintNode = $("outcomeHint"), card = $("outcomeCard")) {
  if (card) card.hidden = false;
  if (hintNode) {
    const listed = out.total === undefined || out.total >= n;
    hintNode.textContent = listed
      ? `If you play ${word}, the colours Wordle shows will land the ${n.toLocaleString()} possible answers in ` +
        `${out.total_groups} different groups. The biggest groups are below - the more even they are, the better the guess.`
      : `If you play ${word}, the colours Wordle shows will land the ${out.total.toLocaleString()} listed possible answers in ` +
        `${out.total_groups} different groups (the other ${(n - out.total).toLocaleString()} ${n - out.total === 1 ? "is a new word" : "are new words"}, ` +
        `which this table leaves out). The biggest groups are below - the more even they are, the better the guess.`;
  }
  clear(targetTable);
  const head = el("tr");
  ["Colours", "Answers", "Examples"].forEach((h) => head.appendChild(el("th", "", h)));
  targetTable.appendChild(head);
  out.groups.forEach((g) => {
    const tr = el("tr");
    const sq = el("td", "emoji");
    sq.setAttribute("aria-label", g.emoji.replace(/\u2b1b/g, "grey ").replace(/\ud83d\udfe8/g, "yellow ").replace(/\ud83d\udfe9/g, "green ").trim());
    [...g.emoji].forEach((ch) => sq.appendChild(el("span", "sq " + (ch === "\ud83d\udfe9" ? "g" : ch === "\ud83d\udfe8" ? "y" : "x"))));
    tr.appendChild(sq);
    tr.appendChild(el("td", "num", String(g.count)));
    const td = el("td", "dim examples");
    td.dataset.words = JSON.stringify(g.examples);
    td.dataset.total = String(g.count);
    tr.appendChild(td);
    targetTable.appendChild(tr);
  });
  fitExamples(targetTable);
}

// Show as many example words as fit on two lines of the cell, then "and N more". Re-run when the window size changes.
function fitExamples(table) {
  table.querySelectorAll("td.examples").forEach((td) => {
    const words = JSON.parse(td.dataset.words), total = Number(td.dataset.total);
    td.textContent = "x";
    const lineH = td.getBoundingClientRect().height;
    const limit = lineH * 2 + 2;
    const text = (n) => words.slice(0, n).join(", ") + (n < total ? `, \u2026 and ${(total - n).toLocaleString()} more` : "");
    let lo = 1, hi = words.length;
    while (lo < hi) {                       // biggest n whose text still fits on two lines
      const mid = Math.ceil((lo + hi) / 2);
      td.textContent = text(mid);
      if (td.getBoundingClientRect().height <= limit) lo = mid; else hi = mid - 1;
    }
    td.textContent = text(lo);
  });
}
let fitTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(fitTimer);
  fitTimer = setTimeout(() => new Set([...document.querySelectorAll("td.examples")].map((td) => td.closest("table"))).forEach(fitExamples), 150);
});

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "86%", "7.1%", "under 0.1%" (a word that cannot be the answer shows a dash)
function chancePercent(s) {
  if (!s.is_candidate) return "\u2013";
  const p = s.p_win || 0;
  if (p < 0.001) return "under 0.1%";
  if (p >= 0.095) return Math.round(p * 100) + "%";
  return (p * 100).toFixed(1) + "%";
}

// "2022-09-02" -> "2 Sep 2022" (anything that is not a date is shown as it is).
function niceDay(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
  return m ? `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}` : String(iso || "");
}

// Where a word stands with the NYT: "Used 10 Jan 2025 (22 months ago)", "Not used yet", or "Not on answer list".
function pastAnswerText(s, today = new Date()) {
  if (s.status === "used" && s.last_used) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s.last_used);
    if (m) {
      const d = new Date(+m[1], +m[2] - 1, +m[3]);
      const days = Math.max(0, Math.round((new Date(today.getFullYear(), today.getMonth(), today.getDate()) - d) / 86400000));
      const months = Math.round(days / 30.44);
      const ago = days < 45 ? `${days} day${days === 1 ? "" : "s"} ago`
        : days < 730 ? `${months} month${months === 1 ? "" : "s"} ago` : `${(days / 365.25).toFixed(1)} years ago`;
      return { used: true, text: `Used ${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]} (${ago})` };
    }
    return { used: true, text: "Used before" };
  }
  if (s.status === "new") return { used: false, text: "Not on answer list" };
  if (s.status === "listed" || s.status === "bot") return { used: false, text: "Not used yet" };
  return { used: false, text: "\u2013" };
}

// What the less obvious Top guesses columns mean (shown when you hover over the heading).
const COLUMN_HELP = {
  "Bits": "How much the guess is expected to tell you. More is better.",
  "Avg left": "How many possible answers are typically left after this guess.",
  "Worst": "How many possible answers are left in the unluckiest case.",
};
function renderTop(top, n, shownWord) {
  $("topCard").hidden = false;
  const t = $("topTable"); clear(t);
  const head = el("tr");
  [["#", ""], ["Word", ""], ["Bits", ""], ["Avg left", ""], ["Worst", ""], ["Type", ""], ["Chance of winning", "num"],
   ["Past NYT answer", ""], ["Everyday English", ""]].forEach(([h, c]) => {
    const th = el("th", c, h);
    if (COLUMN_HELP[h]) th.title = COLUMN_HELP[h];
    head.appendChild(th);
  });
  t.appendChild(head);
  // When the table mixes words that could be the answer with words that can't, say so: a new player can otherwise read a
  // row of fillers as more possible answers. A divider goes in only when every filler comes after every real guess.
  const isReal = (s) => s.is_candidate && !isLongShot(s);
  const mixed = top.some(isReal) && top.some((s) => !isReal(s));
  const firstFiller = top.findIndex((s) => !isReal(s));
  const partitioned = mixed && top.slice(firstFiller).every((s) => !isReal(s));
  top.forEach((s, i) => {
    if (partitioned && i === firstFiller) {
      const div = el("tr", "top-divider");
      const cell = el("td", "", "Words below can't be the answer: they are played only for the information they give");
      cell.colSpan = 9;
      div.appendChild(cell);
      t.appendChild(div);
    }
    const tr = el("tr", "clickable" + (s.word === shownWord ? " selected" : "") + (mixed && !isReal(s) ? " filler-row" : ""));
    tr.title = `Explain ${s.word}`;
    tr.setAttribute("aria-selected", s.word === shownWord ? "true" : "false");
    tr.appendChild(el("td", "", String(i + 1)));
    tr.appendChild(el("td", "word", s.word));
    tr.appendChild(el("td", "num", fmt(s.entropy)));
    tr.appendChild(el("td", "num", fmt(s.expected_remaining, 2)));
    tr.appendChild(el("td", "num", String(s.worst_case)));
    tr.appendChild(el("td", "", s.is_candidate && !isLongShot(s) ? "Real guess" : "Filler"));
    tr.appendChild(el("td", "num", chancePercent(s)));
    const past = pastAnswerText(s);
    tr.appendChild(el("td", past.used ? "used-before" : "", past.text));
    tr.appendChild(el("td", "", s.band || "unknown"));
    tr.tabIndex = 0;
    tr.addEventListener("click", () => setFocus(s.word));
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setFocus(s.word); } });
    t.appendChild(tr);
  });
}

// ---------------------------------------------------------------- compare my guess
$("compareInput").addEventListener("input", (e) => {
  e.target.value = e.target.value.replace(/[^a-zA-Z]/g, "").toUpperCase().slice(0, 5);
  // The result on screen belongs to the word that was compared, so drop it once the word is edited.
  if (e.target.value.length !== 5) { compareSeq++; hideCompare(); }
});
$("compareClear").addEventListener("click", () => {
  compareSeq++; $("compareInput").value = ""; hideCompare(); $("compareInput").focus();
});
$("compareInput").addEventListener("keydown", (e) => { if (e.key === "Enter") doCompare(); });
$("compareBtn").addEventListener("click", () => doCompare());

let compareSeq = 0;
function hideCompare() { $("compareOut").hidden = true; say($("compareMsg"), ""); }

async function doCompare(quiet = false) {
  const word = $("compareInput").value.trim();
  if (word.length !== 5) { if (!quiet) say($("compareMsg"), "Type a 5-letter word to compare.", true); return; }
  const seq = ++compareSeq;
  try {
    const d = await api("/api/compare", { history, word, ...settings() });
    if (seq !== compareSeq) return;  // cleared or edited while waiting
    say($("compareMsg"), "");
    renderCompare(d);
  } catch (e) {
    if (seq !== compareSeq) return;
    $("compareOut").hidden = true;
    say($("compareMsg"), e.message, true);
  }
}

function renderCompare(d) {
  const box = $("compareOut"); clear(box); box.hidden = false;
  const label = d.explain.label;
  box.appendChild(el("p", "verdict " + label, d.explain.verdict));

  const t = el("table");
  const head = el("tr");
  const cols = ["Guess", "Bits", "Avg left", "Worst"].concat(d.expected ? ["Finishes in"] : [], ["Rank"]);
  cols.forEach((h) => head.appendChild(el("th", "", h)));
  t.appendChild(head);
  [[d.mine, "Yours"], [d.best, "Best"]].forEach(([s, who]) => {
    const tr = el("tr");
    const w = el("td", "word", s.word); w.appendChild(el("span", "dim", `  ${who}`));
    tr.appendChild(w);
    tr.appendChild(el("td", "num", fmt(s.entropy)));
    tr.appendChild(el("td", "num", fmt(s.expected_remaining, 2)));
    tr.appendChild(el("td", "num", String(s.worst_case)));
    if (d.expected) tr.appendChild(el("td", "num", d.expected[s.word] !== undefined ? fmt(d.expected[s.word], 2) : "\u2013"));
    tr.appendChild(el("td", "num", s.rank ? `#${s.rank}` : "\u2013"));
    t.appendChild(tr);
  });
  box.appendChild(t);

  const why = el("ul", "why");
  d.explain.simple.forEach((line) => why.appendChild(el("li", "", line)));
  box.appendChild(why);

  const tech = el("details", "tech");
  tech.appendChild(el("summary", "", "More technical detail"));
  const ul = el("ul");
  d.explain.technical.forEach((line) => ul.appendChild(el("li", "", line)));
  tech.appendChild(ul);
  box.appendChild(tech);

  const split = el("details", "tech");
  split.appendChild(el("summary", "", `How ${d.mine.word} would split the answers`));
  const table = el("table");
  split.appendChild(table);
  box.appendChild(split);
  renderOutcomes(d.outcomes, d.mine.word, d.n, table, null, null);
}

// ---------------------------------------------------------------- settings changes
["hardMode", "usedMode", "widePool", "realOnly", "topN", "openerGoal", "newWords"].forEach((id) => {
  $(id).addEventListener("change", () => { saveSettings(); syncUsedMode(); runAnalysis(); refreshCompare(); });
});

const USED_TIP = $("usedLabel").title;
let usedKnown = false;
function syncUsedMode() {
  const wide = $("widePool").checked;
  $("usedMode").disabled = !usedKnown || wide;
  $("newWords").disabled = wide;
  $("usedLabel").classList.toggle("disabled", !usedKnown || wide);
  $("usedLabel").title = wide ? "Not used while 'Treat any valid word as a possible answer' is on." : USED_TIP;
}

// ---------------------------------------------------------------- word lists
async function loadStatus() {
  try {
    const res = await fetch("/api/status");
    const s = await res.json();
    const parts = [`${s.answers.toLocaleString()} possible answers, ${s.guesses.toLocaleString()} valid guesses.`];
    ["answers", "guesses"].forEach((k) => {
      if (s.meta[k]) parts.push(`${k === "answers" ? "Answers" : "Guesses"}: ${s.meta[k].source}, updated ${s.meta[k].updated.slice(0, 10)}.`);
    });
    parts.push(s.used_answers_known
      ? `${(s.used_days_known || s.used_answers_known).toLocaleString()} past NYT answers downloaded` +
        (s.used_days_known > s.used_answers_known
          ? ` (${s.used_answers_known.toLocaleString()} different words, because ${(s.used_days_known - s.used_answers_known).toLocaleString()} ${s.used_days_known - s.used_answers_known === 1 ? "has" : "have"} been used more than once).`
          : ".")
      : "No past NYT answers downloaded yet.");
    $("listStatus").textContent = parts.join(" ");
    usedKnown = !!s.used_answers_known;
    syncUsedMode();
  } catch (e) {
    $("listStatus").textContent = "Couldn't read the word list status.";
  }
}

function wordsBlock(title, words) {
  const d = el("div", "diff");
  d.appendChild(el("h3", "", `${title} (${words.length})`));
  d.appendChild(el("div", "diff-words", words.slice(0, 80).join(" ") + (words.length > 80 ? " …" : "")));
  return d;
}

$("checkBtn").addEventListener("click", async () => {
  const out = $("updateOut"); clear(out); out.appendChild(el("p", "hint", "Checking…"));
  $("applyBtn").hidden = true;
  try {
    const s = await api("/api/words/check");
    clear(out);
    for (const [kind, info] of Object.entries(s.lists)) {
      const name = kind === "answers" ? "Answer list" : "Guess list";
      if (info.error) { out.appendChild(el("p", "msg error", `${name}: ${info.error}`)); continue; }
      if (!info.added.length && !info.removed.length) {
        out.appendChild(el("p", "hint", `${name}: no changes (${info.local_count.toLocaleString()} words, source: ${info.source}).`));
        continue;
      }
      out.appendChild(el("p", "", `${name}: ${info.added.length} to add, ${info.removed.length} to remove (source: ${info.source}).`));
      if (info.added.length) out.appendChild(wordsBlock("Would be added", info.added));
      if (info.removed.length) out.appendChild(wordsBlock("Would be removed", info.removed));
    }
    $("applyBtn").hidden = !s.has_changes;
  } catch (e) {
    clear(out); out.appendChild(el("p", "msg error", e.message));
  }
});

$("applyBtn").addEventListener("click", async () => {
  try {
    const r = await api("/api/words/apply");
    $("updateOut").appendChild(r.applied.length
      ? el("p", "win", `Updated: ${r.applied.join(", ")}. Old files were backed up first.`)
      : el("p", "hint", "Nothing to apply. Press \u201cCheck for word list updates\u201d again."));
    $("applyBtn").hidden = true;
    await loadStatus();
    runAnalysis();
  } catch (e) {
    $("updateOut").appendChild(el("p", "msg error", e.message));
  }
});

$("nytBtn").addEventListener("click", async () => {
  const out = $("updateOut"); clear(out);
  const line = el("p", "hint", "Contacting the NYT…"); out.appendChild(line);
  $("nytBtn").disabled = true;
  try {
    for (;;) {
      const r = await api("/api/words/nyt-sync");
      if (r.error) { line.textContent = `Stopped: ${r.error} Progress is saved; run it again later. (${r.total_known} answers so far)`; line.className = "msg error"; break; }
      line.textContent = `Downloaded ${r.total_known.toLocaleString()} past answers so far, ${r.remaining.toLocaleString()} days to go…`;
      if (!r.remaining) { line.textContent = `Done: ${r.total_known.toLocaleString()} past answers saved.`; break; }
      if (!r.fetched) {
        line.textContent = `Stopped: nothing new could be downloaded, with ${r.remaining.toLocaleString()} days still to go. Progress is saved; run it again later.`;
        line.className = "msg error"; break;
      }
    }
  } catch (e) {
    line.textContent = e.message; line.className = "msg error";
  }
  $("nytBtn").disabled = false;
  await loadStatus();
  runAnalysis();                                  // the new past answers change the candidates and the weighting
});

// ---------------------------------------------------------------- random starting word (a challenge)
// Asking for a word uses nothing up. It only counts as played (and then rests for 365 words) when it is entered as the
// first guess of a game. The draw and the rest list are on the server (wordle_coach/randomopener.py).
let randomUsed = "";                                  // the word the player last pressed Use on
let randomWord = "";                                   // the word on show, in capitals

function saveRandom() {
  try {
    localStorage.setItem("wc-random", JSON.stringify({ word: randomWord, pool: $("randomPool").value, remember: $("randomRemember").checked }));
  } catch (e) { /* storage unavailable: this just won't be remembered */ }
}
function renderRandom(d) {
  const out = $("randomOut"); clear(out);
  if (!randomWord) { out.hidden = true; return; }
  out.hidden = false;
  out.appendChild(el("p", "bigword", randomWord));
  if (d) {
    const n = (k) => k.toLocaleString("en-AU");
    let text = d.available === 1 ? "Only 1 word was left to choose from" : `Chosen from ${n(d.available)} words`;
    if (d.resting) text += d.resting === 1 ? "; 1 word you played recently is resting" : `; ${n(d.resting)} words you played recently are resting`;
    if (d.ignored_rest) text += "; your list of recent words was ignored because every word was on it";
    out.appendChild(el("p", "hint", text + "."));
    const cd = d.cooldown ? $("randomCooldown") : null;
    if (cd) cd.textContent = d.cooldown;
  }
  const use = el("button", "primary", `Use ${randomWord}`);
  use.type = "button";
  use.addEventListener("click", () => { randomUsed = randomWord; useWord(randomWord); });
  out.appendChild(use);
}
function loadRandom() {
  try {
    const s = JSON.parse(localStorage.getItem("wc-random") || "{}");
    if (["answers", "all"].includes(s.pool)) $("randomPool").value = s.pool;
    if (typeof s.remember === "boolean") $("randomRemember").checked = s.remember;
    if (typeof s.word === "string" && /^[A-Z]{5}$/.test(s.word)) randomWord = s.word;
  } catch (e) { /* ignore damaged saved data */ }
  renderRandom(null);
  resendPlayed();
  if (randomWord) $("randomBtn").textContent = "Give me another word";
}
// Words whose "played" report did not get through are kept and sent again later.
function pendingPlayed() {
  try { const a = JSON.parse(localStorage.getItem("wc-random-pending") || "[]"); return Array.isArray(a) ? a.filter((w) => /^[A-Z]{5}$/.test(w)) : []; }
  catch (e) { return []; }
}
function setPendingPlayed(list) {
  try { localStorage.setItem("wc-random-pending", JSON.stringify(list.slice(-50))); } catch (e) { /* storage unavailable */ }
}
async function sendPlayed(word) {
  const p = pendingPlayed();
  if (!p.includes(word)) setPendingPlayed(p.concat(word));     // keep it until the server confirms (the tab might close first)
  const done = () => setPendingPlayed(pendingPlayed().filter((w) => w !== word));
  try {
    await api("/api/random_opener_played", { word, remember: true });
    done();
  } catch (e) {
    if (e.status >= 400 && e.status < 500) done();             // a refusal will never work, so stop retrying it
  }
}
function resendPlayed() {
  if (!$("randomRemember").checked) { setPendingPlayed([]); return; }   // the player switched the list off: keep nothing
  pendingPlayed().forEach((w) => sendPlayed(w));
}
function randomWordWasPlayed() {
  if (history.length !== 1) return;
  const first = history[0].word.toUpperCase();
  if (!randomWord && !randomUsed) return;
  if (first !== randomWord && first !== randomUsed) return;
  randomWord = ""; randomUsed = ""; renderRandom(null); saveRandom();
  $("randomBtn").textContent = "Give me a word";
  if ($("randomRemember").checked) sendPlayed(first);
}
$("randomBtn").addEventListener("click", async () => {
  const btn = $("randomBtn");
  btn.disabled = true; say($("randomMsg"), "");
  resendPlayed();
  try {
    const d = await api("/api/random_opener", { pool: $("randomPool").value, remember: $("randomRemember").checked, avoid: randomWord.toLowerCase() });
    randomWord = d.word; renderRandom(d); saveRandom();
    btn.textContent = "Give me another word";
  } catch (e) {
    say($("randomMsg"), e.message, true);
  } finally {
    btn.disabled = false;
  }
});
["randomPool", "randomRemember"].forEach((id) => $(id).addEventListener("change", saveRandom));

// ---------------------------------------------------------------- start
loadSettings();
loadGame();
loadRandom();
loadLetters();
renderBoard();
loadStatus().then(() => runAnalysis());


// ---------------------------------------------------------------- dictionary: meaning and pronunciation
// Shows one word's pronunciations and meanings. `d` is the /api/define answer.
function renderDefinition(out, d, word) {
  clear(out);
  const box = el("div", "pron");
  if (d.us_say) {
    const row = el("div", "pron-row");
    row.appendChild(el("span", "pron-label", "American"));
    row.appendChild(el("span", "pron-say", d.us_say));
    box.appendChild(row);
    box.appendChild(el("p", "hint small", "Say it as it looks: ah as in father, a as in cat, uh as in cup, aw as in thought, ow as in cow, " +
      "ay as in day, y as in my, oh as in go, ee as in see, eh as in bed, ih as in sit, uu as in book, oo as in food, er as in her. " +
      "The loud syllable is in capitals."));
    const ipa = el("details", "ipa-details");
    ipa.appendChild(el("summary", "", "Phonetic symbols (for experts)"));
    ipa.appendChild(el("p", "ipa", `/${d.us}/`));
    box.appendChild(ipa);
  } else if (d.other_ipa) {
    const row = el("div", "pron-row");
    row.appendChild(el("span", "pron-label", "Pronunciation"));
    row.appendChild(el("span", "ipa", d.other_ipa));
    box.appendChild(row);
  }
  const buttons = el("div", "pron-row");
  const ACCENT = { au: "Australian", uk: "British", us: "American" };
  ["au", "uk", "us"].forEach((k) => {
    const url = d.audio && d.audio[k];
    if (!url) return;
    const b = el("button", "hear", `\u25B6 ${ACCENT[k]} recording`);
    b.title = "A recording of a real speaker, played from dictionaryapi.dev";
    b.addEventListener("click", () => { try { new Audio(url).play(); } catch (e) { /* ignore */ } });
    buttons.appendChild(b);
  });
  [["en-AU", "Australian"], ["en-US", "American"]].forEach(([lang, label]) => {
    const b = el("button", "hear", `\u25B6 ${label} computer voice`);
    b.title = `Your computer's own ${label} English text-to-speech voice reading the word. It is a synthetic voice, so unusual words may be off.`;
    b.addEventListener("click", () => speakWord(word, lang, out));
    buttons.appendChild(b);
  });
  box.appendChild(buttons);
  if (!d.audio || !d.audio.au) {
    box.appendChild(el("p", "hint small", "No Australian pronunciation guide is included: there is no free offline data for it. " +
      "The Australian computer voice above reads the word using your computer's own voice."));
  }
  out.appendChild(box);
  d.senses.forEach((s) => {
    out.appendChild(el("p", "pos", s.pos));
    const ol = el("ol", "defs");
    s.defs.forEach((t) => ol.appendChild(el("li", "", t)));
    out.appendChild(ol);
  });
  d.forms.forEach((f) => {
    out.appendChild(el("p", "pos", `a form of "${f.base}" (${f.pos})`));
    const ol = el("ol", "defs");
    f.defs.forEach((t) => ol.appendChild(el("li", "", t)));
    out.appendChild(ol);
  });
  if (!d.senses.length && !d.forms.length) {
    out.appendChild(el("p", "hint", d.online
      ? `No meaning found for ${word} online either. It may be a name, slang or a very new word.`
      : `The offline dictionary has no meaning for ${word}.${d.found ? "" : " It may be a name, slang, a very new word, or only valid in Scrabble-style lists."}`));
  }
  if (!d.online && !d.has_meaning) {
    const b = el("button", "", "Look up online");
    b.title = "Sends just this word to the free dictionaryapi.dev and Wiktionary services.";
    b.addEventListener("click", () => lookupWord(word, out, true));
    out.appendChild(b);
  }
  out.appendChild(el("p", "hint small", d.source));
}

// Speak the word with the computer's own voice (works offline; which accents exist depends on the voices installed).
function speakWord(word, lang, out) {
  if (!("speechSynthesis" in window)) {
    out.insertBefore(el("p", "hint small voice-note", "This browser can't speak words aloud."), out.firstChild);
    return;
  }
  const voices = speechSynthesis.getVoices();
  const voice = voices.find((v) => v.lang.replace("_", "-").toLowerCase() === lang.toLowerCase());
  let note = out.querySelector(".voice-note");
  if (!note) { note = el("p", "hint small voice-note"); out.insertBefore(note, out.firstChild); }
  note.textContent = voice ? "" : `No ${lang === "en-AU" ? "Australian" : "American"} voice is installed on this computer, so it may sound different. ` +
    "On Windows you can add one under Settings, Time & language, Speech.";
  const u = new SpeechSynthesisUtterance(word.toLowerCase());
  u.lang = lang;
  if (voice) u.voice = voice;
  speechSynthesis.cancel();
  speechSynthesis.speak(u);
}

async function lookupWord(word, out, online) {
  clear(out);
  out.appendChild(el("p", "hint", online ? "Looking it up online\u2026" : "Looking it up\u2026"));
  try {
    renderDefinition(out, await api("/api/define", { word, online: !!online }), word);
  } catch (e) {
    clear(out);
    out.appendChild(el("p", "msg error", e.message));
  }
}

// The "Meaning and pronunciation" fold-out under the best guess: fetched the first time it is opened.
function meaningDetails(word) {
  const det = el("details", "meaning");
  det.appendChild(el("summary", "", "Meaning and pronunciation"));
  const out = el("div", "meaning-out");
  det.appendChild(out);
  let loaded = false;
  det.addEventListener("toggle", () => { if (det.open && !loaded) { loaded = true; lookupWord(word, out, false); } });
  return det;
}

// "Anagrams" fold-out under the best guess. The count is fetched straight away so a trap is visible before opening.
function anagramDetails(word) {
  const det = el("details", "meaning");
  const sum = el("summary", "", "Anagrams");
  det.appendChild(sum);
  const out = el("div", "meaning-out");
  det.appendChild(out);
  api("/api/anagrams", { word }).then((d) => {
    if (!d.wordle_length) { det.hidden = true; return; }
    const open = d.items.filter((i) => i.status !== "new").length;
    sum.textContent = d.items.length
      ? `Anagrams: ${d.items.length} ${d.items.length === 1 ? "word shares" : "words share"} these letters` + (open ? ` (${open} possible ${open === 1 ? "answer" : "answers"})` : "")
      : "Anagrams: none";
    renderAnagrams(out, d);
  }).catch(() => { det.hidden = true; });
  return det;
}

function doDefine() {
  const word = $("defineInput").value.trim();
  if (word.length < 2) { say($("defineOut"), "Type a word to look up."); return; }
  lookupWord(word, $("defineOut"), false);
  if (word.length === 5) doAnagrams(word);
}
$("defineInput").addEventListener("input", (e) => { e.target.value = e.target.value.replace(/[^a-zA-Z]/g, "").toUpperCase().slice(0, 20); });
$("defineInput").addEventListener("keydown", (e) => { if (e.key === "Enter") doDefine(); });
$("defineBtn").addEventListener("click", doDefine);
$("defineClear").addEventListener("click", () => { $("defineInput").value = ""; clear($("defineOut")); $("defineInput").focus(); });


// ---------------------------------------------------------------- anagrams
const STATUS_WORDS = { listed: "possible answer (not used yet)", bot: "possible answer (not used yet)", used: "possible answer (used before)", new: "not on any NYT list" };
function renderAnagrams(out, d) {
  clear(out);
  if (!d.wordle_length) {
    out.appendChild(el("p", "hint", `${d.word} has ${d.word.length} letters. Anagrams are only checked among the 5-letter Wordle words.`));
    return;
  }
  if (!d.items.length) {
    out.appendChild(el("p", "hint", `No other valid Wordle word uses exactly the letters ${d.letters}. ${d.word} has no anagram to be confused with.`));
    return;
  }
  const open = d.items.filter((i) => i.status !== "new").length;     // listed, bot-confirmed or used before: all could be the answer
  out.appendChild(el("p", "", `${d.items.length} other Wordle ${d.items.length === 1 ? "word uses" : "words use"} the letters ${d.letters}` +
    (d.typed ? "" : ` (${d.word} itself is not a valid Wordle word)`) + ". " +
    (open ? (open === 1 ? "1 of them is a possible answer." : `${open} of them are possible answers.`) : "None of them is a possible answer.")));
  const t = el("table", "ana");
  const head = el("tr");
  ["Word", "Where it stands", "Everyday English"].forEach((h) => head.appendChild(el("th", "", h)));
  t.appendChild(head);
  d.items.forEach((i) => {
    const tr = el("tr");
    const w = el("td", "word"); w.appendChild(el("strong", "", i.word)); tr.appendChild(w);
    tr.appendChild(el("td", i.status === "new" ? "dim" : "", (i.status === "used" && i.last_used ? `possible answer (used before, last ${niceDay(i.last_used)})` : STATUS_WORDS[i.status])));
    tr.appendChild(el("td", "dim", i.band || ""));
    t.appendChild(tr);
  });
  out.appendChild(t);
}
async function doAnagrams(word) {
  const out = $("anagramOut");
  word = (word || $("anagramInput").value).trim();
  if (word.length < 2) { say(out, "Type a word to find its anagrams."); return; }
  $("anagramInput").value = word.toUpperCase();
  clear(out);
  out.appendChild(el("p", "hint", "Looking\u2026"));
  try { renderAnagrams(out, await api("/api/anagrams", { word })); }
  catch (e) { clear(out); out.appendChild(el("p", "msg error", e.message)); }
}
$("anagramInput").addEventListener("input", (e) => { e.target.value = e.target.value.replace(/[^a-zA-Z]/g, "").toUpperCase().slice(0, 20); });
$("anagramInput").addEventListener("keydown", (e) => { if (e.key === "Enter") doAnagrams(); });
$("anagramBtn").addEventListener("click", () => doAnagrams());
$("anagramClear").addEventListener("click", () => { $("anagramInput").value = ""; clear($("anagramOut")); $("anagramInput").focus(); });


// ---------------------------------------------------------------- play-out check (on request)
let playoutSeq = 0;
function resetPlayout(available) {
  playoutSeq++;                                  // an answer still on its way belongs to an earlier position: drop it
  $("playoutBox").hidden = !available;
  $("playoutBtn").disabled = false;
  clear($("playoutOut"));
}
async function doPlayout() {
  const seq = ++playoutSeq, out = $("playoutOut"), btn = $("playoutBtn");
  btn.disabled = true; clear(out);
  out.appendChild(el("p", "hint", "Playing out the game for every possible answer… this usually takes 1 to 4 minutes. You can keep using the page, but changing the board will cancel this check's result."));
  let d;
  try {
    d = await api("/api/playout", { history: history.map((g) => ({ word: g.word, pattern: g.pattern })), ...settings() });
  } catch (e) {
    if (seq !== playoutSeq) return;
    clear(out); out.appendChild(el("p", "msg error", e.message)); btn.disabled = false; return;
  }
  if (seq !== playoutSeq) return;
  clear(out); btn.disabled = false;
  if (d.already) { out.appendChild(el("p", "hint", "With this few words left the table above is already ranked by play-out.")); return; }
  const fmt = (x) => x.toFixed(2);
  const msg = d.gain < 0.005
    ? `Playing the game out agrees with the table: ${d.info_pick} (the coach's pick) is as good as any of the ${d.checked} words checked, at about ${fmt(d.info_expected)} guesses on average.`
    : `Playing the game out prefers ${d.best} (about ${fmt(d.best_expected)} guesses on average) to ${d.info_pick}, the coach's pick (about ${fmt(d.info_expected)}). That is ${d.gain.toFixed(2)} of a guess better, on average. The coach still suggests ${d.info_pick}; use ${d.best} if you want to trust the play-out.`;
  out.appendChild(el("p", "", msg));
  const t = el("table"), head = el("tr");
  ["#", "Word", "Type", "Average guesses", "Rank in table above"].forEach((h) => head.appendChild(el("th", "", h)));
  t.appendChild(head);
  d.rows.slice(0, 8).forEach((r, i) => {
    const tr = el("tr");
    [String(i + 1), r.word, r.real ? "Real guess" : "Filler", fmt(r.expected), String(r.info_rank)].forEach((c) => tr.appendChild(el("td", "", c)));
    t.appendChild(tr);
  });
  out.appendChild(t);
  out.appendChild(el("p", "hint", `Only words listed by the NYT are played out as possible answers, as the WordleBot does. ${d.checked} of the top ${d.asked} words were checked in ${d.seconds} seconds${d.partial ? " (it stopped early to save time, so some words were not checked)" : ""}.`));
}
$("playoutBtn").addEventListener("click", doPlayout);
