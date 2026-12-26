"use strict";
const $ = (s) => document.querySelector(s);
const MEDIA = ["sonarr", "radarr", "lidarr", "readarr"];
const MEDIA_TABS = [...MEDIA, "whisparr", "bazarr"];
const TORRENT = ["qbittorrent", "transmission", "deluge", "rtorrent"];
let config = { apps: [], types: {}, groups: [], options: {} };
const connected = (...types) => config.apps.filter((a) => a.enabled && types.includes(a.type));

// Build DOM nodes. Text is always inserted as text, never as HTML.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "width") node.style.width = v;
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
  return node;
}

async function api(path, body, method) {
  const options = body === undefined && !method ? {} : {
    method: method || "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "MediaMonitor" },
    body: JSON.stringify(body || {}),
  };
  const response = await fetch("/api/" + path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function toast(message, bad = false) {
  const t = el("div", { class: "toast" + (bad ? " error" : "") }, message);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), bad ? 8000 : 3500);
}

async function run(button, work, quiet) {
  if (button) button.disabled = true;
  try {
    const result = await work();
    if (result && result.message && !quiet) toast(result.message);
    return result;
  } catch (e) {
    toast(e.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

const num = (v) => (v === null || v === undefined ? "–" : v.toLocaleString());
function bytes(v) {
  if (v === null || v === undefined) return "–";
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i > 2 ? 1 : 0)} ${units[i]}`;
}
const rate = (v) => `${bytes(v)}/s`;
function duration(s) {
  if (!s) return "";
  if (s >= 3600) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m left`;
  return s >= 60 ? `${Math.floor(s / 60)}m left` : `${s}s left`;
}
const figure = (s) => (s.unit === "bytes" ? bytes(s.value) : s.unit === "rate" ? rate(s.value) : num(s.value));
const track = (pct) => el("div", { class: "track" }, el("i", { width: `${Math.min(100, pct || 0)}%` }));
const empty = (text) => el("p", { class: "empty" }, text);
function table(target, headings, rows, none) {
  (typeof target === "string" ? $(target) : target).replaceChildren(rows.length
    ? el("table", {}, el("thead", {}, el("tr", {}, headings.map((h) => el("th", {}, h)))),
        el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c) => el("td", {}, c))))))
    : empty(none));
}
const button = (label, onclick, attrs = {}) => el("button", { type: "button", ...attrs, onclick: (e) => onclick(e.currentTarget) }, label);


const sum = (rows, f) => rows.reduce((n, r) => n + (f(r) || 0), 0);
const byLabel = (app, label) => app.stats.find((s) => s.label === label)?.value;
function svg(tag, attrs, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}
// Donut chart. parts = [[value, css colour], ...]
function ring(parts, label) {
  const total = sum(parts, (p) => p[0]) || 1;
  let offset = 25;
  const arcs = parts.filter((p) => p[0]).map(([value, color]) => {
    const share = (100 * value) / total;
    const arc = svg("circle", { cx: 21, cy: 21, r: 15.915, fill: "none", stroke: color, "stroke-width": 4.5, "stroke-dasharray": `${share} ${100 - share}`, "stroke-dashoffset": offset });
    offset -= share;
    return arc;
  });
  return svg("svg", { viewBox: "0 0 42 42", class: "ring", role: "img", "aria-label": label },
    svg("circle", { cx: 21, cy: 21, r: 15.915, fill: "none", stroke: "var(--line)", "stroke-width": 4.5 }), ...arcs,
    svg("text", { x: 21, y: 24, "text-anchor": "middle" }, label));
}
function spark(series) {
  const max = Math.max(1, ...series.flatMap((s) => s.values));
  return svg("svg", { viewBox: "0 0 100 30", preserveAspectRatio: "none", class: "spark", role: "img", "aria-label": "Recent speed" },
    ...series.map((s) => svg("polyline", { fill: "none", stroke: s.color, "stroke-width": 1.5, "vector-effect": "non-scaling-stroke",
      points: s.values.map((v, i) => `${s.values.length > 1 ? (100 * i) / (s.values.length - 1) : 0},${29 - (27 * v) / max}`).join(" ") })));
}
const big = (value, label, tone = "") => el("div", {}, el("div", { class: "big " + tone }, value), el("small", {}, label));
const card = (title, ...children) => el("div", { class: "card" }, el("h3", {}, title), ...children);
const lines = (rows, none) => rows.length ? el("ul", { class: "lines" }, rows.map(([a, b, tone]) => el("li", {}, el("span", { class: tone || "", title: a }, a), el("span", {}, b)))) : empty(none);
function tabs(target, items, active, pick) {
  $(target).replaceChildren(...items.map(([id, label]) => button(label, () => pick(id), { role: "tab", "aria-selected": String(id === active) })));
}
const option = (value, label) => el("option", { value }, label);

// ---------- dashboard and shared status
let overview = [];
let activityData = { motion: [], upcoming: [] };
let healthData = { apps: [] };
const speeds = { down: [], up: [] };

