"use strict";
/* Job Radar front end. Data: data/jobs.json, meta.json, sources.json, companies.json (written by scripts/fetch.py). */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const safeUrl = u => (/^https?:\/\//i.test(u || "") ? u : "#");
const NOW = Date.now() / 1000;
const DAY = 86400;
const STATUSES = ["Saved", "Tailoring resume", "Form filled", "Applied", "Interview", "Offer", "Rejected", "Skipped"];
const LVL = {intern: "Internship", new_grad: "New grad / entry", open: "Unlabelled level"};
const SPONS = {yes: ["yes", "Mentions sponsorship"], no: ["no", "No sponsorship"], citizen: ["citizen", "Citizens / clearance only"]};
const HOU = /houston|sugar land|katy|woodlands|pearland|spring, tx|cypress, tx|pasadena, tx|league city|conroe/i;
const TEX = /texas|, tx\b|\btx\b|austin|dallas|san antonio|irving|plano|fort worth|frisco/i;
const REM = /remote|anywhere|work from home|virtual/i;

let JOBS = [], META = {}, SOURCES = {}, COMPANIES = {}, shown = 100, famOn = new Set();
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem("radar." + k)) ?? d; } catch { return d; } },
  set(k, v) { localStorage.setItem("radar." + k, JSON.stringify(v)); },
};
let TRACK = store.get("track", {});
const lastVisit = store.get("lastVisit", 0);

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), 2200);
}
function ago(ts) {
  if (!ts) return "date n/a";
  const d = (NOW - ts) / DAY;
  if (d < 1 / 24) return "just now";
  if (d < 1) return `${Math.round(d * 24)} h ago`;
  if (d < 2) return "yesterday";
  return `${Math.round(d)} days ago`;
}
const famLabel = f => (META.families || {})[f] || f;

/* ---------- load ---------- */
async function load() {
  const get = p => fetch(p, {cache: "no-cache"}).then(r => (r.ok ? r.json() : Promise.reject(p)));
  try {
    const [j, m, s, c] = await Promise.all([get("data/jobs.json"), get("data/meta.json"), get("data/sources.json"), get("data/companies.json")]);
    JOBS = j.jobs; META = m; SOURCES = s; COMPANIES = c;
  } catch (e) {
    $("#updated").textContent = "Could not load data: " + e;
    return;
  }
  const gen = new Date(META.generated);
  $("#updated").textContent = `${JOBS.length.toLocaleString()} matching roles · updated ${gen.toLocaleString([], {dateStyle: "medium", timeStyle: "short"})}`;
  setupTabs(); renderToday(); setupFilters(); renderJobs(); renderTracker(); renderSources(); renderCompanies(); renderStatus();
  store.set("lastVisit", NOW);
}

