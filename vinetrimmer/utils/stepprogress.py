"""
Progress of what happens to a title after its download: decrypting, the HDR10 + Dolby
Vision hybrid and muxing. The web UI shows one bar for each.

Most of the tools involved report nothing usable when their output isn't a terminal, so
their progress is how much of the files they have read and written so far, which the
operating system counts for every process.
"""
import json
import subprocess
import sys
import time


class Step:
    """One bar. A step nobody watches (no steps) accepts every call and does nothing."""

    def __init__(self, steps=None, name=""):
        self._steps = steps
        self.name = name
        self.state = "waiting"
        self.percent = 0
        self.detail = ""
        self._started = self._finished = None
        self._total = self._before = self._current = 0

    @property
    def watched(self):
        return self._steps is not None

    def update(self, fraction=None, detail=None):
        """Mark the step as running; `fraction` (0 to 1) never moves the bar backwards."""
        if self._started is None:
            self._started = time.time()
        self.state = "active"
        if fraction is not None:
            self.percent = max(self.percent, min(99, int(fraction * 100)))
        if detail is not None:
            self.detail = detail
        if self._steps:
            self._steps.publish()

    def plan(self, total):
        """The step is made of parts weighing `total` in all (see part)."""
        self._total, self._before, self._current = total, 0, 0

    def part(self, weight, detail=None):
        """
        Begin the next part of the planned work; the one before counts as finished.
        Returns what to call with this part's own fraction, or None if nobody watches.
        """
        if not self.watched:
            return None
        self._before += self._current
        self._current = weight

        def report(fraction=None):
            done = self._before + self._current * (fraction or 0)
            self.update(done / self._total if self._total else None, detail)

        report()
        return report

    def done(self, detail=""):
        self._end("done", detail)
        self.percent = 100
        if self._steps:
            self._steps.publish()

    def fail(self, detail=""):
        self._end("failed", detail)
        if self._steps:
            self._steps.publish()

    def _end(self, state, detail):
        if self._started is None:
            self._started = time.time()
        self._finished = time.time()
        self.state, self.detail = state, detail

    def snapshot(self):
        out = {"name": self.name, "state": self.state, "percent": self.percent, "detail": self.detail}
        if self._started is not None:
            out["elapsed"] = int((self._finished or time.time()) - self._started)
        return out


class Steps:
    """The steps of one title. `emit` receives them as JSON whenever something changed."""

    def __init__(self, emit=None):
        self._emit = emit
        self._list = []
        self._sent = None

    def add(self, name):
        if not self._emit:
            return Step()
        step = Step(self, name)
        self._list.append(step)
        return step

    def publish(self):
        if not self._list:
            return
        payload = json.dumps({"steps": [step.snapshot() for step in self._list]})
        if payload != self._sent:
            self._sent = payload
            self._emit(payload)


def run(args, work=0, on_progress=None, check=False, **kwargs):
    """
    subprocess.run that calls on_progress(fraction) twice a second while the tool runs.
    `work` is how many bytes the tool reads and writes in all. The fraction is None
    where the system doesn't tell.
    """
    if on_progress is None:
        return subprocess.run(args, check=check, **kwargs)
    with subprocess.Popen(args, **kwargs) as process:
        try:
            while True:
                try:
                    stdout, stderr = process.communicate(timeout=0.5)
                    break
                except subprocess.TimeoutExpired:
                    moved = _bytes_moved(process)
                    on_progress(min(moved / work, 0.99) if moved is not None and work else None)
        except BaseException:
            process.kill()
            raise
    if check and process.returncode:
        raise subprocess.CalledProcessError(process.returncode, args, stdout, stderr)
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def _bytes_moved(process):
    """Bytes the process has read and written so far, or None."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class IoCounters(ctypes.Structure):
                _fields_ = [(name, ctypes.c_ulonglong) for name in (
                    "ReadOperations", "WriteOperations", "OtherOperations",
                    "ReadBytes", "WriteBytes", "OtherBytes")]

            query = ctypes.WinDLL("kernel32").GetProcessIoCounters
            query.argtypes = [wintypes.HANDLE, ctypes.POINTER(IoCounters)]
            counters = IoCounters()
            if not query(int(process._handle), ctypes.byref(counters)):
                return None
            return counters.ReadBytes + counters.WriteBytes
        with open(f"/proc/{process.pid}/io", encoding="ascii") as file:
            values = dict(line.split(":", 1) for line in file)
        return int(values["rchar"]) + int(values["wchar"])
    except (OSError, KeyError, ValueError, AttributeError):
        return None