function renderDashboard() {
  const apps = overview;
  $("#welcome").hidden = config.apps.length > 0;
  $("#board").hidden = !config.apps.length;
  $("#side-apps").replaceChildren(...apps.map((a) => el("a", { href: a.url, target: "_blank", rel: "noopener noreferrer", title: `Open ${a.name}` },
    el("span", { class: "dot " + (a.online ? "on" : "off") }), a.name)));
  const offline = apps.filter((a) => !a.online);
  $("#headline").textContent = !apps.length ? "" : offline.length ? `${offline.map((a) => a.name).join(", ")} offline` : "Everything is online";

  $("#d-apps").replaceChildren(ring([[apps.length - offline.length, "var(--ok)"], [offline.length, "var(--bad)"]], `${apps.length - offline.length}/${apps.length}`),
    lines(offline.slice(0, 2).map((a) => [a.name, "offline", "bad"]), `${apps.length} connected`));

  const media = apps.filter((a) => MEDIA.includes(a.type) && a.online);
  const missing = sum(media, (a) => byLabel(a, "missing"));
  const have = sum(media, (a) => byLabel(a, a.type === "radarr" ? "downloaded" : { sonarr: "episodes", lidarr: "tracks", readarr: "books" }[a.type]));
  $("#d-library").replaceChildren(...(media.length ? [ring([[have, "var(--accent)"], [missing, "var(--warn)"]], have + missing ? `${Math.round((100 * have) / (have + missing))}%` : "0%"),
    lines(media.slice(0, 3).map((a) => [a.name, `${num(a.stats[0]?.value)} ${a.stats[0]?.label}, ${num(byLabel(a, "missing"))} missing`]))] : [empty("No library apps connected.")]));

  const clients = apps.filter((a) => TORRENT.includes(a.type) && a.online);
  $("#d-downloads").replaceChildren(...(clients.length ? [
    el("div", { class: "pair" }, big(rate(sum(clients, (a) => byLabel(a, "down"))), "down"), big(rate(sum(clients, (a) => byLabel(a, "up"))), "up")),
    spark([{ values: speeds.down, color: "var(--accent)" }, { values: speeds.up, color: "var(--ok)" }]),
    lines([["Downloading", num(sum(clients, (a) => byLabel(a, "downloading")))], ["Seeding", num(sum(clients, (a) => byLabel(a, "seeding")))]])] : [empty("No download clients connected.")]));

  const ix = apps.filter((a) => a.type === "prowlarr" && a.online);
  const enabledCount = sum(ix, (a) => byLabel(a, "enabled")), failing = sum(ix, (a) => byLabel(a, "failing"));
  $("#d-indexing").replaceChildren(...(ix.length ? [ring([[Math.max(enabledCount - failing, 0), "var(--ok)"], [failing, "var(--bad)"]], `${Math.max(enabledCount - failing, 0)}/${enabledCount}`),
    lines([["Queries", num(sum(ix, (a) => byLabel(a, "queries")))], ["Grabs", num(sum(ix, (a) => byLabel(a, "grabs")))]])] : [empty("Prowlarr is not connected.")]));

  const moving = activityData.motion;
  $("#d-motion").replaceChildren(moving.length ? el("ul", { class: "motion" }, moving.slice(0, 5).map((m) => el("li", {},
    el("span", { class: "name", title: `${m.source}: ${m.title}` }, m.title), el("span", { class: "pct" }, m.indeterminate ? "" : `${m.progress}%`),
    el("div", { class: "track" + (m.indeterminate ? " indeterminate" : "") }, el("i", { width: `${m.progress}%` }))))) : empty("Nothing is downloading or processing."));
  $("#d-upcoming").replaceChildren(lines(activityData.upcoming.slice(0, 7).map((u) => [u.title, new Date(u.date).toLocaleDateString(undefined, { month: "short", day: "numeric" })]), "Nothing scheduled."));

  const previews = apps.find((a) => a.type === "previews" && a.online), kometa = apps.find((a) => a.type === "kometa" && a.online);
  const metaRows = [];
  if (previews) metaRows.push(el("div", { class: "pair" }, big(num(byLabel(previews, "running")), "preview jobs running"), big(num(byLabel(previews, "failed")), "failed", byLabel(previews, "failed") ? "bad" : "")),
    el("div", { class: "stack" }, [["completed", "var(--ok)"], ["running", "var(--accent)"], ["failed", "var(--bad)"]].map(([k, c]) => {
      const total = sum(["completed", "running", "pending", "failed"], (x) => byLabel(previews, x)) || 1;
      const part = el("i", { width: `${(100 * (byLabel(previews, k) || 0)) / total}%` });
      part.style.background = c;
      return part;
    })));
  if (kometa) metaRows.push(lines([[kometa.name, byLabel(kometa, "state") || "unknown"]]));
  $("#d-meta").replaceChildren(...(metaRows.length ? metaRows : [empty("No meta tools connected.")]));
  renderHealthBox();
}

function renderHealthBox() {
  const issues = healthData.apps.flatMap((a) => a.issues.map((i) => ({ ...i, app: a.name })));
  const errors = issues.filter((i) => i.level === "error").length;
  $("#health-count").textContent = issues.length;
  $("#health-count").hidden = !issues.length;
  $("#d-health").replaceChildren(el("div", { class: "pair" }, big(errors, "errors", errors ? "bad" : "ok"), big(issues.length - errors, "warnings", issues.length - errors ? "warn" : "ok")),
    lines(issues.slice(0, 4).map((i) => [i.message, i.app, i.level]), "No problems reported."));
}

let refreshing = false;
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const [o, a] = await Promise.all([api("overview"), api("activity")]);
    overview = o.apps;
    activityData = a;
    const clients = overview.filter((x) => TORRENT.includes(x.type));
    for (const key of ["down", "up"]) { speeds[key].push(sum(clients, (c) => byLabel(c, key))); if (speeds[key].length > 40) speeds[key].shift(); }
    renderDashboard();
    $("#updated").textContent = "Updated " + new Date().toLocaleTimeString();
  } catch (e) {
    $("#updated").textContent = "Update failed: " + e.message;
  } finally {
    refreshing = false;
  }
}

// ---------- media management
const media = { app: null, mode: "library", q: "", show: "all", page: 1, data: null, selected: new Set(), seq: 0 };

function renderMediaTabs() {
  const apps = connected(...MEDIA_TABS);
  if (!apps.some((a) => a.id === media.app)) media.app = apps[0]?.id || null;
  tabs("#media-tabs", apps.map((a) => [a.id, a.name]), media.app, (id) => { Object.assign(media, { app: id, mode: "library", q: "", show: "all", page: 1 }); renderMedia(); });
}