/* ---------- tabs ---------- */
function setupTabs() {
  const show = name => {
    $$(".tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
    $$(".panel").forEach(p => (p.hidden = p.id !== name));
    if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
    window.scrollTo({top: 0});
  };
  $$(".tabs button").forEach(b => b.addEventListener("click", () => show(b.dataset.tab)));
  document.addEventListener("click", e => {
    const a = e.target.closest('a[href^="#"]');
    if (a && $("#" + a.getAttribute("href").slice(1) + ".panel")) { e.preventDefault(); show(a.getAttribute("href").slice(1)); }
  });
  const h = location.hash.slice(1);
  if (h && $("#" + h + ".panel")) show(h);
}

/* ---------- job card ---------- */
function jobCard(j) {
  const t = TRACK[j.id];
  const loc = (j.loc || []).slice(0, 3).join(" · ") || "Location n/a";
  const isNew = j.seen > Math.max(lastVisit, NOW - DAY);
  const sp = SPONS[j.spons];
  const skills = (j.skills || []).slice(0, 7).map(s => `<span class="tag skill">${esc(s)}</span>`).join("");
  const cls = j.score >= 70 ? "hi" : j.score >= 55 ? "mid" : "";
  const opts = ["", ...STATUSES].map(s => `<option ${t && t.status === s ? "selected" : ""} value="${esc(s)}">${s || "Track…"}</option>`).join("");
  return `<article class="job" data-id="${esc(j.id)}">
    <div class="score ${cls}" title="Match score">${j.score}</div>
    <div>
      <a class="t" href="${esc(safeUrl(j.url))}" target="_blank" rel="noopener">${esc(j.t)}</a>
      <div class="meta">${esc(j.c)} · ${esc(loc)} · ${ago(j.posted || j.seen)}</div>
      <div class="tags">
        ${isNew ? '<span class="badge new">New</span>' : ""}
        <span class="tag">${LVL[j.lvl] || j.lvl}</span>
        <span class="tag">${esc(famLabel(j.fam))}</span>
        ${sp ? `<span class="badge ${sp[0]}">${sp[1]}</span>` : ""}
        ${HOU.test(loc) ? '<span class="badge hou">Houston</span>' : ""}
        ${j.yc ? `<span class="badge yc">YC ${typeof j.yc === "string" ? esc(j.yc) : ""}</span>` : ""}
        ${j.yoe ? `<span class="tag">${j.yoe}+ yrs asked</span>` : ""}
        ${skills}
        <span class="tag" title="Where we found it">${esc((j.src || []).join(", "))}</span>
      </div>
    </div>
    <div class="actions">
      <select aria-label="Tracking status" data-act="status">${opts}</select>
      <div class="mini">
        <button type="button" data-act="claude" title="Copy a request for Claude to tailor a resume and fill this application">Prep with Claude</button>
        <a class="tag" href="https://h1bdata.info/index.php?em=${encodeURIComponent(j.c)}&job=&city=&year=All+Years" target="_blank" rel="noopener" title="H-1B filings by this employer">H-1B</a>
      </div>
    </div>
  </article>`;
}

function wireList(root) {
  root.addEventListener("change", e => {
    if (e.target.dataset.act !== "status") return;
    const id = e.target.closest(".job").dataset.id, j = JOBS.find(x => x.id === id) || (TRACK[id] || {}).job;
    if (!e.target.value) delete TRACK[id];
    else TRACK[id] = {status: e.target.value, at: Date.now(), job: j, notes: (TRACK[id] || {}).notes || ""};
    store.set("track", TRACK); renderTracker(); toast(e.target.value ? `Marked “${e.target.value}”` : "Removed from tracker");
  });
  root.addEventListener("click", async e => {
    const b = e.target.closest('button[data-act="claude"]');
    if (!b) return;
    const id = b.closest(".job").dataset.id, j = JOBS.find(x => x.id === id) || (TRACK[id] || {}).job;
    const text = `Prepare this application for me:\n${j.t} at ${j.c} (${(j.loc || []).join("; ")})\n${j.url}\n` +
      `Family: ${famLabel(j.fam)}. Read the job description, make a tailored resume from my base resume, ` +
      `list any gaps with a project idea, then fill the form and stop before Submit.`;
    try { await navigator.clipboard.writeText(text); toast("Copied — paste it to Claude"); }
    catch { prompt("Copy this for Claude:", text); }
    if (!TRACK[id]) { TRACK[id] = {status: "Saved", at: Date.now(), job: j, notes: ""}; store.set("track", TRACK); renderTracker(); }
  });
}

/* ---------- today ---------- */
function renderToday() {
  const fresh = JOBS.filter(j => j.seen > NOW - 2 * DAY);
  const day = JOBS.filter(j => j.seen > NOW - DAY);
  const sinceVisit = lastVisit ? JOBS.filter(j => j.seen > lastVisit).length : day.length;
  const hou = JOBS.filter(j => HOU.test((j.loc || []).join(" "))).length;
  const pp = JOBS.filter(j => j.fam === "power_platform").length;
  const stat = (n, l) => `<div class="stat"><b>${n.toLocaleString()}</b><span>${l}</span></div>`;
  $("#stats").innerHTML = stat(JOBS.length, "matching roles open") + stat(day.length, "new in 24 hours") +
    stat(sinceVisit, "new since your last visit") + stat(hou, "in the Houston area") + stat(pp, "Power Platform / BA") +
    stat(JOBS.filter(j => j.lvl === "intern").length, "internships");
  const pick = fresh.filter(j => j.spons !== "citizen").sort((a, b) => b.score - a.score).slice(0, 30);
  const el = $("#shortlist");
  el.innerHTML = pick.length ? pick.map(jobCard).join("") : '<p class="empty">Nothing new in the last 48 hours yet. Check All jobs.</p>';
  wireList(el);
}

/* ---------- all jobs ---------- */
function setupFilters() {
  const fams = Object.entries(META.families || {});
  $("#famChips").innerHTML = fams.map(([k, v]) => `<button type="button" class="chip" aria-pressed="false" data-f="${k}">${esc(v)} <small>${(META.by_family || {})[k] || 0}</small></button>`).join("");
  $("#famChips").addEventListener("click", e => {
    const b = e.target.closest(".chip"); if (!b) return;
    const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", on);
    on ? famOn.add(b.dataset.f) : famOn.delete(b.dataset.f); shown = 100; renderJobs();
  });
  const srcs = Object.entries(META.by_source || {}).sort((a, b) => b[1] - a[1]);
  $("#src").innerHTML += srcs.map(([k, n]) => `<option value="${esc(k)}">${esc(k)} (${n})</option>`).join("");
  const saved = store.get("filters", {});
  for (const id of ["q", "lvl", "where", "spons", "age", "src", "sort", "min"]) if (saved[id] != null) $("#" + id).value = saved[id];
  for (const id of ["ycOnly", "hideTracked"]) if (saved[id] != null) $("#" + id).checked = saved[id];
  (saved.fams || []).forEach(f => { famOn.add(f); const b = $(`.chip[data-f="${f}"]`); if (b) b.setAttribute("aria-pressed", "true"); });
  $("#minOut").textContent = $("#min").value;
  $("#filters").addEventListener("input", () => { $("#minOut").textContent = $("#min").value; shown = 100; renderJobs(); });
  $("#more").addEventListener("click", () => { shown += 100; renderJobs(); });
  wireList($("#jobList"));
}

function filtered() {
  const q = $("#q").value.trim().toLowerCase(), lvl = $("#lvl").value, where = $("#where").value, sp = $("#spons").value;
  const age = +$("#age").value, src = $("#src").value, min = +$("#min").value, yc = $("#ycOnly").checked, ht = $("#hideTracked").checked;
  store.set("filters", {q: $("#q").value, lvl, where, spons: sp, age: $("#age").value, src, sort: $("#sort").value, min, ycOnly: yc, hideTracked: ht, fams: [...famOn]});
  const terms = q.split(/\s+/).filter(Boolean);
  let out = JOBS.filter(j => {
    if (j.score < min) return false;
    if (famOn.size && !famOn.has(j.fam)) return false;
    if (lvl && j.lvl !== lvl) return false;
    const loc = (j.loc || []).join(" ");
    if (where === "houston" && !HOU.test(loc)) return false;
    if (where === "texas" && !(TEX.test(loc) || HOU.test(loc))) return false;
    if (where === "remote" && !REM.test(loc)) return false;
    if (sp === "hide" && (j.spons === "no" || j.spons === "citizen")) return false;
    if (sp === "yes" && j.spons !== "yes") return false;
    if (sp === "no" && !(j.spons === "no" || j.spons === "citizen")) return false;
    if (age && (j.posted || j.seen) < NOW - age * DAY) return false;
    if (src && !(j.src || []).includes(src)) return false;
    if (yc && !j.yc) return false;
    if (ht && TRACK[j.id]) return false;
    if (terms.length) {
      const hay = `${j.t} ${j.c} ${loc} ${(j.skills || []).join(" ")}`.toLowerCase();
      if (!terms.every(t => hay.includes(t))) return false;
    }
    return true;
  });
  const s = $("#sort").value;
  out.sort(s === "new" ? (a, b) => (b.posted || b.seen) - (a.posted || a.seen)
    : s === "company" ? (a, b) => a.c.localeCompare(b.c) || b.score - a.score : (a, b) => b.score - a.score);
  return out;
}

function renderJobs() {
  const list = filtered();
  $("#resultCount").textContent = `${list.length.toLocaleString()} roles match these filters`;
  $("#jobList").innerHTML = list.slice(0, shown).map(jobCard).join("") || '<p class="empty">No roles match. Loosen a filter.</p>';
  $("#more").hidden = list.length <= shown;
}

/* ---------- tracker ---------- */
function renderTracker() {
  const items = Object.entries(TRACK).filter(([, v]) => v.job).sort((a, b) => b[1].at - a[1].at);
  $("#trackCount").textContent = items.filter(([, v]) => !["Rejected", "Skipped"].includes(v.status)).length;
  const counts = Object.fromEntries(STATUSES.map(s => [s, 0]));
  items.forEach(([, v]) => counts[v.status] = (counts[v.status] || 0) + 1);
  $("#board").innerHTML = STATUSES.map(s => `<div><b>${counts[s]}</b><span>${s}</span></div>`).join("");
  const el = $("#trackList");
  el.innerHTML = items.length ? items.map(([id, v]) => jobCard({...v.job, id})).join("") :
    '<p class="empty">Nothing tracked yet. Use “Track…” or “Prep with Claude” on any role.</p>';
  if (!el._wired) { wireList(el); el._wired = true; }
}
function download(name, text, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], {type})); a.download = name; a.click(); URL.revokeObjectURL(a.href);
}
$("#exportJson").addEventListener("click", () => download(`job-tracker-${new Date().toISOString().slice(0, 10)}.json`, JSON.stringify(TRACK, null, 1), "application/json"));
$("#exportCsv").addEventListener("click", () => {
  const q = s => `"${String(s ?? "").replace(/"/g, '""')}"`;
  const rows = [["Status", "Updated", "Company", "Title", "Location", "Level", "Family", "Score", "Sponsorship", "URL", "Notes"]];
  Object.values(TRACK).forEach(v => v.job && rows.push([v.status, new Date(v.at).toISOString().slice(0, 10), v.job.c, v.job.t,
    (v.job.loc || []).join("; "), v.job.lvl, famLabel(v.job.fam), v.job.score, v.job.spons || "", v.job.url, v.notes]));
  download(`job-tracker-${new Date().toISOString().slice(0, 10)}.csv`, rows.map(r => r.map(q).join(",")).join("\n"), "text/csv");
});
$("#importJson").addEventListener("change", async e => {
  const f = e.target.files[0]; if (!f) return;
  try { const data = JSON.parse(await f.text()); TRACK = {...TRACK, ...data}; store.set("track", TRACK); renderTracker(); toast(`Imported ${Object.keys(data).length} entries`); }
  catch { toast("That file is not a tracker export"); }
});

