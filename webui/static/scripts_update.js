/* Update tab, "Service scripts": updates from script server (script_updates.py). */

(() => {
  const el = (id) => document.getElementById(id);
  let canChange = false;
  let busy = null;

  function request(url, options) {
    return fetch(url, options).then(async (r) => {
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.error || "That didn't work. Restart the web UI if it was just updated.");
      return body;
    });
  }
  const post = (url, data) => request(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  const when = (seconds) => (seconds ? new Date(seconds * 1000).toLocaleString() : "");

  const STATE = {
    current: ["", "up to date"],
    new: ["badge-new", "new"],
    update: ["badge-new", "update"],
    changed_here: ["badge-warn", "update, also edited here"],
  };

  function result(text, kind) {
    const box = el("scripts-result");
    box.className = `result${kind ? ` result-${kind}` : ""}`;
    box.textContent = text;
  }

  function fillSettings(s) {
    const sel = el("scripts-server");
    sel.innerHTML = (s.servers || [s.url]).map((u) =>
      `<option value="${escapeHtml(u)}"${u === s.url ? " selected" : ""}>${escapeHtml(u)}${u === s.default_url ? " (default)" : ""}</option>`
    ).join("") + `<option value="__add__">Add another server…</option>` +
      (s.url !== s.default_url ? `<option value="__remove__">Remove ${escapeHtml(s.url)}</option>` : "");
    sel.dataset.current = s.url;
    el("scripts-url-field").hidden = true;
    el("scripts-url").value = "";
    el("scripts-admin-token").placeholder = s.admin_set ? "saved (type to replace)" : "not set";
    el("scripts-admin").open = el("scripts-admin").open || s.admin_set;
  }

  function render(info) {
    const list = el("scripts-list");
    const status = el("scripts-status");
    const s = info.settings;
    fillSettings(s);
    busy = info.busy;
    el("btn-scripts-install-all").hidden = true;
    if (!s.url) {
      status.textContent = "Enter the address of your script server on the left.";
      list.innerHTML = "";
      return;
    }
    if (info.error) {
      status.textContent = info.error;
      list.innerHTML = "";
      return;
    }
    const checked = `Checked ${when(info.checked_at)}.`;
    status.textContent = info.updates
      ? `${info.updates} thing${info.updates === 1 ? " has" : "s have"} a newer or missing file on the server (scripts, libraries). ${checked}`
      : `All scripts are the same as on the server. ${checked}`;
    window.scriptUpdatesAvailable = info.updates > 0;
    el("scripts-dot").hidden = !info.updates;
    document.querySelectorAll(".nav-dot").forEach((dot) => { if (info.updates) dot.hidden = false; });
    const blocked = !canChange ? "Changing service files is switched off on this web UI." : busy || "";
    // The buttons are greyed out for these reasons: say so in plain text too (a tooltip can't be
    // read on a phone).
    if (blocked && info.updates) status.textContent += ` Install is paused: ${blocked}`;
    el("btn-scripts-install-all").hidden = !info.updates;
    el("btn-scripts-install-all").disabled = !!blocked;
    el("btn-scripts-install-all").title = blocked;
    list.innerHTML = info.services.map((g) => {
      const lib = g.kind === "library";
      const [cls, stateLabel] = STATE[g.state];
      const label = lib && g.state === "new" ? "missing" : lib && g.state === "update" ? "update available" : stateLabel;
      const files = g.files.map((f) => {
        const [fcls, fstate] = STATE[f.state];
        const flabel = lib && f.state === "new" ? "missing" : fstate;
        return `<li><code>${escapeHtml(lib ? f.path.replace(/^vinetrimmer\//, "") : f.path.split("/").slice(-2).join("/"))}</code>
          ${f.version ? `<span>v${escapeHtml(f.version)}</span>` : ""}
          <span class="hint">uploaded ${escapeHtml(when(f.uploaded_at))}</span>
          ${f.state !== "current" ? `<span class="badge ${fcls}">${flabel}</span>` : ""}
          ${f.note ? `<span class="hint">${escapeHtml(f.note)}</span>` : ""}</li>`;
      }).join("");
      const warn = g.state === "changed_here"
        ? `<p class="hint">The file here was edited since it last came from the server. Installing replaces it; the
             edited one is kept as a backup on the Services tab.</p>` : "";
      return `<div class="release${g.state === "current" ? "" : " release-newer"}">
          <div class="release-head">
            <strong>${escapeHtml(g.name)}</strong>
            ${g.state === "current" ? '<span class="badge badge-ok">up to date</span>' : `<span class="badge ${cls}">${label}</span>`}
            ${lib ? '<span class="hint">library</span>' : g.known ? "" : '<span class="hint">not installed here</span>'}
            <span class="release-actions">
              ${g.state === "current" ? "" : `<button type="button" data-install="${escapeHtml(g.key || g.name)}" data-label="${escapeHtml(g.name)}"
                ${blocked ? `disabled title="${escapeHtml(blocked)}"` : ""}>${lib ? (g.state === "new" ? "Download" : "Install update") : g.known ? "Install update" : "Add service"}</button>`}
            </span>
          </div>
          <ul class="script-files">${files}</ul>${warn}
        </div>`;
    }).join("") || `<p class="hint">The server has no scripts yet.</p>`;
  }

  function load(force) {
    el("scripts-status").textContent = force ? "Asking the script server…" : "";
    return request(`/api/script-updates${force ? "?force=1" : ""}`)
      .then((info) => {
        render(info);
        if (info.settings.admin_set && !info.error) loadOutgoing();
        else el("scripts-outgoing").hidden = true;
      })
      .catch((e) => { el("scripts-status").textContent = e.message; });
  }

  function install(names, labels) {
    const what = names.length === 1 ? (labels && labels[0]) || names[0] : `${names.length} items`;
    if (!confirm(`Install the server's files for ${what}?\n\nThe current files are backed up first, and a ` +
                 "script vinetrimmer can't start with is taken back.")) return;
    document.querySelectorAll("[data-install], #btn-scripts-install-all").forEach((b) => (b.disabled = true));
    result(`Installing ${what}…`, "");
    post("/api/script-updates/install", { services: names })
      .then((res) => {
        const good = res.results.filter((r) => r.ok);
        const bad = res.results.filter((r) => !r.ok);
        const lines = [
          good.length ? `Installed: ${good.map((r) => r.service).join(", ")}. New downloads use them right away.` : "",
          ...good.filter((r) => r.warning).map((r) => `${r.service}: ${r.warning}`),
          ...bad.map((r) => `${r.service}: ${r.error}`),
        ].filter(Boolean);
        result(lines.join("\n"), bad.length ? "err" : "ok");
        return load(true).then(() => result(lines.join("\n"), bad.length ? "err" : "ok"));
      })
      .catch((e) => { result(e.message, "err"); load(false); });
  }

  function loadOutgoing() {
    return request("/api/script-updates/outgoing")
      .then((res) => {
        const box = el("scripts-outgoing");
        box.hidden = false;
        el("scripts-outgoing-list").innerHTML = res.files.length ? res.files.map((f) => `
          <label><input type="checkbox" value="${escapeHtml(f.path)}">
            <code>${escapeHtml(f.path.split("/").slice(-2).join("/"))}</code>
            <span class="hint">${f.state === "missing" ? "not on the server" : "differs from the server"},
              changed here ${escapeHtml(when(f.modified))}</span></label>`).join("")
          : `<p class="hint">Every script here is the same as on the server.</p>`;
        updateSendButton();
      })
      .catch((e) => {
        el("scripts-outgoing").hidden = false;
        el("scripts-outgoing-list").innerHTML = `<p class="err">${escapeHtml(e.message)}</p>`;
      });
  }

  function updateSendButton() {
    el("btn-scripts-send").disabled = !canChange ||
      !el("scripts-outgoing-list").querySelector("input:checked");
  }

  function send() {
    const paths = [...el("scripts-outgoing-list").querySelectorAll("input:checked")].map((i) => i.value);
    if (!confirm(`Send ${paths.length} file(s) to the script server? Every machine that checks for updates gets them.`)) return;
    el("btn-scripts-send").disabled = true;
    say(el("scripts-send-msg"), "Sending…");
    post("/api/script-updates/send", { paths, note: el("scripts-note").value.trim() })
      .then((res) => {
        say(el("scripts-send-msg"), `Sent: ${res.sent.map((p) => p.split("/").pop()).join(", ")}.`, "ok");
        el("scripts-note").value = "";
        load(true);
      })
      .catch((e) => { say(el("scripts-send-msg"), e.message, "err"); updateSendButton(); });
  }

  function saveSettings(e) {
    e.preventDefault();
    const data = {};
    if (!el("scripts-url-field").hidden) data.url = el("scripts-url").value;
    if (el("scripts-admin-token").value) data.admin_token = el("scripts-admin-token").value;
    post("/api/script-updates/settings", data)
      .then((s) => {
        el("scripts-admin-token").value = "";
        fillSettings(s);
        say(el("scripts-settings-msg"), "Saved.", "ok");
        load(true);
      })
      .catch((err) => say(el("scripts-settings-msg"), err.message, "err"));
  }

  document.addEventListener("DOMContentLoaded", () => {
    const page = el("scripts-page");
    if (!page) return;
    canChange = !!page.dataset.canChange;
    if (!canChange) {
      page.querySelectorAll("#scripts-settings input, #scripts-settings select, #btn-scripts-save").forEach((i) => (i.disabled = true));
    }
    el("scripts-settings").addEventListener("submit", saveSettings);
    el("scripts-server").addEventListener("change", (e) => {
      const v = e.target.value;
      const current = e.target.dataset.current;
      if (v === "__add__") {
        el("scripts-url-field").hidden = false;
        el("scripts-url").focus();
        return;
      }
      el("scripts-url-field").hidden = true;
      const body = v === "__remove__" ? { remove_url: current } : { url: v };
      post("/api/script-updates/settings", body)
        .then((s) => { fillSettings(s); say(el("scripts-settings-msg"), "Saved.", "ok"); load(true); })
        .catch((err) => { e.target.value = current; say(el("scripts-settings-msg"), err.message, "err"); });
    });
    el("btn-scripts-check").addEventListener("click", () => load(true));
    el("btn-scripts-install-all").addEventListener("click", () => {
      const buttons = [...document.querySelectorAll("[data-install]")];
      if (buttons.length) install(buttons.map((b) => b.dataset.install), buttons.map((b) => b.dataset.label));
    });
    el("scripts-list").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-install]");
      if (btn) install([btn.dataset.install], [btn.dataset.label]);
    });
    el("scripts-outgoing-list").addEventListener("change", updateSendButton);
    el("btn-scripts-send").addEventListener("click", send);
    el("btn-scripts-select-all").addEventListener("click", () => {
      const boxes = [...el("scripts-outgoing-list").querySelectorAll("input")];
      const all = boxes.every((b) => b.checked);
      boxes.forEach((b) => { b.checked = !all; });
      updateSendButton();
    });
    // the two tabs: Program (GitHub releases) and Service scripts
    const show = (scripts) => {
      el("program-page").hidden = scripts;
      page.hidden = !scripts;
      [["tab-program", !scripts], ["tab-scripts", scripts]].forEach(([id, on]) => {
        el(id).classList.toggle("active", on);
        el(id).setAttribute("aria-selected", String(on));
      });
      history.replaceState(null, "", scripts ? "#scripts" : location.pathname);
    };
    el("tab-program").addEventListener("click", () => show(false));
    el("tab-scripts").addEventListener("click", () => show(true));
    if (location.hash === "#scripts") show(true);
    load(false);
  });
})();