function renderMedia() {
  renderMediaTabs();
  media.seq++;
  media.selected.clear();
  const body = $("#media-body");
  const app = config.apps.find((a) => a.id === media.app);
  if (!app) return body.replaceChildren(empty("Connect Sonarr, Radarr or another media manager in Settings."));
  if (app.type === "bazarr" || app.type === "whisparr") {
    const info = overview.find((a) => a.id === app.id);
    return body.replaceChildren(el("div", { class: "cards" }, (info?.stats || []).map((s) => card(s.label, el("div", { class: "big " + s.tone }, figure(s))))),
      el("div", { class: "bar" }, (info?.actions || []).map((x) => button(x.label, (b) => run(b, () => api(`apps/${app.id}/actions/${x.id}`, {})))),
        el("a", { class: "button", href: info?.url || app.url, target: "_blank", rel: "noopener noreferrer" }, `Open ${app.name}`)));
  }
  const modes = el("div", { class: "bar" },
    button("Library", () => { media.mode = "library"; renderMedia(); }, { class: media.mode === "library" ? "primary" : "" }),
    button("Add new", () => { media.mode = "add"; renderMedia(); }, { class: media.mode === "add" ? "primary" : "" }));
  body.replaceChildren(modes, el("div", { id: "media-panel" }));
  if (media.mode === "add") renderAdd(app); else renderLibrary(app);
}

function renderLibrary(app) {
  const q = el("input", { type: "search", placeholder: `Filter ${app.name}`, value: media.q });
  const show = el("select", { "aria-label": "Show" }, [["all", "Everything"], ["monitored", "Monitored"], ["unmonitored", "Not monitored"], ["missing", "Missing files"]].map(([v, l]) => option(v, l)));
  show.value = media.show;
  let wait;
  q.addEventListener("input", () => { clearTimeout(wait); wait = setTimeout(() => { media.q = q.value; media.page = 1; loadLibrary(app); }, 300); });
  show.addEventListener("change", () => { media.show = show.value; media.page = 1; loadLibrary(app); });
  $("#media-panel").replaceChildren(el("div", { class: "bar" }, q, show, button("Edit selected", () => editItems(app, [...media.selected]), { id: "bulk-edit", disabled: true })),
    el("div", { class: "table", id: "library-table" }, empty("Loading")), el("div", { class: "pager", id: "library-pager" }));
  loadLibrary(app);
}

async function loadLibrary(app) {
  const seq = ++media.seq;
  const data = await run(null, () => api(`apps/${app.id}/library?q=${encodeURIComponent(media.q)}&show=${media.show}&page=${media.page}`));
  if (seq !== media.seq) return;
  if (!data) return $("#library-table").replaceChildren(empty("Could not load this library."));
  media.data = data;
  media.selected.clear();
  $("#bulk-edit").disabled = true;
  const profile = (id) => data.profiles.find((p) => p.id === id)?.name || "–";
  const pick = (id, on) => { on ? media.selected.add(id) : media.selected.delete(id); $("#bulk-edit").disabled = !media.selected.size; };
  table("#library-table", ["", "Title", "Quality", "Monitored", "Files", "Size", ""], data.items.map((i) => {
    const box = el("input", { type: "checkbox", "aria-label": `Select ${i.title}` });
    box.addEventListener("change", () => pick(i.id, box.checked));
    return [box,
      el("div", { class: "disk" }, i.poster ? el("img", { class: "thumb", src: i.poster, alt: "", loading: "lazy" }) : el("span", { class: "thumb" }), i.year ? `${i.title} (${i.year})` : i.title),
      profile(i.profile), el("span", { class: i.monitored ? "ok" : "muted" }, i.monitored ? "Yes" : "No"),
      el("div", {}, `${i.have}/${i.total}`, track(i.total ? (100 * i.have) / i.total : 0)), bytes(i.size),
      el("div", { class: "acts" }, button("Edit", () => editItems(app, [i.id], i)),
        button("Search", (b) => run(b, () => api(`apps/${app.id}/library/${i.id}/search`, {}))),
        button("Refresh", (b) => run(b, () => api(`apps/${app.id}/library/${i.id}/refresh`, {}))))];
  }), "Nothing matches.");
  $("#library-pager").replaceChildren(el("span", { class: "muted" }, `${data.total} items, page ${data.page} of ${data.pages}`),
    button("Previous", () => { media.page--; loadLibrary(app); }, { disabled: data.page <= 1 }),
    button("Next", () => { media.page++; loadLibrary(app); }, { disabled: data.page >= data.pages }));
}

let sheetSave = null;
function openSheet(title, fields, save) {
  $("#sheet-title").textContent = title;
  $("#sheet-fields").replaceChildren(...fields);
  sheetSave = save;
  $("#sheet").showModal();
}
$("#sheet-cancel").addEventListener("click", () => $("#sheet").close());
$("#sheet-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (await run(e.submitter, sheetSave)) $("#sheet").close();
});

function editItems(app, ids, item) {
  // With one item the current values are preselected; in bulk, "No change" is the default.
  const select = (name, label, choices, current) => {
    const s = el("select", { name }, item ? null : option("", "No change"), choices.map(([v, l]) => option(v, l)));
    s.value = current ?? "";
    return el("label", {}, label, s);
  };
  const yesNo = [["true", "Yes"], ["false", "No"]];
  const named = (rows) => rows.map((p) => [p.id, p.name]);
  const fields = [select("monitored", "Monitored", yesNo, item && String(item.monitored)), select("profile", "Quality profile", named(media.data.profiles), item?.profile)];
  if (app.type === "sonarr") fields.push(select("series_type", "Series type", [["standard", "Standard"], ["daily", "Daily"], ["anime", "Anime"]], item?.series_type), select("season_folder", "Season folders", yesNo, item && String(item.season_folder)));
  if (app.type === "radarr") fields.push(select("availability", "Minimum availability", [["announced", "Announced"], ["inCinemas", "In cinemas"], ["released", "Released"]], item?.availability));
  if (media.data.metadata.length) fields.push(select("metadata", "Metadata profile", named(media.data.metadata), item?.metadata));
  openSheet(item ? item.title : `Edit ${ids.length} items`, fields, async () => {
    const body = { ids };
    $("#sheet-fields").querySelectorAll("select").forEach((s) => {
      if (s.value === "") return;
      body[s.name] = ["monitored", "season_folder"].includes(s.name) ? s.value === "true" : ["profile", "metadata"].includes(s.name) ? Number(s.value) : s.value;
    });
    const done = await api(`apps/${app.id}/library`, body, "PUT");
    loadLibrary(app);
    return done;
  });
}

