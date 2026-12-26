"use strict";
const $ = (s) => document.querySelector(s);
const LIBRARY = ["sonarr", "radarr", "lidarr", "readarr"];
const TORRENT = ["qbittorrent", "transmission", "deluge", "rtorrent"];
const GROUPS = { library: "Library manager", subtitles: "Subtitles", indexer: "Indexers", previews: "Video previews", torrent: "Torrent client" };
let config = { apps: [], types: {}, refresh: 10 };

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
  $(target).replaceChildren(rows.length
    ? el("table", {}, el("thead", {}, el("tr", {}, headings.map((h) => el("th", {}, h)))),
        el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c) => el("td", {}, c))))))
    : empty(none));
}
const button = (label, onclick, attrs = {}) => el("button", { type: "button", ...attrs, onclick: (e) => onclick(e.currentTarget) }, label);

// ---------- overview
let lastOverview = [];
function renderOverview({ apps }) {
  lastOverview = apps;
  const offline = apps.filter((a) => !a.online).length;
  $("#side-apps").replaceChildren(...apps.map((a) => el("a", { href: a.url, target: "_blank", rel: "noopener noreferrer", title: `Open ${a.name}` },
    el("span", { class: "dot " + (a.online ? "on" : "off") }), a.name)));
  $("#welcome").hidden = apps.length > 0;
  $("#live").hidden = $("#apps-title").hidden = $("#ledger").hidden = !apps.length;
  if (!apps.length) $("#headline").textContent = "Nothing is connected yet";

  $("#ledger").replaceChildren(...apps.map((a) => el("div", { class: "ledger-row" },
    el("div", { class: "who" },
      el("b", { class: "row-name" }, el("span", { class: "dot " + (a.online ? "on" : "off") }),
        el("a", { href: a.url, target: "_blank", rel: "noopener noreferrer" }, a.name)),
      el("small", {}, a.online ? `Version ${a.version}, ${a.latency} ms` : "Offline")),
    a.online
      ? el("div", {}, el("div", { class: "figures" }, a.stats.map((s) => el("div", { class: "figure" },
          el("b", { class: s.tone }, figure(s)), el("span", {}, s.label)))),
          a.warnings.length ? el("small", { class: "warn" }, a.warnings.join(". ")) : null)
      : el("div", { class: "bad" }, a.error),
    el("div", { class: "acts" }, a.actions.map((x) => button(x.label, async (b) => {
      await run(b, () => api(`apps/${a.id}/actions/${x.id}`, {}));
      refresh();
    }))))));
  return offline;
}

function renderActivity(data) {
  $("#motion").replaceChildren(...(data.motion.length ? data.motion.map((m) => el("li", {},
    el("span", { class: "name", title: m.title }, m.title),
    el("span", { class: "pct" }, `${m.progress}%`),
    el("span", { class: "meta" + (m.warning ? " warn" : "") }, [m.source, m.detail].filter(Boolean).join(", ")),
    el("span", { class: "meta" }, [m.down ? rate(m.down) : "", duration(m.eta)].filter(Boolean).join(", ")),
    track(m.progress))) : [el("li", {}, empty("Nothing is downloading or processing."))]));
  $("#upcoming").replaceChildren(...(data.upcoming.length ? data.upcoming.slice(0, 10).map((u) => el("li", {}, u.title,
    el("small", {}, `${new Date(u.date).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" })} on ${u.source}`)))
    : [el("li", {}, empty("Nothing scheduled."))]));
}

let attention = [];
function renderHeadline(apps, moving) {
  if (!apps.length) return;
  const offline = apps.filter((a) => !a.online);
  const state = offline.length
    ? `${offline.map((a) => a.name).join(" and ")} ${offline.length > 1 ? "are" : "is"} offline.`
    : apps.length === 1 ? `${apps[0].name} is online.` : `All ${apps.length} apps are online.`;
  const work = moving ? `${moving} ${moving > 1 ? "items" : "item"} in motion.` : "Nothing in motion.";
  $("#headline").textContent = `${state} ${work}`;
}

