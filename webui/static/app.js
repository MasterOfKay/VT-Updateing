document.addEventListener("DOMContentLoaded", () => {
  if (document.getElementById("download-form")) initDownloadPage();
  if (document.getElementById("job-table-body")) initQueuePage();
  if (document.getElementById("console-output")) initConsolePage();
  if (document.getElementById("storage-paths")) initStoragePaths();
  if (document.getElementById("retry-settings")) initPreferences();
  if (document.getElementById("update-list")) initUpdatePage();
  if (document.getElementById("api-settings")) initApiSettings();
  initPhone();
  checkUpdateBadge();
});

// Phone layout
function initPhone() {
  const sheet = document.getElementById("more-sheet");
  document.getElementById("btn-more").addEventListener("click", () => sheet.showModal());
  // closes on a page link, and on a tap on the dimmed page around the sheet
  sheet.addEventListener("click", (e) => { if (e.target === sheet || e.target.closest("a")) sheet.close(); });

  const phone = window.matchMedia(document.getElementById("phone-css").media);
  document.querySelectorAll(".split > aside.rail").forEach((rail) => initRailPicker(rail, phone));
  // the form it opens sits below the whole list of services
  const add = document.getElementById("btn-new-service");
  if (add) add.addEventListener("click", () => {
    if (phone.matches) requestAnimationFrame(() => document.querySelector(".split-main").scrollIntoView({ block: "start" }));
  });
  if (phone.matches) {
    // long blocks start folded, so the page stays short
    document.querySelectorAll(".command-details, #service-options-wrap").forEach((fold) => { fold.open = false; });
  }
}

// A list beside its details takes a whole phone screen. Once something is chosen, the
// list folds into one button naming it.
function initRailPicker(rail, phone) {
  const list = rail.querySelector(".rail-list");
  if (!list) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "rail-picker";
  rail.prepend(button);
  const open = (on) => {
    rail.classList.toggle("open", on);
    button.setAttribute("aria-expanded", on);
  };
  const follow = () => {
    const name = list.querySelector(".rail-item.active .rail-title");
    rail.classList.toggle("chosen", !!name);
    if (name && button.textContent !== name.textContent) button.textContent = name.textContent;
  };
  button.addEventListener("click", () => open(!rail.classList.contains("open")));
  list.addEventListener("click", (e) => {
    if (!e.target.closest(".rail-item")) return;
    open(false);
    if (phone.matches) rail.scrollIntoView({ block: "start" });
  });
  new MutationObserver(follow).observe(list, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
  open(false);
  follow();
}

/* ---------------- Storage paths (downloads / temp folders) ---------------- */

function initStoragePaths() {
  loadStoragePaths();
  document.getElementById("btn-save-storage").addEventListener("click", saveStoragePaths);
  const cleanBtn = document.getElementById("btn-clean-temp");
  if (cleanBtn) {
    loadTempUsage();
    cleanBtn.addEventListener("click", cleanTempFolder);
  }
}

function formatBytes(n) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
}

function showTempUsage(info) {
  document.getElementById("temp-usage").textContent = info.unsafe
    ? `${info.path} can't be cleaned: ${info.unsafe}. Choose another temp folder.`
    : `${info.count} item(s), ${formatBytes(info.bytes)} in ${info.path}` + (info.busy ? " (a job is running)" : "");
  document.getElementById("btn-clean-temp").disabled = Boolean(info.unsafe) || info.busy || info.count === 0;
}

function fetchTempUsage() {
  return fetch("/api/temp")
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Restart the web UI to use this."))))
    .then((info) => {
      showTempUsage(info);
      return info;
    });
}

function loadTempUsage() {
  fetchTempUsage().catch((e) => { document.getElementById("temp-usage").textContent = e.message; });
}

function cleanTempFolder() {
  const msg = document.getElementById("temp-message");
  say(msg, "", "");
  // Ask about the folder as it is now: it may have changed since the page was loaded.
  fetchTempUsage()
    .then(async (now) => {
      if (now.unsafe || now.busy || !now.count) return;
      if (!confirm(`Delete EVERYTHING in this folder?\n\n${now.path}\n` +
                   `${now.count} item(s), ${formatBytes(now.bytes)}\n\n` +
                   "Don't do this while vinetrimmer is downloading in a terminal outside this web UI. " +
                   "That download would break.")) return;
      const r = await fetch("/api/temp/clean", { method: "POST" });
      const info = await r.json();
      if (!r.ok) throw new Error(info.error || "Failed to clean");
      showTempUsage(info);
      say(msg, `Removed ${info.removed} item(s).` +
        (info.failed.length ? ` Could not delete (in use?): ${info.failed.join(", ")}` : ""),
        info.failed.length ? "" : "ok");
    })
    .catch((e) => { say(msg, e.message, "err"); });
}

const STORAGE_KEYS = ["downloads", "temp", "fonts"];

function showStoragePaths(paths) {
  STORAGE_KEYS.forEach((key) => {
    document.getElementById(`storage-${key}`).value = paths[key] || "";
    document.getElementById(`storage-${key}-effective`).textContent = paths[`${key}_effective`];
  });
}

function loadStoragePaths() {
  fetch("/api/storage-paths").then((r) => r.json()).then(showStoragePaths);
}

function saveStoragePaths() {
  const msg = document.getElementById("storage-message");
  const payload = Object.fromEntries(STORAGE_KEYS.map((key) => [key, document.getElementById(`storage-${key}`).value]));
  fetch("/api/storage-paths", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
    .then(async (r) => {
      const body = await r.json();
      if (!r.ok) throw new Error(body.error || "Failed to save");
      return body;
    })
    .then((paths) => {
      showStoragePaths(paths);
      say(msg, "Saved. New jobs use these folders right away.", "ok");
      if (document.getElementById("btn-clean-temp")) {
        say(document.getElementById("temp-message"), "", "");  // it was about the old folder
        loadTempUsage();
      }
    })
    .catch((e) => {
      say(msg, e.message, "err");
    });
}

/* ---------------- External API ---------------- */

function initApiSettings() {
  const el = (id) => document.getElementById(id);
  const message = el("api-message");

  const fill = (s) => {
    el("api-enabled").checked = s.enabled;
    el("api-host").value = s.host;
    el("api-host").disabled = s.host_locked;
    el("api-port").value = s.port;
    el("api-port").disabled = s.port_locked;
    el("api-wait").checked = s.wait_same_service;
    el("api-autostart").checked = s.auto_start;
    el("api-key-block").hidden = !s.key;
    el("api-key").value = s.key;
    const host = s.host === "0.0.0.0" ? window.location.hostname : "127.0.0.1";
    el("api-url").textContent = s.running ? `Running at http://${host}:${s.port}/api/v1` : "Not running.";
    if (s.error) say(message, s.error, "err");
  };

  const send = (path, body) => fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "Restart the web UI to use the API.");
    return data;
  });
  const failed = (e) => { say(message, e.message, "err"); };

  send("/api/external-api").then(fill).catch(failed);
  el("btn-api-save").addEventListener("click", () => {
    say(message, "");
    send("/api/external-api", {
      enabled: el("api-enabled").checked, host: el("api-host").value, port: el("api-port").value,
      wait_same_service: el("api-wait").checked, auto_start: el("api-autostart").checked,
    }).then((s) => {
      fill(s);
      if (!s.error) say(message, "Saved.", "ok");
    }).catch(failed);
  });
  el("btn-api-show").addEventListener("click", () => {
    const hidden = el("api-key").type === "password";
    el("api-key").type = hidden ? "text" : "password";
    el("btn-api-show").textContent = hidden ? "Hide" : "Show";
  });
  el("btn-api-copy").addEventListener("click", () => {
    const key = el("api-key");
    // The clipboard API only exists on localhost / HTTPS.
    const copy = navigator.clipboard ? navigator.clipboard.writeText(key.value) : Promise.reject(new Error());
    copy.then(() => { say(message, "Key copied.", "ok"); }).catch(() => {
      key.type = "text";
      key.select();
      say(message, "Press Ctrl+C to copy the selected key.");
    });
  });
  el("btn-api-newkey").addEventListener("click", () => {
    if (!confirm("Make a new key? Scripts using the old one stop working.")) return;
    send("/api/external-api/key", {}).then((s) => {
      fill(s);
      say(message, "New key made.", "ok");
    }).catch(failed);
  });
}

/* ---------------- Web UI preferences ---------------- */

function initPreferences() {
  fetch("/api/preferences").then((r) => r.json()).then(fillRetrySettings);
  document.getElementById("btn-save-retry").addEventListener("click", saveRetrySettings);
  initInstantSettings();
}

// Settings saved as soon as they're changed (no Save button).
const INSTANT_SETTINGS = {
  "setting-update-prereleases": "update_prereleases",
  "setting-pin-hours": "pin_check_hours",
  "setting-fetch-air": "fetch_air_dates",
  "setting-console-view": "console_view",
  "setting-console-last-line": "console_last_line",
  "setting-console-input": "console_input",
  "setting-experimental-check": "experimental_check",
  "setting-fetch-posters": "fetch_posters",
  "setting-warn-busy": "warn_check_busy",
};

function initInstantSettings() {
  Object.entries(INSTANT_SETTINGS).forEach(([id, key]) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("change", () => {
      const value = el.type === "checkbox" ? el.checked : el.value;
      saveUiSetting(key, value).then(() => {
        const msg = document.getElementById("experimental-message");
        if (msg && !id.startsWith("setting-console")) say(msg, "Saved.", "ok");
      });
    });
  });
}

function saveUiSetting(key, value) {
  return fetch("/api/preferences", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ retry: { [key]: value } }),
  }).then((r) => r.json());
}

function fillRetrySettings(prefs) {
  if (!prefs.retry) return;
  Object.entries(INSTANT_SETTINGS).forEach(([id, key]) => {
    const el = document.getElementById(id);
    if (!el || prefs.retry[key] === undefined) return;
    if (el.type === "checkbox") el.checked = prefs.retry[key];
    else el.value = prefs.retry[key];
  });
  if (!document.getElementById("setting-auto-retry")) return;
  document.getElementById("setting-auto-retry").checked = prefs.retry.auto_retry;
  document.getElementById("setting-auto-retry-max").value = prefs.retry.auto_retry_max;
  document.getElementById("setting-cleanup-temp").checked = prefs.retry.cleanup_temp;
}

function saveRetrySettings() {
  const msg = document.getElementById("retry-message");
  const payload = {
    retry: {
      auto_retry: document.getElementById("setting-auto-retry").checked,
      auto_retry_max: document.getElementById("setting-auto-retry-max").value,
      cleanup_temp: document.getElementById("setting-cleanup-temp").checked,
    },
  };
  fetch("/api/preferences", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
    .then((r) => r.json())
    .then((prefs) => {
      fillRetrySettings(prefs);
      say(msg, prefs.retry ? "Saved." : "Restart the web UI to use this setting.", prefs.retry ? "ok" : "");
    })
    .catch((e) => {
      say(msg, e.message, "err");
    });
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

// A status line under a button. kind: "ok", "err" or nothing for a note.
function say(node, text, kind) {
  node.textContent = text;
  node.classList.toggle("ok", kind === "ok");
  node.classList.toggle("err", kind === "err");
}

// Native <select> option lists don't wrap or ellipsis long text (and OS-native
// dropdown rendering ignores CSS text-overflow entirely on some platforms), so a
// full download URL/title as an option label gets visually cut off with no way to
// read the rest. Truncating the text itself, keeping both ends, is the only fix
// that works regardless of browser/OS dropdown rendering.
function truncateMiddle(str, maxLen) {
  str = str || "";
  if (str.length <= maxLen) return str;
  const keep = maxLen - 1;
  const front = Math.ceil(keep * 0.6);
  const back = keep - front;
  return str.slice(0, front) + "…" + str.slice(str.length - back);
}

// VPN
const regionNames = typeof Intl.DisplayNames === "function"
  ? new Intl.DisplayNames(["en"], { type: "region" }) : null;

function countryName(code) {
  const upper = String(code || "").toUpperCase();
  try { return (regionNames && regionNames.of(upper)) || upper; } catch (e) { return upper; }
}

// Shown wherever a job or pinned show goes through the VPN.
function routeBadge(code) {
  return `<span class="route-badge" title="Goes through the VPN">VPN ${escapeHtml(countryName(code))}</span>`;
}

// "Movie" / "Show" - known once the download reached its first title (or from -w).
function kindBadge(kind) {
  if (kind !== "movie" && kind !== "show") return "";
  return `<span class="kind-badge kind-${kind}">${kind === "movie" ? "Movie" : "Show"}</span>`;
}

// Remove a download from the list (with its earlier tries). Downloaded files stay.
function removeJob(job) {
  const tries = job.attempt > 1 ? ` and its ${job.attempt - 1} earlier ${job.attempt > 2 ? "tries" : "try"}` : "";
  if (!confirm(`Remove "${job.display_name || job.title}"${tries} from the list? Downloaded files are not touched.`)) {
    return Promise.resolve(false);
  }
  return jobAction(job.id, "remove").then(() => true).catch((err) => { alert(err.message); return false; });
}

// The Download page remembers the switch for every service, so Netflix can stay on
// Indonesia while Disney+ keeps using the normal connection.
const VPN_MEMORY_KEY = "vt-vpn";

function vpnMemory() {
  try { return JSON.parse(localStorage.getItem(VPN_MEMORY_KEY)) || {}; } catch (e) { return {}; }
}

function rememberVpn() {
  const service = document.getElementById("service").value;
  const on = document.getElementById("vpn-on").checked;
  const country = document.getElementById("vpn-country").value;
  const memory = vpnMemory();
  if (country) memory.last = country;
  if (service) memory.services = { ...memory.services, [service]: { on, country } };
  try { localStorage.setItem(VPN_MEMORY_KEY, JSON.stringify(memory)); } catch (e) { /* private mode */ }
}

function recallVpn() {
  const toggle = document.getElementById("vpn-on");
  if (!toggle || toggle.disabled) return;
  const select = document.getElementById("vpn-country");
  const saved = (vpnMemory().services || {})[document.getElementById("service").value] || {};
  select.value = saved.country || "";
  if (select.selectedIndex < 0) select.value = "";
  toggle.checked = !!saved.on;
}

// "VineTrimmer -> via Indonesia -> Netflix": which way the next check or job goes.
function renderRoute() {
  const box = document.getElementById("connection");
  if (!box) return;
  const on = document.getElementById("vpn-on").checked;
  const country = document.getElementById("vpn-country").value;
  const select = document.getElementById("vpn-country");
  const service = document.getElementById("service").value;
  box.classList.toggle("via-vpn", on);
  document.getElementById("route-via").textContent = !on ? "Your own connection"
    : country ? `VPN: ${select.options[select.selectedIndex].text.trim()}` : "VPN: choose a country";
  document.getElementById("route-service").textContent = service || "Service";
}

function initConnection() {
  const toggle = document.getElementById("vpn-on");
  if (!toggle) return;
  const select = document.getElementById("vpn-country");
  toggle.addEventListener("change", () => {
    if (toggle.checked && !select.value) {
      select.value = vpnMemory().last || "";
      if (select.selectedIndex < 0) select.value = "";
      if (!select.value) select.focus();
    }
    rememberVpn();
    renderRoute();
  });
  // Choosing a country means using it.
  select.addEventListener("change", () => {
    if (select.value) toggle.checked = true;
    rememberVpn();
    renderRoute();
  });
  renderRoute();
}

/* ---------------- Download page ---------------- */

let previewTimer = null;

function initDownloadPage() {
  const form = document.getElementById("download-form");
  document.getElementById("service").addEventListener("change", () => {
    recallVpn();
    // -drm only exists once the service's options are there.
    onServiceChange().then(syncCheckToCommand);
  });
  initConnection();
  document.getElementById("opt_vcodec").addEventListener("change", updateRangeGating);
  form.addEventListener("input", schedulePreview);
  form.addEventListener("change", schedulePreview);
  document.getElementById("btn-run").addEventListener("click", () => submitJob("run"));
  document.getElementById("btn-queue").addEventListener("click", () => submitJob("queue"));
  document.getElementById("btn-pin").addEventListener("click", pinFromForm);
  CHECK_FIELDS.forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("input", scheduleRecheck);
      el.addEventListener("change", scheduleRecheck);
    }
  });
  updateRangeGating();
  schedulePreview();
  initOptTabs();
  initAvailability();
  document.getElementById("btn-reset-form").addEventListener("click", () => {
    clearDownloadState();
    window.location.reload();
  });
  form.addEventListener("input", saveDownloadStateSoon);
  form.addEventListener("change", saveDownloadStateSoon);
  window.addEventListener("pagehide", saveDownloadState);
  const handOver = new URLSearchParams(window.location.search);
  if (handOver.get("service") && handOver.get("title")) prefillDownload(handOver);
  else restoreDownloadState();
}

