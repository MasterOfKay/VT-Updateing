"""
Service script updates from your own server (the Update tab, "Service scripts").

The program itself updates from GitHub (updater.py). The service scripts don't go to
GitHub, so they come from a VT script server (script-server/ in this project) instead:

- The server has a manifest: for every file (vinetrimmer/services/<name>.py,
  vinetrimmer/config/services/<name>.yml) its SHA-256. Checking compares those with the
  files here, so only files that really differ are downloaded.
- Installing goes through service_manager.install, like an upload on the Services tab:
  the old files are backed up, the new ones are checked in a separate process and taken
  back if vinetrimmer can't start with them, and in Docker they're marked so the start
  script doesn't put the mounted folder's version back over them.
- Libraries work the same way: whole folders below vinetrimmer/utils/ and vinetrimmer/vendor/
  (code a service imports, e.g. vinetrimmer/utils/<Name>/...). They need no code of their own:
  whatever the server lists there shows up as "missing" (not here yet) or "update", and
  installing puts the files in place. Libraries are installed before the services, so a service
  that imports one finds it.
- If the server can't be reached, nothing changes: the scripts here keep working.
- With the admin token (optional, on the computer you edit scripts on) changed local
  scripts can be sent to the server from here.
"""
import hashlib
import re
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import paths, service_manager, services_info

SETTINGS_FILE = paths.data_file("script_server.json")
INSTALLED_FILE = paths.data_file("script_updates.json")
DEFAULT_URL = "https://script-updater.masterofkay.dev"
SERVICES = "vinetrimmer/services/"
CONFIGS = "vinetrimmer/config/services/"
# A script that takes over from an older service with the same aliases (installing both
# would clash): the old one is backed up and removed when the new one is added.
REPLACES = {"plutotv": "PLUTO"}
# Library folders: the server may offer these paths, at any depth, but a folder that is part of
# the program itself (it comes with the releases) is never replaced from a script server.
LIB_ROOTS = ("vinetrimmer/utils/", "vinetrimmer/vendor/")
PROTECTED_LIBS = {"downloaders", "widevine", "h2", "hpack", "hyper", "hyperframe", "pymp4", "__pycache__"}
PROJECT_ROOT = Path(__file__).resolve().parent.parent
# In Docker the image's files are lost with the container, so libraries are also kept in the data
# volume; the start script puts them back (docker/entrypoint.sh).
LIBS_STORE = Path(os.environ.get("VT_LIBS_DIR") or "/data/libs")
CACHE_SECONDS = 3600  # automatic checks (the nav dot); "Check" forces one

_lock = threading.Lock()
_cache = {"at": 0, "result": None}


# ---------------------------------------------------------------- settings