let refreshing = false;
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const [overview, activity] = await Promise.all([api("overview"), api("activity")]);
    renderOverview(overview);
    renderActivity(activity);
    renderHeadline(overview.apps, activity.motion.length);
    $("#updated").textContent = "Updated " + new Date().toLocaleTimeString();
  } catch (e) {
    $("#updated").textContent = "Update failed: " + e.message;
  } finally {
    refreshing = false;
  }
}

// ---------- health
async function loadHealth() {
  const data = await run(null, () => api("health"));
  if (!data) return;
  attention = data.apps.flatMap((a) => a.issues.map((i) => ({ ...i, app: a.name })));
  $("#health-count").textContent = attention.length;
  $("#health-count").hidden = !attention.length;
  $("#attention").replaceChildren(...(attention.length ? attention.slice(0, 6).map((i) => el("li", {},
    el("span", { class: i.level }, i.message), el("small", {}, i.app))) : [el("li", {}, empty("No problems reported."))]));
  $("#health").replaceChildren(...(data.apps.length ? data.apps.map((a) => el("div", { class: "health-row" },
    el("div", { class: "who" }, el("b", { class: "row-name" }, el("span", { class: "dot " + (a.online ? "on" : "off") }), a.name)),
    el("div", {},
      a.issues.length ? a.issues.map((i) => el("div", { class: i.level }, i.message,
        i.wiki && /^https?:/.test(i.wiki) ? [" ", el("a", { href: i.wiki, target: "_blank", rel: "noopener noreferrer" }, "Read the docs")] : null))
        : el("div", { class: "ok" }, "Healthy"),
      a.disks.map((d) => el("div", { class: "disk" }, `${d.path}: ${bytes(d.free)} free of ${bytes(d.total)}`,
        track(d.total ? (100 * (d.total - d.free)) / d.total : 0)))))) : [empty("Connect an app to see its health.")]));
}
$("#recheck").addEventListener("click", async (e) => {
  const b = e.currentTarget;
  b.disabled = true;
  await run(null, () => api("recheck", {}));
  await new Promise((r) => setTimeout(r, 2000));
  await loadHealth();
  b.disabled = false;
});

// ---------- app pickers
function fillPicker(selector, types) {
  const select = $(selector);
  const current = select.value;
  const apps = config.apps.filter((a) => a.enabled && types.includes(a.type));
  select.replaceChildren(...apps.map((a) => el("option", { value: a.id }, a.name)));
  if (apps.some((a) => a.id === current)) select.value = current;
  const form = select.closest("form");
  form.querySelectorAll("input,button,select").forEach((n) => { n.disabled = !apps.length; });
  if (!apps.length) select.replaceChildren(el("option", { value: "" }, "None connected"));
  return apps.length > 0;
}