function renderAdd(app) {
  const seq = media.seq;
  const q = el("input", { type: "search", placeholder: "Title, artist or author", minlength: 2, required: true });
  const profile = el("select"), folder = el("select"), metadata = el("select");
  const metadataLabel = el("label", { hidden: true }, "Metadata ", metadata);
  const monitored = el("input", { type: "checkbox", checked: config.options.add_monitored });
  const searchNow = el("input", { type: "checkbox", checked: config.options.add_search });
  const results = el("div", { class: "results" });
  let ready = false;
  const form = el("form", { class: "bar" }, q, el("button", { class: "primary" }, "Search"));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    results.replaceChildren(empty("Searching"));
    const data = await run(e.submitter, () => api(`apps/${app.id}/lookup?q=${encodeURIComponent(q.value)}`));
    if (seq !== media.seq) return;
    results.replaceChildren(...(data?.results.length ? data.results.map((r) => {
      const add = button(r.added ? "In library" : "Add", async (b) => {
        if (!ready || !profile.value || !folder.value) return toast("Quality and folder have not loaded", true);
        const done = await run(b, () => api(`apps/${app.id}/add`, { token: r.token, profile: Number(profile.value), folder: folder.value,
          metadata: metadata.value ? Number(metadata.value) : null, monitored: monitored.checked, search: searchNow.checked }));
        if (done) { b.textContent = "In library"; b.disabled = true; b.classList.remove("primary"); }
      }, { class: r.added ? "" : "primary", disabled: r.added });
      return el("div", { class: "result" }, r.poster ? el("img", { src: r.poster, alt: "", loading: "lazy" }) : el("span", { class: "noimg" }),
        el("div", {}, el("b", {}, r.year ? `${r.title} (${r.year})` : r.title), el("p", {}, r.overview), add));
    }) : [empty("No matches. Try a different title.")]));
  });
  $("#media-panel").replaceChildren(form, el("div", { class: "bar options" }, el("label", {}, "Quality ", profile), metadataLabel, el("label", {}, "Folder ", folder),
    el("label", { class: "check" }, monitored, "Monitor"), el("label", { class: "check" }, searchNow, "Search right away")), results);
  run(null, () => api(`apps/${app.id}/options`)).then((data) => {
    if (!data || seq !== media.seq) return;
    profile.replaceChildren(...data.profiles.map((p) => option(p.id, p.name)));
    metadata.replaceChildren(...data.metadata.map((p) => option(p.id, p.name)));
    metadataLabel.hidden = !data.metadata.length;
    folder.replaceChildren(...data.folders.map((f) => option(f.path, `${f.path} (${bytes(f.free)} free)`)));
    ready = true;
  });
}

// ---------- indexing
let releases = [];
let indexerSeq = 0;
async function loadIndexing() {
  const apps = connected("prowlarr");
  $("#indexing-none").hidden = apps.length > 0;
  $("#indexing-body").hidden = !apps.length;
  const select = $("#indexer-app");
  const current = select.value;
  select.replaceChildren(...apps.map((a) => option(a.id, a.name)));
  if (apps.some((a) => a.id === current)) select.value = current;
  select.hidden = apps.length < 2;
  if (!apps.length) return;
  const seq = ++indexerSeq;
  const data = await run(null, () => api(`apps/${select.value}/indexers`));
  if (seq !== indexerSeq) return;
  const rows = data?.indexers || [];
  const on = rows.filter((r) => r.enabled), bad = on.filter((r) => r.failing);
  $("#indexer-summary").replaceChildren(card("Healthy indexers", ring([[on.length - bad.length, "var(--ok)"], [bad.length, "var(--bad)"], [rows.length - on.length, "var(--muted)"]], `${on.length - bad.length}/${on.length}`)),
    card("Failing", el("div", { class: "big " + (bad.length ? "bad" : "ok") }, bad.length), lines(bad.slice(0, 3).map((r) => [r.name, ""]), "None")),
    card("Queries", el("div", { class: "big" }, num(sum(rows, (r) => r.queries))), el("span", { class: "muted" }, `${num(sum(rows, (r) => r.failures))} failed`)),
    card("Grabs", el("div", { class: "big" }, num(sum(rows, (r) => r.grabs)))));
  table("#indexer-health", ["Indexer", "State", "Type", "Queries", "Grabs", "Response"], rows.map((r) => [r.name,
    el("span", { class: r.failing ? "bad" : r.enabled ? "ok" : "muted" }, r.failing ? "Failing" : r.enabled ? "Healthy" : "Off"),
    r.protocol, num(r.queries), num(r.grabs), r.response ? `${r.response} ms` : "–"]), data ? "Prowlarr has no indexers." : "Could not load indexers.");
  const chosen = $("#f-indexer").value;
  $("#f-indexer").replaceChildren(option("", "All"), ...on.map((r) => option(r.id, r.name)));
  if (on.some((r) => String(r.id) === chosen)) $("#f-indexer").value = chosen;
}
$("#indexer-app").addEventListener("change", () => { releases = []; $("#release-results").replaceChildren(); loadIndexing(); });
for (const [id, action] of [["#test-indexers", "test-indexers"], ["#sync-apps", "sync-apps"]]) {
  $(id).addEventListener("click", async (e) => { await run(e.currentTarget, () => api(`apps/${$("#indexer-app").value}/actions/${action}`, {})); loadIndexing(); });
}