// Name / year / poster of a title sent here from the Discover tab.
let prefillMeta = null;

// A title chosen on the Discover tab: start from a clean form with it filled in.
function prefillDownload(params) {
  clearDownloadState();
  window.addEventListener("pagehide", saveDownloadState);
  // Reloading the page later must not undo what was changed since.
  window.history.replaceState(null, "", window.location.pathname);
  const serviceEl = document.getElementById("service");
  serviceEl.value = params.get("service");
  if (serviceEl.value !== params.get("service")) return;
  recallVpn();
  document.getElementById("title").value = params.get("title");
  const wanted = (params.get("wanted") || "").toUpperCase();
  const wantedEl = document.getElementById("opt_wanted");
  if (wantedEl) wantedEl.value = wanted;
  const episodeEl = document.getElementById("check-episode");
  if (episodeEl && parseWanted(wanted)) episodeEl.value = wanted;
  prefillMeta = {
    title: params.get("title"), name: params.get("name") || null,
    year: Number(params.get("year")) || null, poster: params.get("poster") || null,
  };
  if (document.getElementById("availability")) updateProbeModes();
  onServiceChange().then(() => {
    syncCheckToCommand();
    saveDownloadState();
    if (params.get("check") === "1" && document.getElementById("availability")) {
      startProbe();
      document.getElementById("availability").scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
}

/* ---------------- Download page state (kept while switching tabs) ---------------- */

// Everything on the Download page - fields, service options, the availability check's
// result and picks, a check still running - is kept in this browser tab's
// sessionStorage, so going to Queue/Settings and back doesn't wipe it. It's tied to
// the web UI's current run (data-boot changes on every start), so a restarted web UI
// starts blank; "Reset form" clears it on purpose.
const DOWNLOAD_STATE_KEY = "vt-download-state";
let saveStateTimer = null;

function storageGet(key) {
  try { return JSON.parse(sessionStorage.getItem(key) || "null"); } catch (e) { return null; }
}

function storageSet(key, value) {
  try { sessionStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private mode / full */ }
}

function clearDownloadState() {
  try { sessionStorage.removeItem(DOWNLOAD_STATE_KEY); } catch (e) { /* ignore */ }
  window.removeEventListener("pagehide", saveDownloadState);
}

function fieldKey(el) {
  if (el.dataset.combo) return `c:${el.dataset.combo}`;
  if (el.name) return `n:${el.name}`;
  return el.id ? `i:${el.id}` : null;
}

function downloadFields() {
  // The form plus the check's own controls (episode, quality, combinations, mode).
  return [...document.querySelectorAll("#download-form input, #download-form select")]
    .filter((el) => el.type !== "radio" && el.type !== "file" && !el.closest("#probe-result") && fieldKey(el));
}

function saveDownloadStateSoon() {
  clearTimeout(saveStateTimer);
  saveStateTimer = setTimeout(saveDownloadState, 300);
}

// What the page itself prefilled a field with (e.g. -al/-sl/-v from Settings).
function fieldDefault(el) {
  if (el.type === "checkbox") return el.defaultChecked;
  if (el.tagName === "SELECT") {
    const opt = [...el.options].find((o) => o.defaultSelected) || el.options[0];
    return opt ? opt.value : "";
  }
  return el.defaultValue;
}

function saveDownloadState() {
  const fields = {};
  const defaults = {};
  downloadFields().forEach((el) => {
    fields[fieldKey(el)] = el.type === "checkbox" ? el.checked : el.value;
    defaults[fieldKey(el)] = fieldDefault(el);
  });
  storageSet(DOWNLOAD_STATE_KEY, {
    boot: document.body.dataset.boot,
    fields,
    defaults,
    prefill: prefillMeta,
    probe: typeof probeResult === "undefined" ? null : {
      probeId, probeResult, probeResultId, probeSel, probeTitle, probeEpisode,
      keysState, keysProbeId,
      steps: document.getElementById("probe-steps") ? document.getElementById("probe-steps").innerHTML : "",
    },
  });
}

function applyFields(fields, onlySvc, defaults) {
  downloadFields().forEach((el) => {
    const key = fieldKey(el);
    if (!(key in fields) || key === "n:service") return;
    if (onlySvc !== key.startsWith("n:svc__")) return;
    // Its default was changed in Settings since this was saved: the new default wins,
    // otherwise the old value would come back on every visit until a restart.
    if (defaults && key in defaults && defaults[key] !== fieldDefault(el)) return;
    if (el.type === "checkbox") el.checked = !!fields[key];
    else el.value = fields[key];
  });
}

function restoreDownloadState() {
  const state = storageGet(DOWNLOAD_STATE_KEY);
  if (!state || state.boot !== document.body.dataset.boot) {
    clearDownloadState();
    window.addEventListener("pagehide", saveDownloadState);
    return;
  }
  const fields = state.fields || {};
  const defaults = state.defaults || null;
  prefillMeta = state.prefill || null;
  const serviceEl = document.getElementById("service");
  serviceEl.value = fields["n:service"] || "";
  applyFields(fields, false, defaults);
  if (typeof updateProbeModes === "function" && document.getElementById("availability")) updateProbeModes();
  // Service options only exist once the service's info has loaded.
  onServiceChange().then(() => {
    applyFields(fields, true, defaults);
    updateRangeGating();
    const vEl = document.getElementById("opt_range_");
    if (vEl && "n:range_" in fields) vEl.value = fields["n:range_"];
    restoreProbeState(state.probe);
    schedulePreview();
  });
}

function restoreProbeState(saved) {
  if (!saved || !document.getElementById("availability")) return;
  // preferredLangs isn't restored: it's always the page's current Settings defaults.
  ({ probeId, probeResult, probeResultId, probeSel, probeTitle, probeEpisode, keysState, keysProbeId } = saved);
  document.getElementById("probe-steps").innerHTML = saved.steps || "";
  if (probeResult && probeSel) renderProbeResult();
  // A check (or key check) that was still running: pick its progress back up.
  if (probeId && probeId !== probeResultId) {
    clearInterval(probeTimer);
    probeTimer = setInterval(pollProbe, 1500);
    pollProbe();
  }
  if (keysState && keysState.status === "running" && keysProbeId) {
    clearInterval(keysTimer);
    keysTimer = setInterval(pollKeys, 1500);
  }
}

function collectFormData() {
  const form = document.getElementById("download-form");
  const data = {};
  form.querySelectorAll("input, select").forEach((el) => {
    if (!el.name) return;
    if (el.type === "checkbox") {
      data[el.name] = el.checked;
    } else if (el.value !== "") {
      data[el.name] = el.value;
    }
  });
  const meta = typeof probeMeta === "function" ? probeMeta() : null;
  if (meta) data.meta = meta;
  return data;
}

function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(updatePreview, 300);
}

function updatePreview() {
  updateOptCounts();
  const data = collectFormData();
  if (!data.service) {
    document.getElementById("command-preview").textContent = "python -m vinetrimmer.vinetrimmer dl … (select a service)";
    return;
  }
  fetch("/api/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })
    .then((r) => r.json())
    .then((d) => {
      document.getElementById("command-preview").textContent = d.command || d.error || "";
    });
}

function updateRangeGating() {
  const vcodecEl = document.getElementById("opt_vcodec");
  const rangeEl = document.getElementById("opt_range_");
  if (!vcodecEl || !rangeEl) return;
  const vcodec = vcodecEl.value || "h264";
  const service = document.getElementById("service").value;
  const hdrCapable = ["h265", "av1", "vp9"].includes(vcodec);

  [...rangeEl.options].forEach((o) => {
    if (o.value === "" || o.value === "sdr") {
      o.disabled = false;
      return;
    }
    if (o.value === "hybridplus") {
      o.disabled = !(service === "Netflix" && vcodec === "av1");
      return;
    }
    o.disabled = !hdrCapable;
  });

  const selected = rangeEl.options[rangeEl.selectedIndex];
  if (selected && selected.disabled) rangeEl.value = "sdr";
}

function syncServiceOptionsWrap() {
  const wrap = document.getElementById("service-options-wrap");
  if (!wrap) return;
  wrap.hidden = document.getElementById("service-options").hidden;
  const name = wrap.querySelector(".opts-service-name");
  if (name) {
    const select = document.getElementById("service");
    const label = select.value ? select.options[select.selectedIndex].text.replace(/\s*\(.*\)\s*$/, "") : "Service";
    name.textContent = `${label} options`;
    // Its tab went away (another service): back to the first one.
    if (wrap.hidden && wrap.getAttribute("aria-selected") === "true") selectOptTab("video");
  }
}

/* ---------------- Download settings tabs (availability check on) ---------------- */

const OPT_TAB_KEY = "vt-opts-tab";

function selectOptTab(id, focus) {
  const tabs = [...document.querySelectorAll("#opts [data-opt-tab]")];
  const tab = tabs.find((t) => t.dataset.optTab === id && !t.hidden) || tabs[0];
  tabs.forEach((t) => {
    const on = t === tab;
    t.setAttribute("aria-selected", on ? "true" : "false");
    t.tabIndex = on ? 0 : -1;
  });
  document.querySelectorAll("#opts [data-opt-panel]").forEach((p) => {
    p.hidden = p.dataset.optPanel !== tab.dataset.optTab;
  });
  if (focus) tab.focus();
  try { sessionStorage.setItem(OPT_TAB_KEY, tab.dataset.optTab); } catch (e) { /* private mode */ }
}

function initOptTabs() {
  const bar = document.querySelector("#opts .opts-tabs");
  if (!bar) return;
  bar.addEventListener("click", (e) => {
    const tab = e.target.closest("[data-opt-tab]");
    if (tab) selectOptTab(tab.dataset.optTab);
  });
  // Arrow keys move between tabs, as in any tab list.
  bar.addEventListener("keydown", (e) => {
    const moves = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
    if (!(e.key in moves) && e.key !== "Home" && e.key !== "End") return;
    const tabs = [...bar.querySelectorAll("[data-opt-tab]")].filter((t) => !t.hidden);
    const at = tabs.indexOf(document.activeElement);
    const next = e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1
      : (at + moves[e.key] + tabs.length) % tabs.length;
    e.preventDefault();
    selectOptTab(tabs[next].dataset.optTab, true);
  });
  let saved = null;
  try { saved = sessionStorage.getItem(OPT_TAB_KEY); } catch (e) { /* private mode */ }
  if (saved) selectOptTab(saved);
}

// How many options each tab has set, so what's in the command can be found again.
function updateOptCounts() {
  document.querySelectorAll("#opts [data-count-for]").forEach((badge) => {
    const panel = document.getElementById(`opts-panel-${badge.dataset.countFor}`);
    const set = panel ? [...panel.querySelectorAll("input[name], select[name]")]
      .filter((el) => (el.type === "checkbox" ? el.checked : el.value !== "")).length : 0;
    badge.textContent = set ? String(set) : "";
    badge.closest("[data-opt-tab]").title = set ? `${set} set` : "";
  });
}

function onServiceChange() {
  const service = document.getElementById("service").value;
  const svcFieldset = document.getElementById("service-options");
  const svcBody = document.getElementById("service-options-body");
  const authFieldset = document.getElementById("auth-status");
  const authBody = document.getElementById("auth-status-body");

  svcBody.innerHTML = "";
  authBody.innerHTML = "";
  renderRoute();

  if (!service) {
    svcFieldset.hidden = true;
    syncServiceOptionsWrap();
    authFieldset.hidden = true;
    document.getElementById("title-hint").textContent = "";
    updateRangeGating();
    schedulePreview();
    return Promise.resolve();
  }

  return fetch(serviceInfoUrl(service))
    .then((r) => r.json())
    .then((info) => {
      document.getElementById("title-hint").textContent = info.title_hint || "";

      (info.options || []).forEach((opt) => svcBody.appendChild(renderServiceOption(opt)));
      svcFieldset.hidden = (info.options || []).length === 0;
      syncServiceOptionsWrap();

      lastCheck = info.check;
      authBody.innerHTML = renderServiceCheck(info.check);
      authFieldset.hidden = false;

      updateRangeGating();
      schedulePreview();
    });
}

// The requirement check depends on these Download-form fields, since they change
// which cookie file/credential (-p), CDM (--cdm) and proxy the CLI will use.
const CHECK_FIELDS = ["opt_profile", "opt_cdm", "opt_proxy", "opt_no_proxy", "vpn-on", "vpn-country"];
let lastCheck = null;
let recheckTimer = null;

function serviceInfoUrl(service) {
  const params = new URLSearchParams();
  const el = (id) => document.getElementById(id);
  if (el("opt_profile") && el("opt_profile").value) params.set("profile", el("opt_profile").value);
  if (el("opt_cdm") && el("opt_cdm").value) params.set("cdm", el("opt_cdm").value);
  if (el("opt_proxy") && el("opt_proxy").value) params.set("proxy", el("opt_proxy").value);
  if (el("opt_no_proxy") && el("opt_no_proxy").checked) params.set("no_proxy", "1");
  if (el("vpn-on") && el("vpn-on").checked && el("vpn-country").value) params.set("vpn", el("vpn-country").value);
  const qs = params.toString();
  return `/api/services/${encodeURIComponent(service)}/info${qs ? "?" + qs : ""}`;
}

function scheduleRecheck() {
  clearTimeout(recheckTimer);
  recheckTimer = setTimeout(() => {
    const service = document.getElementById("service").value;
    if (!service) return;
    fetch(serviceInfoUrl(service))
      .then((r) => r.json())
      .then((info) => {
        lastCheck = info.check;
        document.getElementById("auth-status-body").innerHTML = renderServiceCheck(info.check);
      });
  }, 500);
}

const CHECK_ICONS = { ok: "&#10003;", info: "i", warn: "!", error: "&#10007;" };

function renderServiceCheck(check) {
  if (!check) return "";
  const parts = [];
  const auth = check.authorization
    ? `<strong>Authorization:</strong> ${escapeHtml(check.authorization)}`
    : "<strong>Authorization:</strong> not stated by the service script";
  const profile = check.profile ? ` &nbsp;&middot;&nbsp; profile <code>${escapeHtml(check.profile)}</code>` : "";
  parts.push(`<p class="check-auth">${auth}${profile}</p>`);

  const verdict = {
    ok: `<p class="ok">Everything this service needs is in place.</p>`,
    warn: `<p class="warn">Should work, but check the warnings below.</p>`,
    error: `<p class="err">This will most likely fail. Fix the items marked &#10007; first.</p>`,
  }[check.level] || "";
  parts.push(verdict);

  parts.push(`<ul class="check-list">${check.items.map((i) => `
    <li class="check-${i.status}">
      <span class="check-icon">${CHECK_ICONS[i.status] || ""}</span>
      <span><strong>${escapeHtml(i.label)}:</strong> ${escapeHtml(i.detail)}</span>
    </li>`).join("")}</ul>`);

  // Notes are written in webui/service_checks.py (trusted, may contain markup).
  if (check.notes && check.notes.length) {
    parts.push(`<ul class="check-notes">${check.notes.map((n) => `<li>${n}</li>`).join("")}</ul>`);
  }
  return parts.join("");
}

function renderServiceOption(opt) {
  const wrap = document.createElement("label");
  wrap.className = "field" + (opt.kind === "flag" ? " field-flag" : "");
  const fieldName = `svc__${opt.name}`;
  const help = opt.help ? opt.help.charAt(0).toUpperCase() + opt.help.slice(1) : "";
  const label = `${escapeHtml(help)} <code class="opt-flag">${escapeHtml(opt.opts.join(" "))}</code>`;

  if (opt.kind === "flag") {
    wrap.innerHTML = `<input type="checkbox" name="${fieldName}"><span>${label}</span>`;
  } else if (opt.kind === "choice") {
    const defaultLabel = opt.default ? `(default: ${escapeHtml(opt.default)})` : "(default)";
    const options = [`<option value="">${defaultLabel}</option>`]
      .concat(
        (opt.choices || [])
          .filter((c) => c !== opt.default)
          .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
      )
      .join("");
    wrap.innerHTML = `<span>${label}</span><select name="${fieldName}" data-default="${escapeHtml(opt.default || "")}">${options}</select>`;
  } else {
    wrap.innerHTML = `<span>${label}</span><input type="text" name="${fieldName}">`;
  }
  return wrap;
}

function submitJob(mode) {
  const data = collectFormData();
  data.mode = mode;
  const msg = document.getElementById("form-message");
  msg.classList.remove("warn");
  if (!data.service) {
    msg.textContent = "Select a service first.";
    return;
  }
  if (lastCheck && lastCheck.level === "error" &&
      !confirm("The Requirements check found problems that will most likely make this job fail. Start it anyway?")) {
    return;
  }
  fetch("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })
    .then(async (r) => {
      const body = await r.json();
      if (!r.ok) throw new Error(body.error || "Failed to create job");
      return body;
    })
    .then((job) => {
      if (mode === "run") {
        window.location.href = `/console?job=${job.id}`;
      } else {
        msg.textContent = `Added to queue (job ${job.id}). Go to the Queue tab to start it.`;
      }
    })
    .catch((e) => {
      msg.textContent = e.message;
    });
}

/* ---------------- Availability check (experimental) ---------------- */

// What the check found, and what's picked from it. The picks are written straight
// into the normal form fields (-v, -r, -q, -al, -sl, --audio-pick, -drm), so the
// command preview always shows exactly what will run.
let probeId = null;
let probeTimer = null;
let probeResult = null;
let probeTitle = null; // the Title field value the result belongs to
let probeSel = null;
let probeEpisode = ""; // the episode the shown result was checked on ("" = first)
let probeResultId = null; // the check the shown result came from (extensions add to it)
let keysState = null; // Netflix key check: {status, message, label}
let keysProbeId = null;
let keysTimer = null;

const RANGE_ORDER = ["SDR", "HDR10", "HDR10+", "HLG", "DV", "DV+HDR"];
const RANGE_ARG = { "SDR": "sdr", "HDR10": "hdr10", "HDR10+": "hdr10", "HLG": "hlg", "DV": "dv", "DV+HDR": "dvhdr" };
const CODEC_ARG = { "H.264": "h264", "H.265": "h265", "AV1": "av1", "VP9": "vp9" };

// The -al / -sl the page opened with (the Settings defaults): languages from these that
// a checked episode doesn't offer at all stay in the command - another season may have
// them (a new episode often doesn't have every dub yet), and vinetrimmer just skips
// languages a title doesn't have.
let preferredLangs = { alang: "", slang: "" };

function primaryLang(tag) {
  try {
    return new Intl.Locale(tag).language;  // "spa" / "es-ES" / "es-419" -> "es"
  } catch (e) {
    return String(tag).toLowerCase();
  }
}

function keepUnoffered(preferred, offered) {
  const have = new Set(offered.map(primaryLang));
  return (preferred || "").split(",").map((x) => x.trim())
    .filter((x) => x && x !== "all" && x !== "orig" && !have.has(primaryLang(x)));
}

function initAvailability() {
  if (!document.getElementById("availability")) return;
  preferredLangs = {
    alang: (document.getElementById("opt_alang") || {}).value || "",
    slang: (document.getElementById("opt_slang") || {}).value || "",
  };
  document.getElementById("btn-check").addEventListener("click", startProbe);
  document.getElementById("btn-check-cancel").addEventListener("click", () => {
    if (probeId) fetch(`/api/probe/${probeId}/cancel`, { method: "POST" });
  });
  document.getElementById("probe-steps").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-probe-log]");
    if (!btn) return;
    const pre = document.querySelector("#probe-steps .check-log");
    if (!pre.hidden) {
      pre.hidden = true;
      btn.textContent = "Show error log";
      return;
    }
    fetch(`/api/probe/${encodeURIComponent(btn.dataset.probeLog)}/log`)
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "The log isn't available.");
        return r.text();
      })
      .then((text) => { pre.textContent = text; })
      .catch((err) => { pre.textContent = err.message; })
      .finally(() => {
        pre.hidden = false;
        btn.textContent = "Hide error log";
      });
  });
  document.getElementById("service").addEventListener("change", updateProbeModes);
  document.getElementById("btn-combos-all").addEventListener("click", () => {
    // Everything: every manifest, at 4K - a 4K manifest also lists 1080p.
    document.querySelectorAll("#netflix-check [data-combo]").forEach((cb) => (cb.checked = true));
    document.getElementById("check-quality").value = "2160";
    syncCheckToCommand();
  });
  document.getElementById("probe-mode").addEventListener("change", syncCheckToCommand);
  document.getElementById("check-quality").addEventListener("change", syncCheckToCommand);
  document.getElementById("btn-combos-none").addEventListener("click", () => {
    document.querySelectorAll("#netflix-check [data-combo]").forEach((cb) => (cb.checked = false));
  });
  updateProbeModes();
}