// ---------- add media
let optionsFor = null;
let lookupSequence = 0;
async function loadOptions() {
  const id = $("#add-app").value;
  optionsFor = null;
  ["#profile", "#folder", "#metadata"].forEach((s) => $(s).replaceChildren());
  $("#metadata-label").hidden = true;
  if (!id) return;
  const data = await run(null, () => api(`apps/${id}/options`));
  if (!data || id !== $("#add-app").value) return;
  const named = (p) => el("option", { value: p.id }, p.name);
  $("#profile").replaceChildren(...data.profiles.map(named));
  $("#metadata").replaceChildren(...data.metadata.map(named));
  $("#metadata-label").hidden = !data.metadata.length;
  $("#folder").replaceChildren(...data.folders.map((f) => el("option", { value: f.path }, `${f.path} (${bytes(f.free)} free)`)));
  optionsFor = id;
}
$("#add-app").addEventListener("change", () => { lookupSequence++; $("#lookup-results").replaceChildren(); loadOptions(); });
$("#lookup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = $("#add-app").value;
  const sequence = ++lookupSequence;
  $("#lookup-results").replaceChildren(empty("Searching"));
  const data = await run(e.submitter, () => api(`apps/${id}/lookup?q=${encodeURIComponent($("#lookup-q").value)}`));
  if (sequence !== lookupSequence) return;
  const results = data ? data.results : [];
  $("#lookup-results").replaceChildren(...(results.length ? results.map((r) => {
    const add = button(r.added ? "In library" : "Add", async (b) => {
      if (optionsFor !== id || !$("#profile").value || !$("#folder").value) return toast("Quality and folder have not loaded", true);
      const done = await run(b, () => api(`apps/${id}/add`, {
        token: r.token, profile: Number($("#profile").value), folder: $("#folder").value,
        metadata: $("#metadata").value ? Number($("#metadata").value) : null,
        monitored: $("#monitored").checked, search: $("#search-now").checked,
      }));
      if (done) { b.textContent = "In library"; b.disabled = true; b.classList.remove("primary"); }
    }, { class: r.added ? "" : "primary", disabled: r.added });
    return el("div", { class: "result" },
      r.poster ? el("img", { src: r.poster, alt: "", loading: "lazy" }) : el("span", { class: "noimg" }),
      el("div", {}, el("b", {}, r.year ? `${r.title} (${r.year})` : r.title), el("p", {}, r.overview), add));
  }) : [empty("No matches. Try a different title.")]));
});

// ---------- indexer search
$("#release-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = $("#indexer-app").value;
  $("#release-results").replaceChildren(empty("Searching indexers. This can take a minute."));
  const data = await run(e.submitter, () => api(`apps/${id}/releases?q=${encodeURIComponent($("#release-q").value)}`));
  table("#release-results", ["Release", "Indexer", "Size", "Seeders", "Age", ""], (data ? data.results : []).map((r) =>
    [r.title, r.indexer, bytes(r.size), r.protocol === "usenet" ? "usenet" : num(r.seeders), `${r.age ?? "–"} days`,
      button("Grab", async (b) => {
        if (await run(b, () => api(`apps/${id}/grab`, { token: r.token }))) { b.textContent = "Grabbed"; b.disabled = true; }
      })]), "No releases found.");
});

// ---------- torrents
async function loadTorrents() {
  const id = $("#torrent-app").value;
  if (!id) return $("#torrent-list").replaceChildren(empty("Connect a torrent client in Settings."));
  const data = await run(null, () => api(`apps/${id}/torrents`));
  if (id !== $("#torrent-app").value) return;
  if (!data) return $("#torrent-list").replaceChildren(empty("Could not reach this client."));
  table("#torrent-list", ["Name", "Status", "Progress", "Down", "Up", "Ratio", "Size", ""], data.torrents.map((t) => [
    t.name, el("span", { class: t.state === "error" ? "bad" : "" }, t.state),
    el("div", {}, `${t.progress}%`, track(t.progress)), rate(t.down), rate(t.up), t.ratio, bytes(t.size),
    button(t.state === "paused" ? "Resume" : "Pause", async (b) => {
      await run(b, () => api(`apps/${id}/torrents/state`, { hash: t.hash, running: t.state === "paused" }));
      setTimeout(loadTorrents, 700);
    })]), "No torrents in this client.");
}
$("#torrent-app").addEventListener("change", loadTorrents);
$("#torrent-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (await run(e.submitter, () => api(`apps/${$("#torrent-app").value}/torrents/add`, { url: $("#torrent-url").value }))) {
    $("#torrent-url").value = "";
    setTimeout(loadTorrents, 1000);
  }
});