function renderReleases() {
  const protocol = $("#f-protocol").value, seeders = Number($("#f-seeders").value), max = Number($("#f-size").value) * 1024 ** 3, text = $("#f-text").value.toLowerCase();
  const rows = releases.filter((r) => (!protocol || r.protocol === protocol) && (r.protocol === "usenet" || (r.seeders || 0) >= seeders)
    && (!max || r.size <= max) && (!text || r.title.toLowerCase().includes(text)));
  const targets = connected(...MEDIA);
  const prowlarr = $("#indexer-app").value;
  table("#release-results", ["Release", "Category", "Indexer", "Size", "Seeders", "Age", "Send to", ""], rows.map((r) => {
    const select = el("select", { "aria-label": "Send to" }, targets.map((a) => option(a.id, a.name)), option("", "Download client only"));
    select.value = r.target ?? (config.options.route_releases ? targets.find((a) => a.type === r.kind)?.id || "" : "");
    select.addEventListener("change", () => { r.target = select.value; });
    return [r.title, r.category, r.indexer, bytes(r.size), r.protocol === "usenet" ? "usenet" : num(r.seeders), `${r.age ?? "–"} d`, select,
      button(r.sent ? "Sent" : "Add", async (b) => {
        if (await run(b, () => api(`apps/${prowlarr}/grab`, { token: r.token, target: select.value }))) { r.sent = true; b.textContent = "Sent"; b.disabled = true; }
      }, { class: "primary", disabled: r.sent })];
  }), releases.length ? "No releases match these filters." : "No releases found.");
}
["#f-protocol", "#f-seeders", "#f-size", "#f-text"].forEach((s) => $(s).addEventListener("input", () => { if (releases.length) renderReleases(); }));
$("#release-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const params = new URLSearchParams({ q: $("#release-q").value });
  if ($("#f-category").value) params.append("category", $("#f-category").value);
  if ($("#f-indexer").value) params.append("indexer", $("#f-indexer").value);
  releases = [];
  $("#release-results").replaceChildren(empty("Searching indexers. This can take a minute."));
  const data = await run(e.submitter, () => api(`apps/${$("#indexer-app").value}/releases?${params}`));
  releases = data?.results || [];
  renderReleases();
});

// ---------- downloads
const dl = { clients: [], app: null, busy: false, history: { down: [], up: [] }, shown: null };
async function loadDownloads() {
  if (dl.busy) return;
  dl.busy = true;
  const data = await run(null, () => api("downloads"));
  dl.busy = false;
  if (!data) return;
  dl.clients = data.clients;
  $("#downloads-none").hidden = dl.clients.length > 0;
  $("#downloads-body").hidden = !dl.clients.length;
  const all = dl.clients.flatMap((c) => c.torrents);
  for (const key of ["down", "up"]) { dl.history[key].push(sum(all, (t) => t[key])); if (dl.history[key].length > 60) dl.history[key].shift(); }
  const count = (s) => all.filter((t) => t.state === s).length;
  const problems = all.filter((t) => ["error", "stalled"].includes(t.state)).length;
  $("#download-summary").replaceChildren(
    card("Clients online", ring([[dl.clients.filter((c) => c.online).length, "var(--ok)"], [dl.clients.filter((c) => !c.online).length, "var(--bad)"]], `${dl.clients.filter((c) => c.online).length}/${dl.clients.length}`)),
    card("Speed", el("div", { class: "pair" }, big(rate(dl.history.down.at(-1)), "down"), big(rate(dl.history.up.at(-1)), "up")), spark([{ values: dl.history.down, color: "var(--accent)" }, { values: dl.history.up, color: "var(--ok)" }])),
    card("Torrents", ring([[count("downloading"), "var(--accent)"], [count("seeding"), "var(--ok)"], [problems, "var(--warn)"], [all.length - count("downloading") - count("seeding") - problems, "var(--muted)"]], String(all.length))),
    card("Activity", lines([["Downloading", count("downloading")], ["Seeding", count("seeding")], ["Stalled or error", problems, problems ? "warn" : ""], ["Paused or stopped", count("paused") + count("stopped")]])));
  renderClient();
}

const VERB = { start: "Start", pause: "Pause", stop: "Stop" };
function control(client, action, hash) {
  return async (b) => {
    if (action === "stop" && config.options.confirm_stop && b.textContent !== "Confirm stop") { b.textContent = "Confirm stop"; return; }
    await run(b, () => api(`apps/${client.id}/torrents/control`, { hash, action }));
    setTimeout(loadDownloads, 700);
  };
}
function renderClient() {
  if (!dl.clients.some((c) => c.id === dl.app)) dl.app = dl.clients[0]?.id || null;
  tabs("#client-tabs", dl.clients.map((c) => [c.id, c.online ? c.name : `${c.name} (offline)`]), dl.app, (id) => { dl.app = id; dl.shown = null; renderClient(); });
  const c = dl.clients.find((x) => x.id === dl.app);
  if (!c) return;
  $("#limit-form").hidden = $("#torrent-form").hidden = !c.online;
  if (!c.online) return $("#torrent-list").replaceChildren(el("p", { class: "bad" }, c.error));
  $("#client-controls").replaceChildren(...c.controls.map((a) => button(`${VERB[a]} all`, control(c, a, null))));
  // Do not overwrite limits while the person is typing in them.
  if (c.limits && (dl.shown !== c.id || !$("#limit-form").contains(document.activeElement))) {
    $("#limit-down").value = c.limits.down;
    $("#limit-up").value = c.limits.up;
    dl.shown = c.id;
  }
  table("#torrent-list", ["Name", "Status", "Progress", "Down", "Up", "Ratio", "Size", ""], c.torrents.map((t) => [
    t.name, el("span", { class: t.state === "error" ? "bad" : t.state === "stalled" ? "warn" : "" }, t.state),
    el("div", {}, `${t.progress}%`, track(t.progress)), rate(t.down), rate(t.up), t.ratio, bytes(t.size),
    el("div", { class: "acts" }, c.controls.map((a) => button(VERB[a], control(c, a, t.hash))),
      c.per_torrent_limits ? button(t.down_limit || t.up_limit ? "Limited" : "Limit", () => openSheet(`Speed limit: ${t.name}`,
        [["down", "Download KiB/s", t.down_limit], ["up", "Upload KiB/s", t.up_limit]].map(([name, label, value]) => el("label", {}, label, el("input", { name, type: "number", min: 0, value }))),
        async () => {
          const f = $("#sheet-fields");
          const done = await api(`apps/${c.id}/torrents/limit`, { hash: t.hash, down: Number(f.querySelector("[name=down]").value), up: Number(f.querySelector("[name=up]").value) });
          setTimeout(loadDownloads, 700);
          return done;
        })) : null)]), "No torrents in this client.");
}
$("#limit-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await run(e.submitter, () => api(`apps/${dl.app}/torrents/limit`, { down: Number($("#limit-down").value), up: Number($("#limit-up").value) }));
  loadDownloads();
});
$("#torrent-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (await run(e.submitter, () => api(`apps/${dl.app}/torrents/add`, { url: $("#torrent-url").value }))) { $("#torrent-url").value = ""; setTimeout(loadDownloads, 1000); }
});

