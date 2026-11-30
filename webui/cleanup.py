"""
Cleanup functions for the temp folder, used by the web UI and the CLI.
The web UI runs a background job queue worker thread, which can leave temp files behind if the process is killed or crashes. 
The CLI runs a single job in the foreground, and cleans up after itself, but if the process is killed or crashes it can also leave temp files behind.
"""
import os
import shutil
import stat
import tempfile
import time
from pathlib import Path


def snapshot(temp_dir):
    """{name: signature} of the temp folder's top-level entries."""
    out = {}
    try:
        with os.scandir(temp_dir) as it:
            for entry in it:
                out[entry.name] = _signature(entry)
    except OSError:
        pass
    return out


def _signature(entry):
    try:
        if entry.is_dir(follow_symlinks=False):
            return "dir"
        st = entry.stat(follow_symlinks=False)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _touched_since(path, since):
    """True if anything inside directory `path` was modified at/after `since`."""
    try:
        if os.stat(path).st_mtime >= since:
            return True
        for root, dirs, files in os.walk(path):
            for name in dirs + files:
                try:
                    if os.stat(os.path.join(root, name)).st_mtime >= since:
                        return True
                except OSError:
                    continue
    except OSError:
        return False
    return False


def _on_rm_error(func, path, exc_info):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        raise exc_info[1]


def _remove(path, attempts=5):
    """Delete a file/folder, retrying a few times: a downloader child process that
    is still shutting down can hold a file lock on Windows for a moment."""
    isjunction = getattr(os.path, "isjunction", lambda _: False)  # Python 3.12+
    for i in range(attempts):
        try:
            if isjunction(path):
                os.rmdir(path)  # the link only; rmtree leaves it in place
            elif os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, onerror=_on_rm_error)
            elif os.path.lexists(path):
                try:
                    os.unlink(path)
                except PermissionError:
                    os.chmod(path, stat.S_IWRITE)
                    os.unlink(path)
            return True
        except OSError:
            if i == attempts - 1:
                return False
            time.sleep(1)
    return False


def leftovers(temp_dir, before, started_at):
    """Top-level temp entries the job created or modified (see module docstring)."""
    found = []
    try:
        with os.scandir(temp_dir) as it:
            entries = list(it)
    except OSError:
        return found
    for entry in entries:
        if entry.name not in before:
            found.append(entry.path)
        elif before[entry.name] == "dir":
            if _touched_since(entry.path, started_at):
                found.append(entry.path)
        elif _signature(entry) != before[entry.name]:
            found.append(entry.path)
    return found


def clean_job_leftovers(temp_dir, before, started_at):
    """Returns (removed, failed) lists of entry names."""
    removed, failed = [], []
    for path in leftovers(temp_dir, before, started_at):
        (removed if _remove(path) else failed).append(os.path.basename(path))
    return removed, failed


def usage(temp_dir):
    """(entry count, total bytes) of the temp folder."""
    count, total = 0, 0
    try:
        with os.scandir(temp_dir) as it:
            for entry in it:
                count += 1
                if entry.is_dir(follow_symlinks=False):
                    for root, _, files in os.walk(entry.path):
                        for f in files:
                            try:
                                total += os.path.getsize(os.path.join(root, f))
                            except OSError:
                                pass
                else:
                    try:
                        total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
    except OSError:
        pass
    return count, total


def _same(a, b):
    """Whether two paths are one folder, however it is spelled, linked or mounted."""
    a, b = os.path.realpath(a), os.path.realpath(b)
    if os.path.normcase(a) == os.path.normcase(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _holds(outer, inner):
    """Whether `inner` is the folder `outer` or lies anywhere inside it."""
    inner = Path(os.path.realpath(inner))
    return any(_same(outer, path) for path in (inner, *inner.parents))


def _protected_folders():
    """
    Two lists of (what to call it, folder): those the temp folder must not be or
    contain, and those it must not lie inside either.
    """
    # lazy: only this needs the config, the rest of the module works without it
    from . import config_io, docker_update, paths, updater

    root = config_io.PROJECT_ROOT
    folders = config_io.get_storage_paths()
    home = Path.home()

    keep = [("your downloads folder", root / folder) for folder in
            (folders["downloads"], folders["downloads_effective"], "downloads") if folder]
    keep += [("your fonts folder", root / folders["fonts_effective"]),
             ("the program folder", root),
             ("the Docker data folder", root / "docker-data"),
             ("your home folder", home)]
    keep += [(f"your {name} folder", home / name)
             for name in ("Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Videos")]
    keep.append(("the system's temp folder", Path(tempfile.gettempdir())))

    closed = [(f"the program's {name} folder", root / "vinetrimmer" / name) for name in
              ("services", "config/services", "devices", "cookies", "certs", "cache", "logs")]
    closed += [(f"the program's {name} folder", root / name) for name in
               ("vinetrimmer", "webui", "assets", "binaries", "linux-binaries", "scripts", "docker", ".git")]
    closed += [("the web UI's data folder", paths.data_file("-").parent),
               ("the folder of update backups", updater.BACKUP_DIR)]
    if paths.in_docker():
        closed += [("the folder of the saved update", docker_update.STORE),
                   ("the folder of update backups", docker_update.BACKUP_DIR)]

    if os.name == "nt":
        closed += [("a Windows system folder", Path(os.environ[name]))
                   for name in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)") if os.environ.get(name)]
    else:
        keep += [("a system folder", Path(name)) for name in ("/home", "/media", "/mnt", "/tmp", "/var")]
        closed += [("a system folder", Path(name)) for name in
                   ("/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/sbin", "/sys", "/usr")]
    return keep, closed


def unsafe_reason(temp_dir):
    """
    Why everything in this folder must not be deleted, or None if it may be. The temp
    folder is a setting: pointed at the downloads, say, cleaning it would delete those.
    """
    path = Path(os.path.realpath(temp_dir))
    if path.parent == path:
        return "it is a whole drive"
    keep, closed = _protected_folders()
    for name, folder in keep + closed:
        if _same(path, folder):
            return f"it is {name}"
    for name, folder in keep + closed:
        if folder.exists() and _holds(path, folder):
            return f"it contains {name}"
    for name, folder in closed:
        if folder.is_dir() and _holds(folder, path):
            return f"it is inside {name}"
    return None


def wipe(temp_dir):
    """
    Delete everything inside the temp folder (not the folder itself). Raises ValueError,
    deleting nothing, for a folder that holds other things (see unsafe_reason).
    """
    removed, failed = [], []
    temp_dir = Path(temp_dir)
    if not temp_dir.is_dir():
        return removed, failed
    reason = unsafe_reason(temp_dir)
    if reason:
        raise ValueError(f"Nothing was deleted from {temp_dir}: {reason}.")
    for entry in list(temp_dir.iterdir()):
        (removed if _remove(str(entry), attempts=2) else failed).append(entry.name)
    return removed, failed