// Services where H.264 tops out lower than H.265 - worth checking both.
const PROBE_MODE_WARNINGS = {
  HBOMax: "HBO Max often has 1080p only on H.265, while H.264 can stop at 720p. Check H.265 or Both before you choose H.264.",
  Max: "HBO Max often has 1080p only on H.265, while H.264 can stop at 720p. Check H.265 or Both before you choose H.264.",
};

const CHECK_QUALITY_LABELS = {
  Netflix: { 1080: "1080p with Widevine (-drm widevine)", 2160: "4K with PlayReady (-drm playready), also shows 1080p",
    "2160fp": "4K with FairPlay (-drm fairplay, Safari), also shows 1080p" },
  Amazon: { 1080: "1080p (HD manifest)", 2160: "4K (UHD manifest, H.265 only), also shows 1080p" },
};

// Netflix gets its own controls (combinations + max quality); everything else the
// H.265 / H.264 / both choice.
function updateProbeModes() {
  const service = document.getElementById("service").value;
  document.getElementById("netflix-check").hidden = service !== "Netflix";
  document.getElementById("generic-check").hidden = service === "Netflix";
  // Netflix and Amazon: 4K needs more (PlayReady keys, the UHD manifest), so the
  // check starts at 1080p. 4K stays one choice away.
  const labels = CHECK_QUALITY_LABELS[service];
  document.getElementById("check-quality-field").hidden = !labels;
  if (labels) {
    document.querySelectorAll("#check-quality option").forEach((o) => {
      if (labels[o.value]) o.textContent = labels[o.value];
      // Only Netflix has FairPlay.
      o.hidden = o.value === "2160fp" && service !== "Netflix";
    });
    const q = document.getElementById("check-quality");
    if (q.value === "2160fp" && service !== "Netflix") q.value = "2160";
  }
  const warn = document.getElementById("probe-mode-warning");
  warn.textContent = PROBE_MODE_WARNINGS[service] || "";
  warn.hidden = !PROBE_MODE_WARNINGS[service];
}

// extra: {extend, combos} to check more variants into the shown result, or
// {probe_mode: "keys"} for the key check (see startKeysCheck).
function startProbe(extra) {
  extra = extra && !(extra instanceof Event) ? extra : {};
  const msg = document.getElementById("probe-message");
  const data = collectFormData();
  delete data.meta;
  if (data.service === "Netflix") {
    data.probe_mode = "combos";
    data.combos = [...document.querySelectorAll("#netflix-check [data-combo]:checked")].map((cb) => cb.dataset.combo);
    data.check_quality = document.getElementById("check-quality").value;
  } else {
    data.probe_mode = document.getElementById("probe-mode").value;
    if (CHECK_QUALITY_LABELS[data.service]) data.check_quality = document.getElementById("check-quality").value;
  }
  // Checking a single variant afterwards stays on the episode the result is for.
  data.check_episode = extra.extend ? probeEpisode
    : (document.getElementById("check-episode").value || "").trim().toUpperCase();
  Object.assign(data, extra);
  msg.textContent = "";
  if (!data.service || !data.title) {
    msg.textContent = "Select a service and enter a link / ID first.";
    return;
  }
  if (data.service === "Netflix" && !data.combos.length) {
    msg.textContent = "Tick at least one codec / range combination to check.";
    return;
  }
  fetch(`/api/check-busy?service=${encodeURIComponent(data.service)}`).then((r) => r.json()).then(({ warn }) => {
    if (warn &&
        !confirm(`A ${data.service} download is running. Checking now means a second login/manifest request on the ` +
                 "same account at the same time, which puts it at higher risk.\n\nCheck anyway?\n\n" +
                 "(You can turn this message off in Settings.)")) return;
    fetch("/api/probe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    })
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.error || "Could not start the check");
        return body;
      })
      .then((p) => {
        probeId = p.id;
        if (!extra.extend) {
          probeTitle = data.title;
          probeEpisode = data.check_episode || "";
          probeResult = null;
          probeResultId = null;
          probeSel = null;
          keysState = null;
          document.getElementById("probe-result").innerHTML = "";
        }
        renderProbe(p);
        clearInterval(probeTimer);
        probeTimer = setInterval(pollProbe, 1500);
      })
      .catch((e) => { msg.textContent = e.message; });
  });
}

function pollProbe() {
  if (!probeId) return;
  fetch(`/api/probe/${probeId}`).then((r) => r.json()).then((p) => {
    renderProbe(p);
    if (p.status !== "running") clearInterval(probeTimer);
  });
}

const STEP_ICONS = { pending: "&middot;", running: "&#8987;", ok: "&#10003;", unavailable: "&#10007;", error: "!", cancelled: "&times;" };

function renderProbe(p) {
  const running = p.status === "running";
  document.getElementById("btn-check").disabled = running;
  document.getElementById("btn-check-cancel").hidden = !running;
  const warn = document.getElementById("probe-warning");
  warn.hidden = !(running && p.queue_busy);
  warn.textContent = `A ${p.service} download is running at the same time as this check. That's riskier for the account.`;
  document.getElementById("probe-steps").innerHTML = p.steps.map((s) => `
    <span class="probe-step probe-${s.status}" title="${escapeHtml(s.message || s.command || "")}">
      <span class="probe-icon">${STEP_ICONS[s.status] || ""}</span>${escapeHtml(s.label)}
      ${s.status === "unavailable" || s.status === "error" ? `<small>${escapeHtml(truncateMiddle(s.message || "", 70))}</small>` : ""}
    </span>`).join("") + (running ? `<span class="probe-checking">checking&hellip;</span>` : "");
  // Why a run came back empty, in full - the chips only fit a short snippet.
  const failed = p.steps.filter((s) => (s.status === "unavailable" || s.status === "error") && s.message);
  document.getElementById("probe-steps").insertAdjacentHTML("beforeend", failed.length && !running
    ? `<ul class="probe-reasons">${failed.map((s) => `<li><strong>${escapeHtml(s.label)}:</strong> ${escapeHtml(s.message)}</li>`).join("")}</ul>`
    : "");
  // The whole output behind those reasons: to read here, or to send to someone who helps.
  if (!running && p.steps.length && (failed.length || p.status === "failed")) {
    document.getElementById("probe-steps").insertAdjacentHTML("beforeend", `
      <div class="check-log-actions">
        <button type="button" class="chip" data-probe-log="${escapeHtml(p.id)}">Show error log</button>
        <a class="chip button-link" href="/api/probe/${encodeURIComponent(p.id)}/log?download=1" download
          title="Save the whole log as a text file, to send to someone who helps you. Emails, passwords and your user folder are taken out.">Download log</a>
      </div>
      <pre class="check-log" hidden></pre>`);
  }
  const msg = document.getElementById("probe-message");
  if (p.status === "failed") msg.textContent = p.error || "The check failed.";
  else if (p.status === "cancelled") msg.textContent = "Check cancelled.";
  else msg.textContent = "";
  if (p.status === "done" && p.result && p.id !== probeResultId) {
    // An extension (single variant checked afterwards) keeps what's already picked.
    const keep = probeSel && probeResult;
    probeResult = p.result;
    probeResultId = p.id;
    if (!keep) probeSel = initialSelection(p.result);
    rerenderProbe();
  }
}