// ---------- previews
const processPaths = (b, paths) => run(b, () => api(`apps/${$("#preview-app").value}/process`, { paths, force: $("#force").checked }));
$("#media-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const data = await run(e.submitter, () => api(`apps/${$("#preview-app").value}/media?q=${encodeURIComponent($("#media-q").value)}`));
  table("#media-results", ["Title", "Type", "Path", ""], (data ? data.results : []).map((r) =>
    [r.year ? `${r.title} (${r.year})` : r.title, r.kind, r.paths.join(", "),
      button("Process", (b) => processPaths(b, r.paths), { disabled: !r.paths.length })]), "No matches.");
});
$("#path-form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!$("#preview-app").value) return toast("Connect the Preview Generator in Settings first", true);
  processPaths(e.submitter, [$("#path-q").value.trim()]);
});

// ---------- settings
let editing = null;
function renderSettings() {
  $("#version").textContent = "v" + config.version;
  $("#configured").replaceChildren(...(config.apps.length ? config.apps.map((a) => el("div", { class: "ledger-row" },
    el("div", { class: "who" }, el("b", {}, a.name), el("small", {}, config.types[a.type].name)),
    el("div", { class: "muted" }, a.url, a.enabled ? "" : " (turned off)"),
    el("div", { class: "acts" }, button("Edit", () => openEditor(a.type, a))))) : [empty("No apps yet. Choose one below.")]));
  $("#catalog").replaceChildren(...Object.entries(config.types).map(([key, t]) =>
    button([t.name, el("small", {}, GROUPS[t.group])], () => openEditor(key))));
  $("#refresh").value = config.refresh;
  $("#auth-user").value = config.auth_user;
  $("#auth-password").value = "";
  $("#auth-user").disabled = $("#auth-password").disabled = config.auth_from_env;
  $("#auth-hint").textContent = config.auth_from_env
    ? "The login is set by AUTH_USER and AUTH_PASSWORD on the container."
    : config.auth_enabled ? "Login is on." : "Login is off. Anyone on your network can use this page.";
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
  renderSettings();
  fillPicker("#add-app", LIBRARY);
  fillPicker("#indexer-app", ["prowlarr"]);
  fillPicker("#torrent-app", TORRENT);
  fillPicker("#preview-app", ["previews"]);
  optionsFor = null;
}

async function afterChange() {
  $("#editor").close();
  ["#lookup-results", "#release-results", "#torrent-list", "#media-results"].forEach((s) => $(s).replaceChildren());
  await run(null, loadConfig);
  refresh();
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
$("#prefs").addEventListener("submit", async (e) => {
  e.preventDefault();
  const done = await run(e.submitter, () => api("preferences", {
    refresh: Number($("#refresh").value), auth_user: $("#auth-user").value, auth_password: $("#auth-password").value,
  }, "PUT"));
  if (done) { await run(null, loadConfig); schedule(); }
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

const VIEWS = { overview: "Overview", add: "Add media", indexers: "Indexer search", torrents: "Torrents", previews: "Previews", health: "Health", settings: "Settings" };
function route() {
  const view = VIEWS[location.hash.slice(1)] ? location.hash.slice(1) : "overview";
  Object.keys(VIEWS).forEach((v) => { $("#view-" + v).hidden = v !== view; });
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.hash === "#" + view));
  $("#title").textContent = VIEWS[view];
  if (view === "add" && optionsFor !== $("#add-app").value) loadOptions();
  if (view === "torrents") loadTorrents();
  if (view === "health") loadHealth();
}

let timer = null;
function schedule() {
  clearInterval(timer);
  let ticks = 0;
  timer = setInterval(() => {
    if (document.hidden) return;
    refresh();
    if (location.hash === "#torrents") loadTorrents();
    if (++ticks * config.refresh >= 60) { ticks = 0; loadHealth(); }
  }, config.refresh * 1000);
}

themeLabel();
(async () => {
  await run(null, loadConfig);
  addEventListener("hashchange", route);
  route();
  refresh();
  if (location.hash !== "#health") loadHealth();
  schedule();
})();
