"""
Logs of downloads and availability checks as plain text, for "Show error log" and
"Download log". A user sends such a file to someone who helps them, so what would
identify them or their account is taken out first.
"""
import platform
import re
import time
from pathlib import Path

from . import updater

_URL_LOGIN = re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+@")  # https://user:password@host
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _home_patterns():
    home = str(Path.home())
    found = {home, home.replace("\\", "/")}
    return sorted((h for h in found if len(h) > 3), key=len, reverse=True)


def redact(text):
    text = _ANSI.sub("", text)
    text = _URL_LOGIN.sub("***:***@", text)
    text = _EMAIL.sub("(email hidden)", text)
    for home in _home_patterns():
        text = re.sub(re.escape(home), "~", text, flags=re.IGNORECASE)
    return text


def _lines(lines):
    out = []
    for line in lines:
        line = line.rstrip("\r\n")
        # What was typed into a prompt (an OTP, a PIN, a token) - see Job.send_input.
        out.append("> (answer hidden)" if line.startswith("> ") else line)
    return out


def _header(kind, service, title, status, extra=()):
    return [
        f"VT.PR.WV {updater.current_version()} - {kind} log",
        f"Created:  {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"System:   {platform.system()} {platform.release()}, Python {platform.python_version()}",
        f"Service:  {service or '?'}",
        f"Title:    {title or '?'}",
        f"Status:   {status}",
        *extra,
    ]


def job_log(job, tail=None):
    """A download's whole log (or its last `tail` lines)."""
    with job._lock:
        output = list(job.output)
    lines = "".join(output).splitlines()
    if tail:
        lines = lines[-tail:]
    extra = [f"Exit code: {job.returncode}"] if job.returncode is not None else []
    rows = _header("download", job.service, job.title, job.status, extra)
    rows += ["", "Command:", job.command or "", "", "Output:", *_lines(lines)]
    return redact("\n".join(rows) + "\n")


def probe_log(check):
    """Every run of an availability check: what was run, how it went, and its output."""
    rows = _header("availability check", check.service, check.form.get("title"), check.status,
                   [f"Error:    {check.error}"] if check.error else [])
    for step in check.steps:
        rows += ["", f"== {step['label']}: {step['status']}" +
                 (f" - {step['message']}" if step.get("message") else "")]
        if step.get("command"):
            rows += ["Command:", step["command"]]
        rows += ["Output:", *_lines(step["log"])] if step["log"] else ["(no output)"]
    return redact("\n".join(rows) + "\n")


def filename(kind, service, title):
    name = re.sub(r"[^\w.-]+", "_", f"{service or 'vt'}_{title or ''}")[:60].strip("_")
    return f"vt-{kind}-log_{name}_{time.strftime('%Y%m%d-%H%M%S')}.txt"
