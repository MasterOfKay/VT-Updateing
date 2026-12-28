#!/usr/bin/env python3
"""
VT script server.

It stores three kinds of files, at the places they have in a VT install:
  vinetrimmer/services/<name>.py           a service script
  vinetrimmer/config/services/<name>.yml   its settings
  vinetrimmer/utils/<Library>/...          a library folder a service imports (any depth), also
  vinetrimmer/vendor/<Library>/...         .json and .txt files inside it
A library needs no code here: upload its folder as a zip (or file by file with `put`) and every
VT install shows it as "missing" or "update available".

Everything lives in DATA_DIR (/data in Docker):
  config.json   the admin token: the only key for uploading, deleting and restoring.
                Downloading needs no token: anyone who knows the address can get the scripts.
  state.json    which version of each file is current, and the earlier ones
  blobs/        the file contents, each named by its SHA-256

A VT install asks for /api/manifest, a small list of "path: SHA-256", and downloads only
the files that differ from its own copy. If this server is down, VT simply keeps the
scripts it has.

Command line (in Docker: docker exec -i vt-scripts python /app/server.py ...):
  serve                    run the server (what the container does)
  put <path or name> [note]   store what comes on stdin, e.g. ... put disneyplus.py < disneyplus.py
                           (a library file needs its path: vinetrimmer/utils/Name/file.py)
  put-zip [note]           store the zip that comes on stdin (service files and library folders)
  list                     the current files
  admin-token              print the admin token (for the upload page and for sending from VT)
"""
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DATA_DIR = Path(os.environ.get("DATA_DIR") or "/data")
PORT = int(os.environ.get("PORT") or 8080)
MAX_FILE = 5 * 1024 * 1024
MAX_ZIP = 30 * 1024 * 1024
KEEP_VERSIONS = 20

SERVICES = "vinetrimmer/services/"
CONFIGS = "vinetrimmer/config/services/"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,80}$")
# A helper file that belongs to a service: services/_<service>_<what>.py, e.g.
# _youtube_movies.py. vinetrimmer skips files starting with "_" when it lists services.
_HELPER = re.compile(r"^_[A-Za-z0-9]+_[A-Za-z0-9_.\-]{1,70}\.py$")


def _ok_name(name, prefix=None):
    if _NAME.match(name):
        return True
    return prefix in (None, SERVICES) and bool(_HELPER.match(name))
# Part of the program (they come with VT releases), not services.
_RESERVED = {"__init__.py", "baseservice.py"}

# Libraries: whole folders below these, at any depth. Never a loose file next to the program's
# own modules, so a library can't take the place of one of them by accident.
LIB_ROOTS = ("vinetrimmer/utils/", "vinetrimmer/vendor/")
LIB_ENDINGS = (".py", ".json", ".txt")
_LIB_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,80}$")

_lock = threading.RLock()


# ---------------------------------------------------------------- storage

def _read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)  # config.json holds the tokens
    os.replace(tmp, path)


def config():
    path = DATA_DIR / "config.json"
    data = _read_json(path, None)
    if not isinstance(data, dict) or not data.get("admin_token"):
        data = {"admin_token": secrets.token_urlsafe(32)}
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _write_json(path, data)
    data.pop("machines", None)  # machine tokens are gone: downloading is open
    return data


def save_config(data):
    _write_json(DATA_DIR / "config.json", data)


def state():
    data = _read_json(DATA_DIR / "state.json", {})
    data.setdefault("files", {})
    data.setdefault("history", {})
    data.setdefault("updated_at", 0)
    return data


def save_state(data):
    data["updated_at"] = int(time.time())
    _write_json(DATA_DIR / "state.json", data)


def blob_path(sha):
    return DATA_DIR / "blobs" / sha


def place(name):
    """A file name, or a path as found in a zip, as its place in a VT install. None if it
    isn't a service file."""
    name = name.replace("\\", "/").strip("/")
    lib = _library(name)
    if lib:
        return lib
    if any(("/" + name).find("/" + root) >= 0 for root in LIB_ROOTS):
        return None  # inside a library folder, but not a file a library may have
    for prefix, endings in ((CONFIGS, (".yml", ".yaml")), (SERVICES, (".py",))):
        at = name.find(prefix)
        if at == 0 or (at > 0 and name[at - 1] == "/"):
            rest = name[at + len(prefix):]
            if "/" in rest or not _ok_name(rest, prefix) or not rest.lower().endswith(endings):
                return None
            return None if rest.lower() in _RESERVED else prefix + _yml(rest)
    base = name.rsplit("/", 1)[-1]
    if not _ok_name(base) or base.lower() in _RESERVED:
        return None
    if base.startswith("_") and not base.lower().endswith(".py"):
        return None
    if base.lower().endswith(".py"):
        return SERVICES + base
    if base.lower().endswith((".yml", ".yaml")):
        return CONFIGS + _yml(base)
    return None