// ---------- meta management
const meta = { app: null, seq: 0 };
function renderMeta() {
  const apps = connected("previews", "kometa");
  if (!apps.some((a) => a.id === meta.app)) meta.app = apps[0]?.id || null;
  tabs("#meta-tabs", apps.map((a) => [a.id, a.name]), meta.app, (id) => { meta.app = id; $("#meta-body").replaceChildren(); renderMeta(); });
  const app = apps.find((a) => a.id === meta.app);
  if (!app) return $("#meta-body").replaceChildren(empty("Connect the Preview Generator or Kometa Quickstart in Settings."));
  loadMeta(app);
}
async function loadMeta(app) {
  const seq = ++meta.seq;
  if (!$("#meta-body").children.length) $("#meta-body").replaceChildren(empty("Loading"));
  let data;
  try { data = await api(`apps/${app.id}/meta`); }
  catch (e) { if (seq === meta.seq) $("#meta-body").replaceChildren(el("p", { class: "bad" }, e.message)); return; }
  if (seq !== meta.seq || meta.app !== app.id) return;
  // Leave the page alone while someone is using a field on it.
  if ($("#meta-body").contains(document.activeElement) && ["INPUT", "SELECT"].includes(document.activeElement.tagName)) return;
  (app.type === "kometa" ? drawKometa : drawPreviews)(app, data);
}
const act = (app, body) => async (b) => { await run(b, () => api(`apps/${app.id}/meta`, body)); setTimeout(() => loadMeta(app), 800); };

function drawKometa(app, d) {
  const running = ["running", "scheduled_waiting", "queued"].includes(d.status);
  const modes = [["all", "Everything"], ["collections", "Collections"], ["overlays", "Overlays"], ["metadata", "Metadata"], ["operations", "Operations"], ["playlists", "Playlists"]];
  $("#meta-body").replaceChildren(
    el("div", { class: "cards" }, card("Status", el("div", { class: "big " + (running ? "ok" : "") }, d.status.replaceAll("_", " "))),
      card("Running for", el("div", { class: "big" }, d.elapsed ? `${Math.floor(d.elapsed / 60)}m` : "–")),
      card("CPU", el("div", { class: "big" }, d.cpu === undefined || d.cpu === null ? "–" : `${Math.round(d.cpu)}%`)),
      card("Memory", el("div", { class: "big" }, d.memory_mb ? bytes(d.memory_mb * 1024 * 1024) : "–"))),
    el("h2", {}, "Run Kometa"),
    el("div", { class: "bar" }, modes.map(([id, label]) => button(label, act(app, { action: "run", target: id }), { class: id === "all" ? "primary" : "", disabled: running })),
      button("Stop run", act(app, { action: "stop" }), { class: "danger", disabled: !running }),
      el("a", { class: "button", href: app.public_url || app.url, target: "_blank", rel: "noopener noreferrer" }, "Open Quickstart")),
    el("h2", {}, "Latest log"), d.log ? el("pre", {}, d.log) : empty("No log yet."));
}

function drawPreviews(app, d) {
  const forced = $("#force")?.checked ?? config.options.force_previews;
  const force = el("input", { type: "checkbox", id: "force", checked: forced });
  const search = el("input", { type: "search", placeholder: "Search your Plex library", minlength: 2, required: true });
  const path = el("input", { placeholder: "Or a path such as /media/movies/Film", required: true });
  const found = el("div", { class: "table" });
  const process = (b, paths) => run(b, () => api(`apps/${app.id}/process`, { paths, force: force.checked }));
  const searchForm = el("form", { class: "bar" }, search, el("button", { class: "primary" }, "Search"));
  searchForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const data = await run(e.submitter, () => api(`apps/${app.id}/media?q=${encodeURIComponent(search.value)}`));
    table(found, ["Title", "Type", "Path", ""], (data?.results || []).map((r) => [r.year ? `${r.title} (${r.year})` : r.title, r.kind, r.paths.join(", "),
      button("Create previews", (b) => process(b, r.paths), { disabled: !r.paths.length })]), "No matches.");
  });
  const pathForm = el("form", { class: "bar" }, path, el("button", {}, "Process path"));
  pathForm.addEventListener("submit", (e) => { e.preventDefault(); process(e.submitter, [path.value.trim()]); });
  // Keep what was typed or found across automatic refreshes.
  const old = $("#preview-tools");
  const tools = old?.dataset.app === app.id ? old : el("div", { id: "preview-tools", "data-app": app.id }, el("h2", {}, "Process a title or folder"), searchForm, pathForm, el("label", { class: "check" }, force, "Regenerate existing previews"), found);
  const stat = (label, key, tone) => card(label, el("div", { class: "big " + (d.stats[key] ? tone || "" : "") }, num(d.stats[key])));
  const jobs = el("div", { class: "table" });
  table(jobs, ["Job", "Status", "Progress", ""], d.jobs.map((j) => [j.name, j.status, el("div", {}, `${Math.round(j.percent)}%`, track(j.percent)),
    ["running", "pending"].includes(j.status) ? button("Cancel", act(app, { action: "cancel", target: j.id })) : null]), "No jobs yet.");
  $("#meta-body").replaceChildren(
    el("div", { class: "cards" }, stat("Running", "running", "ok"), stat("Pending", "pending"), stat("Completed", "completed"), stat("Failed", "failed", "bad")),
    el("div", { class: "bar" }, button(d.paused ? "Resume processing" : "Pause processing", act(app, { action: d.paused ? "resume" : "pause" })), button("Clear completed jobs", act(app, { action: "clear" }))),
    el("h2", {}, "Start a library"), d.libraries.length ? el("div", { class: "bar" }, d.libraries.map((l) => button(l.server_name ? `${l.name} (${l.server_name})` : l.name, act(app, { action: "scan", target: l.id, server: l.server_id || "" })))) : empty("No libraries reported."),
    el("h2", {}, "Schedules"), d.schedules.length ? el("div", { class: "bar" }, d.schedules.map((s) => button(`Run ${s.name}`, act(app, { action: "schedule", target: s.id })))) : empty("No schedules set up in the Preview Generator."),
    tools, el("h2", {}, "Recent jobs"), jobs);
}