// Netflix 4K: are the keys for what's picked already in the key vaults? Runs
// --keys --cache - vault lookups only, never a license request.
function startKeysCheck() {
  const data = collectFormData();
  delete data.meta;
  data.probe_mode = "keys";
  const label = [data.vcodec, data.range_, data.quality ? data.quality + "p" : "best"].filter(Boolean).join(" ");
  keysState = { status: "running", message: "Looking in the key vaults…", label };
  rerenderProbe();
  fetch("/api/probe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  })
    .then(async (r) => {
      const body = await r.json();
      if (!r.ok) throw new Error(body.error || "Could not start the key check");
      return body;
    })
    .then((p) => {
      keysProbeId = p.id;
      clearInterval(keysTimer);
      keysTimer = setInterval(pollKeys, 1500);
    })
    .catch((e) => {
      keysState = { status: "error", message: e.message, label };
      rerenderProbe();
    });
}

function pollKeys() {
  fetch(`/api/probe/${keysProbeId}`).then((r) => r.json()).then((p) => {
    if (p.status === "running") return;
    clearInterval(keysTimer);
    const label = keysState ? keysState.label : "";
    const keys = p.result && p.result.keys;
    if (p.status === "done" && keys && keys.complete) {
      keysState = { status: "ok", message: "All keys are in your vaults, so this downloads in 4K.", label };
    } else if (p.status === "done") {
      keysState = { status: "missing", label,
        message: (p.result && p.result.message) || "Not every key is in your vaults." };
    } else {
      keysState = { status: "error", label, message: p.error || "The key check failed." };
    }
    rerenderProbe();
  });
}

function langLabel(track) {
  return track.language + (track.name ? ` · ${track.name.replace(/\s*\[?Original\]?\s*/, "")}` : "");
}

function initialSelection(res) {
  const sel = { vcodec: null, range: null, quality: null, audio: {}, subs: {}, drm: null };
  const defaults = res.default_selected || { audio: [], subtitles: [], video: [] };
  // Audio: one slot per language; vinetrimmer's own default choice (made with the
  // -al from the form) decides which are on, and "best" = leave it to vinetrimmer.
  res.audio.filter((a) => !a.descriptive).forEach((a) => {
    if (!sel.audio[a.language]) sel.audio[a.language] = { on: false, pick: null };
    if (defaults.audio.includes(a.id)) sel.audio[a.language].on = true;
  });
  res.subtitles.forEach((s) => {
    if (!sel.subs[s.language]) sel.subs[s.language] = { on: false };
    if (defaults.subtitles.includes(s.id)) sel.subs[s.language].on = true;
  });
  // Video: preselect what the form already asks for, if it exists.
  const vEl = document.getElementById("opt_vcodec");
  const rEl = document.getElementById("opt_range_");
  sel.vcodec = vEl && vEl.value ? vEl.value : null;
  sel.range = rEl && rEl.value ? rEl.value : null;
  // Outside Netflix (where a codec may just not have been checked) a codec or range
  // the title doesn't have mustn't stay in the command: AV1 left over from a Netflix
  // download, say, on a title that only has H.265.
  if (!res.checked && Object.keys(res.matrix || {}).length) {
    const codecName = (vc) => Object.keys(CODEC_ARG).find((k) => CODEC_ARG[k] === vc);
    if (!sel.vcodec || !res.matrix[codecName(sel.vcodec)]) {
      const best = Object.keys(CODEC_ARG).filter((k) => res.matrix[k]).sort((a, b) =>
        ["H.265", "AV1", "VP9", "H.264"].indexOf(a) - ["H.265", "AV1", "VP9", "H.264"].indexOf(b))[0];
      sel.vcodec = best ? CODEC_ARG[best] : sel.vcodec;
    }
    if (sel.range && !rangeOffered(res.matrix[codecName(sel.vcodec)] || {}, sel.range)) sel.range = null;
  }
  if (res.quality && document.getElementById("service").value === "Netflix") {
    sel.drm = res.drm === "fairplay" ? "fairplay" : res.quality === "1080" ? "widevine" : "playready";
  }
  return sel;
}

// Whether a codec's row of the matrix has what -r asks for.
function rangeOffered(row, rg) {
  const has = (r) => !!row[r];
  if (rg === "sdr") return has("SDR");
  if (rg === "hdr10") return has("HDR10") || has("HDR10+");
  if (rg === "dv") return has("DV") || has("DV+HDR");
  if (rg === "hybrid") return (has("HDR10") || has("HDR10+")) && (has("DV") || has("DV+HDR"));
  return RANGE_ORDER.some((r) => RANGE_ARG[r] === rg && has(r));
}

function videoHeights(codec, ranges) {
  const hs = new Set(probeResult.video.filter((v) => v.codec === codec && ranges.includes(v.range)).map((v) => v.height));
  return [...hs].sort((a, b) => b - a);
}

function parseWanted(value) {
  const m = String(value || "").trim().match(/^S(\d+)(?:E(\d+))?$/i);
  return m ? { season: Number(m[1]), episode: m[2] ? Number(m[2]) : null } : null;
}

function formatKbps(kb) {
  return kb >= 1000 ? `${(kb / 1000).toFixed(1)} Mb/s` : `${kb} kb/s`;
}

function formatSize(bytes) {
  return bytes ? formatBytes(bytes) : "";
}

// Netflix: which ranges each codec can have, and how to show one that has no tracks
// in the result: inferred SDR, checked-but-not-available, or not checked yet.
const NETFLIX_VALID = { "H.264": ["SDR"], "H.265": ["SDR", "HDR10", "DV"], "AV1": ["SDR", "HDR10+"], "VP9": ["SDR", "HDR10"] };

function netflixCell(res, codec, range) {
  if (!NETFLIX_VALID[codec] || !NETFLIX_VALID[codec].includes(range)) return `<td class="avail-na">&middot;</td>`;
  const vc = CODEC_ARG[codec];
  const rg = RANGE_ARG[range];
  const combo = `${vc}:${rg}`;
  const checkLink = `<span class="link-button" role="button" data-check-combo="${combo}">check</span>`;
  if ((res.assumed || []).some((a) => a.codec === codec && a.range === range)) {
    const active = probeSel.vcodec === vc && probeSel.range === rg ? " active" : "";
    return `<td><button type="button" class="avail-cell assumed${active}" data-vcodec="${vc}" data-range="${rg}"
      title="HDR or DV was found, so SDR exists too. Its resolution and bitrate weren't checked.">
      available<small>not checked &middot; ${checkLink}</small></button></td>`;
  }
  const run = (res.checked || []).find((c) => c.vcodec === vc && c.range === rg);
  if (run && (run.status === "unavailable" || run.status === "error")) {
    return `<td class="avail-no">&#10007; not available</td>`;
  }
  return `<td class="avail-unchecked">not checked<br>${checkLink}</td>`;
}

function renderProbeResult() {
  const res = probeResult;
  const t = res.title;
  const service = document.getElementById("service").value;
  const isShow = t.type === "TV" || t.season;
  const seasonNums = Object.keys(res.seasons || {}).sort((a, b) => a - b);
  const pad = (n) => String(n).padStart(2, "0");
  const seasons = seasonNums.length
    ? `${seasonNums.length} season${seasonNums.length === 1 ? "" : "s"} · ${res.titles_total} episodes`
    : "";
  const perSeason = seasonNums.map((n) => `<span class="season-count">S${pad(n)}: ${res.seasons[n]}</span>`).join("");
  const episode = isShow && t.season ? `S${pad(t.season)}E${pad(t.episode)}` : "";
  // Season / episode pickers, filled from what the check found. They set the episode
  // to check and the -w (wanted) field the download uses.
  const wantedNow = parseWanted((document.getElementById("opt_wanted") || {}).value);
  const checkedNow = parseWanted(probeEpisode) || { season: null, episode: null };
  const pickSeason = wantedNow ? wantedNow.season : checkedNow.season;
  const pickEpisode = wantedNow ? wantedNow.episode : checkedNow.episode;
  const recheck = isShow ? `
        <div class="recheck">
          <span class="hint">Pick a season / episode. It's also what gets downloaded (-w), and dubs/subs can differ per season:</span>
          <div class="recheck-row">
            <label>Season
              <select id="pick-season">
                <option value="">All seasons</option>
                ${seasonNums.map((n) => `<option value="${n}"${Number(n) === pickSeason ? " selected" : ""}>S${pad(n)} (${res.seasons[n]} eps)</option>`).join("")}
              </select></label>
            <label>Episode
              <select id="pick-episode"${pickSeason ? "" : " disabled"}>
                <option value="">${pickSeason ? "All episodes" : "(pick a season first)"}</option>
                ${pickSeason ? Array.from({ length: Math.max(Number(res.seasons[pickSeason]) || 0, pickEpisode || 0) }, (_, i) => i + 1)
                  .map((n) => `<option value="${n}"${n === pickEpisode ? " selected" : ""}>E${pad(n)}</option>`).join("") : ""}
              </select></label>
            <button type="button" class="chip" data-recheck="1">Check this episode</button>
          </div>
        </div>` : "";

  const head = `
    <div class="avail-head">
      ${res.poster ? `<img class="avail-poster" src="${escapeHtml(res.poster)}" alt="">` : ""}
      <div>
        <div class="avail-title">${escapeHtml(t.name || "")}${t.year ? ` <span class="job-year">(${t.year})</span>` : ""}${
          episode ? ` <span class="avail-episode">&middot; ${episode}${t.episode_name ? `: ${escapeHtml(t.episode_name)}` : ""}</span>` : ""}</div>
        <div class="hint">${escapeHtml([isShow ? "Show" : "Movie", seasons].filter(Boolean).join(" · "))}</div>
        ${perSeason ? `<div class="season-counts">${perSeason}</div>` : ""}
        ${recheck}
        ${forcedOptionFlags().length ? `<div class="hint">Checked with ${forcedOptionFlags().map((f) => `<code>${escapeHtml(f)}</code>`).join(" ")}. These are ticked below for the download too.</div>` : ""}
      </div>
    </div>`;

  // ---- video matrix ----
  const netflix = service === "Netflix" && res.checked;
  const codecOrder = (a, b) => Object.keys(CODEC_ARG).indexOf(a) - Object.keys(CODEC_ARG).indexOf(b);
  const codecs = netflix ? Object.keys(NETFLIX_VALID)
    : Object.keys(res.matrix).sort(codecOrder);
  const ranges = RANGE_ORDER.filter((r) => codecs.some((c) => (res.matrix[c] || {})[r]) ||
    (netflix && codecs.some((c) => NETFLIX_VALID[c].includes(r))));
  const cell = (codec, range) => {
    const c = (res.matrix[codec] || {})[range];
    if (!c) return netflix ? netflixCell(res, codec, range) : `<td class="avail-na">&middot;</td>`;
    const vc = CODEC_ARG[codec] || codec.toLowerCase();
    const rg = RANGE_ARG[range];
    const active = probeSel.vcodec === vc && probeSel.range === rg ? " active" : "";
    return `<td><button type="button" class="avail-cell${active}" data-vcodec="${vc}" data-range="${rg}">
      ${c.max_height}p<small>${formatKbps(c.max_bitrate)}</small></button></td>`;
  };
  const combos = [];
  codecs.forEach((codec) => {
    const m = res.matrix[codec] || {};
    const vc = CODEC_ARG[codec] || codec.toLowerCase();
    if (m["HDR10"] && (m["DV"] || m["DV+HDR"])) combos.push({ vc, rg: "hybrid", label: `${codec} Hybrid (HDR10 + DV)` });
  });
  if (service === "Netflix" && res.matrix["AV1"] && res.matrix["AV1"]["HDR10+"] &&
      res.matrix["H.265"] && res.matrix["H.265"]["DV"]) {
    combos.push({ vc: "av1", rg: "hybridplus", label: "AV1 Hybrid+ (HDR10+ with DV from H.265)" });
  }
  const comboHtml = combos.length ? `<div class="avail-chips"><span class="hint">Combined:</span>${combos.map((c) =>
    `<button type="button" class="chip${probeSel.vcodec === c.vc && probeSel.range === c.rg ? " active" : ""}" data-vcodec="${c.vc}" data-range="${c.rg}">${escapeHtml(c.label)}</button>`).join("")}</div>` : "";

  let av1Question = "";
  if (service === "Netflix" && probeSel.vcodec === "av1" && ["hdr10", "hybridplus"].includes(probeSel.range) &&
      combos.some((c) => c.rg === "hybridplus")) {
    av1Question = `<div class="avail-question">AV1 HDR: plain <strong>HDR10+</strong>, or <strong>Hybrid+</strong> (adds the DV layer from the H.265 stream)?
      <button type="button" class="chip${probeSel.range === "hdr10" ? " active" : ""}" data-vcodec="av1" data-range="hdr10">HDR10+</button>
      <button type="button" class="chip${probeSel.range === "hybridplus" ? " active" : ""}" data-vcodec="av1" data-range="hybridplus">Hybrid+</button></div>`;
  }

  let resRow = "";
  if (probeSel.vcodec && probeSel.range) {
    const codec = Object.keys(CODEC_ARG).find((k) => CODEC_ARG[k] === probeSel.vcodec);
    const rangesFor = probeSel.range.startsWith("hybrid") ? ["HDR10", "HDR10+"]
      : RANGE_ORDER.filter((r) => RANGE_ARG[r] === probeSel.range);
    let heights = codec ? videoHeights(codec, rangesFor) : [];
    if (service === "Netflix" && probeSel.drm === "widevine") heights = heights.filter((h) => h <= 1080);
    if (heights.length) {
      resRow = `<div class="avail-chips"><span class="hint">Resolution:</span>
        <button type="button" class="chip${!probeSel.quality ? " active" : ""}" data-quality="">Best</button>
        ${heights.map((h) => `<button type="button" class="chip${String(probeSel.quality) === String(h) ? " active" : ""}" data-quality="${h}">${h}p</button>`).join("")}</div>`;
    }
  }

  const hasUHD = probeResult.video.some((v) => v.height >= 2160);
  let drm = "";
  if (service === "Netflix") {
    const drmEl = document.querySelector('[name="svc__drm_system"]');
    const current = probeSel.drm ? probeSel.drm : drmEl ? drmEl.value || drmEl.dataset.default || "" : "";
    const drmDefault = drmEl ? drmEl.dataset.default : "";
    const ks = keysState;
    const keysLine = ks ? `<span class="keys-status keys-${ks.status}">${ks.status === "ok" ? "&#10003; " : ks.status === "running" ? "&#8987; " : "&#10007; "}${escapeHtml(ks.message)}${ks.label ? ` <small>(${escapeHtml(ks.label)})</small>` : ""}</span>` : "";
    drm = `<h4>DRM</h4>
      <div class="avail-chips">
        <button type="button" class="chip${current !== "widevine" && current !== "fairplay" ? " active" : ""}" data-drm="playready">PlayReady${drmDefault === "playready" ? " (default)" : ""}, up to 4K</button>
        <button type="button" class="chip${current === "fairplay" ? " active" : ""}" data-drm="fairplay">FairPlay${drmDefault === "fairplay" ? " (default)" : ""}, up to 4K</button>
        <button type="button" class="chip${current === "widevine" ? " active" : ""}" data-drm="widevine">Widevine${drmDefault === "widevine" ? " (default)" : ""}, up to 1080p</button>
      </div>
      ${current === "widevine"
        ? `<p class="hint ok">Widevine gets its keys from the CDM, so this always works, up to 1080p.</p>`
        : current === "fairplay"
        ? `<p class="hint warn">FairPlay is experimental. It identifies as <strong>Safari</strong> (device type and ESN are set by the
            Netflix script itself, so there is nothing to pick) and Netflix currently serves up to 4K to it, but nobody knows
            for how long. The keys come from a real license request, so there is no vault shortcut: this works with your
            Netflix cookies. The FairPlay check and download use the Safari manifest, so tracks can differ from Widevine's.</p>`
        : `<p class="hint warn">4K is still a work in progress. The tool can't get 4K keys by itself, so a PlayReady download
            only works if the keys are already in your key vaults. For now, ask the owner of the program for the keys
            and add them under <a href="/settings#vaults">Settings → Key vaults → Add keys</a>, or use Widevine for 1080p.</p>
          <div class="avail-chips">
            <button type="button" class="chip" data-check-keys="1"${ks && ks.status === "running" ? " disabled" : ""}>Check keys for this selection</button>
            ${keysLine}
          </div>
          <p class="hint">Runs <code>--keys --cache</code> for the codec / range / resolution picked above: it only looks in
            your key vaults and never sends a license request.</p>`}`;
  } else if (hasUHD) {
    drm = "";
  }

  const videoHtml = codecs.length ? `
    <h4>Video</h4>
    <table class="avail-matrix">
      <thead><tr><th>Codec</th>${ranges.map((r) => `<th>${r}</th>`).join("")}</tr></thead>
      <tbody>${codecs.map((c) => `<tr><th>${escapeHtml(c)}</th>${ranges.map((r) => cell(c, r)).join("")}</tr>`).join("")}</tbody>
    </table>
    <p class="hint">Highest resolution and bitrate per codec and range. Click one to use it.</p>
    ${comboHtml}${av1Question}${resRow}` : `<h4>Video</h4><p class="hint">No video tracks reported.</p>`;

  // ---- audio slots ----
  const audioByLang = {};
  res.audio.filter((a) => !a.descriptive).forEach((a) => (audioByLang[a.language] = audioByLang[a.language] || []).push(a));
  const audioLangs = Object.keys(audioByLang);
  const audioOn = audioLangs.filter((l) => probeSel.audio[l] && probeSel.audio[l].on).length;
  const audioHtml = `
    <h4>Audio <span class="hint">(${audioLangs.length} language${audioLangs.length === 1 ? "" : "s"}, ${audioOn} selected)</span></h4>
    <div class="slots">${audioLangs.map((lang) => {
      const st = probeSel.audio[lang];
      const variants = audioByLang[lang].slice().sort((a, b) => b.bitrate - a.bitrate);
      const picked = variants.find((v) => v.id === st.pick);
      const first = variants[0];
      const summary = picked ? `${picked.codec} ${picked.atmos ? "Atmos" : picked.channels || ""} · ${picked.bitrate} kb/s`
        : `Best (${first.codec} ${first.atmos ? "Atmos" : first.channels || ""})`;
      return `
      <details class="slot${st.on ? " on" : ""}" data-lang="${escapeHtml(lang)}">
        <summary>
          <input type="checkbox" class="slot-toggle" data-audio-lang="${escapeHtml(lang)}"${st.on ? " checked" : ""}>
          <span class="slot-lang">${escapeHtml(langLabel(first))}${first.original ? ' <span class="badge">Original</span>' : ""}</span>
          <span class="slot-pick">${escapeHtml(summary)}</span>
        </summary>
        <div class="slot-variants">
          <label><input type="radio" name="pick-${escapeHtml(lang)}" data-audio-pick="${escapeHtml(lang)}" value=""${!st.pick ? " checked" : ""}> Best (vinetrimmer's normal choice)</label>
          ${variants.map((v) => `<label><input type="radio" name="pick-${escapeHtml(lang)}" data-audio-pick="${escapeHtml(lang)}" value="${escapeHtml(v.id)}"${st.pick === v.id ? " checked" : ""}>
            ${escapeHtml(v.codec)} · ${escapeHtml(v.atmos ? "Atmos " + (v.channels || "") : v.channels || "?")} · ${v.bitrate} kb/s${v.size ? ` · ${formatSize(v.size)}` : ""}</label>`).join("")}
        </div>
      </details>`;
    }).join("")}</div>`;

  // ---- subtitles ----
  const subsByLang = {};
  res.subtitles.forEach((s) => (subsByLang[s.language] = subsByLang[s.language] || []).push(s));
  const subLangs = Object.keys(subsByLang);
  const subsOn = subLangs.filter((l) => probeSel.subs[l].on).length;
  const subsHtml = `
    <h4>Subtitles <span class="hint">(${subLangs.length} language${subLangs.length === 1 ? "" : "s"}, ${subsOn} selected)</span>
      <button type="button" class="link-button" data-subs-all="1">all</button>
      <button type="button" class="link-button" data-subs-all="0">none</button></h4>
    <div class="avail-chips">${subLangs.map((lang) => {
      const kinds = subsByLang[lang].map((s) => s.forced ? "Forced" : s.sdh ? "SDH" : s.cc ? "CC" : "Full");
      return `<button type="button" class="chip${probeSel.subs[lang].on ? " active" : ""}" data-sub-lang="${escapeHtml(lang)}"
        title="${escapeHtml(subsByLang[lang].map((s) => s.name || s.codec).join(", "))}">${escapeHtml(lang)} <small>${escapeHtml([...new Set(kinds)].join(", "))}</small></button>`;
    }).join("")}</div>`;

  const box = document.getElementById("probe-result");
  box.innerHTML = head + videoHtml + drm + audioHtml + subsHtml;
  bindProbeResult(box);
}

function bindProbeResult(box) {
  box.querySelectorAll("[data-vcodec]").forEach((b) => b.addEventListener("click", () => {
    probeSel.vcodec = b.dataset.vcodec;
    probeSel.range = b.dataset.range;
    probeSel.quality = null;
    rerenderProbe();
  }));
  box.querySelectorAll("[data-quality]").forEach((b) => b.addEventListener("click", () => {
    probeSel.quality = b.dataset.quality || null;
    rerenderProbe();
  }));
  box.querySelectorAll("[data-drm]").forEach((b) => b.addEventListener("click", () => {
    probeSel.drm = b.dataset.drm;
    rerenderProbe();
  }));
  box.querySelectorAll("[data-check-combo]").forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();
    startProbe({ extend: probeResultId, combos: [b.dataset.checkCombo] });
  }));
  box.querySelectorAll("[data-check-keys]").forEach((b) => b.addEventListener("click", startKeysCheck));
  const seasonSel = box.querySelector("#pick-season");
  const episodeSel = box.querySelector("#pick-episode");
  const pickedWanted = () => {
    if (!seasonSel || !seasonSel.value) return "";
    const pad = (n) => String(n).padStart(2, "0");
    return `S${pad(seasonSel.value)}${episodeSel && episodeSel.value ? `E${pad(episodeSel.value)}` : ""}`;
  };
  const applyPicked = () => {
    // The download follows the pick; an unfinished pick (nothing) leaves -w alone
    // only when it holds a range this picker can't show.
    setField("opt_wanted", pickedWanted());
    schedulePreview();
    saveDownloadStateSoon();
  };
  if (seasonSel) seasonSel.addEventListener("change", () => {
    if (episodeSel) episodeSel.value = "";
    applyPicked();
    rerenderProbe();
  });
  if (episodeSel) episodeSel.addEventListener("change", applyPicked);
  box.querySelectorAll("[data-recheck]").forEach((b) => b.addEventListener("click", () => {
    document.getElementById("check-episode").value = pickedWanted();
    startProbe();
  }));
  box.querySelectorAll("[data-audio-lang]").forEach((cb) => {
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => {
      probeSel.audio[cb.dataset.audioLang].on = cb.checked;
      rerenderProbe(true);
    });
  });
  box.querySelectorAll("[data-audio-pick]").forEach((r) => r.addEventListener("change", () => {
    const st = probeSel.audio[r.dataset.audioPick];
    st.pick = r.value || null;
    if (st.pick) st.on = true;
    rerenderProbe(true);
  }));
  box.querySelectorAll("[data-sub-lang]").forEach((b) => b.addEventListener("click", () => {
    const st = probeSel.subs[b.dataset.subLang];
    st.on = !st.on;
    rerenderProbe();
  }));
  box.querySelectorAll("[data-subs-all]").forEach((b) => b.addEventListener("click", () => {
    Object.values(probeSel.subs).forEach((st) => (st.on = b.dataset.subsAll === "1"));
    rerenderProbe();
  }));
}

// Re-render, keeping open audio slots open.
function rerenderProbe() {
  const open = [...document.querySelectorAll("#probe-result details.slot[open]")].map((d) => d.dataset.lang);
  renderProbeResult();
  open.forEach((lang) => {
    const d = document.querySelector(`#probe-result details.slot[data-lang="${CSS.escape(lang)}"]`);
    if (d) d.open = true;
  });
  applyProbeSelection();
}