def _library(name):
    """vinetrimmer/utils/<Library>/... or vinetrimmer/vendor/<Library>/... (as a path or as found
    in a zip), or None."""
    for root in LIB_ROOTS:
        at = name.find(root)
        if at == 0 or (at > 0 and name[at - 1] == "/"):
            rest = name[at + len(root):]
            parts = rest.split("/")
            if len(parts) < 2 or any(not _LIB_PART.match(part) for part in parts):
                return None
            return root + rest if parts[-1].lower().endswith(LIB_ENDINGS) else None
    return None


def _yml(name):
    # VT reads <name>.yml only
    return name[:-5] + ".yml" if name.lower().endswith(".yaml") else name


def _version(path, content):
    """The "Version: ..." line a script's description may have."""
    if not path.endswith(".py"):
        return None
    found = re.search(rb"Version:\s*([0-9A-Za-z][\w.\-]{0,30})", content[:6000])
    return found.group(1).decode() if found else None


def put(path, content, note=""):
    """Store content as the current version of path. Returns (entry, changed)."""
    if len(content) > MAX_FILE:
        raise ValueError(f"{path} is larger than {MAX_FILE // 1024 // 1024} MB.")
    try:
        content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path} isn't UTF-8 text.")
    if path.endswith(".py"):
        try:
            compile(content, path, "exec")
        except SyntaxError as e:
            raise ValueError(f"{path} has a Python error on line {e.lineno}: {e.msg}")
    sha = hashlib.sha256(content).hexdigest()
    with _lock:
        data = state()
        old = data["files"].get(path)
        if old and old["sha256"] == sha:
            return old, False
        target = blob_path(sha)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(sha + ".tmp")
            tmp.write_bytes(content)
            os.replace(tmp, target)
        entry = {"sha256": sha, "size": len(content), "version": _version(path, content),
                 "uploaded_at": int(time.time()), "note": note[:300]}
        if old:
            history = data["history"].setdefault(path, [])
            history.insert(0, old)
            del history[KEEP_VERSIONS:]
        data["files"][path] = entry
        save_state(data)
        _prune_blobs(data)
        return entry, True


def remove(path):
    with _lock:
        data = state()
        old = data["files"].pop(path, None)
        if not old:
            raise KeyError(path)
        history = data["history"].setdefault(path, [])
        history.insert(0, old)
        del history[KEEP_VERSIONS:]
        save_state(data)


def restore(path, sha):
    with _lock:
        data = state()
        entry = next((e for e in data["history"].get(path, []) if e["sha256"] == sha), None)
        if not entry or not blob_path(sha).exists():
            raise KeyError(path)
        content = blob_path(sha).read_bytes()
    return put(path, content, f"back to the version from {time.strftime('%Y-%m-%d %H:%M', time.localtime(entry['uploaded_at']))}")


def _prune_blobs(data):
    used = {e["sha256"] for e in data["files"].values()}
    used |= {e["sha256"] for entries in data["history"].values() for e in entries}
    folder = DATA_DIR / "blobs"
    for blob in folder.glob("*") if folder.is_dir() else []:
        if blob.name not in used:
            blob.unlink(missing_ok=True)


def put_zip(payload, note=""):
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile:
        raise ValueError("That isn't a valid zip file.")
    stored, skipped = [], []
    for info in archive.infolist():
        if info.is_dir() or "__pycache__" in info.filename or "/." in "/" + info.filename:
            continue
        path = place(info.filename)
        if not path:
            skipped.append(info.filename)
            continue
        if info.file_size > MAX_FILE:
            raise ValueError(f"{info.filename} is larger than {MAX_FILE // 1024 // 1024} MB.")
        entry, changed = put(path, archive.read(info), note)
        stored.append({"path": path, "changed": changed, **entry})
    if not stored:
        raise ValueError("The zip holds nothing this server stores (.py scripts, .yml settings, or library "
                         "folders as vinetrimmer/utils/<Name>/... or vinetrimmer/vendor/<Name>/...).")
    return stored, skipped