def _read(path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else default
    except (OSError, ValueError):
        return default


def _write(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _clean_url(url):
    url = (url or "").strip().rstrip("/")
    if url and not url.lower().startswith(("https://", "http://")):
        raise ValueError("The server address starts with https://")
    return url


def _stored():
    """The settings file, with the old single admin token moved to its server."""
    data = _read(SETTINGS_FILE, {})
    tokens = data.get("admin_tokens") if isinstance(data.get("admin_tokens"), dict) else {}
    if data.get("admin_token") and data.get("url") and data["url"].rstrip("/") not in tokens:
        tokens = {**tokens, data["url"].rstrip("/"): data["admin_token"]}
    extra = [u.strip().rstrip("/") for u in (data.get("servers") or []) if isinstance(u, str) and u.strip()]
    url = (data.get("url") or "").strip().rstrip("/") or DEFAULT_URL
    servers = []
    for u in [DEFAULT_URL, *extra, url]:
        if u not in servers:
            servers.append(u)
    return {"url": url, "servers": servers, "admin_tokens": tokens}


def settings():
    """url is the server in use (the default one until another is picked); admin_token is
    the one saved for that server."""
    s = _stored()
    return {"url": s["url"], "servers": s["servers"],
            "admin_token": s["admin_tokens"].get(s["url"], "")}


def public_settings():
    """What the page may see: never the tokens themselves."""
    s = settings()
    return {"url": s["url"], "servers": s["servers"], "default_url": DEFAULT_URL,
            "admin_set": bool(s["admin_token"])}


def save_settings(url=None, admin_token=None, remove_url=None):
    """None leaves a value as it is. url picks (and, if new, adds) a server, "" goes back
    to the default; the admin token belongs to the server in use."""
    s = _stored()
    if url is not None:
        s["url"] = _clean_url(url) or DEFAULT_URL
        if s["url"] not in s["servers"]:
            s["servers"].append(s["url"])
    if remove_url:
        gone = _clean_url(remove_url)
        if gone == DEFAULT_URL:
            raise ValueError("The default server can't be removed.")
        s["servers"] = [u for u in s["servers"] if u != gone]
        s["admin_tokens"].pop(gone, None)
        if s["url"] == gone:
            s["url"] = DEFAULT_URL
    if admin_token is not None:
        if admin_token.strip():
            s["admin_tokens"][s["url"]] = admin_token.strip()
        else:
            s["admin_tokens"].pop(s["url"], None)
    _write(SETTINGS_FILE, {"url": s["url"], "servers": [u for u in s["servers"] if u != DEFAULT_URL],
                           "admin_tokens": s["admin_tokens"]})
    with _lock:
        _cache.update(at=0, result=None)
    return public_settings()


# ---------------------------------------------------------------- talking to the server

def _call(method, path, token=None, body=None, timeout=20):
    """Downloading needs no token; token is the admin token for sending."""
    s = settings()
    if not s["url"]:
        raise ValueError("No script server set yet.")
    headers = {"User-Agent": "VT.PR.WV-scripts"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(s["url"] + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        try:
            text = json.loads(e.read()).get("error") or ""
        except ValueError:
            text = ""
        if e.code == 401:
            raise ValueError("The script server didn't accept the admin token.")
        raise ValueError(f"The script server answered {e.code}{': ' + text if text else ''}.")
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise ValueError(f"The script server can't be reached ({reason}). The scripts here keep working.")


def _manifest(token=None):
    data = json.loads(_call("GET", "/api/manifest", token))
    return data.get("files") or {}


# ---------------------------------------------------------------- files here

def _library_of(path):
    """(root, folder) of a library file's path, e.g. ("vinetrimmer/utils/", "BamSDK"), or None."""
    for root in LIB_ROOTS:
        if path.startswith(root):
            parts = path[len(root):].split("/")
            if len(parts) >= 2 and all(p and p not in (".", "..") and not p.startswith(".") and "\\" not in p
                                        for p in parts):
                return root, parts[0]
    return None


def local_path(path):
    """A server path as the file in this install, or None for anything else."""
    lib = _library_of(path)
    if lib:
        return None if lib[1].lower() in PROTECTED_LIBS else PROJECT_ROOT / path
    for prefix, folder in ((SERVICES, service_manager.SERVICES_DIR), (CONFIGS, service_manager.CONFIG_DIR)):
        if path.startswith(prefix):
            name = path[len(prefix):]
            if "/" in name or "\\" in name or name.startswith(".") or not name:
                return None
            return folder / name
    return None


def _sha(path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _installed():
    return _read(INSTALLED_FILE, {})


def _service_names():
    return {s["name"].lower(): s["name"] for s in services_info.list_services()}


HELPER_RE = re.compile(r"^_([A-Za-z0-9]+)_[A-Za-z0-9_.\-]+\.py$")


def _is_helper(path):
    """services/_<service>_<what>.py: code a service imports, not a service itself."""
    return path.startswith(SERVICES) and bool(HELPER_RE.match(path.rsplit("/", 1)[-1]))


def _group(path):
    """(key, display name, kind) of what a file belongs to: a service (key = its lower-case
    name), or a library folder (key "lib:<root><Folder>")."""
    lib = _library_of(path)
    if lib:
        return f"lib:{lib[0]}{lib[1]}".lower(), f"{lib[0].split('/')[1]}/{lib[1]}", "library"
    stem = _stem(path)
    return stem, stem, "service"


def _stem(path):
    """The service a file belongs to (a helper belongs to the service in its name)."""
    name = path.rsplit("/", 1)[-1]
    helper = HELPER_RE.match(name) if path.startswith(SERVICES) else None
    if helper:
        return helper.group(1).lower()
    return name.rsplit(".", 1)[0].lower()


def _check_helper(path, content):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path} isn't UTF-8 text. Nothing was changed.")
    try:
        compile(text, path, "exec")
    except SyntaxError as e:
        raise ValueError(f"{path} has a Python error on line {e.lineno}: {e.msg}. Nothing was changed.")


def _write_helpers(helpers):
    """Write helper files; returns what was there before, for putting it back."""
    before = []
    for path, content in helpers:
        target = local_path(path)
        before.append((target, target.read_bytes() if target.is_file() else None))
        target.parent.mkdir(parents=True, exist_ok=True)
        service_manager._set_uploaded(target.name, True)  # the Docker image must not overwrite it
        target.write_bytes(content)
    return before


def _put_helpers_back(before):
    for target, content in before:
        if content is None:
            target.unlink(missing_ok=True)
            service_manager._set_uploaded(target.name, False)
        else:
            target.write_bytes(content)


# ---------------------------------------------------------------- checking

def check(force=False):
    """The server's files compared with the ones here, grouped by service.

    A file's state: "current" (same as on the server), "new" (not here yet), "update"
    (the server has another version), "changed_here" (the server has another version
    and the file here was also edited since it last came from the server)."""
    with _lock:
        if not force and _cache["result"] and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["result"]
    s = settings()
    result = {"settings": public_settings(), "checked_at": int(time.time()), "services": [], "error": None,
              "updates": 0}
    if not s["url"]:
        return result
    try:
        files = _manifest()
    except ValueError as e:
        result["error"] = str(e)
        with _lock:  # a server that's down isn't asked again on every page load
            _cache.update(at=time.time(), result=result)
        return result
    installed = _installed()
    names = _service_names()
    groups = {}
    for path, entry in files.items():
        target = local_path(path)
        if target is None:
            continue
        here = _sha(target)
        if here == entry["sha256"]:
            state = "current"
        elif here is None:
            state = "new"
        elif installed.get(path) and installed[path] != here:
            state = "changed_here"
        else:
            state = "update"
        stem, display, kind = _group(path)
        group = groups.setdefault(stem, {"key": stem, "kind": kind, "name": names.get(stem, display),
                                         "known": kind == "library" or stem in names, "files": []})
        group["files"].append({"path": path, "state": state, "version": entry.get("version"),
                               "uploaded_at": entry.get("uploaded_at"), "note": entry.get("note") or "",
                               "size": entry.get("size")})
    for group in groups.values():
        states = {f["state"] for f in group["files"]}
        group["state"] = next((st for st in ("changed_here", "update", "new") if st in states), "current")
        group["files"].sort(key=lambda f: f["path"])
    result["services"] = sorted(groups.values(), key=lambda g: (g["state"] == "current", g["name"].lower()))
    result["updates"] = sum(1 for g in result["services"] if g["state"] != "current")
    with _lock:
        _cache.update(at=time.time(), result=result)
    return result


def badge():
    """For the nav dot: the cached answer, refreshed at most once an hour."""
    try:
        return check(force=False)["updates"]
    except Exception:
        return 0


# ---------------------------------------------------------------- installing

def install(names):
    """Install the server's version of the given services (as named in check()).
    Returns one result per service."""
    s = settings()
    files = _manifest()
    installed = _installed()
    known = _service_names()
    wanted = {n.lower() for n in names}
    groups = {}
    for path, entry in files.items():
        target = local_path(path)
        key = _group(path)[0]
        if target is None or key not in wanted:
            continue
        if _sha(target) == entry["sha256"]:
            continue
        groups.setdefault(key, []).append((path, entry))
    results = []
    # libraries first: a service that imports one only loads once it is there
    for stem, entries in sorted(groups.items(), key=lambda kv: (not kv[0].startswith("lib:"), kv[0])):
        name = known.get(stem, _group(entries[0][0])[1])
        try:
            if stem.startswith("lib:"):
                results.append(_install_library(name, entries, installed))
                continue
            payload, helpers = [], []
            for path, entry in entries:
                content = _call("GET", f"/api/blob/{entry['sha256']}", timeout=60)
                if hashlib.sha256(content).hexdigest() != entry["sha256"]:
                    raise ValueError(f"{path} arrived damaged. Nothing was changed.")
                if _is_helper(path):
                    _check_helper(path, content)
                    helpers.append((path, content))
                else:
                    payload.append((path.rsplit("/", 1)[-1], content))
            # helpers first, so the service that imports them starts with the new ones
            before = _write_helpers(helpers)
            try:
                report = service_manager.install(payload, known.get(stem), replaces=REPLACES.get(stem)) if payload else None
            except Exception:
                _put_helpers_back(before)
                raise
            for path, entry in entries:
                installed[path] = entry["sha256"]
            _write(INSTALLED_FILE, installed)
            saved = (report or {}).get("saved", []) + [p.split("vinetrimmer/", 1)[-1] for p, _ in helpers]
            results.append({"service": report["service"]["name"] if report else name, "ok": True,
                            "saved": saved, "warning": (report or {}).get("error") or ""})
        except ValueError as e:
            results.append({"service": name, "ok": False, "error": str(e)})
    with _lock:
        _cache.update(at=0, result=None)
    if not results:
        raise ValueError("Everything chosen is already up to date.")
    return results


def _install_library(name, entries, installed):
    """Download a library's changed files and put them in place; all of them or none. The files
    that were there are kept in lib_backups/ in the web UI's data folder."""
    stage = []
    for path, entry in entries:
        content = _call("GET", f"/api/blob/{entry['sha256']}", timeout=60)
        if hashlib.sha256(content).hexdigest() != entry["sha256"]:
            raise ValueError(f"{path} arrived damaged. Nothing was changed.")
        if path.endswith(".py"):
            _check_helper(path, content)
        stage.append((path, content))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backups = paths.data_file("lib_backups")
    done = []  # (target, what was there)
    try:
        for path, content in stage:
            targets = [local_path(path)]
            if paths.in_docker():
                targets.append(LIBS_STORE / path)
            for target in targets:
                before = target.read_bytes() if target.is_file() else None
                if before is not None and before != content and target == targets[0]:
                    keep = backups / stamp / path
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    keep.write_bytes(before)
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + ".update-tmp")
                tmp.write_bytes(content)
                os.replace(tmp, target)
                done.append((target, before))
    except OSError as e:
        for target, before in reversed(done):
            if before is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(before)
        raise ValueError(f"{name} couldn't be written ({e}). Nothing was changed.")
    import importlib
    importlib.invalidate_caches()
    for path, entry in entries:
        installed[path] = entry["sha256"]
    _write(INSTALLED_FILE, installed)
    return {"service": name, "ok": True, "saved": [p.split("vinetrimmer/", 1)[-1] for p, _ in stage],
            "warning": ""}


# ---------------------------------------------------------------- sending (admin token)

def outgoing():
    """Scripts here that the server doesn't have, or has in another version."""
    s = settings()
    if not s["admin_token"]:
        raise ValueError("Sending scripts needs the server's admin token.")
    files = _manifest(s["admin_token"])
    out = []
    for service in services_info.list_services():
        name = service["name"]
        for path in (f"{SERVICES}{name.lower()}.py", f"{CONFIGS}{name.lower()}.yml"):
            target = local_path(path)
            here = _sha(target)
            if here is None:
                continue
            there = files.get(path)
            if there and there["sha256"] == here:
                continue
            stat = target.stat()
            out.append({"service": name, "path": path, "state": "changed" if there else "missing",
                        "modified": stat.st_mtime, "size": stat.st_size,
                        "server_uploaded_at": there.get("uploaded_at") if there else None})
        for target in sorted(service_manager.SERVICES_DIR.glob(f"_{name.lower()}_*.py")):
            path = f"{SERVICES}{target.name}"
            if not HELPER_RE.match(target.name):
                continue
            here, there = _sha(target), files.get(path)
            if here is None or (there and there["sha256"] == here):
                continue
            stat = target.stat()
            out.append({"service": name, "path": path, "state": "changed" if there else "missing",
                        "modified": stat.st_mtime, "size": stat.st_size,
                        "server_uploaded_at": there.get("uploaded_at") if there else None})
    out.sort(key=lambda f: -f["modified"])
    return out


def send(path_list, note=""):
    s = settings()
    if not s["admin_token"]:
        raise ValueError("Sending scripts needs the server's admin token.")
    installed = _installed()
    sent = []
    for path in path_list:
        target = local_path(path)
        if target is None or not target.is_file():
            raise ValueError(f"{path} isn't a service file here.")
        content = target.read_bytes()
        query = urllib.parse.urlencode({"path": path, "note": note[:300]})
        _call("PUT", f"/api/files?{query}", s["admin_token"], body=content, timeout=60)
        # it now matches the server, so a later server version counts as a plain update
        installed[path] = hashlib.sha256(content).hexdigest()
        sent.append(path)
    _write(INSTALLED_FILE, installed)
    with _lock:
        _cache.update(at=0, result=None)
    return sent