// "--tier-unlimits", "--imax", ... for the forced service options, from the labels the
// service options are rendered with ("-tu/--tier-unlimits — ...").
function forcedOptionFlags() {
  return Object.keys((probeResult && probeResult.forced_options) || {}).map((name) => {
    const el = document.querySelector(`#download-form [name="${CSS.escape(name)}"]`);
    const label = el && el.closest("label") ? el.closest("label").textContent : "";
    const m = label.match(/--[\w-]+/);
    return m ? m[0] : name.replace(/^svc__/, "--").replace(/_/g, "-");
  });
}

function setField(id, value) {
  const el = document.getElementById(id);
  if (el) el.value = value ?? "";
}

// Netflix -drm, always written out: which one the Netflix script uses by default has
// changed before (now Widevine), and a 4K download needs PlayReady. The service's
// choice list leaves out its default, which then stays "(default: ...)".
function setDrm(drm) {
  const el = document.querySelector('#download-form [name="svc__drm_system"]');
  if (!el) return;
  el.value = [...el.options].some((o) => o.value === drm) ? drm : "";
}

// The check's own choices decide the command too, as soon as they're made, not only
// after a check: H.265 / H.264 picks -v, and Netflix's max quality picks -drm.
function syncCheckToCommand() {
  if (!document.getElementById("availability")) return;
  const service = document.getElementById("service").value;
  if (!service) return;
  if (service === "Netflix") {
    const cq = document.getElementById("check-quality").value;
    setDrm(cq === "2160fp" ? "fairplay" : cq === "1080" ? "widevine" : "playready");
  } else {
    setField("opt_vcodec", document.getElementById("probe-mode").value === "h264" ? "h264" : "h265");
    updateRangeGating();
  }
  schedulePreview();
  saveDownloadStateSoon();
}

function applyProbeSelection() {
  if (!probeResult || !probeSel) return;
  saveDownloadStateSoon();
  if (probeSel.vcodec) {
    setField("opt_vcodec", probeSel.vcodec);
    updateRangeGating();
    setField("opt_range_", probeSel.range || "");
  }
  // Amazon only asks for its 4K (UHD) manifest with -q above 1080, so "Best" after a
  // 4K check has to say so.
  let quality = probeSel.quality || "";
  if (!quality && document.getElementById("service").value === "Amazon" && probeResult.quality === "2160") {
    const top = Math.max(0, ...probeResult.video.filter((v) => v.codec === "H.265").map((v) => v.height || 0));
    if (probeSel.vcodec === "h265" && top > 1080) quality = String(top);
  }
  setField("opt_quality", quality);

  const langs = Object.keys(probeSel.audio).filter((l) => probeSel.audio[l].on);
  const keptAudio = keepUnoffered(preferredLangs.alang, Object.keys(probeSel.audio));
  if (langs.length || keptAudio.length) setField("opt_alang", [...langs, ...keptAudio].join(","));
  const picks = langs.filter((l) => probeSel.audio[l].pick).map((l) => {
    const v = probeResult.audio.find((a) => a.id === probeSel.audio[l].pick);
    if (!v) return null;
    // "16/JOC" would clash with the "/" separator - Atmos is picked by name instead.
    const ch = v.atmos ? "atmos" : v.channels || "";
    return `${l}=${v.codec}/${ch}/${v.bitrate}`;
  }).filter(Boolean);
  setField("opt_audio_pick", picks.join(","));

  const subLangs = Object.keys(probeSel.subs);
  const subsOn = subLangs.filter((l) => probeSel.subs[l].on);
  const noSubs = document.getElementById("opt_no_subs");
  // Only when there were subtitles to choose from and all were unticked.
  if (noSubs && subLangs.length) noSubs.checked = subsOn.length === 0;
  const keptSubs = keepUnoffered(preferredLangs.slang, subLangs);
  if (subsOn.length && subsOn.length === subLangs.length && !keptSubs.length) setField("opt_slang", "all");
  else if (subsOn.length || keptSubs.length) setField("opt_slang", [...subsOn, ...keptSubs].join(","));

  // Service options the check always uses (e.g. Disney+ --tier-unlimits --imax), so
  // the download gets the same manifest that was checked.
  Object.entries(probeResult.forced_options || {}).forEach(([name, value]) => {
    const el = document.querySelector(`#download-form [name="${CSS.escape(name)}"]`);
    if (el && el.type === "checkbox") el.checked = !!value;
  });

  if (probeSel.drm) setDrm(probeSel.drm);
  schedulePreview();
}

// The check's name/year/poster go along with the job (queue + console), as long as
// the Title field still holds what was checked.
function probeMeta() {
  const title = (document.getElementById("title").value || "").trim();
  const prefill = prefillMeta && prefillMeta.title.trim() === title ? prefillMeta : null;
  if (probeResult && title === (probeTitle || "").trim()) {
    return {
      name: probeResult.title.name, year: probeResult.title.year,
      poster: probeResult.poster || (prefill && prefill.poster) || null,
    };
  }
  return prefill && prefill.name ? { name: prefill.name, year: prefill.year, poster: prefill.poster } : null;
}

function pinFromForm() {
  const data = collectFormData();
  const msg = document.getElementById("form-message");
  if (!data.service || !data.title) {
    msg.textContent = "Select a service and enter a link / ID first.";
    return;
  }
  fetch("/api/pins", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) })
    .then(async (r) => {
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.error || "Couldn't pin (restart the web UI if it was just updated).");
      msg.textContent = "Pinned. The first check is in the queue, and you find all pinned shows on the Queue tab.";
    })
    .catch((e) => { msg.textContent = e.message; });
}

/* ---------------- Queue page ---------------- */

function initQueuePage() {
  refreshJobs();
  setInterval(refreshJobs, 2000);
  fetch("/api/vpn")
    .then((r) => (r.ok ? r.json() : null))
    .then((state) => { queueVpn = state; refreshPins(); })
    .catch(() => {});
  refreshPins();
  setInterval(refreshPins, 5000);
  document.getElementById("job-table-body").addEventListener("click", onJobTableClick);
  initJobEdit();
  document.getElementById("pin-list").addEventListener("click", onPinAction);
  document.getElementById("pin-list").addEventListener("change", onPinAction);
  document.getElementById("btn-start-queue").addEventListener("click", () => {
    fetch("/api/jobs/start_queue", { method: "POST" }).then(refreshJobs);
  });
  const pauseBtn = document.getElementById("btn-pause-queue");
  if (pauseBtn) {
    pauseBtn.addEventListener("click", () => {
      fetch("/api/jobs/pause_queue", { method: "POST" })
        .then((r) => {
          if (!r.ok) throw new Error();
          return r.json();
        })
        .then(showQueueState)
        .catch(() => alert("Restart the web UI to use Pause (it was just added)."));
    });
  }
  document.getElementById("btn-clear-finished").addEventListener("click", () => {
    fetch("/api/jobs/clear_finished", { method: "POST" }).then(refreshJobs);
  });
  const clearFailed = document.getElementById("btn-clear-failed");
  if (clearFailed) {
    clearFailed.addEventListener("click", () => {
      if (!confirm("Remove all failed and cancelled downloads from the list? You can't retry them afterwards.")) return;
      fetch("/api/jobs/clear_failed", { method: "POST" }).then(refreshJobs);
    });
  }
}

const QUEUE_STATE_TEXT = {
  running: (n) => `Running${n ? `, ${n} more in the queue` : ""}.`,
  pausing: (n) => `Pausing: the current download finishes, then the queue stops${n ? ` (${n} waiting)` : ""}. Press <strong>Start Queue</strong> to keep going instead.`,
  paused: (n) => `Paused, ${n} waiting. Press <strong>Start Queue</strong> (or Download Now on the Download page) to continue.`,
  idle: () => "",
};

function showQueueState(s) {
  const el = document.getElementById("queue-state");
  const pauseBtn = document.getElementById("btn-pause-queue");
  if (s && s.state) lastQueueState = s;
  if (!el || !s || !s.state) return;
  const text = (QUEUE_STATE_TEXT[s.state] || (() => ""))(s.pending);
  el.innerHTML = text;
  el.className = `queue-state queue-state-${s.state}`;
  el.hidden = !text;
  if (pauseBtn) pauseBtn.disabled = s.state !== "running";
}

function refreshQueueState() {
  fetch("/api/queue/state")
    .then((r) => (r.ok ? r.json() : null))
    .then(showQueueState)
    .catch(() => {});
}

function pinJob(jobId) {
  return fetch("/api/pins", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ job_id: jobId }) })
    .then(async (r) => {
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.error || "Couldn't pin (restart the web UI if it was just updated).");
      return body;
    })
    .catch((e) => alert(e.message));
}

function whenText(ts) {
  if (!ts) return "";
  const diff = ts * 1000 - Date.now();
  const d = new Date(ts * 1000);
  const day = d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  const time = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  if (diff <= 0) return "due now";
  const h = Math.round(diff / 3600000);
  return `${day} ${time}${h < 48 ? ` (in ${h < 1 ? "<1" : h} h)` : ""}`;
}

// hours (0 = manual only: never checked automatically, only with "Check now").
const PIN_INTERVALS = [[0, "manual only"], [1, "every hour"], [3, "every 3 h"], [6, "every 6 h"], [12, "every 12 h"],
  [24, "every day"], [48, "every 2 days"], [72, "every 3 days"], [168, "every week"], [336, "every 2 weeks"], [720, "every month"]];
const PIN_UNIT_HOURS = { hours: 1, days: 24, weeks: 168, months: 720 };
let customPinId = null;  // the pin whose "custom interval" editor is open
let queueVpn = null;  // /api/vpn, for the route choice of pinned shows

function pinRouteSelect(pin) {
  const countries = queueVpn && queueVpn.ready ? [...queueVpn.countries] : [];
  if (pin.vpn && !countries.some((c) => c.code === pin.vpn)) {
    countries.unshift({ code: pin.vpn, name: countryName(pin.vpn) });
  }
  if (!countries.length) return "";
  const options = [`<option value="">own connection</option>`].concat(countries.map((c) =>
    `<option value="${c.code}"${c.code === pin.vpn ? " selected" : ""}>VPN: ${escapeHtml(c.name)}</option>`));
  return `<label class="hint">route <select data-pin-vpn="${pin.id}">${options.join("")}</select></label>`;
}

function intervalLabel(h) {
  const preset = PIN_INTERVALS.find(([v]) => v === h);
  if (preset) return preset[1];
  for (const [unit, size] of [["month", 720], ["week", 168], ["day", 24]]) {
    if (h % size === 0) return `every ${h / size} ${unit}s`;
  }
  return `every ${h} hours`;
}

// True while text inside el is selected (or a field in it has focus): the page must
// not rebuild it then, or the selection / typing is lost.
function userIsInside(el) {
  const sel = window.getSelection();
  if (sel && !sel.isCollapsed && sel.rangeCount && (el.contains(sel.anchorNode) || el.contains(sel.focusNode))) return true;
  return el.contains(document.activeElement) && /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName);
}

// Replace a container's content only when it changed.
function setHtmlIfChanged(el, html) {
  if (el.dataset.html === html) return;
  el.dataset.html = html;
  el.innerHTML = html;
}