/* ---------- sources ---------- */
const SEARCH = [
  ["LinkedIn", "past 24 h", (k, l) => `https://www.linkedin.com/jobs/search/?keywords=${enc(k)}&location=${enc(l === "Remote" ? "United States" : l)}&f_TPR=r86400${l === "Remote" ? "&f_WT=2" : ""}`],
  ["Indeed", "past 24 h", (k, l) => `https://www.indeed.com/jobs?q=${enc(k)}&l=${enc(l)}&fromage=1`],
  ["Glassdoor", "past day", (k, l) => `https://www.glassdoor.com/Job/jobs.htm?sc.keyword=${enc(k)}&locKeyword=${enc(l)}&fromAge=1`],
  ["ZipRecruiter", "past day", (k, l) => `https://www.ziprecruiter.com/jobs-search?search=${enc(k)}&location=${enc(l)}&days=1`],
  ["Dice", "today", (k, l) => `https://www.dice.com/jobs?q=${enc(k)}&location=${enc(l)}&filters.postedDate=ONE`],
  ["Google Jobs", "all boards", (k, l) => `https://www.google.com/search?q=${enc(k + " jobs " + l)}&ibp=htl;jobs`],
  ["Handshake", "UH sign-in", k => `https://app.joinhandshake.com/stu/postings?query=${enc(k)}`],
  ["Built In", "tech companies", k => `https://builtin.com/jobs?search=${enc(k)}`],
  ["Wellfound", "startups", k => `https://www.google.com/search?q=${enc("site:wellfound.com/jobs " + k)}`],
  ["YC startups", "Work at a Startup", k => `https://www.google.com/search?q=${enc("site:workatastartup.com/jobs " + k)}`],
  ["Hiring Cafe", "career pages", k => `https://hiring.cafe/?searchState=${enc(JSON.stringify({searchQuery: k}))}`],
];
const enc = encodeURIComponent;
function renderSources() {
  const terms = SOURCES.search_terms || {}, fams = Object.keys(terms);
  $("#sFam").innerHTML = fams.map(f => `<option value="${f}">${esc(famLabel(f))}</option>`).join("");
  $("#sLoc").innerHTML = (SOURCES.search_locations || []).map(l => `<option>${esc(l)}</option>`).join("");
  const fillTerms = () => { $("#sTerm").innerHTML = (terms[$("#sFam").value] || []).map(t => `<option>${esc(t)}</option>`).join(""); };
  const links = () => {
    const k = $("#sTerm").value, l = $("#sLoc").value;
    $("#sLinks").innerHTML = SEARCH.map(([n, sub, f]) => `<a href="${esc(f(k, l))}" target="_blank" rel="noopener">${n}<small>${sub}</small></a>`).join("");
  };
  $("#sFam").addEventListener("change", () => { fillTerms(); links(); });
  $("#sTerm").addEventListener("change", links); $("#sLoc").addEventListener("change", links);
  fillTerms(); links();
  const label = {auto: "Auto", links: "Links", manual: "Manual"};
  $("#sourceGroups").innerHTML = (SOURCES.groups || []).map(g => `<div class="group"><h3>${esc(g.name)}</h3><p class="why">${esc(g.why)}</p>
    ${g.items.map(i => `<div class="src"><a href="${esc(i.url.startsWith("#") ? i.url : safeUrl(i.url))}" ${i.url.startsWith("#") ? "" : 'target="_blank" rel="noopener"'}>${esc(i.name)}</a>
      <span class="badge ${i.mode}">${label[i.mode]}</span><span class="tip">${esc(i.tip)}</span></div>`).join("")}</div>`).join("");
}