# ---------------------------------------------------------------- tokens

def who(token):
    """'admin' for the admin token, otherwise None."""
    if token and hmac.compare_digest(token, config()["admin_token"]):
        return "admin"
    return None


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "vt-scripts"
    sys_version = ""

    def log_message(self, fmt, *args):
        # no query strings in the log: they're harmless here, but keep it short
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    # -- helpers

    def _send(self, status, body, kind="application/json; charset=utf-8", extra=None):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status, text):
        self._send(status, {"error": text})

    def _who(self):
        header = self.headers.get("Authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        return who(token)

    def _body(self, limit):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > limit:
            raise ValueError(f"Too large (the limit is {limit // 1024 // 1024} MB).")
        return self.rfile.read(length) if length else b""

    def _route(self):
        parts = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        return parts.path.rstrip("/") or "/", query

    # -- methods

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path, query = self._route()
        if path == "/":
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8",
                              {"Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; "
                                                          "script-src 'unsafe-inline'; frame-ancestors 'none'"})
        if path == "/api/health":
            return self._send(200, {"ok": True})
        # Downloading is open to anyone with the address; only the admin token changes things.
        caller = self._who()
        if self.headers.get("Authorization") and not caller:
            return self._error(401, "Wrong admin token.")
        if path == "/api/manifest":
            data = state()
            return self._send(200, {"files": data["files"], "updated_at": data["updated_at"],
                                    "you": caller or "guest"})
        if path.startswith("/api/blob/"):
            sha = path[len("/api/blob/"):]
            data = state()
            known = any(e["sha256"] == sha for e in data["files"].values()) or (
                caller == "admin" and any(e["sha256"] == sha for es in data["history"].values() for e in es))
            if not re.fullmatch(r"[0-9a-f]{64}", sha) or not known or not blob_path(sha).exists():
                return self._error(404, "No such file.")
            return self._send(200, blob_path(sha).read_bytes(), "application/octet-stream")
        if caller != "admin":
            return self._error(401, "That needs the admin token.")
        if path == "/api/history":
            return self._send(200, {"history": state()["history"].get(query.get("path", ""), [])})
        return self._error(404, "Not found.")

    def do_PUT(self):
        path, query = self._route()
        if self._who() != "admin":
            return self._error(401, "That needs the admin token.")
        try:
            if path == "/api/files":
                target = place(query.get("path") or query.get("name") or "")
                if not target:
                    return self._error(400, "Not a file this server stores: a .py script, a .yml settings file, or (in a zip) a library folder.")
                entry, changed = put(target, self._body(MAX_FILE), query.get("note", ""))
                return self._send(200, {"stored": [{"path": target, "changed": changed, **entry}], "skipped": []})
            if path == "/api/zip":
                stored, skipped = put_zip(self._body(MAX_ZIP), query.get("note", ""))
                return self._send(200, {"stored": stored, "skipped": skipped})
        except ValueError as e:
            return self._error(400, str(e))
        return self._error(404, "Not found.")

    def do_POST(self):
        path, query = self._route()
        if self._who() != "admin":
            return self._error(401, "That needs the admin token.")
        try:
            if path == "/api/restore":
                entry, _ = restore(query.get("path", ""), query.get("sha256", ""))
                return self._send(200, entry)
        except ValueError as e:
            return self._error(400, str(e))
        except KeyError:
            return self._error(404, "Not found.")
        return self._error(404, "Not found.")

    def do_DELETE(self):
        path, query = self._route()
        if self._who() != "admin":
            return self._error(401, "That needs the admin token.")
        try:
            if path == "/api/files":
                remove(query.get("path", ""))
                return self._send(200, {"ok": True})
        except KeyError:
            return self._error(404, "Not found.")
        return self._error(404, "Not found.")


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VT scripts</title>
<style>
  :root { color-scheme: dark; --bg: #15181d; --panel: #1d2128; --line: #2d333d; --text: #e4e7eb;
          --dim: #8d96a3; --accent: #5fa8f0; --ok: #6cc28f; --err: #ef7b72; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 15px/1.5 system-ui, sans-serif; }
  main { max-width: 980px; margin: 0 auto; padding: 28px 20px 60px; }
  h1 { font-size: 22px; margin: 0 0 4px; }
  h2 { font-size: 17px; margin: 32px 0 10px; }
  p { margin: 6px 0; }
  .dim { color: var(--dim); }
  .ok { color: var(--ok); } .err { color: var(--err); }
  input[type=text], input[type=password] { background: var(--bg); color: var(--text); border: 1px solid var(--line);
          border-radius: 6px; padding: 7px 10px; font: inherit; min-width: 0; }
  button { background: var(--panel); color: var(--text); border: 1px solid var(--line); border-radius: 6px;
          padding: 6px 12px; font: inherit; cursor: pointer; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #0b1a2a; font-weight: 600; }
  button:disabled { opacity: .5; cursor: default; }
  button:focus-visible, input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .drop { border: 2px dashed var(--line); border-radius: 10px; padding: 26px; text-align: center; margin: 10px 0; }
  .drop.over { border-color: var(--accent); background: #1b2633; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
  th { color: var(--dim); font-weight: 500; font-size: 13px; }
  code { font-size: 13px; }
  td.actions { text-align: right; white-space: nowrap; }
  .history td { background: var(--panel); font-size: 13px; }
  .token { font-family: ui-monospace, monospace; background: var(--panel); padding: 8px 10px; border-radius: 6px;
          word-break: break-all; user-select: all; }
</style>
</head>
<body>
<main>
  <h1>VT scripts</h1>
  <p class="dim">The service scripts your VT installs update from (Update tab, "Service scripts").</p>

  <section id="login">
    <h2>Admin token</h2>
    <p class="dim">Shown by <code>docker exec vt-scripts python /app/server.py admin-token</code>.</p>
    <form class="row" id="login-form">
      <input type="password" id="token" placeholder="Admin token" size="48" autocomplete="current-password">
      <button class="primary">Open</button>
      <span id="login-msg" class="err"></span>
    </form>
  </section>

  <div id="app" hidden>
    <h2>Upload</h2>
    <p class="dim">Drop <code>.py</code> scripts, <code>.yml</code> settings or a <code>.zip</code> of them. A library folder (e.g. <code>vinetrimmer/utils/Name/</code>) goes in as a <code>.zip</code> that keeps those paths. A script goes to
      <code>vinetrimmer/services</code>, a <code>.yml</code> to <code>vinetrimmer/config/services</code>. A file that's
      unchanged is skipped, and the version it replaces is kept.</p>
    <div class="drop" id="drop">
      <p>Drop files here, or <label><u>choose files</u><input type="file" id="pick" multiple accept=".py,.yml,.yaml,.zip" hidden></label></p>
    </div>
    <div class="row">
      <input type="text" id="note" placeholder="Note (optional, e.g. what changed)" size="50">
      <span id="upload-msg"></span>
    </div>

    <h2>Files</h2>
    <table>
      <thead><tr><th>File</th><th>Version</th><th>Uploaded</th><th>Note</th><th></th></tr></thead>
      <tbody id="files"></tbody>
    </table>

  </div>
</main>
<script>
const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("vt-scripts-token") || "";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const when = (t) => t ? new Date(t * 1000).toLocaleString() : "never";

async function api(method, url, body) {
  const r = await fetch(url, { method, body, headers: { Authorization: `Bearer ${token}` } });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || `HTTP ${r.status}`), { status: r.status });
  return data;
}

async function open() {
  try {
    const m = await api("GET", "/api/manifest");
    if (m.you !== "admin") throw new Error(token ? "That's not the admin token." : "Enter the admin token.");
    localStorage.setItem("vt-scripts-token", token);
    $("login").hidden = true; $("app").hidden = false;
    showFiles(m.files);
  } catch (e) {
    $("login").hidden = false; $("app").hidden = true;
    if (token) $("login-msg").textContent = e.message;
  }
}

function showFiles(files) {
  const paths = Object.keys(files).sort((a, b) => a.localeCompare(b));
  $("files").innerHTML = paths.map((p) => { const f = files[p]; return `
    <tr data-path="${esc(p)}">
      <td><code>${esc(p)}</code><div class="dim">${(f.size / 1024).toFixed(1)} KB, ${esc(f.sha256.slice(0, 10))}</div></td>
      <td>${esc(f.version || "")}</td><td>${when(f.uploaded_at)}</td><td>${esc(f.note)}</td>
      <td class="actions"><button data-act="history">Earlier versions</button> <button data-act="delete">Remove</button></td>
    </tr>`; }).join("") || `<tr><td colspan="5" class="dim">No files yet.</td></tr>`;
}

async function reload() { showFiles((await api("GET", "/api/manifest")).files); }

async function upload(list) {
  const msg = $("upload-msg"); const note = encodeURIComponent($("note").value.trim());
  const done = [], skipped = [];
  try {
    for (const file of list) {
      msg.className = ""; msg.textContent = `Uploading ${file.name}…`;
      const zip = file.name.toLowerCase().endsWith(".zip");
      const url = zip ? `/api/zip?note=${note}` : `/api/files?name=${encodeURIComponent(file.name)}&note=${note}`;
      const res = await api("PUT", url, file);
      res.stored.forEach((s) => (s.changed ? done : skipped).push(s.path.replace(/^vinetrimmer\/(services\/|config\/services\/)?/, "")));
      res.skipped.forEach((s) => skipped.push(s));
    }
    msg.className = "ok";
    msg.textContent = (done.length ? `Stored: ${done.join(", ")}.` : "Nothing new.") + (skipped.length ? ` Skipped (unchanged or not a service file): ${skipped.join(", ")}.` : "");
  } catch (e) { msg.className = "err"; msg.textContent = e.message; }
  $("pick").value = "";
  reload();
}

async function history(row) {
  const next = row.nextElementSibling;
  if (next && next.classList.contains("history")) { next.remove(); return; }
  const path = row.dataset.path;
  const { history } = await api("GET", `/api/history?path=${encodeURIComponent(path)}`);
  const tr = document.createElement("tr"); tr.className = "history";
  tr.innerHTML = `<td colspan="5">${history.length ? history.map((h) => `
    <div class="row" style="justify-content:space-between;padding:3px 0">
      <span>${when(h.uploaded_at)} <span class="dim">${esc(h.version || "")} ${esc(h.sha256.slice(0, 10))} ${esc(h.note)}</span></span>
      <button data-restore="${esc(h.sha256)}">Make this the current version</button></div>`).join("")
    : '<span class="dim">No earlier versions.</span>'}</td>`;
  tr.addEventListener("click", async (e) => {
    const sha = e.target.dataset.restore; if (!sha) return;
    await api("POST", `/api/restore?path=${encodeURIComponent(path)}&sha256=${sha}`); reload();
  });
  row.after(tr);
}

$("login-form").addEventListener("submit", (e) => { e.preventDefault(); token = $("token").value.trim(); open(); });
$("files").addEventListener("click", async (e) => {
  const act = e.target.dataset.act; if (!act) return;
  const row = e.target.closest("tr");
  if (act === "history") return history(row);
  if (confirm(`Remove ${row.dataset.path}? VT installs keep their copy; it just isn't offered any more.`)) {
    await api("DELETE", `/api/files?path=${encodeURIComponent(row.dataset.path)}`); reload();
  }
});
$("pick").addEventListener("change", () => upload([...$("pick").files]));
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
drop.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files.length) upload([...e.dataTransfer.files]); });
open();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------- command line

def main(argv):
    command = argv[0] if argv else "serve"
    if command == "serve":
        config()
        print(f"VT script server on port {PORT}, data in {DATA_DIR}", flush=True)
        ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    elif command == "put-zip":
        try:
            stored, skipped = put_zip(sys.stdin.buffer.read(), " ".join(argv[1:]))
        except ValueError as e:
            sys.exit(str(e))
        for s in stored:
            print(f"{'stored' if s['changed'] else 'unchanged'}: {s['path']} {s['sha256'][:10]}")
        for s in skipped:
            print(f"skipped: {s}")
    elif command == "put" and len(argv) >= 2:
        target = place(argv[1])
        if not target:
            sys.exit(f"Not a file this server stores: {argv[1]}")
        entry, changed = put(target, sys.stdin.buffer.read(), " ".join(argv[2:]))
        print(f"{'stored' if changed else 'unchanged'}: {target} {entry['sha256'][:10]}")
    elif command == "list":
        for path, entry in sorted(state()["files"].items()):
            print(f"{path}  {entry.get('version') or '-'}  {entry['sha256'][:10]}  "
                  f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(entry['uploaded_at']))}")
    elif command == "admin-token":
        print(config()["admin_token"])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