function refreshPins() {
  const list = document.getElementById("pin-list");
  if (userIsInside(list)) return;
  fetch("/api/pins")
    .then((r) => (r.ok ? r.json() : []))
    .then((pins) => {
      if (userIsInside(list)) return;
      const section = document.getElementById("pins");
      section.hidden = !pins.length;
      setHtmlIfChanged(list, pins.map((p) => {
        const air = p.air && p.air.next
          ? `On TV: S${String(p.air.next.season).padStart(2, "0")}E${String(p.air.next.number).padStart(2, "0")}${p.air.next.name ? ` &ldquo;${escapeHtml(p.air.next.name)}&rdquo;` : ""} &middot; ${whenText(p.air.next.airstamp_ts)}`
          : p.air && p.air.status === "Ended" ? "TVmaze: the show has ended" : "";
        const busy = p.active_job ? `<span class="status status-${p.active_job.status}">${p.active_job.status}</span>` : "";
        const known = PIN_INTERVALS.some(([h]) => h === p.interval_hours);
        const intervals = PIN_INTERVALS.map(([h, label]) =>
          `<option value="${h}"${h === p.interval_hours ? " selected" : ""}>${label}</option>`).join("") +
          (known ? "" : `<option value="${p.interval_hours}" selected>${intervalLabel(p.interval_hours)}</option>`) +
          `<option value="custom">custom&hellip;</option>`;
        const customEditor = customPinId === p.id ? `
          <span class="pin-custom">every
            <input type="number" min="1" max="999" value="3" data-pin-custom-n>
            <select data-pin-custom-unit>${Object.keys(PIN_UNIT_HOURS).map((u) => `<option value="${u}"${u === "days" ? " selected" : ""}>${u}</option>`).join("")}</select>
            <button type="button" data-pin-custom-set="${p.id}">Set</button>
            <button type="button" data-pin-custom-cancel="${p.id}">&times;</button>
          </span>` : "";
        const nextCheck = p.interval_hours === 0
          ? (p.active_job ? "" : ` &middot; automatic checks off, press Check now`)
          : p.next_check_at && !p.active_job ? ` &middot; next check ${whenText(p.next_check_at)}` : "";
        return `
          <div class="pin-card">
            ${p.poster ? `<img class="job-thumb" src="${escapeHtml(p.poster)}" alt="">` : `<div class="job-thumb job-thumb-empty"></div>`}
            <div class="pin-main">
              <div class="job-title-name">${escapeHtml(p.name || p.title)}${p.year ? ` <span class="job-year">(${p.year})</span>` : ""} ${busy} ${p.vpn ? routeBadge(p.vpn) : ""}</div>
              <div class="hint">${escapeHtml(p.service)} &middot; next: <strong>${escapeHtml(p.next_episode || "from the start")}</strong>${p.last_downloaded ? ` &middot; last downloaded ${escapeHtml(p.last_downloaded)}` : ""}</div>
              <div class="hint">${escapeHtml(p.last_result || "")}${nextCheck}</div>
              ${air ? `<div class="hint pin-air">${air}</div>` : ""}
            </div>
            <div class="pin-actions">
              <button type="button" data-pin-check="${p.id}"${p.active_job ? " disabled" : ""}>Check now</button>
              <label class="hint">check <select data-pin-interval="${p.id}">${intervals}</select></label>
              ${customEditor}
              ${pinRouteSelect(p)}
              <button type="button" data-pin-remove="${p.id}">Unpin</button>
            </div>
          </div>`;
      }).join(""));
    })
    .catch(() => {});
}

function setPinInterval(pinId, hours) {
  return fetch(`/api/pins/${pinId}/interval`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ hours }),
  }).then(refreshPins);
}

function onPinAction(e) {
  const t = e.target;
  if (e.type === "click" && t.dataset.pinCheck) {
    t.disabled = true;
    fetch(`/api/pins/${t.dataset.pinCheck}/check`, { method: "POST" }).then(() => { refreshPins(); refreshJobs(); });
  } else if (e.type === "change" && t.dataset.pinVpn) {
    t.blur();  // a focused field holds off the list's refresh
    fetch(`/api/pins/${t.dataset.pinVpn}/vpn`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ country: t.value }),
    }).then(async (r) => {
      if (!r.ok) alert((await r.json().catch(() => ({}))).error || "Couldn't change the route.");
      refreshPins();
    });
  } else if (e.type === "click" && t.dataset.pinRemove) {
    if (!confirm("Unpin this show? Already queued checks stay in the queue as normal jobs.")) return;
    fetch(`/api/pins/${t.dataset.pinRemove}`, { method: "DELETE" }).then(() => { refreshPins(); refreshJobs(); });
  } else if (e.type === "change" && t.dataset.pinInterval) {
    t.blur();  // a focused field holds off the list's refresh
    if (t.value === "custom") {
      customPinId = t.dataset.pinInterval;
      refreshPins();
      return;
    }
    customPinId = null;
    setPinInterval(t.dataset.pinInterval, Number(t.value));
  } else if (e.type === "click" && t.dataset.pinCustomSet) {
    const box = t.closest(".pin-custom");
    const n = Math.floor(Number(box.querySelector("[data-pin-custom-n]").value));
    const unit = box.querySelector("[data-pin-custom-unit]").value;
    if (!(n >= 1)) return;
    customPinId = null;
    setPinInterval(t.dataset.pinCustomSet, Math.min(n * PIN_UNIT_HOURS[unit], 24 * 366));
  } else if (e.type === "click" && t.dataset.pinCustomCancel) {
    customPinId = null;
    refreshPins();
  }
}

// The table follows the run order: what's running, then what's queued in the order
// it will run, then finished/failed/cancelled jobs newest first. Attempts that were
// retried are left out - their retry is listed in their place.
function orderJobsForTable(jobs) {
  const ids = new Set(jobs.map((j) => j.id));
  const visible = jobs.filter((j) => !(j.retried_by && ids.has(j.retried_by)));
  const running = visible.filter((j) => j.status === "running");
  const queued = visible
    .map((j, i) => [j, i])
    .filter(([j]) => j.status === "queued")
    .sort(([a, ai], [b, bi]) => (a.position ?? Infinity) - (b.position ?? Infinity) || ai - bi)
    .map(([j]) => j);
  const finished = visible.filter((j) => j.status !== "running" && j.status !== "queued").reverse();
  return [...running, ...queued, ...finished];
}

// Poster + real name (from the availability check, or picked up once the job ran),
// falling back to the URL/ID that was entered.
function renderJobTitle(job) {
  const poster = job.poster
    ? `<img class="job-thumb" src="${escapeHtml(job.poster)}" alt="" loading="lazy">`
    : `<div class="job-thumb job-thumb-empty"></div>`;
  const kind = kindBadge(job.kind);
  const name = job.display_name
    ? `<div class="job-title-name">${escapeHtml(job.display_name)}${job.display_year ? ` <span class="job-year">(${job.display_year})</span>` : ""} ${kind}</div>
       <div class="job-title-url">${escapeHtml(job.title || "")}</div>`
    : `<div class="job-title-name job-title-plain">${escapeHtml(job.title || "")} ${kind}</div>`;
  return `<div class="job-title">${poster}<div class="job-title-text">${name}</div></div>`;
}

// One table row's HTML for a job. Rows are only rewritten when this changes, so text
// the user has selected (a link to copy, say) survives the page's 2 s refresh.
function jobRowHtml(job) {
  const cancellable = job.status === "queued" || job.status === "running";
  const retryable = ["failed", "cancelled", "interrupted"].includes(job.status) && !job.retried_by;
  const continuable = job.status === "stopped" && !job.retried_by;
  // A retry stands in for the attempt it replaces (which is hidden), with a
  // link to that attempt's log.
  const retryInfo = job.attempt > 1
    ? `<div class="hint">${job.continuation ? "continued" : `retry #${job.attempt - 1}`}${job.resume_from ? ` &middot; from ${escapeHtml(job.resume_from)}` : ""}` +
      (job.retry_of ? ` &middot; <a href="/console?job=${job.retry_of}">previous log</a>` : "") + `</div>`
    : "";
  const eps = job.episodes && job.episodes.total && job.episodes.index
    ? ` &middot; ${job.episodes.index} / ${job.episodes.total}` : "";
  const statusInfo = job.status === "queued" && job.position
    ? `<div class="hint">#${job.position} in line</div>`
    : job.status === "interrupted" && job.current_episode
      ? `<div class="hint">stopped at ${escapeHtml(job.current_episode)}</div>`
      : job.status === "stopped" && job.current_episode
        ? `<div class="hint">before ${escapeHtml(job.current_episode)}</div>`
        : job.status === "running" && job.stop_requested
          ? `<div class="hint">stops after this episode</div>`
          : job.status === "running" && lastQueueState && lastQueueState.state === "pausing"
            ? `<div class="hint">queue pauses after this ${job.kind === "movie" ? "movie" : "download"}</div>`
          : job.status === "running" && job.current_episode
            ? `<div class="hint">${escapeHtml(job.current_episode)}${eps}</div>` : "";
  return `
    <td class="cell-service">${escapeHtml(job.service || "")}${job.vpn ? `<div class="job-route">${routeBadge(job.vpn)}</div>` : ""}</td>
    <td class="cell-title">${renderJobTitle(job)}${retryInfo}</td>
    <td class="cell-status"><span class="status status-${job.status}">${job.status}</span>${statusInfo}</td>
    <td class="cmd"><code>${escapeHtml(job.command)}</code></td>
    <td class="actions-cell">
      <a href="/console?job=${job.id}">Console</a>
      ${cancellable ? `<button data-cancel="${job.id}">Cancel</button>` : ""}
      ${retryable ? `<button data-retry="${job.id}">Retry</button>` : ""}
      ${continuable ? `<button data-continue="${job.id}" class="primary">Continue</button>` : ""}
      ${job.pin_id ? `<span class="pin-badge" title="Part of a pinned show">pinned</span>`
        : job.kind === "movie" ? ""
        : `<button data-pin="${job.id}" title="Pin this show: check for new episodes from now on">Pin</button>`}
      ${job.has_form && ["queued", "failed", "cancelled", "interrupted"].includes(job.status) && !job.retried_by
        ? `<button data-edit="${job.id}" title="Change the VPN, codec, range, quality, episodes or languages">Edit</button>` : ""}
      ${job.status !== "running" ? `<button data-remove="${job.id}" title="Take it off the list (with its earlier tries). Downloaded files stay.">Remove</button>` : ""}
    </td>`;
}

function onJobTableClick(e) {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.cancel) {
    fetch(`/api/jobs/${btn.dataset.cancel}/cancel`, { method: "POST" }).then(refreshJobs);
  } else if (btn.dataset.edit) {
    openJobEdit(lastJobs.find((j) => j.id === btn.dataset.edit) || { id: btn.dataset.edit });
  } else if (btn.dataset.remove) {
    const job = lastJobs.find((j) => j.id === btn.dataset.remove) || { id: btn.dataset.remove, title: "this download" };
    removeJob(job).then(refreshJobs);
  } else if (btn.dataset.pin) {
    btn.disabled = true;
    pinJob(btn.dataset.pin).then(() => { refreshJobs(); refreshPins(); });
  } else if (btn.dataset.continue) {
    btn.disabled = true;
    jobAction(btn.dataset.continue, "continue").catch((err) => alert(err.message)).then(refreshJobs);
  } else if (btn.dataset.retry) {
    btn.disabled = true;
    fetch(`/api/jobs/${btn.dataset.retry}/retry`, { method: "POST" })
      .then(async (r) => {
        const res = await r.json().catch(() => ({}));
        if (!r.ok) alert(res.error || "Retry failed (restart the web UI if it was just updated).");
      })
      .then(refreshJobs);
  }
}

/* Queue tab: Edit a waiting (or failed/cancelled) download's main options. The server
   rebuilds the command from the changed form, so it's always a valid one. */
let editJobId = null;
let editPreviewTimer = null;

function editValues() {
  const val = (id) => document.getElementById(id).value;
  const route = val("job-edit-route");
  return {
    vpn: !!route, vpn_country: route, vcodec: val("job-edit-vcodec"), range_: val("job-edit-range"),
    quality: val("job-edit-quality"), wanted: val("job-edit-wanted"),
    alang: val("job-edit-alang"), slang: val("job-edit-slang"),
  };
}

function postJobEdit(preview) {
  return fetch(`/api/jobs/${encodeURIComponent(editJobId)}/edit`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values: editValues(), preview }),
  }).then(async (r) => {
    const res = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(res.error || "Couldn't save (restart the web UI if it was just updated).");
    return res;
  });
}

function previewJobEdit() {
  clearTimeout(editPreviewTimer);
  editPreviewTimer = setTimeout(() => {
    const msg = document.getElementById("job-edit-message");
    postJobEdit(true)
      .then((res) => { document.getElementById("job-edit-command").textContent = res.command; msg.textContent = ""; })
      .catch((e) => say(msg, e.message, "err"));
  }, 250);
}

function fillSelect(id, options, value) {
  const el = document.getElementById(id);
  el.innerHTML = options.map(([v, label]) =>
    `<option value="${escapeHtml(v)}"${v === value ? " selected" : ""}>${escapeHtml(label)}</option>`).join("");
}

function openJobEdit(job) {
  const dialog = document.getElementById("job-edit");
  const msg = document.getElementById("job-edit-message");
  fetch(`/api/jobs/${encodeURIComponent(job.id)}/edit`)
    .then(async (r) => {
      const res = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(res.error || "This download can't be edited.");
      return res;
    })
    .then((res) => {
      editJobId = job.id;
      const v = res.values;
      const countries = queueVpn && queueVpn.ready ? [...queueVpn.countries] : [];
      const current = v.vpn ? v.vpn_country || "" : "";
      if (current && !countries.some((c) => c.code === current)) countries.unshift({ code: current, name: countryName(current) });
      fillSelect("job-edit-route", [["", "Own connection"], ...countries.map((c) => [c.code, `VPN: ${c.name}`])], current);
      fillSelect("job-edit-vcodec", [["", "default"], ...res.choices.vcodec.map((c) => [c, c])], v.vcodec || "");
      fillSelect("job-edit-range", [["", "default"], ...res.choices.range_.map((c) => [c, c])], v.range_ || "");
      ["quality", "wanted", "alang", "slang"].forEach((k) => { document.getElementById(`job-edit-${k}`).value = v[k] || ""; });
      document.getElementById("job-edit-wanted-field").hidden = job.kind === "movie" && !v.wanted;
      document.getElementById("job-edit-name").textContent =
        `${job.display_name || job.title || ""} · ${job.service || ""} · ${job.status || ""}`;
      document.getElementById("job-edit-command").textContent = res.command;
      msg.textContent = "";
      dialog.showModal();
    })
    .catch((e) => alert(e.message));
}

function initJobEdit() {
  const dialog = document.getElementById("job-edit");
  if (!dialog) return;
  const form = document.getElementById("job-edit-form");
  form.addEventListener("input", previewJobEdit);
  form.addEventListener("change", previewJobEdit);
  dialog.querySelectorAll("[data-edit-close]").forEach((b) => b.addEventListener("click", () => dialog.close()));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const save = document.getElementById("job-edit-save");
    save.disabled = true;
    postJobEdit(false)
      .then(() => { dialog.close(); refreshJobs(); })
      .catch((err) => say(document.getElementById("job-edit-message"), err.message, "err"))
      .finally(() => { save.disabled = false; });
  });
}

let lastJobs = [];  // the newest /api/jobs answer (Queue and Console pages)
let lastQueueState = null;  // the newest /api/queue/state answer

function refreshJobs() {
  refreshQueueState();
  const body = document.getElementById("job-table-body");
  if (userIsInside(body)) return;
  fetch("/api/jobs")
    .then((r) => r.json())
    .then((jobs) => {
      lastJobs = jobs;
      if (userIsInside(body)) return;  // selecting/copying: try again next round
      const existing = new Map([...body.children].map((tr) => [tr.dataset.id, tr]));
      orderJobsForTable(jobs).forEach((job, i) => {
        let tr = existing.get(job.id);
        existing.delete(job.id);
        if (!tr) {
          tr = document.createElement("tr");
          tr.dataset.id = job.id;
        }
        const html = jobRowHtml(job);
        if (tr.dataset.html !== html) {
          tr.dataset.html = html;
          tr.innerHTML = html;
        }
        if (body.children[i] !== tr) body.insertBefore(tr, body.children[i] || null);
      });
      existing.forEach((tr) => tr.remove());
    });
}

/* ---------------- Console page ---------------- */

let currentSource = null;

function initConsolePage() {
  document.getElementById("console-input-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendConsoleInput();
  });
  [["console-start-queue", "start_queue"], ["console-pause-queue", "pause_queue"]].forEach(([id, action]) => {
    const btn = document.getElementById(id);
    btn.addEventListener("click", () => {
      btn.disabled = true;
      fetch(`/api/jobs/${action}`, { method: "POST" }).finally(() => refreshJobList());
    });
  });
  // "Only when asked" mode: an emptied box hides again once it loses focus.
  document.getElementById("console-input").addEventListener("blur", () => {
    const prompt = document.getElementById("console-input-prompt");
    setTimeout(() => setAsking(prompt.hidden ? "" : prompt.textContent), 0);
  });
  const initial = document.getElementById("console-output").dataset.initialJob;
  // Opened without a specific job (?job=...): show whatever is running, and keep
  // following the queue to the next running job - until the user picks one.
  followRunning = !initial;
  refreshJobList(initial);
  setInterval(() => refreshJobList(), 3000);
  document.getElementById("job-list").addEventListener("click", (e) => {
    const item = e.target.closest("[data-job-id]");
    if (!item) return;
    followRunning = false;
    refreshJobList(item.dataset.jobId);
  });
  initConsoleView();
  initJobActions();
}