// ---------- health
async function loadHealth() {
  const data = await run(null, () => api("health"));
  if (!data) return;
  healthData = data;
  renderHealthBox();
  const apps = data.apps;
  const level = (a) => !a.online || a.issues.some((i) => i.level === "error") ? "error" : a.issues.length ? "warning" : "ok";
  const n = (l) => apps.filter((a) => level(a) === l).length;
  const latencies = apps.filter((a) => a.latency !== null);
  $("#health-summary").replaceChildren(...(apps.length ? [
    card("Overall", ring([[n("ok"), "var(--ok)"], [n("warning"), "var(--warn)"], [n("error"), "var(--bad)"]], `${n("ok")}/${apps.length}`)),
    card("Healthy", el("div", { class: "big ok" }, n("ok"))), card("Warnings", el("div", { class: "big " + (n("warning") ? "warn" : "") }, n("warning"))),
    card("Errors", el("div", { class: "big " + (n("error") ? "bad" : "") }, n("error"))),
    card("Average response", el("div", { class: "big" }, latencies.length ? `${Math.round(sum(latencies, (a) => a.latency) / latencies.length)} ms` : "–"))] : []));
  $("#health").replaceChildren(...(apps.length ? apps.map((a) => {
    const max = Math.max(1, ...a.history.map((h) => h.latency || 0));
    return el("div", { class: "card" },
      el("h3", {}, el("span", {}, el("span", { class: "dot " + (a.online ? "on" : "off") }), " ", a.name), el("span", { class: level(a) }, !a.online ? "Offline" : a.issues.length ? `${a.issues.length} issue(s)` : "Healthy")),
      el("div", { class: "beats", title: "Recent checks. Taller means slower." }, a.history.map((h) => { const b = el("i", { class: h.online ? "" : "down" }); if (h.online) b.style.height = `${Math.max(15, (100 * h.latency) / max)}%`; return b; })),
      el("small", { class: "muted" }, a.online ? `Responds in ${a.latency} ms` : "No response"),
      a.disks.map((disk) => {
        const used = disk.total ? Math.round((100 * (disk.total - disk.free)) / disk.total) : 0;
        return el("div", { class: "disk" }, ring([[used, used >= config.options.disk_warn ? "var(--bad)" : "var(--accent)"], [100 - used, "transparent"]], `${used}%`), el("span", {}, disk.path, el("br"), el("span", { class: "muted" }, `${bytes(disk.free)} free`)));
      }),
      a.issues.map((i) => el("div", { class: i.level }, i.message, i.wiki && /^https?:/.test(i.wiki) ? [" ", el("a", { href: i.wiki, target: "_blank", rel: "noopener noreferrer" }, "Read the docs")] : null)));
  }) : [empty("Connect an app to see its health.")]));
}
$("#recheck").addEventListener("click", async (e) => {
  const b = e.currentTarget;
  b.disabled = true;
  await run(null, () => api("recheck", {}));
  await new Promise((r) => setTimeout(r, 2000));
  await loadHealth();
  b.disabled = false;
});

// ---------- settings
const GROUP_OPTIONS = {
  media: [["upcoming_days", "Days shown in Coming up", "number"], ["page_size", "Library items per page", "number"], ["add_monitored", "Monitor new items", "check"], ["add_search", "Search when adding", "check"]],
  indexing: [["result_limit", "Most search results", "number"], ["min_seeders", "Hide torrents with fewer seeders than", "number"], ["route_releases", "Preselect the matching app for releases", "check"]],
  downloads: [["download_refresh", "Refresh downloads every (seconds)", "number"], ["confirm_stop", "Ask before stopping", "check"]],
  meta: [["force_previews", "Regenerate existing previews by default", "check"]],
  general: [["refresh", "Refresh dashboard every (seconds)", "number"], ["disk_warn", "Warn when a disk is this % full", "number"]],
};
function optionsForm(group) {
  if (!GROUP_OPTIONS[group]) return null;
  const inputs = GROUP_OPTIONS[group].map(([key, label, type]) => type === "check"
    ? el("label", { class: "check" }, el("input", { type: "checkbox", name: key, checked: config.options[key] }), label)
    : el("label", {}, label, el("input", { type: "number", name: key, value: config.options[key], required: true })));
  const form = el("form", { class: "settings-row" }, inputs, el("button", {}, "Save"));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = {};
    form.querySelectorAll("input").forEach((i) => { body[i.name] = i.type === "checkbox" ? i.checked : Number(i.value); });
    const done = await run(e.submitter, () => api("options", body, "PUT"));
    if (done) { config.options = done.options; schedule(); }
  });
  return form;
}

