"use strict";
// All text goes through textContent / createTextNode: Excel, qTest and Jira content is never parsed as HTML.
const $ = id => document.getElementById(id);
const BUCKETS = {passed: "Passed", blocked: "Blocked", failed: "Failed", incomplete: "Incomplete", not_run: "Not run"};
const LEVELS = {critical: "Critical", high: "High", medium: "Medium", low: "Low"};
const HEALTH = {complete: ["✓", "Complete"], on_track: ["✓", "On track"], at_risk: ["!", "At risk"], behind: ["✕", "Behind"],
                not_started: ["–", "Not started"], unknown: ["?", "Unknown"], no_data: ["?", "No data"]};
let state = null, timer = null, requestNo = 0;

function el(tag, attrs = {}, ...kids) {
  const node = tag.startsWith("svg:") ? document.createElementNS("http://www.w3.org/2000/svg", tag.slice(4)) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) k === "tip" ? addTip(node, v) : node.setAttribute(k, v);
  node.append(...kids.flat().filter(k => k != null).map(k => k instanceof Node ? k : String(k)));
  return node;
}
function moveTip(x, y, text) {
  const tip = $("tip"); tip.textContent = text; tip.hidden = false;
  tip.style.left = Math.max(4, Math.min(x + 12, innerWidth - tip.offsetWidth - 8)) + "px";
  tip.style.top = Math.max(4, Math.min(y + 14, innerHeight - tip.offsetHeight - 8)) + "px";
}
function addTip(node, text) {
  node.tabIndex = 0; node.setAttribute("role", "img"); node.setAttribute("aria-label", text.replace(/\n/g, ", "));
  node.addEventListener("pointermove", e => moveTip(e.clientX, e.clientY, text));
  node.addEventListener("focus", () => { const r = node.getBoundingClientRect(); moveTip(r.left, r.bottom, text); });
  for (const e of ["pointerleave", "blur"]) node.addEventListener(e, () => $("tip").hidden = true);
}
const num = n => n == null ? "–" : n.toLocaleString();
const pct = x => x == null ? "–" : (x > 0 && x < 1 ? Math.min(99, Math.max(1, Math.round(x * 100))) : Math.round(x * 100)) + "%";
const day = s => s ? new Date(s + "T00:00").toLocaleDateString(undefined, {day: "numeric", month: "short"}) : "–";
const legend = names => el("div", {class: "legend"}, Object.entries(names).map(([k, v]) =>
  el("span", {}, el("span", {class: "sw", style: `background:var(--${k})`}), v)));
const health = h => el("span", {class: "health"}, el("i", {"aria-hidden": "true",
  style: `color:var(--${{behind: "failed", at_risk: "blocked", on_track: "passed", complete: "passed"}[h] || "ink2"})`}, HEALTH[h][0]), HEALTH[h][1]);

function stack(counts, names, label, width) {
  const tip = label + "\n" + Object.entries(names).map(([k, v]) => `${v}: ${num(counts[k])}`).join("\n");
  return el("div", {class: "stack", style: width != null ? `width:${width}%` : null, tip},
    Object.keys(names).filter(k => counts[k]).map(k => el("i", {style: `flex:${counts[k]} 0 0;background:var(--${k})`})));
}
function table(id, columns, rows, empty) {
  $(id).replaceChildren(
    el("thead", {}, el("tr", {}, columns.map(([title, , cls]) => el("th", {scope: "col", class: cls}, title)))),
    el("tbody", {}, rows.length ? rows.map(r => el("tr", {}, columns.map(([, get, cls]) => el("td", {class: cls}, get(r)))))
      : el("tr", {}, el("td", {colspan: columns.length, class: "muted"}, empty))));
}

function kpis(d) {
  const s = d.summary, open = d.defects.filter(x => x.open), severe = open.filter(x => x.level === "critical" || x.level === "high").length;
  const tile = (label, value, note, cls = "") => el("div", {class: "kpi " + cls}, el("span", {class: "muted"}, label), el("b", {}, value), el("span", {class: "muted"}, note));
  $("kpis").replaceChildren(
    tile("Executed against plan", s.planned ? pct(s.executed / s.planned) : "–",
      [`${num(s.executed)} of ${num(s.planned)} planned tests. `, health(s.health), d.excluded ? ` (${d.excluded} plan rows without data left out)` : ""], "hero"),
    tile("Due by yesterday", num(s.due), s.due == null ? "Some plan dates are missing" :
      s.executed >= s.due ? `${num(s.executed - s.due)} ahead` : `${num(s.due - s.executed)} short`),
    tile("Pass rate", pct(s.pass_rate), `${num(s.counts.passed)} passed, ${num(s.counts.failed)} failed`),
    tile("Blocked", num(s.counts.blocked), `${num(s.counts.incomplete)} incomplete`),
    tile("Open defects", num(open.length), `${num(severe)} critical or high`));
}