// Download progress / CLI / both - remembered as a setting (Settings page too).
// Shows only (a job that has reached an episode): finish the current episode, then
// stop - and pause the queue with it; Continue picks up at the next episode.
function renderJobActions(job) {
  const box = document.getElementById("job-actions");
  if (!box) return;
  let html = "";
  if (job.status === "running" && job.stop_requested) {
    html = `<span class="job-action-note">Stopping after this episode. The queue is paused too.</span>
      <button type="button" data-job-action="cancel_stop">Keep going</button>`;
  } else if (job.status === "running" && job.current_episode) {
    html = `<button type="button" data-job-action="stop_after_episode"
      title="${escapeHtml(job.current_episode)} is finished (downloaded, muxed, moved), then the download stops and the queue pauses">
      Stop after this episode</button>`;
  } else if (job.status === "running" && lastQueueState && lastQueueState.state === "pausing") {
    // A movie (or a show before its first episode): the queue pauses after it.
    html = `<span class="job-action-note">The queue pauses after this ${job.kind === "movie" ? "movie" : "download"}.</span>
      <button type="button" data-job-action="queue-start">Keep going</button>`;
  } else if (job.status === "running") {
    const what = job.kind === "movie" ? "movie" : "download";
    html = `<button type="button" data-job-action="queue-pause"
      title="This ${what} finishes normally, then the queue pauses until Start Queue">Pause queue after this ${what}</button>`;
  } else if (job.status === "stopped" && !job.retried_by) {
    html = `<span class="job-action-note">Stopped${job.current_episode ? ` before ${escapeHtml(job.current_episode)}` : ""}.</span>
      <button type="button" class="primary" data-job-action="continue">Continue${job.current_episode ? ` from ${escapeHtml(job.current_episode)}` : ""}</button>`;
  }
  if (job.status === "running") {
    html += `<button type="button" class="danger" data-job-action="cancel"
      title="Stop right now, in the middle of the episode. What was already downloaded stays in the temp folder.">Abort download</button>`;
  }
  html += job.pin_id ? `<span class="pin-badge">pinned show</span>`
    : job.kind !== "movie" && (job.current_episode || job.status === "queued") ? `<button type="button" data-job-action="pin">Pin show</button>` : "";
  if (job.status !== "queued") {
    const errorLog = document.getElementById("job-error-log");
    const shown = errorLog && !errorLog.hidden && errorLog.dataset.job === job.id;
    html += `${job.status === "failed" ? `<button type="button" data-job-action="log-show">${shown ? "Hide error log" : "Show error log"}</button>` : ""}
      <a class="button-link" href="/api/jobs/${encodeURIComponent(job.id)}/log?download=1" download
        title="Save the whole log as a text file, to send to someone who helps you. Emails, passwords and your user folder are taken out.">Download log</a>`;
  }
  if (job.status !== "running") {
    html += `<button type="button" data-job-action="remove"
      title="Take it off the list (with its earlier tries). Downloaded files stay.">Remove</button>`;
  }
  box.dataset.job = job.id;
  if (box.dataset.html !== html) {  // don't rebuild (and lose a hover/click) every poll
    box.dataset.html = html;
    box.innerHTML = html;
  }
}

// The end of a failed download's log, right under its title: in "Download progress"
// view the error itself isn't visible anywhere else.
function toggleErrorLog(jobId) {
  const pre = document.getElementById("job-error-log");
  if (!pre.hidden && pre.dataset.job === jobId) {
    pre.hidden = true;
    return Promise.resolve();
  }
  return fetch(`/api/jobs/${encodeURIComponent(jobId)}/log?tail=60`)
    .then((r) => (r.ok ? r.text() : Promise.reject(new Error("The log isn't available."))))
    .then((text) => {
      // Only the output: the header is for the downloaded file.
      const at = text.indexOf("\nOutput:\n");
      pre.textContent = at >= 0 ? text.slice(at + 9) : text;
      pre.dataset.job = jobId;
      pre.hidden = false;
      pre.scrollTop = pre.scrollHeight;
    });
}

function jobAction(jobId, action) {
  return fetch(`/api/jobs/${jobId}/${action}`, { method: "POST" })
    .then(async (r) => {
      const res = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(res.error || "Didn't work (restart the web UI if it was just updated).");
      return res;
    });
}

function initJobActions() {
  const box = document.getElementById("job-actions");
  if (!box) return;
  box.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-job-action]");
    if (!btn) return;
    const action = btn.dataset.jobAction;
    if (action === "log-show") {
      toggleErrorLog(box.dataset.job).catch((err) => alert(err.message)).finally(() => refreshJobList());
      return;
    }
    if (action === "remove") {
      const job = lastJobs.find((j) => j.id === box.dataset.job) || { id: box.dataset.job, title: "this download" };
      removeJob(job).then((removed) => {
        if (!removed) return;
        followRunning = true;  // the shown job is gone: show what runs (or the newest)
        selectedJobId = "";
        refreshJobList();
      });
      return;
    }
    if (action === "cancel" && !confirm("Abort this download now? The episode in progress is not finished.")) return;
    btn.disabled = true;
    if (action === "pin") {
      pinJob(box.dataset.job).then(() => refreshJobList());
      return;
    }
    if (action === "queue-pause" || action === "queue-start") {
      fetch(`/api/jobs/${action === "queue-pause" ? "pause_queue" : "start_queue"}`, { method: "POST" })
        .finally(() => refreshJobList());
      return;
    }
    jobAction(box.dataset.job, action)
      .then((res) => {
        // Continue starts a new job: follow it.
        if (action === "continue" && res.id) followRunning = true;
        refreshJobList(action === "continue" ? res.id : undefined);
      })
      .catch((err) => alert(err.message));
  });
}

function initConsoleView() {
  const page = document.getElementById("console-page");
  if (!page) return;
  const setView = (view) => {
    page.classList.remove("view-bars", "view-cli", "view-both");
    page.classList.add(`view-${view}`);
    page.dataset.view = view;
    page.querySelectorAll(".view-switch button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    const output = document.getElementById("console-output");
    if (view !== "bars") output.scrollTop = output.scrollHeight;
  };
  setView(page.dataset.view || "bars");
  page.querySelectorAll(".view-switch button").forEach((btn) => {
    btn.addEventListener("click", () => {
      setView(btn.dataset.view);
      saveUiSetting("console_view", btn.dataset.view).catch(() => {});
    });
  });
}

// Where a run is in the episodes it was asked for, from what dl.py reports (see
// Job.episodes): overall, inside the current season, and the last one it will reach.
//   Episode 58 of 124 · S09E18 of S09E40 (season 9 of 6-12) · ends at S12E88
function episodeProgress(job) {
  const ep = job.episodes;
  if (!ep || !ep.total) return null;
  const pad = (n) => String(n).padStart(2, "0");
  const index = Math.min(ep.index || 0, ep.total);
  const seasons = Object.keys(ep.seasons || {}).map(Number).sort((a, b) => a - b);
  const m = /^S(\d+)E(\d+)$/.exec(job.current_episode || "");
  const season = m ? Number(m[1]) : null;
  const info = season !== null ? (ep.seasons || {})[season] : null;
  const parts = [];
  if (index) parts.push(`Episode <strong>${index}</strong> of <strong>${ep.total}</strong>`);
  else parts.push(`<strong>${ep.total}</strong> episodes selected`);
  if (info) {
    // How many of this season's selected episodes are behind us.
    const before = seasons.filter((s) => s < season).reduce((sum, s) => sum + ep.seasons[s][0], 0);
    const inSeason = index ? Math.max(1, Math.min(index - before, info[0])) : null;
    parts.push(`S${pad(season)}E${m[2]} of S${pad(season)}E${pad(info[1])}` +
      (inSeason ? ` (${inSeason} / ${info[0]} this season)` : ""));
  }
  if (seasons.length > 1 && season !== null) {
    parts.push(`season ${seasons.indexOf(season) + 1} of ${seasons.length}`);
  }
  if (ep.last) parts.push(`ends at ${ep.last}`);
  const pct = index ? Math.round((index / ep.total) * 100) : 0;
  return { html: `<span class="episode-progress-text">${parts.join(" &middot; ")}</span>` +
    `<span class="episode-progress-bar"><span style="width:${pct}%"></span></span>` };
}

// Header card: real name + poster when known, the URL/ID otherwise.
function updateJobHeader(job) {
  const header = document.getElementById("job-header");
  if (!header || !job) return;
  header.hidden = false;
  const name = job.display_name
    ? job.display_name + (job.display_year ? ` (${job.display_year})` : "")
    : job.title || "";
  document.getElementById("job-name").textContent = name;
  const status = document.getElementById("job-status");
  status.textContent = job.status;
  status.className = `status status-${job.status}`;
  const kind = document.getElementById("job-kind");
  if (kind) setHtmlIfChanged(kind, kindBadge(job.kind));
  const sub = [job.service, job.current_episode, job.display_name ? job.title : null].filter(Boolean);
  document.getElementById("job-sub").textContent = sub.join(" · ");
  const progress = episodeProgress(job);
  const progressEl = document.getElementById("job-episodes");
  progressEl.hidden = !progress;
  progressEl.innerHTML = progress ? progress.html : "";
  const poster = document.getElementById("job-poster");
  if (job.poster) {
    if (poster.getAttribute("src") !== job.poster) poster.src = job.poster;
    poster.hidden = false;
  } else {
    poster.hidden = true;
  }
  if (job.command) document.getElementById("job-command").textContent = job.command;
  const errorLog = document.getElementById("job-error-log");
  if (errorLog.dataset.job !== job.id) errorLog.hidden = true;
  if (job.status !== "running") setAsking("");
  const route = document.getElementById("job-route");
  route.hidden = !job.vpn;
  route.textContent = job.vpn ? `VPN ${countryName(job.vpn)}` : "";
  renderJobActions(job);
}

let followRunning = false;
let selectedJobId = "";

// Newest first, like a download list.
function renderJobList(jobs) {
  const list = document.getElementById("job-list");
  document.getElementById("job-list-empty").hidden = jobs.length > 0;
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.jobId : null;
  setHtmlIfChanged(list, jobs.slice().reverse().map((j) => {
    const selected = j.id === selectedJobId;
    const poster = j.poster ? `<img class="job-thumb" src="${escapeHtml(j.poster)}" alt="" loading="lazy">`
      : `<span class="job-thumb job-thumb-empty"></span>`;
    const episode = j.status === "running" && j.current_episode ? `, ${j.current_episode}` : "";
    return `<button type="button" class="rail-item rail-job${selected ? " active" : ""}" role="option"
        aria-selected="${selected}" data-job-id="${j.id}">
      ${poster}
      <span class="rail-text">
        <span class="rail-title">${escapeHtml(j.display_name || j.title || "")}</span>
        <span class="rail-sub">${escapeHtml((j.service || "?") + episode)}</span>
        <span class="rail-tags"><span class="status status-${j.status}">${j.status}</span>${kindBadge(j.kind)}${j.vpn ? routeBadge(j.vpn) : ""}</span>
      </span>
    </button>`;
  }).join(""));
  if (focused) {
    const item = list.querySelector(`[data-job-id="${CSS.escape(focused)}"]`);
    if (item) item.focus();
  }
}

// Console's queue buttons, like the Queue tab's: Start Queue while it isn't running
// (or is about to pause), Pause after current while it runs.
const CONSOLE_QUEUE_TEXT = {
  running: (n) => (n ? `${n} waiting` : ""),
  pausing: (n) => `Pauses after the current download${n ? `, ${n} waiting` : ""}`,
  paused: (n) => (n ? `Paused, ${n} waiting` : "Paused"),
  idle: () => "",
};

function showConsoleQueue(s) {
  const start = document.getElementById("console-start-queue");
  if (!start || !s || !s.state) return;
  lastQueueState = s;
  start.disabled = s.state === "running" || (s.state === "idle" && !s.pending);
  document.getElementById("console-pause-queue").disabled = s.state !== "running";
  document.getElementById("console-queue-state").textContent = (CONSOLE_QUEUE_TEXT[s.state] || (() => ""))(s.pending);
}

function refreshConsoleQueueButton() {
  return fetch("/api/queue/state")
    .then((r) => (r.ok ? r.json() : null))
    .then(showConsoleQueue)
    .catch(() => {});
}

function refreshJobList(preferred) {
  Promise.all([fetch("/api/jobs").then((r) => r.json()), refreshConsoleQueueButton()])
    .then(([jobs]) => {
      lastJobs = jobs;
      const current = jobs.some((j) => j.id === selectedJobId) ? selectedJobId : "";
      const running = jobs.find((j) => j.status === "running");
      // While following: switch to the running job; once nothing runs, stay on the
      // job we were showing (its finished log) instead of jumping somewhere else.
      const followed = followRunning ? (running ? running.id : current) : "";
      const want = preferred || followed || current ||
        (running ? running.id : jobs.length ? jobs[jobs.length - 1].id : "");
      selectedJobId = want;
      renderJobList(jobs);
      const wanted = jobs.find((j) => j.id === want);
      if (wanted) {
        updateConsoleInputState(wanted.status);
        updateJobHeader(wanted);
      } else if (!jobs.length) {
        // The last download was removed: nothing left to show.
        document.getElementById("job-header").hidden = true;
        if (currentSource) currentSource.close();
        currentSource = null;
        connectedJobId = null;
        document.getElementById("console-output").textContent = "";
        resetProgressPanel();
        updateConsoleInputState("");
      }
      if (want) {
        // A finished job's stream ends and closes on purpose - reconnecting to it
        // on every poll rebuilt the whole log each time (the flicker, and the jump
        // back to the bottom). Only reconnect for a different job, or when a still
        // running job's stream was lost.
        const lostRunning = !currentSource && wanted && wanted.status === "running" && !streamEnded;
        if (want !== connectedJobId || lostRunning) connectToJob(want);
      }
    });
}

// Answers interactive prompts (Disney+ Web Token / OTP / PIN, SonyLIV accessToken,
// ...) by writing a line to the running job's stdin.
function sendConsoleInput() {
  const input = document.getElementById("console-input");
  const msg = document.getElementById("console-input-message");
  const jobId = selectedJobId;
  if (!jobId) return;
  fetch(`/api/jobs/${jobId}/input`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: input.value }),
  })
    .then(async (r) => {
      const body = await r.json();
      if (!r.ok) throw new Error(body.error || "Failed to send");
      input.value = "";
      msg.textContent = "";
    })
    .catch((e) => {
      msg.textContent = e.message;
    });
}

function updateConsoleInputState(status) {
  const running = status === "running";
  document.getElementById("console-input").disabled = !running;
  document.getElementById("console-input-send").disabled = !running;
}

// Console rendering is append-only (new text nodes, never a full textContent
// replacement) so an in-progress text selection survives new output arriving -
// replacing textContent on every message, as this used to, tears down and
// rebuilds every child node, which silently kills any selection/copy in
// progress. Incoming lines are also batched and flushed on a short timer
// instead of one DOM write per SSE message, since a chatty job can otherwise
// push many messages a second, forcing a browser reflow with each one.
let pendingLines = [];
let flushTimer = null;
let lastLineNode = null; // the newest line on screen, target of in-place redraws
let connectedJobId = null;
let streamEnded = false;

function isNearBottom(el, threshold = 60) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < threshold;
}

function flushConsoleOutput() {
  flushTimer = null;
  if (!pendingLines.length) return;
  const output = document.getElementById("console-output");
  const last = pendingLines.pop();
  const chunk = pendingLines.length ? pendingLines.join("\n") + "\n" : "";
  pendingLines = [];
  const stick = isNearBottom(output);
  if (chunk) output.appendChild(document.createTextNode(chunk));
  // The newest line gets its own node so a redraw can replace just that line.
  lastLineNode = document.createTextNode(last + "\n");
  output.appendChild(lastLineNode);
  setLastLine(last);
  // Only auto-follow the tail if the user was already at (or near) the bottom -
  // otherwise this forces their view back down mid-scroll, which is what made
  // scrolling up to read earlier output ("the start of the CLI") unusable.
  if (stick) output.scrollTop = output.scrollHeight;
}

// A line that asks for something: "Enter OTP:", "PIN?", "Continue? [y/n]".
const PROMPT_LINE = /[:?]\s*$|\[y\/n\]|\(y\/n\)|\b(enter|type|paste)\b.*\b(otp|pin|code|token)\b/i;