let editing = null;
function renderSettings() {
  const groups = config.groups.map((g) => {
    const types = Object.entries(config.types).filter(([, t]) => t.group === g.id);
    const mine = config.apps.filter((a) => config.types[a.type].group === g.id);
    return el("div", { class: "group" }, el("h2", {}, g.name),
      mine.length ? el("ul", { class: "apps-list" }, mine.map((a) => el("li", {}, el("b", {}, a.name), el("span", { class: "muted" }, a.url, a.enabled ? "" : " (turned off)"), button("Edit", () => openEditor(a.type, a), { "aria-label": `Edit ${a.name}` })))) : empty("None added yet."),
      el("div", { class: "catalog" }, types.map(([key, t]) => button([`Add ${t.name}`], () => openEditor(key)))),
      optionsForm(g.id));
  });
  const user = el("input", { autocomplete: "username", placeholder: "Leave empty for no login", value: config.auth_user, disabled: config.auth_from_env });
  const password = el("input", { type: "password", autocomplete: "new-password", placeholder: "Unchanged if left empty", disabled: config.auth_from_env });
  const login = el("form", { class: "settings-row" }, el("label", {}, "Login username", user), el("label", {}, "Login password", password), el("button", { disabled: config.auth_from_env }, "Save login"));
  login.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (await run(e.submitter, () => api("preferences", { auth_user: user.value, auth_password: password.value }, "PUT"))) { await run(null, loadConfig); }
  });
  $("#settings").replaceChildren(...groups, el("div", { class: "group" }, el("h2", {}, "General"), optionsForm("general"), login,
    el("p", { class: "hint" }, config.auth_from_env ? "The login is set on the container." : config.auth_enabled ? "Login is on." : "Login is off. Anyone on your network can use this page.")));
}

function openEditor(type, existing) {
  editing = { type, id: existing?.id };
  const spec = config.types[type];
  const value = existing || { name: spec.name, url: "", public_url: "", enabled: true, verify_tls: true };
  const input = (key, label, attrs) => el("label", {}, label, el("input", { name: key, autocomplete: "off", ...attrs }));
  const check = (key, label, on) => el("label", { class: "check" }, el("input", { type: "checkbox", name: key, checked: on }), label);
  $("#editor-title").textContent = existing ? `Edit ${existing.name}` : `Add ${spec.name}`;
  $("#editor-fields").replaceChildren(
    input("name", "Name", { value: value.name, maxlength: 60 }),
    input("url", "Address", { value: value.url, placeholder: spec.example, required: true }),
    ...spec.fields.map((f) => {
      const saved = existing?.saved_secrets.includes(f.key);
      return input(f.key, f.label, {
        type: f.secret ? "password" : "text", autocomplete: f.secret ? "new-password" : "off",
        value: f.secret ? "" : value[f.key] || "", required: f.required && !saved,
        placeholder: saved ? "Saved. Leave empty to keep it" : f.hint,
      });
    }),
    input("public_url", "Address for your browser (optional)", { value: value.public_url, placeholder: "Only if different" }),
    check("enabled", "Show on the dashboard", value.enabled),
    check("verify_tls", "Verify HTTPS certificate", value.verify_tls));
  $("#editor-delete").hidden = !existing;
  $("#editor-delete").textContent = "Remove";
  $("#editor-status").textContent = "";
  $("#editor").showModal();
}

function editorValues() {
  const data = { type: editing.type, id: editing.id };
  $("#editor-fields").querySelectorAll("input").forEach((i) => { data[i.name] = i.type === "checkbox" ? i.checked : i.value; });
  return data;
}

async function loadConfig() {
  config = await api("config");
  $("#version").textContent = "v" + config.version;
  renderSettings();
}

async function afterChange() {
  $("#editor").close();
  releases = [];
  ["#release-results", "#meta-body", "#media-body"].forEach((s) => $(s).replaceChildren());
  await run(null, loadConfig);
  refreshing = false;
  await refresh();
  loadHealth();
}

$("#editor-cancel").addEventListener("click", () => $("#editor").close());
$("#editor-test").addEventListener("click", async (e) => {
  if (!$("#editor-form").reportValidity()) return;
  const b = e.currentTarget;
  b.disabled = true;
  $("#editor-status").className = "hint";
  $("#editor-status").textContent = "Connecting";
  try {
    $("#editor-status").textContent = (await api("apps/test", editorValues())).message;
    $("#editor-status").className = "hint ok";
  } catch (err) {
    $("#editor-status").textContent = err.message;
    $("#editor-status").className = "hint bad";
  }
  b.disabled = false;
});
$("#editor-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const done = await run(e.submitter, () => editing.id
    ? api("apps/" + editing.id, editorValues(), "PUT") : api("apps", editorValues()));
  if (done) afterChange();
});
$("#editor-delete").addEventListener("click", async (e) => {
  const b = e.currentTarget;
  if (b.textContent === "Remove") { b.textContent = "Confirm removal"; return; }
  if (await run(b, () => api("apps/" + editing.id, {}, "DELETE"))) afterChange();
});
// ---------- theme, routing, start
function themeLabel() {
  $("#theme").textContent = document.documentElement.dataset.theme === "dark" ? "Light theme" : "Dark theme";
}
$("#theme").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch { /* private window */ }
  themeLabel();
});

const VIEWS = { dashboard: "Dashboard", media: "Media Management", indexing: "Indexing", downloads: "Downloads", meta: "Meta Management", health: "Health", settings: "Settings" };
const view = () => (VIEWS[location.hash.slice(1)] ? location.hash.slice(1) : "dashboard");
function route() {
  const current = view();
  Object.keys(VIEWS).forEach((v) => { $("#view-" + v).hidden = v !== current; });
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.hash === "#" + current));
  $("#title").textContent = VIEWS[current];
  if (current === "dashboard") renderDashboard();
  if (current === "media") renderMedia();
  if (current === "indexing") loadIndexing();
  if (current === "downloads") loadDownloads();
  if (current === "meta") renderMeta();
  if (current === "health") loadHealth();
  if (current === "settings") renderSettings();
}

let timers = [];
function schedule() {
  timers.forEach(clearInterval);
  const every = (seconds, work) => setInterval(() => { if (!document.hidden) work(); }, seconds * 1000);
  timers = [
    every(config.options.refresh || 10, () => { refresh(); if (view() === "meta" && !$("dialog[open]")) { const a = config.apps.find((x) => x.id === meta.app); if (a) loadMeta(a); } }),
    every(config.options.download_refresh || 5, () => { if (view() === "downloads" && !$("dialog[open]") && !$("#torrent-list").contains(document.activeElement)) loadDownloads(); }),
    every(60, loadHealth),
  ];
}

themeLabel();
(async () => {
  await run(null, loadConfig);
  addEventListener("hashchange", route);
  await refresh();
  route();
  if (view() !== "health") loadHealth();
  schedule();
})();