/* ---------- companies ---------- */
function renderCompanies() {
  const P = COMPANIES.portals || [];
  $("#compNote").textContent = `${P.length.toLocaleString()} companies' career portals are watched automatically (${(META.counts || {}).portals_ok || 0} answered on the last run). Houston-area employers are checked every run.`;
  const g = q => `https://www.google.com/search?q=${enc(q)}`;
  $("#watch").innerHTML = (COMPANIES.watch || []).map(w => `<div class="card"><b>${esc(w.name)}</b><p>${esc(w.note)}</p><div class="links">
    <a href="${g(w.name + " careers students internship data")}" target="_blank" rel="noopener">Careers</a>
    <a href="https://www.linkedin.com/jobs/search/?keywords=${enc(w.name + " data")}&f_TPR=r604800" target="_blank" rel="noopener">LinkedIn</a>
    <a href="https://h1bdata.info/index.php?em=${enc(w.name)}&job=&city=&year=All+Years" target="_blank" rel="noopener">H-1B</a></div></div>`).join("");
  const draw = () => {
    const q = $("#cq").value.trim().toLowerCase(), hou = $("#cHou").checked, yc = $("#cYc").checked, open = $("#cOpen").checked;
    const rows = P.filter(c => (!q || c.name.toLowerCase().includes(q)) && (!hou || c.houston) && (!yc || c.yc) && (!open || c.open > 0))
      .sort((a, b) => b.open - a.open || a.name.localeCompare(b.name));
    $("#compList").innerHTML = `<div class="tr h"><span>Company</span><span>Matches</span><span>Career portal</span><span>Sponsorship record</span></div>` +
      rows.slice(0, 400).map(c => `<div class="tr"><span>${esc(c.name)} ${c.houston ? '<span class="badge hou">Houston</span>' : ""} ${c.yc ? '<span class="badge yc">YC</span>' : ""}</span>
      <span>${c.open ? `<a href="#jobs" data-co="${esc(c.name)}">${c.open}</a>` : "0"}</span>
      <span>${c.boards.map(b => `<a href="${esc(safeUrl(b.url))}" target="_blank" rel="noopener">${esc(b.ats)}</a>`).join("")}</span>
      <span><a href="https://h1bdata.info/index.php?em=${enc(c.name)}&job=&city=&year=All+Years" target="_blank" rel="noopener">H-1B filings</a>
      <a href="${g("myvisajobs " + c.name + " H1B sponsor")}" target="_blank" rel="noopener">MyVisaJobs</a></span></div>`).join("") +
      (rows.length > 400 ? `<p class="muted">Showing 400 of ${rows.length}. Search to narrow.</p>` : "");
  };
  ["cq", "cHou", "cYc", "cOpen"].forEach(id => $("#" + id).addEventListener("input", draw));
  $("#compList").addEventListener("click", e => {
    const a = e.target.closest("a[data-co]"); if (!a) return;
    $("#q").value = a.dataset.co; $("#min").value = 0; $("#age").value = ""; $("#minOut").textContent = "0"; shown = 100; renderJobs();
  });
  draw();
}