// The newest log line: shown under the header only when Settings say so, and handed
// to the answer box, which shows the question when a download waits for an answer.
function setLastLine(line) {
  // Strip the "2026-10-04 23:05:41 [I] DSNP : " prefix.
  const text = (line || "").replace(/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d \[\w\] [^:]+ : /, "").trim()
    .replace(/^Progress: (\d+%)/, "Muxing: $1");
  const el = document.getElementById("console-last-line");
  if (el) el.textContent = el.dataset.always ? text : "";
  const running = document.getElementById("job-status").textContent === "running";
  setAsking(running && PROMPT_LINE.test(text) ? text : "");
}

// question: the prompt a running download waits on, or "" for none. In "auto" mode
// (Settings -> Web UI) the answer box only shows while there is one - but never
// vanishes while something is typed into it.
function setAsking(question) {
  const form = document.getElementById("console-input-form");
  if (!form) return;
  const prompt = document.getElementById("console-input-prompt");
  const input = document.getElementById("console-input");
  form.classList.toggle("asking", !!question);
  prompt.textContent = question;
  prompt.hidden = !question;
  if (form.dataset.mode === "auto") {
    const busy = input.value !== "" || document.activeElement === input;
    form.hidden = !question && !(busy && !input.disabled);
  }
}

function scheduleConsoleFlush() {
  if (flushTimer !== null) return;
  flushTimer = setTimeout(flushConsoleOutput, 120);
}

function connectToJob(jobId) {
  if (!jobId) return;
  if (currentSource) {
    currentSource.close();
    currentSource = null;
  }
  clearTimeout(flushTimer);
  flushTimer = null;
  pendingLines = [];
  lastLineNode = null;
  connectedJobId = jobId;
  streamEnded = false;
  document.getElementById("console-output").textContent = "";
  resetProgressPanel();

  fetch(`/api/jobs/${jobId}`)
    .then((r) => r.json())
    .then((job) => {
      document.getElementById("job-command").textContent = job.command || "";
      updateConsoleInputState(job.status);
      updateJobHeader(job);
    });

  currentSource = new EventSource(`/api/jobs/${jobId}/stream`);
  currentSource.onmessage = (e) => {
    pendingLines.push(e.data);
    scheduleConsoleFlush();
  };
  currentSource.addEventListener("progress", (e) => {
    pendingProgress = e.data;
    if (progressFrame === null) progressFrame = requestAnimationFrame(renderProgressPanel);
  });
  currentSource.addEventListener("replace", (e) => {
    // In-place redraw (e.g. mkvmerge's "Progress: 42%"): update the last line.
    if (pendingLines.length) {
      pendingLines[pendingLines.length - 1] = e.data;
    } else if (lastLineNode) {
      lastLineNode.textContent = e.data + "\n";
      setLastLine(e.data);
    } else {
      pendingLines.push(e.data);
      scheduleConsoleFlush();
    }
  });
  currentSource.addEventListener("end", () => {
    streamEnded = true;
    flushConsoleOutput();
    if (currentSource) {
      currentSource.close();
      currentSource = null;
    }
  });
  currentSource.onerror = () => {
    flushConsoleOutput();
    if (currentSource) {
      currentSource.close();
      currentSource = null;
    }
  };
}

// Live per-track download progress. vinetrimmer (run with VT_WEBUI_PROGRESS=1 by
// webui/queue_manager.py) prints periodic JSON snapshots of every track's state in
// place of Rich's live tree, which can't redraw over a pipe; the server strips them
// out of the log and forwards them as SSE "progress" events. Only the latest
// snapshot matters, so renders are coalesced to one per animation frame.
let pendingProgress = null;
let progressFrame = null;

function resetProgressPanel() {
  if (progressFrame !== null) cancelAnimationFrame(progressFrame);
  progressFrame = null;
  pendingProgress = null;
  const panel = document.getElementById("progress-panel");
  panel.innerHTML = "";
  panel.hidden = true;
  const empty = document.getElementById("progress-empty");
  if (empty) empty.hidden = false;
  const last = document.getElementById("console-last-line");
  if (last) last.textContent = "";
  setAsking("");
}

// 75 -> "1:15", 3725 -> "1:02:05" (same style as Rich's compact time column).
function formatDuration(sec) {
  if (sec === undefined || sec === null || !isFinite(sec)) return "";
  sec = Math.max(0, Math.round(sec));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = String(sec % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

function trackPct(t) {
  return Math.max(0, Math.min(100, t.total ? (t.completed / t.total) * 100 : 0));
}

function trackState(t) {
  if (/fail/i.test(t.status || "")) return "failed";
  if (t.status === "Downloaded") return "done";
  if (t.elapsed === undefined) return "queued";
  return "active";
}

function renderTrackRow(t, big) {
  const pct = trackPct(t);
  const state = trackState(t);
  let time = "";
  if (state === "done") time = `took ${formatDuration(t.elapsed)}`;
  else if (state === "active") {
    time = t.eta !== undefined ? `ETA ${formatDuration(t.eta)}` : "ETA &hellip;";
    time += ` &middot; ${formatDuration(t.elapsed)} elapsed`;
  }
  return `
    <div class="progress-track ${state}${big ? " big" : ""}">
      <div class="progress-name" title="${escapeHtml(t.name)}">${escapeHtml(t.name)}</div>
      <div class="progress-row">
        <div class="progress-bar"><div style="width:${pct.toFixed(1)}%"></div></div>
        <span class="progress-pct">${pct.toFixed(0)}%</span>
        <span class="progress-status">${escapeHtml(state === "queued" ? "Queued" : t.status || "")}</span>
        <span class="progress-time">${time}</span>
      </div>
    </div>`;
}

// What follows the download (decrypting, hybrid, muxing): one bar per step.
function renderSteps(steps) {
  const current = steps.findIndex((s) => s.state === "active");
  const failed = steps.some((s) => s.state === "failed");
  const title = current >= 0 ? `${steps[current].name} &middot; step ${current + 1} of ${steps.length}`
    : steps.every((s) => s.state === "waiting") ? "Download finished"
    : steps.some((s) => s.state === "waiting") ? "Processing"
    : failed ? "Finished, but not every step worked" : "Processing finished";
  return `<div class="progress-summary">${title}</div>` + steps.map((s) => {
    const status = s.state === "waiting" ? "Waiting" : s.state === "done" ? "Done"
      : s.state === "failed" ? "Failed" : "Running";
    const time = s.elapsed === undefined || s.state === "waiting" ? ""
      : s.state === "active" ? `${formatDuration(s.elapsed)} elapsed` : `took ${formatDuration(s.elapsed)}`;
    return `
      <div class="progress-track progress-step big ${s.state === "waiting" ? "queued" : s.state}">
        <div class="progress-name">${escapeHtml(s.name)}${s.detail ? `<span class="step-detail">${escapeHtml(s.detail)}</span>` : ""}</div>
        <div class="progress-row">
          <div class="progress-bar" role="progressbar" aria-label="${escapeHtml(s.name)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${s.percent}"><div style="width:${s.percent}%"></div></div>
          <span class="progress-pct">${s.percent}%</span>
          <span class="progress-status">${status}</span>
          <span class="progress-time">${time}</span>
        </div>
      </div>`;
  }).join("");
}

// Remembered across re-renders (the panel's HTML is rebuilt on every snapshot).
let subtitlesExpanded = false;
let downloadsExpanded = false;

function renderProgressPanel() {
  progressFrame = null;
  if (pendingProgress === null) return;
  let snapshot;
  try {
    snapshot = JSON.parse(pendingProgress);
  } catch (e) {
    return;
  }
  pendingProgress = null;
  const tracks = snapshot.tracks || [];
  const panel = document.getElementById("progress-panel");
  panel.hidden = tracks.length === 0;
  const empty = document.getElementById("progress-empty");
  if (empty) empty.hidden = tracks.length > 0;
  if (!tracks.length) return;

  const byType = (type) => tracks.filter((t) => t.type === type);
  const main = tracks.filter((t) => t.type !== "Subtitle");
  const subs = byType("Subtitle");
  const done = tracks.filter((t) => trackState(t) === "done").length;

  // Overall ETA: tracks download in parallel, so the job's remaining time is
  // roughly the slowest active video/audio track's.
  const etas = main.filter((t) => trackState(t) === "active" && t.eta !== undefined).map((t) => t.eta);
  const overall = etas.length ? ` &middot; about ${formatDuration(Math.max(...etas))} remaining` : "";
  const steps = snapshot.steps || [];
  const summary = `${done} / ${tracks.length} tracks downloaded${overall}`;
  // Once processing starts its bars take over, and the downloads fold away below them.
  const html = steps.length
    ? [renderSteps(steps), `<details class="progress-downloads"${downloadsExpanded ? " open" : ""}>
        <summary class="progress-group">${summary}</summary>`]
    : [`<div class="progress-summary">${summary}</div>`];

  ["Video", "Audio"].forEach((type) => {
    const list = byType(type);
    if (!list.length) return;
    html.push(`<div class="progress-group">${list.length} ${type}${list.length === 1 ? "" : "s"}</div>`);
    list.forEach((t) => html.push(renderTrackRow(t, type === "Video")));
  });

  if (subs.length) {
    const subsDone = subs.filter((t) => trackState(t) === "done").length;
    const subsFailed = subs.some((t) => trackState(t) === "failed");
    const subsPct = (subsDone / subs.length) * 100;
    html.push(`
      <details class="progress-subs"${subtitlesExpanded ? " open" : ""}>
        <summary class="progress-group">${subs.length} Subtitle${subs.length === 1 ? "" : "s"} (${subsDone} / ${subs.length} done)</summary>
        <div class="progress-track ${subsFailed ? "failed" : subsDone === subs.length ? "done" : "active"}">
          <div class="progress-row">
            <div class="progress-bar"><div style="width:${subsPct.toFixed(1)}%"></div></div>
            <span class="progress-pct">${subsPct.toFixed(0)}%</span>
          </div>
        </div>
        ${subs.map((t) => renderTrackRow(t, false)).join("")}
      </details>`);
  }

  if (steps.length) html.push("</details>");
  // Back to the top when the processing bars appear, wherever the track list was.
  const switched = steps.length > 0 && !panel.querySelector(".progress-step");
  const scroll = switched ? 0 : panel.scrollTop;
  panel.innerHTML = html.join("");
  panel.scrollTop = scroll;
  if (switched && panel.parentElement) panel.parentElement.scrollTop = 0;
  const details = panel.querySelector(".progress-subs");
  if (details) details.addEventListener("toggle", () => { subtitlesExpanded = details.open; });
  const downloads = panel.querySelector(".progress-downloads");
  if (downloads) downloads.addEventListener("toggle", () => { downloadsExpanded = downloads.open; });
}

/* ---------------- Update tab ---------------- */

// Small dot on the "Update" tab when a newer version is out (uses the server's cached
// GitHub answer - at most one request every few hours).
function checkUpdateBadge() {
  const dots = document.querySelectorAll(".nav-dot"); // the Update tab, and on a phone "More"
  const ask = (url) => fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  // also service scripts (scripts_update.js; asked at most once an hour)
  Promise.all([ask("/api/update"), ask("/api/script-updates")]).then(([program, scripts]) => {
    if (!program && !scripts) return;
    const show = !!(program && program.update_available) || !!(scripts && scripts.updates);
    dots.forEach((dot) => { dot.hidden = !show; });
  });
}

function initUpdatePage() {
  initInstantSettings();
  fetch("/api/preferences").then((r) => r.json()).then(fillRetrySettings);
  document.getElementById("setting-update-prereleases").addEventListener("change", () => setTimeout(() => loadUpdates(false), 300));
  document.getElementById("btn-update-check").addEventListener("click", () => loadUpdates(true));
  document.getElementById("btn-update-restart").addEventListener("click", restartWebUi);
  document.getElementById("update-list").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-install]");
    if (btn) installUpdate(btn.dataset.install, btn.dataset.state);
  });
  loadUpdates(false);
}

function loadUpdates(force) {
  const status = document.getElementById("update-status");
  status.textContent = force ? "Asking GitHub…" : "";
  fetch(`/api/update${force ? "?force=1" : ""}`)
    .then((r) => r.json())
    .then((info) => {
      document.getElementById("update-repo").textContent = info.repo;
      const when = info.checked_at ? new Date(info.checked_at * 1000).toLocaleString() : "never";
      const newest = info.releases[0];
      status.textContent = info.error ? info.error
        : info.update_available ? `${info.latest.name || info.latest.tag} is available. (Checked ${when})`
        : !info.installed_known && newest ? `It's not known which release is installed here. Install the newest one (${newest.name || newest.tag}) once, and from then on the Update tab keeps track. (Checked ${when})`
        : `You're on the newest version. (Checked ${when})`;
      document.querySelectorAll(".nav-dot").forEach((dot) => { dot.hidden = !info.update_available && !window.scriptUpdatesAvailable; });
      document.getElementById("update-list").innerHTML = info.releases.length ? info.releases.map((r) => {
        const date = r.published_at ? new Date(r.published_at).toLocaleDateString() : "";
        const label = r.state === "newer" || r.state === "available" ? "Install" : r.state === "current" ? "Reinstall" : "Go back to this version";
        return `
          <div class="release release-${r.state}">
            <div class="release-head">
              <strong>${escapeHtml(r.name || r.tag)}</strong>
              <code>${escapeHtml(r.tag)}</code>
              ${r.state === "current" ? '<span class="badge badge-ok">installed</span>' : ""}
              ${r.state === "newer" ? '<span class="badge badge-new">new</span>' : ""}
              ${r.prerelease ? '<span class="badge">pre-release</span>' : ""}
              <span class="hint">${escapeHtml(date)}</span>
              <span class="release-actions">
                ${r.url ? `<a href="${escapeHtml(r.url)}" target="_blank" rel="noopener">GitHub</a>` : ""}
                <button type="button" data-install="${escapeHtml(r.tag)}" data-state="${r.state}"${r.state === "newer" ? ' class="primary"' : ""}${info.busy ? ` disabled title="${escapeHtml(info.busy)}"` : ""}>${label}</button>
              </span>
            </div>
            ${r.notes ? `<div class="release-notes">${escapeHtml(r.notes)}</div>` : ""}
          </div>`;
      }).join("") : `<p class="hint">No releases published yet.</p>`;
      if (info.busy) document.getElementById("update-message").textContent = info.busy;
    })
    .catch((e) => { status.textContent = `Couldn't load updates: ${e.message}`; });
}

let updateInDocker = false;

function installUpdate(tag, state) {
  const msg = document.getElementById("update-message");
  const what = state === "older" ? `go back to ${tag}` : state === "current" ? `reinstall ${tag}` : `install ${tag}`;
  if (!confirm(`Download and ${what}?\n\nReplaced files are backed up to backups/ first. Your configs, credentials, ` +
               "services, devices, cookies, key vault, downloads and queue aren't touched.")) return;
  msg.textContent = `Downloading and installing ${tag}…`;
  document.querySelectorAll("[data-install]").forEach((b) => (b.disabled = true));
  fetch("/api/update/install", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tag }) })
    .then(async (r) => {
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.error || "The update failed.");
      return body;
    })
    .then((res) => {
      msg.textContent = "";
      const deps = res.dependencies_changed && res.dependencies_changed.length
        ? ` The dependencies changed (${res.dependencies_changed.join(", ")}), so run install.bat before restarting.` : "";
      updateInDocker = !!res.docker;
      const notes = (res.notes || []).map((note) => ` ${note}`).join("");
      document.getElementById("update-restart-text").textContent =
        `${res.installed} installed (${res.changed} file(s) changed, ${res.added} new)${res.backup ? ", backup saved in backups/" : ""}.${deps} Restart the web UI to use it.${notes}`;
      document.getElementById("update-restart").hidden = false;
    })
    .catch((e) => {
      msg.textContent = e.message;
      loadUpdates(false);
    });
}

function restartWebUi() {
  const text = document.getElementById("update-restart-text");
  fetch("/api/update/restart", { method: "POST" })
    .then(async (r) => {
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.error || "Couldn't restart.");
      text.textContent = "Restarting… this page reloads once the web UI is back" +
        (updateInDocker ? "." : " (it opens in a new window).");
      const oldBoot = document.body.dataset.boot;
      const poll = setInterval(() => {
        fetch("/update", { cache: "no-store" })
          .then((r) => r.text())
          .then((html) => {
            const m = html.match(/data-boot="([^"]+)"/);
            if (m && m[1] !== oldBoot) {
              clearInterval(poll);
              window.location.reload();
            }
          })
          .catch(() => {});
      }, 1500);
    })
    .catch((e) => { text.textContent = e.message; });
}