function burnup(d) {
  const box = $("burnup"), pts = d.burnup;
  if (!pts.length) return box.replaceChildren(el("p", {class: "muted"}, "No plan rows with both dates and qTest data."));
  const W = Math.max(300, box.clientWidth), H = 260, L = 44, R = 12, T = 10, B = 26;
  const max = Math.max(1, ...pts.map(p => Math.max(p.planned, p.executed || 0)));
  const pow = 10 ** Math.floor(Math.log10(max / 4 || 1)), step = Math.max(1, [1, 2, 5, 10].map(m => m * pow).find(s => max / s <= 5));
  const top = Math.ceil(max / step) * step;
  const x = i => L + (pts.length > 1 ? i / (pts.length - 1) : 0.5) * (W - L - R), y = v => H - B - v / top * (H - T - B);
  const path = key => pts.map((p, i) => p[key] == null ? "" : `${i ? "L" : "M"}${x(i)},${y(p[key])}`).join("");
  const svg = el("svg:svg", {viewBox: `0 0 ${W} ${H}`, height: H, role: "img", tabindex: 0,
    "aria-label": "Cumulative planned and executed tests by day. Use left and right arrow keys to read each day."});
  for (let v = 0; v <= top; v += step) svg.append(
    el("svg:line", {x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "var(--line)"}),
    el("svg:text", {x: L - 8, y: y(v) + 4, "text-anchor": "end"}, num(v)));
  const every = Math.ceil(pts.length / Math.max(2, Math.floor((W - L) / 80)));
  pts.forEach((p, i) => i % every === 0 && svg.append(el("svg:text", {x: x(i), y: H - 6, "text-anchor": i ? "middle" : "start"}, day(p.date))));
  svg.append(el("svg:path", {d: path("planned"), fill: "none", stroke: "var(--ink2)", "stroke-width": 1.5, "stroke-dasharray": "6 4"}),
    el("svg:path", {d: path("executed"), fill: "none", stroke: "var(--accent)", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round"}));
  const last = pts.findLastIndex(p => p.executed != null);
  if (last >= 0) svg.append(el("svg:circle", {cx: x(last), cy: y(pts[last].executed), r: 5, fill: "var(--accent)", stroke: "var(--surface)", "stroke-width": 2}));
  const cross = el("svg:line", {y1: T, y2: H - B, stroke: "var(--ink2)", visibility: "hidden"});
  svg.append(cross);
  let at = Math.max(0, last);
  const show = (i, cx, cy) => {
    at = Math.max(0, Math.min(pts.length - 1, i)); const p = pts[at];
    cross.setAttribute("x1", x(at)); cross.setAttribute("x2", x(at)); cross.setAttribute("visibility", "visible");
    const r = svg.getBoundingClientRect();
    moveTip(cx ?? r.left + x(at), cy ?? r.top + 40, `${day(p.date)}\nPlanned: ${num(p.planned)}\nExecuted: ${num(p.executed)}`);
  };
  const hide = () => { cross.setAttribute("visibility", "hidden"); $("tip").hidden = true; };
  svg.addEventListener("pointermove", e => { const r = svg.getBoundingClientRect();
    show(Math.round(((e.clientX - r.left) * W / r.width - L) / (W - L - R) * (pts.length - 1)), e.clientX, e.clientY); });
  svg.addEventListener("focus", () => show(at));
  svg.addEventListener("keydown", e => { const s = {ArrowLeft: -1, ArrowRight: 1}[e.key]; if (s) { e.preventDefault(); show(at + s); } });
  svg.addEventListener("pointerleave", hide); svg.addEventListener("blur", hide);
  box.replaceChildren(el("div", {class: "legend"}, el("span", {}, el("span", {class: "sw dash"}), " Planned"),
    el("span", {}, el("span", {class: "sw line", style: "background:var(--accent)"}), "Executed")), svg);
}

function defectChart(d) {
  $("defnote").textContent = d.phase ? "Only defects linked to test runs in this phase." : "From each team's Jira mapping, plus defects linked in qTest.";
  const max = Math.max(1, ...d.teams.map(t => t.open_total));
  $("defchart").replaceChildren(legend(LEVELS), ...d.teams.map(t => el("div", {class: "hbar"}, el("span", {}, t.team),
    el("div", {class: "end"}, stack(t.open_defects, LEVELS, t.team, t.open_total / max * 85), num(t.open_total)))));
}

function defectTable() {
  const rows = state.defects.filter(x => (!$("onlyopen").checked || x.open) && (!$("onlylinked").checked || x.runs.length));
  $("defcount").textContent = `${num(rows.length)} shown`;
  table("defects", [
    ["Key", x => /^https:\/\//.test(x.url) ? el("a", {href: x.url, target: "_blank", rel: "noopener"}, x.key) : x.key, "nw"],
    ["Summary", x => x.summary], ["Priority", x => x.priority], ["Status", x => x.status, "nw"], ["Team", x => x.teams.join(", ") || "–"],
    ["Assignee", x => x.assignee], ["Created", x => day(x.created), "nw"],
    ["Linked runs", x => x.runs.length ? el("span", {title: x.runs.join(", ")}, x.runs.slice(0, 3).join(", ") + (x.runs.length > 3 ? ` +${x.runs.length - 3}` : "")) : "–"],
  ], rows, "No defects match.");
}

function options(id, all, values, current) {
  $(id).replaceChildren(el("option", {value: ""}, all), ...values.map(v => el("option", {value: v}, v)));
  $(id).value = values.includes(current) ? current : "";
}

function render(d) {
  $("demo").hidden = d.mode !== "demo";
  $("error").hidden = !d.error;
  $("error").textContent = d.error ? `Refresh failed: ${d.error}.${d.ready ? " Showing the last data that loaded." : ""}` : "";
  $("refresh").disabled = d.refreshing;
  $("loading").hidden = d.ready || !d.refreshing;
  $("content").hidden = !d.ready;
  $("updated").textContent = d.refreshing ? "Refreshing…" : d.ready ? "Updated " + new Date(d.updated).toLocaleString([], {dateStyle: "medium", timeStyle: "short"}) : "";
  if (!d.ready) return;
  state = d;
  $("warnings").hidden = !d.warnings.length;
  $("warnings").firstElementChild.textContent = `${d.warnings.length} data ${d.warnings.length === 1 ? "issue" : "issues"} to check`;
  $("warnings").lastElementChild.replaceChildren(...d.warnings.map(w => el("li", {}, w)));
  options("team", "All teams", d.filters.teams, d.team); options("phase", "All phases", d.filters.phases, d.phase);
  kpis(d); burnup(d); defectChart(d);
  $("teamlegend").replaceChildren(legend(BUCKETS));
  const counts = Object.entries(BUCKETS).map(([k, v]) => [v, t => t.health === "no_data" ? "–" : num(t.counts[k]), "n"]);
  table("teams", [["Team", t => t.team], ["Schedule", t => health(t.health)],
    ["Test run status", t => stack(t.counts, BUCKETS, t.team)], ...counts,
    ["Executed", t => num(t.executed), "n"], ["Due", t => num(t.due), "n"], ["Planned", t => num(t.planned), "n"],
    ["Pass rate", t => pct(t.pass_rate), "n"], ["Open defects", t => num(t.open_total), "n"]], d.teams, "No teams match.");
  table("plan", [["Team", r => r.team], ["Phase", r => r.phase], ["Schedule", r => health(r.health)],
    ["Start", r => day(r.start), "nw"], ["End", r => day(r.end), "nw"], ["Planned", r => num(r.planned), "n"],
    ["In qTest", r => r.error ? "–" : num(r.total_runs), "n"], ["Due", r => num(r.due), "n"], ["Executed", r => r.error ? "–" : num(r.executed), "n"],
    ["Pass rate", r => pct(r.pass_rate), "n"], ["Owner", r => r.owner || "–"], ["qTest folder", r => r.qtest_folder || "–"]], d.plan, "No plan rows match.");
  defectTable();
}

async function load() {
  clearTimeout(timer);
  const mine = ++requestNo, q = new URLSearchParams(location.search), team = q.get("team") || "", phase = q.get("phase") || "";
  let wait = 60000;
  try {
    const resp = await fetch("/api/data?" + new URLSearchParams({team, phase}));
    if (!resp.ok) throw new Error(`server returned ${resp.status}`);
    const d = await resp.json();
    if (mine !== requestNo) return;
    render({...d, team, phase});
    if (d.refreshing) wait = 1500;
  } catch (err) {
    if (mine !== requestNo) return;
    $("error").hidden = false; $("error").textContent = `Cannot update the dashboard (${err.message}). Is the server running?`;
  }
  timer = setTimeout(load, wait);
}
for (const id of ["team", "phase"]) $(id).addEventListener("change", () => {
  const q = new URLSearchParams();
  for (const k of ["team", "phase"]) if ($(k).value) q.set(k, $(k).value);
  history.replaceState(null, "", q.size ? "?" + q : location.pathname); load();
});
for (const id of ["onlyopen", "onlylinked"]) $(id).addEventListener("change", defectTable);
$("refresh").addEventListener("click", async () => { $("refresh").disabled = true; try { await fetch("/api/refresh", {method: "POST"}); } catch { /* load() reports it */ } load(); });
let resize; addEventListener("resize", () => { clearTimeout(resize); resize = setTimeout(() => state && burnup(state), 150); });
load();