/* ---------- status ---------- */
function renderStatus() {
  const m = META, max = Math.max(1, ...Object.values(m.by_source || {}));
  const bars = (o, lab = k => k) => Object.entries(o || {}).sort((a, b) => b[1] - a[1]).map(([k, v]) =>
    `<div>${esc(lab(k))}</div><div><span class="bar" style="width:${Math.max(4, (v / max) * 260)}px"></span>${v.toLocaleString()}</div>`).join("");
  $("#statusBody").innerHTML = `<div class="kv">
    <div>Last run</div><div>${new Date(m.generated).toLocaleString()} (${m.seconds}s${m.quick ? ", quick mode" : ""})</div>
    <div>Career portals answered</div><div>${(m.counts || {}).portals_ok ?? "—"} ok · ${(m.counts || {}).portals_failed ?? "—"} not polled
    (${Object.entries((m.counts || {}).fail_reasons || {}).map(([k, v]) => `${esc(k === "budget" ? "time budget / rate limit, kept last results" : k)}: ${v}`).join(", ") || "—"})</div>
    <div>Matching roles</div><div>${m.total.toLocaleString()}</div></div>
    <h3>Roles by source</h3><div class="kv">${bars(m.by_source)}</div>
    <h3>Roles by family</h3><div class="kv">${bars(m.by_family, famLabel)}</div>
    <h3>Roles by level</h3><div class="kv">${bars(m.by_level, k => LVL[k] || k)}</div>
    <h3>Errors on last run (${m.errors_total})</h3>${m.errors && m.errors.length ? `<pre class="err">${esc(m.errors.join("\n"))}</pre>` : '<p class="muted">None.</p>'}
    <h3>How it works</h3><p class="muted">A GitHub Action runs every 6 hours. It reads the SimplifyJobs internship and new-grad lists, the Hacker News hiring thread,
    Remotive, Remote OK and Amazon Jobs, then polls company career portals on Workday, Greenhouse, Lever, Ashby and SmartRecruiters (Houston and
    priority companies every run, the rest of Workday in rotating thirds). It keeps US roles that fit the job families, drops senior titles and
    postings asking for 3+ years, reads descriptions for sponsorship language, scores each role against the skills profile, and opens a daily
    digest issue on GitHub.</p>`;
}

load();
